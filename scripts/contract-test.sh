#!/usr/bin/env bash
# The SDK contract tests and the example. Usage: scripts/with-atlas.sh scripts/contract-test.sh
set -euo pipefail
cd "$(dirname "$0")/.."

log=$(mktemp)
(cd packages/python-sdk && uv run --locked pytest tests/test_contract.py -rs) | tee "$log"
if grep -q '^SKIPPED' "$log"; then
  echo "Contract tests were skipped" >&2
  exit 1
fi
for _ in 1 2; do # the second run must not repeat the refund
  ATLAS_ENDPOINT=$ATLAS_TEST_ENDPOINT ATLAS_API_KEY=$ATLAS_TEST_API_KEY \
    uv run --quiet examples/run_action.py
done
