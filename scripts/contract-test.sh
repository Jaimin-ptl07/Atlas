#!/usr/bin/env bash
# Run the SDK contract tests and the example against a real server and worker.
# Needs a migrated database in ATLAS_DATABASE_URL (or server/.env). It creates a
# new tenant there. Usage: scripts/contract-test.sh
set -euo pipefail
cd "$(dirname "$0")/.."

port=${PORT:-18080}
endpoint=http://localhost:$port
logs=$(mktemp -d)
loop=()
case "$(uname -s)" in MINGW* | MSYS*) loop=(--loop asyncio:SelectorEventLoop) ;; esac

cd server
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
tenant=$(admin create-tenant contract)
project=$(admin create-project "$tenant" sdk)
admin create-agent "$project" refund-bot >/dev/null
admin set-policy "$project" payments.refund ../examples/policies/refund.json
key=$(admin create-key "$project" contract)
email=operator-$project@example.test
read -r user password <<<"$(admin create-user "$tenant" "$email")"
admin set-role "$project" "$user" operator >/dev/null

cd ../packages/python-sdk
ATLAS_TEST_ENDPOINT=$endpoint ATLAS_TEST_API_KEY=$key \
  ATLAS_TEST_OPERATOR_EMAIL=$email ATLAS_TEST_OPERATOR_PASSWORD=$password \
  uv run --locked pytest tests/test_contract.py -rs | tee "$logs/contract.log"
if grep -q '^SKIPPED' "$logs/contract.log"; then
  echo "Contract tests were skipped" >&2
  exit 1
fi
cd ../..
for _ in 1 2; do # the second run must not repeat the refund
  ATLAS_ENDPOINT=$endpoint ATLAS_API_KEY=$key uv run --quiet examples/run_action.py
done
