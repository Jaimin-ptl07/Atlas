# Running Atlas in production

One machine with Docker Compose 2.20 or later. `scripts/deployment-test.sh` follows these
steps in CI, including losing the database and restoring it.

## What runs

| Service | Purpose | If it stops |
|---|---|---|
| `proxy` | TLS (Caddy), the only one with public ports | Nobody reaches Atlas |
| `server` | The API | Agents cannot start protected actions. Running ones finish, and the SDK reports late |
| `worker` | Notices dead agents, sends webhooks | Actions of dead agents stay `EXECUTING` |
| `console` | The web console | Nobody can approve |
| `migrate` | Upgrades the database, then ends | The others do not start |
| `postgres` | The database, if you use the bundled one | The API answers 503 |

## Install

1. Point a DNS name at the machine, and open ports 80 and 443.
2. Get the code at a release, and choose the name:

   ```bash
   git clone https://github.com/Jaimin-ptl07/Atlas.git && cd Atlas
   echo "ATLAS_DOMAIN=atlas.example.com" >> .env
   echo "COMPOSE_FILE=compose.prod.yaml:compose.prod.db.yaml" >> .env
   ```

3. Create the passwords and start:

   ```bash
   scripts/create-secrets.sh
   docker compose up --build --detach --wait proxy worker
   ```

4. Create a project, a key for your application, and a person, as in
   [server/README.md](../../server/README.md#first-api-key). Put
   `docker compose exec server` before each command, without `uv run`:

   ```bash
   docker compose exec server python -m app.admin create-tenant acme
   ```

   The person should choose a new password under their email address in the console.

**Your own PostgreSQL** (17 or later): leave out `compose.prod.db.yaml`, skip the script, and
write `postgresql+psycopg_async://user:password@host/database?sslmode=verify-full&sslrootcert=system`
to `secrets/atlas_database_url` yourself. The user must own the database. Back it up with
your provider's tools.

**Your own TLS proxy**: run `server` and `console` without `proxy`. Forward only `/api/*` to
the server, everything else to the console, and pass the `Host` header on. The console signs
people in only over HTTPS.

## Secrets

`secrets/` holds the database password. It is not in Git. Each file is readable inside the
containers that need it, so the directory itself is closed to other users of the machine.

| Secret | To replace it |
|---|---|
| Database password | `ALTER USER atlas PASSWORD '…'`, change both files, `docker compose up -d --force-recreate` |
| API key | `create-key`, give it to the application, then `revoke-key` |
| A person's password | They change it in the console, or `reset-password` |
| Webhook signing secret | `create-webhook` for the same URL, accept both, then `disable-webhook` |

To remove someone, use `disable-user`; it also ends their sessions.

## Upgrade

```bash
scripts/backup.sh
git fetch --tags && git checkout <release>
docker compose build
docker compose up --detach --wait proxy worker
```

`migrate` upgrades the database before the new version starts. The API is away for some
seconds; the SDK repeats its calls, and claims stay valid. To go back, restore the backup with
the old release: migrations are not meant to be reversed in production.

## Backup

`scripts/backup.sh` writes a dump to `backups/` while Atlas runs. Schedule it, copy the files
to another machine, and encrypt them: they hold action input.

## Restore

**A restored database has forgotten everything since the backup, including refunds that were
paid.** An agent that asks for one again looks new to Atlas, and would be allowed to repeat it.
The provider would not notice either, because a new action gets a new idempotency key.

1. Stop every agent that uses Atlas.
2. `scripts/restore.sh <file> --replace-everything`. It replaces the database only after the
   whole backup was read successfully.
3. `docker compose up --detach --wait proxy worker`
4. Compare your providers' records since the time of the backup with Atlas. For each operation
   that Atlas has forgotten, make sure that no agent asks for it again.
5. Start the agents.

If you cannot accept step 4, a daily dump is not enough: use PostgreSQL with point-in-time
recovery or a synchronous replica, which most managed services offer.

## Watch

- `http://server:8000/metrics` for Prometheus, inside the network only. It has request times
  and the age of everything that is waiting, for the whole installation.
- [`deploy/alerts.yaml`](../../deploy/alerts.yaml) has alerting rules. The most important ones
  are a stopped worker and outcomes that nobody looks up.
- Logs are one JSON object per line on standard output. `request_id` is the one that SDK errors
  show, and `trace_id` belongs to the caller's OpenTelemetry trace. Atlas sends no traces of
  its own. Input, credentials, and query strings are not logged.

## Settings

Environment variables of `server` and `worker`. Any of them can also be a file in
`/run/secrets` with the name in lower case.

| Variable | Default | Meaning |
|---|---|---|
| `ATLAS_DATABASE_URL` | none | Required |
| `ATLAS_ATTEMPT_LEASE_SECONDS` | 60 | How long an agent may be silent before its outcome is unknown |
| `ATLAS_LOOKUP_LEASE_SECONDS` | 60 | How long an application has for one lookup |
| `ATLAS_MAX_LOOKUPS` | 8 | Lookups before a person has to decide |
| `ATLAS_REQUESTS_PER_SECOND` | 200 | For each API key or session, in each API process |
| `ATLAS_MAX_REQUEST_BYTES` | 1048576 | Largest request |
| `ATLAS_POOL_SIZE`, `ATLAS_MAX_OVERFLOW` | 5, 10 | Database connections of each process |
| `ATLAS_METRICS_ENABLED` | false | Serves `/metrics`. On in `compose.prod.yaml` |
| `ATLAS_LOG_FORMAT` | json in the image | Or `text` |
| `ATLAS_DOCUMENTS_ENABLED` | false in production | The frozen document endpoints. They need no sign-in, so leave them off |

For more load, first give PostgreSQL a disk with fast flushes, then run more `server`
containers. See [reliability and performance](reliability.md#performance).
