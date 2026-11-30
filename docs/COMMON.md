# marcarr.common

Shared infrastructure for Marcarr and the apps next to it (FansCut, Doblarr). It imports
with a plain `pip install marcarr`: no numpy, Pillow or Prompture. Marcarr itself runs
on it, so it is tested by Marcarr's whole suite as well as `tests/test_common.py`.

| Module | What it gives you |
| --- | --- |
| `marcarr.common.errors` | `MarcarrError` (alias `AppError`), `ConfigError`, `NotFoundError`, `ClientError(status, retry_after)` and its typed kinds (`AuthError`, `ForbiddenError`, `RemoteNotFoundError`, `RateLimitedError`, `ServerError`, `ClientConnectError`, `ClientTimeoutError`), `FFmpegError`, `JobCancelled` |
| `marcarr.common.db` | `Database(path, migrations)`: one SQLite connection behind a lock, WAL, `transaction()`, `query/one`, `execute` (returns the rowcount), `version`; `dumps()` for compact JSON |
| `marcarr.common.jobs` | `JobStore(db, lanes, default_lane, exclusive)`, `Worker(store, handlers, threads=..., pausable=...)`, `JobContext`, `JOBS_TABLE` |
| `marcarr.common.config` | `ConfigBase`, `Secret()`, `MASK`, `env_overrides`, `read_yaml` |
| `marcarr.common.clients` | `BaseClient` (every verb, per-call timeouts, retries, typed errors, capped image reads, `network=` proxy), `PlexClient`, `ArrClient`, `SonarrClient`, `RadarrClient` |
| `marcarr.common.net` | `NetworkCfg`, `apply_proxy`, `proxies_for`, `is_local`: the outbound proxy, skipped for LAN servers |
| `marcarr.common.fileio` | `atomic_write`, `atomic_write_json`, `write_text`, `write_json`, `replace_file` (Windows retry), `read_json`, `sha256_file`, `sha256_bytes`, `inside` |
| `marcarr.common.security` | `GuardMiddleware`, `host_allowed`, `cross_site`, `rate_limit`, `take` |
| `marcarr.common.logs` | `setup(data_dir, name, path=, level=, uvicorn=)`: console + rotating file, `<NAME>_LOG_LEVEL` / `LOG_LEVEL`; `fold_uvicorn`, `subscribe` (live log lines), `recent`, `set_mask`, `parse_level` |

## Database and migrations

```python
from marcarr.common.db import Database
from marcarr.common.jobs import JOBS_TABLE

MIGRATIONS = [JOBS_TABLE, "CREATE TABLE renders (id TEXT PRIMARY KEY, ...);"]
db = Database("data/myapp.db", MIGRATIONS)
```

Step *i* brings the database from `user_version` *i-1* to *i*, in one transaction:
a step that fails leaves the database as it was. A step is SQL text or a function
returning it. Never edit a released step; append a new one.

## Jobs

```python
store = JobStore(db, lanes={"render": "heavy"}, exclusive="video")
worker = Worker(store, {"render": render, "sync": sync},
                threads={"light": 1, "heavy": 2}, pausable=("heavy",), name="myapp")
worker.start()
worker.submit("render", "Snow Film", {"video": "v1", "after": detect_job_id})
```

A handler is `fn(payload, ctx) -> dict`. Use `ctx.progress(0.5, "msg")`,
`ctx.phase(i, n, name)` and `ctx.check()` (raises `JobCancelled` once cancelled).
Kinds not in `lanes` run in `default_lane` ("light"). A payload's `after` (a job id
or a list) holds it until those jobs finish; with `exclusive="video"`, two jobs for
the same video never run together. Submitting a twin of a queued job returns that job.
Jobs left running by a crash are queued again on `start()`.

## Config

```python
class Config(ConfigBase):
    ENV_FIELDS = {"MYAPP_PLEX_TOKEN": "plex.token"}  # also MYAPP_PLEX_TOKEN_FILE
    READ_ONLY = ("server.port",)                      # the settings API may not change
    SECRET_MAPS = ("ai.keys",)                        # every value of the dict is secret
    OPAQUE = ("analysis.steps",)                      # replaced whole, not merged
    plex: PlexCfg = Field(default_factory=PlexCfg)    # PlexCfg.token = Secret()

    ECHOED = ("faces.models",)                        # extras GET /settings adds; dropped on PUT
    CONFIG_MIGRATIONS = (m1, m2)                      # file layout steps; config_version = 2
    BACKUPS = 5                                       # timestamped copies kept by save()
    ON_BAD_FILE = "reset"                             # default "raise"; see below
    KEEP_UNKNOWN = True                               # default False; see below

cfg = Config.load("config.yaml")     # missing file = defaults; migrated; env on top
body = cfg.masked()                  # secrets as "••••"
cfg = cfg.merge_update(incoming)     # "••••" keeps the stored secret; unknown keys refused
cfg = cfg.merge_update(incoming, view=body)    # extras sent back as shown are ignored
cfg = cfg.merge_update(change, caller="local")  # in-process code may change READ_ONLY fields
cfg.save("config.yaml")              # atomic, 0600, old file backed up; env values not written
cfg.save("config.yaml", only=["dub.voices", "plex"])   # just these; the rest of the file stays
cfg.save("config.yaml", minimal=True)  # only what differs from the defaults
cfg.diff(other)                      # {"dub.voices": (2, 3), ...}
job_cfg = cfg.with_overrides({"dub.voices": 4})        # validated copy for one job, never saved
```

- **Backups.** `save()` first copies the file to `config.yaml.<YYYYmmdd-HHMMSS-ffffff>.bak`
  (mode 0600: it holds the same secrets) and keeps the newest `BACKUPS`; `backups(path)`
  lists them. A save that changes nothing writes nothing.
- **File migrations.** The file carries `config_version`, the count of `CONFIG_MIGRATIONS`.
  Each step takes the raw mapping at version *N-1* and returns it at *N*. `load()` runs the
  missing steps (override the `migrate()` classmethod to add checks), keeps the old file as
  `config.yaml.pre-migrate.bak` and writes the new one. A step that changes nothing does not
  rewrite a hand-written file; a file from a newer version is refused with `ConfigError`.
  `parse()`, `masked()` and `merge_update()` ignore `config_version`.
- **Read-only per caller.** `READ_ONLY` guards the settings API (`caller="http"`, the
  default). The app's own code and the CLI pass `caller="local"`.
- **Echoes.** A settings page posts back the whole object it was shown. `ECHOED` paths are
  always dropped; with `view=` (what GET returned) any other unknown key, or a READ_ONLY value
  shown differently (a resolved path), that comes back unchanged is ignored. A changed one is
  still refused.
- **A file that cannot be read.** By default (`ON_BAD_FILE = "raise"`, Marcarr's choice) a
  file that is not YAML, not a mapping, or holds values that do not validate stops the app
  with `ConfigError`. With `"reset"` (or `load(path, on_bad_file="reset")`) an unreadable
  file is copied to `config.yaml.corrupt-<stamp>.bak` (0600, never rotated away) and the
  defaults load; invalid values are dropped one at a time and the rest kept (the whole file
  is reset only when that is not enough). Each step is logged as a warning and listed in
  `cfg.load_warnings`. The file is not rewritten until the app saves. A file from a newer
  version is still refused.
- **Unknown keys.** By default keys the model does not know are dropped on the next save.
  `KEEP_UNKNOWN = True` remembers them at load (at any depth of the section models) and
  writes them back, so a newer version's settings or a hand-written key survive an older
  app. The settings API still refuses unknown keys sent to it.
- **Partial and minimal saves.** `save(path, only=[...])` writes just those dotted paths or
  sections from this object onto the file as it is now, so another process's change to
  another section is kept; an unknown path is a `ConfigError`. `save(path, minimal=True)`
  leaves out values equal to the defaults (every field needs a default). `diff(other)` lists
  what differs, by dotted path.
- **Per-job overrides.** `cfg.with_overrides({"dub.voices": 4, "plex": {...}})` returns a
  validated copy (unknown paths and bad values raise `ConfigError`; READ_ONLY does not
  apply). Pass the copy to the job; the app's config and the file are untouched. To let a
  job carry its overrides through a queue, store the mapping with the job and call
  `with_overrides` when it starts, so a settings change made in between still applies to
  everything the job did not override.

## Files

Every write goes to a temp file beside the target and is renamed over it, so a crash
leaves the old file or the new one, never half of each. On Windows an indexer or a
scanner may hold the new file for a moment and the rename fails with "Access is denied"
or a sharing violation; `replace_file` (used by every write) retries for about a second.
Elsewhere a `PermissionError` is real and raised at once.

```python
from marcarr.common import fileio

fileio.write_json(path, data)          # atomic; also write_text, atomic_write(path, bytes)
fileio.atomic_write(path, text, mode=0o600, backup=True)   # keeps <name>.bak
fileio.write_json(path, data, newline=False)   # no trailing newline
state = fileio.read_json(path)         # {} when missing, unreadable, not JSON or not an object
fileio.read_json(path, default=[], object_only=False)
fileio.sha256_file(path)               # hex, read a megabyte at a time; sha256_bytes(data)
fileio.inside(path, roots)             # symlinks resolved, case-blind on Windows
```

**File modes.** Without `mode=` a write keeps the mode of the file it replaces, or, for a new
file, what the umask gives (0o644 usually), so Kometa, a media server or another account can
still read it. Marcarr's own `config.yaml` and its backups are written with `mode=0o600`
explicitly; pass `mode=0o600` for anything secret in your app. (Before 0.3.1 a write without
`mode=` was always owner-only.)

`fileio.default_mode()` and `fileio.current_umask()` read the umask without changing it
(on Linux, from `/proc/self/status`; elsewhere by creating a throwaway file with mode
0o666 and letting the kernel apply the umask). They never call `os.umask`, which would
briefly set it to 0 and could leave a file another thread creates in that moment
world-writable. The same is true of `atomic_write` itself: its temp file is created
0o666 so the kernel applies the umask, rather than using `mkstemp` (which is always 0600).

## Logging

```python
from marcarr.common import logs

logs.setup(cfg.data_dir, "doblarr")                 # console + <data_dir>/doblarr.log
logs.setup(None, "doblarr", path=cfg.log_file)       # a file of your choosing
logs.setup(cfg.data_dir, "doblarr", uvicorn=True)    # then uvicorn.run(app, log_config=None)
stop = logs.subscribe(lambda line: bus.publish("log", line), level="INFO")
logs.recent(100)                                     # the last lines, for a page opened late
logs.setup(None, "doblarr", path=p, format="%(asctime)s %(levelname)-7s %(name)s | %(message)s",
           datefmt="%Y-%m-%d %H:%M:%S", verbose=args.verbose, env_wins=True)
```

The level is the first of: `verbose=True` (DEBUG), `level=`, `<NAME>_LOG_LEVEL`,
`LOG_LEVEL`, INFO. With `env_wins=True` the two environment variables come first, so a
deployment can quiet a `--verbose` app. `format=` and `datefmt=` set the line layout. With `uvicorn=True` (or `fold_uvicorn(level)`) uvicorn's loggers lose
their own handlers and go through yours, scrubbed; access lines (one per request) are
kept only at DEBUG. Calling `setup` again adds nothing twice; a different `path`
replaces the file.

`parse_level(value, unknown_level=...)` accepts the usual names and the WARN/ERR/CRIT/FATAL
aliases. An unrecognized name returns `unknown_level` (default `None`, meaning "not a
level"); it never raises. Pass `unknown_level=` through `setup` / `resolve_level` too, so
an unknown `DOBLARR_LOG_LEVEL` can mean INFO instead of "not set".

`set_mask(mask)` is the process-wide redaction default (`redact.set_mask`, what `scrub()`
uses). `set_mask(mask, logger="doblarr")` (a name, a Logger, or `""` for the root)
overrides it for that logger and its children only; `mask=None` drops the override (or
restores `••••` globally). `setup(..., mask=)` still sets the default as well as the
handlers it creates.

`subscribe(callback, level)` calls `callback(line)` for each record, where `line` is
`{"at", "level", "logger", "message"}` (UTC time, secrets scrubbed), and returns a
function that unsubscribes. `at=False` omits the `at` field (also on `recent(..., at=False)`).
`handler_class=` is a `logs.StreamHandler` subclass used as the live-log hub; override
`line_for` to change the dict. The callback runs on the logging thread, so hand the line to
a queue or an event bus. A callback that raises is dropped; one that logs does not hear
its own line. `recent(n, level)` gives the last lines at INFO and above (500 kept).

## Outbound proxy

```python
from marcarr.common.net import NetworkCfg, apply_proxy

class Config(ConfigBase):
    ENV_FIELDS = {"MYAPP_PROXY": "network.proxy"}
    network: NetworkCfg = Field(default_factory=NetworkCfg)   # proxy (a Secret), proxy_bypass_local

PlexClient(url, token, network=cfg.network)   # a LAN Plex goes direct
apply_proxy(session, cfg.network)              # a session for internet calls
apply_proxy(session, cfg.network, url)         # a session for one server
```

`is_local(url)` is true for loopback, private and link-local IPs, single-label names
(`sonarr`, Docker service names) and `.local/.lan/.home/.internal/.localdomain/.home.arpa`;
no DNS lookup. A local target skips the proxy and `HTTP(S)_PROXY` from the environment
(unless `proxy_bypass_local` is off). A configured proxy wins over `HTTP(S)_PROXY`; the
environment's CA bundle (`REQUESTS_CA_BUNDLE`) is kept. With no proxy configured, requests'
usual environment handling applies. `proxies_for(network, url)` gives the mapping for a
single call. This is the same behaviour as FansCut's `net.py`, so FansCut can drop it.

## Plex and the *arrs

`PlexClient(url, token)` sends the token in a header, never in the URL. Besides
listing (`sections`, `movies`, `shows`, `episodes`, `metadata`) it can
`set_labels`, `refresh_section`, `find_in_section(section, title)` (exact title),
`create_playlist(title, rating_keys)`, `collection_id(...)` and `add_to_collection(...)`.
It also has the calls Doblarr makes: `section_items(section)` (every item with its guids,
120 s timeout), `leaves(rating_key)` (60 s), `image(path)` -> `(bytes, content_type)`,
`find(section, type_num, title, year)` (exact title first, then the year),
`items_with_label(section, type_num, label)`, `add_label` / `remove_label` (one label,
the others kept, labels locked), `refresh_item(rating_key)` (PUT, POST on older servers),
and the static `external_ids(item)` (`{"tvdb": .., "tmdb": ..}`) and
`audio_languages(item)`. `RadarrClient` / `SonarrClient` build on `ArrClient`
(`system_status`, `tags`, `quality_profiles`).

### Calls of your own

Subclass `BaseClient` (or use it directly) for any other service:

```python
c = BaseClient("http://voicebox:8000", timeout=30, headers={"X-Api-Key": key})
c.get("/status")                                   # parsed JSON ({} for an empty body)
c.post("/generate", json=body, timeout=600)        # per-call timeout (0 or None: the client's)
c.put("/items/5", params={"x": 1}, expect="none")  # expect: json, bytes, text, response, none
c.delete("/items/5")
c.request("PATCH", "/items/5", json={...}, retry=True)
with open("clip.wav", "rb") as fh:                 # multipart upload
    c.post("/transcribe", files={"file": ("clip.wav", fh, "audio/wav")}, data={"model": "base"})
```

`files=` is as for `requests` (a dict or list of pairs; a file, bytes or a `(name, file,
content_type)` tuple); `data=` carries the other form fields. A POST is sent once unless
`retry=True`; a retried upload rewinds its file objects first, and is not resent if one
cannot be rewound.

A POST is sent once unless `retry=True`, or the client has `retry_post=True` (a class
attribute or `BaseClient(..., retry_post=True)`). Doblarr's Arr client sets this so every
verb retries unless a call passes `retry=False`.

An empty JSON body is `{}` by default. `strict_json=True` (class attribute, constructor, or
per-call `request(..., strict_json=True)`) raises `ClientError` ("sent an empty reply")
instead, which is what a service that always returns a body should use.

`expect_for` (class attribute or constructor) maps a method, or a `(method, path)` prefix,
to an `expect=` value so `strict_json` can stay on as a class default while empty-body
routes accept no reply. A per-call `expect=` always wins; the longest matching prefix is
used, then the method, then `"json"`. `PlexClient` already maps its empty-body PUTs and
the refresh POST fallback this way (`set_labels`, section refresh, label edits, adding
playlist or collection items). Creating a collection (`PUT /library/collections`) or a
playlist (`POST /playlists`) still expects JSON.

`timeout=None` and `timeout=0` both mean the client's default timeout; a positive number is
for that call only.

**Per-service errors.** Override `map_error(exc, resp, method, path)` to reword every error the
client raises, read the service's own error body from `resp` (None when nothing came back),
or return your own `ClientError` subclass (keep `status` and `retry_after`; retrying reads
them). It is called for each failure, including the ones retried, and for `get_image`. The
return value **must** be a `ClientError`: anything else raises `TypeError` (so retries are
not silently dropped).

```python
class SpeechClient(BaseClient):
    service = "voicebox"
    def map_error(self, exc, resp, method, path):
        if resp is not None and resp.status_code == 400:
            return SpeechError(f"voicebox: {resp.json().get('detail')}", 400)
        return exc
```

**Retry logging.** Each retry logs one WARNING on `marcarr.common.clients` (service, verb,
path, error, attempt, wait; never the query string, which may hold a key). Set
`log_retries = False` on the client to silence it, or set `on_retry = fn(error, attempt,
delay)` to show retries in your own UI. A callback that also takes `method` and `path`
(five arguments, or `*args`) is given them too; a three-argument callback is unchanged.
An exception in the hook is logged and ignored.

Transient failures (unreachable, timed out, 429, 5xx) are retried with backoff
(`max_retries`, `backoff`, honouring `Retry-After` up to `max_wait`), but only for
idempotent verbs (GET, HEAD, PUT, DELETE, OPTIONS): a POST or PATCH is sent once unless
`retry=True`. `_get(path, params, timeout=None)` still works for older code.

Failures are `ClientError` (with `.status` and `.retry_after`), raised as the kind that
says what happened:

| Error | When | What to do |
|---|---|---|
| `AuthError` | 401 | the key or token is wrong: ask for a new one |
| `ForbiddenError` | 403 | the key works but may not do this (a scope or permission): do **not** treat it as a bad key |
| `RemoteNotFoundError` | 404 from the service | the item is gone; not `NotFoundError`, which is a local 404 |
| `RateLimitedError` | 429 | wait `retry_after` |
| `ServerError` | 5xx | the service failed; try later |
| `ClientConnectError` | unreachable (refused, DNS, TLS) | `status` is None |
| `ClientTimeoutError` | no answer within the timeout | `status` is None |

Other 4xx are plain `ClientError`. `error_for_status(message, status)` builds the right one.

## Request guard

```python
from marcarr.common.security import GuardMiddleware, rate_limit

app.add_middleware(GuardMiddleware, get_allowed=lambda: cfg.server.allowed_hosts)

@router.post("/keys", dependencies=[Depends(rate_limit("keys", 10, 60))])
```

The middleware serves loopback, private IPs and LAN names (`marcarr`, `nas.local`), plus
whatever `get_allowed()` and `MARCARR_ALLOWED_HOSTS` list; other Host headers get 421 (DNS
rebinding). Writes a browser marks as cross-site get 403. It also adds nosniff and
no-framing headers.

## Old import paths

`marcarr.errors`, `marcarr.clients.base` and `marcarr.clients.plex` re-export the
common versions. `marcarr.db.Database` and `marcarr.jobs.JobStore`/`Worker` are
Marcarr's own setup (its schema, its lanes) on top of the common classes.
