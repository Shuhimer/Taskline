# External agent integration guide

[한국어](integrations.ko.md) | [日本語](integrations.ja.md)

In Taskline, open **Account menu → API token → External agent connection guide** to copy the address and Codex configuration for the current service. The guide uses the browser address's protocol, host, and port (`window.location.origin`). For example, when opened at `https://tasks.example.org:8443/projects/7`, the MCP address is `https://tasks.example.org:8443/api/mcp`. Open the app using a public or internal domain that your external agent can reach.

| Purpose | Path on the current service |
| --- | --- |
| REST API | `/api` |
| Swagger UI / OpenAPI schema | `/api/docs` / `/api/openapi.json` |
| MCP (Streamable HTTP) | `/api/mcp` |

REST and MCP clients can send `Accept-Language: en`, `ko`, or `ja` to select the language of messages. English is the default. The built-in assistant uses the selected language unless the user requests a different one.

## Create tasks through the API

Issue a token from **Account menu → API token** at the lower left of Taskline and use the `Authorization: Bearer <token>` header from your external tool's server or automation. Requests use the issuing user's current project and task permissions. A local address cannot be reached directly by a service on another computer; remote integrations need an accessible Taskline deployment address.

| Method and path | Function |
| --- | --- |
| `GET /api/projects` | List projects and IDs |
| `PUT /api/admin/project-creation` | Global administrator changes creation permission using account email and `allowed` |
| `PUT /api/projects/{project_id}/access` | Project administrator changes public intake using `public_intake` |
| `POST /api/projects/{project_id}/members` | Assign a member or change their role using `email` and `role` (`admin` or `developer`) |
| `DELETE /api/projects/{project_id}/members/{member_id}` | Remove a project member |
| `PUT /api/projects/{project_id}/tasks/{task_id}/schedule` | Save `planned_start` and `due_date` together; `null` clears the corresponding date |
| `POST /api/projects` | Create a project |
| `GET /api/projects/{project_id}` | Retrieve open tasks and overall progress; use `?include_closed=true` to include completed and rejected tasks |
| `POST /api/projects/{project_id}/tasks` | Create one task; use `parent_id` to select an existing parent |
| `POST /api/projects/{project_id}/tasks/import` | Import a JSON `tasks` array using the same format as file import |
| `PATCH /api/projects/{project_id}/tasks/{task_id}` | Set `action` to `claim`, `complete`, `release`, `reject`, or `reopen`; the same status rules as kanban apply |

```bash
TASKLINE_URL=https://taskline.example.com   # Replace with the service address
read -rsp "Taskline API token: " TASKLINE_API_TOKEN
printf '\n'

curl -fsS -H "Authorization: Bearer $TASKLINE_API_TOKEN" \
  "$TASKLINE_URL/api/projects"

curl -fsS -H "Authorization: Bearer $TASKLINE_API_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"title":"Login screen","description":"Implement the email login UI"}' \
  "$TASKLINE_URL/api/projects/1/tasks"
```

Replace project ID `1` with an ID from the project list. Keep the token on the tool's server and out of code distributed to browsers.

## Connect an external MCP agent

An external MCP client connects to Taskline's `POST /api/mcp` Streamable HTTP endpoint with the same personal Bearer token. The server is stateless and tools run with the token owner's current permissions. Use a deployment address reachable by the client. The REST API contract is at `/api/openapi.json` and interactive documentation is at `/api/docs`.

For example, enter the token privately and export it in the environment running Codex:

```bash
read -rsp "Taskline API token: " TASKLINE_API_TOKEN
printf '\n'
export TASKLINE_API_TOKEN
```

Add the following to Codex's `config.toml`, replacing the URL with the actual deployment address:

```toml
[mcp_servers.taskline]
url = "https://taskline.example.com/api/mcp"
bearer_token_env_var = "TASKLINE_API_TOKEN"
```

You can copy configuration for the current address from **Account menu → API token → External agent connection guide**. In other clients, choose Streamable HTTP and configure the server URL and Bearer header. Use HTTPS for remote connections. Test with the read-only `projects` tool; an empty list is a valid response. If you receive HTTP 401, check whether the token expired or was reissued and whether the environment variable reached the client.

The client discovers tools and input schemas. Tool calls use path and query arguments at the top level and JSON request data in `body`. Use IDs from actual results, and check tool errors: writes apply immediately with the token owner's current permissions.

A typical workflow is:

1. Call `projects` to discover accessible projects and their effective roles. Call `project_capabilities` with `{"project_id": 1}` (and optionally `"task_id": 42`) to inspect current project and task permissions. These are hints; mutation endpoints recheck permissions and task state.
2. Find work with `search_tasks`, for example `{"project_id": 1, "q": "login", "limit": 25, "offset": 0}`. `q` searches the title; filters include task ID, status, assignee, tag, parent, `root_only`, due-date range and `include_closed`. Results default to open tasks; an explicit status can select closed tasks. The default page size is 25 and the maximum is 100; use `offset` and `has_more` for subsequent pages. Use `get_task_detail` with `{"project_id": 1, "task_id": 42}` to inspect a specific task. `project_workspace` returns 25 tasks per MCP page; use its `offset` and `task_count` to page through the result.
3. Create with `create_task`, for example `{"project_id": 1, "body": {"title": "Login screen"}}`. To update project settings without overwriting other fields, call `update_project_fields` with `{"project_id": 1, "body": {"description": "Updated description"}}`. The PATCH requires at least one supported non-null field (`name`, `description`, or `public_intake`); omitted fields remain unchanged. An empty description clears it. The legacy MCP name `project_settings` uses the same partial update; REST `PUT /api/projects/{project_id}/settings` remains a full replacement. This differs from full-replacement `PUT` endpoints; in particular, schedule `PUT` expects both dates and `null` clears the corresponding date. `change_task` is a status-action PATCH and accepts an `action`, not arbitrary task fields.
4. For a transfer, inspect `transfer_destinations` and, if useful, call `preview_task_transfer` with `{"project_id": 1, "destination_project_id": 2, "task_ids": [42]}` before `transfer_tasks`. The preview reports the affected tasks, links, comments, attachments, history and tags; `preview_owner_transfer` with `project_id` and `user_id` previews ownership changes. Permissions and task state are checked again on execution. Import accepts 1–500 tasks; transfer accepts 1–5,000 selected IDs. Task and project names are limited to 120 characters, descriptions to 2,000, and comments to 2,000.

MCP omits credential and session operations and binary attachment transfer. Use authenticated REST to upload or download the original file (each attachment must be nonempty and at most 10 MiB). REST also provides an optional re-encoded image preview as described below.

Keep tokens in a secret store, not configuration files, source code, chat, or logs. Reissuing or revoking a token immediately invalidates the previous token.

## Move tasks between projects

Call `POST /api/projects/{project_id}/tasks/transfer` with `{"destination_project_id": 2, "task_ids": [10, 11]}`. Replace IDs with actual source tasks and destination project. The response contains `moved_count`. The caller needs edit permission in both projects. Each selected task and its descendants retain their identity and history; tags follow by name. In-progress tasks assigned to someone outside the destination membership return to the queue unassigned. Related links to tasks outside the moved set are removed.

Toggle a rectangular work schedule selection with `POST /api/projects/{project_id}/roster/toggle/batch` and a body such as `{"user_ids":[7,8],"start":"2026-12-01","end":"2026-12-03"}`. Each cell changes once in one transaction. To make every day of a member’s month inactive, use `DELETE /api/projects/{project_id}/roster/members/{member_id}/month?month=2026-12-01`.

For an authenticated image preview, use `GET /api/projects/{project_id}/tasks/{task_id}/attachments/{attachment_id}/preview`. PNG, JPEG, GIF, and WebP images up to 20 million decoded pixels are re-encoded as PNG; animated images use the first frame. The original attachment remains available at the existing download endpoint.

## Document access for API and agent clients

Project roles are `admin` (owner level), `developer`, `viewer`, and `requester`; requesters see only tasks they created, and viewers are read-only (writes return 403). Document access is scoped to the project first. Only administrators can set `everyone`, and authors can only narrow an audience. The `access_level` values are `everyone` (project-accessible users), `developer` (project developers and administrators, the default), and `admin` (project administrators). The document author who is still a project member or an effective project administrator can set or change this level. `everyone` does not make a private project public. A public-intake guest is limited to the current version of an Everyone document. That level remains in effect for later versions; archiving hides the document. The earlier explicit guest share on a Developer document is limited to the selected current file version and disappears on replacement or archive.

Document search, citations, wiki sources, and agent access must respect the caller's project and document permissions. The AI-generated project overview requires a project administrator to edit and publish. The server operator must separately enable document model and MCP access; see [installation](install.md#optional-project-documents). Always recheck permissions and current versions before using saved links or evidence.

When project documents are enabled and the deployment has `TASKLINE_DOCUMENT_MODEL_ENABLED=true` and `OPENAI_MODEL` configured, the worker automatically recommends a scope for indexed current versions, including existing documents. It is advisory only and never changes the access level; the author who is still a project member or an effective administrator can apply a change. Guests can search accessible current passages, while the AI-generated project overview is member-only.

## User-authored wiki pages

The user-authored page API is rooted at `/api/projects/{project_id}/wiki/pages`. Members can create pages; the author or an effective project administrator can edit and publish a saved draft. Publication visibility is `members`, `admin`, or `everyone`; only administrators can publish to everyone. Visibility never overrides project access. Administrators can archive and restore pages. Read accessible published history from `GET .../pages/{page_id}/revisions` and `GET .../pages/{page_id}/revisions/{revision}`. Reads apply current project and revision permissions.

A browser link can use `/projects/{project_id}?wiki_page={page_id}` and add `&wiki_page_revision={revision}` for a historical publication. IDs are stable, but links and images can stop opening when a page is archived or access changes. Project wiki images use authenticated internal image paths, not arbitrary external image URLs; read permissions are checked when the image is fetched. The generated project overview remains separate from user-authored pages.

## WBS and task relationship API

Project administrators and developers can change parents and related links. These paths are under `/api/projects/{project_id}/tasks/{task_id}`:

| Request | Behavior |
| --- | --- |
| `PUT /parent` | Move the entire subtree with `{"parent_id":123}`; `null` moves it to the top level |
| `PUT /related/{other_id}` | Link two tasks in the same project bidirectionally |
| `DELETE /related/{other_id}` | Remove the link from either side |

Each task in the project response includes `parent_id` and `related_ids`.

## Notifications, lifecycle, export, and audit endpoints

| Endpoint | Purpose |
| --- | --- |
| `GET /api/notifications?unread=&before=&limit=` | Your notifications and the unread count. `POST /api/notifications/read` marks `ids` (or all when omitted) as read. |
| `PUT /api/projects/{project_id}/archive` · `DELETE …/archive` | Archive or restore (owner, project administrator, system administrator). Archived projects are read-only. |
| `DELETE /api/projects/{project_id}?confirm_name=` | Permanently delete an archived project (owner or system administrator). |
| `GET /api/projects/{project_id}/export/tasks.csv` | CSV of the tasks the caller may see. |
| `GET /api/admin/audit` · `GET /api/projects/{project_id}/audit` | Audit entries for system administrators and project administrators, newest first (`before`, `limit`). |
| `POST /api/admin/password-resets` · `POST /api/auth/password-reset` | Administrator issues a single-use link; the holder redeems it with `token` and `password`. |

Sign-in returns `429` with `Retry-After` after repeated failures. `POST /api/agent/chat` returns `429` when more than two answers are in progress or ten requests arrive in a minute.

## Shared LLM and external agents

See the [installation guide](install.md) for server model configuration.

Check activation and model name with `GET /api/agent/status`. Call `POST /api/agent/chat` with a web session or personal Bearer token:

```json
{"project_id": 1, "message": "Summarize ongoing work and deadlines", "apply_changes": false}
```

The right-hand chat panel opens alongside the project screen. The model can ask for information with the `ask_user` tool. The response's `question` contains the question and choices, and `tools` contains executed tool names and HTTP statuses. Send a unique `request_key` (8-64 letters, digits, `-` or `_`) with `POST /api/agent/chat` to have the server store both turns itself: the answer is kept even if the connection drops, a retry with the same key returns the stored answer instead of calling the model again, and `GET /api/agent/history` returns each entry's `status` (`pending`, `done`, `failed`), restored `proposals`, `question`, `receipts`, and `applied` indexes (mark one with `POST /api/agent/history/{id}/applied`). Without `request_key` the earlier client-persisted flow applies: for document-enabled conversations, persist each turn through `POST /api/agent/history?project_id=…` using role, content and the returned source identifiers (omit display-only title and page). Send the next question in `message`. The server rechecks saved evidence before replay. Legacy installations with documents disabled accept plain client history for accounts that have never used document evidence.

Responses contain `message`, `proposals` (method, path, body), and `receipts` (executed changes and HTTP results). Omitting the project ID uses the home scope. The default mode proposes changes. When an external agent explicitly sets `apply_changes: true`, it directly executes work API changes with the current user's permissions. Duplicate tool calls within the same request are reused. Each separate chat request is a new execution, so check POST results before retrying.

The agent reads input contracts for project, permission, member, task, schedule, relationship, comment, and attachment tools from OpenAPI. File transfer, token issuance and revocation, and logout are delegated to the client to keep files and credentials out of model responses. Registration and login use the existing authentication API. External agents can use `/api/openapi.json` and the existing REST API directly when configuring their own tools.

## Internal sign-in and member directory

See [Internal sign-in and directory integration](internal-directory.md) for SSO, the directory provider contract and a runnable example.
