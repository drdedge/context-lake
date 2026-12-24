#!/usr/bin/env bash
# Start a built image the way runbook 07 deploys it and check that it works. Uses the invented example organisation.
# Usage: docker build --tag ecl:check . && scripts/check_image.sh ecl:check
set -euo pipefail

IMAGE="${1:?usage: scripts/check_image.sh IMAGE}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NAME="ecl-check-$$"
SLUG="example/ecl"

cleanup() {
  docker rm --force "$NAME" >/dev/null 2>&1 || true
  docker volume rm "$NAME" >/dev/null 2>&1 || true
}
trap cleanup EXIT

fail() {
  echo "FAIL: $1" >&2
  docker logs "$NAME" 2>&1 | tail -40 >&2 || true
  exit 1
}

# Unsafe settings must stop the app from starting.
if out="$(timeout 60 docker run --rm --env AUTH_MODE=mock "$IMAGE" 2>&1)"; then
  fail "the image started with mock sign-in in production"
fi
grep -q "Configuration error: AUTH_MODE=mock" <<<"$out" || fail "wrong error for mock sign-in: $out"
echo "ok: refuses mock sign-in in production"

# Mistakes an operator can make must be named in one line, not in a page of code.
refused() { # refused WORDS SETTING...: the image must stop and say these words on one line
  local says="$1" out; shift
  if out="$(timeout 60 docker run --rm --env ECL_PORTAL_APP="$SLUG" --env ECL_PORTAL_HEADER_PREFIX=X-Portal- --env ECL_BASE_PATH=/ecl --env ECL_ORG_CONFIG=/app/org.yaml \
    --volume "$ROOT/config/org.example.yaml:/app/org.yaml:ro" "$@" "$IMAGE" 2>&1)"; then
    fail "the image started although: $says"
  fi
  [ "$(wc -l <<<"$out")" -eq 1 ] && grep -q "^Configuration error: .*$says" <<<"$out" || fail "expected one line saying '$says', got: $out"
}
refused "ECL_PORTAL_HEADER_PREFIX is required" --env ECL_PORTAL_HEADER_PREFIX=
refused "built for /ecl" --env ECL_BASE_PATH=/wiki
refused "No such file" --env ECL_ORG_CONFIG=/app/missing.yaml
refused "not writable by uid 10001" --tmpfs /app/data:mode=755
echo "ok: names a wrong path, a missing organisation file and a folder it cannot write"

start() { # start ORGANISATION_FILE: a new container with an empty volume
  docker run --detach --name "$NAME" --publish 127.0.0.1::8000 \
    --volume "$NAME:/app/data" \
    --volume "$1:/app/org.yaml:ro" \
    --env ECL_PORTAL_APP="$SLUG" --env ECL_PORTAL_HEADER_PREFIX=X-Portal- --env ECL_BASE_PATH=/ecl --env ECL_ORG_CONFIG=/app/org.yaml \
    "$IMAGE" >/dev/null
  wait_healthy
}

# Start-up is ready when the image's own health check passes.
wait_healthy() {
  local health
  for _ in $(seq 90); do
    health="$(docker inspect --format '{{.State.Status}} {{.State.Health.Status}}' "$NAME")"
    case "$health" in
      "running healthy") break ;;
      running*) sleep 1 ;;
      *) fail "the container stopped" ;;
    esac
  done
  [ "$health" = "running healthy" ] || fail "not healthy after 90 seconds: $health"
  echo "ok: healthy"
  BASE="http://$(docker port "$NAME" 8000/tcp | head -n 1)/ecl"
}

start "$ROOT/config/org.example.yaml"
ME=(--header "X-Portal-Email: sam.rivera@meridian.example" --header "X-Portal-App: $SLUG")

expect() { # expect STATUS WHAT [curl arguments]
  local want="$1" what="$2" got
  shift 2
  got="$(curl --silent --output /dev/null --write-out '%{http_code}' "$@")"
  [ "$got" = "$want" ] || fail "$what: expected $want, got $got"
  echo "ok: $what ($got)"
}

expect 200 "the web app is served" "$BASE/"
expect 200 "a signed-in member gets in" "${ME[@]}" "$BASE/api/v1/me"
expect 401 "nobody gets in without signing in" "$BASE/api/v1/me"
expect 403 "someone not in the organisation file is refused" \
  --header "X-Portal-Email: stranger@elsewhere.example" --header "X-Portal-App: $SLUG" "$BASE/api/v1/me"
expect 401 "assistants need a token" --request POST "$BASE/mcp/"
expect 401 "hosted agents need a key" "${ME[@]}" --request POST "$BASE/agent-mcp"
expect 200 "search runs (ripgrep is installed)" "${ME[@]}" "$BASE/api/v1/search?q=credit"

trees="$(curl --silent "${ME[@]}" "$BASE/api/v1/hierarchies")"
grep -q '"from_file":true' <<<"$trees" || fail "the hierarchies in the organisation file were not loaded: $trees"
docker exec "$NAME" python -m context_api.hierarchies check /app/org.yaml --lake >/dev/null || fail "the hierarchy check failed"
echo "ok: the firm's hierarchies are loaded"

[ "$(docker exec "$NAME" id -u)" != 0 ] || fail "the app runs as root"
echo "ok: does not run as root"
docker exec "$NAME" scripts/backup.sh >/dev/null || fail "the backup script failed"
echo "ok: the backup script works"
python3 "$ROOT/scripts/check_new_firm.py" "$BASE" "$SLUG" --baseline || fail "the baseline did not work"

echo "Another firm, with its own organisation file and an empty lake"
cleanup
start "$ROOT/fixtures/new_firm/org.yaml"
python3 "$ROOT/scripts/check_new_firm.py" "$BASE" "$SLUG" || fail "the first day of a new firm did not work"
docker restart "$NAME" >/dev/null
wait_healthy
python3 "$ROOT/scripts/check_new_firm.py" "$BASE" "$SLUG" --after-restart || fail "something was lost in a restart"
