# Releasing Marcarr, FansCut, and Doblarr

Releases are meant to feel like [Sonarr's](https://github.com/Sonarr/Sonarr/releases):
auto-generated notes, a `github-actions` publisher, and a full set of standalone
downloads with checksums, plus the GHCR image and (for Marcarr) the PyPI package.

This document is the template the other apps copy or call. The machinery lives
in the Marcarr repo and is reused through a `workflow_call` workflow.

## Cutting a release (Marcarr)

Nothing goes to `main` or PyPI except through this path. Feature work stays on
`dev`. Do not force-push.

1. On `dev`, set `__version__` in `marcarr/__init__.py` to the final `X.Y.Z`
   (not a `.dev0`) and turn the changelog's **Unreleased** section into `## X.Y.Z`.
   Open a PR into `dev` and regular-merge it when CI is green.
2. Open a `dev` → `main` PR. Its own CI/CodeQL/gitleaks runs are skipped on
   purpose: the push-to-`dev` run already covered that exact commit. Regular-merge
   when that push-to-`dev` run is green.
3. Tag the merge commit on `main` (it should already be GitHub-verified; see
   below) and push the tag:
   ```
   git tag -a vX.Y.Z <main-sha>
   git push origin vX.Y.Z
   ```
   Do **not** create the GitHub release by hand. The tag-push workflow, running
   as `github-actions[bot]`, verifies the tag, builds every standalone asset,
   publishes GHCR and PyPI, and then creates the GitHub release with generated
   notes and the assets attached.
4. Check the [release](https://github.com/jhd3197/marcarr/releases),
   [PyPI](https://pypi.org/project/marcarr/), `ghcr.io/jhd3197/marcarr:X.Y.Z`
   (also `X.Y` and `latest`, same multi-arch digest), and that each asset has a
   matching `.sha256` plus a combined `SHA256SUMS`.
5. Merge `main` back into `dev` with a regular PR, then set `__version__` on
   `dev` to the next `.dev0` (for example `0.3.4.dev0`).

0.3.2 and earlier were cut the old way (a person or bot created the GitHub
release first, which triggered `release.yml` / `publish.yml`). From the first
release that includes this pipeline, the tag is what starts the publish.

## Dry-run (no publish)

On the Actions tab, run **Release** with `workflow_dispatch`. That is always a
dry run: it builds and smoke-tests the full standalone matrix from the branch
you select, and uploads the artifacts (`standalone-all`, including `SHA256SUMS`).
It does not create a tag, a GitHub release, or a PyPI / GHCR publish. Use this
to prove a new platform or a tooling bump before cutting a tag.

From the CLI: `gh workflow run release.yml --ref dev -f dry_run=true`. Any
branch works; the branch part of asset names is sanitized to `[A-Za-z0-9._-]`
(so `fix/foo` becomes `Marcarr.fix-foo.0.3.3.dev0.linux-x64.tar.gz`). The
whole matrix takes about 20 minutes, almost all of it the two musl legs
compiling OpenCV.

Reference dry run (dev at 3b49b77, 0.3.3.dev0, all legs green):
https://github.com/jhd3197/marcarr/actions/runs/46306970183. Artifact sizes
(zipped artifact, from the equivalent branch run): win-x64 zip + installer 438 MB together, linux-x64 327 MB,
linux-arm64 276 MB, linux-musl-x64 234 MB, linux-musl-arm64 209 MB,
osx-arm64 tar + `.app` 275 MB, osx-x64 tar + `.app` 337 MB.

The heavy matrix does **not** run on pull requests. Everyday CI stays the
existing unit tests, UI checks, Docker smoke, and the single Windows portable
bundle.

To prove the pipeline still works for a *calling* repo (different module, empty
extras, custom UI directory, a subset of platforms), run **Release fixture dry
run** (`release-fixture-dryrun.yml`). It is `workflow_dispatch` only, so it
does not run on pull requests or pushes. The fixture lives in
`tests/fixtures/release-app` (`python -m fixtureapp`, health at
`/fixture-health`, UI copied to `fixtureapp/static`). `dry_run` is hardcoded;
nothing is published (including optional dev GHCR tags).

```
gh workflow run release-fixture-dryrun.yml --ref dev
```

GitHub only lists a new `workflow_dispatch` workflow in the Actions tab once
the file exists on the default branch (`main`). Until then, run the fixture
through the existing Release workflow (same dry-run, still publishes nothing):

```
gh workflow run release.yml --ref <branch> -f dry_run=true -f fixture=true
```

## What "verified" means

The tag workflow requires two things of the tagged commit:

1. It is an ancestor of `origin/main` (the tag points at `main`, not a random
   branch).
2. GitHub marks the commit as **verified**, unless `require_verified_commit` is
   set to `false`.

On GitHub, a verified commit has a valid GPG, SSH, or S/MIME signature from a
key on the author's account, **or** GitHub created the commit itself (the
**Merge pull request** button, or the web editor) and signed it. A regular merge
of a `dev` → `main` PR from the GitHub UI is typically verified. This is **not**
the same as a signed git tag (`git tag -s`). We check `commit.verification`
through the GitHub API.

## Release notes and PR labels

Notes are generated with `gh release create --generate-notes`, driven by
[`.github/release.yml`](../.github/release.yml):

- **What's Changed**, grouped into **Features**, **Fixes**, and **Other**
- A **Full Changelog: vPrev...vNew** compare link
- **New Contributors** (from GitHub) and a **Contributors** list of PR authors

Label pull requests so the grouping is useful:

| Labels | Section |
| --- | --- |
| `feature`, `enhancement` | Features |
| `fix`, `bug` | Fixes |
| none of the above | Other |
| `dependencies`, `skip-changelog`, `ignore-for-release` | omitted |

Dependabot PRs are auto-labeled `dependencies`. There is no automatic
feature-vs-fix labeling (a path-based labeler would guess wrong). Add `feature`
or `fix` when you open the PR; the pull request template reminds you.

## Asset naming

```
<App>.<branch>.<version>.<os>-<arch>.<ext>
```

Examples for a `main` release of Marcarr 0.3.3:

- `Marcarr.main.0.3.3.win-x64.zip`
- `Marcarr.main.0.3.3.win-x64-installer.exe`
- `Marcarr.main.0.3.3.linux-x64.tar.gz`
- `Marcarr.main.0.3.3.linux-arm64.tar.gz`
- `Marcarr.main.0.3.3.linux-musl-x64.tar.gz`
- `Marcarr.main.0.3.3.linux-musl-arm64.tar.gz`
- `Marcarr.main.0.3.3.osx-arm64.tar.gz`
- `Marcarr.main.0.3.3.osx-x64.tar.gz`
- `Marcarr.main.0.3.3.osx-arm64-app.zip`
- `Marcarr.main.0.3.3.osx-x64-app.zip`

Each file has a sibling `.sha256`. A combined `SHA256SUMS` is attached too.

Releases through 0.3.2 used `Marcarr-<version>-windows-x64.zip` only. The
Windows portable zip in everyday CI still uses that historical name so PR
checks do not depend on this pipeline.

## How each platform is built

These are native builds on GitHub-hosted runners. There is no cross-compiling.
The Unix/macOS trees use a relocatable CPython from
[python-build-standalone](https://github.com/astral-sh/python-build-standalone)
plus `pip install <wheel>[all]` and a bundled ffmpeg, the same idea as the
existing Windows embeddable-Python packager (not PyInstaller: hooks for OpenCV,
Pydantic and Uvicorn are brittle, and this matches the bundle we already ship).
Pinned versions live in [`scripts/standalone/versions.env`](../scripts/standalone/versions.env).

| Asset | Runner | Toolchain | ffmpeg | Notes |
| --- | --- | --- | --- | --- |
| `win-x64` zip | `windows-latest` | Official embeddable CPython 3.12 + pip | BtbN `win64-gpl` 8.1 (static, pinned) | Proven packager; smoke-tests `--version`, imports, a tiny video made with ffmpeg, and a local serve |
| `win-x64` installer | same job | Inno Setup (`choco install innosetup`) | bundled in the tree | Wraps the portable folder; Start Menu / desktop shortcuts use `<App>.bat` from `app_name` |
| `linux-x64` | `ubuntu-24.04` | PBS `x86_64-unknown-linux-gnu` | BtbN `linux64-gpl` 8.1 (static, pinned) | `opencv-python-headless` manylinux wheel |
| `linux-arm64` | `ubuntu-24.04-arm` | PBS `aarch64-unknown-linux-gnu` | BtbN `linuxarm64-gpl` 8.1 (static, pinned) | Native arm64 runner, no QEMU |
| `linux-musl-x64` | `ubuntu-24.04` + `alpine:3.21` container | PBS `x86_64-unknown-linux-musl` | Alpine `apk add ffmpeg` + `patchelf` rpath | **OpenCV has no musllinux wheels** (as of 5.1.0.95); this job compiles it from the sdist (~15–20 min) when the wheel's extras need it. Alpine's `ninja` is samurai, which can break a scikit-learn source build; the musl legs install upstream ninja from PyPI and cap compile jobs (`build_jobs`, default 1) via `MAKEFLAGS`, `CMAKE_BUILD_PARALLEL_LEVEL`, `NPY_NUM_BUILD_JOBS`, and a ninja wrapper. Linked Alpine libraries are copied into `lib/` by `scripts/standalone/bundle-native-libs.py` and put on `LD_LIBRARY_PATH`. Smoke-tested inside a fresh Alpine. |
| `linux-musl-arm64` | `ubuntu-24.04-arm` + `alpine:3.21` | PBS `aarch64-unknown-linux-musl` | same as musl-x64 | Same OpenCV source build, on arm64. The slowest job; 120-minute timeout. |
| `osx-arm64` tar + `.app` | `macos-15` | PBS `aarch64-apple-darwin` | eugeneware/ffmpeg-static `darwin-arm64` | `macos-15` so current `opencv-python-headless` wheels (`macosx_15_0`) install. `.app` is **unsigned** (no Apple Developer cert); Gatekeeper will warn. |
| `osx-x64` tar + `.app` | `macos-15-intel` | PBS `x86_64-apple-darwin` | eugeneware/ffmpeg-static `darwin-x64` | GitHub retired `macos-13`. `macos-15-intel` can install current `opencv-python-headless` wheels (`macosx_15_0_x86_64`). `.app` is unsigned. If GitHub drops Intel macOS runners, this asset becomes infeasible (we cannot cross-compile). |

Not in the matrix (and not planned):

- **win-x86 / win-arm64** — not requested. win-arm64 would need an arm64 Windows runner we do not have.
- **linux-arm (32-bit)** — Sonarr ships it; we do not. No convenient GitHub-hosted arm32 runner.
- **freebsd-x64** — Sonarr ships it; GitHub-hosted runners are not FreeBSD.
- **Signed / notarized macOS apps** — feasible only with an Apple Developer certificate in repo secrets. Until then the `.app` zips are unsigned but still produced.
- **PyInstaller one-file binaries** — not used; see above.

After a dry run, record the artifact sizes on the workflow run; they vary with
OpenCV and ffmpeg.

### ffmpeg in the downloads

Windows and glibc Linux get one fixed BtbN build of the ffmpeg 8.1 branch. Its
address and sha256 are in `versions.env`, and the build stops when the download
has another checksum. Through 0.3.9 these downloads took BtbN's newest build of
the day, so ffmpeg 9 got in untested, without an option that apps used.

To move to a newer ffmpeg, pick the last `autobuild-*` release of a month. BtbN
keeps those for two years and deletes the other daily builds after 14 days, so
the current pin works until about 2028-11-30. Copy the three addresses and their
sha256 (from `checksums.sha256` in the same release) and do a dry run.

Every smoke test joins two one-second clips with the bundled ffmpeg, through a
filter graph read from a file, and counts the frames of the result
([`ffmpeg-smoke.py`](../scripts/standalone/ffmpeg-smoke.py)). The option for
that file depends on the version:

| ffmpeg | `-filter_complex_script` | `-/filter_complex` |
| --- | --- | --- |
| 6 (macOS and musl downloads) | yes | no |
| 7 and 8 (Windows and glibc Linux downloads) | yes | yes |
| 9 | no | yes |

The test passes when either one works, and the log says which. It cannot tell
that an app uses the wrong one, so an app that builds videos needs a
`smoke_script` too.

### The app's own smoke script

`smoke_script` names a Python file in your repo, relative to `project_dir`.
Every smoke test (Windows, macOS, glibc and musl Linux) runs it with the
packaged app's Python, before it starts the server. An exit code other than 0
fails the build. The script gets:

- your app as it was installed from the wheel (not your checkout), so
  `import fanscut` works; other files of your repo are not importable
- the bundled ffmpeg and ffprobe, first on `PATH`
- `SMOKE_DIR`, an empty folder to write in
- `$<PREFIX>_CONFIG` and the data folder variable, set to an unused folder

Let it do the app's main job on something it makes itself, in a few seconds. The
fixture's [`smoke.py`](../tests/fixtures/release-app/smoke.py) is a small example.

## GHCR and PyPI

A multi-arch (`linux/amd64,linux/arm64`) image is pushed to
`ghcr.io/<owner>/<image>`. The tags are the same for every caller (Marcarr,
FansCut, Doblarr):

| Run | Tags |
| --- | --- |
| `vX.Y.Z` tag release | `latest`, `X.Y.Z`, `sha-<full 40-char commit SHA>`, and `X.Y` |
| dev-image run (`publish_dev_images`) | `dev`, `{next}.devN`, `sha-<full SHA>` |

`X.Y` is kept so existing Marcarr users pinned to `:0.3` keep getting patch
releases; new deployments should prefer `X.Y.Z` or `latest`. Before 0.3.3 the
SHA tag was the short `sha-abc1234` form; it is now the full SHA.
Docker Hub is also pushed when `DOCKERHUB_USERNAME` / `DOCKERHUB_TOKEN` are
set. The `pypi` environment and `PYPI_TOKEN` secret still upload the wheel and
sdist. Both jobs are skipped on a dry run.

`publish.yml` is a manual `workflow_dispatch` fallback only. Do not hook it
back to `release: published`, or a tag-driven release would upload to PyPI
twice.

## FansCut and Doblarr: call the reusable workflow

Prefer calling the reusable workflow so fixes land once. You do **not** need
to copy `scripts/standalone/*`, `scripts/windows/*`, or `scripts/build-ui.sh`.
Every job checks out `jhd3197/marcarr` at the reusable workflow's own commit
into `.marcarr-pipeline` and runs the scripts from there, while building
*your* repository. Scripts always come from that SHA, never from a different
`pipeline_ref`.

How the workflow knows its own SHA: it reads `job.workflow_sha` and
`job.workflow_repository` (the `job` context properties GitHub added for
reusable workflows; not on GitHub Enterprise Server). Inside a called
workflow, `github.workflow_sha` and `github.sha` are the *caller's* commit,
and `github.job_workflow_sha` does not exist (it evaluates to empty), so
neither is used. The OIDC `job_workflow_sha` claim would also work, but it
needs `id-token: write` from every caller, so it was not chosen. If
`job.workflow_sha` is empty and the caller is not this repo, prepare fails
rather than guessing.

`pipeline_ref` defaults to the same SHA. Pin `uses:` to a Marcarr tag or SHA,
and either omit `pipeline_ref` or set it to the **same** pin. If they drift,
the prepare job fails unless you set `allow_pipeline_ref_override: true`,
which skips the check but still uses the workflow SHA for scripts.

Until Marcarr 0.3.3 is tagged, `@v0.3.3` does not exist: pin `uses:` to a
dev commit SHA (the SHA a round report gives you) and omit `pipeline_ref`
(or set it to that same SHA). Switch to the tag once it ships.

Each app still needs its own Dockerfile (if publishing an image), a version
file, a health endpoint the smoke test can hit, and `PYPI_TOKEN` only if it
publishes to PyPI. Copy `.github/release.yml` (note categories) and the pull
request template reminder about labels.

The Windows launcher, installer name, Start Menu / desktop shortcuts, and
install directory all come from `app_name` (for example `FansCut.bat`). The
installer is compiled from a short staging path (`C:\b` or `%RUNNER_TEMP%\b`)
so long branch names and versions do not hit Windows' 260-character path
limit; the finished file is then renamed to the full asset name. An
explicit empty `extras` value means *no* extras (`pip install the.whl`), not
`[all]`. `[all]` is only the default when the caller omits the input.

Optional: set `publish_dev_images: true` to push `dev` and `{next}.devN` GHCR
tags from the `dev` branch (`{next}` is the upcoming `X.Y.Z`, `N` is the
workflow run number). This is off by default and never happens on a dry run.

Dev-branch pushes are **docker-only** by default (`dev_docker_only: true`). On a
dev-image run (`publish_dev_images: true` and the run is on `dev_branch`, not a
tag) the workflow builds and pushes only the `:dev` and `:{next}.devN` images
and skips the standalone matrix, Windows, `SHA256SUMS`, PyPI and the GitHub
release, so a dev push takes minutes instead of the full matrix. On a dry run
the image is built but not pushed (no registry login either). Set
`dev_docker_only: false` to also build every standalone asset on dev pushes.
Tag releases (`vX.Y.Z`) are unchanged. To get dev images, add `branches: [dev]`
to the caller's `push:` trigger:

```yaml
on:
  push:
    tags: ["v*.*.*"]
    branches: [dev]       # dev pushes: :dev + :{next}.devN only (docker-only)
  workflow_dispatch:
# ...
    with:
      publish_ghcr: true
      publish_dev_images: true
      # dev_docker_only: true          # default; false also runs the standalone matrix on dev
      dry_run: ${{ github.event_name != 'push' }}
```

Callers can dry-run that docker-only path from a feature branch without
waiting for a push to `dev`: pass `simulate_dev_push: true` together with
`dry_run: true` (and `publish_ghcr: true`). The reusable workflow treats
the current ref as a dev-image run, builds the image, and never logs in or
pushes. `simulate_dev_push` is dry-run only: a run with `dry_run: false`
fails fast. Marcarr's Release and Release fixture dry-run workflows expose
this as a dispatch checkbox.

### Copy-paste caller workflow

Save this as `.github/workflows/release.yml` and change the `with:` values
for your app. Commented inputs show the defaults; uncomment to override.

```yaml
name: Release

# Tag a final version on main (vX.Y.Z) to publish: GitHub release (notes,
# standalone assets, SHA256SUMS) and, when enabled, GHCR / PyPI.
# workflow_dispatch is a dry run: it builds and smoke-tests assets, and
# publishes nothing.
on:
  push:
    tags: ["v*.*.*"]
  workflow_dispatch:
    inputs:
      dry_run:
        description: "Build and smoke-test standalone assets as artifacts. No tag, GitHub release, PyPI, or GHCR publish."
        type: boolean
        default: true
      simulate_dev_push:
        description: "Dry-run only: exercise the docker-only dev-image path on this branch (image built, not pushed)."
        type: boolean
        default: false

permissions:
  contents: write
  packages: write

jobs:
  release:
    # Pin both uses: and pipeline_ref to the same Marcarr tag or SHA.
    # Until v0.3.3 exists, use a dev SHA and omit pipeline_ref (it defaults
    # to this workflow's SHA) or set it to that same SHA.
    uses: jhd3197/marcarr/.github/workflows/release-reusable.yml@v0.3.3
    permissions:
      contents: write
      packages: write
    with:
      app_name: FansCut                 # or Doblarr
      package_name: fanscut
      python_module: fanscut
      version_path: fanscut/__init__.py  # default: <python_module>/__init__.py
      extras: ""                         # empty = no extras; omit or "all" for Marcarr's extra
      image_name: fanscut                # default: package_name
      # dockerfile: Dockerfile
      # docker_platforms: linux/amd64,linux/arm64
      image_title: FansCut
      image_description: "Fan cuts of the movies and shows you own, built locally"
      publish_pypi: false
      publish_ghcr: true
      # publish_dev_images: false       # true: on the dev branch, also push :dev and :{next}.devN
      # dev_branch: dev
      # dev_docker_only: true           # dev-image runs build only the image (skip standalone, SUMS, PyPI, release)
      dry_run: ${{ github.event_name != 'push' }}
      simulate_dev_push: ${{ github.event_name == 'workflow_dispatch' && inputs.simulate_dev_push }}
      asset_branch: ${{ github.event_name == 'push' && 'main' || github.ref_name }}
      # main_branch: main
      # require_verified_commit: true
      health_path: /healthz
      ui_path: ui                        # empty skips the UI build
      # ui_dir: fanscut/ui               # default: <python_module>/ui
      # npm_cache_dependency_path: ""    # empty: detect lockfiles that exist (package-lock.json, ui/package-lock.json, packages/settings-kit/package-lock.json)
      # project_dir: ""                  # subdirectory of the repo to build (fixture uses tests/fixtures/release-app)
      # pipeline_ref: v0.3.3             # default: reusable workflow SHA; must match uses: unless allow_pipeline_ref_override
      # allow_pipeline_ref_override: false
      # platforms: all                   # or a comma list: linux-x64,win-x64,osx-arm64,...
      # build_jobs: "1"                  # musl compile parallelism (default 1)
      # default_port: "7470"             # launcher / .app advertise this port
      # smoke_imports: ""                # extra modules for the smoke import check, e.g. cv2,numpy
      # smoke_script: ""                 # Python file the smoke tests run with the packaged app, e.g. scripts/release_smoke.py
      # installer_app_id: ""             # Inno Setup AppId; empty is deterministic from app_name (Marcarr keeps its existing GUID)
      # ui_build_command: ""             # e.g. 'npm --prefix .. run build:ui'; default npm ci && npm run build in ui_package_dir
      # ui_package_dir: ""               # dir with package.json, relative to project_dir (default: ui_path)
      # expected_config: true            # smoke test requires $<PREFIX>_CONFIG to be created (EXPECT_CONFIG)
      # data_dir_env: ""                 # data folder env var for launchers + smoke, e.g. DOBLARR_DATA_DIR
    secrets:
      PYPI_TOKEN: ${{ secrets.PYPI_TOKEN }}
      DOCKERHUB_USERNAME: ${{ secrets.DOCKERHUB_USERNAME }}
      DOCKERHUB_TOKEN: ${{ secrets.DOCKERHUB_TOKEN }}
```

Alternatively, copy `.github/workflows/release-reusable.yml` into the app and
point the thin caller at `./.github/workflows/release-reusable.yml`.

## Required secrets and inputs

| Name | Kind | Needed for |
| --- | --- | --- |
| `PYPI_TOKEN` | secret, in a `pypi` environment | `publish_pypi: true` only |
| `DOCKERHUB_USERNAME` / `DOCKERHUB_TOKEN` | secrets | optional Docker Hub push; GHCR uses `GITHUB_TOKEN` |
| `app_name`, `package_name`, `python_module` | inputs | asset names, wheel to install, `python -m <module>`, `<App>.bat` |
| `version_path` | input | file holding `__version__` (default `<module>/__init__.py`, relative to `project_dir`) |
| `extras` | input | pip extras for standalone builds. Empty means no extras. Omitting the input defaults to `all`. |
| `image_name`, `image_title`, `image_description` | inputs | GHCR image and OCI labels |
| `dockerfile`, `docker_platforms` | inputs | image build (defaults `Dockerfile`, `linux/amd64,linux/arm64`) |
| `publish_pypi`, `publish_ghcr`, `dry_run` | inputs | what a tag push publishes; a dry run publishes nothing |
| `publish_dev_images`, `dev_branch` | inputs | optional GHCR `dev` and `{next}.devN` tags from the dev branch; off by default, skipped on a dry run |
| `dev_docker_only` | input | default true: a dev-image run builds/pushes only the container and skips standalone legs, SHA256SUMS, PyPI and the release; a dry run builds the image without pushing |
| `simulate_dev_push` | input | dry-run only: treat this run as a docker-only dev-image build on the current branch (image built, never pushed). Fails if `dry_run` is false. |
| `asset_branch` | input | branch segment of asset names (`main` for tag pushes) |
| `health_path` | input | URL the smoke tests poll after starting the app (no fallback to `/api/v1/status`) |
| `ui_path` | input | web UI folder built into the wheel (empty to skip). A directory without `package.json` but with `index.html` is copied as a static UI. |
| `ui_dir` | input | destination inside the package (default `<python_module>/ui`) |
| `npm_cache_dependency_path` | input | lockfiles for `setup-node` cache. Empty: use only paths that exist, with `.` segments stripped so `ui_package_dir: "."` is valid. |
| `project_dir` | input | subdirectory that contains the Python project (empty: repo root) |
| `pipeline_ref` | input | Consistency check against the reusable workflow SHA (the default). Must match `uses:` unless `allow_pipeline_ref_override` is true, which skips the check but still runs scripts from the workflow SHA. |
| `platforms` | input | comma-separated list of `linux-x64`, `linux-arm64`, `linux-musl-x64`, `linux-musl-arm64`, `osx-arm64`, `osx-x64`, `win-x64`, or `all` |
| `build_jobs` | input | musl compile job count (default 1) |
| `default_port` | input | port the packaged launcher and `.app` open (default 7470) |
| `smoke_imports` | input | extra modules the smoke test imports (comma-separated) |
| `smoke_script` | input | Python file, relative to `project_dir`, that every smoke test runs with the packaged app's Python and ffmpeg (see [The app's own smoke script](#the-apps-own-smoke-script)). The prepare job fails when the file does not exist. Empty: skipped. |
| `ui_build_command` | input | shell command that builds the UI instead of `npm ci && npm run build`. Runs in `ui_package_dir` and must leave `<ui_path>/dist/index.html` (`$UI_DIST` points there). Lets an app with no `ui/package.json` drop its shim. |
| `ui_package_dir` | input | directory holding the UI's `package.json`, relative to `project_dir` (default `ui_path`). Its lockfile is added to the npm cache paths. Joined paths are normalized (`.` segments stripped), so `ui_package_dir: "."` becomes `package-lock.json`, not `././package-lock.json` (which `setup-node` rejects). |
| `expected_config` | input | default `true`: the smoke tests (bash and PowerShell, as `EXPECT_CONFIG`) fail unless the app creates its config file at `$<PREFIX>_CONFIG`. `false` skips the check. |
| `data_dir_env` | input | env var the launchers (`<app>`, `.bat`, `.app`) and the smoke tests set for the data folder (default `<PYTHON_MODULE uppercased>_DATA_DIR`, e.g. `DOBLARR_DATA_DIR`). An already-set value wins, independently of whether the config path is already set. The smoke tests fail unless the app creates that folder, and if health JSON has `data_dir` it must match. |
| `installer_app_id` | input | Inno Setup AppId (Marcarr default is the existing GUID; other apps get a stable id from `app_name`) |
| `main_branch`, `require_verified_commit` | inputs | tag checks (defaults `main`, `true`) |
| `pypi_environment` | input | GitHub environment holding `PYPI_TOKEN` (default `pypi`) |

The calling workflow must grant `contents: write` and `packages: write`.
Nothing else (no npm token, no Apple certificate) is needed.

Scripts that used to hardcode Marcarr (`python -m marcarr`, `[all]`,
`/api/v1/status`, `Marcarr.bat`) now read `PYTHON_MODULE`, `EXTRAS`,
`HEALTH_PATH`, `APP_NAME`, and friends from the workflow inputs. Config
environment variables use the uppercased package name (`FANSCUT_CONFIG`,
`MARCARR_CONFIG`, `DOBLARR_CONFIG`). The smoke tests run with the extracted
app folder as the working directory (bash `cd`, PowerShell `Set-Location` and
`Start-Process -WorkingDirectory`), so relative config paths resolve as they
would for a user who unpacked the download.

### Do not let Dependabot bump the pin

Dependabot's `github-actions` ecosystem also updates reusable-workflow `uses:`
refs. A bump of `release-reusable.yml@<sha>` would not update `pipeline_ref`
(the drift check then fails), and it pulls in an untested pipeline. Move the
pin by hand, after a green dry run. In the app's `.github/dependabot.yml`:

```yaml
version: 2
updates:
  - package-ecosystem: github-actions
    directory: /
    schedule:
      interval: weekly
    ignore:
      # Bumped by hand after a dry run (see Marcarr docs/RELEASING.md).
      - dependency-name: jhd3197/marcarr/.github/workflows/release-reusable.yml
      - dependency-name: jhd3197/marcarr/*
```

## Side tags

Tags that are not `vX.Y.Z` (for example `settings-kit-v0.1.1`) do not trigger
this workflow and are ignored when picking the previous release for the Full
Changelog link. The settings kit has its own tag workflow
(`.github/workflows/settings-kit-release.yml`); see
`packages/settings-kit/README.md`.

## Changelog format

Keep a `CHANGELOG.md` at the repo root, with an **Unreleased** section on `dev`
and a `## X.Y.Z` section for each release (summary paragraph, then Fixed /
Added / Changed). The GitHub release body is the auto-generated notes, not a
paste of this file, but the file remains the narrative history.
