# Taskline

[한국어](README.ko.md) | [日本語](README.ja.md)

Taskline helps teams register and track work by project. Use the kanban board to take on tasks and update their progress, the task tree and WBS to see hierarchies and schedules, and the dashboard to compare accessible projects and developers' work.

## Guides

| Purpose | Guide |
| --- | --- |
| Docker Compose installation, first administrator, and local development without containers | [Installation](docs/install.md) |
| Projects and permissions, kanban, WBS, CSV import, and dashboards | [User guide](docs/user-guide.md) |
| Personal tokens, REST requests, and external agent MCP connections | [Integrations](docs/integrations.md) |
| Development assignments and verification | [Development harness](AGENTS.md) |

## Run

From the repository root, run Docker Compose:

```sh
docker compose up --build -d
```

Open [http://localhost:8080](http://localhost:8080). After registering the first account, follow the [installation guide](docs/install.md) to grant project creation rights and configure the server.

Choose English, Korean, or Japanese on the login screen or in the sidebar. Your selection is saved. On first use, Taskline uses the browser’s preferred language, falling back to English when unsupported.

## Architecture and checks

The React/Vite frontend requests `/api` on the same host; the FastAPI backend stores tasks, attachments, and audit history in PostgreSQL. The default deployment is in [compose.yaml](compose.yaml), with example settings in [.env.example](.env.example).

After installing development dependencies, run `./scripts/check` from the repository root to run backend and frontend tests and build the production frontend.
