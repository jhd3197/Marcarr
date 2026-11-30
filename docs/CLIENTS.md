# Connecting FansCut and Doblarr

Marcarr runs at `http://<host>:7470`. Every call is under `/api/v1`. The full
reference is the API page in the app (and `/api/v1/docs` for the OpenAPI
view); the types are in `ui/src/api/types.ts`.

## 1. Give each app a key

Settings > Connected apps > Add an app. Pick its scopes:

| App | Scopes |
|---|---|
| FansCut | read, propose, review, run |
| Doblarr | read, propose, run |
| MCP clients | read, propose |

Add `apps:register` to a key (or give the app a second key with only that scope) so it
can tell Marcarr which analysis it needs, with `marcarr.client.register_app()`: see
[APPS.md](APPS.md).

Send it as `X-Api-Key: mk_...`. A key never reaches Settings, and a tag an app
adds is always a proposal: a person keeps or drops it. FansCut has `review`
because a person keeps and drops tags on its own pages too.

## 2. Find the video for a file

Titles are named by provider id, never by path: `movie:tmdb:671`,
`show:tvdb:79168`, `episode:tvdb:79168:s01e02` (fallback `plex:<ratingKey>`).

```
GET /api/v1/titles?q=sorcerer          -> items[].id, items[].video_id
GET /api/v1/titles/movie:tmdb:671      -> video.id, video.steps
```

A **video** is one source revision (sampled hash + size + duration + stream
layout). The same file moved is the same video; a re-encode is a new one.
Cache by video id.

## 3. Read what is in it

| Need | Call |
|---|---|
| Everything at once (cache it) | `GET /videos/{id}/analysis` (`marcarr-analysis/1`) |
| Camera cuts | `GET /videos/{id}/shots?from=&to=` |
| Subtitle lines | `GET /videos/{id}/lines?from=&to=` |
| Scenes with tags, people, place | `GET /videos/{id}/scenes?from=&to=&tag=` |
| Who is seen, heard or named | `GET /videos/{id}/presence?person=&from=&to=` |
| Who is seen with whom | `GET /titles/{id}/graph?video=&through=` |
| A scene as text to paste | `GET /videos/{id}/scenes/{n}/brief?link=` |
| Measured signals | `GET /videos/{id}/signals?signal=dark` |
| Faces | `GET /videos/{id}/faces?person=&confirmed=true` |
| What is on screen at t | `GET /videos/{id}/at/{seconds}` |
| Scenes across the library | `GET /search/scenes?tags=christmas,snow&person=&q=` |

Step states per video: `done`, `rerun` (an input changed), `failed`, `run`,
`queued`, `notrun`, `none` (not supported here), `off`.

## 4. Ask for work and hear when it is done

```
POST /api/v1/videos/{id}/run   {"steps": ["shots", "subtitles", "scenes"]}
```

Then add a webhook (Settings > Notifications, or `POST /api/v1/webhooks`)
for `step.finished` / `video.analysed`. The signing secret is shown once, when the
webhook is made or its secret renewed (`POST /api/v1/webhooks/{id}/secret`). Each call
carries `X-Marcarr-Timestamp` (Unix seconds) and
`X-Marcarr-Signature-V2: sha256=<HMAC-SHA256 of "<timestamp>.<body>" with the secret>`;
refuse old timestamps so a captured call cannot be replayed. The first version,
`X-Marcarr-Signature: sha256=<HMAC of the body>`, is still sent. Webhook URLs may not
point at link-local or cloud metadata addresses, and redirects are not followed.

## 5. Propose tags

```
POST /api/v1/videos/{id}/tags
{"tag": "Rain", "start": 5332.0, "end": 5390.0,
 "evidence": {"heard": [{"text": "rain", "at": 5340.2}], "seen": ["rain on the window"]},
 "people": ["ron-weasley"], "mentioned": ["hermione-granger"]}
```

`people` are the characters seen on screen; `mentioned` the ones only named in
the dialogue. An evidence item is a short text, or `{"text", "at"}` with the
second of the video that shows it, so a reviewer can jump straight there.
A tag read back also has `found_by`: the pass of Marcarr's own tags step that
proposed it (`dialogue`, `look-add`, `hear-hit`, `search-closely-dialogue`,
`search-closely-scene`), or `""` for a tag a person or an app added.

The source is the key's app name (`doblarr`). Kept and dropped tags fire
`tag.kept` / `tag.dropped`.

**The tag list** is Marcarr's: `GET /tags/vocabulary` gives it as data (content
tags with their families and cues, cut tags, signals, and `mine`, the custom
tags). An app reads it instead of keeping a copy.

**An app's own tags** carry its prefix and are stored like any tag: FansCut's
cut tags are `fc:filler`, `fc:recap` and so on. Send them with `"snap": false`
to keep the exact times; content tags snap to camera cuts by default.

## 6. Versions and cuts

A Plex item can hold several files: an Extended and a Theatrical, or two
encodes of one cut. Each is a video of the title; the first is the one the
library analyses, the others are listed and analysed when asked.

```
GET  /api/v1/titles/{id}/cuts           versions, differences, last comparison
POST /api/v1/titles/{id}/cuts           {"edition": "Extended", "base": "Theatrical",
                                         "kind": "added", "video": "5cc97989",
                                         "start": 3730, "end": 3795, "note": "..."}
POST /api/v1/titles/{id}/cuts/compare   line two local versions up (no AI)
POST /api/v1/titles/{id}/cuts/research  look the cuts up online (Settings > AI)
PATCH /api/v1/cuts/{id}                 {"status": "accepted" | "rejected"}
GET  /api/v1/videos/{a}/to/{b}?t=4120   a time on version a, on version b
```

A difference is footage one cut has and another lacks: `added` (a scene only in
that cut), `longer` (a scene that runs longer) or `removed`. Comparing two
local versions lines up the rhythm of their camera cuts, so it works across
languages, encodes and a PAL speed-up, and gives exact edges. Looking it up
online gives rough, published times with their sources (`rough: true`).
Both are proposals a person keeps or drops. An app's marks are proposals too.

**FansCut**: a cut made on the Extended keeps its times there; to play it on
someone's Theatrical, `GET /videos/{ext}/to/{th}?t=` moves each boundary, and
`at: null` means the moment is Extended-only (skip it, or warn). FansCut's own
anchors still do the final sync on the other person's file.

## 7. Report who speaks or is named

```
POST /api/v1/videos/{id}/presence
{"person": "ron-weasley", "how": "speaker", "start": 5340.0, "end": 5344.5, "at": 5341.0}
```

`how` is `seen`, `mentioned` or `speaker`. A scene then lists the person under
`seen`, `speakers` (heard but not seen) or `mentioned` (only named); `people`
stays the list of those seen. A person keeps or drops it with
`POST /presence/{id}/keep|drop`.

## 8. People of a home video

A wedding or a birthday has no Plex or TMDB cast, so nobody can be named until
someone says who is in it. Add each person to the title and upload a photo of
their face; the faces step then finds them like any actor.

```
POST   /api/v1/titles/{id}/cast          {"name": "Maria"}   -> {"id": "maria", ...}
PUT    /api/v1/people/maria/photo        the image file as the body (JPEG, PNG, WebP)
POST   /api/v1/videos/{id}/run           {"steps": ["cast", "faces"]}
DELETE /api/v1/titles/{id}/cast/maria    out of this title only
```

All three need the `review` scope. A name that already exists is the same
person, so one "Maria" covers every video she is in. This works on films too,
for someone the catalogue misses: a cast refresh keeps the people added by
hand, and an uploaded photo wins over the catalogue's.

## From Python: `marcarr.client`

Everything above, typed, with a plain `pip install marcarr` (no video libraries):

```python
from marcarr.client import APIError, MarcarrClient

m = MarcarrClient("http://marcarr:7470", api_key="mk_...")   # a key from Settings > Connected apps

# 2. find the video for a file
film = next(t for t in m.iter_titles(type="movie", q="snow film"))
vid = film.video_id

# 3. read what is in it
doc = m.analysis(vid)                    # Analysis: title, video, steps, shots, subtitles, scenes...
if doc.steps["subtitles"] == "done":
    for line in m.lines(vid, start=60, end=120):
        print(line.start, line.text)
for scene in m.scenes(vid, tag="christmas"):
    print(scene.n, scene.start, scene.end, scene.people, scene.place_name)
faces = m.faces(vid, confirmed=True)
kept = m.tags(vid)                       # status="accepted"; "proposed" / "all" too

# 4. ask for work
m.run(vid, ["shots", "subtitles", "scenes"])

# 5. propose tags (the key's app is the source)
m.propose_tag(vid, "rain", 5332.0, 5390.0,
              evidence={"heard": [{"text": "rain", "at": 5340.2}], "seen": ["rain on the window"]},
              people=["ron-weasley"], mentioned=["hermione-granger"])

try:
    m.analysis("nope")
except APIError as exc:
    print(exc.status, exc.detail)        # 404 video nope not found
```

Every reply is a pydantic model that keeps fields it does not know, so an older
client keeps working with a newer Marcarr. GETs are retried on timeouts, 429 and 5xx
(`MarcarrClient(..., max_retries=0)` turns that off); other calls are not.

`APIError` is a `marcarr.common.errors.ClientError`. For an app's own calls to Plex,
Sonarr, Radarr or any HTTP service, `marcarr.common.clients` (`PlexClient`, `BaseClient`)
gives every verb with a per-call timeout and typed errors; a 401 (`AuthError`) means a
wrong key, a 403 (`ForbiddenError`) means the key works but may not do that call, so
keep the key. See [COMMON.md](COMMON.md#calls-of-your-own).

**Reviewing tags** (scope `review`): `m.accept_tag(id)` (keep, sends `tag.kept`),
`m.reject_tag(id)` (drop, sends `tag.dropped`), `m.reset_tag(id)` (back to proposed),
`m.set_tag_status(id, "accepted")`, `m.bulk_tags(ids, "keep")`,
`m.edit_tag(id, start=..., end=..., tag=..., people=[...], summary=...)` and `m.delete_tag(id)`.

**My tags**: `m.my_tags()` lists the custom tags (any key). `m.add_my_tag("Stinger",
hint=..., scope="movie:tmdb:1")` needs the admin key or the `propose` scope (FansCut
adds cut tags this way). `m.edit_my_tag(id, retired=False)` and `m.delete_my_tag(id)`
stay with the person (an app key gets 403). `delete_my_tag` retires a tag that scenes
have instead of removing it (`.retired`).

**Jobs**: `m.jobs(status="running", limit=50)` gives `Job` models (`.active` for
queued or running), `m.job(id)` finds one, and `m.cancel_job(id)` (scope `run`) cancels it.

**Cuts** (section 6): `m.cuts(title_id)` gives a `TitleCuts` (`versions`, `ranges`,
`compare`, `research`). `m.add_cut(title_id, edition="Extended", base="Theatrical",
video=vid, start=100, end=160)` (scope `propose`; an app's mark waits for review),
`m.accept_cut(id)` / `m.reject_cut(id)` / `m.edit_cut(id, note=...)` and
`m.accept_cuts(title_id, source="compare")` (scope `review`), `m.delete_cut(id)`, and
`m.compare_cuts(title_id)` / `m.research_cuts(title_id)` (scope `run`; research costs AI).

**Webhooks.** `m.add_webhook(url, ["video.analysed"])`, `m.webhooks()`,
`m.edit_webhook(id, enabled=False)`, `m.renew_webhook_secret(id).secret`, `m.delete_webhook(id)`. These are web-page
settings, so they need the admin key (`MarcarrClient(url, api_key=<admin key>)`) or
no key from Marcarr's own machine; an app key gets 403. On the receiving side, check
the signature on the raw body before parsing it:

```python
from marcarr.client import verify_webhook

# checks X-Marcarr-Signature-V2 and that X-Marcarr-Timestamp is within 5 minutes
if not verify_webhook(request.body, secret, request.headers):
    return 401
```

(`verify_signature(body, secret, header)` checks the first-version header, without
replay protection.)

## Moving each app, step by step

**FansCut** (`fanscut/scenes/`): set `marcarr.url` + key. Then

1. `index.build` -> `GET /videos/{id}/analysis` (shots, lines, scenes).
2. `signals.py` -> `/signals`.
3. The tagger and the scene editor -> `/videos/{id}/tags`, `/tags/{id}/keep|drop`,
   `PATCH /videos/{id}/scenes/{n}` for edges. FansCut's cut tags (`fc:`) go the
   same way, and its tag list is `GET /tags/vocabulary`. Cut tags made before
   that are copied over once with FansCut's `POST /api/scenes/tags/move`.
4. X-Ray -> `/at/{seconds}` and `/faces` (Marcarr's face tracks replace
   `faces.py`).

**Doblarr** (`doblarr/vision/`): set the URL + key, then shots, scenes and
faces from Marcarr, then the tag uses in docs/PLAN.md (place -> treatments,
weather -> bed policy, mood/beat -> emotion, people -> association,
creature -> reactions), one module at a time.

Until a stage moves, each app keeps its own code: if no Marcarr URL is set it
works as before.
