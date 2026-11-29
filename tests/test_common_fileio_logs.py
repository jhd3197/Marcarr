"""marcarr.common.fileio (Windows replace retry, read_json, hashes) and marcarr.common.logs
(file path, LOG_LEVEL, uvicorn, the live stream)."""

from __future__ import annotations

import hashlib
import logging
import os

import pytest

from marcarr.common import fileio, logs, redact


# -- fileio ----------------------------------------------------------------------------
@pytest.fixture
def windows(monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr(fileio, "_WINDOWS", True)
    monkeypatch.setattr(fileio.time, "sleep", slept.append)
    return slept


def _flaky_replace(monkeypatch, failures: int, exc: OSError):
    real = os.replace
    calls = {"n": 0}

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] <= failures:
            raise exc
        real(src, dst)

    monkeypatch.setattr(fileio.os, "replace", flaky)
    return calls


def test_replace_is_retried_while_windows_holds_the_file(tmp_path, monkeypatch, windows):
    calls = _flaky_replace(monkeypatch, 3, PermissionError(13, "Access is denied"))
    fileio.atomic_write(tmp_path / "a.json", "new")
    assert (tmp_path / "a.json").read_text(encoding="utf-8") == "new"
    assert calls["n"] == 4 and len(windows) == 3 and windows == sorted(windows)
    assert [p.name for p in tmp_path.iterdir()] == ["a.json"]  # no temp file left


def test_a_sharing_violation_is_retried_too(tmp_path, monkeypatch, windows):
    err = OSError(16, "in use")  # not a PermissionError: only winerror says so
    err.winerror = 32  # type: ignore[attr-defined]
    assert not isinstance(err, PermissionError)
    calls = _flaky_replace(monkeypatch, 1, err)
    fileio.write_text(tmp_path / "b.txt", "x")
    assert calls["n"] == 2


def test_replace_gives_up_and_cleans_its_temp_file(tmp_path, monkeypatch, windows):
    calls = _flaky_replace(monkeypatch, 99, PermissionError(13, "denied"))
    with pytest.raises(PermissionError):
        fileio.atomic_write(tmp_path / "c.txt", "x")
    assert calls["n"] == fileio.REPLACE_ATTEMPTS
    assert list(tmp_path.iterdir()) == []


def test_other_errors_and_other_systems_are_not_retried(tmp_path, monkeypatch):
    monkeypatch.setattr(fileio, "_WINDOWS", False)
    calls = _flaky_replace(monkeypatch, 99, PermissionError(13, "denied"))
    with pytest.raises(PermissionError):
        fileio.atomic_write(tmp_path / "d.txt", "x")
    assert calls["n"] == 1
    monkeypatch.setattr(fileio, "_WINDOWS", True)
    calls2 = _flaky_replace(monkeypatch, 99, FileNotFoundError(2, "gone"))
    with pytest.raises(FileNotFoundError):
        fileio.replace_file(tmp_path / "x", tmp_path / "y")
    assert calls2["n"] == 1


def test_read_json(tmp_path):
    good, bad, arr = tmp_path / "g.json", tmp_path / "b.json", tmp_path / "a.json"
    fileio.write_json(good, {"a": "é"})
    bad.write_text("{nope", encoding="utf-8")
    arr.write_text("[1, 2]", encoding="utf-8")
    assert fileio.read_json(good) == {"a": "é"}
    assert "é" in good.read_text(encoding="utf-8")
    assert fileio.read_json(bad) == {} and fileio.read_json(tmp_path / "missing") == {}
    assert fileio.read_json(None) == {} and fileio.read_json(arr) == {}
    assert fileio.read_json(arr, object_only=False) == [1, 2]
    assert fileio.read_json(bad, default=[]) == []


def test_sha256_and_inside(tmp_path):
    p = tmp_path / "f.bin"
    data = os.urandom(3 << 20)
    p.write_bytes(data)
    want = hashlib.sha256(data).hexdigest()
    assert fileio.sha256_file(p) == want == fileio.sha256_bytes(data)
    assert fileio.inside(p, [tmp_path]) and fileio.inside(tmp_path, [tmp_path])
    assert not fileio.inside(tmp_path.parent / "elsewhere", [tmp_path])


# -- logs ------------------------------------------------------------------------------
@pytest.fixture
def clean_root():
    root = logging.getLogger()
    before, level = list(root.handlers), root.level
    masks = dict(redact._logger_masks)
    yield root
    redact._logger_masks.clear()
    redact._logger_masks.update(masks)
    for h in list(root.handlers):
        root.removeHandler(h)
        if h not in before:
            h.close()
    for h in before:
        if h not in root.handlers:
            root.addHandler(h)
    root.setLevel(level)
    for name in logs.UVICORN_LOGGERS:
        lg = logging.getLogger(name)
        lg.filters.clear()
        lg.setLevel(logging.NOTSET)


def test_log_file_at_a_chosen_path(tmp_path, clean_root):
    target = tmp_path / "deep" / "app.log"
    logs.setup(None, "pathapp", path=target)
    logs.setup(None, "pathapp", path=target)
    files = [h for h in clean_root.handlers if getattr(h, "_pathapp_log", "") == "file"]
    assert len(files) == 1
    logging.getLogger("pathapp").warning("to the file")
    files[0].flush()
    assert "to the file" in target.read_text(encoding="utf-8")
    other = tmp_path / "other.log"
    logs.setup(None, "pathapp", path=other)
    files = [h for h in clean_root.handlers if getattr(h, "_pathapp_log", "") == "file"]
    assert [h.baseFilename for h in files] == [str(other.resolve())]


def test_level_order(monkeypatch, clean_root):
    monkeypatch.delenv("LVLAPP_LOG_LEVEL", raising=False)
    monkeypatch.setenv("LOG_LEVEL", "warning")
    assert logs.resolve_level("lvlapp") == logging.WARNING
    monkeypatch.setenv("LVLAPP_LOG_LEVEL", "ERROR")
    assert logs.resolve_level("lvlapp") == logging.ERROR
    assert logs.resolve_level("lvlapp", level="debug") == logging.DEBUG
    assert logs.resolve_level("lvlapp", verbose=True, level="ERROR") == logging.DEBUG
    monkeypatch.setenv("LOG_LEVEL", "nonsense")
    monkeypatch.delenv("LVLAPP_LOG_LEVEL")
    assert logs.resolve_level("lvlapp") == logging.INFO
    monkeypatch.setenv("LOG_LEVEL", "ERROR")
    assert logs.setup(None, "lvlapp") == logging.ERROR == clean_root.level


def test_uvicorn_is_folded_in(tmp_path, clean_root):
    for name in logs.UVICORN_LOGGERS:
        logging.getLogger(name).addHandler(logging.NullHandler())
        logging.getLogger(name).propagate = False
    logs.setup(tmp_path, "uviapp", uvicorn=True, level="INFO")
    for name in logs.UVICORN_LOGGERS:
        lg = logging.getLogger(name)
        assert lg.handlers == [] and lg.propagate
    assert logging.getLogger("uvicorn.access").level == logging.WARNING
    logs.fold_uvicorn(logging.DEBUG)
    assert logging.getLogger("uvicorn.access").level == logging.DEBUG
    logging.getLogger("uvicorn.error").warning('GET /x?api_key=supersecret123 "boom"')
    fh = next(h for h in clean_root.handlers if getattr(h, "_uviapp_log", "") == "file")
    fh.flush()
    text = (tmp_path / "uviapp.log").read_text(encoding="utf-8")
    assert "boom" in text and "supersecret123" not in text


def test_subscribe_streams_scrubbed_lines(clean_root):
    clean_root.setLevel(logging.DEBUG)
    redact.set_secrets(["hunter2-long-secret"])
    got: list[dict] = []
    stop = logs.subscribe(got.append)
    try:
        log = logging.getLogger("streamapp.x")
        log.debug("too quiet")
        log.info("token is %s", "hunter2-long-secret")
        stop()
        log.info("after stop")
    finally:
        redact.set_secrets([])
    assert [g["message"] for g in got] == ["token is ••••"]
    assert got[0]["level"] == "INFO" and got[0]["logger"] == "streamapp.x" and got[0]["at"]


def test_a_broken_or_logging_subscriber_cannot_hurt(clean_root):
    clean_root.setLevel(logging.INFO)
    seen: list[str] = []

    def chatty(line):
        seen.append(line["message"])
        logging.getLogger("streamapp").info("echo of %s", line["message"])  # no recursion

    def broken(line):
        raise RuntimeError("page closed")

    stop1, stop2 = logs.subscribe(chatty), logs.subscribe(broken)
    try:
        logging.getLogger("streamapp").info("one")
        logging.getLogger("streamapp").info("two")
    finally:
        stop1()
        stop2()
    assert seen == ["one", "two"]


def test_recent_lines(clean_root):
    clean_root.setLevel(logging.INFO)
    logs.clear_recent()
    for i in range(5):
        logging.getLogger("recentapp").info("line %d", i)
    logging.getLogger("recentapp").warning("warned")
    assert [x["message"] for x in logs.recent(3)] == ["line 3", "line 4", "warned"]
    assert [x["message"] for x in logs.recent(10, level="WARNING")] == ["warned"]
    assert logs.recent(0) == []


# -- round 4: modes, newline, format, env wins -------------------------------------------
@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_writes_follow_the_umask_and_keep_an_existing_mode(tmp_path):
    old = os.umask(0o022)
    try:
        new = tmp_path / "data.json"
        fileio.write_json(new, {"a": 1})
        assert new.stat().st_mode & 0o777 == 0o644
        new.chmod(0o640)
        fileio.write_json(new, {"a": 2})  # replaced, not recreated at the default
        assert new.stat().st_mode & 0o777 == 0o640
        os.umask(0o077)
        other = tmp_path / "other.txt"
        fileio.write_text(other, "x")
        assert other.stat().st_mode & 0o777 == 0o600
        os.umask(0o002)
        third = tmp_path / "third.bin"
        fileio.atomic_write(third, b"x")
        assert third.stat().st_mode & 0o777 == 0o664
    finally:
        os.umask(old)


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_an_explicit_mode_wins_and_config_stays_owner_only(tmp_path):
    from marcarr.common.config import ConfigBase

    p = tmp_path / "s.json"
    fileio.write_json(p, {"k": "v"}, mode=0o600)
    assert p.stat().st_mode & 0o777 == 0o600
    fileio.write_json(p, {"k": "w"}, mode=0o664)
    assert p.stat().st_mode & 0o777 == 0o664
    cfg = tmp_path / "config.yaml"
    ConfigBase().save(cfg)
    assert cfg.stat().st_mode & 0o777 == 0o600


def test_json_newline_is_optional(tmp_path):
    p = tmp_path / "a.json"
    fileio.write_json(p, {"a": 1}, indent=None)
    assert p.read_bytes().endswith(b"}\n")
    fileio.write_json(p, {"a": 1}, indent=None, newline=False)
    assert p.read_bytes() == b'{"a": 1}'
    fileio.atomic_write_json(p, [1], indent=None, newline=False)
    assert p.read_bytes() == b"[1]"
    fileio.atomic_write_json(p, [1], indent=None)
    assert p.read_bytes() == b"[1]\n"


def test_log_format_and_datefmt(tmp_path, clean_root):
    target = tmp_path / "f.log"
    logs.setup(None, "fmtapp", path=target, format="%(levelname)s|%(message)s")
    logging.getLogger("fmtapp").warning("hello")
    for h in clean_root.handlers:
        h.flush()
    assert "WARNING|hello" in target.read_text(encoding="utf-8")


def test_env_can_override_verbose(monkeypatch, clean_root):
    monkeypatch.delenv("ENVAPP_LOG_LEVEL", raising=False)
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    assert logs.resolve_level("envapp", verbose=True) == logging.DEBUG  # as before
    assert logs.resolve_level("envapp", verbose=True, env_wins=True) == logging.WARNING
    assert logs.resolve_level("envapp", level="ERROR", env_wins=True) == logging.WARNING
    monkeypatch.setenv("ENVAPP_LOG_LEVEL", "error")
    assert logs.resolve_level("envapp", verbose=True, env_wins=True) == logging.ERROR
    monkeypatch.delenv("ENVAPP_LOG_LEVEL")
    monkeypatch.delenv("LOG_LEVEL")
    assert logs.resolve_level("envapp", verbose=True, env_wins=True) == logging.DEBUG
    assert logs.resolve_level("envapp", env_wins=True) == logging.INFO
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    assert logs.setup(None, "envapp", verbose=True, env_wins=True) == logging.WARNING == clean_root.level


# -- round 5: default_mode must not mutate the process umask --------------------------------
@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_default_mode_does_not_call_os_umask(monkeypatch):
    old = os.umask(0o027)
    try:
        monkeypatch.setattr(os, "umask", lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("default_mode must not call os.umask")))
        assert fileio.default_mode() == 0o640
        assert fileio.current_umask() == 0o027
    finally:
        monkeypatch.undo()
        os.umask(old)


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_default_mode_tracks_a_changed_umask():
    old = os.umask(0o022)
    try:
        assert fileio.default_mode() == 0o644
        os.umask(0o077)
        assert fileio.default_mode() == 0o600
        os.umask(0o000)
        assert fileio.default_mode() == 0o666
    finally:
        os.umask(old)


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_default_mode_and_writes_are_safe_alongside_other_threads(tmp_path):
    """Writing and reading the default mode must not briefly set the umask to 0, which
    would leave a file another thread creates in that moment world-writable."""
    import stat
    import threading
    import time

    old = os.umask(0o022)
    bad: list[object] = []
    stop = threading.Event()

    def writer():
        ident = threading.get_ident()
        i = 0
        try:
            while not stop.is_set():
                fileio.atomic_write(tmp_path / f"w{ident}-{i}", b"x")
                if fileio.default_mode() != 0o644:
                    bad.append(("default_mode", fileio.default_mode()))
                    return
                i += 1
        except Exception as exc:  # noqa: BLE001 - report it after the join
            bad.append(("writer", type(exc).__name__, str(exc)))

    def prober():
        ident = threading.get_ident()
        i = 0
        try:
            while not stop.is_set():
                p = tmp_path / f"p{ident}-{i}"
                fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o666)
                mode = stat.S_IMODE(os.fstat(fd).st_mode)
                os.close(fd)
                if mode != 0o644:
                    bad.append(("probe", oct(mode)))
                    return
                i += 1
        except Exception as exc:  # noqa: BLE001
            bad.append(("prober", type(exc).__name__, str(exc)))

    threads = [threading.Thread(target=writer) for _ in range(4)]
    threads += [threading.Thread(target=prober) for _ in range(4)]
    for t in threads:
        t.start()
    time.sleep(0.4)
    stop.set()
    for t in threads:
        t.join(5)
        assert not t.is_alive()
    try:
        assert bad == []
    finally:
        os.umask(old)



# -- round 5: WARN aliases, parse hook, mask, stream, replace -------------------------------
def test_warn_and_aliases_are_accepted(monkeypatch):
    assert logs.parse_level("WARN") == logging.WARNING
    assert logs.parse_level("warn") == logging.WARNING
    assert logs.parse_level("ERR") == logging.ERROR
    assert logs.parse_level("FATAL") == logging.CRITICAL
    assert logs.parse_level("CRIT") == logging.CRITICAL
    assert logs.parse_level("nope") is None
    assert logs.parse_level(logging.DEBUG) == logging.DEBUG
    monkeypatch.setenv("LOG_LEVEL", "WARN")
    monkeypatch.delenv("ALIASAPP_LOG_LEVEL", raising=False)
    assert logs.resolve_level("aliasapp") == logging.WARNING


def test_a_level_parser_hook_runs_before_the_built_in_names(monkeypatch):
    def parse(raw: str):
        if raw.lower() == "trace":
            return 5
        return None

    assert logs.parse_level("trace", parse=parse) == 5
    assert logs.parse_level("WARN", parse=parse) == logging.WARNING  # fall through
    monkeypatch.setenv("HOOKAPP_LOG_LEVEL", "trace")
    assert logs.resolve_level("hookapp", parse=parse) == 5
    assert logs.setup(None, "hookapp", parse_level=parse, stream=False) == 5


def test_stream_can_be_skipped_and_replace_swaps_root_handlers(tmp_path, clean_root):
    extra = logging.StreamHandler()
    clean_root.addHandler(extra)
    logs.setup(None, "rplapp", path=tmp_path / "a.log", stream=False, replace=True)
    kinds = [type(h).__name__ for h in clean_root.handlers]
    assert extra not in clean_root.handlers
    assert "StreamHandler" in kinds  # the console handler
    assert not any(isinstance(h, logs._StreamHandler) for h in clean_root.handlers)
    assert logs.recent() == []  # no hub yet
    # subscribe still works: it adds the hub
    stop = logs.subscribe(lambda line: None)
    try:
        assert any(isinstance(h, logs._StreamHandler) for h in clean_root.handlers)
    finally:
        stop()


def test_the_redaction_mask_is_configurable(tmp_path, clean_root, monkeypatch):
    from marcarr.common import redact

    monkeypatch.setattr(redact, "_mask", redact.MASK)
    target = tmp_path / "m.log"
    redact.add_secrets(["supersecret-token"])
    logs.setup(None, "mskapp", path=target, mask="***")
    logging.getLogger("mskapp").error("got supersecret-token")
    for h in clean_root.handlers:
        h.flush()
    text = target.read_text(encoding="utf-8")
    assert "supersecret-token" not in text and "***" in text
    assert "••••" not in text
    assert redact.scrub("supersecret-token") == "***"  # setup also sets the default
    redact.set_mask(None)
    assert redact.scrub("supersecret-token") == "••••"
    redact.set_secrets([])

# -- round 6: unknown_level, per-logger mask, subscribe at= and handler_class ------------
def test_unknown_level_is_returned_for_an_unrecognized_name(monkeypatch, clean_root):
    assert logs.parse_level("nope") is None
    assert logs.parse_level("nope", unknown_level=logging.INFO) == logging.INFO
    assert logs.parse_level("WARN", unknown_level=logging.ERROR) == logging.WARNING
    assert logs.parse_level("", unknown_level=logging.INFO) is None
    assert logs.parse_level(None, unknown_level=logging.INFO) is None
    monkeypatch.setenv("FALLAPP_LOG_LEVEL", "nope")
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    assert logs.resolve_level("fallapp") == logging.INFO  # skipped, then the default
    assert logs.resolve_level("fallapp", unknown_level=logging.ERROR) == logging.ERROR
    assert logs.setup(None, "fallapp", stream=False, unknown_level=logging.ERROR) == logging.ERROR


def test_a_per_logger_mask_does_not_change_the_process_default(tmp_path, clean_root, monkeypatch):
    monkeypatch.setattr(redact, "_mask", redact.MASK)
    redact._logger_masks.clear()
    redact.add_secrets(["supersecret-token"])
    try:
        target = tmp_path / "m.log"
        logs.setup(None, "mskapp", path=target, stream=False)
        logs.set_mask("***", logger="mskapp.child")
        assert logs.set_mask("***", logger="mskapp.child") == "***"
        logging.getLogger("mskapp.child.deep").error("got supersecret-token")
        logging.getLogger("otherapp").error("got supersecret-token")
        for h in clean_root.handlers:
            h.flush()
        text = target.read_text(encoding="utf-8")
        assert text.count("***") >= 1 and "••••" in text
        assert "supersecret-token" not in text
        assert redact.scrub("supersecret-token") == "••••"  # process default unchanged
        logs.set_mask(None, logger="mskapp.child")
        logging.getLogger("mskapp.child").error("again supersecret-token")
        for h in clean_root.handlers:
            h.flush()
        assert "••••" in (tmp_path / "m.log").read_text(encoding="utf-8")
    finally:
        logs.set_mask(None, logger="mskapp.child")
        redact.set_mask(None)
        redact.set_secrets([])


def test_set_mask_without_a_logger_is_still_the_global_default():
    try:
        assert logs.set_mask("+++") == "+++"
        assert redact.current_mask() == "+++"
        assert redact.scrub("sk-proj-abcdefghijk") == "+++"
    finally:
        logs.set_mask(None)
        assert redact.current_mask() == redact.MASK


def test_subscribe_can_drop_at_and_use_a_custom_handler(clean_root):
    clean_root.setLevel(logging.INFO)
    logs.clear_recent()
    got_full: list[dict] = []
    got_plain: list[dict] = []

    class Tagged(logs.StreamHandler):
        def line_for(self, record):
            line = super().line_for(record)
            line["tag"] = "custom"
            return line

    stop_full = logs.subscribe(got_full.append)
    try:
        logging.getLogger("streamapp").info("one")
        assert got_full and "at" in got_full[0] and set(got_full[0]) >= {"at", "level", "logger", "message"}
        assert "tag" not in got_full[0]
    finally:
        stop_full()

    # a different handler class replaces the hub
    stop_plain = logs.subscribe(got_plain.append, at=False, handler_class=Tagged)
    try:
        logging.getLogger("streamapp").info("two")
        assert got_plain and "at" not in got_plain[0]
        assert got_plain[0]["message"] == "two" and got_plain[0]["tag"] == "custom"
        recent = logs.recent(1)
        assert "at" in recent[0] and recent[0]["tag"] == "custom"
        assert "at" not in logs.recent(1, at=False)[0]
    finally:
        stop_plain()

    with pytest.raises(TypeError, match="StreamHandler"):
        logs.subscribe(lambda line: None, handler_class=logging.StreamHandler)  # type: ignore[arg-type]
