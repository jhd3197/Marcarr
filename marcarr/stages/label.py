"""One-pass labelling: every content tag of the list in one read of the film.

1. **Read.** The dialogue, in the same windows as the single-tag pass, goes to
   the text model once with the whole tag list (the families that are on).
   It returns stretches, each with the tag ids that apply. The reply schema
   only allows ids from the list.
2. **Look.** Each stretch is shown to the vision model on one contact sheet:
   it keeps the tags it can confirm, may add ones plainly visible, trims the
   range to the matching tiles and names who is on screen.
3. **Sweep** (optional). Stretches the dialogue can't speak for go straight
   to the look step with no tags: scenes with almost no dialogue, scenes no
   stretch covers, and (when the film's signals are measured) the longest
   stretches with no face, which are often wide shots of a place.

Each stretch is fitted to the scenes that hold its dialogue, the look step
can turn a stretch down, and a moment keeps at most ``MAX_KEEP`` tags. A
stretch that partly overlaps a tag of the same kind tags only what is left
(``uncovered``).

**Cues.** Most tags carry cues: things to look for (``see``: pumpkins,
costumes) and words to listen for (``hear``: "trick or treat"). Both prompts
get them; a window whose subtitles say a ``hear`` word is marked for the text
model, and the look step lists the cues it actually saw, kept as the
proposal's evidence. A tag with ``see`` cues is strict: it is dropped unless
the look step names one of them, the whole cue and not a word of it ("tree" is
not "Christmas tree", ``cue_seen``). One the look step adds on its own needs a
plain sighting: "snow on the ground/window" or "maybe snow" is a guess
(``cue_named_plainly``). Mood tags have no cues.

**Occasions** (Christmas, Halloween...) are the easiest to get wrong: snow is
not Christmas and a bat is not Halloween. The look step never adds one that
wasn't proposed, and one below ``tags.occasion_floor`` sure is kept only when a
see cue was named and a hear cue said around it (``occasion_ok``).

**Signals.** When the film's signals are measured, the look prompt names the
ones that cover the stretch ("Measured: dark, loud"): support for a tag, never
a replacement for seeing it.

**Searching closely.** After the pass, some tags (the occasions picked in
Settings, the ones the film's TMDB keywords name, and any occasion whose
``hear`` words turn up in the subtitles) get a focused search of their own: a
one-tag text pass with the cues, a look around every line that says a cue
word, and, for the ones picked in Settings or named by keywords, a look at the
scenes around those lines the pass didn't already tag (never every scene of
the film). A focused look answers no unless it sees one of the tag's cues.

Every proposal keeps which pass found it (``found_by``): ``dialogue``,
``look-add``, ``hear-hit``, ``search-closely-dialogue`` or
``search-closely-scene``.

Everything is saved as proposals, source ``ai:<model>``; mood and beat tags
are never accepted without a person, whatever ``ai.auto_accept`` says.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, Field, create_model

from .. import ai
from ..config import AICfg
from . import index as idx
from . import signals as sig
from . import tagger, vocab

MAX_TAGS = 12  # per moment (marker file limit)
MAX_KEEP = 8  # tags the look step may keep: more is noise, not detail
GAP_SCENE = 15.0  # an uncovered scene this long goes to the sweep
NO_FACE_MIN = 6.0  # no-face stretches this long go to the sweep...
NO_FACE_TOP = 15  # ...the longest ones only
MIN_LEN = 3.0
OVERLAP = 0.5  # candidates sharing this much of the shorter one become one
CUE_PAD = 45.0  # seconds around a line that says a cue word, for the focused look
SCENE_MIN = 8.0  # scenes shorter than this aren't looked at by the focused pass
FILL_MIN = 10.0  # an untagged part of a stretch this long is still worth a tag
OCCASION = "occasion"  # the family the look step may keep but never add
HIT_CONF = 0.4  # a stretch around a specific cue said aloud, or several of them
HIT_CONF_WEAK = 0.2  # ...around one word that isn't the occasion's own name
MEASURED_SHARE = 0.25  # a signal over this much of a stretch is named in the look prompt
MEASURED_PEAKS = {"loud": 2.0}  # short by nature: this many seconds inside is enough


def tag_list(families: list[str]) -> list[dict[str, Any]]:
    off = [f for f in vocab.families() if f not in families]
    return vocab.content_tags(off)


def schemas(ids: list[str]) -> tuple[type[BaseModel], type[BaseModel]]:
    """Reply models whose tag fields only accept *ids*."""
    tag_id = Literal[tuple(ids)]  # type: ignore[valid-type]
    moment = create_model(
        "Moment",
        window=(int, Field(description="window number as given")),
        start=(str, Field(description="where it starts, h:mm:ss of the film")),
        end=(str, Field(description="where it ends, h:mm:ss of the film")),
        tags=(list[tag_id], Field(description="tag ids from the list that apply")),  # type: ignore[valid-type]
        people=(list[str], Field(default_factory=list, description="characters in it")),
        why=(str, Field(default="", description="a few words on what happens")),
        confidence=(float, Field(default=0.5, ge=0, le=1)),
    )
    moments = create_model("Moments", moments=(list[moment], Field(default_factory=list)))  # type: ignore[valid-type]
    look = create_model(
        "LookCheck",
        match=(
            bool,
            Field(
                description="false when the stretch doesn't show what the tags describe, "
                "or is only logos or credits"
            ),
        ),
        tags=(list[tag_id], Field(description="tag ids you can confirm on the sheet")),  # type: ignore[valid-type]
        first_tile=(int, Field(default=1, description="first tile that belongs")),
        last_tile=(int, Field(default=6, description="last tile that belongs")),
        summary=(str, Field(default="", description="one plain sentence on what happens")),
        people=(list[str], Field(default_factory=list, description="characters you can see")),
        confidence=(float, Field(default=0.5, ge=0, le=1)),
        seen=(
            list[str],
            Field(default_factory=list, description="the listed cues you actually see"),
        ),
    )
    return moments, look


TEXT_SYSTEM = """\
You tag a film from its subtitles with a fixed list of tags. You get the list
(id: meaning, grouped by family) and numbered windows of dialogue with times
(h:mm:ss of the film). Return the stretches of the film where tags clearly
apply, each with where it starts and ends inside its window and the tag ids
from the list that apply to it. A stretch is one scene or beat, from a few
seconds to a few minutes, and starts at the first line that belongs to it.
Give only the tags that clearly apply, the most specific ones. A stretch with
no tag is fine: return fewer stretches or none rather than filler tags.
- an occasion (Christmas, Halloween, a birthday...) only when the scene is about
  that occasion; snow, winter, a feast, bats or pumpkins alone are not one;
- a place only when the scene happens there and the place matters; prefer the
  specific place (bar, hospital, train, forest) over a broad one (school,
  castle) that is merely the setting of the whole film;
- people tags (children, crowd, family) only when they are the point of the
  scene; mood only when it is strong and plain;
- judge by what happens and where, not by a single word.
Some tags list words to listen for (hear) and things to look for (see). A
window marked "heard" contains such words: look at it closely, but a word
alone is not enough, the scene must be about it. Use only ids from the list.
If nothing applies, return an empty list. Never invent windows.
"""

LOOK_SYSTEM = """\
You check one stretch of a film on a contact sheet: numbered tiles in reading
order, each labelled with its time. You get tags someone proposed from the
dialogue and the full tag list. Keep the proposed tags you can confirm, drop
the rest, and add tags from the list that are plainly visible (places,
weather, time of day, creatures, actions). Never add an occasion (Christmas,
Halloween, a birthday...) that wasn't proposed: keep or drop the proposed ones
only. Give the first and last tile the tags belong to, one plain sentence on
what happens, and the characters you can see (use names from the cast list
when you can tell). For the weather and time-of-day tags, always check the
weather and light (snow, rain, fog, night); that check is for those tags only,
snow or a dark night is never a sign of an occasion. Snow is white flakes
falling or white lying on ground or roofs; light through a window, lightning,
glare or white specks on a dark tile are not snow. When you can't tell which
of two things you see, name neither. Be strict: a place or
weather tag must be visible, and keep at most 6 tags, the most specific. Don't
add what is only the backdrop: a broad place (school, castle) that is the
setting of the whole film, candles or torches on the walls (that isn't fire),
or children and crowds who aren't the point of the scene. Answer match false
when the proposed tags don't fit what you see, or the tiles are only studio
logos or credits. Some tags list things to look for (see): name in "seen" the
ones you actually see, in the list's own words. Such a tag is only kept when
you name one of its cues, and a cue someone merely talks about is not seen. A
"Measured" line, when given, names what instruments measured over the stretch:
it can support a tag (dark supports night, loud supports explosion) but never
replaces seeing it.
"""


def cue_text(t: dict[str, Any]) -> str:
    cues = t.get("cues") or {}
    parts = [f"{k}: {', '.join(cues[k])}" for k in ("see", "hear") if cues.get(k)]
    return f" ({'; '.join(parts)})" if parts else ""


def list_text(tags: list[dict[str, Any]]) -> str:
    by: dict[str, list[str]] = {}
    for t in tags:
        by.setdefault(t["family"], []).append(f"{t['id']}: {t['hint']}{cue_text(t)}")
    return "\n".join(f"[{fam}]\n" + "\n".join(rows) for fam, rows in by.items())


def _hear_re(words: list[str]) -> re.Pattern[str] | None:
    words = [w for w in words if w.strip()]
    if not words:
        return None
    alts = "|".join(re.escape(w.strip()) for w in sorted(words, key=len, reverse=True))
    return re.compile(rf"(?<![\w'])({alts})(?![\w'])", re.IGNORECASE)


def cue_hits(doc: dict[str, Any], tags: list[dict[str, Any]]) -> dict[str, list[tuple[float, str]]]:
    """Tag id -> [(time, the cue word said)] for every subtitle line saying a hear cue."""
    out: dict[str, list[tuple[float, str]]] = {}
    lines = idx.lines_of(doc)
    for t in tags:
        rx = _hear_re((t.get("cues") or {}).get("hear") or [])
        if rx is None:
            continue
        for ln in lines:
            m = rx.search(ln.text)
            if m:
                out.setdefault(t["id"], []).append((ln.start, m.group(1)))
    return out


def heard_in(hits: dict[str, list[tuple[float, str]]], a: float, b: float) -> str:
    """ "christmas ('Merry Christmas'), birthday ('make a wish')" for a window."""
    rows = []
    for tag, hs in hits.items():
        words = list(dict.fromkeys(w for t, w in hs if a <= t < b))
        if words:
            rows.append(f"{tag} ({', '.join(repr(w) for w in words[:3])})")
    return ", ".join(rows)


def fit(doc: dict[str, Any], a: float, b: float, hi: float) -> tuple[float, float]:
    """A stretch fitted to the automatic scenes that hold its dialogue.

    A stretch whose dialogue starts later (the model gave the window's start)
    moves to the scene of the next line before *hi*.
    """
    lines = [ln for ln in idx.lines_of(doc) if sig.speech(ln.text)]
    scenes = doc.get("scenes") or []

    def scene_of(t: float) -> dict[str, Any] | None:
        return next((s for s in scenes if s["start"] <= t < s["end"]), None)

    inside = [ln for ln in lines if ln.end > a and ln.start < b]
    if not inside:
        later = [ln for ln in lines if a <= ln.start < hi]
        if not later or (sc := scene_of(later[0].start)) is None:
            return a, b
        return sc["start"], min(sc["end"], max(b, sc["end"]))
    first, last = scene_of(inside[0].start), scene_of(max(inside[-1].end - 0.01, a))
    if first is not None:
        a = max(a, first["start"])
    if last is not None:
        b = min(b, last["end"])
    return a, b


def sweep(
    doc: dict[str, Any], cands: list[dict[str, Any]], signals: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Stretches for the look step that the dialogue pass can't speak for."""
    out = [{**c, "tags": [], "why": ""} for c in tagger.sweep_candidates(doc)]
    taken = [(c["start"], c["end"]) for c in [*cands, *out]]

    def free(a: float, b: float) -> bool:
        return not any(x < b and y > a for x, y in taken)

    def add(a: float, b: float, why: str) -> None:
        out.append({"start": a, "end": b, "tags": [], "why": why, "people": [], "confidence": 0.3})
        taken.append((a, b))

    for sc in doc.get("scenes") or []:
        if sc["end"] - sc["start"] >= GAP_SCENE and free(sc["start"], sc["end"]):
            add(sc["start"], sc["end"], "")
    no_face = ((signals or {}).get("signals") or {}).get("no-face") or []
    longest = sorted(no_face, key=lambda r: r[0] - r[1])[:NO_FACE_TOP]
    for a, b in sorted(longest):
        if b - a >= NO_FACE_MIN and free(a, b):
            add(a, b, "no face on screen: maybe a wide shot of a place")
    return out


def read(
    cfg: AICfg,
    doc: dict[str, Any],
    title: str,
    tags: list[dict[str, Any]],
    cast: list[dict[str, Any]],
    cancel: Any = None,
    progress: Callable[[float, str], None] | None = None,
) -> list[dict[str, Any]]:
    """Candidate stretches from the dialogue: [{start, end, tags, why, people, confidence}]."""
    ids = [t["id"] for t in tags]
    moments_model, _ = schemas(ids)
    wins = tagger.windows(doc)
    groups = tagger.batches(doc, wins)
    head = f"Film: {title}\nCast: {tagger.cast_hint(cast)}\n\nTags:\n{list_text(tags)}\n\n"
    hits = cue_hits(doc, tags)
    found: list[dict[str, Any]] = []
    for gi, group in enumerate(groups):
        if cancel is not None and cancel.is_set():
            break
        if progress:
            progress(gi / max(1, len(groups)), f"Reading dialogue {gi + 1}/{len(groups)}")
        parts = []
        for i in group:
            text = tagger.window_text(doc, wins[i])
            if text:
                heard = heard_in(hits, *wins[i])
                parts.append(
                    f"## Window {i} ({tagger._clock(wins[i][0])}-{tagger._clock(wins[i][1])})"
                    + (f" heard: {heard}" if heard else "")
                    + "\n"
                    + text
                )
        if not parts:
            continue
        reply = ai.ask_json(cfg, moments_model, TEXT_SYSTEM, head + "\n\n".join(parts))
        for m in reply.moments:
            if m.window not in group or not m.tags:
                continue
            lo, hi = wins[m.window]
            a, b = tagger._parse(m.start, lo, hi), tagger._parse(m.end, lo, hi)
            if b - a < 5:
                a, b = max(lo, a - 15), min(hi, a + 45)
            a, b = fit(doc, a, b, hi)
            found.append(
                {
                    "start": a,
                    "end": b,
                    "tags": [t for t in dict.fromkeys(m.tags) if t in ids],
                    "why": m.why,
                    "people": list(m.people),
                    "confidence": m.confidence,
                    "found_by": "dialogue",
                }
            )
    return found


def merge(cands: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Candidates that mostly overlap become one with the union of their tags."""
    out: list[dict[str, Any]] = []
    for c in sorted(cands, key=lambda c: (c["start"], c["end"])):
        last = out[-1] if out else None
        if last is not None:
            shared = min(last["end"], c["end"]) - max(last["start"], c["start"])
            shorter = min(last["end"] - last["start"], c["end"] - c["start"]) or 1
            if shared / shorter >= OVERLAP:
                last["start"], last["end"] = (
                    min(last["start"], c["start"]),
                    max(last["end"], c["end"]),
                )
                last["tags"] = list(dict.fromkeys([*last["tags"], *c["tags"]]))
                last["people"] = list(dict.fromkeys([*last["people"], *c["people"]]))
                last["confidence"] = max(last["confidence"], c["confidence"])
                last["why"] = last["why"] or c["why"]
                continue
        out.append({**c, "tags": list(c["tags"]), "people": list(c["people"])})
    return out


def measured(signals: dict[str, Any] | None, a: float, b: float) -> list[str]:
    """The measured signals that cover a meaningful part of a..b, in the list's order."""
    ranges = (signals or {}).get("signals") or {}
    length = b - a
    if length <= 0:
        return []
    out = []
    for s in vocab.load().get("signals") or []:
        inside = sum(max(0.0, min(b, y) - max(a, x)) for x, y in ranges.get(s["id"]) or [])
        need = min(MEASURED_PEAKS.get(s["id"], length), MEASURED_SHARE * length)
        if inside > 0 and inside >= need:
            out.append(s["id"])
    return out


def look_prompt(
    sheet: Any,
    title: str,
    cand: dict[str, Any],
    tags: list[dict[str, Any]],
    cast: list[dict[str, Any]],
    signals: dict[str, Any] | None = None,
) -> str:
    seen = measured(signals, cand["start"], cand["end"])
    focus = cand.get("focus")
    return (
        f"Film: {title}\nCast: {tagger.cast_hint(cast)}\n"
        f"Proposed: {', '.join(cand['tags']) or '(none: add only what is plainly visible, never an occasion)'}\n"
        f"From the dialogue: {cand.get('why') or '-'}\n"
        + (f"Measured: {', '.join(seen)}\n" if seen else "")
        + (f"This is a focused search for {focus}: answer match false unless you see one of "
           "its own cues (see) on the sheet; anything that only looks seasonal is not enough.\n"
           if focus else "")
        + f"\nTags:\n{list_text(tags)}\n\n"
        f"Tiles: {sheet.legend()}"
    )


def look(
    cfg: AICfg,
    sheet: Any,
    title: str,
    cand: dict[str, Any],
    tags: list[dict[str, Any]],
    cast: list[dict[str, Any]],
    signals: dict[str, Any] | None = None,
) -> Any:
    _, look_model = schemas([t["id"] for t in tags])
    prompt = look_prompt(sheet, title, cand, tags, cast, signals)
    return ai.ask_json(cfg, look_model, LOOK_SYSTEM, prompt, images=[sheet.data])


# -- searching one tag closely ------------------------------------------------------
def focus_text(t: dict[str, Any]) -> str:
    """The meaning given to the one-tag text pass: the hint plus the cues."""
    return f"{t['hint']}{cue_text(t)}"


def around_hits(
    doc: dict[str, Any], hits: list[tuple[float, str]], tag: str
) -> list[dict[str, Any]]:
    """A stretch around each line that says a cue word, fitted to its scene.

    One word that isn't the tag's own name ("presents" for christmas) only starts
    the stretch at ``HIT_CONF_WEAK``; the name itself, a phrase or several lines
    saying cues close together start it at ``HIT_CONF``."""
    out = []
    duration = float(doc.get("duration") or 0) or None
    name = tag.replace("-", " ").lower()
    for t, word in hits:
        a, b = max(0.0, t - CUE_PAD), t + CUE_PAD
        if duration:
            b = min(b, duration)
        near = {w.lower() for x, w in hits if a <= x <= b}
        specific = len(near) > 1 or " " in word.strip() or name in word.lower()
        out.append(
            {
                "start": a,
                "end": b,
                "tags": [tag],
                "people": [],
                "why": f"someone says {word!r}",
                "confidence": HIT_CONF if specific else HIT_CONF_WEAK,
                "found_by": "hear-hit",
                "focus": tag,
            }
        )
    return out


def scenes_to_look(
    doc: dict[str, Any],
    wanted: list[str],
    rows: list[dict[str, Any]],
    hits: dict[str, list[tuple[float, str]]] | None = None,
) -> list[dict[str, Any]]:
    """The automatic scenes of at least SCENE_MIN seconds near a line that says one of
    a *wanted* tag's hear cues (within CUE_PAD), with the wanted tags they still lack
    ("look_for"): a scene tagged christmas is still looked at for snow, and one
    with christmas on only part of it (``uncovered``) for the rest. A wanted tag
    nobody names aloud gets no scene looks: scanning every scene of a film is how
    snowy battles became Christmas."""
    hits = hits or {}
    out = []
    for sc in doc.get("scenes") or []:
        a, b = sc["start"], sc["end"]
        if b - a < SCENE_MIN:
            continue
        near = [t for t in wanted
                if any(a - CUE_PAD <= when < b + CUE_PAD for when, _ in hits.get(t, []))]
        # a tag on a few seconds of a long scene leaves the rest of it to look at
        missing = [t for t in near
                   if uncovered(a, b, [(r["start"], r["end"]) for r in rows if t in r["tags"]])]
        if missing:
            out.append(
                {
                    "start": a,
                    "end": b,
                    "tags": list(missing),
                    "people": [],
                    "why": "",
                    "confidence": 0.3,
                    "look_for": missing,
                    "found_by": "search-closely-scene",
                    "focus": ", ".join(missing),
                }
            )
    return out


_ARTICLE = re.compile(r"^(?:a|an|the|some)\s+")


def _norm(text: str) -> str:
    """Lower case, apostrophes dropped, hyphens and punctuation as spaces:
    "Jack-o'-lanterns" and "jack o lantern" read alike."""
    t = text.lower().replace("\u2019", "'").replace("'", "")
    t = re.sub(r"[^\w\s]|_", " ", t)
    return " ".join(t.split())


def _cue_re(cue: str) -> re.Pattern[str] | None:
    """A cue as a whole phrase: its words in order, the last one singular or plural,
    a leading article optional ("a Christmas feast" is said as "Christmas feast")."""
    words = _ARTICLE.sub("", _norm(cue)).split()
    if not words:
        return None
    *head, last = words
    tail = rf"{re.escape(last[:-1])}(?:s|es)?" if last.endswith("s") and len(last) > 3 \
        else rf"{re.escape(last)}(?:s|es)?"
    body = r"\s+".join([*(re.escape(w) for w in head), tail])
    return re.compile(rf"(?<!\w){body}(?!\w)")


def cue_named(tag: dict[str, Any], seen: list[str]) -> bool:
    """Whether what the look step saw names one of the tag's ``see`` cues as a whole
    phrase ("carved pumpkins on the tables" names "carved pumpkins"). Only the cue
    counts: a word of a cue is not the cue ("tree" is not "Christmas tree"), and
    something seen that the cue list doesn't hold ("snow" for christmas) is nothing.
    A tag without see cues names nothing."""
    cues = [rx for c in (tag.get("cues") or {}).get("see") or [] if (rx := _cue_re(c))]
    said = [_norm(s) for s in seen if s and s.strip()]
    return any(rx.search(w) for rx in cues for w in said)


_HEDGE_WORDS = frozenset({"maybe", "possibly", "perhaps", "probably", "might", "appears", "seems", "unclear"})


def _alternatives(entry: str) -> list[str] | None:
    """The things a seen entry says it saw, or None when it is a guess.

    "snow on the ground/window" and "snow or light" hedge between readings: each
    one is returned on its own. "maybe snow" and "snow?" are guesses."""
    if "?" in entry or _HEDGE_WORDS & set(_norm(entry).split()):
        return None
    parts = [p.strip() for chunk in entry.split("/") for p in re.split(r"\s+or\s+", chunk)]
    return [p for p in parts if p]


def cue_named_plainly(tag: dict[str, Any], seen: list[str]) -> bool:
    """Like ``cue_named``, but a hedged entry only counts when every reading it offers
    names a cue on its own: "snow on the ground/window" doesn't name snow (a window
    isn't snow), "snow falling / snow on roofs" does, "maybe snow" never does."""
    for entry in seen:
        if not entry or not entry.strip():
            continue
        alts = _alternatives(entry)
        if alts and all(cue_named(tag, [a]) for a in alts):
            return True
    return False


def cue_seen(tag: dict[str, Any], seen: list[str], *, added: bool = False) -> bool:
    """Whether a tag passes the see check: tags without see cues always do, others
    only when the look step named one of them (``cue_named``). A tag the look step
    *added* (nobody proposed it) needs a plain sighting (``cue_named_plainly``): a
    stormy night in a hut became "snow on the ground/window" and so snow."""
    if not (tag.get("cues") or {}).get("see"):
        return True
    return cue_named_plainly(tag, seen) if added else cue_named(tag, seen)


def uncovered(a: float, b: float, spans: list[tuple[float, float]],
              min_len: float = FILL_MIN) -> list[tuple[float, float]]:
    """The parts of a..b no span covers, the ones at least *min_len* long.

    A stretch that only touches a tag already there still has its own scenes to
    tag: a Christmas morning stretch overlapping the presents tag by a few seconds
    used to be skipped whole."""
    gaps = []
    at = a
    for x, y in sorted(spans):
        if y <= at or x >= b:
            continue
        if x > at:
            gaps.append((at, x))
        at = max(at, y)
        if at >= b:
            break
    if at < b:
        gaps.append((at, b))
    return [(x, y) for x, y in gaps if y - x >= min_len]


def occasion_ok(
    tag: dict[str, Any], seen: list[str], heard: bool, confidence: float, floor: float
) -> bool:
    """An occasion tag below *floor* sure is kept only on specific evidence: one of its
    see cues named on the sheet *and* one of its hear cues said around the stretch.
    Other families always pass. The false Christmases on snowy battles sat at
    0.47-0.60 with nothing said about Christmas."""
    if tag.get("family") != OCCASION or confidence >= floor:
        return True
    return heard and cue_named(tag, seen)


def keyword_tags(keywords: list[str], tags: list[dict[str, Any]]) -> list[str]:
    """Tags whose id or name appears among a film's TMDB keywords ("christmas", "halloween")."""
    words = {k.strip().lower() for k in keywords}
    out = []
    for t in tags:
        names = {t["id"].replace("-", " "), t["name"].lower(), t["id"]}
        if names & words:
            out.append(t["id"])
    return out
