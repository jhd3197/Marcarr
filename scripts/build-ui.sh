#!/usr/bin/env bash
# Build the web UI. The caller repo is PROJECT_DIR (default: the current
# directory), not this script's parent: the script may live in a side checkout
# of the Marcarr pipeline. If the caller vendors packages/settings-kit, build
# that first so the file: dependency resolves. FansCut and Doblarr install the
# kit as a normal package and skip that step.
#
# Usage: build-ui.sh [ui-dir]
# If ui-dir has no package.json but contains index.html or dist/index.html,
# that static tree is used as-is (no npm).
#
# Optional env:
#   UI_PACKAGE_DIR    directory that holds package.json (default: ui-dir). For
#                     a repo whose package.json lives at the root or elsewhere.
#   UI_BUILD_COMMAND  shell command run in UI_PACKAGE_DIR instead of
#                     `npm ci && npm run build`. It must leave the built UI in
#                     <ui-dir>/dist/index.html (UI_DIST is exported for it).
set -euo pipefail
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
joinp() { python3 "$SCRIPT_DIR/standalone/normalize-path.py" join "$@"; }
PROJECT_DIR=$(CDPATH= cd -- "${PROJECT_DIR:-${ROOT_DIR:-$PWD}}" && pwd)
if [ -n "${1:-}" ]; then
  UI=$1
  case "$UI" in
    /*) ;;
    *)
      # Do not prefix PROJECT_DIR if the caller already passed a path
      # that exists (e.g. tests/fixtures/release-app/web).
      if [ -d "$UI" ] || [ -f "$UI/index.html" ] || [ -f "$UI/package.json" ]; then
        UI=$(CDPATH= cd -- "$UI" && pwd)
      elif [ -d "$(joinp "$PROJECT_DIR" "$UI")" ] || [ -f "$(joinp "$PROJECT_DIR" "$UI" index.html)" ] || [ -f "$(joinp "$PROJECT_DIR" "$UI" package.json)" ]; then
        UI=$(joinp "$PROJECT_DIR" "$UI")
      fi
      ;;
  esac
else
  UI="$PROJECT_DIR/ui"
fi

if [ -f "$PROJECT_DIR/packages/settings-kit/package.json" ]; then
  echo "Building @marcarr/settings-kit"
  (cd "$PROJECT_DIR/packages/settings-kit" && npm ci --no-audit --no-fund && npm run build)
  # Drop the kit's own React so Vite resolves the app's copy, but keep the
  # rest of node_modules: the app's prebuild runs `npm run build` in the kit
  # again and needs tsc and the React types. resolve.dedupe in
  # ui/vite.config.ts is the other half of this.
  rm -rf     "$PROJECT_DIR/packages/settings-kit/node_modules/react"     "$PROJECT_DIR/packages/settings-kit/node_modules/react-dom"
fi

pkg_dir=$UI
if [ -n "${UI_PACKAGE_DIR:-}" ]; then
  case "$UI_PACKAGE_DIR" in
    /*) pkg_dir=$UI_PACKAGE_DIR ;;
    *)
      if [ -d "$UI_PACKAGE_DIR" ]; then
        pkg_dir=$(CDPATH= cd -- "$UI_PACKAGE_DIR" && pwd)
      else
        pkg_dir=$(joinp "$PROJECT_DIR" "$UI_PACKAGE_DIR")
      fi
      ;;
  esac
  test -d "$pkg_dir" || { echo "UI_PACKAGE_DIR $pkg_dir does not exist" >&2; exit 1; }
fi

if [ -n "${UI_BUILD_COMMAND:-}" ]; then
  echo "Building the web UI with a custom command in $pkg_dir"
  export UI_DIST="$UI/dist"
  (cd "$pkg_dir" && bash -euo pipefail -c "$UI_BUILD_COMMAND")
  test -f "$UI/dist/index.html" || { echo "UI_BUILD_COMMAND did not produce $UI/dist/index.html" >&2; exit 1; }
elif [ "$pkg_dir" != "$UI" ] && [ -f "$pkg_dir/package.json" ]; then
  echo "Building the web UI from $pkg_dir/package.json"
  (cd "$pkg_dir" && npm ci --no-audit --no-fund && npm run build)
  test -f "$UI/dist/index.html"
elif [ -f "$UI/package.json" ]; then
  echo "Building the web UI in $UI"
  (cd "$UI" && npm ci --no-audit --no-fund && npm run build)
  test -f "$UI/dist/index.html"
elif [ -f "$UI/dist/index.html" ]; then
  echo "Using prebuilt UI at $UI/dist"
elif [ -f "$UI/index.html" ]; then
  echo "Using static UI at $UI (no package.json)"
  mkdir -p "$UI/dist"
  # Copy the static tree into dist/, excluding dist itself.
  for f in "$UI"/*; do
    [ "$(basename "$f")" = "dist" ] && continue
    cp -R "$f" "$UI/dist/"
  done
  test -f "$UI/dist/index.html"
else
  echo "No package.json or index.html in $UI" >&2
  exit 1
fi

# Catch a doubled React in the Vite bundle (the v0.3.4 /settings crash).
# Static UIs with no React are skipped by the checker.
if [ -d "$UI/dist" ]; then
  python3 "$SCRIPT_DIR/check-single-react.py" "$UI/dist"
fi
