"""marcarr.common: the shared database, job queue, config, clients and helpers."""

from __future__ import annotations

import logging
import sqlite3
import threading
import time

import pytest
import responses
from pydantic import BaseModel, Field

from marcarr.common.clients import ArrClient, PlexClient, RadarrClient, SonarrClient
from marcarr.common.config import MASK, ConfigBase, Secret
from marcarr.common.db import Database
from marcarr.common.errors import ClientError, ConfigError, JobCancelled, MarcarrError
from marcarr.common.fileio import atomic_write, atomic_write_json
from marcarr.common.jobs import JOBS_TABLE, JobStore, Worker

# -- db ---------------------------------------------------------------------------------


def test_migrations_run_once_in_order(tmp_path):
    steps = ["CREATE TABLE a (x INTEGER);", lambda: "INSERT INTO a VALUES (1);"]
    db = Database(tmp_path / "t.db", steps)
    assert db.version == 2
    db.close()
    db = Database(tmp_path / "t.db", [*steps, "ALTER TABLE a ADD COLUMN y TEXT;"])
    assert db.version == 3
    assert [tuple(r) for r in db.query("SELECT x, y FROM a")] == [(1, None)]  # step 2 ran once
    db.close()


def test_a_failed_migration_leaves_the_database_as_it_was(tmp_path):
    db = Database(tmp_path / "t.db", ["CREATE TABLE a (x INTEGER);"])
    db.close()
    with pytest.raises(sqlite3.Error):
        Database(
            tmp_path / "t.db",
            ["CREATE TABLE a (x INTEGER);", "CREATE TABLE b (y INTEGER); CREATE TABLE a (z);"],
        )
    db = Database(tmp_path / "t.db", ["CREATE TABLE a (x INTEGER);"])
    assert db.version == 1
    assert db.one("SELECT name FROM sqlite_master WHERE name = 'b'") is None
    db.close()


def test_transaction_rolls_back_and_nests():
    db = Database(":memory:", ["CREATE TABLE a (x INTEGER);"])
    with pytest.raises(RuntimeError), db.transaction():
        db.execute("INSERT INTO a VALUES (1)")
        with db.transaction():
            db.execute("INSERT INTO a VALUES (2)")
        raise RuntimeError
    assert db.query("SELECT * FROM a") == []
    with db.transaction():
        db.execute("INSERT INTO a VALUES (3)")
    assert [r["x"] for r in db.query("SELECT x FROM a")] == [3]


# -- jobs -------------------------------------------------------------------------------


@pytest.fixture
def store():
    db = Database(":memory:", [JOBS_TABLE])
    return JobStore(db, lanes={"render": "heavy"}, exclusive="video")


def test_lanes_and_dedupe(store):
    w = Worker(store, {"render": lambda p, c: {}, "scan": lambda p, c: {}})
    a = w.submit("render", "film", {"video": "v1"})
    assert a["lane"] == "heavy"
    assert w.submit("render", "film", {"video": "v1"})["id"] == a["id"]  # its twin is queued
    assert w.submit("scan", "lib", {})["lane"] == "light"
    assert store.count() == 2


def test_after_and_exclusive_hold_jobs_back(store):
    first = store.add("render", "a", {"video": "v1"})
    store.add("render", "b", {"video": "v2", "after": first["id"]})
    assert store.next_queued("heavy")["id"] == first["id"]
    store.update(first["id"], status="running")
    assert store.next_queued("heavy") is None  # b waits for a
    store.add("render", "c", {"video": "v1"})
    assert store.next_queued("heavy") is None  # c's video is busy
    store.update(first["id"], status="done")
    assert store.next_queued("heavy")["title"] == "b"


def test_worker_runs_records_and_cancels(store):
    seen = []

    def ok(payload, ctx):
        ctx.progress(0.5, "half")
        return {"message": "fine", "n": payload["n"]}

    def boom(payload, ctx):
        raise ValueError("bad film")

    def stops(payload, ctx):
        raise JobCancelled("x")

    w = Worker(store, {"ok": ok, "boom": boom, "stops": stops}, on_finish=seen.append)
    jobs = [w.submit("ok", "a", {"n": 1}), w.submit("boom", "b", {}), w.submit("stops", "c", {})]
    assert w.run_pending() == 3
    got = [store.get(j["id"]) for j in jobs]
    assert [g["status"] for g in got] == ["done", "failed", "cancelled"]
    assert got[0]["result"] == {"message": "fine", "n": 1} and got[1]["message"] == "bad film"
    assert [s["id"] for s in seen] == [j["id"] for j in jobs]
    retried = w.retry(jobs[1]["id"])
    assert retried["status"] == "queued"
    with pytest.raises(MarcarrError):
        store.get(jobs[1]["id"])


def test_pause_holds_only_pausable_lanes(store):
    w = Worker(store, {"render": lambda p, c: {}, "scan": lambda p, c: {}})
    w.submit("render", "r", {})
    w.submit("scan", "s", {})
    w.pause()
    assert w.run_pending("heavy") == 0
    assert w.run_pending("light") == 1
    w.resume()
    assert w.run_pending("heavy") == 1


def test_can_start_blocks_one_lane(store):
    """A quiet-hours / pause gate skips one lane without holding the others up."""
    open_lanes = {"heavy": False, "light": True}
    w = Worker(
        store, {"render": lambda p, c: {}, "scan": lambda p, c: {}}, can_start=lambda lane: open_lanes[lane]
    )
    w.submit("render", "r", {})
    w.submit("scan", "s", {})
    assert w.run_pending("heavy") == 0
    assert w.run_pending() == 1  # the light job; heavy is skipped, not stuck
    open_lanes["heavy"] = True
    assert w.run_pending("heavy") == 1


def test_submit_lane_override(store):
    w = Worker(store, {"render": lambda p, c: {}})
    job = w.submit("render", "catch-up", {"video": "v1"}, lane="light")
    assert job["lane"] == "light"
    assert store.next_queued("heavy") is None
    assert store.next_queued("light")["id"] == job["id"]


def test_custom_lanes_run_on_threads():
    db = Database(":memory:", [JOBS_TABLE])
    store = JobStore(db, lanes={"render": "render", "detect": "detect"}, default_lane="sync")
    done = threading.Event()
    w = Worker(
        store,
        {"render": lambda p, c: {}, "detect": lambda p, c: (done.set(), {})[1]},
        threads={"render": 2, "detect": 1, "sync": 1},
        pausable=("render",),
        name="app",
    )
    w.start()
    try:
        assert w.alive() and len(w._threads) == 4
        job = w.submit("detect", "d", {})
        assert job["lane"] == "detect"
        assert done.wait(5)
        for _ in range(50):
            if store.get(job["id"])["status"] == "done":
                break
            time.sleep(0.05)
        assert store.get(job["id"])["status"] == "done"
        w.set_threads("render", 3)
        assert w.threads["render"] == 3
    finally:
        w.stop()


def test_requeue_after_a_crash(store):
    j = store.add("render", "a", {})
    store.update(j["id"], status="running")
    assert store.requeue_running() == 1
    assert store.get(j["id"])["status"] == "queued"


# -- config -----------------------------------------------------------------------------


class PlexCfg(BaseModel):
    url: str = ""
    token: str = Secret()


class AICfg(BaseModel):
    keys: dict[str, str] = Field(default_factory=dict)
    steps: dict[str, bool] = Field(default_factory=lambda: {"a": True, "b": True})


class ServerCfg(BaseModel):
    port: int = 7000


class AppConfig(ConfigBase):
    ENV_FIELDS = {"TESTAPP_PLEX_TOKEN": "plex.token"}
    READ_ONLY = ("server.port",)
    SECRET_MAPS = ("ai.keys",)
    OPAQUE = ("ai.steps",)
    plex: PlexCfg = Field(default_factory=PlexCfg)
    ai: AICfg = Field(default_factory=AICfg)
    server: ServerCfg = Field(default_factory=ServerCfg)


def test_secrets_are_masked():
    cfg = AppConfig.parse(
        {"plex": {"url": "http://p", "token": "tok"}, "ai": {"keys": {"openai": "sk-1", "claude": ""}}}
    )
    m = cfg.masked()
    assert m["plex"] == {"url": "http://p", "token": MASK}
    assert m["ai"]["keys"] == {"openai": MASK}
    assert AppConfig().masked()["plex"]["token"] == ""  # an empty secret is not dressed up
    assert AppConfig.secret_paths() == ("plex.token",)


def test_merge_keeps_masked_secrets_and_applies_the_rest():
    cfg = AppConfig.parse({"plex": {"token": "tok"}, "ai": {"keys": {"openai": "sk-1", "x": "k"}}})
    new = cfg.merge_update(
        {
            "plex": {"url": "http://new", "token": MASK},
            "ai": {"keys": {"openai": MASK, "x": "", "claude": " c1 "}},
        }
    )
    assert new.plex.token == "tok" and new.plex.url == "http://new"
    assert new.ai.keys == {"openai": "sk-1", "claude": "c1"}
    assert new.merge_update({"plex": {"token": "other"}}).plex.token == "other"
    assert cfg.plex.url == ""  # the original is untouched


def test_merge_refuses_unknown_and_read_only_and_replaces_opaque():
    cfg = AppConfig()
    with pytest.raises(ConfigError, match="unknown setting 'plex.nope'"):
        cfg.merge_update({"plex": {"nope": 1}})
    with pytest.raises(ConfigError, match="server.port"):
        cfg.merge_update({"server": {"port": 1}})
    assert cfg.merge_update({"server": {"port": 7000}}).server.port == 7000  # unchanged is fine
    assert cfg.merge_update({"ai": {"steps": {"a": False}}}).ai.steps == {"a": False}
    with pytest.raises(ConfigError):
        cfg.merge_update({"server": {"port": "not a number"}})


def test_env_overrides_files_and_saves(tmp_path, monkeypatch):
    path = tmp_path / "config.yaml"
    AppConfig.parse({"plex": {"url": "http://p", "token": "from-file"}}).save(path)
    secret = tmp_path / "token.txt"
    secret.write_text("from-secret\n", encoding="utf-8")
    monkeypatch.setenv("TESTAPP_PLEX_TOKEN_FILE", str(secret))
    cfg = AppConfig.load(path)
    assert cfg.plex.token == "from-secret"
    cfg.merge_update({"plex": {"url": "http://q"}}).save(path)
    monkeypatch.delenv("TESTAPP_PLEX_TOKEN_FILE")
    again = AppConfig.load(path)
    assert again.plex.url == "http://q" and again.plex.token == "from-file"  # env value not written
    monkeypatch.setenv("TESTAPP_PLEX_TOKEN_FILE", str(tmp_path / "missing"))
    with pytest.raises(ConfigError, match="TESTAPP_PLEX_TOKEN_FILE"):
        AppConfig.load(path)


def test_bad_yaml_is_a_config_error(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("plex: [", encoding="utf-8")
    with pytest.raises(ConfigError, match="invalid YAML"):
        AppConfig.load(p)
    p.write_text("- a list", encoding="utf-8")
    with pytest.raises(ConfigError, match="mapping"):
        AppConfig.load(p)
    assert AppConfig.load(tmp_path / "missing.yaml") == AppConfig()


# -- fileio and logs --------------------------------------------------------------------


def test_atomic_write_keeps_a_backup_and_no_temp(tmp_path):
    p = tmp_path / "sub" / "f.json"
    atomic_write_json(p, {"a": 1})
    atomic_write(p, "new", backup=True)
    assert p.read_text(encoding="utf-8") == "new"
    assert '"a": 1' in (tmp_path / "sub" / "f.json.bak").read_text(encoding="utf-8")
    assert sorted(x.name for x in p.parent.iterdir()) == ["f.json", "f.json.bak"]


def test_logs_setup_is_idempotent(tmp_path):
    from marcarr.common import logs

    root = logging.getLogger()
    before = list(root.handlers)
    try:
        logs.setup(tmp_path, "testapp")
        logs.setup(tmp_path, "testapp")
        mine = [h for h in root.handlers if getattr(h, "_testapp_log", "")]
        assert sorted(h._testapp_log for h in mine) == ["console", "file"]
        logging.getLogger("testapp.x").warning("hello")
        for h in mine:
            h.flush()
        assert "hello" in (tmp_path / "testapp.log").read_text(encoding="utf-8")
    finally:
        for h in list(root.handlers):
            if h not in before:
                root.removeHandler(h)
                h.close()


# -- clients ----------------------------------------------------------------------------

PLEX = "http://plex.test:32400"


@responses.activate
def test_plex_sends_the_token_in_a_header_and_lists_sections():
    responses.get(
        f"{PLEX}/library/sections",
        json={"MediaContainer": {"Directory": [{"key": 1, "type": "movie", "title": "Films"}]}},
    )
    p = PlexClient(PLEX + "/", "tok")
    assert p.sections() == [{"key": "1", "type": "movie", "title": "Films"}]
    req = responses.calls[0].request
    assert req.headers["X-Plex-Token"] == "tok" and "tok" not in req.url


@responses.activate
def test_plex_find_in_section_wants_the_exact_title():
    responses.get(
        f"{PLEX}/library/sections/1/all",
        json={
            "MediaContainer": {
                "Metadata": [
                    {"title": "Snow Film 2", "ratingKey": "9"},
                    {"title": "snow film", "ratingKey": "7"},
                ]
            }
        },
    )
    p = PlexClient(PLEX, "tok")
    assert p.find_in_section("1", "Snow Film")["ratingKey"] == "7"
    assert p.find_in_section("1", "Rain") is None


@responses.activate
def test_plex_create_playlist_adds_items_in_order():
    responses.get(f"{PLEX}/", json={"MediaContainer": {"machineIdentifier": "abc"}})
    responses.post(f"{PLEX}/playlists", json={"MediaContainer": {"Metadata": [{"ratingKey": 55}]}})
    responses.put(f"{PLEX}/playlists/55/items", body="")
    p = PlexClient(PLEX, "tok")
    assert p.create_playlist("Cut", ["1", "2", "3"]) == "55"
    puts = [c.request for c in responses.calls if c.request.method == "PUT"]
    assert len(puts) == 2 and "%2Flibrary%2Fmetadata%2F2" in puts[0].url
    with pytest.raises(ClientError):
        p.create_playlist("Empty", [])


@responses.activate
def test_plex_retries_transient_errors_but_not_auth(monkeypatch):
    monkeypatch.setattr("marcarr.common.clients.base.time.sleep", lambda s: None)
    responses.get(f"{PLEX}/", status=503)
    responses.get(f"{PLEX}/", json={"MediaContainer": {"machineIdentifier": "abc"}})
    assert PlexClient(PLEX, "tok").identity()["machineIdentifier"] == "abc"
    responses.replace(responses.GET, f"{PLEX}/", status=401)
    with pytest.raises(ClientError, match="rejected the credentials") as exc:
        PlexClient(PLEX, "bad").identity()
    assert exc.value.status == 401


@responses.activate
def test_plex_labels_are_added_and_removed():
    responses.put(f"{PLEX}/library/metadata/5", body="")
    PlexClient(PLEX, "tok").set_labels("5", 1, ["marcarr:snow"], ["marcarr:rain"])
    url = responses.calls[0].request.url
    assert "label%5B0%5D.tag.tag=marcarr%3Asnow" in url and "tag-=marcarr%3Arain" in url


@responses.activate
def test_arr_clients():
    base = "http://radarr.test:7878"
    responses.get(f"{base}/api/v3/system/status", json={"version": "5"})
    responses.get(f"{base}/api/v3/tag", json=[{"id": 1, "label": "kids", "extra": 1}])
    responses.get(f"{base}/api/v3/movie", json=[{"id": 3}])
    r = RadarrClient(base, "key")
    assert isinstance(r, ArrClient)
    assert r.system_status() == {"version": "5"}
    assert r.tags() == [{"id": 1, "label": "kids"}]
    assert r.list_movies() == [{"id": 3}]
    assert responses.calls[0].request.headers["X-Api-Key"] == "key"
    s = SonarrClient("http://sonarr.test", "k")
    responses.get("http://sonarr.test/api/v3/episode", json=[{"id": 1}])
    assert s.episodes(4) == [{"id": 1}]
    assert "seriesId=4" in responses.calls[-1].request.url


def test_old_import_paths_still_work():
    from marcarr.clients.base import BaseClient as B1
    from marcarr.clients.plex import PlexClient as P1
    from marcarr.common.clients.base import BaseClient
    from marcarr.db import dumps
    from marcarr.errors import MarcarrError as E1
    from marcarr.jobs import HEAVY, lane_of
    from marcarr.jobs import JobStore as MJobStore

    assert P1 is PlexClient and B1 is BaseClient and E1 is MarcarrError
    assert lane_of("analyse") == "heavy" and "compare" in HEAVY and dumps({"a": 1}) == '{"a":1}'
    assert issubclass(MJobStore, JobStore)


@responses.activate
def test_plex_set_labels_adds_and_removes_only_ours():
    responses.put(f"{PLEX}/library/metadata/42", body="")
    PlexClient(PLEX, "tok").set_labels("42", 1, ["marcarr:snow", "marcarr:train"], ["marcarr:old"])
    from urllib.parse import parse_qs, urlsplit

    q = parse_qs(urlsplit(responses.calls[0].request.url).query)
    assert q["type"] == ["1"] and q["id"] == ["42"]
    assert q["label[0].tag.tag"] == ["marcarr:snow"] and q["label[1].tag.tag"] == ["marcarr:train"]
    assert q["label[].tag.tag-"] == ["marcarr:old"]


def test_old_imports_are_the_shared_classes():
    import marcarr
    from marcarr.clients.plex import PlexClient as OldPlex
    from marcarr.common.errors import MarcarrError
    from marcarr.errors import MarcarrError as OldError

    assert OldPlex is PlexClient and OldError is MarcarrError
    from pathlib import Path

    assert (Path(marcarr.__file__).parent / "py.typed").is_file()
