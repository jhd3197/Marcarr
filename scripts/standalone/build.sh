#!/usr/bin/env bash
# Build a relocatable standalone tree: CPython (python-build-standalone) + the
# app wheel + ffmpeg, then pack it as <App>.<branch>.<version>.<platform>.tar.gz
# (or a folder ready for the macOS .app wrapper).
#
# Required env: APP_NAME, PACKAGE_NAME, PYTHON_MODULE, VERSION, ASSET_BRANCH, PLATFORM
# Optional: EXTRAS (unset defaults to all; explicit empty means no extras), WHEEL,
#           OUT (default dist-standalone), HEALTH_PATH, MAKE_APP (1 to also write a
#           .app next to the tar on osx-*), ROOT_DIR / PROJECT_DIR (caller repo;
#           default is the current directory, not this script's repo),
#           CONFIG_PREFIX (default: PACKAGE_NAME uppercased), DEFAULT_PORT (7470),
#           BUILD_JOBS (default 1 on musl, unset otherwise),
#           DATA_DIR_ENV (default: <PYTHON_MODULE upper>_DATA_DIR)
set -euo pipefail

file_sha256() {
  # Write "<hash>  <basename>" next to the file, GNU sha256sum format.
  local f=$1 dest=$2
  local dir base hash
  dir=$(CDPATH= cd -- "$(dirname "$f")" && pwd)
  base=$(basename "$f")
  if command -v sha256sum >/dev/null 2>&1; then
    (cd "$dir" && sha256sum "$base" > "$dest")
  else
    hash=$(shasum -a 256 "$f" | awk '{print $1}')
    printf '%s  %s\n' "$hash" "$base" > "$dest"
  fi
}

# Stop when a download is not the file pinned in versions.env.
check_sha256() {
  local f=$1 want=$2 got
  if command -v sha256sum >/dev/null 2>&1; then
    got=$(sha256sum "$f" | awk '{print $1}')
  else
    got=$(shasum -a 256 "$f" | awk '{print $1}')
  fi
  if [ "$got" != "$want" ]; then
    echo "sha256 mismatch: got $got, versions.env has $want" >&2
    return 1
  fi
}

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
# The app being packaged is the caller's checkout (cwd / PROJECT_DIR), not
# necessarily the repo this script was checked out from.
ROOT_DIR=$(CDPATH= cd -- "${ROOT_DIR:-$PWD}" && pwd)
# shellcheck source=versions.env
. "$SCRIPT_DIR/versions.env"

APP_NAME=${APP_NAME:?}
PACKAGE_NAME=${PACKAGE_NAME:?}
PYTHON_MODULE=${PYTHON_MODULE:?}
VERSION=${VERSION:?}
ASSET_BRANCH=${ASSET_BRANCH:?}
PLATFORM=${PLATFORM:?}
# ${EXTRAS-all}: unset -> all (Marcarr local builds). Explicit empty -> no extras.
EXTRAS="${EXTRAS-all}"
OUT=${OUT:-dist-standalone}
WHEEL=${WHEEL:-}
CONFIG_PREFIX=${CONFIG_PREFIX:-$(printf '%s' "$PACKAGE_NAME" | tr '[:lower:]-' '[:upper:]_')}
DEFAULT_PORT=${DEFAULT_PORT:-7470}
BUILD_JOBS=${BUILD_JOBS:-}
# DATA_DIR_ENV: env var the launcher sets for the data folder
# (default <PYTHON_MODULE upper>_DATA_DIR, e.g. DOBLARR_DATA_DIR).
MODULE_PREFIX=$(printf '%s' "$PYTHON_MODULE" | tr '[:lower:]-' '[:upper:]_')
DATA_DIR_ENV=${DATA_DIR_ENV:-${MODULE_PREFIX}_DATA_DIR}
case "$DATA_DIR_ENV" in
  [A-Za-z_]*) ;;
  *) echo "DATA_DIR_ENV must be an environment variable name" >&2; exit 1 ;;
esac
if printf '%s' "$DATA_DIR_ENV" | grep -q '[^A-Za-z0-9_]'; then
  echo "DATA_DIR_ENV must be an environment variable name" >&2; exit 1
fi
# make-app.sh is a child process and needs these.
export CONFIG_PREFIX DEFAULT_PORT BUILD_JOBS PYTHON_MODULE PACKAGE_NAME DATA_DIR_ENV

asset_stem="${APP_NAME}.${ASSET_BRANCH}.${VERSION}.${PLATFORM}"
workdir=$(mktemp -d)
trap 'rm -rf "$workdir"' EXIT
tree="$workdir/$asset_stem"
mkdir -p "$tree/ffmpeg" "$OUT"
OUT=$(CDPATH= cd -- "$OUT" && pwd)

pbs_triple() {
  case "$PLATFORM" in
    linux-x64) echo "x86_64-unknown-linux-gnu" ;;
    linux-arm64) echo "aarch64-unknown-linux-gnu" ;;
    linux-musl-x64) echo "x86_64-unknown-linux-musl" ;;
    linux-musl-arm64) echo "aarch64-unknown-linux-musl" ;;
    osx-arm64) echo "aarch64-apple-darwin" ;;
    osx-x64) echo "x86_64-apple-darwin" ;;
    *) echo "Unknown PLATFORM=$PLATFORM" >&2; return 1 ;;
  esac
}

fetch_python() {
  local triple url tarball
  triple=$(pbs_triple)
  tarball="cpython-${PBS_PYTHON}+${PBS_RELEASE}-${triple}-install_only.tar.gz"
  url="https://github.com/astral-sh/python-build-standalone/releases/download/${PBS_RELEASE}/${tarball}"
  echo "Downloading $tarball"
  curl -fsSL "$url" -o "$workdir/python.tar.gz"
  tar -xzf "$workdir/python.tar.gz" -C "$tree"
  # The archive unpacks a "python/" directory.
  test -x "$tree/python/bin/python"
}

fetch_ffmpeg_btbn() {
  local url=$1 sha256=$2
  echo "Downloading ${url##*/}"
  if ! curl -fsSL "$url" -o "$workdir/ffmpeg.txz"; then
    echo "could not download $url (pinned in versions.env; BtbN deletes builds after two years)" >&2
    return 1
  fi
  check_sha256 "$workdir/ffmpeg.txz" "$sha256"
  mkdir -p "$workdir/ffmpeg"
  tar -xJf "$workdir/ffmpeg.txz" -C "$workdir/ffmpeg"
  local ff
  ff=$(find "$workdir/ffmpeg" -type f -name ffmpeg | head -n1)
  test -n "$ff"
  cp "$ff" "$(dirname "$ff")/ffprobe" "$tree/ffmpeg/"
  chmod +x "$tree/ffmpeg/ffmpeg" "$tree/ffmpeg/ffprobe"
  if [ -f "$(dirname "$ff")/../LICENSE.txt" ]; then
    cp "$(dirname "$ff")/../LICENSE.txt" "$tree/ffmpeg/LICENSE.txt"
  elif [ -f "$(dirname "$(dirname "$ff")")/LICENSE.txt" ]; then
    cp "$(dirname "$(dirname "$ff")")/LICENSE.txt" "$tree/ffmpeg/LICENSE.txt"
  fi
}

fetch_ffmpeg_eugeneware() {
  local suffix=$1
  local base="https://github.com/eugeneware/ffmpeg-static/releases/download/${FFMPEG_STATIC_TAG}"
  echo "Downloading ffmpeg-static $suffix"
  curl -fsSL "$base/ffmpeg-${suffix}" -o "$tree/ffmpeg/ffmpeg"
  curl -fsSL "$base/ffprobe-${suffix}" -o "$tree/ffmpeg/ffprobe"
  curl -fsSL "$base/${suffix#ffmpeg-}.LICENSE" -o "$tree/ffmpeg/LICENSE.txt" || true
  chmod +x "$tree/ffmpeg/ffmpeg" "$tree/ffmpeg/ffprobe"
}

# Alpine's ffmpeg is dynamically linked; copy its libraries next to it so the
# tree still runs on a musl system that does not have those packages.
fetch_ffmpeg_alpine() {
  if ! command -v apk >/dev/null 2>&1; then
    echo "linux-musl builds must run inside Alpine (apk not found)" >&2
    return 1
  fi
  apk add --no-cache ffmpeg patchelf >/dev/null
  cp /usr/bin/ffmpeg /usr/bin/ffprobe "$tree/ffmpeg/"
  mkdir -p "$tree/ffmpeg/lib"
  copy_needed_libs() {
    local bin=$1
    ldd "$bin" | awk '/=>/ {print $3} /^\// {print $1}' | while read -r lib; do
      [ -n "$lib" ] && [ -f "$lib" ] || continue
      case "$lib" in
        /lib/ld-musl-*) continue ;;
      esac
      local base
      base=$(basename "$lib")
      if [ ! -f "$tree/ffmpeg/lib/$base" ]; then
        cp -L "$lib" "$tree/ffmpeg/lib/$base"
      fi
    done
  }
  copy_needed_libs /usr/bin/ffmpeg
  copy_needed_libs /usr/bin/ffprobe
  # Also pick up libs needed by the libs we just copied (one extra pass).
  for lib in "$tree/ffmpeg/lib"/*; do
    copy_needed_libs "$lib" || true
  done
  patchelf --set-rpath "\$ORIGIN/lib" "$tree/ffmpeg/ffmpeg" "$tree/ffmpeg/ffprobe"
  # LICENSE: Alpine includes it in /usr/share/licenses when present.
  if [ -d /usr/share/licenses/ffmpeg ]; then
    cp -R /usr/share/licenses/ffmpeg "$tree/ffmpeg/licenses" || true
  fi
}

fetch_ffmpeg() {
  case "$PLATFORM" in
    linux-x64) fetch_ffmpeg_btbn "$FFMPEG_LINUX64_URL" "$FFMPEG_LINUX64_SHA256" ;;
    linux-arm64) fetch_ffmpeg_btbn "$FFMPEG_LINUXARM64_URL" "$FFMPEG_LINUXARM64_SHA256" ;;
    linux-musl-*) fetch_ffmpeg_alpine ;;
    osx-arm64) fetch_ffmpeg_eugeneware darwin-arm64 ;;
    osx-x64) fetch_ffmpeg_eugeneware darwin-x64 ;;
  esac
  "$tree/ffmpeg/ffmpeg" -version > "$workdir/ffmpeg.ver"
  "$tree/ffmpeg/ffprobe" -version > "$workdir/ffprobe.ver"
  head -n1 "$workdir/ffmpeg.ver" "$workdir/ffprobe.ver"
}


# On musl, opencv (and some other wheels) link against Alpine libraries that
# are not present on a bare musl system. Copy them next to the tree and put
# that directory on LD_LIBRARY_PATH from the launcher.
bundle_native_libs() {
  case "$PLATFORM" in
    linux-musl-*) ;;
    *) return 0 ;;
  esac
  if command -v apk >/dev/null 2>&1; then
    apk add --no-cache musl-utils >/dev/null 2>&1 || true
  fi
  echo "Bundling native libraries for $PLATFORM..." >&2
  local py="$tree/python/bin/python"
  local helper
  helper="$SCRIPT_DIR/bundle-native-libs.py"
  if [ ! -x "$py" ]; then
    echo "bundled python is missing at $py" >&2
    return 1
  fi
  if [ ! -f "$helper" ]; then
    echo "bundle-native-libs.py is missing at $helper" >&2
    return 1
  fi
  "$py" -I "$helper" "$tree"
}

write_launcher() {
  local cmd="$tree/$PACKAGE_NAME"
  cat > "$cmd" <<LAUNCH
#!/bin/sh
HERE=\$(CDPATH= cd -- "\$(dirname "\$0")" && pwd)
export PATH="\$HERE/ffmpeg:\$PATH"
if [ -d "\$HERE/lib" ]; then
  LD_LIBRARY_PATH="\$HERE/lib\${LD_LIBRARY_PATH:+:\$LD_LIBRARY_PATH}"
  export LD_LIBRARY_PATH
fi
# Prefer already-set config / data-dir values; otherwise use a folder next to this file.
# These are independent: a pre-set CONFIG must not skip exporting the data dir.
if [ -z "\${${CONFIG_PREFIX}_CONFIG:-}" ]; then
  export ${CONFIG_PREFIX}_CONFIG="\$HERE/config/config.yaml"
fi
if [ -z "\${${DATA_DIR_ENV}:-}" ]; then
  export ${DATA_DIR_ENV}="\$HERE/config/data"
fi
mkdir -p "\$HERE/config"
exec "\$HERE/python/bin/python" -I -m ${PYTHON_MODULE} "\$@"
LAUNCH
  chmod +x "$cmd"
}

install_app() {
  local py="$tree/python/bin/python"
  "$py" -m pip install --upgrade pip --no-warn-script-location --disable-pip-version-check
  local spec
  if [ -n "$WHEEL" ]; then
    case "$WHEEL" in
      /*) wheel_path="$WHEEL" ;;
      *) wheel_path="$ROOT_DIR/$WHEEL" ;;
    esac
    # Also accept a path already relative to the current directory (CI).
    if [ ! -f "$wheel_path" ] && [ -f "$WHEEL" ]; then
      wheel_path=$(CDPATH= cd -- "$(dirname "$WHEEL")" && pwd)/$(basename "$WHEEL")
    fi
    test -f "$wheel_path"
    spec="$wheel_path"
  else
    spec="$ROOT_DIR"
  fi
  if [ -n "$EXTRAS" ]; then
    spec="${spec}[${EXTRAS}]"
  fi
  # opencv-python-headless has no musllinux wheels (as of 5.1.0.95). On musl we
  # compile it from the sdist; everywhere else, refuse a source build so a
  # missing wheel fails fast instead of a 40-minute compile.
  local pip_args=(--no-warn-script-location --disable-pip-version-check)
  case "$PLATFORM" in
    linux-musl-*)
      if command -v apk >/dev/null 2>&1; then
        apk add --no-cache build-base cmake linux-headers musl-dev zlib-dev \
          libjpeg-turbo-dev libpng-dev libwebp-dev tiff-dev openblas-dev python3-dev \
          linux-headers >/dev/null
      fi
      # The bundled Python was built with clang and says so in its sysconfig.
      # scikit-build 1.0+ takes the compiler from there, but Alpine's
      # build-base only has gcc, so name it.
      export CC="${CC:-gcc}" CXX="${CXX:-g++}"
      export CMAKE_ARGS="${CMAKE_ARGS:-} -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTS=OFF -DBUILD_PERF_TESTS=OFF -DBUILD_EXAMPLES=OFF -DBUILD_opencv_apps=OFF -DWITH_GTK=OFF -DWITH_QT=OFF -DWITH_CUDA=OFF -DWITH_OPENCL=OFF"
      pip_args+=(--prefer-binary)
      # Alpine's ninja is samurai, which can mis-order scikit-learn's Cython
      # steps (no musllinux wheel; mesonbuild/meson#13212). Use upstream ninja
      # from PyPI, first on PATH, and cap parallelism (default 1).
      local jobs=${BUILD_JOBS:-1}
      "$py" -m pip install "${pip_args[@]}" --target "$workdir/ninja" ninja
      if [ -x "$workdir/ninja/bin/ninja" ]; then
        mv "$workdir/ninja/bin/ninja" "$workdir/ninja/bin/ninja.bin"
        printf '#!/bin/sh\nexec "$(dirname "$0")/ninja.bin" -j%s "$@"\n' "$jobs" > "$workdir/ninja/bin/ninja"
        chmod +x "$workdir/ninja/bin/ninja"
        export PATH="$workdir/ninja/bin:$PATH"
        export NINJA="$workdir/ninja/bin/ninja"
      fi
      export MAKEFLAGS="-j${jobs}"
      export CMAKE_BUILD_PARALLEL_LEVEL="$jobs"
      export NPY_NUM_BUILD_JOBS="$jobs"
      export MAX_JOBS="$jobs"
      export SETUPTOOLS_BUILD_JOBS="$jobs"
      ;;
    *)
      pip_args+=(--only-binary=opencv-python,opencv-python-headless)
      ;;
  esac
  "$py" -m pip install "${pip_args[@]}" "$spec"
  "$py" -c "import ${PYTHON_MODULE}; print(${PYTHON_MODULE}.__version__)"
}

copy_docs() {
  local dir
  for dir in ${PROJECT_DIR:+"$PROJECT_DIR"} "$ROOT_DIR" "$PWD"; do
    [ -n "$dir" ] || continue
    if [ -f "$dir/LICENSE" ]; then
      cp "$dir/LICENSE" "$tree/LICENSE.txt"
      break
    elif [ -f "$dir/LICENSE.txt" ]; then
      cp "$dir/LICENSE.txt" "$tree/LICENSE.txt"
      break
    fi
  done
  cat > "$tree/README.txt" <<README
${APP_NAME} ${VERSION} (${PLATFORM})

Run ./${PACKAGE_NAME} --version
Start the app with ./${PACKAGE_NAME} serve
It listens on http://127.0.0.1:${DEFAULT_PORT} by default. Settings and data go in the
config folder next to this file (or in \$${CONFIG_PREFIX}_CONFIG / \$${DATA_DIR_ENV}).

This tree includes a portable CPython and ffmpeg. You do not need a system
Python or ffmpeg install.
README
}

pack_tar() {
  mkdir -p "$OUT"
  local tar="$OUT/${asset_stem}.tar.gz"
  tar -czf "$tar" -C "$workdir" "$asset_stem"
  file_sha256 "$tar" "$OUT/${asset_stem}.tar.gz.sha256"
  echo "Built $tar ($(wc -c < "$tar") bytes)"
}

# Keep the unpacked tree for make-app.sh / smoke.sh when requested.
keep_tree() {
  local dest="$OUT/$asset_stem"
  rm -rf "$dest"
  cp -a "$tree" "$dest"
}

fetch_python
fetch_ffmpeg
install_app
bundle_native_libs
write_launcher
copy_docs
keep_tree
pack_tar

if [ "${MAKE_APP:-0}" = "1" ]; then
  "$SCRIPT_DIR/make-app.sh"
fi
