# Taskline

English · [한국어](README.ko.md) · [日本語](README.ja.md)

Taskline is a self-hosted project and task management service for teams that want a clear view of their work. Break deliverables into a task tree, let developers claim leaf tasks on a Kanban board, and follow progress and schedules in a Gantt chart. Project permissions, documents and an optional AI assistant bring planning and day-to-day work together.

![Taskline Gantt chart for a customer portal project, with three color-coded groups, indented subtasks, progress percentages, and a January–December timeline](docs/images/project-schedule.webp)

*The Gantt chart shows how individual tasks fit into the project schedule. Each group inherits the latest due date among its children.* [Full desktop screenshot](docs/images/user-guide/en/wbs.webp)

Personal tokens support read/write scope and optional tool restrictions; the UI defaults to read. See the integration guide for execution history and document tools.

## How teams use it

| When you need to… | Open | What you can do |
| --- | --- | --- |
| Plan a deliverable | [Task tree](docs/images/user-guide/en/tree.webp) | Add subtasks, reorder siblings, and see progress roll up as the average of each group’s direct children, excluding rejected work. |
| Pick up work | [Kanban board](docs/images/user-guide/en/kanban.webp) | Drag a leaf task from **To do** to **In progress** to claim it. Update progress in 10% steps, then complete the card or return it to the queue. |
| Discuss a task | [Task details](docs/images/user-guide/en/detail.webp) | Add comments and files, inspect the change history, and follow links to child or related tasks. |
| Check delivery and workload | [Project overview](docs/images/user-guide/en/summary.webp) · [Developer workload](docs/images/user-guide/en/developers.webp) | Spot overdue work and upcoming deadlines, or see what each developer has in progress across the projects you can access. |

[Link projects](docs/user-guide.md#project-hierarchy) to see progress across teams. A project can have several parents, and a shared subproject counts once in combined totals. Use the [project graph](docs/images/user-guide/en/graph.webp) to trace shared work and export the connected projects as SVG or PNG.

With project documents enabled, team members can version files, link them to tasks, and publish Markdown wiki pages with inline screenshots. Search visible documents, published wiki pages and the project overview together. Compare revisions, check which tasks and pages reference a file, then create a linked task or wiki draft. The assistant and MCP clients can follow the same workflow with explicit approval for changes. Administrators manage guest publication and the AI-assisted project overview. [Installation](docs/install.md#optional-project-documents) · [Wiki guide](docs/user-guide.md#wiki-pages)

## Work with AI agents

**In Taskline**, open the assistant beside the board, WBS, or a task. For example, open a task and ask “Add a subtask called Verify the sign-in flow.” The assistant uses the open task as the parent and proposes the change for review by default. Configure `OPENAI_BASE_URL`, `OPENAI_MODEL`, and a provider API key when required in the API service to enable it. [Environment settings](.env.example)

**From an external agent**, open **Account menu → API token → External agent connection guide** in Taskline. Issue a personal token and copy the Streamable HTTP configuration for your deployment. Call `projects` first, then `project_capabilities` to check what you can do. Use `search_tasks` to find work and `get_task_detail` to verify a change. MCP writes take effect immediately with the token owner’s permissions. Before moving a task tree, use `preview_task_transfer` to see which tasks will move and which links will be removed. [MCP setup and REST examples](docs/integrations.md)

## Architecture

The default deployment runs a web service, an API service and PostgreSQL. Nginx serves the React application built by Vite and forwards same-origin API requests to FastAPI. An optional document worker extracts and indexes document content. External tools use the same backend and project permissions as the web application.

```mermaid
flowchart LR
    Browser["Browser · React UI"] --> Web["web · Nginx"]
    Client["External app or agent"] -->|"REST or MCP · bearer token"| Web
    Web -->|"/api/*"| API["api · Python / FastAPI"]
    API --> DB[("db · PostgreSQL")]
    Worker["document-worker · optional"] --> DB
    API -. "Optional documents" .-> Storage["S3-compatible storage or filesystem"]
    Worker -. "Document processing" .-> Storage
    API -. "Optional AI assistant" .-> LLM["OpenAI-compatible model"]
    Worker -. "Optional model processing" .-> LLM
```

PostgreSQL stores projects, membership, task hierarchies, schedules, comments, change history, and task attachments by default. Project document files use configured S3-compatible or filesystem storage. New task attachments can optionally use external storage. The worker and storage are enabled separately from the core service. Access checks use the signed-in user or the owner of the API token. External agents connect at `/api/mcp`; the interactive REST reference is at `/api/docs`. [Compose configuration](compose.yaml) · [Environment settings](.env.example) · [Integration guide](docs/integrations.md)

## Run locally

Install Docker and Docker Compose, then start the services from the repository root:

```sh
docker compose up --build -d
```

Open [http://localhost:8080](http://localhost:8080) and register your account. The default Compose configuration binds to localhost and uses a development database password. See the [installation guide](docs/install.md) before exposing the service or using an external database.

Grant that account administrator access, replacing the example email with the one you registered:

```sh
docker compose exec api python grant_admin.py admin@example.com
```

Refresh the page to create your first project. The interface supports English, Korean, and Japanese. It starts in the browser’s preferred language when supported and remembers the language you select.

## Operational safeguards

The backup service verifies the database dump and local files before rotation. Protect S3 separately. See the [installation guide](docs/install.md#backup-and-restore) for restore checks and legacy snapshots.

## Documentation

- [Installation guide](docs/install.md) · [한국어](docs/install.ko.md) — deployment settings, first administrator, and development without containers.
- [User guide](docs/user-guide.md) · [한국어](docs/user-guide.ko.md) — desktop walkthroughs for planning, Kanban, permissions, CSV import, and reporting.
- [Integration guide](docs/integrations.md) — personal API tokens, REST examples, and MCP client setup.
- [Internal sign-in and directory](docs/internal-directory.md) — SSO setup and a runnable directory provider example.
- [Development guide](AGENTS.md) — repository workflow and verification. With development dependencies installed, run `./scripts/check` to test the backend and frontend and build the web application.
