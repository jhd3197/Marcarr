Standalone build scripts used by the reusable release workflow. How to cut a
release, what each platform needs, and how FansCut / Doblarr can call this:
[docs/RELEASING.md](../../docs/RELEASING.md).

These scripts are always run from a side checkout of this repo
(`.marcarr-pipeline`) so callers do not have to copy them. They build the
*caller* checkout (`PROJECT_DIR` / the current directory), using
`PYTHON_MODULE`, `EXTRAS` (explicit empty means no extras), `HEALTH_PATH`,
`APP_NAME`, and `DEFAULT_PORT` rather than Marcarr-specific hardcoding.

Pinned CPython and ffmpeg versions: [versions.env](versions.env).
