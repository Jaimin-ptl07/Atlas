#!/usr/bin/env bash
# The console in a real browser. Needs Google Chrome and a built client
# (npm ci && npm run build). Usage: scripts/with-atlas.sh scripts/console-test.sh
set -euo pipefail
cd "$(dirname "$0")/../client"
npx playwright test "$@"
