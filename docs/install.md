# Installation and setup

[한국어](install.ko.md) | [日本語](install.ja.md)

Taskline consists of a React frontend, FastAPI server, and PostgreSQL. Run the commands below from the repository root unless otherwise noted. See the [user guide](user-guide.md) for features and workflows.

To get the source for a first installation:

```sh
git clone https://github.com/Shuhimer/taskline.git
cd taskline
```

## Run with Docker Compose

Install Docker and Docker Compose. To customize settings, copy the example file and edit `.env`:

```sh
cp .env.example .env
docker compose up --build -d
```

Without `.env`, Compose uses its defaults. The API and web start in order after the database is ready. Open [http://localhost:8080](http://localhost:8080). On startup, the API creates or updates the database schema.

For external agents, deploy the web app at the root of a domain they can reach and forward `/api/` requests to the API on that same domain. The default Compose Nginx configuration handles this path. The connection guide uses the address in the browser.

### Configuration

| Variable | Default | Description |
| --- | --- | --- |
| `POSTGRES_PASSWORD` | `taskline_dev` | Compose PostgreSQL password |
| `TASKLINE_AUTO_MIGRATE` | `true` (local), `false` (external) | Apply schema at API startup when `true` |
| `TASKLINE_ENV_FILE` | `.env` | Optional API environment file path |
| `BIND_ADDRESS` | `127.0.0.1` | Host address on which the web service listens |
| `PORT` | `8080` | Web service host port |
| `SIGNUP_CODE` | empty | Team code required for registration when set |
| `COOKIE_SECURE` | `false` | When `true`, send session cookies only over HTTPS |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | OpenAI-compatible API root |
| `OPENAI_MODEL` | empty | Model ID; an empty value disables AI features |
| `OPENAI_API_KEY` | empty | Provider API key; may be empty for servers that do not require one |

For a shared server, configure HTTPS, a strong `POSTGRES_PASSWORD`, `SIGNUP_CODE`, and `COOKIE_SECURE=true`. Change `BIND_ADDRESS` as needed for remote access. The AI model must support Chat Completions function calling; questions and retrieved work data are sent to the configured provider. After changing settings, run `docker compose up -d` to recreate containers. Changing `.env` alone does not change the password in an existing database volume; change the database account password separately as well.

## Run locally without containers

The reference environment is PostgreSQL 16, Python 3.12, and Node.js 22; these commands use Bash. Create a role and database once with PostgreSQL administrator privileges. Enter a password at the prompt.

```sh
createuser --pwprompt taskline
createdb --owner=taskline taskline
```

Start the API in one terminal. Pass database credentials and optional settings as environment variables to the API process.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
export PGHOST=127.0.0.1 PGPORT=5432 PGDATABASE=taskline PGUSER=taskline
read -rsp "PostgreSQL password: " PGPASSWORD
export PGPASSWORD
printf '\n'
.venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 18081
```

Start the frontend in another terminal. `API_TARGET` is the API address to which Vite proxies `/api` requests.

```sh
cd frontend
npm ci
API_TARGET=http://127.0.0.1:18081 npm run dev -- --host 127.0.0.1 --port 5173
```

Open [http://127.0.0.1:5173](http://127.0.0.1:5173). If that port is in use, use the address printed by Vite. You can also set `SIGNUP_CODE`, `COOKIE_SECURE`, `OPENAI_BASE_URL`, `OPENAI_MODEL`, and `OPENAI_API_KEY` in the local API environment. Use `COOKIE_SECURE=true` with HTTPS.

## Set the first administrator

Register an account in the web app first, then have the operator designate its trusted email address:

```sh
docker compose exec api python grant_admin.py admin@example.com
```

Without containers, run this from a terminal with the same PostgreSQL environment variables as the API:

```sh
.venv/bin/python backend/grant_admin.py admin@example.com
```

Replace the example email with the registered account. Refresh the page as that account to create projects and grant other accounts creation rights from **Global permissions** on the home page.

## Verify and stop

For Compose, check service status with `docker compose ps` and confirm that the [health check](http://localhost:8080/api/health) returns `{"status":"ok"}`. `GET /api/health/ready` additionally checks that the background loops (housekeeping, deadline reminders, external notification delivery, recurring tasks) have reported recently and answers 503 when one is overdue; use it for load balancer or orchestrator probes. When documents are enabled, the document worker (its own container) and project overview generation are also listed; if they stall they appear under `warnings` but do not cause a 503, because sign-in and tasks still work. System administrators see the same information under **System status** in the account menu. Every response carries an `X-Request-ID` header (a valid incoming one is reused), which `TASKLINE_JSON_LOGS` also writes. Inspect logs with `docker compose logs api`. Compose services restart automatically (`restart: unless-stopped`), and the document worker retries with increasing delays (up to one minute) when the database is briefly unavailable. The local development health check is [http://127.0.0.1:18081/api/health](http://127.0.0.1:18081/api/health). API documentation is available at `/api/docs` on either address.

After an API restart, local jobs with a stale heartbeat have 90 seconds to report. Housekeeping starts immediately. External attachments also require the document worker when documents are disabled. A missing worker triggers a warning without blocking the API. For scheduled checks, `python -m backend.document_search worker --once` exits with a nonzero code on an unexpected error such as a database outage.

In **System status**, check the queue counts separately from the worker’s last check-in. The table covers current document versions and the latest overview jobs in active projects with documents enabled. Storage-only formats do not count as failures. **Last success** reflects the most recent completed job in that set. Select **Refresh** after resolving an issue.

Run `docker compose down` to stop Compose services. PostgreSQL data and database-stored attachments remain in the named `taskline-data` volume for the next run. Filesystem documents and external attachments use the separate `taskline-documents` volume when configured. `docker compose down -v` deletes both named volumes and their data. Stop local development servers with Ctrl+C in each terminal; data remains in local PostgreSQL.

## External PostgreSQL deployment

Use `compose.external.yaml` as a standalone Compose file when PostgreSQL is managed separately; it starts only the API and web services. Provision a PostgreSQL database and a migration account with permission to create and alter objects in its schema. Provide a URI accessible from the API container through `DATABASE_URL` in a protected `.env` or the environment. Configure TLS and certificates appropriate to the database; for example, `sslmode=verify-full` requires a trusted CA in the API container. Do not commit credentials.

The external configuration defaults to `TASKLINE_AUTO_MIGRATE=false`. Before starting a new release, set `DATABASE_URL` to the migration account and run its migration once. Then change `DATABASE_URL` to the runtime account before the final command:

```sh
docker compose -f compose.external.yaml build api
docker compose -f compose.external.yaml run --rm --no-deps api python migrate.py
# Set DATABASE_URL to the runtime account before starting the services.
docker compose -f compose.external.yaml up --build -d
```

The migration command uses `DATABASE_URL` (or standard PostgreSQL `PG*` variables when run directly) and applies `backend/schema.sql` in a transaction under an advisory lock. It exits with an error if migration fails. Back up the database before upgrading and run the migration for each release before starting API instances. Grant the runtime account the required access to the migrated tables and sequences. The API still needs database access for its normal queries and history cleanup; disabling startup migration does not make the database read-only. External database storage and backups are managed outside Compose, and `down` does not remove them.

For a non-container installation, use the same database connection settings with `.venv/bin/python backend/migrate.py`, then set `TASKLINE_AUTO_MIGRATE=false` for the API process. Local Compose and direct API startup default to `true` to preserve automatic schema setup. Set `TASKLINE_AUTO_MIGRATE=true` only when startup-time schema changes are intended. The external Compose file defaults to `false`; if `.env` defines the variable, its value overrides that default.

Both Compose files load optional API environment variables from `.env`, or from the file named by `TASKLINE_ENV_FILE`. Compose interpolation values such as `DATABASE_URL`, `TASKLINE_AUTO_MIGRATE`, and port settings must still be supplied through the shell or Compose’s `.env`; `TASKLINE_ENV_FILE` alone does not provide interpolation values. Explicit Compose environment entries take precedence over the API environment file.

## Operations settings

| Variable | Purpose |
| --- | --- |
| `TASKLINE_DB_POOL_SIZE` | Maximum pooled PostgreSQL connections per API process (Compose default 10). Unset or 0 opens one connection per request. `TASKLINE_DB_POOL_TIMEOUT` waits (seconds, default 15) for a free connection. |
| `TASKLINE_DB_STATEMENT_TIMEOUT`, `TASKLINE_DB_LOCK_TIMEOUT` | Longest time in seconds that one database statement of a request may run (default 30) or wait for a lock (default 10). The request then fails with 503 and can be retried. `0` removes the limit. Background jobs, migrations and backups are not limited. |
| `TASKLINE_TRUST_PROXY` | When `true`, sign-in throttling uses the `X-Forwarded-For` address set by the bundled Nginx (Compose default). Leave it unset unless a trusted reverse proxy overwrites that header; behind another load balancer, make Nginx see the real client address first. |
| `TASKLINE_METRICS_TOKEN` | Enables `GET /api/metrics` (Prometheus text) for callers sending `Authorization: Bearer <token>`. Without a token the endpoint does not exist. It reports request counts and latency, pending AI replies, queued and failed document jobs, notification delivery backlog and failures, recurring rules with errors, and background job health. Alert on `taskline_job_ok == 0`. |
| `TASKLINE_JSON_LOGS` | `true` logs one JSON line per request (method, route template, status, milliseconds) on the `taskline.request` logger. |
| `TASKLINE_AUDIT_RETENTION_DAYS` | Days to keep the audit log (default 730, minimum 30). |
| `TASKLINE_NOTIFICATION_RETENTION_DAYS` | Days to keep in-app notifications (default 90, minimum 1). |

The API also keeps an audit log of permission, membership, ownership, project-archive and export events, and removes sign-in attempts after a day, notifications after 90 days, and audit entries after two years. The CI workflow runs `pip-audit` and `npm audit` as a non-blocking `audit` job.

## Optional project documents

Documents are disabled by default. To enable them, set `TASKLINE_DOCUMENTS_ENABLED=true` in the API environment file and start the opt-in worker with `docker compose --profile documents up --build -d`. For an external database use `docker compose -f compose.external.yaml --profile documents up --build -d` after applying migrations. The API and worker need the same database, storage settings, and credentials. The worker waits for the API health check; it processes document indexing jobs separately from web requests.

After enabling the service, a project owner or administrator must also enable documents in each project. On upgrade from the former default, projects with existing document or wiki data keep their prior setting. Empty projects start with documents off, including ones previously enabled while empty.

`TASKLINE_DOCUMENT_STORAGE` defaults to `s3`. Set `TASKLINE_DOCUMENT_BUCKET`, `TASKLINE_DOCUMENT_REGION`, and, for an S3-compatible server, `TASKLINE_DOCUMENT_ENDPOINT`; supply standard AWS credentials such as `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and, when required, `AWS_SESSION_TOKEN` in the protected API environment file or use an appropriate AWS credential provider. Provision the bucket and its access policy separately. For local or shared filesystem storage, set `TASKLINE_DOCUMENT_STORAGE=filesystem`; `TASKLINE_DOCUMENT_DIR` defaults to `/var/lib/taskline/documents`. Both Compose services mount the same named volume at that path. If overriding the path, set it in the shell or Compose `.env` as well as the API environment file so Compose mounts it there. The default image directory is writable by the app user; ensure an overridden path or pre-existing volume is writable too. Back up document objects and the database together. `docker compose down -v` deletes local named volumes, including filesystem document data.

**Task attachments in object storage.** By default attachments are stored in PostgreSQL. Set `TASKLINE_ATTACHMENTS_EXTERNAL=true` (with the storage settings above, even if documents stay disabled) to write new attachments as objects; existing rows keep working unchanged. Moving old ones is optional: `python -m backend.move_attachments [batch]` from the repository root. Replaced or deleted attachments are removed by the document worker (`python -m backend.document_search worker`), so keep it running. Back up the objects together with the database.

Taskline retains the latest three document versions, including the current version. On accepting a new version, Taskline removes obsolete version metadata, jobs and extracted passages, and queues the raw objects for worker deletion. The worker also reconciles existing libraries with more than three versions in batches. Links and citations to removed versions become unavailable. Document archive retention is a separate setting. Storage-provider versioning, lifecycle rules, object locks, replication, and backups may retain additional copies; configure and verify their retention and deletion separately. Backups may also restore versions that the running application has pruned.

In **Project settings → Features**, system administrators can allow the assistant to send accessible documents, published wiki pages and the published project overview to the configured model. Project administrators can control automatic overview suggestions. These settings default to `TASKLINE_DOCUMENT_MODEL_ENABLED` and `TASKLINE_WIKI_ENABLED`, respectively (both `false`). Each saved override takes precedence over its environment default for that project.

The document worker indexes uploads. By default, the API can also process overview suggestions from indexed text if the worker has not claimed a new job after 8 seconds. Set `TASKLINE_WIKI_API_FALLBACK=false` on the API to keep generation on dedicated workers only.

Embeddings and document access recommendations still require `TASKLINE_DOCUMENT_MODEL_ENABLED=true` on the server, even when a project overrides the default in either direction.

To allow external MCP access to documents, a system administrator enables it in **Home → Global permissions**. A project administrator then enables it in **Project settings → Features** for each participating project. Both switches default to off. Taskline saves them in PostgreSQL and applies changes on the next call without an API restart. After an upgrade, re-enable both switches if you previously enabled document tools through the environment. The old flag is ignored. In **Project settings → Features**, the external MCP checklist shows which storage, document, or permission setting is off. A system administrator can open the global switch directly from that checklist.

Check `tools/list` with the intended token. The [integration guide](integrations.md) covers 14 read tools and 9 changes requiring approval. MCP reads work without a chat model. Overview generation requires both project AI settings and a model.

Keyword search, revision comparison and link traversal use PostgreSQL without pgvector or a separate graph database. The default Compose database image does not include pgvector. Leave the embedding model unset for keyword search, or provision pgvector before enabling semantic search. The embedding provider receives both passages and search queries.

Optional semantic search uses `TASKLINE_DOCUMENT_EMBEDDINGS_MODEL` and `TASKLINE_DOCUMENT_EMBEDDINGS_DIMENSIONS` (required with a model, 1–16000); it uses `OPENAI_BASE_URL` and `OPENAI_API_KEY`. PostgreSQL must have pgvector installed and available. After migrating the application schema, initialize the vector schema and reindex using the deployment's database and model settings:

```sh
docker compose --profile documents run --rm --no-deps document-worker python document_semantic.py init
docker compose --profile documents run --rm --no-deps document-worker python document_semantic.py reindex
```

Indexing work is kept in the database and retried until it succeeds, so documents uploaded while the embedding provider is unavailable are added to semantic search once it is back. During an outage the worker pauses for 1 to 15 minutes between attempts; an affected document is retried at least hourly, and one the provider keeps refusing at least daily. **System status** shows waiting and failed documents, and with metrics enabled `taskline_semantic_jobs_failed` counts them. Run `reindex` after changing the model or dimensions, to retry everything right away, and once after upgrading from a version without automatic retries, because earlier failures were not recorded. It exits with an error while documents are still missing.

For external PostgreSQL add `-f compose.external.yaml` after `docker compose`. Use a database role with extension and schema privileges for initialization; provision the extension separately if your managed database requires it. Document content sent for embedding leaves the server for the configured provider.

Archived documents are retained for 30 days by default; `TASKLINE_DOCUMENT_RETENTION_DAYS` changes that period (minimum one day). The worker schedules and retries deletion of archived records and their objects after the retention period. Keep the worker running for cleanup; storage-provider versioning and backups have their own retention policies.

To generate wiki suggestions, enable documents on the server and in the project, turn on both project settings above, configure `OPENAI_MODEL` and run the document worker. Without Compose, run `python -m backend.document_search worker` from the repository root using the same virtual environment and configuration as the API.

Document levels are scoped to project access: Everyone, Developer (default), and Admin. Only administrators can set Everyone, and an author can only narrow the level. The document author who is still a project member or an effective project administrator can change the level. Everyone permits project guests to access the current version in public-intake projects and remains set when versions change; legacy explicit sharing of a Developer document is pinned to a single current file version. When project documents are enabled and the deployment has `TASKLINE_DOCUMENT_MODEL_ENABLED=true` and `OPENAI_MODEL` configured, the worker automatically recommends a level for indexed current versions, including existing documents; recommendations never change access. Publication of the AI-generated project overview is administrator-controlled and document-backed sources remain subject to the reader’s access.

Existing wiki drafts, suggestions, published pages, and revision history created before source-dependency tracking have unknown source permissions and are hidden, including from administrators. A project administrator can regenerate a suggestion from current accessible sources, review and apply it, then republish; new versions track all model inputs.

User-authored wiki pages are separate from the generated project overview. Project members can draft pages; authors and effective administrators can publish, while publication to all project-accessible users requires an administrator. Uploaded or document-derived wiki images use private project storage and are checked on every read. Back up their objects with the database; keeping a stable link does not bypass later access changes.

## Recurring tasks

Recurring rules run inside the API process: every minute it creates the tasks of rules that are due. With several API instances each rule is claimed by only one of them, so nothing is created twice. Time zones use the system time zone database (the `tzdata` package is in `backend/requirements.txt`). No extra worker or configuration is needed.

## Web server headers

The bundled nginx image compresses JSON/CSS/JS, caches `/assets/` for a year (files are content-hashed) and serves `index.html` with `no-cache`. It also sends `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy` and a Content-Security-Policy on the app page. It does not send `Strict-Transport-Security`: TLS terminates at your proxy or load balancer, so set HSTS there.

## External notifications (webhook and e-mail)

Notifications appear inside Taskline. Operators can also let users receive them by Slack-compatible webhook or e-mail. Both are off by default.

- `TASKLINE_NOTIFY_WEBHOOKS=true` lets users register a webhook address in **Notifications → Delivery settings**. Only public `https://` addresses are accepted; private, loopback and link-local addresses are refused, redirects are not followed, and the address is resolved once per delivery so it cannot be switched to an internal host. (`TASKLINE_WEBHOOK_ALLOW_PRIVATE=true` lifts this for local testing only.)
- `TASKLINE_SMTP_HOST` (with `TASKLINE_SMTP_PORT`, `TASKLINE_SMTP_SECURITY`, `TASKLINE_SMTP_USER`, `TASKLINE_SMTP_PASSWORD`, `TASKLINE_SMTP_FROM`) enables e-mail to the user's account address.
- `TASKLINE_PUBLIC_URL` is the address used for links in messages.

Messages contain only the task title and a link, never descriptions or comment text. Deliveries are queued in the database and retried after 1 minute, 5 minutes, 30 minutes and 2 hours before being given up. Webhook addresses are stored as plain text in the database because they act as secrets; the settings screen only shows the end of the address.

Compose keeps at most 50 MB of logs per container (5 files of 10 MB). To use another log driver, override `logging` in your own Compose override file.

## Backup and restore

`compose.yaml` starts a `backup` service that saves the database and locally stored documents every day at 18:00 UTC and keeps the newest 14 backups in `./backups`. Nothing needs to be turned on. A backup only counts after it was read back completely; unchanged documents are hard links and take no extra space.

**Backups on the same disk are lost with it.** Point `TASKLINE_BACKUP_DIR` to another disk or a mounted network share, or copy the directory off the machine regularly.

| Variable (shell or Compose `.env`) | Default | Purpose |
|---|---|---|
| `TASKLINE_BACKUP_DIR` | `./backups` | Host directory for the backups |
| `TASKLINE_BACKUP_TIME` | `18:00` | Daily start time in UTC |
| `TASKLINE_BACKUP_KEEP` | `14` | Number of backups to keep |
| `TASKLINE_BACKUP_ENABLED` | `true` (external: `false`) | `false` turns the schedule off |

A failed backup is retried every 15 minutes and never removes earlier ones. **System status** shows the last successful backup and marks it late after 36 hours; with metrics enabled, alert on `taskline_job_ok{job="backup"} == 0`.

```sh
scripts/backup                              # back up now, for example before an upgrade
scripts/restore                             # list the backups
scripts/restore taskline-20260101-180000Z
```

Version 2 stores counts and sizes in `manifest.json` and SHA-256 digests of that manifest, the dump and every local file in `SHA256SUMS`. Use the same `TASKLINE_DOCUMENT_STORAGE` mode for restore. Filesystem backups verify references from the dump snapshot and check them again before switching databases. Back up and restore S3 objects independently. Checksums detect corruption but cannot establish the origin of a backup.

If a copy fails or an existing file differs, inspect the volume and recover a matching object from a trusted copy before retrying. A failed restore can leave additional complete files. Keep the live files intact. Older backup directories and standalone dumps require `scripts/restore --allow-legacy <name-or-file>`. Verify their files independently on an isolated instance first.

`scripts/restore` checks the backup and asks for confirmation, stops the API, document worker and backup service, and starts those that were running again afterwards. It loads the backup into a new database and swaps the two only when that succeeded, so a failed restore leaves the current data in place. The previous database is kept as `taskline_before_restore` until the next restore; remove it with `docker compose exec db dropdb -U taskline taskline_before_restore` once you no longer need it. Missing document files are added and existing ones are not changed. Startup applies the schema migration only when `TASKLINE_AUTO_MIGRATE` is enabled.

Not included, so save these separately:

- **Documents and attachments in S3.** Turn on versioning or replication for the bucket.
- **Your environment file**, above all `TASKLINE_SECRET_KEY`. Without it, accounts with two-step verification cannot sign in after a restore.

With `compose.external.yaml`, set `TASKLINE_BACKUP_ENABLED=true` and add `--profile backup`. `TASKLINE_BACKUP_IMAGE` (default `postgres:17-alpine`) must not be older than the database server. `scripts/restore` does not support external databases: use your provider's snapshots or `pg_restore --clean --if-exists --no-owner` with `database.dump`, stop all API and worker instances while restoring, and run the migration command afterwards.

Backups contain sessions, API tokens, webhook addresses and documents, and are not encrypted. Protect them like the database itself, and test a restore on another machine regularly.

## Two-step verification

Users in local-account mode can protect their sign-in with an authenticator app (TOTP, RFC 6238). It is off until you set `TASKLINE_SECRET_KEY` to a long random value (for example `openssl rand -hex 32`); the key encrypts the stored secrets. Keep it with your other secrets and back it up: if it changes or is lost, nobody who enabled two-step verification can sign in until an administrator resets them (**Management → Reset two-step verification**).

- Users turn it on from the account menu (**Two-step verification**), confirm their password, add the key to an app and enter a code. They get 10 single-use recovery codes, shown once.
- Wrong codes are limited per sign-in attempt (5) and per account (10 in 15 minutes). A code cannot be used twice.
- A password reset does not remove two-step verification. SSO modes leave this to the identity provider.
- If `TASKLINE_SECRET_KEY` is removed while accounts still use two-step verification, those sign-ins fail with a service error rather than skipping the check.

## Pre-deployment checks

Deploy only a commit whose GitHub Actions `release-ready` job passed. It requires successful backend, frontend, Chromium, and pgvector checks. To block merging without it, configure `release-ready` as a required status check in the repository rules. The job does not deploy the application.

In Project settings → Features, **Test model connection** checks for a basic reply, and **Test tool calling** checks automatic tool selection. Neither sends project data or executes a returned tool call. Verify the full document search and task approval flow against the configured model in staging.

### Operational safeguards

Migrate before restarting the API, workers and backup service together. Existing linked tags are preserved and orphaned tags are removed. The migration adds delivery leases, failure timestamps and backup reports. Historical delivery failures without a recorded timestamp use creation time for the 24-hour metric. Deduplicate webhook retries by `Idempotency-Key`. Email retries reuse `Message-ID`. Ambiguous network failures can still cause duplicate delivery.
