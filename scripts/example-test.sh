#!/usr/bin/env bash
# The reference application's scenarios. Usage: scripts/with-atlas.sh scripts/example-test.sh
set -euo pipefail
cd "$(dirname "$0")/../examples/customer-support-agent"
uv run --locked pytest "$@"
