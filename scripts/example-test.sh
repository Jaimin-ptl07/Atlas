#!/usr/bin/env bash
# The scenarios of every example. Usage: scripts/with-atlas.sh scripts/example-test.sh
set -euo pipefail
cd "$(dirname "$0")/../examples"
for example in customer-support-agent financial-correction; do
  (cd "$example" && uv run --locked pytest "$@")
done
