#!/usr/bin/env bash
# Install Atlas as docs/operations/deployment.md says, then back up, lose, and restore it.
# Creates and removes the Compose project "atlas-deployment-test". Needs Google Chrome.
set -euo pipefail
cd "$(dirname "$0")/.."
export COMPOSE_PROJECT_NAME=atlas-deployment-test COMPOSE_PATH_SEPARATOR=:
export COMPOSE_FILE=${COMPOSE_FILE:-compose.prod.yaml:compose.prod.db.yaml}
export ATLAS_DOMAIN=localhost HTTP_PORT=${HTTP_PORT:-18880} HTTPS_PORT=${HTTPS_PORT:-18443}
api=https://localhost:$HTTPS_PORT/api/v1
backup=$(mktemp -d)/atlas.dump

step() { echo "== $*"; }
fail() { echo "FAILED: $*" >&2; exit 1; }
[ ! -e secrets ] || fail "secrets/ exists; this test makes its own"
finish() {
  status=$?
  [ "$status" -eq 0 ] || docker compose logs --tail 40
  docker compose down --volumes --timeout 5 >/dev/null 2>&1
  rm -rf secrets "$(dirname "$backup")"
}
trap finish EXIT
admin() { docker compose exec -T server python -m app.admin "$@" | tr -d '\r'; }
# The certificate comes from Caddy's own authority on localhost.
call() { curl --silent --show-error --insecure --header "Authorization: Bearer $key" "$@"; }
wait_for_https() { # a new certificate takes a moment
  curl --silent --insecure --retry 30 --retry-delay 1 --retry-all-errors --output /dev/null "$api/me"
}
status() { call --output /dev/null --write-out '%{http_code}' "$@"; }
expect() { [ "$2" = "$1" ] || fail "$3: expected $1, got $2"; }

step "Install"
scripts/create-secrets.sh
docker compose up --build --detach --wait proxy worker
wait_for_https

step "Containers are not root, and cannot write to their files"
expect 10001 "$(docker compose exec -T server id -u)" "server user"
expect 10001 "$(docker compose exec -T worker id -u)" "worker user"
expect 1000 "$(docker compose exec -T console id -u)" "console user"
! docker compose exec -T server touch /app/x 2>/dev/null || fail "the server can change itself"

step "Operate"
tenant=$(admin create-tenant acme)
project=$(admin create-project "$tenant" support)
admin create-agent "$project" refund-bot >/dev/null
read -r user password <<<"$(admin create-user "$tenant" sam@acme.example)"
admin set-role "$project" "$user" operator >/dev/null
key=$(admin create-key "$project" agent)
register() {
  call --header 'Content-Type: application/json' "$@" "$api/actions" --data \
    '{"name":"payments.refund","operation_key":"k1","agent":"refund-bot","resource":{"type":"invoice","id":"1"},"input":{}}'
}
register | grep '"DENIED"' >/dev/null || fail "no policy must mean denied"
expect 404 "$(status "https://localhost:$HTTPS_PORT/metrics")" "public metrics"
inside() { docker compose exec -T console wget -q -O - "http://server:8000$1" 2>&1 || true; }
inside /metrics | grep atlas_open_actions >/dev/null || fail "metrics inside the network"
inside /jobs/1 | grep 404 >/dev/null || fail "the document endpoints, which need no sign-in, are on"
docker compose logs --no-log-prefix server | grep '"route": "/api/v1/actions"' |
  node -e 'JSON.parse(require("fs").readFileSync(0, "utf8").split("\n")[0])' || fail "logs are not JSON"
! docker compose logs | grep -F "${key##*_}" >/dev/null || fail "a credential was logged"

step "Sign in through the proxy and change the password"
(cd client && ATLAS_URL="https://localhost:$HTTPS_PORT" ATLAS_PASSWORD=$password \
  npx playwright test --config playwright.deployment.config.ts)

step "Stop politely"
docker compose stop worker
docker compose logs worker | grep "Worker stopped" >/dev/null || fail "the worker was cut off"

step "Back up, lose everything, restore"
scripts/backup.sh "$backup"
docker compose down --volumes
docker compose up --detach --wait postgres
scripts/restore.sh "$backup" --replace-everything
docker compose up --detach --wait proxy worker
wait_for_https
register | grep '"DENIED"' >/dev/null || fail "the restored action or key is missing"
expect 200 "$(register --output /dev/null --write-out '%{http_code}')" "repeat after restore"

step "Upgrading again changes nothing"
docker compose run --rm migrate >/dev/null
docker compose run --rm migrate alembic check >/dev/null || fail "models and migrations differ"
echo "Everything worked."
