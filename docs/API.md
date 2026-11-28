# Embedding Marcarr: `marcarr.api`

Three ways to build on Marcarr:

| You want to... | Use | Install |
| --- | --- | --- |
| talk to a running Marcarr over HTTP (Doblarr, scripts) | `marcarr.client` ([CLIENTS.md](CLIENTS.md)) | `marcarr` |
| reuse the database, job queue, config, Plex/*arr clients | `marcarr.common` ([COMMON.md](COMMON.md)) | `marcarr` |
| run a Marcarr inside your program (tests, one-process apps) | `marcarr.api` (this page) | `marcarr`; `marcarr[analysis]` to analyse |

`marcarr.api` is the stable surface. The names below keep working across minor
versions; a change that breaks them bumps `api.API_VERSION` and is called out in the
release notes. Anything else (`marcarr.core`, `marcarr.stages.*`, `marcarr.routes.*`)
is internal and may change in any release. `tests/test_public_api.py` pins this list.

## A Marcarr in your process

```python
from fastapi.testclient import TestClient
from marcarr import api

core = api.make_core({"server": {"data_dir": str(tmp / "marcarr")}, "setup_done": True})
http = TestClient(api.create_app(core))       # /api/v1/... and the web UI
http.get("/api/v1/tags/vocabulary").json()

core.store.upsert_title({"id": "movie:tmdb:671", "type": "movie", "name": "Snow Film",
                         "sort_name": "snow film", "year": 2001, "tmdb_id": 671})
core.library.add_file("movie:tmdb:671", "/films/Snow Film (2001)/film.mkv")
core.worker.run_pending()                     # run queued jobs on this thread
core.close()
```

`make_core(cfg, cfg_path=None, *, start_worker=False)` takes a `Config` or a dict of
settings (validated like config.yaml). Without `cfg_path` the config file is
`<data_dir>/config.yaml`. The worker threads start only with `start_worker=True`;
otherwise run jobs by hand with `core.worker.run_pending()`.

## Names

| Name | What |
| --- | --- |
| `Core` | the running service: `cfg`, `store`, `jobs`, `worker`, `library`, `pipeline`, `save_config()`, `forget_caps()`, `close()` |
| `make_core` | a `Core` from settings, worker off |
| `create_app(core)` | the FastAPI app |
| `Views(core)` | database rows -> the API's shapes (`ui/src/api/types.ts`) |
| `Config`, `load_config(path)`, `save(cfg, path)`, `merge_update(cfg, body)`, `default_path()`, `MASK` | config.yaml (a `marcarr.common.config.ConfigBase`) |
| `MarcarrError`, `ConfigError`, `NotFoundError`, `ClientError`, `JobCancelled` | errors |
| `STEPS` | the analysis steps in order |
| `ANALYSIS_FORMAT` | `"marcarr-analysis/1"`, the format of `/videos/{id}/analysis` |
| `API_VERSION`, `__version__` | this surface's version, the package version |

Helper modules (their functions listed in `tests/test_public_api.py` are kept):

| Module | Use |
| --- | --- |
| `api.vocab` | the tag list: `public()`, `get`, `name`, `family`, `find`, `cut_tags`, `content_tags`, `use_custom` |
| `api.index` | scenes from shots and subtitles: `build`, `group_scenes`, `snap`, `quiet_start`/`quiet_end` |
| `api.cast` | cast from Plex/TMDB and name matching: `from_plex`, `fetch_tmdb`, `match_person`, `resolve_people` |
| `api.subs` | subtitle files and tracks |
| `api.tagger` | the AI tagging passes: `text_pass`, `look`, `windows`, `merge` |
| `api.label` | tagging prompts and merging: `read`, `look`, `merge` (needs `marcarr[analysis]`) |
| `api.signals` | measured signals (dark, loud...): `frames`, `levels`, `measure` (needs `marcarr[analysis]`) |

Apps talking to Marcarr over HTTP use `marcarr.client` instead (docs/CLIENTS.md, docs/APPS.md):
`register_app` (retries, `timeout`, `on_reply`, `base_url="auto"` with `port`),
`MarcarrClient.app_modules(name)`, `remove_app(name)` and `backfill()`, and
`verify_webhook` for the signed `modules.changed` push. Shared infrastructure (clients, fileio,
logging, ConfigBase) is `marcarr.common` (docs/COMMON.md).

`import marcarr.api` works with a plain `pip install marcarr`; `api.label` and
`api.signals` load numpy on first use. Analysing a video (`core.pipeline`, the
`analyse` job) needs `marcarr[analysis]`.

## In tests: faking the AI

FansCut's scene tests patch the two AI calls so no model runs:

```python
monkeypatch.setattr(api.label, "read", fake_read)
monkeypatch.setattr(api.label, "look", fake_look)
monkeypatch.setattr(api.tagger, "text_pass", lambda *a, **k: [])
```
