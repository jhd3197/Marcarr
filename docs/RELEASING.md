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
| `win-x64` zip | `windows-latest` | Official embeddable CPython 3.12 + pip | BtbN `win64-gpl` (static), same as today | Proven packager; smoke-tests `--version`, imports, ffmpeg, and a local serve |
| `win-x64` installer | same job | Inno Setup (`choco install innosetup`) | bundled in the tree | Wraps the portable folder; Start Menu shortcut to `Marcarr.bat` |
| `linux-x64` | `ubuntu-24.04` | PBS `x86_64-unknown-linux-gnu` | BtbN `linux64-gpl` (static) | `opencv-python-headless` manylinux wheel |
| `linux-arm64` | `ubuntu-24.04-arm` | PBS `aarch64-unknown-linux-gnu` | BtbN `linuxarm64-gpl` (static) | Native arm64 runner, no QEMU |
| `linux-musl-x64` | `ubuntu-24.04` + `alpine:3.21` container | PBS `x86_64-unknown-linux-musl` | Alpine `apk add ffmpeg` + `patchelf` rpath | **OpenCV has no musllinux wheels** (as of 5.1.0.95); this job compiles it from the sdist (~15–20 min). Linked Alpine libraries (e.g. libjpeg) are copied into `lib/` by `scripts/standalone/bundle-native-libs.py` and put on `LD_LIBRARY_PATH` (including the smoke test's direct `import cv2`). Smoke-tested inside a fresh Alpine. |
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

## GHCR and PyPI

Unchanged in spirit: a multi-arch (`linux/amd64,linux/arm64`) image is pushed
to `ghcr.io/<owner>/<image>` as `X.Y.Z`, `X.Y`, `latest`, and the git SHA.
Docker Hub is also pushed when `DOCKERHUB_USERNAME` / `DOCKERHUB_TOKEN` are
set. The `pypi` environment and `PYPI_TOKEN` secret still upload the wheel and
sdist. Both jobs are skipped on a dry run.

`publish.yml` is a manual `workflow_dispatch` fallback only. Do not hook it
back to `release: published`, or a tag-driven release would upload to PyPI
twice.

## FansCut and Doblarr: call or copy

Prefer calling the reusable workflow so fixes land once. In the app's
`.github/workflows/release.yml`:

```yaml
name: Release
on:
  push:
    tags: ["v*.*.*"]
  workflow_dispatch:

permissions:
  contents: write
  packages: write

jobs:
  release:
    uses: jhd3197/marcarr/.github/workflows/release-reusable.yml@v0.3.3   # pin to a Marcarr tag
    permissions:
      contents: write
      packages: write
    with:
      app_name: FansCut          # or Doblarr
      package_name: fanscut
      python_module: fanscut
      version_path: fanscut/__init__.py
      extras: all                # or empty
      image_name: fanscut
      image_title: FansCut
      image_description: ...
      publish_pypi: false        # set true if the app has a PyPI project
      publish_ghcr: true
      dry_run: ${{ github.event_name != 'push' }}
      asset_branch: ${{ github.event_name == 'push' && 'main' || github.ref_name }}
      health_path: /api/v1/health
      ui_path: ui
      pipeline_ref: v0.3.3       # same pin; used if this repo has no scripts/standalone yet
    secrets:
      PYPI_TOKEN: ${{ secrets.PYPI_TOKEN }}
      DOCKERHUB_USERNAME: ${{ secrets.DOCKERHUB_USERNAME }}
      DOCKERHUB_TOKEN: ${{ secrets.DOCKERHUB_TOKEN }}
```

Until Marcarr 0.3.3 is tagged, `@v0.3.3` does not exist: pin `uses:` and
`pipeline_ref` to a dev commit SHA instead (for example the dev SHA a
round report gives you), and switch to the tag once it ships.

Also copy, once:

- `.github/release.yml` (note categories)
- This document, and the PR template reminder about labels
- `scripts/standalone/*` and `scripts/windows/*` if you want to adapt launchers,
  Inno Setup, or smoke tests (the workflow checks out Marcarr's copies when
  those files are missing, via `pipeline_ref`)

Each app needs its own `PYPI_TOKEN` (if publishing), Dockerfile, version file,
and a health endpoint the smoke test can hit. The Windows launcher name
defaults to `Marcarr.bat`; override it in a copied `build-installer.ps1` /
`installer.iss` if the app uses a different file.

Alternatively, copy `.github/workflows/release-reusable.yml` into the app and
point the thin caller at `./.github/workflows/release-reusable.yml`.

## Required secrets and inputs

| Name | Kind | Needed for |
| --- | --- | --- |
| `PYPI_TOKEN` | secret, in a `pypi` environment | `publish_pypi: true` only |
| `DOCKERHUB_USERNAME` / `DOCKERHUB_TOKEN` | secrets | optional Docker Hub push; GHCR uses `GITHUB_TOKEN` |
| `app_name`, `package_name`, `python_module` | inputs | asset names, wheel to install, `python -m <module>` |
| `version_path` | input | file holding `__version__` (default `<module>/__init__.py`) |
| `extras` | input | pip extras for the standalone builds (`all` for Marcarr) |
| `image_name`, `image_title`, `image_description` | inputs | GHCR image and OCI labels |
| `dockerfile`, `docker_platforms` | inputs | image build (defaults `Dockerfile`, `linux/amd64,linux/arm64`) |
| `publish_pypi`, `publish_ghcr`, `dry_run` | inputs | what a tag push publishes; a dry run publishes nothing |
| `asset_branch` | input | branch segment of asset names (`main` for tag pushes) |
| `health_path` | input | URL the smoke tests poll after starting the app |
| `ui_path` | input | web UI folder built into the wheel (empty to skip) |
| `pipeline_ref` | input | Marcarr ref to borrow `scripts/standalone` and `scripts/windows` from |
| `main_branch`, `require_verified_commit` | inputs | tag checks (defaults `main`, `true`) |
| `pypi_environment` | input | GitHub environment holding `PYPI_TOKEN` (default `pypi`) |

The calling workflow must grant `contents: write` and `packages: write`.
Nothing else (no npm token, no Apple certificate) is needed.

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
