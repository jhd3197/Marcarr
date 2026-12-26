"""The tagging eval: scenes behind false Christmases and Halloweens found in a real
library, and the true ones next to them, run through the whole tags step with the
models replaced by the replies in ``fixtures/tagging_eval.json``. No media is read
and no model is called."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

CASES = json.loads((Path(__file__).parent / "fixtures" / "tagging_eval.json").read_text(encoding="utf-8"))


def _doc(case):
    scenes = [{"id": f"s{i}", "start": float(a), "end": float(b), "shots": 1}
              for i, (a, b) in enumerate(case["scenes"])]
    return {"scenes": scenes, "shots": [[s["start"], s["end"]] for s in scenes],
            "lines": [{"start": float(a), "end": float(b), "text": t} for a, b, t in case["lines"]],
            "duration": float(case["scenes"][-1][1])}


def _run(core, analysed, monkeypatch, case):
    from marcarr import config as cfgmod
    from marcarr.stages import label, tagger

    settings = CASES["settings"]
    core.save_config(cfgmod.merge_update(core.cfg, {
        "ai": {"enabled": True, "model": "fake/model", "auto_accept": settings["auto_accept"]},
        "tags": {"search_closely": settings["search_closely"]}}))
    doc = _doc(case)
    looks = []

    def read(cfg, doc_, title, tags, cast, cancel=None, progress=None):
        return [{"people": [], "why": "", **c, "found_by": "dialogue"} for c in case["read"]]

    def text_pass(cfg, doc_, title, tag, meaning, cast):
        return [{"people": [], **c} for c in case.get("text_pass", [])] if tag == case["tag"] else []

    def look(cfg, sheet, title, cand, tags, cast, signals=None):
        ids = [t["id"] for t in tags]
        looks.append({"cand": cand, "ids": ids})
        reply = case["look"]
        return SimpleNamespace(match=True, tags=[t for t in reply["tags"] if t in ids], seen=reply["seen"],
                               people=[], summary="", confidence=reply["confidence"],
                               first_tile=1, last_tile=99)

    class Sheet:
        data = b""

        def legend(self):
            return "1 0:00:00"

    monkeypatch.setattr(core.pipeline, "index_doc", lambda vid: doc)
    monkeypatch.setattr("prompture.media.understand.contact_sheet", lambda *a, **k: Sheet())
    monkeypatch.setattr(label, "read", read)
    monkeypatch.setattr(label, "look", look)
    monkeypatch.setattr(tagger, "text_pass", text_pass)
    core.pipeline.submit(analysed, ["tags"])
    core.worker.run_pending("heavy")
    rows = core.store.step_rows(analysed)
    assert rows["tags"]["state"] == "done", rows["tags"]["detail"]
    return core.store.tags(video=analysed), looks


@pytest.mark.parametrize("case", CASES["cases"], ids=[c["name"] for c in CASES["cases"]])
def test_tagging_eval(core, analysed, monkeypatch, case) -> None:
    tags, looks = _run(core, analysed, monkeypatch, case)
    got = {t["tag"]: t for t in tags}
    assert (case["tag"] in got) is case["expect"], (case["name"], sorted(got))
    for tag, want in (case.get("also") or {}).items():
        assert (tag in got) is want, (case["name"], tag, sorted(got))
    # where the tag must (and must not) be: a tag on part of a scene is not the scene
    spans = [(t["start"], t["end"]) for t in tags if t["tag"] == case["tag"]]
    for at in case.get("cover") or []:
        assert any(a <= at < b for a, b in spans), (case["name"], at, sorted(spans))
    for at in case.get("not_cover") or []:
        assert not any(a <= at < b for a, b in spans), (case["name"], at, sorted(spans))
    if case["expect"]:
        row = got[case["tag"]]
        assert row["found_by"] in {"dialogue", "hear-hit", "search-closely-dialogue", "search-closely-scene"}
        if case.get("found_by"):
            assert row["found_by"] == case["found_by"]
    # never every scene of the film: a scene look only near a line that names the tag
    for c in looks:
        if c["cand"].get("found_by") == "search-closely-scene":
            assert any(any(w in ln[2].lower() for w in ("christmas", "halloween")) for ln in case["lines"])


# -- the pure parts the eval leans on ----------------------------------------------------
def test_prompts_prefer_no_tag_to_filler() -> None:
    from marcarr.stages import label, vocab

    assert "2 to 6" not in label.TEXT_SYSTEM
    assert "no tag is fine" in label.TEXT_SYSTEM and "snow, winter" in label.TEXT_SYSTEM
    assert "Never add an occasion" in label.LOOK_SYSTEM
    assert "that check is for those tags only" in label.LOOK_SYSTEM
    sheet = SimpleNamespace(legend=lambda: "1 0:00:05")
    tags = [vocab.get("snow"), vocab.get("christmas")]
    bare = label.look_prompt(sheet, "Film", {"start": 0, "end": 60, "tags": [], "why": ""}, tags, [])
    assert "tag what you see" not in bare and "never an occasion" in bare and "focused" not in bare
    focused = label.look_prompt(sheet, "Film", {"start": 0, "end": 60, "tags": ["christmas"], "why": "",
                                                "focus": "christmas"}, tags, [])
    assert "focused search for christmas: answer match false unless you see one of its own cues" in focused


def test_occasion_floor() -> None:
    from marcarr.config import TagsCfg
    from marcarr.stages import label, vocab

    assert TagsCfg().occasion_floor == 0.7 and TagsCfg().search_closely == []
    xmas, snow = vocab.get("christmas"), vocab.get("snow")
    tree = ["a Christmas tree"]
    assert label.occasion_ok(xmas, ["snow"], False, 0.75, 0.7)  # sure enough (the look still needs a cue)
    assert not label.occasion_ok(xmas, tree, False, 0.55, 0.7)  # seen, but nothing said
    assert not label.occasion_ok(xmas, ["snow"], True, 0.55, 0.7)  # said, but no cue seen
    assert label.occasion_ok(xmas, tree, True, 0.55, 0.7)  # both: specific evidence
    assert label.occasion_ok(snow, ["snow"], False, 0.3, 0.7)  # only occasions have a floor
    assert label.occasion_ok(xmas, tree, False, 0.3, 0.0)  # 0 turns it off


def test_a_look_add_needs_a_plain_sighting() -> None:
    from marcarr.stages import label, vocab

    snow = vocab.get("snow")
    hut = ["snow on the ground/window", "a dark night sky/outside seen through the window"]
    assert label.cue_seen(snow, hut)  # proposed: a cue named, as before
    assert not label.cue_seen(snow, hut, added=True)  # added on its own: "window" isn't snow
    assert not label.cue_seen(snow, ["maybe snow"], added=True)
    assert not label.cue_seen(snow, ["snow?"], added=True)
    assert not label.cue_seen(snow, ["snow or light through a window"], added=True)
    # real snow still gets added: plain words, or every reading a cue
    assert label.cue_seen(snow, ["snow on the ground", "a castle"], added=True)
    assert label.cue_seen(snow, ["snow falling / snowy roofs"], added=True)
    assert label.cue_seen(snow, ["light through a window", "snow falling"], added=True)
    assert label.cue_seen(vocab.get("revelation"), [], added=True)  # no see cues: no check


def test_uncovered() -> None:
    from marcarr.stages import label

    assert label.uncovered(0, 100, []) == [(0, 100)]
    assert label.uncovered(0, 100, [(90, 200)]) == [(0, 90)]
    assert label.uncovered(0, 100, [(20, 30), (25, 60)]) == [(0, 20), (60, 100)]
    assert label.uncovered(0, 100, [(5, 95)]) == []  # slivers under FILL_MIN aren't worth a tag
    assert label.uncovered(0, 100, [(-10, 200)]) == []
    assert label.uncovered(0, 100, [(5, 95)], 3.0) == [(0, 5), (95, 100)]


def test_found_by_is_kept_and_older_rows_read_empty(core, analysed) -> None:
    from marcarr import views

    cols = {r["name"] for r in core.db.query("PRAGMA table_info(tags)")}
    assert "found_by" in cols
    tid = core.store.video(analysed)["title_id"]
    ai = core.store.add_tag(analysed, tid, "snow", 1, 5, source="ai:x", found_by="look-add")
    person = core.store.add_tag(analysed, tid, "rain", 1, 5)
    v = views.Views(core)
    assert v.tag_view(ai)["found_by"] == "look-add"
    assert v.tag_view(person)["found_by"] == ""
