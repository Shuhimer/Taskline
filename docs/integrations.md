# External agent integration guide

[한국어](integrations.ko.md) | [日本語](integrations.ja.md)

In Taskline, open **API Tokens → External agent connection guide** to copy the address and Codex configuration for the current service. The guide uses the browser address's protocol, host, and port (`window.location.origin`). For example, when opened at `https://tasks.example.org:8443/projects/7`, the MCP address is `https://tasks.example.org:8443/api/mcp`. Open the app using a public or internal domain that your external agent can reach.

| Purpose | Path on the current service |
| --- | --- |
| REST API | `/api` |
| Swagger UI / OpenAPI schema | `/api/docs` / `/api/openapi.json` |
| MCP (Streamable HTTP) | `/api/mcp` |

REST and MCP clients can send `Accept-Language: en`, `ko`, or `ja` to select the language of messages. English is the default. The built-in assistant uses the selected language unless the user requests a different one.

## Create tasks through the API

Issue a token from **API Tokens** at the lower left of Taskline and use the `Authorization: Bearer <token>` header from your external tool's server or automation. Requests use the issuing user's current project and task permissions. A local address cannot be reached directly by a service on another computer; remote integrations need an accessible Taskline deployment address.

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

You can copy configuration for the current address from **API Tokens → External agent connection guide**. In other clients, choose Streamable HTTP and configure the server URL and Bearer header. Use HTTPS for remote connections. Test with the read-only `projects` tool; an empty list is a valid response. If you receive HTTP 401, check whether the token expired or was reissued and whether the environment variable reached the client.

The client can then discover tools and input schemas. For example, pass `{"project_id": 1}` to `project_workspace` to inspect a project, or `{"project_id": 1, "body": {"title": "Login screen"}}` to `create_task` to create a task. Use IDs from actual results. Put path and query arguments at the top level and JSON request data in `body`. MCP does not provide token issuance or revocation, login or logout, other credential and session tools, or binary attachment transfer. Use the authenticated REST API for attachments.

Keep tokens in a secret store, not configuration files, source code, chat, or logs. Reissuing or revoking a token immediately invalidates the previous token.

## Move tasks between projects

Call `POST /api/projects/{project_id}/tasks/transfer` with `{"destination_project_id": 2, "task_ids": [10, 11]}`. Replace IDs with actual source tasks and destination project. The response contains `moved_count`. The caller needs edit permission in both projects. Each selected task and its descendants retain their identity and history; tags follow by name. In-progress tasks assigned to someone outside the destination membership return to the queue unassigned. Related links to tasks outside the moved set are removed.

Toggle a rectangular work schedule selection with `POST /api/projects/{project_id}/roster/toggle/batch` and a body such as `{"user_ids":[7,8],"start":"2026-12-01","end":"2026-12-03"}`. Each cell changes once in one transaction. To make every day of a member’s month inactive, use `DELETE /api/projects/{project_id}/roster/members/{member_id}/month?month=2026-12-01`.

For an authenticated image preview, use `GET /api/projects/{project_id}/tasks/{task_id}/attachments/{attachment_id}/preview`. PNG, JPEG, GIF, and WebP images up to 20 million decoded pixels are re-encoded as PNG; animated images use the first frame. The original attachment remains available at the existing download endpoint.

## WBS and task relationship API

Project administrators and developers can change parents and related links. These paths are under `/api/projects/{project_id}/tasks/{task_id}`:

| Request | Behavior |
| --- | --- |
| `PUT /parent` | Move the entire subtree with `{"parent_id":123}`; `null` moves it to the top level |
| `PUT /related/{other_id}` | Link two tasks in the same project bidirectionally |
| `DELETE /related/{other_id}` | Remove the link from either side |

Each task in the project response includes `parent_id` and `related_ids`.

## Shared LLM and external agents

See the [installation guide](install.md) for server model configuration.

Check activation and model name with `GET /api/agent/status`. Call `POST /api/agent/chat` with a web session or personal Bearer token:

```json
{"project_id": 1, "message": "Summarize ongoing work and deadlines", "apply_changes": false}
```

The right-hand chat panel opens alongside the project screen. The model can ask for information with the `ask_user` tool. The response's `question` contains the question and choices, and `tools` contains executed tool names and HTTP statuses. API clients continue the conversation by including the original request and question in `history` and sending the answer as the next `message`.

Responses contain `message`, `proposals` (method, path, body), and `receipts` (executed changes and HTTP results). Omitting the project ID uses the home scope. Pass user/assistant messages in `history` for follow-up conversations. The default mode proposes changes. When an external agent explicitly sets `apply_changes: true`, it directly executes work API changes with the current user's permissions. Duplicate tool calls within the same request are reused. Each separate chat request is a new execution, so check POST results before retrying.

The agent reads input contracts for project, permission, member, task, schedule, relationship, comment, and attachment tools from OpenAPI. File transfer, token issuance and revocation, and logout are delegated to the client to keep files and credentials out of model responses. Registration and login use the existing authentication API. External agents can use `/api/openapi.json` and the existing REST API directly when configuring their own tools.
