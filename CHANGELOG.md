# Changelog

All notable changes to Marcarr. Versions follow [semantic versioning](https://semver.org/);
before 1.0 a minor version (0.x.0) may break things.

## 0.3.11

A fix for the release workflow that FansCut and other apps share. The app itself
is the same as 0.3.10. No database migration. Upgrade with
`pip install -U "marcarr[all]"` or pull the new image.

- `__version__` is `0.3.11`.
- The shared release workflow no longer fails by chance after it built the
  package. The check that the web pages are inside stopped reading too early.

## 0.3.10

The Windows and Linux downloads get a fixed ffmpeg. The app itself is the same
as 0.3.9. No database migration. Upgrade with `pip install -U "marcarr[all]"`
or pull the new image.

- `__version__` is `0.3.10`.
- The Windows, Linux x64 and Linux arm64 downloads contain ffmpeg 8.1, always
  the same build, checked by sha256. They used to take the newest build of the
  day, which had become ffmpeg 9. The macOS and musl downloads keep ffmpeg 6.
- The release tests make a small video with the ffmpeg in each download. They
  only asked for its version before.
- `release-reusable.yml` has a new input, `smoke_script`: a Python file that an
  app adds to the tests of its own downloads. See `docs/RELEASING.md`.

## 0.3.9

On Windows, stopping an analysis stops ffmpeg too. Nothing changes on Linux or
macOS, and films already analysed do not need a new run. No database
migration. Upgrade with `pip install -U "marcarr[all]"` or pull the new image.

- `__version__` is `0.3.9`. Needs Prompture 1.19.4 or later.
- On Windows, stopping an analysis or running into a time limit really ends
  ffmpeg when the one on PATH is a Chocolatey or Scoop launcher. The subtitle
  read went on through the whole film after a cancel, and a time limit
  (subtitles, loudness, clips, file info) only came back once ffmpeg was done.
  Marcarr's own ffmpeg calls also end with Marcarr now. 0.3.7 fixed this for
  the shots step only.
- The same goes for time limits on the ffmpeg calls that go through Prompture:
  the audio for transcription, and the frames for the tags step and the web
  UI (Prompture 1.19.4).

## 0.3.8

The desktop downloads for the dark-scene fix in 0.3.7. The app itself is the
same as 0.3.7. No database migration. Upgrade with
`pip install -U "marcarr[all]"` or pull the new image.

- `__version__` is `0.3.8`.
- Linux musl (Alpine) downloads build again. OpenCV is compiled from source
  there, and scikit-build 1.0 looked for a compiler Alpine does not have.
  0.3.7 went out on PyPI and GHCR only, because of this.

## 0.3.7

Camera cuts in dark scenes, and three fixes to the tags step. Films already
analysed keep their old shots until the shots step runs again. No database
migration. Upgrade with `pip install -U "marcarr[all]"` or pull the new image.

- `__version__` is `0.3.7`. Needs Prompture 1.19.3 or later.

- Shots step: camera cuts between dark shots are found, most of all in HDR
  films. The riddle scene of The Hobbit (2:18:21 to 2:23:30) was stored as
  one shot and has 87 cuts. Lightning, fast motion and rolling credits do
  not count as cuts. Compare two versions of a film only when both were
  analysed the same way.
- Shots step: a run that is stopped or times out no longer leaves ffmpeg
  reading the film when `ffmpeg` is a Chocolatey or Scoop launcher, and it
  reports the real reason instead of `[WinError 267]` (Prompture 1.19.3).
- Tags step: a weather or other tag the look step adds on its own (nobody
  proposed it) now needs a plain sighting. A hedged entry such as "snow on
  the ground/window", "maybe snow" or "snow?" no longer counts, so Hagrid's
  stormy July night in the hut (Sorcerer's Stone, 0:14:34) is not snow;
  plain "snow on the ground" or "snow falling / snowy roofs" still is. The
  look prompt and the snow hint say light through a window or lightning is
  not snow.
- Tags step: a stretch that only partly overlaps a tag of the same kind
  tags the rest of it (parts of 10 s or more) instead of being skipped
  whole, and the focused scene look still checks a scene the tag covers
  only part of. Sorcerer's Stone lost Christmas morning (1:29:50) and the
  Mirror of Erised scenes this way.

- The tags step no longer deletes a title's existing AI proposals before it
  can read the video. Previous proposals are replaced only after a successful
  run, so an unreachable file (or a run that fails mid-way) leaves them in
  place.

- `@marcarr/settings-kit` 0.1.6 (used by this release, not published separately yet): connection-panel
  `aria-label`s ignore a shown config key; `AboutLink` forwards extra
  anchor attributes; `--kit-danger-contrast` is documented; themeable
  `--kit-warning` / `--kit-warning-contrast`; `tokens.css` yellow theme
  is opt-in under `.msk-theme-dark` / `.msk-theme-light` only. See
  [packages/settings-kit/CHANGELOG.md](packages/settings-kit/CHANGELOG.md).

## 0.3.6

Settings-page confirm dialogs (#76), fewer false Christmas and Halloween
tags (#77), and settings kit 0.1.5 with a themeable accent and Doblarr's
kit gaps (#80). Database migration 9 adds a `found_by` column on tags
(existing rows stay valid). Upgrade with `pip install -U "marcarr[all]"`
or pull the new image. The shared settings kit ships separately as
`@marcarr/settings-kit` 0.1.5.

- `__version__` is `0.3.6`.

### Changed

- Settings uses the kit’s `UnsavedChangesDialog` (not `window.confirm`)
  when leaving with unsaved changes, and `ConfirmDialog` for Connected
  apps, Registered apps, and webhook confirmations (#76).
- `@marcarr/settings-kit` 0.1.5: themeable accent (`--kit-accent` and
  friends, falling back to the host accent then Marcarr yellow); optional
  `AboutPanel` Uptime row and `updatesHint`; `AboutLink` `onClick`; custom
  connection-panel labels; `ConfirmDialog` honours `danger`. See
  [packages/settings-kit/CHANGELOG.md](packages/settings-kit/CHANGELOG.md)
  (#76, #80).

### Fixed

- Settings kit `normalizeUrl` trims trailing slashes with a loop instead of
  a regular expression, closing a CodeQL alert (`js/polynomial-redos`) on
  uncontrolled input. A long run of slashes is handled the same way as
  before (an all-slash string still returns the original).
- Tags step: far fewer false Christmas and Halloween proposals. An audit of a
  real library found Christmas proposed on snow alone (8 times in one
  snowy-battle film), Halloween on bats and a pumpkin patch, all at 0.47-0.60
  confidence (#77).
  - The occasion cues are stricter. Snow is no longer a Christmas cue, and bats,
    bare pumpkins, black cats, cobwebs and witch hats are no longer Halloween
    cues. Bare "presents", "Santa" and "carol" are no longer heard as Christmas.
    The other occasions lost their generic cues too ("I do", "fair", "midnight",
    "turkey" and the like). Each occasion's hint now says what alone is not it.
  - A see cue counts only when the vision model names the whole cue as a
    phrase ("tree" is not "Christmas tree"). Before, any word that a cue
    contained, or that contained a cue, counted.
  - Searching closely no longer looks at every scene of 8 s or more. It looks
    only at the scenes around lines that say one of the tag's hear cues. A
    focused look answers no unless it sees one of the tag's own cues.
  - The look step may confirm an occasion the dialogue proposed but never adds
    one itself. The "always check the weather" rule applies to weather and
    time-of-day tags only. With nothing proposed, the look prompt no longer
    says "tag what you see".
  - The dialogue prompt no longer asks for 2 to 6 tags per stretch. A
    stretch with no tags is now preferred over filler.
  - A stretch around one generic word said aloud starts at 0.2 instead of 0.4.
    The occasion's own name, a phrase, or several cues close together still
    start it at 0.4.
  - New `tags.occasion_floor` setting (default 0.7; 0 turns it off). An
    occasion tag less sure than this is kept only when one of its see cues was
    seen and one of its hear cues was said around it.
  - `tags.search_closely` now defaults to `[]`. Occasions that a film's TMDB
    keywords name, or that its subtitles say aloud, are still searched for.
    A config that lists tags explicitly keeps them.

### Added

- Each tag now records which pass of the tags step proposed it, in `found_by`:
  `dialogue`, `look-add`, `hear-hit`, `search-closely-dialogue` or
  `search-closely-scene`. The value is in the tag API and `tag.proposed`
  events. Database migration 9 adds the column with a default of `""`, so
  older rows and tags added by people or apps read as `""` (#77).
- A tagging eval (`tests/fixtures/tagging_eval.json`) of synthetic cases with
  mocked model replies, run in CI with no media and no model calls. The
  audit's false positives are negatives, and true Christmas, Yule Ball and
  jack-o'-lantern scenes are positives (#77).

## 0.3.5

Fixes a crash on the settings page in 0.3.4, where the shipped UI bundle
contained two copies of React. The Python API is unchanged and there is
no database migration: upgrade with `pip install -U "marcarr[all]"` or
pull the new image. The shared settings kit remains
`@marcarr/settings-kit` 0.1.4 (the published tarball is unchanged).

- `__version__` is `0.3.5`.

### Fixed

- **UI:** the production Vite bundle no longer packs two copies of React.
  In 0.3.4, `npm ci` inside `packages/settings-kit` left a second React
  that kit hooks such as `useDraft` used, which crashed `/settings` with
  `Cannot read properties of null (reading 'useState')`. Vite now
  deduplicates `react` / `react-dom`, the kit's `node_modules` are removed
  after the kit build, and CI fails if the bundle has more than one React.

## 0.3.4

Release-pipeline fixes for FansCut and Doblarr, and settings kit 0.1.4
(shared About panel, confirm dialogs, and the other kit gaps from those
apps; #70). The Python API is unchanged and there is no database
migration: upgrade with `pip install -U "marcarr[all]"` or pull the new
image. The shared settings kit ships separately as `@marcarr/settings-kit`
(0.1.4).

- `__version__` is `0.3.4`.

### Added

- `@marcarr/settings-kit` 0.1.4: `MarcarrConnectionPanel` per-field and
  panel-level `disabled` / `readOnly`, custom hint text, and a Test hook
  that may return a result the app can render; `useUnsavedGuard` returns
  `wrapNavigate` so a plain `BrowserRouter` can guard programmatic
  `navigate()` (the data-router `blocker` path is unchanged) plus a
  built-in `UnsavedChangesDialog` Leave / Cancel prompt; `PathField`
  accepts optional `onTest`; `SecretField` Cancel restores the masked
  state; `UrlField` clears a hook-driven test result when `relatedKey`
  changes; every field type accepts `aria-label`; empty JSON in
  `TextAreaField` is valid (unset); `AuthPanel` uses the kit
  `ConfirmDialog` instead of `window.confirm()`; `AboutPanel` is the one
  About layout (Version, Updates with Check, Data folder, Logs, Links /
  Support), used by Marcarr’s own About section; `secretForTest` applies
  the masked-key rule (a masked key falls back to the stored key only
  when the URL equals the saved URL). See
  [packages/settings-kit/CHANGELOG.md](packages/settings-kit/CHANGELOG.md)
  and [docs/SETTINGS-SPEC.md](docs/SETTINGS-SPEC.md).
- `release-reusable.yml` `simulate_dev_push` input (dry-run only): callers
  can exercise the docker-only dev-image path from a branch dispatch. The
  image is built and not pushed; a run with `dry_run: false` fails fast.
  Marcarr's Release and Release fixture dry-run workflows expose it as a
  dispatch checkbox. See [docs/RELEASING.md](docs/RELEASING.md).

### Fixed

- **release pipeline (Doblarr gaps, #70):** joined `ui_package_dir` /
  `ui_dir` paths are normalized so `ui_package_dir: "."` no longer
  produces `././package-lock.json` (rejected by `setup-node`). The
  Windows installer is staged under a short path (`C:\b` or
  `%RUNNER_TEMP%\b`) before Inno Setup compiles, then renamed to the
  full asset name, so long branch names and versions stay under MAX_PATH.
  `data_dir_env` is honored by the launchers even when the config path is
  already set, defaults to `<PYTHON_MODULE upper>_DATA_DIR` when unset,
  and the smoke tests fail unless the app creates that folder (and, when
  health JSON has `data_dir`, unless it matches).

## 0.3.3

The first release cut by the new Sonarr-style pipeline: auto-generated release notes, and
standalone downloads for Windows (zip and installer), Linux (x64/arm64, glibc and musl) and
macOS (arm64/x64, tar.gz and unsigned `.app`), each with a `.sha256` and a combined
`SHA256SUMS`. Asset names change to `Marcarr.main.<version>.<os>-<arch>.<ext>` (the old
`Marcarr-<version>-windows-x64.zip` name is gone). The Python API is unchanged and there is
no database migration: upgrade with `pip install -U "marcarr[all]"` or pull the new image.
The shared settings kit ships separately as `@marcarr/settings-kit` (0.1.3).

- `__version__` is `0.3.3`.

### Added

- **clients:** `expect_for` (class attribute or constructor) maps a method or a
  `(method, path)` prefix to an `expect=` value, so `strict_json=True` can be a class
  default while empty-body routes accept no reply. A per-call `expect=` still wins.
  `timeout=0` (like `timeout=None`) means the client's default timeout. `PlexClient`
  already maps its empty-body PUTs and the refresh POST fallback this way, so
  `set_labels` and friends keep working with `strict_json` on.
- **logs:** `parse_level(..., unknown_level=)` (and `setup` / `resolve_level`) returns
  that level for an unrecognized name instead of `None`; unknown names never raise.
  `set_mask(mask, logger=)` sets a mask for one logger and its children;
  `set_mask(mask)` remains the process-wide default. `subscribe(..., at=False)` omits
  the `at` field; `handler_class=` uses a custom `logs.StreamHandler` subclass as the
  live-log hub.
- A reusable, Sonarr-style release pipeline (`.github/workflows/release-reusable.yml`)
  that FansCut and Doblarr can call or copy. A tag push on `main` (verified commit)
  publishes auto-generated notes, standalone builds for Windows (zip + Inno Setup
  installer), Linux gnu/musl on x64 and arm64, and macOS arm64/x64 (tar.gz and
  unsigned `.app` zips), each with a `.sha256` plus a combined `SHA256SUMS`. GHCR
  and PyPI stay as they are. A `workflow_dispatch` dry run builds and smoke-tests
  the matrix without publishing. See [docs/RELEASING.md](docs/RELEASING.md).
- A shared TypeScript React settings kit (`@marcarr/settings-kit`, 0.1.3) in
  `packages/settings-kit`. Marcarr's settings page uses it (sidebar, sticky
  save bar, shared fields). See [docs/SETTINGS-SPEC.md](docs/SETTINGS-SPEC.md)
  for the section order and names FansCut and Doblarr must follow.

### Fixed

- **register_app:** `on_attempt_failed`'s `error` and `AppHandle.last_error` are typed
  `BaseException`. The hook already fired for heartbeat failures; the types now say so.
- **release pipeline:** Windows `.sha256` files are written LF-only and the `SHA256SUMS` job
  strips CR, so the combined checksum check no longer fails on `name.exe\r`. Dry runs from
  branches with a `/` in the name work (the branch part of asset names is sanitized), and
  side tags such as `settings-kit-v0.1.1` are no longer picked as the previous release.
- **release pipeline (callers):** FansCut and Doblarr no longer copy scripts. Every job checks
  out `jhd3197/marcarr` at the reusable workflow's own commit (`job.workflow_sha`) and runs
  `read-version.py`, `build-ui.sh` and the build/smoke scripts from there. `pipeline_ref`
  defaults to that SHA and fails on drift unless `allow_pipeline_ref_override` is set. The
  Windows installer and launcher use `app_name`; scripts use `python_module`, `extras` and
  `health_path`; an explicit empty `extras` means no extras (bash and PowerShell). New inputs:
  `ui_dir`, `npm_cache_dependency_path`, `build_jobs` (musl legs default to 1 with PyPI
  `ninja`), `platforms`, `publish_dev_images` (`dev` and `{next}.devN` GHCR tags, off by
  default), `project_dir`, `smoke_imports`, `default_port` and `installer_app_id`. A fixture
  app (`tests/fixtures/release-app`) dry-runs the workflow caller-style (#63); it keeps the
  full matrix when dispatched on dev (`dev_docker_only: false`, #66).
- **release pipeline (dev images, #65):** new `dev_docker_only` input (default true). With
  `publish_dev_images`, a push to `dev_branch` builds and pushes only the `:dev` and
  `:{next}.devN` GHCR images and skips the standalone matrix, Windows, `SHA256SUMS`, PyPI and the
  GitHub release; a dry run builds the image without pushing. Tag releases are unchanged.
- **release pipeline (Doblarr #51 follow-ups, #65):** `ui_build_command` / `ui_package_dir` inputs, so
  the UI no longer needs a `package.json` + `npm run build` in `ui_path`; `expected_config`
  (passed to the smoke tests as `EXPECT_CONFIG`); `data_dir_env`, honored by the launchers
  (sh, `.bat`, `.app`) and the smoke tests; and the smoke tests run from the extracted app folder.
  GHCR tags are the same for every app: `latest`, `X.Y.Z` and `sha-<full sha>` on releases (`X.Y`
  is kept for existing Marcarr users), and `dev`, `{next}.devN` and `sha-<full sha>` on dev
  pushes. The SHA tag is now the full SHA instead of the short form. docs/RELEASING.md has a
  Dependabot ignore sample so callers don't auto-bump the `uses:` pin.
- **settings kit 0.1.1:** the built package uses `.js` import extensions, so it loads under
  Node ESM and strict bundlers (0.1.0 only worked through bundlers that guess extensions).
- **settings kit 0.1.2:** `MarcarrConnectionPanel` accepts `children` and `extra` for
  app-specific fields (register toggle, app address, timeout); every field supports
  `disabled` and `readOnly` (URL Test is disabled too); `ToggleField` has an `inline`
  variant and `ToggleSwitch` is exported; `ModuleStatusRow` has a `pending` pill
  (awaiting approval). Backward compatible with 0.1.1.
- **settings kit 0.1.3:** `SecretField` Clear (send `""` to clear, `••••` to keep);
  `UrlField` `onTest` may return ok/message; `TextAreaField` with optional JSON mode;
  `SettingsShell` `error` slot; `AuthPanel` children, extra and hints; ReactNode
  labels; `useUnsavedGuard` for in-app navigation; spacing between sections; Change
  no longer dirties a secret until a value is typed; `.msk-page` uses theme colours;
  `useDraft` ignores identity-only reloads. Backward compatible with 0.1.1 and 0.1.2.
  Tag `settings-kit-v0.1.3` as part of this release so FansCut and Doblarr can
  install the tarball.
- **standalone musl:** bundling Alpine libraries that OpenCV links against no longer
  runs `ldd` in a `set -o pipefail` pipeline (that aborted the arm64 build with
  exit 127 and no message). A small Python helper copies the libraries and
  reports what it bundled; the musl smoke test also puts `TREE/lib` on
  `LD_LIBRARY_PATH` before a direct `import cv2`.

### Dependencies

- GitHub Actions bumped to current majors (`actions/checkout` 7, `setup-python` 7,
  `setup-node` 7, `upload-artifact` 7, `download-artifact` 8, docker `setup-buildx` 4,
  `build-push` 7, `setup-qemu` 4), including the reusable release workflow.
- Docker build stage on `node:25-slim`; UI `jsdom` 31 and minor/patch updates (`d3-force`).

## 0.3.2

A real bug is fixed: writing a file no longer briefly sets the process umask to 0, which
could leave a file another thread creates in that moment world-writable. Registration
heartbeats report failures through the same callback as the first try, POST can opt in to
retries, and logging accepts more level names and a configurable redaction mask. No breaking
changes: upgrade with `pip install -U "marcarr[all]"` or pull the new image. No database
migration.

- File writes and `default_mode()` read the umask without changing it (from `/proc/self/status`
  on Linux, or by creating a throwaway file with mode 0o666 so the kernel applies it).
- `__version__` is `0.3.2`.

### Fixed

- **fileio:** `default_mode()` and `atomic_write` no longer call `os.umask` (which briefly
  set it to 0 and could leave a file another thread creates in that moment world-writable).
  The umask is read from `/proc/self/status` on Linux, or by creating a throwaway / temp
  file with mode 0o666 and letting the kernel apply it.
- **register_app:** `beat()` sets `last_error` (and clears it on success); `on_attempt_failed`
  also covers heartbeat failures. A fallback of `base_url="auto"` no longer re-sends `port`.

### Added

- **clients:** `retry_post` (class attribute or constructor) retries POST by default; `on_retry`
  can take `method` and `path` (three-argument callbacks are unchanged); `strict_json` raises
  on an empty JSON body instead of returning `{}`. `map_error` must return a `ClientError`
  (`TypeError` otherwise, so retries are not silently dropped).
- **logs:** `WARN`/`ERR`/`CRIT`/`FATAL` aliases, a `parse_level=` hook, configurable redaction
  `mask=`, `stream=False` to skip the live-log handler, and `replace=True` to take over existing
  root handlers.

## 0.3.1

The shared code and app registry pick up what Doblarr needed after adopting 0.3.0:
registration can be stopped and watched while it retries, a refused callback falls back
instead of failing, file writes follow the umask so other accounts can read them, and
`BaseClient` can upload files. No breaking changes: upgrade with `pip install -U "marcarr[all]"`
or pull the new image. The database gains one migration (`apps.webhook_progress`), applied on start.

- File writes without `mode=` now keep the replaced file's mode or follow the umask, instead of
  always being owner-only. Marcarr's `config.yaml` stays `0600`. Pass `mode=0o600` for secrets.
- `__version__` is `0.3.1`.

### Added

- **clients:** `BaseClient.request(files=...)` (and `post`, `put`, ...) sends multipart uploads;
  `map_error()` is a hook for per-service messages or error classes; each retry is logged
  (`log_retries`) and reaches `on_retry`.
- **fileio:** writes take `mode=` and, without it, keep the mode of the file they replace or
  follow the umask, instead of always being owner-only (media servers and Kometa could not read
  them). Marcarr's `config.yaml` stays `0600`. `write_json` / `atomic_write_json` take
  `newline=False`.
- **logs:** `setup(format=, datefmt=, env_wins=)`; `env_wins=True` lets `<NAME>_LOG_LEVEL` /
  `LOG_LEVEL` override `verbose=` and `level=`.
- **register_app:** `stop=` (a `threading.Event`) ends the first-registration retries and
  waits at once with `RegistrationStopped`, and stops the heartbeat; `on_attempt_failed(attempt,
  error, next_delay)`; with `retries=None` a non-JSON `200` and a `404` are retried too;
  `on_reply(reply, handle)` for callbacks that take a second parameter (one-argument
  callbacks are unchanged), delivered once the handle is whole; `fallback=True` registers
  again without `base_url="auto"` / `webhook_url` when Marcarr refuses them (`handle.fallback`,
  `handle.dropped`); `webhook_progress=True` puts the app's backfill progress in its
  `modules.changed` calls (a new `apps.webhook_progress` column, migration 8).

## 0.3.0

Apps get a registry (FansCut, Doblarr tell Marcarr which analysis modules they need, and hear
when that changes), catch-up analysis for them is throttled, and `marcarr.common` is complete
enough to be another app's core dependency (HTTP clients with typed errors, file writes,
logging, config). No breaking changes: upgrade with `pip install -U "marcarr[all]"` or pull
the new image. The database gains two migrations (apps registry), applied on start.

- `ClientError` from `marcarr.common.clients` is now raised as a typed subclass; code that
  catches `ClientError` is unaffected. A 403 is a `ForbiddenError` ("the credentials were
  accepted but may not do this") rather than a bad-credentials error.
- `__version__` is `0.3.0`.

### Added

- **Apps hear about module changes.** An app's `webhook_url` gets a signed `modules.changed`
  call whenever its modules block changes (the secret is `webhook_secret` in the register
  reply; check it with `verify_webhook`). URLs are re-checked against the SSRF guard when sent.
  `GET /api/v1/apps/{name}/modules` lets the app's own `apps:register` key read its modules.
- **Module status follows dependencies.** A module whose hard input (shots for scenes and
  signals, scenes for faces and tags) is off or cannot run is `blocked` with `blocked_by`; one
  missing a soft input (subtitles, cast) runs but is `effective: "degraded"` with
  `degraded_by` and a `reason`.
- **Backfill progress** per module and per app in `GET /api/v1/backfill`, and the app's own
  `progress` in the register reply.
- `DELETE /api/v1/apps/{name}`: the person, or the app's own `apps:register` key.
- Manifest `base_url: "auto"` with `port` uses the caller's address (trusted proxies
  respected); a `webhook_url` starting with `/` is joined to it.
- `marcarr.client`: `register_app(port=...)`, `MarcarrClient.app_modules`, `remove_app`,
  `backfill`, `AppModules`, `AppProgress`, and the new `ModuleStatus` / `Registration` fields.
- **`register_app` retries the first call.** Unreachable, timed out, `429` and `5xx` are
  retried with backoff (`retries=3`, `backoff=1`, `max_backoff=60`; `retries=None` keeps
  trying); refusals (`400`, `401`, `403`, `409`) are raised at once unless listed in
  `retry_statuses`. New `timeout=` for every call, `AppHandle.last_heartbeat` and an
  `on_reply` callback called with each reply.
- APPS.md explains why a wrong key from Marcarr's own machine gets `401`.
- **`ConfigBase` for other apps.** `ON_BAD_FILE = "reset"` (or `load(..., on_bad_file="reset")`)
  keeps an unreadable config as `<name>.corrupt-<stamp>.bak`, drops invalid values one by one
  (or loads the defaults), warns and lists what happened in `cfg.load_warnings`; the default
  stays "raise". `KEEP_UNKNOWN = True` writes back keys the model does not know.
  `save(path, only=[...])` writes just some settings onto the current file, `save(path,
  minimal=True)` only what differs from the defaults, `cfg.diff(other)` lists the changes and
  `cfg.with_overrides({...})` gives a validated per-job copy that is never saved.
- **`marcarr.common.fileio` and `logs` for other apps.** Writes retry the final rename for
  about a second when Windows holds the file (`replace_file`); `read_json` (tolerant, `{}` by
  default), `write_text`, `write_json`, `sha256_file`, `sha256_bytes` and `inside`.
  `logs.setup` takes `path=` (any log file), `level=` and `uvicorn=True` (uvicorn's loggers
  folded in, access lines only at DEBUG), honours `LOG_LEVEL` after `<NAME>_LOG_LEVEL`, and
  `logs.subscribe(callback)` streams scrubbed log lines to a live page (`logs.recent(n)` for
  the last ones).
- **`marcarr.common.clients` for any service.** `BaseClient` has every verb (`get`, `post`,
  `put`, `patch`, `delete`, `head`, `request`) with a per-call `timeout=` and `expect=`
  (json, bytes, text, response, none). Failures are typed `ClientError` kinds: `AuthError`
  (401), `ForbiddenError` (403, the key works but may not do this; not a bad key),
  `RemoteNotFoundError` (404), `RateLimitedError`, `ServerError`, `ClientConnectError` and
  `ClientTimeoutError`; `except ClientError` still catches them all. Only idempotent verbs are
  retried unless `retry=True`. `PlexClient` gains the calls Doblarr makes: `section_items`,
  `leaves`, `image`, `find`, `items_with_label`, `add_label`, `remove_label`, `refresh_item`,
  `external_ids` and `audio_languages`.
- **Outbound proxy.** `network.proxy` in config.yaml (or `MARCARR_PROXY`) sends Marcarr's own
  HTTP calls (Plex, TMDB, cast photos, webhooks) through a proxy. LAN and loopback servers skip
  it unless `network.proxy_bypass_local: false`. The proxy is a secret (masked, kept out of
  logs) and can only be changed in config.yaml, not from Settings. AI providers keep using
  `HTTPS_PROXY` from the environment. For other apps: `marcarr.common.net` (`NetworkCfg`,
  `apply_proxy`, `is_local`) and `network=` on every `marcarr.common.clients` client.
- **Config backups and versions.** Each save keeps the previous config.yaml as a timestamped
  `.bak` (the last 5, mode 0600). The file now starts with `config_version: 1`; future layout
  changes migrate it on start and keep the old file as `config.yaml.pre-migrate.bak`.
- `ConfigBase.merge_update(..., caller="local")` lets in-process code change READ_ONLY fields;
  `view=` and `ECHOED` let a settings page send back what it was shown.
- `Database.execute()` returns the number of rows changed.
- `MarcarrClient(max_retries=...)`.
- `marcarr.client`: typed methods for reviewing tags (`accept_tag`, `reject_tag`, `reset_tag`,
  `set_tag_status`, `bulk_tags`, `edit_tag`, `delete_tag`), My tags (`my_tags`, `add_my_tag`,
  `edit_my_tag`, `delete_my_tag`), jobs (`jobs`, `job`, `cancel_job`) and cuts (`cuts`,
  `add_cut`, `edit_cut`, `accept_cut`, `reject_cut`, `accept_cuts`, `delete_cut`,
  `compare_cuts`, `research_cuts`), with `Job`, `CustomTag`, `CutRange` and `TitleCuts` models.
- **App registry.** Apps tell Marcarr who they are and which modules they need with
  `POST /api/v1/apps/register` (an idempotent upsert that is also the heartbeat), using a key
  with the new `apps:register` scope, which allows nothing else. Apps installed in the same
  Python environment can declare a `marcarr.apps` entry point instead; it is read at start.
  The reply says, per module, whether this Marcarr can run it (`available`, `missing_extra`
  with the `pip install` to run, or `unknown`). `GET /api/v1/apps` lists them; Settings >
  Connected apps shows them read-only. An app not heard from for 7 days is stale. See
  [docs/APPS.md](docs/APPS.md).
- **Apps turn modules on.** What runs is Settings plus what the active apps need. Free modules
  turn on at once and the current videos that lack them are queued (a backfill, no restart).
  Tags cost AI money: they wait for one click in Settings > Connected apps ("Allow for
  <app>"), unless `apps.auto_approve_costly: true` (default false). Backfills keep to the AI
  monthly limit and pause at it. A step switched off in Settings > Analysis stays off whatever
  an app needs. A stale app stops new work; its results stay. `GET /api/v1/modules`.
- `marcarr.client.register_app()` registers an app and, with `heartbeat=True`, keeps it
  registered from a daemon thread. `MarcarrClient.register_app()`, `.apps()`, `.modules()`.
- **Backfill throttle.** Catch-up for modules an app needs runs on its own lane
  (`apps.backfill_at_once`, default 1), never in front of a film you start. Optional lower
  OS priority for ffmpeg (`apps.backfill_low_priority`, default on), optional quiet hours
  (`apps.backfill_window_start` / `end`, default off), and a pause toggle in Settings >
  Connected apps (`GET/POST /api/v1/backfill`, `/pause`, `/resume`). See
  [docs/APPS.md](docs/APPS.md).

### Changed

- **`POST /tags/mine` accepts the `propose` scope.** FansCut (and any app key with
  `propose`) can add a custom tag. Editing and deleting "My tags" stay with the person
  (admin key or the web page); other app scopes still get 403.
- **Fewer retyped secrets.** Changing only the port or path of the Plex address or the AI base
  URL keeps the saved token or key. A different host, or http↔https, still needs it typed
  again, as in 0.2.0. (`marcarr.common.config.same_server` / `url_server`.)

### Fixed

- A step skipped because it was off (or could not run) is looked at again when that changes,
  instead of staying "off" until it was run by hand.

- `MarcarrClient` no longer passes a per-call timeout to a session that is not a
  `requests.Session` (Starlette's TestClient warned about it).

## 0.2.0

### ⚠️ Breaking changes

**A lighter base install.** Plain `pip install marcarr` now installs only the server, the
shared code and the clients. The analysis libraries (numpy, pillow, prompture[media]) moved
to extras:

- `pip install "marcarr[analysis]"`: the analysis pipeline.
- `pip install "marcarr[all]"`: the full app (analysis, faces and the MCP server). The Docker
  image and the Windows zip install this.

Upgrade with `pip install -U "marcarr[all]"`. `marcarr.common`, `marcarr.client` and
`marcarr.api` import without the analysis libraries.

**Signing in.** Marcarr now has an admin key, and other machines need it:

- **First run:** until there is an admin key only this machine (loopback, not through a
  proxy) can open Marcarr. The setup screen makes the admin key, **shows it once**, and signs
  your browser in (an HttpOnly, SameSite=Strict session cookie). From another machine,
  including through Docker's port forwarding, the setup screen asks for the **setup code**
  printed in Marcarr's log (`docker logs marcarr`).
- **Other ways to get the key:** set `MARCARR_ADMIN_KEY` (or `MARCARR_ADMIN_KEY_FILE` for
  Docker secrets), or run `marcarr admin-key` (Docker:
  `docker exec -it marcarr marcarr admin-key`), which prints a new one.
- **After setup** every caller that is not this machine needs the admin key
  (`X-Api-Key` or `Authorization: Bearer`), a web session, or an app key. The bypass for
  requests whose `Origin` matched the host is gone. This machine stays open unless you set
  `server.trust_localhost: false`.
- **Behind a reverse proxy** on the same machine, requests with forwarding headers are no
  longer treated as local. List the proxy in `server.trusted_proxies` or
  `MARCARR_TRUSTED_PROXIES`.
- `?apikey=` in the URL is refused (HTTP 400): send the key in the header.
  `server.require_key` no longer does anything (other machines always need a key).
- App keys made before keep working, held to their scopes.

**Upgrading an existing install:** nothing locks you out silently. While there is no admin key,
Marcarr logs how to make one (with the setup code) at every start, the web page shows the
setup screen, and calls from other machines get a 401 that says what to do. See
[SECURITY.md](SECURITY.md).

**Other changes you may notice**

- Marcarr answers only to host names that cannot be someone else's domain (localhost, LAN
  IPs, single-word and LAN names). For a reverse proxy domain or a public IP, add it to
  `MARCARR_ALLOWED_HOSTS` or `server.allowed_hosts`, or you get HTTP 421.
- Webhooks: existing webhooks have no secret you have seen. Press **New secret** on each in
  Settings > Webhooks (or call `renew_webhook_secret`) and check `X-Marcarr-Signature-V2`.
- Changing the Plex address or the AI base URL now needs the token or API key typed again.

### Added

- `marcarr.common`: the shared base for Marcarr, FansCut and Doblarr (database and
  migrations, job queue with lanes, config with secrets and env overrides, Plex and
  Sonarr/Radarr clients, logging, errors, request guard, URL guard, redaction).
- `marcarr.api`: a stable interface for embedding Marcarr in-process.
- `marcarr.client`: a typed REST client for the `marcarr-analysis/1` API, with
  `verify_webhook`.
- Release packaging: multi-arch container images on `ghcr.io/jhd3197/marcarr`, a portable
  Windows zip (Python and ffmpeg inside, double-click `Marcarr.bat`), and the PyPI upload,
  all built from a GitHub release.
- `GET /api/v1/health` for health checks, `marcarr admin-key`, an Admin key section in
  Settings > Connected apps.
- Type hints (`py.typed`) and mypy in CI.

### Security

- Host header check against DNS rebinding, and cross-site request blocking
  (`Origin` / `Sec-Fetch-Site`), with security headers on every response.
- Rate limits on key minting, sign-in and setup, connection tests, wrong keys and the media
  routes; the media routes (posters, stills, frames, clips, photos, face crops) need a key
  from other machines.
- API keys are compared in constant time.
- Secrets are scrubbed from logs and job errors; `config.yaml` is written atomically with
  mode 0600; secrets from the environment are never written to it.
- Outgoing URLs (webhooks, Plex, AI base URL, images) refuse link-local and cloud metadata
  addresses, re-check resolved names and do not follow redirects (`MARCARR_OUTBOUND_ALLOW`
  to allow one).
- Webhooks are signed with a timestamp (`X-Marcarr-Signature-V2`) against replays.
- CI: CodeQL, a gitleaks secret scan, `pip-audit`, `npm audit` and Dependabot.
- `SECURITY.md`: how to report a problem and how to run Marcarr safely.

## 0.1.1

- Releases upload to PyPI from GitHub Actions.

## 0.1.0

- First release on PyPI.
