# marcarr.common

Shared infrastructure for Marcarr and the apps next to it (FansCut, Doblarr). It imports
with a plain `pip install marcarr`: no numpy, Pillow or Prompture. Marcarr itself runs
on it, so it is tested by Marcarr's whole suite as well as `tests/test_common.py`.

| Module | What it gives you |
| --- | --- |
| `marcarr.common.errors` | `MarcarrError` (alias `AppError`), `ConfigError`, `NotFoundError`, `ClientError(status, retry_after)`, `FFmpegError`, `JobCancelled` |
| `marcarr.common.db` | `Database(path, migrations)`: one SQLite connection behind a lock, WAL, `transaction()`, `query/one/execute`, `version`; `dumps()` for compact JSON |
| `marcarr.common.jobs` | `JobStore(db, lanes, default_lane, exclusive)`, `Worker(store, handlers, threads=..., pausable=...)`, `JobContext`, `JOBS_TABLE` |
| `marcarr.common.config` | `ConfigBase`, `Secret()`, `MASK`, `env_overrides`, `read_yaml` |
| `marcarr.common.clients` | `BaseClient` (retries, capped image reads), `PlexClient`, `ArrClient`, `SonarrClient`, `RadarrClient` |
| `marcarr.common.fileio` | `atomic_write`, `atomic_write_json` |
| `marcarr.common.security` | `GuardMiddleware`, `host_allowed`, `cross_site`, `rate_limit`, `take` |
| `marcarr.common.logs` | `setup(data_dir, name)`: console + rotating `<name>.log`, `<NAME>_LOG_LEVEL` |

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

cfg = Config.load("config.yaml")     # missing file = defaults; env on top
body = cfg.masked()                  # secrets as "••••"
cfg = cfg.merge_update(incoming)     # "••••" keeps the stored secret; unknown keys refused
cfg.save("config.yaml")              # atomic; values from the environment are not written
```

## Plex and the *arrs

`PlexClient(url, token)` sends the token in a header, never in the URL. Besides
listing (`sections`, `movies`, `shows`, `episodes`, `metadata`) it can
`set_labels`, `refresh_section`, `find_in_section(section, title)` (exact title),
`create_playlist(title, rating_keys)`, `collection_id(...)` and `add_to_collection(...)`.
`RadarrClient` / `SonarrClient` build on `ArrClient` (`system_status`, `tags`,
`quality_profiles`). GETs retry on timeouts, 429 and 5xx; 401/403 fail at once.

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
