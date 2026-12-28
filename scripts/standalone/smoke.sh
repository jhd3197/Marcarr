#!/usr/bin/env bash
# Smoke-test a standalone tree: --version, imports, a tiny video made with the
# bundled ffmpeg, the app's own smoke script (optional), and a short-lived
# server that answers the health endpoint and (optionally) serves the UI.
#
# Required env: TREE (path to the unpacked asset folder), PACKAGE_NAME, PYTHON_MODULE
# Optional: PORT (default 7471), HEALTH_PATH (default /api/v1/health),
#           SMOKE_IMPORTS (comma-separated extra modules), CHECK_UI (default 1),
#           EXPECT_CONFIG (default 1; 0/false skips the config-file check),
#           CONFIG_PREFIX (default: PACKAGE_NAME uppercased),
#           DATA_DIR_ENV (data folder env var, default <PYTHON_MODULE upper>_DATA_DIR),
#           SMOKE_SCRIPT (a Python file of the app, relative to PROJECT_DIR; run with
#           the bundled Python, SMOKE_DIR is an empty folder for what it makes)
# The server and CLI run with the extracted tree as the working directory.
set -euo pipefail

TREE=${TREE:?}
PACKAGE_NAME=${PACKAGE_NAME:?}
PYTHON_MODULE=${PYTHON_MODULE:-$PACKAGE_NAME}
PORT=${PORT:-7471}
HEALTH_PATH=${HEALTH_PATH:-/api/v1/health}
CHECK_UI=${CHECK_UI:-1}
EXPECT_CONFIG=${EXPECT_CONFIG:-1}
case "$EXPECT_CONFIG" in false|False|no|0) EXPECT_CONFIG=0 ;; *) EXPECT_CONFIG=1 ;; esac
CONFIG_PREFIX=${CONFIG_PREFIX:-$(printf '%s' "$PACKAGE_NAME" | tr '[:lower:]-' '[:upper:]_')}
MODULE_PREFIX=$(printf '%s' "$PYTHON_MODULE" | tr '[:lower:]-' '[:upper:]_')
DATA_DIR_ENV=${DATA_DIR_ENV:-${MODULE_PREFIX}_DATA_DIR}
case "$DATA_DIR_ENV" in
  [A-Za-z_]*) ;;
  *) echo "DATA_DIR_ENV must be an environment variable name" >&2; exit 1 ;;
esac
if printf '%s' "$DATA_DIR_ENV" | grep -q '[^A-Za-z0-9_]'; then
  echo "DATA_DIR_ENV must be an environment variable name" >&2; exit 1
fi
TREE=$(CDPATH= cd -- "$TREE" && pwd)
here=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
app_script=""
if [ -n "${SMOKE_SCRIPT:-}" ]; then
  case "$SMOKE_SCRIPT" in
    /*) app_script=$SMOKE_SCRIPT ;;
    *) app_script=$(CDPATH= cd -- "${PROJECT_DIR:-.}" && pwd)/$SMOKE_SCRIPT ;;
  esac
  if [ ! -f "$app_script" ]; then
    echo "the smoke script $app_script does not exist" >&2
    exit 1
  fi
fi

cmd="$TREE/$PACKAGE_NAME"
py="$TREE/python/bin/python"
test -x "$cmd"
test -x "$py"
test -x "$TREE/ffmpeg/ffmpeg"
test -x "$TREE/ffmpeg/ffprobe"

tmpdir=$(mktemp -d)
trap 'rm -rf "$tmpdir"' EXIT

# Export the app's config/data env vars by prefix (MARCARR_CONFIG, FANSCUT_CONFIG, ...).
config_file="$tmpdir/config.yaml"
data_dir="$tmpdir/data"
eval "export ${CONFIG_PREFIX}_CONFIG=\"\$config_file\""
eval "export ${DATA_DIR_ENV}=\"\$data_dir\""
export PATH="$TREE/ffmpeg:$PATH"
# The launchers also set this; the direct `python -I -c import` check below
# needs it too, or musl trees fail with a missing libjpeg (etc.).
if [ -d "$TREE/lib" ]; then
  LD_LIBRARY_PATH="$TREE/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  export LD_LIBRARY_PATH
fi
# Run from the extracted app folder, like a user who unpacked it.
cd "$TREE"

"$cmd" --version

imports="$PYTHON_MODULE"
if [ -n "${SMOKE_IMPORTS:-}" ]; then
  extra=$(printf '%s' "$SMOKE_IMPORTS" | tr ', ' '  ' | xargs | tr ' ' ',')
  if [ -n "$extra" ]; then
    imports="${PYTHON_MODULE},${extra}"
  fi
fi
"$py" -I -c "import ${imports}; print('imports ok')"

"$TREE/ffmpeg/ffmpeg" -version > "$tmpdir/ffmpeg.ver"
"$TREE/ffmpeg/ffprobe" -version > "$tmpdir/ffprobe.ver"
head -n1 "$tmpdir/ffmpeg.ver" "$tmpdir/ffprobe.ver"
"$py" -I "$here/ffmpeg-smoke.py" "$TREE/ffmpeg"

if [ -n "$app_script" ]; then
  # Its own config and data folder: the server checks below need a first start.
  mkdir "$tmpdir/app" "$tmpdir/app-files"
  env "${CONFIG_PREFIX}_CONFIG=$tmpdir/app/config.yaml" "${DATA_DIR_ENV}=$tmpdir/app/data" \
    SMOKE_DIR="$tmpdir/app-files" "$py" -I "$app_script"
  echo "smoke script ok: $SMOKE_SCRIPT"
fi

log="$tmpdir/serve.log"
"$cmd" serve --host 127.0.0.1 --port "$PORT" >"$log" 2>&1 &
pid=$!
cleanup_server() {
  kill "$pid" 2>/dev/null || true
  wait "$pid" 2>/dev/null || true
  rm -rf "$tmpdir"
}
trap cleanup_server EXIT

ok=0
for i in $(seq 1 60); do
  if ! kill -0 "$pid" 2>/dev/null; then
    echo "server exited early:" >&2
    tail -n 30 "$log" >&2
    exit 1
  fi
  if curl -fsS "http://127.0.0.1:${PORT}${HEALTH_PATH}" -o "$tmpdir/health.json" 2>/dev/null; then
    ok=1
    break
  fi
  sleep 1
done
if [ "$ok" != 1 ]; then
  echo "the API did not come up at ${HEALTH_PATH}:" >&2
  tail -n 40 "$log" >&2
  exit 1
fi
echo "health: $(cat "$tmpdir/health.json")"
if [ ! -d "$data_dir" ]; then
  echo "expected the app to use \$${DATA_DIR_ENV} and create $data_dir" >&2
  exit 1
fi
echo "data dir created via \$${DATA_DIR_ENV}: $data_dir"
# If the health payload reports a data_dir, it must be the folder we set.
reported=$("$py" -I -c "import json,sys; d=json.load(open(sys.argv[1])); print(d.get('data_dir') or '')" "$tmpdir/health.json" || true)
if [ -n "$reported" ] && [ "$reported" != "$data_dir" ]; then
  echo "health data_dir was $reported, expected \$${DATA_DIR_ENV}=$data_dir" >&2
  exit 1
fi
if [ "$CHECK_UI" = "1" ]; then
  page=$(curl -fsS "http://127.0.0.1:${PORT}/")
  if ! printf '%s' "$page" | grep -q 'id="root"'; then
    echo "the web UI is not served. First bytes:" >&2
    printf '%s' "$page" | head -c 500 >&2
    echo >&2
    exit 1
  fi
fi
if [ "$EXPECT_CONFIG" = "1" ] && [ ! -f "$config_file" ]; then
  echo "expected a config file to be created at \$${CONFIG_PREFIX}_CONFIG" >&2
  exit 1
fi
echo "smoke ok"
