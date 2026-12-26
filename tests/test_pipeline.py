"""The steps on a real (generated) video, states and staleness."""

from __future__ import annotations

import inspect
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from marcarr import states as stmod
from marcarr.pipeline import apply_edits, merge_flashes


def test_merge_flashes() -> None:
    assert merge_flashes([(0, 5), (5, 5.2), (5.2, 9)]) == [(0, 5.2), (5.2, 9)]
    assert merge_flashes([(0, 0.1), (0.1, 4)]) == [(0, 4)]


def test_apply_edits_cut_and_join() -> None:
    scenes = [{"start": 0, "end": 10, "shots": 2}, {"start": 10, "end": 20, "shots": 1}]
    out = apply_edits(scenes, [{"kind": "join", "at": 10}, {"kind": "cut", "at": 15}])
    assert [(s["start"], s["end"]) for s in out] == [(0, 15), (15, 20)]
    assert out[0]["manual"]


def test_steps_on_a_real_video(core, analysed) -> None:
    info = stmod.step_info(core.store.step_rows(analysed), core.cfg, core.caps())
    assert info["shots"]["state"] == "done"
    assert info["subtitles"]["state"] == "done"
    assert info["scenes"]["state"] == "done"
    assert info["signals"]["state"] == "done"
    assert info["tags"]["state"] == "off"  # no AI configured
    shots = core.store.result(analysed, "shots")["shots"]
    assert len(shots) == 3  # three sources, two cuts
    lines = core.store.result(analysed, "subtitles")["lines"]
    assert [ln["text"] for ln in lines][0].startswith("Merry Christmas")


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
def test_cuts_between_dark_shots_are_found(core, tmp_path) -> None:
    """Three dark pictures, two seconds each, with a lightning flash in the second."""
    from prompture.media.understand import detect_shots

    if "faint_threshold" not in inspect.signature(detect_shots).parameters:
        pytest.skip("the installed Prompture cannot find faint cuts yet")
    dark = "format=yuv420p,lutyuv=y='16+(val-16)/8':u='128+(val-128)/8':v='128+(val-128)/8'"
    flash = "lutyuv=y='16+(val-16)*2':enable='between(t,1,1.1)'"
    size = "size=320x180:rate=24:duration=2"
    clip = tmp_path / "dark.mkv"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y",
         "-f", "lavfi", "-i", f"testsrc2={size}",
         "-f", "lavfi", "-i", f"smptebars={size}",
         "-f", "lavfi", "-i", f"testsrc={size}",
         "-filter_complex",
         f"[0:v]{dark}[a];[1:v]{dark},{flash}[b];[2:v]{dark}[c];[a][b][c]concat=n=3:v=1:a=0[v]",
         "-map", "[v]", "-c:v", "ffv1", str(clip)],
        check=True, timeout=120)
    core.store.upsert_title({"id": "movie:tmdb:2", "type": "movie", "name": "Dark Film",
                             "sort_name": "dark film", "year": 2020, "tmdb_id": 2})
    vid = core.library.add_file("movie:tmdb:2", str(clip))
    core.pipeline.submit(vid, ["shots"])
    core.worker.run_pending("heavy")
    doc = core.store.result(vid, "shots")
    assert [round(a, 1) for a, _b in doc["shots"]] == [0.0, 2.0, 4.0]
    assert doc["faint_threshold"] == 0.03


def test_rerunning_an_input_makes_dependents_stale(core, analysed) -> None:
    core.pipeline.submit(analysed, ["subtitles"])
    # scenes and signals read subtitles: they were queued along with it
    rows = core.store.step_rows(analysed)
    assert rows["scenes"]["state"] == "queued"
    core.worker.run_pending("heavy")
    info = stmod.step_info(core.store.step_rows(analysed), core.cfg, core.caps())
    assert info["scenes"]["state"] == "done"
    # rerun only subtitles by hand: scenes becomes stale
    core.store.set_step(analysed, "subtitles", finished_at="2099-01-01T00:00:00")
    info = stmod.step_info(core.store.step_rows(analysed), core.cfg, core.caps())
    assert info["scenes"]["state"] == "rerun"


def test_same_file_is_the_same_video(core, analysed, film) -> None:
    again = core.library.add_file("movie:tmdb:1", str(film))
    assert again == analysed


def test_tagging_with_a_fake_model(core, analysed, monkeypatch) -> None:
    """The tags step end to end with the model calls replaced."""
    from marcarr import config as cfgmod
    from marcarr.stages import label

    core.save_config(cfgmod.merge_update(core.cfg, {"ai": {"enabled": True, "model": "fake/model"}}))
    scenes = core.store.result(analysed, "scenes")["scenes"]
    first = scenes[0]

    def read(cfg, doc, title, tags, cast, cancel=None, progress=None):
        return [{"start": first["start"], "end": first["end"], "tags": ["christmas"], "people": ["Mira"],
                 "why": "they say Merry Christmas", "confidence": 0.6}]

    def look(cfg, sheet, title, cand, tags, cast, signals=None):
        return SimpleNamespace(match=True, tags=["christmas", "snow"], seen=["Christmas tree", "snow"],
                               people=["Mira"], summary="Presents by the tree", confidence=0.8,
                               first_tile=1, last_tile=6)

    monkeypatch.setattr(label, "read", read)
    monkeypatch.setattr(label, "look", look)
    monkeypatch.setattr("marcarr.stages.tagger.text_pass", lambda *a, **k: [])
    core.pipeline.submit(analysed, ["tags"])
    core.worker.run_pending("heavy")
    rows = core.store.step_rows(analysed)
    assert rows["tags"]["state"] == "done", rows["tags"]["detail"]
    tags = core.store.tags(video=analysed)
    names = {t["tag"] for t in tags}
    assert "christmas" in names
    xmas = next(t for t in tags if t["tag"] == "christmas")
    assert xmas["status"] == "proposed"
    assert xmas["people"] == ["mira-vale"]
    heard = xmas["evidence"]["heard"][0]
    assert "Merry Christmas" in heard["text"]
    assert heard["at"] == 2.0  # the subtitle line that said it
    seen = xmas["evidence"]["seen"][0]
    assert seen["text"] == "Christmas tree" and first["start"] <= seen["at"] <= first["end"]
    # a dropped tag is not proposed again on a rerun
    core.store.update_tag(xmas["id"], status="rejected")
    core.pipeline.submit(analysed, ["tags"])
    core.worker.run_pending("heavy")
    again = [t for t in core.store.tags(video=analysed) if t["tag"] == "christmas"]
    assert [t["status"] for t in again] == ["rejected"]


# -- the tag list ----------------------------------------------------------------------
def test_families_of_the_tag_list() -> None:
    from marcarr import config as cfgmod
    from marcarr import views
    from marcarr.stages import vocab

    data = vocab.load()
    fams = vocab.families()
    assert data["version"] == 2
    assert fams[:3] == ["occasion", "weather", "time"] and len(fams) == 11
    assert tuple(fams) == cfgmod.FAMILIES
    assert set(views.FAMILY_NAMES) == set(fams)
    assert views.FAMILY_NAMES["time"] == "Time of day"
    assert {t["family"] for t in data["tags"]} == set(fams)
    family = {t["id"]: t["family"] for t in data["tags"]}
    assert len(family) == len(data["tags"]) == 137  # ids are unique
    assert {family[x] for x in ("night", "sunrise", "sunset", "full-moon")} == {"time"}
    assert family["magic"] == "element"
    assert vocab.name("chase") == "Foot or animal chase"
    assert family["car"] == family["living-room"] == "place"
    assert {"phone-call", "argument", "apology", "crying", "concert"} <= set(family)
    cfgmod.TagsCfg(families_off=["time"])  # the settings accept the new family


def test_cues_of_the_tag_list() -> None:
    """Objective tags say what to look for; a tag with see cues is only kept when one is seen."""
    from marcarr.stages import label, vocab

    for t in vocab.content_tags():
        cues = t.get("cues") or {}
        see, hear = cues.get("see") or [], cues.get("hear") or []
        if t["family"] == "mood":
            assert not cues, t["id"]
            continue
        if t["id"] != "montage":
            assert hear, t["id"]
        assert all(w and w == w.strip() for w in [*see, *hear]), t["id"]
        # strong language is heard, not seen: see cues would make it impossible to keep
        visible = t["family"] in {"weather", "time", "place", "creature", "action", "content"}
        if visible and t["id"] != "strong-language":
            assert len(see) >= 4, t["id"]
        if not see:
            assert label.cue_seen(t, [])
            continue
        for cue in see:  # the model names a cue in the list's words, or wraps it in its own
            assert label.cue_seen(t, [cue]), (t["id"], cue)
            assert label.cue_seen(t, [f"{cue} in the background"]), (t["id"], cue)
        assert not label.cue_seen(t, []), t["id"]
        assert not label.cue_seen(t, ["a plain grey wall", "end credits"]), t["id"]
    rain = vocab.get("rain")
    assert label.cue_seen(rain, ["rain"]) and label.cue_seen(rain, ["people under umbrellas"])
    assert not label.cue_seen(rain, ["two people talking in a kitchen"])
    # a word of a cue is not the cue: the bidirectional match let these through
    christmas, halloween = vocab.get("christmas"), vocab.get("halloween")
    assert not label.cue_seen(christmas, ["snow"])
    assert not label.cue_seen(halloween, ["bats"])
    assert not label.cue_seen(christmas, ["tree"])
    assert not label.cue_seen(rain, ["drops"]) and not label.cue_seen(rain, ["a window"])
    # every occasion's hint says what alone is not the occasion
    for t in vocab.content_tags():
        if t["family"] == "occasion" and t["id"] not in {"party", "concert"}:
            assert "alone" in t["hint"], t["id"]
    doc = {"lines": [{"start": 5.0, "end": 7.0, "text": "I'm so sorry, it was my fault."}]}
    assert set(label.cue_hits(doc, vocab.content_tags())) == {"apology"}


def test_keyword_tags() -> None:
    from marcarr.stages import label, vocab

    words = ["Christmas", "boarding school", "full moon"]
    assert label.keyword_tags(words, vocab.content_tags()) == ["christmas", "full-moon"]


def test_measured_signals_line() -> None:
    from marcarr.stages import label, vocab

    signals = {"signals": {"dark": [[0, 40]], "loud": [[50, 53]], "still": [[58, 60]],
                           "dialogue": [[200, 300]]}}
    assert label.measured(signals, 0, 60) == ["loud", "dark"]  # still: 2 s of 60 is not enough
    assert label.measured(signals, 100, 160) == []
    assert label.measured(None, 0, 60) == []
    sheet = SimpleNamespace(legend=lambda: "1 0:00:05")
    cand = {"start": 0, "end": 60, "tags": ["night"], "why": "they whisper"}
    tags = [vocab.get("night")]
    assert "Measured: loud, dark\n" in label.look_prompt(sheet, "Film", cand, tags, [], signals)
    assert "Measured" not in label.look_prompt(sheet, "Film", cand, tags, [], None)
    assert "Measured" in label.LOOK_SYSTEM and "never" in label.LOOK_SYSTEM


def _fake_tagging(core, analysed, monkeypatch, look_tags, seen, keywords=None, sent=None,
                  closely=None, texts=None):
    """Run the tags step with the models replaced; returns the look calls and TMDB calls.
    *sent* collects the tag list each dialogue read was given, *texts* the tags of
    the focused dialogue reads; *closely* is the search_closely setting."""
    from marcarr import config as cfgmod
    from marcarr.stages import cast, label

    update = {"ai": {"enabled": True, "model": "fake/model", "auto_accept": 0.5},
              "tags": {"search_closely": list(closely or [])}}
    if keywords is not None:
        update["catalogues"] = {"tmdb_api_key": "test-key"}
    core.save_config(cfgmod.merge_update(core.cfg, update))
    first = core.store.result(analysed, "scenes")["scenes"][0]
    looks = []
    fetched = []

    def read(cfg, doc, title, tags, cast, cancel=None, progress=None):
        if sent is not None:
            sent.append(list(tags))
        return [{"start": first["start"], "end": first["end"], "tags": look_tags[:1], "people": [],
                 "why": "", "confidence": 0.9}]

    def look(cfg, sheet, title, cand, tags, cast, signals=None):
        ids = [t["id"] for t in tags]
        looks.append({"cand": cand, "ids": ids})
        return SimpleNamespace(match=True, tags=[t for t in look_tags if t in ids], seen=seen,
                               people=[], summary="", confidence=0.9, first_tile=1, last_tile=6)

    def fetch_keywords(key, tmdb_id, session=None):
        fetched.append((key, tmdb_id))
        return list(keywords or [])

    monkeypatch.setattr(label, "read", read)
    monkeypatch.setattr(label, "look", look)
    monkeypatch.setattr(cast, "fetch_keywords", fetch_keywords)
    def text_pass(cfg, doc, title, tag, meaning, cast):
        if texts is not None:
            texts.append(tag)
        return []

    monkeypatch.setattr("marcarr.stages.tagger.text_pass", text_pass)
    core.pipeline.submit(analysed, ["tags"])
    core.worker.run_pending("heavy")
    rows = core.store.step_rows(analysed)
    assert rows["tags"]["state"] == "done", rows["tags"]["detail"]
    return looks, fetched


def test_search_closely_looks_only_near_what_is_said(core, analysed, monkeypatch) -> None:
    """A tag picked in Settings is looked for in the scenes around a line that names
    it (the film says "Merry Christmas" at 0:02), not in every scene of the film, and
    the look is told it is a focused search."""
    looks, _ = _fake_tagging(core, analysed, monkeypatch, ["snow"], ["snow on the ground"],
                             closely=["christmas", "halloween"])
    close = [c for c in looks if c["cand"].get("look_for")]
    assert close and all(c["ids"] == ["christmas"] for c in close)
    assert all(c["cand"]["found_by"] == "search-closely-scene" and c["cand"]["focus"] == "christmas"
               for c in close)
    hit = [c for c in looks if c["cand"].get("found_by") == "hear-hit"]
    assert hit and hit[0]["cand"]["confidence"] == 0.4  # "Merry Christmas" is specific


def test_the_look_never_adds_an_occasion(core, analysed, monkeypatch) -> None:
    """Snow seen on a sheet proposed for snow doesn't make it Christmas, and each
    proposal keeps which pass found it."""
    _fake_tagging(core, analysed, monkeypatch, ["snow", "christmas"], ["snow on the ground", "Christmas tree"])
    rows = {t["tag"]: t for t in core.store.tags(video=analysed)}
    # proposed by the dialogue: snow; christmas only added by the look, so dropped from
    # the main pass. The focused look around "Merry Christmas" proposes it and keeps it.
    assert rows["snow"]["found_by"] == "dialogue"
    assert rows["christmas"]["found_by"] == "hear-hit"


def test_subjective_tags_are_never_auto_accepted(core, analysed, monkeypatch) -> None:
    _fake_tagging(core, analysed, monkeypatch, ["snow", "happy", "goodbye"], ["snow on the ground"])
    status = {t["tag"]: t["status"] for t in core.store.tags(video=analysed)}
    assert status["snow"] == "accepted"  # 0.9 sure, auto_accept 0.5
    assert status["happy"] == "proposed"  # mood
    assert status["goodbye"] == "proposed"  # beat


def test_a_tag_with_see_cues_needs_one_seen(core, analysed, monkeypatch) -> None:
    _fake_tagging(core, analysed, monkeypatch, ["rain", "happy"], ["two people talking"])
    assert {t["tag"] for t in core.store.tags(video=analysed)} == {"happy"}


def test_tmdb_keywords_join_the_close_search(core, analysed, monkeypatch) -> None:
    texts: list[str] = []
    looks, fetched = _fake_tagging(core, analysed, monkeypatch, ["snow"], ["snow on the ground"],
                                   keywords=["halloween", "boarding school"], texts=texts)
    assert fetched == [("test-key", 1)]
    assert core.store.kv("keywords:movie:tmdb:1") == ["halloween", "boarding school"]
    # the keyword gets its focused dialogue read...
    assert texts == ["halloween", "christmas"]  # and christmas, which the film says
    # ...but nobody says Halloween, so no scene is looked at for it
    assert not [c for c in looks if c["cand"].get("look_for")]
    # a rerun reads the kept keywords instead of asking TMDB again
    core.pipeline.submit(analysed, ["tags"])
    core.worker.run_pending("heavy")
    assert len(fetched) == 1



def test_unreachable_video_keeps_existing_tag_proposals(core, analysed, monkeypatch, tmp_path) -> None:
    """If the video file cannot be read, a retag must leave the previous AI
    proposals in place. Dropping them at the start of the step used to wipe a
    title when the file was on an unreachable NAS share."""
    from marcarr import config as cfgmod
    from marcarr.stages import label

    core.save_config(cfgmod.merge_update(core.cfg, {"ai": {"enabled": True, "model": "fake/model"}}))
    first = core.store.result(analysed, "scenes")["scenes"][0]

    def read(cfg, doc, title, tags, cast, cancel=None, progress=None):
        return [{"start": first["start"], "end": first["end"], "tags": ["christmas"], "people": [],
                 "why": "they say Merry Christmas", "confidence": 0.6}]

    def look(cfg, sheet, title, cand, tags, cast, signals=None):
        return SimpleNamespace(match=True, tags=["christmas"], seen=["Christmas tree"],
                               people=[], summary="", confidence=0.8, first_tile=1, last_tile=6)

    monkeypatch.setattr(label, "read", read)
    monkeypatch.setattr(label, "look", look)
    monkeypatch.setattr("marcarr.stages.tagger.text_pass", lambda *a, **k: [])
    core.pipeline.submit(analysed, ["tags"])
    core.worker.run_pending("heavy")
    assert core.store.step_rows(analysed)["tags"]["state"] == "done"
    before = core.store.tags(video=analysed, status="proposed", source="ai")
    assert before
    ids = {t["id"] for t in before}

    # The job checks Path.is_file() before the tags step runs. A missing path
    # never reaches run_tagging. A file that exists but cannot be decoded does,
    # which is the case that used to drop proposals first (a stale or empty
    # NAS mount, a file ffmpeg cannot read).
    broken = tmp_path / "nas" / "film.mp4"
    broken.parent.mkdir(parents=True)
    broken.write_bytes(b"not a video")
    core.store.db.execute("UPDATE videos SET path = ? WHERE id = ?", (str(broken), analysed))
    core.pipeline.submit(analysed, ["tags"])
    core.worker.run_pending("heavy")
    rows = core.store.step_rows(analysed)
    assert rows["tags"]["state"] == "failed", rows["tags"]["detail"]
    after = core.store.tags(video=analysed, status="proposed", source="ai")
    assert {t["id"] for t in after} == ids


def test_successful_tags_rerun_replaces_proposals(core, analysed, monkeypatch) -> None:
    """A finished rerun still replaces old AI proposals rather than stacking a
    second copy of each one."""
    from marcarr import config as cfgmod
    from marcarr.stages import label

    core.save_config(cfgmod.merge_update(core.cfg, {"ai": {"enabled": True, "model": "fake/model"}}))
    first = core.store.result(analysed, "scenes")["scenes"][0]

    def read(cfg, doc, title, tags, cast, cancel=None, progress=None):
        return [{"start": first["start"], "end": first["end"], "tags": ["christmas"], "people": [],
                 "why": "they say Merry Christmas", "confidence": 0.6}]

    def look(cfg, sheet, title, cand, tags, cast, signals=None):
        return SimpleNamespace(match=True, tags=["christmas"], seen=["Christmas tree"],
                               people=[], summary="", confidence=0.8, first_tile=1, last_tile=6)

    monkeypatch.setattr(label, "read", read)
    monkeypatch.setattr(label, "look", look)
    monkeypatch.setattr("marcarr.stages.tagger.text_pass", lambda *a, **k: [])
    core.pipeline.submit(analysed, ["tags"])
    core.worker.run_pending("heavy")
    first_rows = core.store.tags(video=analysed, source="ai")
    first_ids = {t["id"] for t in first_rows}
    assert first_ids
    core.pipeline.submit(analysed, ["tags"])
    core.worker.run_pending("heavy")
    assert core.store.step_rows(analysed)["tags"]["state"] == "done"
    second = core.store.tags(video=analysed, source="ai")
    assert second
    assert {t["id"] for t in second}.isdisjoint(first_ids)
    keys = [(t["tag"], t["start"], t["end"]) for t in second]
    assert len(keys) == len(set(keys))
    assert {t["tag"] for t in second} == {t["tag"] for t in first_rows}


# -- custom tags in the tags step ------------------------------------------------------
def test_custom_tags_reach_the_model(core, analysed, monkeypatch) -> None:
    """The model's tag list holds the custom tags that apply to the title; one it
    proposes lands as a proposal however sure the model is."""
    from marcarr import config as cfgmod
    from marcarr import tagging
    from marcarr.stages import label

    store = core.store
    store.upsert_title({"id": "movie:tmdb:2", "type": "movie", "name": "Other Film", "sort_name": "other film"})
    store.add_custom_tag("Catchphrase", hint="Someone says the line", hear="merry christmas")
    store.add_custom_tag("Red scarf", family="place", see=["red scarf"], title_id="movie:tmdb:1")
    store.add_custom_tag("Elsewhere", title_id="movie:tmdb:2")
    store.add_custom_tag("Moody", family="mood")
    store.add_custom_tag("Gone", hear="snow")
    store.update_custom_tag("gone", retired=True)
    core.save_config(cfgmod.merge_update(core.cfg, {"tags": {"families_off": ["mood"]}}))

    film = store.title("movie:tmdb:1")
    listed = {t["id"]: t["family"] for t in tagging.custom_tags(core, film)}
    # library-wide and this film's; not another film's, a family that is off, or a retired one
    assert listed == {"catchphrase": "custom", "red-scarf": "place"}
    store.upsert_title({"id": "show:tvdb:9", "type": "show", "name": "Night Shift", "sort_name": "night shift"})
    episode = {"id": "episode:tvdb:9:s01e01", "parent_id": "show:tvdb:9"}
    store.add_custom_tag("Show gag", title_id="show:tvdb:9")
    assert "show-gag" in {t["id"] for t in tagging.custom_tags(core, episode)}  # an episode of its show
    assert "show-gag" not in {t["id"] for t in tagging.custom_tags(core, film)}

    sent: list[list[dict]] = []
    looks, _ = _fake_tagging(core, analysed, monkeypatch, ["catchphrase", "red-scarf", "snow", "elsewhere"],
                             ["snow on the ground"], sent=sent)
    ids = [t["id"] for t in sent[0]]
    assert "catchphrase" in ids and "red-scarf" in ids and "snow" in ids
    assert not {"elsewhere", "moody", "gone", "show-gag", "happy"} & set(ids)
    # the reply schema accepts the custom ids and the list groups them for the model
    moments, _ = label.schemas(ids)
    assert moments(moments=[{"window": 0, "start": "0:00:01", "end": "0:00:05", "tags": ["catchphrase"]}])
    text = label.list_text(sent[0])
    assert "[custom]\ncatchphrase: Someone says the line (hear: merry christmas)" in text
    assert "red-scarf: " in text.split("[place]")[1].split("[")[0]
    assert all("elsewhere" not in c["ids"] for c in looks)

    rows = {t["tag"]: t for t in store.tags(video=analysed)}
    assert rows["snow"]["status"] == "accepted"  # 0.9 sure, auto_accept 0.5
    assert rows["catchphrase"]["status"] == "proposed"  # a custom tag is never auto-accepted
    # its hear cue, like a bundled one
    assert {"text": "Merry Christmas", "at": 2.0} in rows["catchphrase"]["evidence"]["heard"]
    assert "red-scarf" not in rows and "elsewhere" not in rows  # a see cue nobody saw; not this film's


def test_a_custom_tag_with_a_family_is_never_auto_accepted(core, analysed, monkeypatch) -> None:
    core.store.add_custom_tag("Red scarf", family="place", see=["red scarf"])
    _fake_tagging(core, analysed, monkeypatch, ["red-scarf", "snow"], ["a red scarf", "snow on the ground"])
    status = {t["tag"]: t["status"] for t in core.store.tags(video=analysed)}
    assert status == {"red-scarf": "proposed", "snow": "accepted"}



def test_one_job_per_video_at_a_time(core, analysed) -> None:
    first = core.pipeline.submit(analysed, ["signals"])
    core.jobs.update(first["job"], status="running")
    core.pipeline.submit(analysed, ["cast"])
    assert core.jobs.next_queued("heavy") is None  # waits for the running one
    core.jobs.update(first["job"], status="done")
    assert core.jobs.next_queued("heavy") is not None


def test_a_finished_job_leaves_other_jobs_steps_queued(core, analysed) -> None:
    first = core.pipeline.submit(analysed, ["signals"])
    core.pipeline.submit(analysed, ["cast"])
    job = core.jobs.get(first["job"])
    core.jobs.update(job["id"], status="cancelled")
    core.pipeline.finished(core.jobs.get(job["id"]))
    rows = core.store.step_rows(analysed)
    assert rows["cast"]["state"] == "queued"
    assert rows["signals"]["state"] == "done"


def test_reasoning_models_get_room_and_effort(monkeypatch) -> None:
    from types import SimpleNamespace

    from marcarr import ai
    from marcarr.config import AICfg

    cfg = AICfg(enabled=True, model="openai/gpt-5-mini")
    monkeypatch.setattr(ai, "capabilities", lambda m: SimpleNamespace(is_reasoning=True, max_output_tokens=128000))
    opts = ai.call_options(cfg, cfg.model, 4096)
    assert opts["effort"] == "low" and opts["max_tokens"] >= ai.REASONING_ROOM
    monkeypatch.setattr(ai, "capabilities", lambda m: SimpleNamespace(is_reasoning=False, max_output_tokens=16384))
    assert "effort" not in ai.call_options(cfg, "openai/gpt-4o", 4096)
