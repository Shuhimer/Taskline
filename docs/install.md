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

For Compose, check service status with `docker compose ps` and confirm that the [health check](http://localhost:8080/api/health) returns `{"status":"ok"}`. Inspect logs with `docker compose logs api`. The local development health check is [http://127.0.0.1:18081/api/health](http://127.0.0.1:18081/api/health). API documentation is available at `/api/docs` on either address.

Run `docker compose down` to stop Compose services. PostgreSQL data and attachments remain in the named `taskline-data` volume for the next run. `docker compose down -v` deletes that volume and its data. Stop local development servers with Ctrl+C in each terminal; data remains in local PostgreSQL.
