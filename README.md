# Taskline

[한국어](README.ko.md) · [日本語](README.ja.md)

Taskline is a self-hosted task manager for teams that plan projects as a hierarchy and pick up daily work from a Kanban board. Break a deliverable into smaller tasks, let each developer claim a task, and follow the parent’s progress and due date as the work changes.

![Taskline Gantt chart for a customer portal project, with three color-coded groups, indented subtasks, progress percentages, and a January–December timeline](docs/images/project-schedule.webp)

*The Gantt chart shows how individual tasks fit into the project schedule. Each group inherits the latest due date among its children.* [Full desktop screenshot](docs/images/user-guide/en/wbs.webp)

## How teams use it

| When you need to… | Open | What you can do |
| --- | --- | --- |
| Plan a deliverable | [Task tree](docs/images/user-guide/en/tree.webp) | Add subtasks, reorder siblings, and see progress roll up as the average of each group’s direct children, excluding rejected work. |
| Pick up work | [Kanban board](docs/images/user-guide/en/kanban.webp) | Drag a leaf task from **To do** to **In progress** to claim it. Update progress in 10% steps, then complete the card or return it to the queue. |
| Discuss a task | [Task details](docs/images/user-guide/en/detail.webp) | Add comments and files, inspect the change history, and follow links to child or related tasks. |
| Check delivery and workload | [Project overview](docs/images/user-guide/en/summary.webp) · [Developer workload](docs/images/user-guide/en/developers.webp) | Spot overdue work and upcoming deadlines, or see what each developer has in progress across the projects you can access. |

With project documents enabled, team members can version files, link them to tasks, and publish Markdown wiki pages with inline screenshots. Search covers documents and published pages within the reader’s permissions. Administrators manage guest publication and the AI-assisted project overview. [Installation](docs/install.md#optional-project-documents) · [Wiki guide](docs/user-guide.md#wiki-pages)

## Work with AI agents

**In Taskline**, open the assistant beside the board, WBS, or a task. For example, open a task and ask “Add a subtask called Verify the sign-in flow.” The assistant uses the open task as the parent and proposes the change for review by default. Configure `OPENAI_BASE_URL`, `OPENAI_MODEL`, and the provider’s API key in the API service to enable it. [Environment settings](.env.example)

**From an external agent**, open **API Tokens → External agent connection guide** in Taskline. Issue a personal token and copy the Streamable HTTP configuration for your deployment. Call `projects` first, then `project_capabilities` to check what you can do. Use `search_tasks` to find work and `get_task_detail` to verify a change. MCP writes take effect immediately with the token owner’s permissions. Before moving a task tree, use `preview_task_transfer` to see which tasks will move and which links will be removed. [MCP setup and REST examples](docs/integrations.md)

## Architecture

The default deployment runs three Docker Compose services. Nginx serves the React application built by Vite and forwards same-origin API requests to FastAPI. External tools use the same backend and project permissions as the web application.

```mermaid
flowchart LR
    Browser["Browser · React UI"] --> Web["web · Nginx"]
    Client["External app or agent"] -->|"REST or MCP · bearer token"| Web
    Web -->|"/api/*"| API["api · Python / FastAPI"]
    API --> DB[("db · PostgreSQL")]
    API -. "Optional AI assistant" .-> LLM["OpenAI-compatible model"]
```

PostgreSQL stores projects, membership, task hierarchies, schedules, comments, attachments, and change history. External agents connect at `/api/mcp`; the interactive REST reference is at `/api/docs`. To enable the built-in assistant, configure the model and provider in the API service. [Compose configuration](compose.yaml) · [Environment settings](.env.example) · [Integration guide](docs/integrations.md)

## Run locally

From the repository root, start the services with Docker Compose:

```sh
docker compose up --build -d
```

Open Taskline and register your account. [Local workspace](http://localhost:8080)

Grant that account administrator access, replacing the example email with the one you registered:

```sh
docker compose exec api python grant_admin.py admin@example.com
```

Refresh the page to create your first project. The interface supports English, Korean, and Japanese. It starts in the browser’s preferred language when supported and remembers the language you select.

## Documentation

- [Installation guide](docs/install.md) — deployment settings, first administrator, and development without containers.
- [User guide](docs/user-guide.md) — desktop walkthroughs for planning, Kanban, permissions, CSV import, and reporting.
- [Integration guide](docs/integrations.md) — personal API tokens, REST examples, and MCP client setup.
- [Internal sign-in and directory](docs/internal-directory.md) — SSO setup and a runnable directory provider example.
- [Development guide](AGENTS.md) — repository workflow and verification. With development dependencies installed, run `./scripts/check` to test the backend and frontend and build the web application.
