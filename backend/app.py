import asyncio
import hashlib
import logging
import os
import re
import secrets
import sys
import threading
from datetime import date
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Annotated, Literal

import psycopg
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

# Modules such as identities and document_access are reached by the router modules through `main`.
if __package__:
    from . import bulk, jobs, totp, recurring, task_routes, project_relations, project_admin, project_labels, auth_routes, task_updates, agent_chat, task_files, roster, dashboards, account_recovery, directory_provider, document_access, document_storage, external_notifications, identities, lifecycle, notifications, ops, permissions, sso
    from .migrate import migrate
else:
    import account_recovery
    import recurring
    import task_routes
    import project_admin
    import project_relations
    import project_labels
    import auth_routes
    import task_updates
    import agent_chat
    import task_files
    import roster
    import dashboards
    import directory_provider
    import document_storage
    import document_access
    import identities
    import lifecycle
    import bulk
    import jobs
    import totp
    import external_notifications
    import notifications
    import ops
    import permissions
    import sso
    from migrate import migrate

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
Email = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=254)]
Password = Annotated[str, StringConstraints(min_length=8, max_length=128)]
ImportKey = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
TaskId = Annotated[int, Field(gt=0, le=9223372036854775807)]
Priority = Literal["normal", "high", "low"]
CommentText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
MAX_ATTACHMENT = 10 * 1024 * 1024
COOKIE = "taskline_session"
SESSION_SECONDS = 7 * 24 * 60 * 60


class Credentials(BaseModel):
    email: Email
    password: Password


class Registration(Credentials):
    name: Name
    signup_code: str = Field(default="", max_length=256)


class ProjectInput(BaseModel):
    public_intake: bool = False
    name: Name
    description: Description = ""


class TaskSchedule(BaseModel):
    planned_start: date | None = None
    due_date: date | None = None


class ScheduleUpdate(TaskSchedule):
    # Values the editor started from; when has_base is true the save fails with 409 if someone changed them first.
    has_base: bool = False
    base_planned_start: date | None = None
    base_due_date: date | None = None


class TaskKindChange(BaseModel):
    task_kind: Literal['task', 'group']
    base_kind: Literal['task', 'group']
    base_version: int = Field(ge=1)


class TaskFields(TaskSchedule):
    task_kind: Literal['task', 'group'] = 'task'

    @model_validator(mode="after")
    def valid_interval(self):
        if self.planned_start and self.due_date and self.planned_start > self.due_date:
            raise ValueError("The due date must be on or after the planned start date.")
        return self

    @model_validator(mode="after")
    def default_new_schedule(self):
        if self.task_kind == 'group':
            if self.planned_start or self.due_date or self.priority != 'normal':
                raise ValueError("Groups cannot have a schedule or priority.")
            return self
        if not self.model_fields_set.intersection({"planned_start", "due_date"}):
            self.planned_start = self.due_date = date.today()
        return self

    title: Name
    description: Description = ""
    priority: Priority = "normal"


class TaskInput(TaskFields):
    tag_ids: list[TaskId] = Field(default_factory=list)
    parent_id: TaskId | None = None


class ImportTask(TaskFields):
    key: ImportKey = Field(default_factory=lambda: secrets.token_hex(16))
    depth: int | None = Field(default=None, ge=0, lt=500)
    parent_key: ImportKey | None = None


class TaskImport(BaseModel):
    parent_id: TaskId | None = None
    tasks: list[ImportTask] = Field(min_length=1, max_length=500)


class TaskTransfer(BaseModel):
    destination_project_id: TaskId
    task_ids: list[TaskId] = Field(min_length=1, max_length=5000)


class ParentChange(BaseModel):
    parent_id: TaskId | None


class TaskAction(BaseModel):
    action: Literal["claim", "complete", "release", "reject", "reopen"]


class CommentInput(BaseModel):
    body: CommentText


class TokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: Literal["read", "write"] = "write"
    allowed_tools: list[Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,79}$")]] | None = Field(
        default=None, min_length=1, max_length=128,
    )


_pool = None
_pool_lock = threading.Lock()


def connect():
    """A database connection; pooled when TASKLINE_DB_POOL_SIZE is set to a positive number, time-limited in requests."""
    connection = _open_connection()
    return ops.limited(connection) if ops.in_request.get() else connection


def _open_connection():
    size = int(os.getenv("TASKLINE_DB_POOL_SIZE", "0") or 0)
    if size <= 0:
        return psycopg.connect(os.getenv("DATABASE_URL", ""), row_factory=dict_row)
    global _pool
    with _pool_lock:
        if _pool is None:
            from psycopg_pool import ConnectionPool
            _pool = ConnectionPool(os.getenv("DATABASE_URL", ""), min_size=1, max_size=size, kwargs={"row_factory": dict_row},
                                   timeout=float(os.getenv("TASKLINE_DB_POOL_TIMEOUT", "15")), open=True)
    return _pool.connection()


def purge_agent_history():
    with connect() as db:
        db.execute("DELETE FROM agent_history WHERE created_at < now() - interval '30 days'")
        db.execute("DELETE FROM agent_requests WHERE greatest(created_at,heartbeat_at) < now() - interval '1 hour'")
        db.execute("DELETE FROM agent_executions WHERE created_at < now() - interval '30 days'")
        ops.purge(db)


def heartbeat(name, interval, error=None):
    """Background loops report here; failures to record never disturb the loop."""
    try:
        ops.beat(connect, name, interval, error)
    except Exception:
        logging.getLogger(__name__).exception("Could not record a heartbeat for %s", name)


@asynccontextmanager
async def lifespan(_app):
    _app.state.sso_provider = sso.load_provider()
    _app.state.directory_provider = directory_provider.load_provider()
    with connect() as db:
        if os.getenv("TASKLINE_AUTO_MIGRATE", "true").lower() == "true":
            migrate(db)
        db.execute("DELETE FROM agent_history WHERE created_at < now() - interval '30 days'")
    background = jobs.start(sys.modules[__name__])
    try:
        yield
    finally:
        await jobs.stop(background)
        if _pool is not None:
            _pool.close()


app = FastAPI(lifespan=lifespan, title="Taskline API", docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
app.middleware("http")(ops.observe_requests)
app.add_middleware(SessionMiddleware, secret_key=os.getenv("TASKLINE_SSO_SESSION_SECRET") or secrets.token_urlsafe(32),
                   session_cookie="taskline_sso", max_age=600, same_site="lax",
                   https_only=os.getenv("COOKIE_SECURE", "").lower() == "true")


try:
    from .locale_messages import language, translate
except ImportError:
    from locale_messages import language, translate


@app.exception_handler(StarletteHTTPException)
async def localized_http_error(request: Request, exc: StarletteHTTPException):
    lang = language(request.headers.get("accept-language"))
    return JSONResponse({"detail": translate(exc.detail, lang)}, status_code=exc.status_code,
                        headers=exc.headers)


@app.exception_handler(psycopg.errors.QueryCanceled)
@app.exception_handler(psycopg.errors.LockNotAvailable)
async def database_too_slow(request: Request, exc: psycopg.Error):
    logging.getLogger(__name__).warning("Database limit reached in %s %s: %s", request.method,
                                        getattr(request.scope.get("route"), "path", "unmatched"), exc.diag.message_primary)
    detail = translate("The server is busy. Please try again shortly.", language(request.headers.get("accept-language")))
    return JSONResponse({"detail": detail}, status_code=503, headers={"Retry-After": "5"})


@app.exception_handler(RequestValidationError)
async def localized_validation_error(request: Request, exc: RequestValidationError):
    errors = exc.errors()
    lang = language(request.headers.get("accept-language"))
    if lang in ("ko", "ja"):
        for error in errors:
            message = error.get("msg", "")
            if message.startswith("Value error, "):
                error["msg"] = translate(message[len("Value error, "):], lang)
            else:
                # The field and error type remain available for clients and diagnostics.
                error["msg"] = "입력값을 확인하세요." if lang == "ko" else "入力内容を確認してください。"
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errors)})


def password_digest(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1).hex()


def token_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(db, response, user_id):
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM sessions WHERE expires_at <= now()")
    db.execute(
        "INSERT INTO sessions (token_hash, user_id) VALUES (%s, %s)",
        (token_digest(token), user_id),
    )
    response.set_cookie(
        COOKIE, token, max_age=SESSION_SECONDS, httponly=True, samesite="lax",
        secure=os.getenv("COOKIE_SECURE", "").lower() == "true",
    )


def session_user(request: Request):
    if "authorization" in request.headers:
        raise HTTPException(401, "Please sign in with a browser session.")
    token = request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "Please sign in.")
    with connect() as db:
        user = db.execute(
            """SELECT u.id, u.name, u.email, u.can_create, u.is_admin, u.is_viewer FROM sessions s JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = %s AND s.expires_at > now()""",
            (token_digest(token),),
        ).fetchone()
    if user is None:
        raise HTTPException(401, "Your session has expired.")
    return user


bearer = HTTPBearer(auto_error=False, scheme_name="TasklineToken")


def current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
):
    if "authorization" not in request.headers:
        return session_user(request)
    user = api_token_user(request, credentials)
    if user.get("token_scope", "write") == "read" and request.method not in ("GET", "HEAD", "OPTIONS"):
        raise HTTPException(403, "This API token is read-only.")
    allowed_tools = user.get("token_tools")
    if allowed_tools is not None:
        route = getattr(request.scope.get("route"), "path", None)
        project_id = request.path_params.get("project_id", "")
        tools = available_tools(request.app, user, int(project_id) if re.fullmatch(r"[0-9]{1,19}", project_id) else 0)
        if not any(name in allowed_tools and method == request.method and path == route
                   for name, (_, method, path) in tools.items()):
            raise HTTPException(403, "This operation is not allowed by the API token.")
    return {key: value for key, value in user.items() if key not in ("token_scope", "token_tools")}


def api_token_user(request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
    if credentials is not None:
        with connect() as db:
            user = db.execute(
                """SELECT u.id, u.name, u.email, u.can_create, u.is_admin, u.is_viewer,
                    t.scope AS token_scope, t.allowed_tools AS token_tools FROM api_tokens t JOIN users u ON u.id = t.user_id
                WHERE t.token_hash = %s AND t.expires_at > now()""",
                (token_digest(credentials.credentials),),
            ).fetchone()
        if user is not None:
            if COOKIE in request.cookies and (user.get("token_scope", "write") == "read" or user.get("token_tools") is not None):
                raise HTTPException(403, "Send the scoped API token without a browser session cookie.")
            return user
    raise HTTPException(401, "A valid API token is required.", headers={"WWW-Authenticate": "Bearer"})


User = Annotated[dict, Depends(current_user)]
SessionUser = Annotated[dict, Depends(session_user)]


class MemberInput(BaseModel):
    email: Email


class MemberRole(BaseModel):
    email: Email | None = None
    directory_key: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)] | None = None
    role: Literal["admin", "developer", "viewer", "requester"] = "developer"

    @model_validator(mode="after")
    def exactly_one_identity(self):
        if (self.email is None) == (self.directory_key is None):
            raise ValueError("Provide exactly one email or directory key.")
        return self


class DirectoryPerson(BaseModel):
    key: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]
    name: Name
    email: Email | None = None


class DirectoryDepartment(BaseModel):
    key: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]
    name: Name


class DirectoryPage(BaseModel):
    people: list[DirectoryPerson] = Field(max_length=50)
    departments: list[DirectoryDepartment] = Field(max_length=500)
    next_cursor: Annotated[str, StringConstraints(min_length=1, max_length=512)] | None = None


class DirectoryIdentity(BaseModel):
    issuer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]
    subject: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]
    name: Name
    email: Email


class ProjectAccess(BaseModel):
    public_intake: bool


class CreationPermission(MemberInput):
    allowed: bool


class ProjectFields(BaseModel):
    model_config = {"extra": "forbid"}
    name: Name | None = None
    description: Description | None = None
    public_intake: bool | None = None

    @model_validator(mode="after")
    def valid_fields(self):
        if not self.model_fields_set or any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Provide at least one non-null project field.")
        return self


class TaskText(BaseModel):
    title: Name
    description: Description
    base_title: Name | None = None
    base_description: str | None = None


def get_project(db, project_id, user, *, lock=False):
    db.execute("SELECT set_config('taskline.actor',%s,true)", (str(user["id"]),))
    query = "SELECT id, name, description, owner_id, public_intake, roster_enabled, documents_enabled, archived_at FROM projects WHERE id=%s"
    project = db.execute(query + (" FOR UPDATE" if lock else " FOR SHARE"), (project_id,)).fetchone()
    if not project:
        raise HTTPException(404, "Project not found.")
    access = db.execute("""SELECT taskline_project_role(%(project)s,%(actor)s) AS role,
                            coalesce(taskline_direct_project_role(%(project)s,%(actor)s)='admin', false) AS direct_admin""",
                        {"project": project_id, "actor": user["id"]}).fetchone()
    role = access["role"]
    if role is None:
        raise HTTPException(404, "Project not found.")
    project["role"] = role
    project["direct_admin"] = access["direct_admin"]
    project["archived"] = project.pop("archived_at") is not None
    project["can_manage_lifecycle"] = project["direct_admin"]
    # Archived users have the viewer write policy, but their read scope can be narrower.
    read_role = role
    if project["archived"]:
        read_role = db.execute("SELECT taskline_project_read_role(%s,%s) AS role",
                               (project_id, user["id"])).fetchone()["role"]
        project["requester_scope"] = read_role == "requester"
    db.execute("SELECT set_config('taskline.task_scope',%s,true)", ("own" if read_role == "requester" else "",))
    project["documents_available"] = document_storage.enabled()
    project["shared_documents_available"] = bool(project["documents_available"] and project.get("documents_enabled") and project["public_intake"])
    project["documents_enabled"] = bool(project["documents_available"] and project.get("documents_enabled") and read_role != "requester")
    return project


def require_manager(db, project_id, user, *, lock=True):
    project = get_project(db, project_id, user, lock=lock)
    if project["role"] != "admin":
        raise HTTPException(403, "Project administrator access is required.")
    return project


def require_direct_admin_for_self_grant(project, user, member_id, role):
    if member_id == user["id"] and role == "admin" and not project["direct_admin"]:
        raise HTTPException(403, "Direct project administrator access is required to grant yourself the administrator role.")


def configured_directory(request: Request):
    provider = getattr(request.app.state, "directory_provider", None)
    if provider is None:
        provider = directory_provider.load_provider()
        request.app.state.directory_provider = provider
    return provider


def scope_sql(project="t.project_id", task="t.id"):
    """Row filter for tasks the current actor may see; a no-op unless get_project marked a requester."""
    return (" AND (coalesce(current_setting('taskline.task_scope',true),'')<>'own' OR (" + project + "," + task
            + ") IN (SELECT project_id,id FROM taskline_own_tasks(nullif(current_setting('taskline.actor',true),'')::bigint)))")


def get_task(db, project_id, task_id):
    task = db.execute(
        "SELECT id, status, assignee_id, task_kind, kind_version, recurring_rule_id FROM tasks t WHERE project_id = %s AND id = %s" + scope_sql(),
        (project_id, task_id),
    ).fetchone()
    if task is None:
        raise HTTPException(404, "Task not found.")
    return task


def has_children(db, project_id, task_id):
    return db.execute(
        "SELECT 1 FROM tasks WHERE project_id = %s AND parent_id = %s LIMIT 1",
        (project_id, task_id),
    ).fetchone() is not None


def prepare_parent(db, project_id, parent_id):
    if parent_id is None:
        return
    parent = get_task(db, project_id, parent_id)
    if parent["task_kind"] == "group" or has_children(db, project_id, parent_id):
        return
    if parent["status"] == "doing":
        raise HTTPException(409, "Complete or release the active task first.")
    if parent["status"] == "rejected":
        raise HTTPException(409, "Children cannot be added to a rejected task.")
    db.execute("UPDATE tasks SET status = 'todo', manual_progress=0, assignee_id = NULL, started_at=NULL, ended_at=NULL WHERE id = %s", (parent_id,))


def refresh_due_dates(db, project_id):
    db.execute("SELECT taskline_refresh_due_dates(%s)", (project_id,))


def insert_task(db, project_id, parent_id, data, created_by=None):
    return db.execute(
        """INSERT INTO tasks (project_id, parent_id, title, description, priority, planned_start, due_date, sort_position, created_by, task_kind)
        VALUES (%s, %s, %s, %s, %s, %s, %s,(SELECT coalesce(max(sort_position),0)+1 FROM tasks WHERE project_id=%s),%s,%s) RETURNING id""",
        (project_id, parent_id, data.title, data.description, data.priority, data.planned_start, data.due_date, project_id, created_by, data.task_kind),
    ).fetchone()


def summarize(tasks):
    children = defaultdict(list)
    for task in tasks:
        children[task["parent_id"]].append(task)

    ordered = []
    stack = children[None][::-1]
    while stack:
        task = stack.pop()
        ordered.append(task)
        stack.extend(reversed(children[task["id"]]))

    # Pass sums and counts through groups. A normal branch contributes one
    # value to its parent regardless of how many tasks it contains.
    contributions = {}
    work_leaves = {}
    for task in reversed(ordered):
        subtasks = children[task["id"]]
        task["is_leaf"] = not subtasks
        group = task.get("task_kind") == "group"
        task["is_actionable"] = not group and not subtasks
        leaves = sum(work_leaves[c["id"]] for c in subtasks) if subtasks else int(not group)
        work_leaves[task["id"]] = leaves
        if subtasks or group:
            task["total"] = sum(child["total"] for child in subtasks)
            task["completed"] = sum(child["completed"] for child in subtasks)
            task["active"] = sum(child["active"] for child in subtasks)
            task["assignee_id"] = task["assignee_name"] = None
            task["started_at"] = min((c["started_at"] for c in subtasks if c["started_at"]), default=None)
            ends = [c["ended_at"] for c in subtasks if work_leaves[c["id"]]]
            task["ended_at"] = max(ends) if ends and all(ends) else None
            if not leaves:
                task["status"] = "todo"
            elif task["total"] == 0:
                task["status"] = "rejected"
            elif task["completed"] == task["total"]:
                task["status"] = "done"
            elif task["completed"] or task["active"]:
                task["status"] = "doing"
            else:
                task["status"] = "todo"
        else:
            task["total"] = int(task["status"] != "rejected")
            task["completed"] = int(task["status"] == "done")
            task["active"] = int(task["status"] == "doing")
        if subtasks or group:
            value = sum(contributions[c["id"]][0] for c in subtasks)
            weight = sum(contributions[c["id"]][1] for c in subtasks)
            task["progress"] = value / weight if weight else (None if group else 0)
            if group:
                contributions[task["id"]] = (value, weight)
        else:
            task["progress"] = 100 if task["status"] == "done" else task["manual_progress"] if task["status"] == "doing" else 0
        if not group:
            contributions[task["id"]] = (task["progress"], 1) if task["total"] else (0, 0)
        for key in ("comment_count", "attachment_count"):
            task[key] += sum(child[key] for child in subtasks)
        task["overdue"] = bool(task["due_date"] and task["due_date"] < date.today() and task["status"] in ("todo","doing"))

    roots = children[None]
    totals = {key: sum(root[key] for root in roots) for key in ("total", "completed", "active")}
    value = sum(contributions[root["id"]][0] for root in roots)
    weight = sum(contributions[root["id"]][1] for root in roots)
    totals["progress"] = round(value / weight, 1) if weight else 0
    # Keep derived times available until ordinary ancestors have aggregated
    # their children. Classification groups expose no execution dates.
    for task in ordered:
        if task.get("task_kind") == "group":
            task["started_at"] = task["ended_at"] = None
        if task["progress"] is not None:
            task["progress"] = round(task["progress"], 1)
    return ordered, totals


def lookup_task_rows(db, project_id, ids):
    """Calculate workspace-equivalent summaries in PostgreSQL for the requested page."""
    if not ids:
        return []
    rows = db.execute("""WITH RECURSIVE
        subtree(root_id,id) AS (
            SELECT id,id FROM tasks WHERE project_id=%s AND id=ANY(%s)
            UNION ALL SELECT s.root_id,t.id FROM subtree s JOIN tasks t ON t.parent_id=s.id
        ), nodes AS (SELECT DISTINCT id FROM subtree),
        leaves AS (
            SELECT t.id,t.parent_id,t.task_kind,t.status,t.manual_progress,t.started_at,t.ended_at
            FROM nodes n JOIN tasks t ON t.id=n.id
            WHERE NOT EXISTS (SELECT 1 FROM tasks c WHERE c.parent_id=t.id)
        ), leaf_up(id,leaf_id) AS (
            SELECT id,id FROM leaves
            UNION ALL SELECT p.id,u.leaf_id FROM leaf_up u JOIN tasks t ON t.id=u.id
                JOIN nodes p ON p.id=t.parent_id
        ), stats AS (
            SELECT u.id, count(*) FILTER (WHERE l.task_kind='task') AS work_leaves,
                count(*) FILTER (WHERE l.task_kind='task' AND l.status<>'rejected') AS total,
                count(*) FILTER (WHERE l.status='done') AS completed,
                count(*) FILTER (WHERE l.status='doing') AS active,
                min(l.started_at) AS started_at,
                CASE WHEN count(*) FILTER (WHERE l.ended_at IS NULL AND l.task_kind='task')=0 THEN max(l.ended_at) END AS ended_at
            FROM leaf_up u JOIN leaves l ON l.id=u.leaf_id GROUP BY u.id
        ), contributors(parent_id) AS (
            -- Each active ordinary branch contributes to its parent and
            -- through any intervening classification groups.
            SELECT t.parent_id FROM tasks t JOIN stats s ON s.id=t.id
            WHERE t.task_kind='task' AND s.total>0
            UNION ALL
            SELECT t.parent_id FROM contributors c JOIN tasks t ON t.id=c.parent_id
            JOIN nodes n ON n.id=t.id WHERE t.task_kind='group'
        ), child_counts AS (
            SELECT parent_id, count(*) AS active_children FROM contributors GROUP BY parent_id
        ), weights(root_id,id,weight) AS (
            SELECT id,id,1.0::double precision FROM tasks WHERE project_id=%s AND id=ANY(%s)
            UNION ALL
            SELECT w.root_id,t.id,w.weight/cc.active_children *
                CASE WHEN t.task_kind='group' THEN nested.active_children ELSE 1 END FROM weights w
            JOIN child_counts cc ON cc.parent_id=w.id JOIN tasks t ON t.parent_id=w.id
            JOIN stats s ON s.id=t.id AND s.total>0
            LEFT JOIN child_counts nested ON nested.parent_id=t.id
        ), progress AS (
            SELECT w.root_id, sum(w.weight * CASE WHEN l.status='done' THEN 100
                WHEN l.status='doing' THEN l.manual_progress ELSE 0 END) AS value
            FROM weights w JOIN leaves l ON l.id=w.id GROUP BY w.root_id
        ), counts AS (
            SELECT s.root_id, sum((SELECT count(*) FROM task_comments c WHERE c.task_id=s.id)) AS comment_count,
                sum((SELECT count(*) FROM task_attachments a WHERE a.task_id=s.id)) AS attachment_count
            FROM subtree s GROUP BY s.root_id
        )
        SELECT t.id,t.parent_id,t.title,t.description,t.priority,t.group_hue,t.manual_progress,t.sort_position,
            t.planned_start,t.due_date,t.task_kind,t.kind_version,t.recurring_rule_id,
            NOT EXISTS (SELECT 1 FROM tasks c WHERE c.parent_id=t.id) AS is_leaf,
            CASE WHEN ns.work_leaves=0 THEN 'todo' WHEN ns.total=0 THEN 'rejected' WHEN ns.completed=ns.total THEN 'done'
                 WHEN ns.completed>0 OR ns.active>0 THEN 'doing' ELSE 'todo' END AS status,
            CASE WHEN NOT EXISTS (SELECT 1 FROM tasks c WHERE c.parent_id=t.id) THEN t.assignee_id END AS assignee_id,
            CASE WHEN NOT EXISTS (SELECT 1 FROM tasks c WHERE c.parent_id=t.id) THEN u.name END AS assignee_name,
            ns.total,ns.completed,ns.active,
            CASE WHEN t.task_kind='task' THEN ns.started_at END AS started_at,
            CASE WHEN t.task_kind='task' THEN ns.ended_at END AS ended_at,
            coalesce(p.value,0) AS progress,c.comment_count,c.attachment_count,
            ARRAY(SELECT tag_id FROM task_tags tt WHERE tt.task_id=t.id ORDER BY tag_id) AS tag_ids
        FROM tasks t JOIN stats ns ON ns.id=t.id JOIN counts c ON c.root_id=t.id
        LEFT JOIN progress p ON p.root_id=t.id LEFT JOIN users u ON u.id=t.assignee_id
        WHERE t.project_id=%s AND t.id=ANY(%s)""" + scope_sql() + "", (project_id, ids, project_id, ids, project_id, ids)).fetchall()
    by_id = {row['id']: row for row in rows}
    links = defaultdict(list)
    for edge in db.execute("""SELECT r.first_id,r.second_id FROM task_relations r WHERE r.project_id=%s
            AND (r.first_id=ANY(%s) OR r.second_id=ANY(%s))
            AND EXISTS (SELECT 1 FROM tasks t WHERE t.id=r.first_id AND t.project_id=r.project_id""" + scope_sql() + """)
            AND EXISTS (SELECT 1 FROM tasks t WHERE t.id=r.second_id AND t.project_id=r.project_id""" + scope_sql() + """)
            ORDER BY r.first_id,r.second_id""", (project_id, ids, ids)):
        links[edge['first_id']].append(edge['second_id'])
        links[edge['second_id']].append(edge['first_id'])
    for row in rows:
        row['is_actionable'] = row['is_leaf'] and row['task_kind'] == 'task'
        row['progress'] = None if row['task_kind'] == 'group' and not row['total'] else round(row['progress'], 1)
        row['related_ids'] = links[row['id']]
        row['overdue'] = bool(row['due_date'] and row['due_date'] < date.today() and row['status'] in ('todo', 'doing'))
    return [by_id[task_id] for task_id in ids if task_id in by_id]


def require_task_creator(project, parent_id, task_kind="task"):
    if not permissions.can_create_task(project["role"]):
        raise HTTPException(403, "Project requester access is required to create tasks.")
    if task_kind == "group" and not permissions.can_edit(project["role"]):
        raise HTTPException(403, "Project developer access is required to create groups.")
    if project["role"] == "requester" and parent_id is not None:
        raise HTTPException(403, "Public submissions must be top-level tasks.")


def create_task_in_db(db, project_id, data, project, user_id=None):
    require_task_creator(project, data.parent_id, data.task_kind)
    prepare_parent(db, project_id, data.parent_id)
    task = insert_task(db, project_id, data.parent_id, data, user_id)
    if project["role"] == "requester":
        notifications.notify_project_managers(db, project_id, "request_created", actor_id=user_id, task_id=task["id"], title=data.title)
    refresh_due_dates(db, project_id)
    if data.tag_ids:
        tag_ids = set(data.tag_ids)
        result = db.execute("""INSERT INTO task_tags(project_id,task_id,tag_id)
            SELECT project_id,%s,id FROM project_tags WHERE project_id=%s AND id=ANY(%s)""",
            (task["id"], project_id, list(tag_ids)))
        if result.rowcount != len(tag_ids):
            raise HTTPException(422, "Select tags registered in this project.")
    return task


def order_import(tasks):
    if any(task.depth is not None for task in tasks):
        if any(task.parent_key is not None for task in tasks):
            raise HTTPException(422, "depth and parent_key cannot be used together in the same file.")
        ancestors = []
        resolved = []
        for row, task in enumerate(tasks, 1):
            depth = task.depth or 0
            if depth > len(ancestors):
                raise HTTPException(422, f"No parent task exists for the depth in data row {row}.")
            del ancestors[depth:]
            resolved.append(task.model_copy(update={"parent_key": ancestors[-1] if ancestors else None}))
            ancestors.append(task.key)
        tasks = resolved
    by_key = {task.key: task for task in tasks}
    if len(by_key) != len(tasks):
        raise HTTPException(422, "The import file contains duplicate keys.")

    children = defaultdict(list)
    for task in tasks:
        if task.parent_key is not None and task.parent_key not in by_key:
            raise HTTPException(422, f"Parent task key not found: {task.parent_key}.")
        children[task.parent_key].append(task)

    queue = deque(children[None])
    ordered = []
    while queue:
        task = queue.popleft()
        ordered.append(task)
        queue.extend(children[task.key])
    if len(ordered) != len(tasks):
        raise HTTPException(422, "The task hierarchy contains a cycle.")
    return ordered


def require_task_editor(db, project_id, user):
    if not permissions.can_edit(get_project(db, project_id, user, lock=True)["role"]):
        raise HTTPException(403, "Project developer access is required.")


def require_participant(db, project_id, user):
    project = get_project(db, project_id, user)
    if not permissions.can_participate(project["role"]):
        raise HTTPException(403, "Read-only viewers cannot comment or attach files.")
    return project


def task_transfer_plan(db, project_id, data, user):
    destination = data.destination_project_id
    if destination == project_id:
        raise HTTPException(422, "Select a different destination project.")
    selected = sorted(set(data.task_ids))
    # Acquire the same project locks for previews and execution.
    for pid in sorted((project_id, destination)):
        require_task_editor(db, pid, user)
    existing = db.execute("SELECT id FROM tasks WHERE project_id=%s AND id=ANY(%s)",
                          (project_id, selected)).fetchall()
    if len(existing) != len(selected):
        raise HTTPException(404, "Task not found.")
    rows = db.execute("""WITH RECURSIVE moving AS (
            SELECT id, parent_id FROM tasks WHERE project_id=%s AND id=ANY(%s)
            UNION
            SELECT t.id, t.parent_id FROM tasks t JOIN moving m ON t.parent_id=m.id
            WHERE t.project_id=%s
        ) SELECT id, parent_id FROM moving""", (project_id, selected, project_id)).fetchall()
    ids = sorted(row["id"] for row in rows)
    ids_set = set(ids)
    old_parents = sorted({row["parent_id"] for row in rows
                          if row["parent_id"] is not None and row["parent_id"] not in ids_set})
    return ids, old_parents


def read_attachment(file):
    filename = re.split(r"[/\\]", file.filename or "")[-1].strip()
    if not filename or len(filename) > 255 or any(ord(char) < 32 for char in filename):
        raise HTTPException(422, "Please check the attachment name.")
    content = file.file.read(MAX_ATTACHMENT + 1)
    if not content or len(content) > MAX_ATTACHMENT:
        raise HTTPException(422, "Attachments must be between 1 byte and 10 MB.")
    return filename, content


def attachments_external():
    return os.getenv("TASKLINE_ATTACHMENTS_EXTERNAL", "").lower() == "true"


def check_attachment_access(project_id, task_id, user):
    """Refuse callers who may not attach to this task before any object is uploaded."""
    if attachments_external():
        with connect() as db:
            require_participant(db, project_id, user)
            get_task(db, project_id, task_id)


def check_task_creation_access(project_id, data, user):
    if attachments_external():
        with connect() as db:
            require_task_creator(get_project(db, project_id, user), data.parent_id, data.task_kind)


def stage_attachment(content):
    """Return (content, storage_key, head) for an INSERT/UPDATE; external objects are queued for cleanup until committed."""
    if not attachments_external():
        return content, None, None
    key = "attachments/" + secrets.token_hex(24)
    with connect() as db:  # separate transaction: survives a rollback of the caller's work
        db.execute("INSERT INTO document_object_cleanup(storage_key,available_at) VALUES(%s,now()+interval '1 hour')", (key,))
    try:
        document_storage.put(key, content)
    except Exception:
        logging.getLogger(__name__).exception("Attachment upload to object storage failed")
        raise HTTPException(503, "Attachment storage is unavailable.")
    return None, key, content[:12]


def commit_attachment(db, key):
    if key:
        db.execute("DELETE FROM document_object_cleanup WHERE storage_key=%s", (key,))


def attachment_bytes(row):
    if row["content"] is not None:
        return bytes(row["content"])
    try:
        return document_storage.get(row["storage_key"])
    except Exception:
        logging.getLogger(__name__).exception("Attachment object could not be read")
        raise HTTPException(503, "Attachment storage is unavailable.")


if __package__:
    from . import agent, mcp_service
else:
    import agent
    import mcp_service


def available_tools(application, user, project_id=None):
    document_mode = False
    if document_storage.enabled():
        with connect() as db:
            document_mode = document_ai.mcp_enabled(db, project_id)
    return mcp_service.external_tools(application, user, agent.catalog, document_mode=document_mode)


@app.post("/api/mcp", tags=["MCP"], summary="Taskline MCP · Streamable HTTP")
async def external_mcp(request: Request, user: Annotated[dict, Depends(api_token_user)]):
    return await mcp_service.handle(request, user, available_tools)


@app.get("/api/agent/status")
def agent_status(user: User, project_id: TaskId | None = None):
    config = agent.status()
    role = permissions = None
    documents = False
    if project_id is not None:
        caps = project_capabilities(project_id, user)
        role, permissions = caps["role"], caps["project"]
        documents = bool(permissions["view_documents"] and caps["document_ai_enabled"])
    offered = agent.catalog(app, user, project_id, role, permissions, document_mode=documents) if config["enabled"] else {}
    return {**config, "document_access": bool(documents and config["enabled"]),
            "tool_count": len(offered), "tools": sorted(offered)}


# Re-exported for the agent_chat module, which reads them from this module.
if __package__:
    from .document_citations import EvidenceSource, valid_sources
else:
    from document_citations import EvidenceSource, valid_sources


# Register static search routes before the dynamic document ID route.
if __package__:
    from . import document_search, document_sharing, document_wiki, documents, wiki_images, wiki_pages
else:
    import document_search
    import document_sharing
    import document_wiki
    import wiki_images
    import wiki_pages
    import documents

if __package__:
    from . import agent_executions, document_ai, knowledge_relations, knowledge_tools, knowledge_writes, project_report
else:
    import agent_executions
    import document_ai
    import knowledge_relations
    import knowledge_tools
    import knowledge_writes
    import project_report

app.include_router(agent_executions.router_for(sys.modules[__name__]))
app.include_router(project_report.router_for(sys.modules[__name__]))
app.include_router(document_ai.router_for(sys.modules[__name__]))
app.include_router(knowledge_writes.router_for(sys.modules[__name__]))
document_search.install_document_search(app)
app.include_router(document_sharing.router_for(sys.modules[__name__]))
document_routes = APIRouter()
list_documents = documents.install_documents(document_routes, connect, User)
app.include_router(knowledge_tools.router_for(sys.modules[__name__], list_documents))
app.include_router(knowledge_relations.router_for(sys.modules[__name__]))
app.include_router(document_routes)
app.include_router(document_wiki.router_for(sys.modules[__name__]))

app.include_router(wiki_images.router_for(sys.modules[__name__]))
app.include_router(wiki_pages.router_for(sys.modules[__name__]))
app.include_router(notifications.router_for(sys.modules[__name__]))
app.include_router(external_notifications.router_for(sys.modules[__name__]))
app.include_router(lifecycle.router_for(sys.modules[__name__]))
app.include_router(account_recovery.router_for(sys.modules[__name__]))
app.include_router(dashboards.router_for(sys.modules[__name__]))
app.include_router(roster.router_for(sys.modules[__name__]))
app.include_router(task_files.router_for(sys.modules[__name__]))
app.include_router(agent_chat.router_for(sys.modules[__name__]))
app.include_router(task_updates.router_for(sys.modules[__name__]))
app.include_router(auth_routes.router_for(sys.modules[__name__]))
app.include_router(project_relations.router_for(sys.modules[__name__]))
app.include_router(project_admin.router_for(sys.modules[__name__]))
app.include_router(project_labels.router_for(sys.modules[__name__]))
app.include_router(task_routes.router_for(sys.modules[__name__]))
app.include_router(recurring.router_for(sys.modules[__name__]))
app.include_router(bulk.router_for(sys.modules[__name__]))
app.include_router(totp.router_for(sys.modules[__name__]))
