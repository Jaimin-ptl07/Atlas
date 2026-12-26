#!/usr/bin/env bash
# Replace the bundled database with a backup. Read "Restore" in
# docs/operations/deployment.md first: agents must be stopped.
# Usage: scripts/restore.sh <file> --replace-everything
set -euo pipefail
cd "$(dirname "$0")/.."
export COMPOSE_PATH_SEPARATOR=: COMPOSE_FILE=${COMPOSE_FILE:-compose.prod.yaml:compose.prod.db.yaml}
file=${1:?which file?}
if [ "${2:-}" != "--replace-everything" ]; then
  echo "This deletes the current database. Add --replace-everything to do it." >&2
  exit 1
fi
[ -s "$file" ] || { echo "$file is missing or empty" >&2; exit 1; }
docker compose stop proxy server worker
docker compose up --detach --wait postgres
docker compose exec -T postgres pg_restore --list <"$file" >/dev/null
# Restored next to the current database, which is replaced only if all went well.
sql() { docker compose exec -T postgres psql -U atlas -d postgres -v ON_ERROR_STOP=1 -qc "$1"; }
sql 'DROP DATABASE IF EXISTS atlas_restored'
sql 'CREATE DATABASE atlas_restored'
docker compose exec -T postgres pg_restore -U atlas -d atlas_restored --exit-on-error --no-owner <"$file"
sql 'DROP DATABASE IF EXISTS atlas WITH (FORCE)'
sql 'ALTER DATABASE atlas_restored RENAME TO atlas'
echo "Restored. The proxy, server, and worker are stopped. Start them with docker compose up."
