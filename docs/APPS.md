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

Each known module also says whether it runs now: `enabled`, `state` (`on`, `needs_approval`,
`forced_off`, `unavailable`, `off`) and a `detail` for people. See
[Which modules run](#which-modules-run).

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

## Which modules run

What runs is what Settings has on **plus** what the active apps need:

| Module | When an app needs it |
|---|---|
| `shots`, `subtitles`, `scenes`, `signals`, `cast`, `faces` (free, local work) | turns on at once |
| `tags` (costs AI money) | shows as "Needs your OK: requested by <app>" in Settings > Connected apps; one click (**Allow for <app>**) turns it on for that app. `apps.auto_approve_costly: true` allows every app without asking (default `false`) |

- **Settings can force a module off.** A step switched off in Settings > Analysis
  (`analysis.steps.<module>: false`) stays off whatever an app needs. "Faces" off in
  Settings > Faces, or AI off in Settings > AI, only means *you* do not ask for them: an app
  can still turn faces on, and tags once you allow it.
- Tags still need an AI model in Settings > AI. The results are the library's: once tags are
  on for one app, every app sees them. Another app asking for tags still needs its own OK, so
  that tags stay on for it after the first app is gone.
- **Backfill.** When an app needs a module it did not need before (a new app, a new need, or
  an app back from stale), Marcarr queues the current videos that lack it ("Analyse the
  library for scenes" in Activity), along with the steps it reads. No restart. A heartbeat with
  the same needs queues nothing.
- **The AI limit.** A backfill leaves tags out while this month's AI spend is at
  `ai.monthly_limit` and shows "Backfill paused". The tags step also stops before the next
  video once the limit is reached. The backfill picks up again at the next heartbeat, a
  settings change or a restart, once there is room (a new month, or a higher limit).
- **Stale apps.** An app not heard from for 7 days stops turning modules on: no new work for
  it (a queued step that only it needed is skipped), and everything already found stays.

`GET /api/v1/modules` (any data scope) lists every module with `on`, `state`, `detail`,
`requested_by`, `waiting_for_approval`, `approved_for` and `backfill`. Allowing and stopping
(`POST /api/v1/modules/{module}/approve` and `/revoke` with `{"app": "fanscut"}`) is for the
person only (the admin key or a signed-in browser): an app key cannot approve its own spending.

```yaml
# config.yaml
apps:
  auto_approve_costly: false
  approved:
    tags: [fanscut]
```

## From Python: `register_app()`

```python
from marcarr.client import register_app

app = register_app("doblarr", ["subtitles", "scenes"],
                   url="http://marcarr:7470", api_key=os.environ["MARCARR_KEY"],
                   version=__version__, base_url="http://doblarr:8080",
                   heartbeat=True)          # a daemon thread re-registers every 6 hours
if not app.reply.modules["scenes"].enabled:
    log.warning("Marcarr: %s", app.reply.modules["scenes"].detail)
...
app.stop()                                  # or: with register_app(...) as app:
```

The first registration raises `APIError` (bad key, refused URL, name taken). A failed
heartbeat is logged, kept in `app.last_error` and tried again within 5 minutes.
`interval=` changes how often; `client=` reuses a `MarcarrClient`. Without `heartbeat=True`
it registers once (`app.beat()` sends another). `MarcarrClient.register_app()`,
`.apps()` and `.modules()` are the plain calls.
