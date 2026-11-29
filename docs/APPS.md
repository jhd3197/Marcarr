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
`forced_off`, `unavailable`, `blocked`, `off`) and a `detail` for people, plus `effective`,
`reason`, `blocked_by` and `degraded_by` (see [Dependencies](#dependencies)). The reply
also has `progress` (how far the library is for the app's modules) and, for an app
registered over HTTP, `webhook_secret` (see [Pushes](#pushes-modules-changed)). See
[Which modules run](#which-modules-run).

4. The app sends the same call again every `heartbeat_seconds` (6 hours). The call is an
   idempotent upsert: it updates the version, needs and URLs and is the heartbeat. An app
   not heard from for 7 days shows as **stale**.

Rules:

- `name`: 1-40 characters, `a-z 0-9 . _ -`, lower-cased. At most 20 `needs`.
- `webhook_progress` (optional, default false): `modules.changed` pushes also carry the app's
  backfill progress (see Pushes).
- `base_url` and `webhook_url` pass the same outbound URL check as webhooks (http/https only,
  never a cloud metadata address; `server.outbound_allow` to permit more). `webhook_url`
  receives `modules.changed` pushes (below); for the other events add a webhook in
  Settings > Webhooks.
- **`base_url: "auto"`** with `"port": 8080` (an app that does not know its own address,
  in Docker for example) becomes `http://<the address the call came from>:8080`. The address
  is the connection's peer, or, only when the peer is one of `server.trusted_proxies`, the
  address that proxy forwards in `X-Forwarded-For`; a header from anyone else is ignored.
  IPv6 addresses get brackets. It is worked out again on every heartbeat. A `webhook_url`
  that starts with `/` (`"/hooks/marcarr"`) is joined to `base_url`. The result passes the
  URL check like any other.
- A name belongs to the key that registered it first. Another app key gets `409`. The admin
  key may always register or refresh it.
- An app installed inside Marcarr (below) cannot be registered over HTTP while installed (`409`).
- `30` calls per minute per caller.
- **A wrong key is `401`, even from Marcarr's own machine.** A call from loopback with *no*
  key is allowed during setup and while `server.trust_localhost` is on, but a key that is
  sent is always checked: an unknown or deleted key gets `401 unknown API key` (and, after
  20 wrong keys a minute, `429`), never the keyless loopback access. So an app on the same
  machine that keeps an old key in its settings fails loudly instead of quietly working
  without one. Fix the key, or send none. A `403` means the key is valid but lacks the
  scope (`apps:register` here): do not throw the key away.

`GET /api/v1/apps` and `GET /api/v1/apps/{name}` (any key with a data scope) list what is
registered.

`GET /api/v1/apps/{name}/modules` gives the `modules` and `progress` parts of the register
reply without registering. The app's own `apps:register` key may read it (that key may read
nothing else), as may any key with a data scope and the person. Another `apps:register`-only
key gets `403`.

`DELETE /api/v1/apps/{name}` forgets an app. Allowed for **the person** (the admin key or a
signed-in browser) and for **the app's own `apps:register` key** (the key that registered
the name), so an app can unregister itself when it is uninstalled. Any other key gets `403`,
data keys included: removing an app can turn modules off for everyone. An app installed
inside Marcarr gets `409` (uninstall it; it would come back at the next start). The
modules only it needed stop getting new work; what was found stays; the other apps are
told (below). Registering again brings it back.

### Pushes: `modules.changed`

When something changes what an app's modules block would say (Settings, an approval,
another app registering or being removed, a module becoming blocked), Marcarr POSTs it to
the app's `webhook_url` instead of waiting for the next heartbeat:

```json
{"event": "modules.changed", "at": "2026-11-28T18:00:00", "app": "doblarr",
 "modules": {"scenes": {"status": "available", "enabled": false, "state": "forced_off", "...": "..."}}}
```

The call is signed exactly like a webhook (`X-Marcarr-Signature-V2` over
`"<timestamp>.<body>"`, `X-Marcarr-Timestamp`, `X-Marcarr-Event: modules.changed`) with the
app's own secret, the `webhook_secret` in every register reply (the same one each time; it
only goes to the key that owns the name). Check it with
`marcarr.client.verify_webhook(body, secret, headers)`. The URL is checked again when sent
(DNS resolved, so a name that now points at a metadata address is refused), redirects are not
followed, and the timeout is 10 seconds. A block is sent once; one that did not arrive (not
a 2xx) is sent again at the next change or heartbeat. The app that is registering gets no
push for that call: the reply says the same. Apps without a `webhook_url`, and apps
installed inside Marcarr, get none.

Send `"webhook_progress": true` when registering and each push also carries
`"progress"`: the app's backfill progress, the same object as the register reply's
(`{"needs": [...], "total", "done", "left", "percent"}`; null for an app with nothing to do).
Progress never causes a push by itself (it changes all the time during a backfill); it rides
along when a module change does. Register again without it to stop. The app list shows
`webhook_progress`.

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
- **Catch-up never jumps the queue.** Those analyses run on their own lane, up to
  `apps.backfill_at_once` at a time (default 1), separate from `analysis.at_once` (films you
  start with Analyse, or when Plex adds one). A film you start always goes first: if the same
  video was already waiting as catch-up, that job is promoted. Pause catch-up from Settings >
  Connected apps (`POST /api/v1/backfill/pause` and `/resume`; the person only). Optional
  quiet hours (`apps.backfill_window_start` / `backfill_window_end`, default off) start no new
  catch-up outside the window; a job already running finishes. `apps.backfill_low_priority`
  (default on) runs ffmpeg and the rest of the analysis at a lower OS priority (`nice` 10 on
  Linux, `BELOW_NORMAL` on Windows) so a film you start is not slowed down. `GET /api/v1/backfill`
  shows whether it is paused, inside the window, and how many jobs are queued. These settings
  are also in Settings > Analysis.
- **The AI limit.** A backfill leaves tags out while this month's AI spend is at
  `ai.monthly_limit` and shows "Backfill paused". The tags step also stops before the next
  video once the limit is reached. The backfill picks up again at the next heartbeat, a
  settings change or a restart, once there is room (a new month, or a higher limit).
- **Stale apps.** An app not heard from for 7 days stops turning modules on: no new work for
  it (a queued step that only it needed is skipped), and everything already found stays.

### Dependencies

Some steps read others. **Hard** inputs are needed: scenes and signals need shots; faces and
tags need scenes (and so shots). **Soft** inputs are used when there: scenes and signals read
subtitles, faces and tags read the cast.

- A module whose hard input is forced off in Settings, cannot run, or is itself blocked is
  `state: "blocked"`, `enabled: false`, with `blocked_by` (`["shots"]`) and a `reason`
  ("Needs shots is turned off in Settings").
- A module whose soft input is off still runs (`state: "on"`, `enabled: true`) but is
  `effective: "degraded"` with `degraded_by` (`["subtitles"]`) and a `reason` ("Runs without
  subtitles: subtitles is turned off in Settings"). Scenes without subtitles are cut from shots
  alone, so an app that relies on dialogue may want to warn.
- Otherwise `effective` is the `state` and `reason` is the `detail`.

### Progress

`GET /api/v1/backfill` adds `modules` (per module: `total`, `done`, `queued`, `running`,
`failed`, `left`, `percent`, counted over current videos; a video where the step does not
apply is not counted) and `apps` (per active app: `needs`, `total`, `done`, `left`,
`percent`, summed over its modules). The register reply and `/apps/{name}/modules` carry
the app's own entry as `progress`. Counts are cached for 5 seconds.

`GET /api/v1/modules` (any data scope) lists every module with `on`, `state`, `detail`,
`effective`, `reason`, `blocked_by`, `degraded_by`, `requested_by`, `waiting_for_approval`,
`approved_for` and `backfill`. Allowing and stopping
(`POST /api/v1/modules/{module}/approve` and `/revoke` with `{"app": "fanscut"}`) is for the
person only (the admin key or a signed-in browser): an app key cannot approve its own spending.

```yaml
# config.yaml
apps:
  auto_approve_costly: false
  approved:
    tags: [fanscut]
  backfill_at_once: 1
  backfill_low_priority: true
  backfill_window_start: ""   # "01:00" to only start catch-up in a window
  backfill_window_end: ""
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

The first registration is retried when Marcarr cannot be reached, times out, answers
`429` or fails with a `5xx`: up to `retries=3` times, waiting `backoff=1` second and
doubling up to `max_backoff=60` (a `Retry-After` is honoured up to that cap). Pass
`retries=None` to keep trying until it works, from a background thread, so an app that
starts before Marcarr needs no loop of its own. A refusal is raised at once as `APIError`:
`401` (wrong key), `403` (the key lacks `apps:register`), `409` (the name belongs to
another key), `400` (a refused URL or a bad manifest); add statuses to `retry_statuses=`
to retry them too. `timeout=` (seconds) applies to every call, heartbeats included.

With `retries=None` two more answers are retried (with the same backoff), because for a
background thread they usually mean "not ready yet": a `200` that is not Marcarr's JSON reply
(a proxy or a login page) and a `404` (a Marcarr older than the app registry, being
upgraded). With a number they still fail at once.

**Stopping and watching the first registration.** Pass `stop=threading.Event()`; setting it
ends the retries and the waits between them at once with `RegistrationStopped` (an
`APIError` with `status` None). A call already on the wire ends within `timeout`. The
handle's heartbeat uses the same event, and `app.stop()` sets it, so one event stops
everything. `on_attempt_failed(attempt, error, next_delay)` is called after each failed call
(`attempt` from 1; `error` is a `BaseException`, typically `APIError`; `next_delay` is the
wait before the next one, `0.0` for the fallback below, `None` when it gives up and raises),
so the app can show "HTTP 401, trying again in 8 s". The same callback is used for failed
heartbeats (`error` is whatever the heartbeat raised; `next_delay` is the wait before the
next automatic beat, or `None` when you called `beat()` yourself); `beat()` also sets
`app.last_error` (`BaseException | None`, and clears it when a beat succeeds). An exception
in the callback is logged and ignored.

```python
stop = threading.Event()
threading.Thread(target=lambda: register_app(..., retries=None, stop=stop,
                 on_attempt_failed=lambda n, err, wait: status.update(error=str(err))),
                 daemon=True).start()
...
stop.set()                                  # at shutdown: returns within the call timeout
```

**A refused callback.** When Marcarr answers `400`/`422` to a registration that asked for
`base_url="auto"` or a `webhook_url` (it refuses the address: a metadata address, a name
that does not resolve, a missing `port`), `register_app` warns and registers again without
them (an explicit `base_url` is kept) rather than failing. `app.fallback` says why
(empty when all went through) and `app.dropped` lists what was left out
(`("base_url", "webhook_url")`); the app then gets no `modules.changed` calls, and the
heartbeats keep registering without them (use `app.reply.modules` or `app.beat()`). If the
second try is refused too, that error is raised. `fallback=False` raises on the first.

A failed heartbeat is logged, kept in `app.last_error` and tried again within 5 minutes.
`app.last_heartbeat` is when the last reply came (UTC), `app.reply` is that reply, and
`on_reply=` (or `app.on_reply = fn` later) is called with each reply, the first included,
so the app can refresh what it shows about its modules. An exception in it is logged and
does not stop the heartbeat.

The first reply is delivered once the handle is whole (heartbeat thread started,
`last_heartbeat` set), but still before `register_app()` returns to you, so a callback
cannot rely on the variable you assign its result to. Give it a second parameter and it is
called `on_reply(reply, handle)`; a one-argument callback (or one whose second parameter has
a default, unless that parameter is named `handle`) is called with the reply alone, as before.

```python
def on_reply(reply, app):                   # app is the AppHandle
    status.update(modules=reply.modules, beat=app.last_heartbeat, note=app.fallback)
```

```python
app = register_app("doblarr", needs, url=url, api_key=key, version=__version__,
                   heartbeat=True, timeout=10, retries=None, max_backoff=300,
                   on_reply=lambda r: status.update(r.modules))
```

`interval=` changes how often; `client=` reuses a `MarcarrClient`. Without `heartbeat=True`
it registers once (`app.beat()` sends another). `MarcarrClient.register_app()`,
`.apps()` and `.modules()` are the plain calls.
