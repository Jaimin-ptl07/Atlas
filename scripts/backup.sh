#!/usr/bin/env bash
# Save the bundled database to a file. Atlas keeps running.
# Usage: scripts/backup.sh [file]
set -euo pipefail
cd "$(dirname "$0")/.."
export COMPOSE_PATH_SEPARATOR=: COMPOSE_FILE=${COMPOSE_FILE:-compose.prod.yaml:compose.prod.db.yaml}
file=${1:-backups/atlas-$(date -u +%Y%m%dT%H%M%SZ).dump}
[ ! -e "$file" ] || { echo "$file exists already" >&2; exit 1; }
mkdir -p "$(dirname "$file")"
umask 077 # it holds action input
trap 'rm -f "$file.partial"' EXIT
docker compose exec -T postgres pg_dump -U atlas --format=custom atlas >"$file.partial"
# A dump that was cut short has no readable table of contents.
docker compose exec -T postgres pg_restore --list <"$file.partial" >/dev/null
mv "$file.partial" "$file"
echo "Saved $file"
