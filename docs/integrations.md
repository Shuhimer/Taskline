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
| `GET /api/projects?include_metrics=true` | Include per-project progress and overdue counts. Only visible direct parents appear in `parent_ids`. |
| `PUT /api/admin/project-creation` | Global administrator changes creation permission using account email and `allowed` |
| `PUT /api/projects/{project_id}/access` | Project administrator changes public intake using `public_intake` |
| `POST /api/projects/{project_id}/members` | Assign a member or change their role using `email` and `role` (`admin` or `developer`) |
| `DELETE /api/projects/{project_id}/members/{member_id}` | Remove a project member |
| `PUT /api/projects/{project_id}/tasks/{task_id}/schedule` | Omitted dates stay unchanged. Set `planned_start` or `due_date` to `null` to clear that date. |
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
3. Create with `create_task`, for example `{"project_id": 1, "body": {"title": "Login screen"}}`. To update project settings without overwriting other fields, call `update_project_fields` with `{"project_id": 1, "body": {"description": "Updated description"}}`. The PATCH requires at least one supported non-null field (`name`, `description`, or `public_intake`); omitted fields remain unchanged. An empty description clears it. The legacy MCP name `project_settings` uses the same partial update; REST `PUT /api/projects/{project_id}/settings` remains a full replacement. With `schedule_task`, omitted dates stay unchanged. Set `planned_start` or `due_date` to `null` to clear that date. `change_task` is a status-action PATCH and accepts an `action`, not arbitrary task fields.

For `schedule_task`, send `has_base: true`, `base_planned_start` and `base_due_date` with the dates you last read to detect concurrent edits. For wiki drafts, authors can check their own `edit_version` and project administrators can check all drafts. Omit `page_id` to list drafts and pass `next` as `before` for another page. Only metadata is returned. After a 409, review the latest draft before requesting approval again.
4. For a transfer, inspect `transfer_destinations` and, if useful, call `preview_task_transfer` with `{"project_id": 1, "destination_project_id": 2, "task_ids": [42]}` before `transfer_tasks`. The preview reports the affected tasks, links, comments, attachments, history and tags; `preview_owner_transfer` with `project_id` and `user_id` previews ownership changes. Permissions and task state are checked again on execution. Import accepts 1–500 tasks; transfer accepts 1–5,000 selected IDs. Task and project names are limited to 120 characters, descriptions to 2,000, and comments to 2,000.

`export_tasks` returns raw CSV up to 256 KiB; for larger exports use authenticated REST `GET /api/projects/{project_id}/export/tasks.csv`. The built-in assistant provides a download link.

MCP permission changes involving administrator, creation, viewer, member, owner, access, `documents_enabled` or `public_intake` settings, and permanent project deletion require `confirm: true` only after the user confirms the specific action. The built-in assistant always proposes these actions for approval. Password and OTP resets are unavailable to the agent.

MCP omits credential and session operations and binary attachment transfer. Use authenticated REST to upload or download the original file (each attachment must be nonempty and at most 10 MiB). REST also provides an optional re-encoded image preview as described below.

Keep tokens in a secret store, not configuration files, source code, chat, or logs. Reissuing or revoking a token immediately invalidates the previous token.

Personal tokens have `read` or `write` scope. The API defaults to `write` for legacy clients; the UI defaults to `read`. An optional `allowed_tools` list limits the token to named MCP tools; `null` permits all tools within the scope. This restriction also applies to REST requests. The signed-in browser uses `GET /api/auth/token/tools` to configure permissions. Run `tools/list` with the issued token to see the tools available to that client.

`GET /api/agent/executions` returns the caller's sanitized agent and MCP execution events for the last 30 days. A system administrator can pass `all_users=true` to see events across users.

`project_report` summarizes project work. See the knowledge workflows below for document and wiki actions.

## Classification groups

Project administrators and developers can create a group with `POST /api/projects/{project_id}/tasks` and `{"title":"Authentication","task_kind":"group"}`. In MCP, send the same body to `create_task`. Use the returned ID as the next task’s `parent_id`. Omit dates and priority on groups. Public requesters can only create ordinary tasks.

CSV exports and JSON imports use `task_kind` on each row. Omitting the field keeps the default `task`. For a group followed by a child, pass the following body to `POST /api/projects/{project_id}/tasks/import` or `import_tasks`.

```json
{"tasks":[{"title":"Authentication","task_kind":"group","depth":0},{"title":"Add SSO","task_kind":"task","depth":1}]}
```

Pass `task_kind=group` or `task_kind=task` to the task list endpoint or `search_tasks` to select a single type. When processing search or detail results, use `is_actionable` for executable leaf work and check permissions and status separately. An empty group can have `is_leaf=true` and `progress=null`. Groups have no deadline and do not count as work. Their displayed progress comes from descendants.

Only a project administrator can convert an item. Read `GET /api/projects/{project_id}/tasks/{task_id}` (`get_task_detail`) first. For `PUT /api/projects/{project_id}/tasks/{task_id}/kind`, send the target `task_kind`, the current `task_kind` as `base_kind`, and the current `kind_version` as `base_version`. A group conversion clears dates and resets priority. On HTTP 409, recheck the task and its eligibility. The assistant requests approval even in automatic mode. In MCP, call `set_task_kind` with a write token and pass `confirm: true` only after confirmation. Replace the example IDs and version with the values read.

```json
{"project_id":1,"task_id":42,"body":{"task_kind":"group","base_kind":"task","base_version":3},"confirm":true}
```

## Project hierarchy

Direct administrators of both projects can link them after confirming inherited administrator access, including restricted documents. Use the parent as `project_id`. A link never moves data. Omit `confirm` on reads. Both link mutations require `confirm: true` over MCP. Only visible active projects participate in the hierarchy. Combined totals count each visible leaf once and exclude rejected work from progress.

| MCP | REST |
|---|---|
| `project_hierarchy` | `GET /api/projects/{project_id}/hierarchy` |
| `parent_projects` | `GET /api/projects/{project_id}/parents` |
| `child_projects` | `GET /api/projects/{project_id}/children` |
| `inherited_permissions` | `GET /api/projects/{project_id}/inherited-permissions` |
| `project_rollup` | `GET /api/projects/{project_id}/rollup` |
| `link_project` | `PUT /api/projects/{project_id}/children/{child_id}` |
| `unlink_project` | `DELETE /api/projects/{project_id}/children/{child_id}` |

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"link_project","arguments":{"project_id":1,"child_id":2,"confirm":true}}}
```

## Move tasks between projects

Call `POST /api/projects/{project_id}/tasks/transfer` with `{"destination_project_id": 2, "task_ids": [10, 11]}`. Replace IDs with actual source tasks and destination project. The response contains `moved_count`. The caller needs edit permission in both projects. Each selected task and its descendants retain their identity and history; tags follow by name. In-progress tasks assigned to someone outside the destination membership return to the queue unassigned. Related links to tasks outside the moved set are removed.

Toggle a rectangular work schedule selection with `POST /api/projects/{project_id}/roster/toggle/batch` and a body such as `{"user_ids":[7,8],"start":"2026-12-01","end":"2026-12-03"}`. Each cell changes once in one transaction. To make every day of a member’s month inactive, use `DELETE /api/projects/{project_id}/roster/members/{member_id}/month?month=2026-12-01`.

For an authenticated image preview, use `GET /api/projects/{project_id}/tasks/{task_id}/attachments/{attachment_id}/preview`. PNG, JPEG, GIF, and WebP images up to 20 million decoded pixels are re-encoded as PNG; animated images use the first frame. The original attachment remains available at the existing download endpoint.

## Document access for API and agent clients

Project roles are `admin` (owner level), `developer`, `viewer`, and `requester`; requesters see only tasks they created, and viewers are read-only (writes return 403). Document access is scoped to the project first. The `access_level` values are `everyone` (project-accessible users), `developer` (project developers and administrators, the default), and `admin` (project administrators). The document author who is still a project member or an effective project administrator can set or change this level. `everyone` does not make a private project public. A public-intake guest is limited to the current version of an Everyone document. That level remains in effect for later versions; archiving hides the document. The earlier explicit guest share on a Developer document is limited to the selected current file version and disappears on replacement or archive.

Only project administrators can set `everyone` or replace a document at that level. Non-admin authors who remain members can only narrow access. `create_markdown_document` starts at `admin` for administrators and `developer` for developers.

Document search, citations, wiki sources, and agent access must respect the caller's project and document permissions. The AI-generated project overview requires a project administrator to edit and publish. The assistant and MCP have independent [access settings](install.md#optional-project-documents). Always recheck permissions and current versions before using saved links or evidence.

When project documents are enabled and the deployment has `TASKLINE_DOCUMENT_MODEL_ENABLED=true` and `OPENAI_MODEL` configured, the worker automatically recommends a scope for indexed current versions, including existing documents. It is advisory only and never changes the access level; the author who is still a project member or an effective administrator can apply a change. Guests can search accessible current passages, while the AI-generated project overview is member-only.

### Check document tools

To enable external document tools, first enable documents globally, configure shared storage and the worker, and enable documents in the project as described in [installation](install.md#optional-project-documents).

To allow external MCP access to documents, a system administrator enables it in **Home → Global permissions**. A project administrator then enables it in **Project settings → Features** for each participating project. Both switches default to off. Taskline saves them in PostgreSQL and applies changes on the next call without an API restart. Every call checks the target project, token scope and the permissions of the token owner. Seeing a tool in `tools/list` does not guarantee access to any particular document.

Check from the agent host with a personal token (keep it secret):

```sh
curl -sS https://taskline.example.com/api/mcp \
  -H "Authorization: Bearer $TASKLINE_API_TOKEN" \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -H 'MCP-Protocol-Version: 2025-06-18' \
  --data '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'
```

Inspect the JSON-RPC result for document tools, then call an appropriate read tool against an accessible project. If tools are absent, check global MCP access and token restrictions. If a call is denied or returns no document, check the project’s external MCP and document settings, membership and document audience. Browser Origin headers are rejected; use a server-side client.

### Test read access

Use a read token and check `tools/list` against its `allowed_tools`. Send this request with the same headers, then substitute the tool name and arguments below. Use IDs from `projects`, document search results (including the revision) and the published page list. For the project overview, set `page_id` to the project ID.

```json
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"project_capabilities","arguments":{"project_id":1}}}
```

| MCP | `arguments` |
| --- | --- |
| `monthly_roster` | `{"project_id":1,"month":"2026-12-01"}` |
| `project_report` | `{"project_id":1}` |
| `recent_documents` | `{"project_id":1,"limit":3}` |
| `search_documents` | `{"project_id":1,"q":"login"}` |
| `read_document_passages` | `{"project_id":1,"document_id":8,"revision":2,"limit":5}` |
| `list_published_wiki_pages` | `{"project_id":1}` |
| `read_wiki_page` | `{"project_id":1,"page_id":7}` |
| `read_project_wiki` | `{"project_id":1,"page_id":1}` |
| `list_project_documents` | `{"project_id":1,"status":"pending","limit":10,"offset":0}` |
| `document_metadata` | `{"project_id":1,"document_id":8}` |
| `list_task_documents` | `{"project_id":1,"task_id":42}` |
| `search_knowledge` | `{"project_id":1,"q":"login","offset":0,"limit":5}` |
| `compare_document_versions` | `{"project_id":1,"document_id":8,"from_revision":1,"to_revision":2}` |
| `document_impact` | `{"project_id":1,"document_id":8}` |
| `knowledge_relations` | `{"project_id":1,"kind":"wiki","id":7}` |
| `overview_status` | `{"project_id":1}` |

Check `project.view_roster` before requesting a month. MCP and the assistant default to `effective=true`. Each managed member’s `working_days` contains day numbers after applying overrides to the Monday–Friday schedule. Pass `"effective":false` for overrides alone. REST `GET /api/projects/{project_id}/roster` still defaults to overrides alone.

Check `project.view_documents` and the audience of each document or publication. External MCP document and wiki calls require both global and project approval. The built-in assistant checks the project's `document_ai_enabled`, which defaults to `TASKLINE_DOCUMENT_MODEL_ENABLED` until an administrator changes it. Neither setting grants access. Check both JSON-RPC `error` and `result.isError` before using a response.

### Knowledge workflows

The assistant and MCP support up to **14 reads and 9 writes** for documents, wiki pages and the project overview. Check the current role and token restrictions before choosing a tool.

1. Find an upload with `list_project_documents` or `list_task_documents`. Check `document_metadata` for indexing status and retained versions. A file marked `storage_only` has no searchable text. Retry only failed indexing of supported current files.
2. Use `search_knowledge` for indexed passages, published wiki pages and the published overview. With `task_id`, it searches only linked documents. Check `errors` for partial results and `has_more` before paging. Use `revision` for reading and comparing indexed text. For a Markdown replacement, use the current `version_id` as `expected_current_version`. Check the audience first, as everyone-visible replacements are immediately accessible to guests.
3. Check `document_impact` for linked tasks, published pages and overview dependencies. Use `knowledge_relations` with `kind` set to `document`, `task` or `wiki` to follow visible links. Creating a task immediately shares its text with members. For an admin-only source, set `body.allow_member_visibility` to true only after separate approval of the task text.
4. To draft a wiki page from a document, supply both its ID and current revision. Updating replaces the draft, so preserve needed references and pass its latest `edit_version` as `expected_version`. On conflict, review the latest state before requesting approval again. Project administrators can request an overview suggestion and check `overview_status`. The wiki list pins the overview separately. Review and publish in Taskline.

Each example below is independent. The assistant requests approval. MCP requires a write token and top-level `confirm:true` only after the user approves that specific action. Tools cannot read private draft bodies, publish, reset the overview or change document visibility.

| MCP | `arguments` |
| --- | --- |
| `create_markdown_document` | `{"project_id":1,"body":{"title":"Plan","body":"# Login"},"confirm":true}` |
| `create_document_version_markdown` | `{"project_id":1,"document_id":8,"body":{"expected_current_version":51,"body":"# Updated plan"},"confirm":true}` |
| `link_document_task` | `{"project_id":1,"document_id":8,"task_id":42,"confirm":true}` |
| `unlink_document_task` | `{"project_id":1,"document_id":8,"task_id":42,"confirm":true}` |
| `create_task_from_document` | `{"project_id":1,"document_id":8,"body":{"title":"Review plan","source_revision":2},"confirm":true}` |
| `create_wiki_draft` | `{"project_id":1,"body":{"title":"Plan","body":"Review","source_document_id":8,"source_revision":2},"confirm":true}` |
| `wiki_draft_metadata` | `{"project_id":1,"page_id":7}` |
| `update_wiki_draft` | `{"project_id":1,"page_id":7,"body":{"title":"Plan","body":"Review [[document:8]] (v2)","expected_version":1},"confirm":true}` |
| `retry_document_index` | `{"project_id":1,"document_id":8,"version_id":51,"confirm":true}` |
| `regenerate_wiki` | `{"project_id":1,"confirm":true}` |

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

The right-hand chat panel opens alongside the project screen. The response includes `question` and executed `tools`. Without `request_key`, chat remains stateless and is still subject to the same rate and concurrency limits. To safely retry a request after a connection drops, supply an optional `request_key` of 8–64 letters, digits, `-` or `_`, unique per user for each new request. Reuse it only to retry the same request with the same project scope and payload. `GET /api/agent/history` returns stored status and results; saved evidence is checked again before replay. A mismatched retry returns HTTP 409. Requests made before the upgrade have no input fingerprint and cannot be retried with their old keys. Check history before repeating any change.

With a key, the server stores both turns. Match the assistant entry by `request_key` and check its `status` (`pending`, `done`, or `failed`). Approve a JSON mutation once with `POST /api/agent/history/{entry_id}/apply` and body `{"index": 0}`, using the proposal’s `history_index` when present. Attachment transfers remain client operations. Screen context can include visible and selected item IDs. Apply a returned `screen_action` only once while its originating view is still active. A reduction in project role can hide older history. Without a key, clients can save turns explicitly through `POST /api/agent/history?project_id=…` using role, content and source identifiers, omitting display fields `title`, `page` and `superseded`.

Responses contain `message`, `proposals` (method, path, body), and `receipts` (executed changes and HTTP results). Omitting the project ID uses the home scope. The default mode proposes changes. When an external agent explicitly sets `apply_changes: true`, it directly executes work API changes with the current user's permissions. Duplicate tool calls within the same request are reused. Each separate chat request is a new execution, so check POST results before retrying.

The agent reads input contracts for project, permission, member, task, schedule, relationship, comment, and attachment tools from OpenAPI. File transfer, token issuance and revocation, and logout are delegated to the client to keep files and credentials out of model responses. Registration and login use the existing authentication API. External agents can use `/api/openapi.json` and the existing REST API directly when configuring their own tools.

## Internal sign-in and member directory

See [Internal sign-in and directory integration](internal-directory.md) for SSO, the directory provider contract and a runnable example.
