#!/usr/bin/env bash
# Build the web UI. If this repo vendors packages/settings-kit (Marcarr does),
# build that first so the file: dependency resolves. FansCut and Doblarr install
# the kit as a normal package and can skip that step.
set -euo pipefail
ROOT=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
UI=${1:-"$ROOT/ui"}
if [ -f "$ROOT/packages/settings-kit/package.json" ]; then
  echo "Building @marcarr/settings-kit"
  (cd "$ROOT/packages/settings-kit" && npm ci --no-audit --no-fund && npm run build)
fi
echo "Building the web UI in $UI"
(cd "$UI" && npm ci --no-audit --no-fund && npm run build)
test -f "$UI/dist/index.html"
