#!/usr/bin/env bash
# Run a command against a real server and worker with a new project.
# Needs a migrated database in ATLAS_DATABASE_URL (or server/.env); it creates a
# new tenant there. The command finds everything in the ATLAS_TEST_* variables.
# Usage: scripts/with-atlas.sh <command> [arguments]
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)

port=${PORT:-18080}
endpoint=http://localhost:$port
logs=$(mktemp -d)
loop=()
case "$(uname -s)" in MINGW* | MSYS*) loop=(--loop asyncio:SelectorEventLoop) ;; esac

cd "$root/server"
uv sync --locked --quiet
python=.venv/bin/python
[ -x "$python" ] || python=.venv/Scripts/python.exe
export ATLAS_ATTEMPT_LEASE_SECONDS=3 ATLAS_LEASE_SWEEP_SECONDS=0.5

"$python" -m uvicorn app.main:app --port "$port" "${loop[@]}" >"$logs/server.log" 2>&1 &
server=$!
"$python" -m app.workers >"$logs/worker.log" 2>&1 &
worker=$!
finish() {
  status=$?
  kill "$server" "$worker" 2>/dev/null || true
  wait "$server" "$worker" 2>/dev/null || true
  if [ "$status" -ne 0 ]; then tail -n 40 "$logs"/*.log; fi
}
trap finish EXIT
curl --fail --silent --show-error --retry 30 --retry-delay 1 --retry-all-errors "$endpoint/ready" >/dev/null

# Windows programs end lines with a carriage return.
admin() { "$python" -m app.admin "$@" | tr -d '\r'; }
person() { # prints the generated password
  local id password
  read -r id password <<<"$(admin create-user "$tenant" "$1")"
  admin set-role "$project" "$id" "$2" >/dev/null
  echo "$password"
}
tenant=$(admin create-tenant test)
project=$(admin create-project "$tenant" test)
admin create-agent "$project" refund-bot >/dev/null
admin create-agent "$project" extraction-agent >/dev/null
admin set-policy "$project" payments.refund ../examples/policies/refund.json
admin set-policy "$project" financial_field.update ../examples/financial-correction/policy.json

export ATLAS_TEST_ENDPOINT=$endpoint
export ATLAS_TEST_API_KEY; ATLAS_TEST_API_KEY=$(admin create-key "$project" test)
export ATLAS_TEST_OPERATOR_EMAIL=operator-$project@example.test
export ATLAS_TEST_OPERATOR_PASSWORD; ATLAS_TEST_OPERATOR_PASSWORD=$(person "$ATLAS_TEST_OPERATOR_EMAIL" operator)
export ATLAS_TEST_DEVELOPER_EMAIL=developer-$project@example.test
export ATLAS_TEST_DEVELOPER_PASSWORD; ATLAS_TEST_DEVELOPER_PASSWORD=$(person "$ATLAS_TEST_DEVELOPER_EMAIL" developer)

cd "$root"
"$@"
