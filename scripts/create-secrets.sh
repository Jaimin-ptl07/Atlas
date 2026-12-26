#!/usr/bin/env bash
# Create the passwords of an installation with the bundled PostgreSQL, once.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -e secrets/postgres_password ]; then
  echo "secrets/ exists already, so nothing was changed." >&2
  exit 1
fi
mkdir -p secrets
chmod 700 secrets
password=$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')
printf %s "$password" >secrets/postgres_password
printf %s "postgresql+psycopg_async://atlas:$password@postgres:5432/atlas" >secrets/atlas_database_url
# Readable inside the containers, which run as other users. The directory is closed.
chmod 644 secrets/*
echo "Created secrets/. Keep a copy somewhere safe."
