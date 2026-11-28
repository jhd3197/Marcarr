# Apps that use Marcarr

FansCut, Doblarr and other apps read what Marcarr finds. Each one tells Marcarr who it is
and which analysis **modules** it needs, so you can see in Settings > Connected apps who
uses what.

Modules: `subtitles`, `shots`, `signals`, `scenes`, `faces`, `cast`, `tags`.

## Over HTTP: `POST /api/v1/apps/register`

1. In Settings > Connected apps, give the app a key with the **`apps:register`** scope. That
   scope allows this one call and nothing else, not even reading. The app can use one key with
   its data scopes plus `apps:register`, or a second key with only `apps:register`.
2. When the app starts, it sends its manifest:

```http
POST /api/v1/apps/register
X-Api-Key: mk_...
Content-Type: application/json

{"name": "doblarr", "version": "1.4.0",
 "base_url": "http://doblarr:8080",
 "webhook_url": "http://doblarr:8080/hooks/marcarr",
 "needs": ["subtitles", "scenes"]}
```

3. Marcarr replies with the stored app and, for each module the app needs, whether this
   Marcarr can run it:

```json
{"app": {"name": "doblarr", "version": "1.4.0", "needs": ["subtitles", "scenes"],
         "source": "http", "status": "active",
         "first_seen": "2026-11-28T16:00:00", "last_seen": "2026-11-28T16:00:00", "...": "..."},
 "modules": {"subtitles": {"status": "available"},
             "scenes": {"status": "missing_extra", "extras": ["analysis"],
                        "install": "pip install \"marcarr[analysis]\"", "detail": "..."}},
 "heartbeat_seconds": 21600,
 "stale_after_seconds": 604800}
```

| Module status | Meaning |
|---|---|
| `available` | this Marcarr can run it |
| `missing_extra` | it needs an optional extra that is not installed; `install` is the command |
| `unknown` | not a Marcarr module (a typo, or a newer Marcarr). It is not stored |

4. The app sends the same call again every `heartbeat_seconds` (6 hours). The call is an
   idempotent upsert: it updates the version, needs and URLs and is the heartbeat. An app
   not heard from for 7 days shows as **stale**.

Rules:

- `name`: 1-40 characters, `a-z 0-9 . _ -`, lower-cased. At most 20 `needs`.
- `base_url` and `webhook_url` pass the same outbound URL check as webhooks (http/https only,
  never a cloud metadata address; `server.outbound_allow` to permit more). `webhook_url` is
  stored and shown; it does not create a webhook. Add one in Settings > Webhooks.
- A name belongs to the key that registered it first. Another app key gets `409`. The admin
  key may always register or refresh it.
- An app installed inside Marcarr (below) cannot be registered over HTTP while installed (`409`).
- `30` calls per minute per caller.

`GET /api/v1/apps` and `GET /api/v1/apps/{name}` (any key with a data scope) list what is
registered.

## Inside Marcarr's process: the `marcarr.apps` entry point

A package installed in the same Python environment as Marcarr declares an entry point.
Marcarr reads the group at start:

```toml
[project.entry-points."marcarr.apps"]
fanscut = "fanscut.marcarr_app:MANIFEST"   # a dict, or a function that returns one
```

```python
MANIFEST = {"version": "2.0.0", "needs": ["shots", "faces", "tags"]}
```

The entry point's name is the app's name unless the manifest gives one. An installed app is
active for as long as it stays installed and turns stale after it is uninstalled. A broken
entry point is logged and skipped; it never stops Marcarr from starting.
