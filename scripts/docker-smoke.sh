#!/usr/bin/env bash
# Start a Marcarr image and check that it serves the API and the UI.
#   scripts/docker-smoke.sh marcarr:ci
set -euo pipefail
image="${1:?usage: docker-smoke.sh <image>}"
name="marcarr-smoke-$$"
cfg="$(mktemp -d)"
chmod 777 "$cfg"   # the container runs as uid 1000, whatever the runner's user is
cleanup() { docker logs "$name" 2>&1 | tail -n 20 || true; docker rm -f "$name" >/dev/null 2>&1 || true; rm -rf "$cfg" 2>/dev/null || true; }
trap cleanup EXIT

docker run -d --name "$name" -p 127.0.0.1::7470 -v "$cfg:/config" "$image" >/dev/null
port="$(docker port "$name" 7470/tcp | head -n1 | sed 's/.*://')"

for _ in $(seq 1 60); do
  if curl -fsS "http://127.0.0.1:$port/api/v1/health" >/tmp/marcarr-status.json 2>/dev/null; then break; fi
  sleep 1
done
grep -q '"version"' /tmp/marcarr-status.json || { echo "the API did not come up" >&2; exit 1; }
curl -fsS "http://127.0.0.1:$port/" | grep -qi "<div id=\"root\"" || { echo "the web UI is not served" >&2; exit 1; }
# Not this machine (the container sees the Docker bridge) and no admin key yet: the API
# must refuse, and the log must say how to finish setup.
code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$port/api/v1/status")"
[ "$code" = "401" ] || { echo "the API answered $code without a key, not 401" >&2; exit 1; }
# The listen line (and the setup code) can land in docker logs a moment after
# /health already answers.
ok_log=0
for _ in $(seq 1 20); do
  if docker logs "$name" 2>&1 | grep -q "setup code"; then ok_log=1; break; fi
  sleep 0.5
done
[ "$ok_log" = 1 ] || { echo "no setup code in the log" >&2; exit 1; }
# The admin key from the CLI opens it.
key="$(docker exec "$name" marcarr --config /config/config.yaml admin-key 2>/dev/null | head -n1)"
curl -fsS -H "X-Api-Key: $key" "http://127.0.0.1:$port/api/v1/status" | grep -q '"version"' \
  || { echo "the admin key from 'marcarr admin-key' did not open the API" >&2; exit 1; }
docker exec "$name" ffmpeg -version >/dev/null
docker exec "$name" ffprobe -version >/dev/null
test -f "$cfg/config.yaml" || { echo "config.yaml was not created in /config" >&2; exit 1; }
echo "ok: $(cat /tmp/marcarr-status.json)"
