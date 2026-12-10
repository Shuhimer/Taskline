import asyncio
import hashlib
import io
import json
import logging
import warnings
import os
import re
import secrets
import sys
import threading
import time
from datetime import date
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Annotated, Literal
from urllib.parse import quote

import psycopg
from PIL import Image, ImageOps, UnidentifiedImageError
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from pydantic import BaseModel, Field, StringConstraints, ValidationError, model_validator

if __package__:
    from . import account_recovery, directory_provider, document_access, document_storage, identities, lifecycle, notifications, ops, permissions, sso
    from .migrate import migrate
else:
    import account_recovery
    import directory_provider
    import document_storage
    import document_access
    import identities
    import lifecycle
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


class TaskFields(TaskSchedule):
    @model_validator(mode="after")
    def valid_interval(self):
        if self.planned_start and self.due_date and self.planned_start > self.due_date:
            raise ValueError("The due date must be on or after the planned start date.")
        return self

    @model_validator(mode="after")
    def default_new_schedule(self):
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
    pass


_pool = None
_pool_lock = threading.Lock()


def connect():
    """A database connection; pooled when TASKLINE_DB_POOL_SIZE is set to a positive number."""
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
        ops.purge(db)


async def agent_history_cleanup():
    while True:
        await asyncio.sleep(3600)
        try:
            await asyncio.to_thread(purge_agent_history)
        except Exception:
            logging.getLogger(__name__).exception("Failed to purge expired agent history")


@asynccontextmanager
async def lifespan(_app):
    _app.state.sso_provider = sso.load_provider()
    _app.state.directory_provider = directory_provider.load_provider()
    with connect() as db:
        if os.getenv("TASKLINE_AUTO_MIGRATE", "true").lower() == "true":
            migrate(db)
        db.execute("DELETE FROM agent_history WHERE created_at < now() - interval '30 days'")
    cleanup = asyncio.create_task(agent_history_cleanup())
    reminders = asyncio.create_task(notifications.reminder_loop(connect))
    try:
        yield
    finally:
        for background in (cleanup, reminders):
            background.cancel()
            try:
                await background
            except asyncio.CancelledError:
                pass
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
    return api_token_user(credentials)


def api_token_user(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
    if credentials is not None:
        with connect() as db:
            user = db.execute(
                """SELECT u.id, u.name, u.email, u.can_create, u.is_admin, u.is_viewer FROM api_tokens t JOIN users u ON u.id = t.user_id
                WHERE t.token_hash = %s AND t.expires_at > now()""",
                (token_digest(credentials.credentials),),
            ).fetchone()
        if user is not None:
            return user
    raise HTTPException(401, "A valid API token is required.", headers={"WWW-Authenticate": "Bearer"})


User = Annotated[dict, Depends(current_user)]
SessionUser = Annotated[dict, Depends(session_user)]


@app.get("/api/health")
def health():
    with connect() as db:
        db.execute("SELECT 1")
    return {"status": "ok"}


@app.get("/api/auth/config")
def auth_config():
    return {"auth_mode": sso.auth_mode(), "signup_code_required": bool(os.getenv("SIGNUP_CODE"))}


@app.post("/api/auth/register", status_code=201)
def register(data: Registration, response: Response, request: Request):
    if sso.auth_mode() != "local":
        raise HTTPException(404, "Local sign-in is unavailable.")
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", data.email):
        raise HTTPException(422, "Please check the email address.")
    signup_code = os.getenv("SIGNUP_CODE")
    if signup_code and not secrets.compare_digest(signup_code.encode(), data.signup_code.encode()):
        raise HTTPException(403, "The signup code is invalid.")
    salt = secrets.token_bytes(16)
    stored = salt.hex() + ":" + password_digest(data.password, salt)
    with connect() as db:
        ops.check_register_allowed(db, ops.client_ip(request))
    try:
        with connect() as db:
            user = db.execute(
                "INSERT INTO users (name, email, password_hash) VALUES (%s, %s, %s) RETURNING id, name, email, can_create, is_admin, is_viewer",
                (data.name, data.email, stored),
            ).fetchone()
            start_session(db, response, user["id"])
    except UniqueViolation:
        raise HTTPException(409, "This email address is already registered.") from None
    return user


@app.post("/api/auth/login")
def login(data: Credentials, response: Response, request: Request):
    if sso.auth_mode() != "local":
        raise HTTPException(404, "Local sign-in is unavailable.")
    ip = ops.client_ip(request)
    with connect() as db:
        ops.check_login_allowed(db, data.email, ip)
    with connect() as db:
        user = db.execute(
            "SELECT id, name, email, password_hash, can_create, is_admin, is_viewer FROM users WHERE email = %s", (data.email,)
        ).fetchone()
        stored = user.pop("password_hash", None) if user else None
        salt, digest = stored.split(":") if stored else ("00" * 16, "0" * 128)
        matches = secrets.compare_digest(password_digest(data.password, bytes.fromhex(salt)), digest)
        if user is None or not stored or not matches:
            ops.record_login(db, data.email, ip, False)
            db.commit()
            raise HTTPException(401, "Please check your email address or password.")
        ops.record_login(db, data.email, ip, True)
        start_session(db, response, user["id"])
    return user


@app.get("/api/auth/sso/start")
async def sso_start(request: Request):
    provider = getattr(request.app.state, "sso_provider", None)
    if sso.auth_mode() == "local" or provider is None:
        raise HTTPException(404, "SSO is unavailable.")
    try:
        return await provider.start(request)
    except Exception:
        logging.getLogger(__name__).exception("SSO authorization failed")
        raise HTTPException(502, "SSO authorization failed.") from None


@app.get("/api/auth/sso/callback")
async def sso_callback(request: Request):
    provider = getattr(request.app.state, "sso_provider", None)
    if sso.auth_mode() == "local" or provider is None:
        raise HTTPException(404, "SSO is unavailable.")
    try:
        profile = await provider.callback(request)
    except Exception:
        logging.getLogger(__name__).warning("SSO callback rejected")
        raise HTTPException(401, "SSO sign-in failed.") from None
    response = RedirectResponse(url="/", status_code=303, headers={"Cache-Control": "no-store"})
    with connect() as db:
        user = identities.resolve_identity(db, profile["issuer"], profile["subject"], profile["name"], profile["email"])
        start_session(db, response, user["id"])
    return response


@app.get("/api/auth/me")
def me(user: User):
    return user


@app.post("/api/auth/logout", status_code=204)
def logout(request: Request):
    token = request.cookies.get(COOKIE)
    if token:
        with connect() as db:
            db.execute("DELETE FROM sessions WHERE token_hash = %s", (token_digest(token),))
    response = Response(status_code=204)
    response.delete_cookie(COOKIE)
    return response


@app.get("/api/auth/token")
def token_status(user: SessionUser):
    with connect() as db:
        token = db.execute(
            "SELECT expires_at FROM api_tokens WHERE user_id = %s AND expires_at > now()",
            (user["id"],),
        ).fetchone()
    return {"expires_at": token["expires_at"] if token else None}


@app.post("/api/auth/token", status_code=201)
def issue_token(_data: TokenRequest, user: SessionUser, response: Response):
    token = "tl_" + secrets.token_urlsafe(32)
    with connect() as db:
        saved = db.execute(
            """INSERT INTO api_tokens (user_id, token_hash) VALUES (%s, %s)
            ON CONFLICT (user_id) DO UPDATE SET
                token_hash = EXCLUDED.token_hash, expires_at = EXCLUDED.expires_at
            RETURNING expires_at""",
            (user["id"], token_digest(token)),
        ).fetchone()
    response.headers["Cache-Control"] = "no-store"
    return {"token": token, "expires_at": saved["expires_at"]}


@app.delete("/api/auth/token", status_code=204)
def revoke_token(user: SessionUser):
    with connect() as db:
        db.execute("DELETE FROM api_tokens WHERE user_id = %s", (user["id"],))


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


@app.get("/api/admin/project-creation")
def list_creators(user: User):
    if not user["is_admin"]:
        raise HTTPException(403, "Administrator access is required.")
    with connect() as db:
        return db.execute("SELECT name, email, is_admin, can_create, is_viewer FROM users WHERE is_admin OR can_create OR is_viewer ORDER BY name, id").fetchall()


@app.put("/api/admin/administrators")
def administrator_permission(data: CreationPermission, user: User):
    with connect() as db:
        # Serialize administrator changes before checking the actor and remaining admins.
        db.execute("SELECT pg_advisory_xact_lock(78516432)")
        actor = db.execute("SELECT is_admin FROM users WHERE id=%s", (user["id"],)).fetchone()
        if not actor or not actor["is_admin"]:
            raise HTTPException(403, "System administrator access is required.")
        target = db.execute("SELECT id, is_admin FROM users WHERE email=%s FOR UPDATE", (data.email,)).fetchone()
        if not target:
            raise HTTPException(404, "The registered account was not found.")
        if target["is_admin"] and not data.allowed and not db.execute(
            "SELECT 1 FROM users WHERE is_admin AND id<>%s LIMIT 1", (target["id"],)
        ).fetchone():
            raise HTTPException(409, "The last system administrator cannot be removed.")
        ops.audit(db, user["id"], "system_admin_granted" if data.allowed else "system_admin_revoked", target_user_id=target["id"])
        return db.execute("UPDATE users SET is_admin=%s WHERE id=%s RETURNING id, name, is_admin",
                          (data.allowed, target["id"])).fetchone()


@app.put("/api/admin/viewers")
def viewer_permission(data: CreationPermission, user: User):
    """Grant or revoke integrated read-only access to every project."""
    if not user["is_admin"]:
        raise HTTPException(403, "System administrator access is required.")
    with connect() as db:
        account = db.execute("UPDATE users SET is_viewer=%s WHERE email=%s RETURNING id, name, is_viewer",
                             (data.allowed, data.email)).fetchone()
        if not account:
            raise HTTPException(404, "The registered account was not found.")
        ops.audit(db, user["id"], "integrated_viewer_granted" if data.allowed else "integrated_viewer_revoked", target_user_id=account["id"])
        return account


@app.put("/api/admin/project-creation")
def creation_permission(data: CreationPermission, user: User):
    if not user["is_admin"]:
        raise HTTPException(403, "Administrator access is required.")
    with connect() as db:
        if not data.allowed and db.execute("SELECT 1 FROM users WHERE email=%s AND is_admin", (data.email,)).fetchone():
            raise HTTPException(409, "System administrators can always create projects.")
        account = db.execute("UPDATE users SET can_create = %s WHERE email = %s RETURNING id, name, can_create",
                             (data.allowed, data.email)).fetchone()
        if not account:
            raise HTTPException(404, "The registered account was not found.")
        ops.audit(db, user["id"], "project_creator_granted" if data.allowed else "project_creator_revoked", target_user_id=account["id"])
        return account


@app.get("/api/projects")
def projects(user: User):
    with connect() as db:
        return db.execute("""SELECT p.id, p.name, p.description, p.owner_id, p.public_intake, p.archived_at,
            r.role, counts.leaf_count, counts.todo, counts.doing
            FROM projects p LEFT JOIN project_visits v ON v.project_id=p.id AND v.user_id=%s
            CROSS JOIN LATERAL (SELECT taskline_project_role(p.id,%s) AS role) r
            CROSS JOIN LATERAL (
                SELECT count(*) AS leaf_count, count(*) FILTER (WHERE t.status='todo') AS todo,
                    count(*) FILTER (WHERE t.status='doing') AS doing
                FROM tasks t WHERE t.project_id=p.id AND NOT EXISTS
                    (SELECT 1 FROM tasks c WHERE c.project_id=p.id AND c.parent_id=t.id)
                    AND (r.role<>'requester' OR taskline_requester_can_see(p.id,t.id,%s))
            ) counts
            WHERE r.role IS NOT NULL
            ORDER BY v.visited_at DESC NULLS LAST,p.id""", (user["id"], user["id"], user["id"])).fetchall()


@app.put("/api/projects/{project_id}/settings", status_code=204)
def project_settings(project_id: TaskId, data: ProjectInput, user: User):
    with connect() as db:
        require_manager(db, project_id, user)
        db.execute("UPDATE projects SET name=%s, description=%s, public_intake=%s WHERE id=%s",
                   (data.name, data.description, data.public_intake, project_id))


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


@app.patch("/api/projects/{project_id}/settings", status_code=204)
def update_project_fields(project_id: TaskId, data: ProjectFields, user: User):
    fields = data.model_dump(exclude_unset=True)
    with connect() as db:
        require_manager(db, project_id, user)
        db.execute("UPDATE projects SET " + ", ".join(f"{name}=%s" for name in fields) + " WHERE id=%s",
                   (*fields.values(), project_id))


class TaskText(BaseModel):
    title: Name
    description: Description


@app.put("/api/projects/{project_id}/tasks/{task_id}/text", status_code=204)
def edit_task_text(project_id: TaskId, task_id: TaskId, data: TaskText, user: User):
    with connect() as db:
        require_task_editor(db, project_id, user)
        get_task(db, project_id, task_id)
        db.execute("UPDATE tasks SET title=%s, description=%s WHERE id=%s",
                   (data.title, data.description, task_id))


@app.post("/api/projects", status_code=201)
def create_project(data: ProjectInput, user: User):
    if not (user["is_admin"] or user["can_create"]):
        raise HTTPException(403, "Permission to create projects is required.")
    with connect() as db:
        project = db.execute(
            "INSERT INTO projects (name, description, owner_id, public_intake) VALUES (%s, %s, %s, %s) RETURNING id, name, description, owner_id, public_intake",
            (data.name, data.description, user["id"], data.public_intake),
        ).fetchone()
        db.execute("INSERT INTO project_members (project_id,user_id,role) VALUES (%s, %s, 'admin')", (project["id"], user["id"]))
        return project


def get_project(db, project_id, user, *, lock=False):
    db.execute("SELECT set_config('taskline.actor',%s,true)", (str(user["id"]),))
    query = "SELECT id, name, description, owner_id, public_intake, roster_enabled, documents_enabled, archived_at FROM projects WHERE id=%s"
    project = db.execute(query + (" FOR UPDATE" if lock else " FOR SHARE"), (project_id,)).fetchone()
    role = db.execute("SELECT taskline_project_role(%s,%s) AS role", (project_id, user["id"])).fetchone()["role"] if project else None
    if not project or role is None:
        raise HTTPException(404, "Project not found.")
    project["role"] = role
    project["archived"] = project.pop("archived_at") is not None
    # An archived project is read-only for every role; only its owner or administrators may restore it.
    project["can_manage_lifecycle"] = role == "admin" if not project["archived"] else bool(
        user.get("is_admin") or project["owner_id"] == user["id"] or db.execute(
            "SELECT 1 FROM project_members WHERE project_id=%s AND user_id=%s AND role='admin'", (project_id, user["id"])).fetchone())
    # Requesters are limited to their own tasks; get_task and listings read this setting.
    db.execute("SELECT set_config('taskline.task_scope',%s,true)", ("own" if role == "requester" else "",))
    project["documents_available"] = document_storage.enabled()
    project["shared_documents_available"] = bool(project["documents_available"] and project.get("documents_enabled") and project["public_intake"])
    project["documents_enabled"] = bool(project["documents_available"] and project.get("documents_enabled") and role != "requester")
    return project


@app.get("/api/projects/{project_id}/capabilities", tags=["Projects"],
         summary="Inspect the current user's project and task capabilities")
def project_capabilities(project_id: TaskId, user: User, task_id: TaskId | None = None,
                         roster_target_id: TaskId | None = None):
    """Report current permission and state checks; mutation endpoints remain authoritative."""
    with connect() as db:
        project = get_project(db, project_id, user)
        role = project["role"]
        editor = permissions.can_edit(role)
        manager = role == "admin"
        owner = project["owner_id"] == user["id"]
        own_roster = None
        if project["roster_enabled"] and editor:
            own_roster = db.execute("""SELECT u.roster_managed FROM users u JOIN project_members m
                ON m.user_id=u.id WHERE m.project_id=%s AND u.id=%s""",
                (project_id, user["id"])).fetchone()
        result = {
            "project_id": project_id, "role": project["role"],
            "is_owner": owner, "is_system_admin": bool(user["is_admin"]),
            "project": {
                "view": True, "create_top_level_task": permissions.can_create_task(role),
                "view_all_tasks": permissions.sees_all_tasks(role),
                "create_subtask": editor, "import_under_existing_parent": editor,
                "edit_tasks": editor, "transfer_tasks": editor,
                "manage_settings_members_tags": manager,
                "transfer_ownership": bool(owner or user["is_admin"]),
                "view_roster": bool(project["roster_enabled"] and permissions.sees_all_tasks(role)),
                "view_documents": bool(project.get("documents_enabled") or project.get("shared_documents_available")),
                "edit_own_roster": bool(own_roster and own_roster["roster_managed"]),
                "edit_other_members_roster": bool(project["roster_enabled"] and manager),
                "comment_and_attach": permissions.can_participate(role),
            },
        }
        if task_id is not None:
            task = get_task(db, project_id, task_id)
            leaf = not has_children(db, project_id, task_id)
            if not leaf:
                task = lookup_task_rows(db, project_id, [task_id])[0]
            status, mine = task["status"], task["assignee_id"] == user["id"]
            result["task"] = {
                "id": task_id, "status": status, "is_leaf": leaf,
                "assigned_to_me": mine,
                "actions": {
                    "edit_text_schedule_tags_relationships": editor,
                    "add_child": editor and (not leaf or status not in ("doing", "rejected")),
                    "schedule_due_date_is_derived": not leaf,
                    "transfer": editor,
                    "claim": editor and leaf and (status == "todo" or (status == "doing" and mine)),
                    "complete": editor and leaf and mine and status in ("doing", "done"),
                    "reject": editor and leaf and (status in ("todo", "rejected") or (status == "doing" and mine)),
                    "release": editor and leaf and (status == "todo" or (status == "doing" and mine)),
                    "reopen": editor and leaf and status in ("todo", "done", "rejected"),
                    "set_progress": editor and leaf and mine and status == "doing",
                    "reassign": manager and leaf and status == "doing",
                    "delete": manager and leaf and status in ("done", "rejected"),
                    "comment_and_attach": permissions.can_participate(role),
                },
            }
        if roster_target_id is not None:
            member = db.execute("""SELECT u.roster_managed FROM users u JOIN project_members m
                ON m.user_id=u.id WHERE m.project_id=%s AND u.id=%s""",
                (project_id, roster_target_id)).fetchone()
            permitted = bool(project["roster_enabled"] and member and
                             (manager or (editor and roster_target_id == user["id"])))
            result["roster_target"] = {
                "user_id": roster_target_id, "is_member": bool(member),
                "managed": bool(member and member["roster_managed"]),
                "change_managed": permitted,
                "edit_schedule": bool(permitted and member["roster_managed"]),
            }
        return result


@app.get("/api/projects/{project_id}/transfer-destinations", tags=["Projects"],
         summary="List visible projects and transfer eligibility")
def transfer_destinations(project_id: TaskId, user: User):
    """List only projects visible to the caller; transfers require editing both projects."""
    with connect() as db:
        source = get_project(db, project_id, user)
        source_editable = permissions.can_edit(source["role"])
        rows = db.execute("""SELECT p.id, p.name, r.role FROM projects p
            CROSS JOIN LATERAL (SELECT taskline_project_role(p.id,%s) AS role) r
            WHERE p.id<>%s AND r.role IS NOT NULL ORDER BY p.name, p.id""", (user["id"], project_id)).fetchall()
        return {"source_project_id": project_id, "source_editable": source_editable,
                "destinations": [{**row, "editable": permissions.can_edit(row["role"]),
                                  "can_transfer": source_editable and permissions.can_edit(row["role"])}
                                 for row in rows]}


def require_manager(db, project_id, user, *, lock=True):
    project = get_project(db, project_id, user, lock=lock)
    if project["role"] != "admin":
        raise HTTPException(403, "Project administrator access is required.")
    return project


@app.put("/api/projects/{project_id}/access")
def project_access(project_id: TaskId, data: ProjectAccess, user: User):
    with connect() as db:
        require_manager(db, project_id, user)
        ops.audit(db, user["id"], "public_intake_changed", project_id=project_id, public_intake=data.public_intake)
        return db.execute("UPDATE projects SET public_intake=%s WHERE id=%s RETURNING public_intake",
                          (data.public_intake, project_id)).fetchone()


def configured_directory(request: Request):
    provider = getattr(request.app.state, "directory_provider", None)
    if provider is None:
        provider = directory_provider.load_provider()
        request.app.state.directory_provider = provider
    return provider


@app.get("/api/projects/{project_id}/directory", response_model=DirectoryPage)
def search_directory(project_id: TaskId, request: Request, user: User,
                     q: Annotated[str, Query(max_length=120)] = "",
                     department: Annotated[str | None, Query(max_length=512)] = None,
                     cursor: Annotated[str | None, Query(max_length=512)] = None):
    with connect() as db:
        require_manager(db, project_id, user, lock=False)
        provider = configured_directory(request)
        try:
            return DirectoryPage.model_validate(provider.search(db, query=q.strip(), department=department, cursor=cursor))
        except ValidationError:
            raise HTTPException(502, "The directory provider returned invalid data.") from None


@app.post("/api/projects/{project_id}/members")
def assign_member(project_id: TaskId, data: MemberRole, request: Request, user: User):
    with connect() as db:
        project = require_manager(db, project_id, user)
        if data.email is not None:
            member = db.execute("SELECT id, name FROM users WHERE email=%s", (data.email,)).fetchone()
        else:
            provider = configured_directory(request)
            identity = provider.resolve(db, key=data.directory_key)
            if identity is None:
                raise HTTPException(404, "The directory entry was not found.")
            if type(provider) is directory_provider.LocalDirectory:
                member = db.execute("SELECT id,name FROM users WHERE id=%s", (identity["user_id"],)).fetchone()
            else:
                try:
                    identity = DirectoryIdentity.model_validate(identity)
                except ValidationError:
                    raise HTTPException(502, "The directory provider returned invalid data.") from None
                member = identities.resolve_identity(db, identity.issuer, identity.subject, identity.name, identity.email)
        if not member:
            raise HTTPException(404, "The registered account was not found.")
        if member["id"] == project["owner_id"] and data.role != "admin":
            raise HTTPException(409, "The owner must retain administrator access.")
        db.execute("""INSERT INTO project_members (project_id,user_id,role) VALUES (%s,%s,%s)
                   ON CONFLICT (project_id,user_id) DO UPDATE SET role=excluded.role""",
                   (project_id, member["id"], data.role))
        ops.audit(db, user["id"], "member_set", project_id=project_id, target_user_id=member["id"], role=data.role)
        return {"id": member["id"], "name": member["name"]}


@app.delete("/api/projects/{project_id}/members/{member_id}", status_code=204)
def remove_member(project_id: TaskId, member_id: TaskId, user: User):
    with connect() as db:
        project = require_manager(db, project_id, user)
        if project["owner_id"] == member_id:
            raise HTTPException(409, "The project owner cannot be removed.")
        if db.execute("SELECT 1 FROM tasks WHERE project_id=%s AND assignee_id=%s AND status='doing'",
                      (project_id, member_id)).fetchone():
            raise HTTPException(409, "Complete or release the active task first.")
        db.execute("DELETE FROM project_members WHERE project_id=%s AND user_id=%s", (project_id, member_id))
        ops.audit(db, user["id"], "member_removed", project_id=project_id, target_user_id=member_id)


def scope_sql(project="t.project_id", task="t.id"):
    """Row filter for tasks the current actor may see; a no-op unless get_project marked a requester."""
    return (" AND (coalesce(current_setting('taskline.task_scope',true),'')<>'own' OR (" + project + "," + task
            + ") IN (SELECT project_id,id FROM taskline_own_tasks(nullif(current_setting('taskline.actor',true),'')::bigint)))")


def get_task(db, project_id, task_id):
    task = db.execute(
        "SELECT id, status, assignee_id FROM tasks t WHERE project_id = %s AND id = %s" + scope_sql(),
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
    if has_children(db, project_id, parent_id):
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
        """INSERT INTO tasks (project_id, parent_id, title, description, priority, planned_start, due_date, sort_position, created_by)
        VALUES (%s, %s, %s, %s, %s, %s, %s,(SELECT coalesce(max(sort_position),0)+1 FROM tasks WHERE project_id=%s),%s) RETURNING id""",
        (project_id, parent_id, data.title, data.description, data.priority, data.planned_start, data.due_date, project_id, created_by),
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

    for task in reversed(ordered):
        subtasks = children[task["id"]]
        task["is_leaf"] = not subtasks
        if subtasks:
            task["total"] = sum(child["total"] for child in subtasks)
            task["completed"] = sum(child["completed"] for child in subtasks)
            task["active"] = sum(child["active"] for child in subtasks)
            task["assignee_id"] = task["assignee_name"] = None
            task["started_at"] = min((c["started_at"] for c in subtasks if c["started_at"]), default=None)
            task["ended_at"] = max(c["ended_at"] for c in subtasks) if all(c["ended_at"] for c in subtasks) else None
            if task["total"] == 0:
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
        if subtasks:
            children_in_scope = [child for child in subtasks if child["total"]]
            task["progress"] = sum(child["progress"] for child in children_in_scope) / len(children_in_scope) if children_in_scope else 0
        else:
            task["progress"] = 100 if task["status"] == "done" else task["manual_progress"] if task["status"] == "doing" else 0
        for key in ("comment_count", "attachment_count"):
            task[key] += sum(child[key] for child in subtasks)
        task["overdue"] = bool(task["due_date"] and task["due_date"] < date.today() and task["status"] in ("todo","doing"))

    roots = children[None]
    totals = {key: sum(root[key] for root in roots) for key in ("total", "completed", "active")}
    active_roots = [task for task in roots if task["total"]]
    totals["progress"] = round(sum(task["progress"] for task in active_roots) / len(active_roots), 1) if active_roots else 0
    for task in ordered:
        task["progress"] = round(task["progress"], 1)
    return ordered, totals


@app.get("/api/projects/{project_id}")
def project_workspace(project_id: TaskId, user: User, include_closed: bool = False):
    with connect() as db:
        project = get_project(db, project_id, user)
        tasks = db.execute(
            """SELECT t.id, t.parent_id, t.title, t.description, t.priority, t.status,
            t.group_hue, t.manual_progress, t.sort_position,
            (SELECT count(*) FROM task_comments c WHERE c.task_id=t.id) AS comment_count,
            (SELECT count(*) FROM task_attachments a WHERE a.task_id=t.id) AS attachment_count,
            ARRAY(SELECT tag_id FROM task_tags tt WHERE tt.task_id=t.id ORDER BY tag_id) AS tag_ids,
            t.planned_start, t.due_date, t.started_at, t.ended_at, t.assignee_id, u.name AS assignee_name FROM tasks t
            LEFT JOIN users u ON u.id = t.assignee_id
            WHERE t.project_id = %s""" + scope_sql() + """ ORDER BY t.sort_position,t.id""",
            (project_id,),
        ).fetchall()
        visible_ids = {task["id"] for task in tasks}
        for task in tasks:
            if task["parent_id"] not in visible_ids:
                task["parent_id"] = None  # A requester's own request stands alone.
        links = defaultdict(list)
        for edge in db.execute("SELECT first_id, second_id FROM task_relations WHERE project_id=%s ORDER BY first_id, second_id", (project_id,)):
            if edge["first_id"] in visible_ids and edge["second_id"] in visible_ids:
                links[edge["first_id"]].append(edge["second_id"])
                links[edge["second_id"]].append(edge["first_id"])
        for task in tasks:
            task["related_ids"] = links[task["id"]]
        tags = db.execute("SELECT id,name FROM project_tags WHERE project_id=%s ORDER BY name", (project_id,)).fetchall()
        members = [] if not permissions.sees_all_tasks(project["role"]) else db.execute(
            """SELECT u.id, u.name, m.role, u.roster_managed FROM users u JOIN project_members m ON m.user_id=u.id
               WHERE m.project_id=%s ORDER BY u.name, u.id""", (project_id,)).fetchall()

    tasks, totals = summarize(tasks)
    if not include_closed:
        tasks = [task for task in tasks if task["status"] in ("todo", "doing")]
    return {"project": project, "tasks": tasks, "totals": totals, "members": members, "tags":tags}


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
            SELECT t.id,t.parent_id,t.status,t.manual_progress,t.started_at,t.ended_at
            FROM nodes n JOIN tasks t ON t.id=n.id
            WHERE NOT EXISTS (SELECT 1 FROM tasks c WHERE c.parent_id=t.id)
        ), leaf_up(id,leaf_id) AS (
            SELECT id,id FROM leaves
            UNION ALL SELECT p.id,u.leaf_id FROM leaf_up u JOIN tasks t ON t.id=u.id
                JOIN nodes p ON p.id=t.parent_id
        ), stats AS (
            SELECT u.id, count(*) FILTER (WHERE l.status<>'rejected') AS total,
                count(*) FILTER (WHERE l.status='done') AS completed,
                count(*) FILTER (WHERE l.status='doing') AS active,
                min(l.started_at) AS started_at,
                CASE WHEN count(*) FILTER (WHERE l.ended_at IS NULL)=0 THEN max(l.ended_at) END AS ended_at
            FROM leaf_up u JOIN leaves l ON l.id=u.leaf_id GROUP BY u.id
        ), child_counts AS (
            SELECT t.parent_id, count(*) AS active_children FROM nodes n JOIN tasks t ON t.id=n.id
            JOIN stats s ON s.id=t.id AND s.total>0 GROUP BY t.parent_id
        ), weights(root_id,id,weight) AS (
            SELECT id,id,1.0::double precision FROM tasks WHERE project_id=%s AND id=ANY(%s)
            UNION ALL
            SELECT w.root_id,t.id,w.weight/cc.active_children FROM weights w
            JOIN child_counts cc ON cc.parent_id=w.id JOIN tasks t ON t.parent_id=w.id
            JOIN stats s ON s.id=t.id AND s.total>0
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
            t.planned_start,t.due_date,
            NOT EXISTS (SELECT 1 FROM tasks c WHERE c.parent_id=t.id) AS is_leaf,
            CASE WHEN ns.total=0 THEN 'rejected' WHEN ns.completed=ns.total THEN 'done'
                 WHEN ns.completed>0 OR ns.active>0 THEN 'doing' ELSE 'todo' END AS status,
            CASE WHEN NOT EXISTS (SELECT 1 FROM tasks c WHERE c.parent_id=t.id) THEN t.assignee_id END AS assignee_id,
            CASE WHEN NOT EXISTS (SELECT 1 FROM tasks c WHERE c.parent_id=t.id) THEN u.name END AS assignee_name,
            ns.total,ns.completed,ns.active,ns.started_at,ns.ended_at,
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
        row['progress'] = round(row['progress'], 1)
        row['related_ids'] = links[row['id']]
        row['overdue'] = bool(row['due_date'] and row['due_date'] < date.today() and row['status'] in ('todo', 'doing'))
    return [by_id[task_id] for task_id in ids if task_id in by_id]


@app.get("/api/projects/{project_id}/tasks")
def search_tasks(project_id: TaskId, user: User, task_id: TaskId | None = None,
                 q: Annotated[str | None, Query(max_length=120)] = None,
                 status: Literal['todo', 'doing', 'done', 'rejected'] | None = None,
                 assignee_id: TaskId | None = None, tag_id: TaskId | None = None,
                 parent_id: TaskId | None = None, root_only: bool = False,
                 due_from: date | None = None, due_to: date | None = None,
                 include_closed: bool = False,
                 offset: Annotated[int, Query(ge=0, le=1000000)] = 0,
                 limit: Annotated[int, Query(ge=1, le=100)] = 25):
    filters = ["t.project_id=%s", scope_sql()[5:]]
    params = [project_id]
    for condition, value in (
        ("t.id=%s", task_id), ("strpos(lower(t.title),lower(%s))>0", q),
        ("t.assignee_id=%s", assignee_id), ("t.parent_id=%s", parent_id),
        ("t.due_date >= %s", due_from), ("t.due_date <= %s", due_to),
    ):
        if value is not None:
            filters.append(condition)
            params.append(value)
    if root_only:
        filters.append("t.parent_id IS NULL")
    if tag_id is not None:
        filters.append("EXISTS (SELECT 1 FROM task_tags tt WHERE tt.task_id=t.id AND tt.tag_id=%s)")
        params.append(tag_id)
    if status or not include_closed:
        # Leaf status is stored directly; only candidate groups need a subtree walk.
        # The ordered index scan can stop as soon as a page of matches is found.
        derived_status = """CASE WHEN (SELECT 1 FROM tasks c WHERE c.parent_id=t.id LIMIT 1) IS NULL
            THEN t.status ELSE (
                WITH RECURSIVE descendants(id,status) AS (
                    SELECT t.id,t.status
                    UNION ALL SELECT child.id,child.status FROM descendants d
                        JOIN tasks child ON child.parent_id=d.id
                ) SELECT CASE
                    WHEN count(*) FILTER (WHERE d.status<>'rejected')=0 THEN 'rejected'
                    WHEN count(*) FILTER (WHERE d.status<>'rejected')=count(*) FILTER (WHERE d.status='done') THEN 'done'
                    WHEN count(*) FILTER (WHERE d.status IN ('done','doing'))>0 THEN 'doing'
                    ELSE 'todo' END
                FROM descendants d WHERE (SELECT 1 FROM tasks c WHERE c.parent_id=d.id LIMIT 1) IS NULL
            ) END"""
        if status:
            filters.append(derived_status + "=%s")
            params.append(status)
        else:
            filters.append(derived_status + " IN ('todo','doing')")
    with connect() as db:
        get_project(db, project_id, user)
        rows = db.execute("SELECT t.id FROM tasks t WHERE " + " AND ".join(filters) +
                          " ORDER BY t.id DESC LIMIT %s OFFSET %s", (*params, limit + 1, offset)).fetchall()
        ids = [row['id'] for row in rows[:limit]]
        return {'tasks': lookup_task_rows(db, project_id, ids), 'offset': offset,
                'limit': limit, 'has_more': len(rows) > limit}


@app.get("/api/projects/{project_id}/tasks/{task_id}")
def get_task_detail(project_id: TaskId, task_id: TaskId, user: User):
    with connect() as db:
        get_project(db, project_id, user)
        get_task(db, project_id, task_id)
        return lookup_task_rows(db, project_id, [task_id])[0]


def require_task_creator(project, parent_id):
    if not permissions.can_create_task(project["role"]):
        raise HTTPException(403, "Project requester access is required to create tasks.")
    if project["role"] == "requester" and parent_id is not None:
        raise HTTPException(403, "Public submissions must be top-level tasks.")


def create_task_in_db(db, project_id, data, project, user_id=None):
    require_task_creator(project, data.parent_id)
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


@app.post("/api/projects/{project_id}/tasks", status_code=201)
def create_task(project_id: TaskId, data: TaskInput, user: User):
    with connect() as db:
        project = get_project(db, project_id, user, lock=True)
        return create_task_in_db(db, project_id, data, project, user["id"])


@app.post("/api/projects/{project_id}/tasks/with-attachments", status_code=201)
def create_task_with_attachments(project_id: TaskId, user: User,
        task: Annotated[str, Form()], request_key: Annotated[str, Form()],
        files: Annotated[list[UploadFile], File()]):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", request_key):
        raise HTTPException(422, "Invalid creation request key.")
    if not 1 <= len(files) <= 10:
        raise HTTPException(422, "Choose between 1 and 10 attachments.")
    try:
        data = TaskInput.model_validate_json(task)
    except ValidationError:
        raise HTTPException(422, "Please check the task details.")
    attachments = [read_attachment(file) for file in files]
    # Use the submitted dates so an unchanged retry across midnight keeps its identity.
    digest = hashlib.sha256(json.dumps(json.loads(task), sort_keys=True).encode())
    for filename, content in attachments:
        for part in (filename.encode(), content):
            digest.update(len(part).to_bytes(8, 'big'))
            digest.update(part)
    fingerprint = digest.hexdigest()
    staged = [stage_attachment(content) for _, content in attachments]
    with connect() as db:
        project = get_project(db, project_id, user, lock=True)
        prior = db.execute("""SELECT task_id,payload_hash FROM task_creation_requests
            WHERE user_id=%s AND project_id=%s AND request_key=%s""", (user['id'], project_id, request_key)).fetchone()
        if prior:
            if prior['payload_hash'] != fingerprint:
                raise HTTPException(409, "The creation request key was already used for different content.")
            existing = get_task(db, project_id, prior['task_id'])
            return {"id": existing["id"]}
        created = create_task_in_db(db, project_id, data, project, user["id"])
        for (filename, content), (stored, key, head) in zip(attachments, staged):
            db.execute("""INSERT INTO task_attachments(task_id,uploaded_by,filename,size_bytes,content,storage_key,head)
                VALUES(%s,%s,%s,%s,%s,%s,%s)""", (created['id'], user['id'], filename, len(content), stored, key, head))
            commit_attachment(db, key)
        db.execute("""INSERT INTO task_creation_requests(user_id,project_id,request_key,payload_hash,task_id)
            VALUES(%s,%s,%s,%s,%s)""", (user['id'], project_id, request_key, fingerprint, created['id']))
        return created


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


@app.post("/api/projects/{project_id}/tasks/import", status_code=201)
def import_tasks(project_id: TaskId, data: TaskImport, user: User):
    ordered = order_import(data.tasks)
    ids = {}
    with connect() as db:
        project = get_project(db, project_id, user, lock=True)
        require_task_creator(project, data.parent_id)
        prepare_parent(db, project_id, data.parent_id)
        for task in ordered:
            parent_id = data.parent_id if task.parent_key is None else ids[task.parent_key]
            ids[task.key] = insert_task(db, project_id, parent_id, task, user["id"])["id"]
        refresh_due_dates(db, project_id)
    return {"count": len(ids), "ids": ids}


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


@app.get("/api/projects/{project_id}/tasks/transfer/preview")
def preview_task_transfer(project_id: TaskId, destination_project_id: TaskId,
                          task_ids: Annotated[list[TaskId], Query(min_length=1, max_length=5000)], user: User):
    data = TaskTransfer(destination_project_id=destination_project_id, task_ids=task_ids)
    with connect() as db:
        ids, old_parents = task_transfer_plan(db, project_id, data, user)
        project = get_project(db, project_id, user)
        visibility = document_access.visible_sql(project["role"])
        effects = db.execute(f"""SELECT
            (SELECT count(*) FROM tasks t WHERE t.project_id=%s AND t.id=ANY(%s) AND t.status='doing'
                AND NOT EXISTS (SELECT 1 FROM project_members m WHERE m.project_id=%s AND m.user_id=t.assignee_id)) AS requeued_count,
            (SELECT count(*) FROM task_relations r WHERE r.project_id=%s AND
                ((r.first_id=ANY(%s)) <> (r.second_id=ANY(%s)))) AS removed_cross_project_links,
            (SELECT count(*) FROM task_comments WHERE task_id=ANY(%s)) AS comment_count,
            (SELECT count(*) FROM task_attachments WHERE task_id=ANY(%s)) AS attachment_count,
            (SELECT count(*) FROM document_task_links l JOIN project_documents d ON (d.project_id,d.id)=(l.project_id,l.document_id)
                WHERE l.project_id=%s AND l.task_id=ANY(%s) AND d.archived_at IS NULL AND {visibility}) AS removed_document_links,
            (SELECT count(*) FROM task_history WHERE project_id=%s AND task_id=ANY(%s)) AS history_count,
            (SELECT count(DISTINCT pt.name) FROM task_tags tt JOIN project_tags pt
                ON pt.id=tt.tag_id AND pt.project_id=tt.project_id WHERE tt.project_id=%s AND tt.task_id=ANY(%s)
                AND NOT EXISTS (SELECT 1 FROM project_tags d WHERE d.project_id=%s AND d.name=pt.name)) AS new_tag_count""",
            (project_id, ids, destination_project_id, project_id, ids, ids, ids, ids, project_id, ids, project_id, ids, project_id, ids, destination_project_id)).fetchone()
        if not project.get('documents_enabled'):
            effects.pop('removed_document_links', None)
        return {"source_project_id": project_id, "destination_project_id": destination_project_id,
                "task_ids": ids, "moved_count": len(ids), "old_parent_ids": old_parents, **effects}


@app.post("/api/projects/{project_id}/tasks/transfer")
def transfer_tasks(project_id: TaskId, data: TaskTransfer, user: User):
    destination = data.destination_project_id
    with connect() as db:
        ids, old_parents = task_transfer_plan(db, project_id, data, user)
        db.execute("""INSERT INTO project_tags(project_id,name)
            SELECT DISTINCT %s,pt.name FROM task_tags tt
            JOIN project_tags pt ON pt.project_id=tt.project_id AND pt.id=tt.tag_id
            WHERE tt.project_id=%s AND tt.task_id=ANY(%s)
            ON CONFLICT (project_id,name) DO NOTHING""", (destination, project_id, ids))
        tags = db.execute("""SELECT tt.task_id, dest.id AS tag_id FROM task_tags tt
            JOIN project_tags src ON src.project_id=tt.project_id AND src.id=tt.tag_id
            JOIN project_tags dest ON dest.project_id=%s AND dest.name=src.name
            WHERE tt.project_id=%s AND tt.task_id=ANY(%s)""", (destination, project_id, ids)).fetchall()
        links = db.execute("""SELECT first_id,second_id FROM task_relations
            WHERE project_id=%s AND first_id=ANY(%s) AND second_id=ANY(%s)""",
            (project_id, ids, ids)).fetchall()
        # Remove dependencies before changing the composite project/task keys.
        db.execute("DELETE FROM document_task_links WHERE project_id=%s AND task_id=ANY(%s)", (project_id, ids))
        db.execute("DELETE FROM task_tags WHERE project_id=%s AND task_id=ANY(%s)", (project_id, ids))
        db.execute("DELETE FROM task_relations WHERE project_id=%s AND (first_id=ANY(%s) OR second_id=ANY(%s))",
                   (project_id, ids, ids))
        db.execute("UPDATE task_history SET project_id=%s WHERE project_id=%s AND task_id=ANY(%s)",
                   (destination, project_id, ids))
        db.execute("""WITH ordered AS (
                SELECT t.id, row_number() OVER (ORDER BY t.sort_position,t.id) AS position,
                    t.status='doing' AND NOT EXISTS
                        (SELECT 1 FROM project_members m WHERE m.project_id=%s AND m.user_id=t.assignee_id) AS requeue
                FROM tasks t WHERE t.project_id=%s AND t.id=ANY(%s)
            ), base AS (SELECT coalesce(max(sort_position),0) AS position FROM tasks WHERE project_id=%s)
            UPDATE tasks t SET project_id=%s,
                parent_id=CASE WHEN t.parent_id=ANY(%s) THEN t.parent_id ELSE NULL END,
                sort_position=base.position+ordered.position,
                status=CASE WHEN ordered.requeue THEN 'todo' ELSE t.status END,
                assignee_id=CASE WHEN ordered.requeue THEN NULL ELSE t.assignee_id END,
                manual_progress=CASE WHEN ordered.requeue THEN 0 ELSE t.manual_progress END,
                started_at=CASE WHEN ordered.requeue THEN NULL ELSE t.started_at END,
                ended_at=CASE WHEN ordered.requeue THEN NULL ELSE t.ended_at END
            FROM ordered,base WHERE t.id=ordered.id""",
            (destination, project_id, ids, destination, destination, ids))
        if tags:
            db.execute("""INSERT INTO task_tags(project_id,task_id,tag_id)
                SELECT %s,task_id,tag_id FROM unnest(%s::bigint[],%s::bigint[]) AS x(task_id,tag_id)""",
                (destination, [tag["task_id"] for tag in tags], [tag["tag_id"] for tag in tags]))
        if links:
            db.execute("""INSERT INTO task_relations(project_id,first_id,second_id)
                SELECT %s,first_id,second_id FROM unnest(%s::bigint[],%s::bigint[]) AS x(first_id,second_id)""",
                (destination, [link["first_id"] for link in links], [link["second_id"] for link in links]))
        db.execute("""UPDATE tasks p SET started_at=NULL,ended_at=NULL WHERE p.project_id=%s AND p.id=ANY(%s)
            AND NOT EXISTS (SELECT 1 FROM tasks c WHERE c.project_id=p.project_id AND c.parent_id=p.id)""",
            (project_id, old_parents))
        db.execute("""SELECT taskline_history(%s,task_id,'transfer',
            jsonb_build_object('from_project_id',%s,'to_project_id',%s)) FROM unnest(%s::bigint[]) AS task_id""",
            (destination, project_id, destination, ids))
        refresh_due_dates(db, project_id)
        refresh_due_dates(db, destination)
        return {"moved_count": len(ids)}


@app.put("/api/projects/{project_id}/tasks/{task_id}/parent", status_code=204)
def move_task(project_id: TaskId, task_id: TaskId, data: ParentChange, user: User):
    with connect() as db:
        require_task_editor(db, project_id, user)
        get_task(db, project_id, task_id)
        if data.parent_id is not None:
            cycle = db.execute("""WITH RECURSIVE ancestors AS (
                    SELECT id, parent_id FROM tasks WHERE project_id=%s AND id=%s
                    UNION ALL
                    SELECT t.id, t.parent_id FROM tasks t JOIN ancestors a ON t.id=a.parent_id
                ) SELECT 1 FROM ancestors WHERE id=%s""", (project_id, data.parent_id, task_id)).fetchone()
            if cycle:
                raise HTTPException(409, "A task cannot be moved under itself or a descendant.")
        prepare_parent(db, project_id, data.parent_id)
        old_parent = db.execute("SELECT parent_id FROM tasks WHERE id=%s", (task_id,)).fetchone()["parent_id"]
        db.execute("UPDATE tasks SET parent_id=%s WHERE id=%s", (data.parent_id, task_id))
        refresh_due_dates(db, project_id)
        if old_parent and not has_children(db, project_id, old_parent):
            db.execute("UPDATE tasks SET started_at=NULL, ended_at=NULL WHERE id=%s", (old_parent,))


@app.put("/api/projects/{project_id}/tasks/{task_id}/related/{other_id}", status_code=204)
def link_tasks(project_id: TaskId, task_id: TaskId, other_id: TaskId, user: User):
    with connect() as db:
        require_task_editor(db, project_id, user)
        get_task(db, project_id, task_id)
        get_task(db, project_id, other_id)
        if task_id == other_id:
            raise HTTPException(422, "Select a different task.")
        first, second = sorted((task_id, other_id))
        db.execute("INSERT INTO task_relations VALUES (%s,%s,%s) ON CONFLICT DO NOTHING", (project_id, first, second))


@app.delete("/api/projects/{project_id}/tasks/{task_id}/related/{other_id}", status_code=204)
def unlink_tasks(project_id: TaskId, task_id: TaskId, other_id: TaskId, user: User):
    with connect() as db:
        require_task_editor(db, project_id, user)
        get_task(db, project_id, task_id)
        get_task(db, project_id, other_id)
        first, second = sorted((task_id, other_id))
        db.execute("DELETE FROM task_relations WHERE project_id=%s AND first_id=%s AND second_id=%s",
                   (project_id, first, second))


@app.put("/api/projects/{project_id}/tasks/{task_id}/schedule")
def schedule_task(project_id: TaskId, task_id: TaskId, data: TaskSchedule, user: User):
    with connect() as db:
        require_task_editor(db, project_id, user)
        get_task(db, project_id, task_id)
        if has_children(db, project_id, task_id):
            return db.execute(
                "UPDATE tasks SET planned_start = %s WHERE id = %s RETURNING planned_start, due_date",
                (data.planned_start, task_id),
            ).fetchone()
        if data.planned_start and data.due_date and data.planned_start > data.due_date:
            raise HTTPException(422, "The due date must be on or after the planned start date.")
        result = db.execute(
            "UPDATE tasks SET planned_start = %s, due_date = %s WHERE id = %s RETURNING planned_start, due_date",
            (data.planned_start, data.due_date, task_id),
        ).fetchone()
        refresh_due_dates(db, project_id)
        return result


@app.patch("/api/projects/{project_id}/tasks/{task_id}")
def change_task(project_id: TaskId, task_id: TaskId, data: TaskAction, user: User):
    with connect() as db:
        require_task_editor(db, project_id, user)
        task = get_task(db, project_id, task_id)
        if has_children(db, project_id, task_id):
            raise HTTPException(409, "Only leaf task status can be changed.")

        status, owner = task["status"], task["assignee_id"]
        if data.action == "claim":
            if status == "todo":
                status, owner = "doing", user["id"]
            elif status != "doing" or owner != user["id"]:
                raise HTTPException(409, "This task is already assigned or completed.")
        elif data.action == "complete":
            if owner != user["id"] or status not in ("doing", "done"):
                raise HTTPException(409, "You can only complete tasks you claimed.")
            status = "done"
        elif data.action == "reject":
            if status == "todo" or (status == "doing" and owner == user["id"]):
                status, owner = "rejected", None
            elif status != "rejected":
                raise HTTPException(409, "You can only reject unassigned tasks or tasks you are working on.")
        elif data.action == "reopen":
            if status not in ("done", "rejected", "todo"):
                raise HTTPException(409, "This task is already in progress.")
            status, owner = "todo", None
        elif status == "doing" and owner == user["id"]:
            status, owner = "todo", None
        elif status != "todo":
            raise HTTPException(409, "You can only release tasks you are working on.")

        if status == task["status"]:
            return task
        notifications.notify(db, notifications.task_people(db, task_id)["created_by"], "status_changed", actor_id=user["id"], project_id=project_id,
                             task_id=task_id, title=notifications.task_people(db, task_id)["title"], body=status)
        return db.execute(
            """UPDATE tasks SET started_at = CASE WHEN %s = 'doing' THEN now()
                WHEN %s = 'todo' THEN NULL ELSE started_at END,
            ended_at = CASE WHEN %s IN ('done', 'rejected') THEN now() ELSE NULL END,
            manual_progress = CASE WHEN %s='done' THEN 100 ELSE 0 END, status = %s, assignee_id = %s WHERE id = %s RETURNING id, status, assignee_id""",
            (status, status, status, status, status, owner, task_id),
        ).fetchone()


@app.get("/api/projects/{project_id}/tasks/{task_id}/discussion")
def task_discussion(project_id: TaskId, task_id: TaskId, user: User):
    with connect() as db:
        get_project(db, project_id, user)
        get_task(db, project_id, task_id)
        comments = db.execute(
            """SELECT c.id, c.author_id, u.name AS author_name, c.body, c.created_at
            FROM task_comments c JOIN users u ON u.id = c.author_id
            WHERE c.task_id = %s ORDER BY c.id""",
            (task_id,),
        ).fetchall()
        attachments = db.execute(
            """SELECT a.id, a.uploaded_by, a.filename, a.size_bytes, a.created_at, u.name AS uploader_name,
            (substring(COALESCE(a.content, a.head) from 1 for 8) = decode('89504e470d0a1a0a', 'hex')
             OR substring(COALESCE(a.content, a.head) from 1 for 3) = decode('ffd8ff', 'hex')
             OR substring(COALESCE(a.content, a.head) from 1 for 6) IN (decode('474946383761', 'hex'), decode('474946383961', 'hex'))
             OR (substring(COALESCE(a.content, a.head) from 1 for 4) = decode('52494646', 'hex') AND substring(COALESCE(a.content, a.head) from 9 for 4) = decode('57454250', 'hex'))) AS preview_candidate, a.xmin::text AS preview_revision
            FROM task_attachments a JOIN users u ON u.id = a.uploaded_by
            WHERE a.task_id = %s ORDER BY a.id""",
            (task_id,),
        ).fetchall()
    return {"comments": comments, "attachments": attachments}


@app.post("/api/projects/{project_id}/tasks/{task_id}/comments", status_code=201)
def add_comment(project_id: TaskId, task_id: TaskId, comment: CommentInput, user: User):
    with connect() as db:
        require_participant(db, project_id, user)
        get_task(db, project_id, task_id)
        created = db.execute(
            """INSERT INTO task_comments (task_id, author_id, body)
            VALUES (%s, %s, %s) RETURNING id""",
            (task_id, user["id"], comment.body),
        ).fetchone()
        people = notifications.task_people(db, task_id)
        for target in {people["created_by"], people["assignee_id"]}:
            notifications.notify(db, target, "comment", actor_id=user["id"], project_id=project_id, task_id=task_id,
                                 title=people["title"], body=comment.body)
        return created


@app.put("/api/projects/{project_id}/tasks/{task_id}/comments/{comment_id}", status_code=204)
def edit_comment(project_id: TaskId, task_id: TaskId, comment_id: TaskId, data: CommentInput, user: User):
    with connect() as db:
        require_participant(db, project_id, user)
        get_task(db, project_id, task_id)
        if not db.execute("UPDATE task_comments SET body=%s WHERE id=%s AND task_id=%s AND author_id=%s",
                          (data.body, comment_id, task_id, user["id"])).rowcount:
            raise HTTPException(404, "Editable comment not found.")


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


@app.put("/api/projects/{project_id}/tasks/{task_id}/attachments/{attachment_id}", status_code=204)
def replace_attachment(project_id: TaskId, task_id: TaskId, attachment_id: TaskId, user: User,
                       file: Annotated[UploadFile, File()]):
    filename, content = read_attachment(file)
    stored, key, head = stage_attachment(content)
    with connect() as db:
        require_participant(db, project_id, user)
        get_task(db, project_id, task_id)
        if not db.execute("""UPDATE task_attachments SET filename=%s, size_bytes=%s, content=%s, storage_key=%s, head=%s
                            WHERE id=%s AND task_id=%s AND uploaded_by=%s""",
                          (filename, len(content), stored, key, head, attachment_id, task_id, user["id"])).rowcount:
            raise HTTPException(404, "Replaceable attachment not found.")
        commit_attachment(db, key)


@app.post("/api/projects/{project_id}/tasks/{task_id}/attachments", status_code=201)
def add_attachment(
    project_id: TaskId, task_id: TaskId, user: User, file: Annotated[UploadFile, File()],
):
    filename, content = read_attachment(file)
    stored, key, head = stage_attachment(content)
    with connect() as db:
        require_participant(db, project_id, user)
        get_task(db, project_id, task_id)
        created = db.execute(
            """INSERT INTO task_attachments (task_id, uploaded_by, filename, size_bytes, content, storage_key, head)
            VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id""",
            (task_id, user["id"], filename, len(content), stored, key, head),
        ).fetchone()
        commit_attachment(db, key)
        return created


@app.get("/api/projects/{project_id}/tasks/{task_id}/attachments/{attachment_id}")
def download_attachment(project_id: TaskId, task_id: TaskId, attachment_id: TaskId, user: User):
    with connect() as db:
        get_project(db, project_id, user)
        attachment = db.execute(
            """SELECT a.filename, a.content, a.storage_key FROM task_attachments a JOIN tasks t ON t.id = a.task_id
            WHERE t.project_id = %s AND t.id = %s AND a.id = %s""" + scope_sql(),
            (project_id, task_id, attachment_id),
        ).fetchone()
    if attachment is None:
        raise HTTPException(404, "Attachment not found.")
    return Response(
        content=attachment_bytes(attachment), media_type="application/octet-stream",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(attachment["filename"], safe=""),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@app.get("/api/projects/{project_id}/tasks/{task_id}/attachments/{attachment_id}/preview")
def preview_attachment(project_id: TaskId, task_id: TaskId, attachment_id: TaskId, user: User,
                       size: Literal["thumb", "full"] = "full"):
    with connect() as db:
        get_project(db, project_id, user)
        attachment = db.execute(
            """SELECT a.content, a.storage_key FROM task_attachments a JOIN tasks t ON t.id = a.task_id
            WHERE t.project_id = %s AND t.id = %s AND a.id = %s""" + scope_sql(),
            (project_id, task_id, attachment_id),
        ).fetchone()
    if attachment is None:
        raise HTTPException(404, "Attachment not found.")
    try:
        # Decode and re-encode only bounded raster images. Never serve uploaded bytes inline.
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(attachment_bytes(attachment)), formats=("PNG", "JPEG", "GIF", "WEBP")) as image:
                if image.width * image.height > 20_000_000:
                    raise ValueError("Image too large")
                image.seek(0)
                image.load()
                oriented = ImageOps.exif_transpose(image)
                oriented.thumbnail((240, 160) if size == "thumb" else (2048, 2048))
                output = io.BytesIO()
                oriented.convert("RGBA" if "A" in oriented.getbands() or "transparency" in oriented.info else "RGB").save(output, format="PNG")
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise HTTPException(404, "Preview unavailable.")
    return Response(content=output.getvalue(), media_type="image/png", headers={
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store",
        "Content-Security-Policy": "default-src 'none'; sandbox",
    })


if __package__:
    from . import agent, mcp_service
else:
    import agent
    import mcp_service


@app.post("/api/mcp", tags=["MCP"], summary="Taskline MCP · Streamable HTTP")
async def external_mcp(request: Request, user: Annotated[dict, Depends(api_token_user)]):
    return await mcp_service.handle(request, user, agent.catalog)


@app.get("/api/agent/status")
def agent_status(user: User):
    return agent.status()


if __package__:
    from .document_citations import EvidenceSource, valid_sources
else:
    from document_citations import EvidenceSource, valid_sources


class AgentHistoryEntry(BaseModel):
    model_config = {"extra": "forbid"}
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=30000)
    sources: list[EvidenceSource] = Field(default_factory=list, max_length=30)


AGENT_PENDING_SECONDS = 120  # a pending reply is failed once its worker has not reported for this long
AGENT_HEARTBEAT_SECONDS = 20
AGENT_MAX_CONCURRENT = 2
AGENT_MAX_PER_MINUTE = 10


def agent_history_payload(row, role):
    payload = row.get("payload") or {}
    proposals = payload.get("proposals") or []
    if role in ("viewer", "requester"):
        # Read-only roles never get write proposals back from the stored conversation.
        proposals = [item for item in proposals if str(item.get("method", "")).upper() == "GET"]
    return {"proposals": proposals, "question": payload.get("question"), "tools": payload.get("tools") or [],
            "receipts": payload.get("receipts") or [], "error": payload.get("error")}


@app.get("/api/agent/history")
def get_agent_history(user: User, project_id: TaskId | None = None):
    with connect() as db:
        role = None
        if project_id is not None:
            role = get_project(db, project_id, user)["role"]
        rows = db.execute("""SELECT id,role,content,created_at,sources,status,payload,applied,
              (status='pending' AND coalesce(heartbeat_at,created_at) < now() - make_interval(secs => %s)) AS timed_out
            FROM agent_history
            WHERE user_id=%s AND project_id IS NOT DISTINCT FROM %s
              AND created_at >= now() - interval '30 days'
            ORDER BY created_at,id""", (AGENT_PENDING_SECONDS, user["id"], project_id)).fetchall()
        visible = []
        for row in rows:
            verified = valid_sources(db, user["id"], project_id, row["sources"])
            if verified is not None:
                row["sources"] = verified
                if row.pop("timed_out"):
                    row["status"] = "failed"
                row.update(agent_history_payload(row, role))
                row.pop("payload", None)
                visible.append(row)
        return visible


@app.post("/api/agent/history", status_code=204)
def add_agent_history(data: AgentHistoryEntry, user: User, project_id: TaskId | None = None):
    with connect() as db:
        if project_id is not None:
            get_project(db, project_id, user)
        sources = [source.model_dump() for source in data.sources]
        if sources and (data.role != "assistant" or valid_sources(db, user["id"], project_id, sources) is None):
            raise HTTPException(422, "Document sources are unavailable.")
        if sources:
            db.execute("UPDATE users SET used_document_evidence=true WHERE id=%s AND NOT used_document_evidence", (user["id"],))
        db.execute("INSERT INTO agent_history(user_id,project_id,role,content,sources) VALUES(%s,%s,%s,%s,%s::jsonb)",
                   (user["id"], project_id, data.role, data.content, json.dumps(sources)))


@app.delete("/api/agent/history", status_code=204)
def reset_agent_history(user: User, project_id: TaskId | None = None):
    """Start a fresh conversation: drop this user's stored turns for one scope (a project or the global chat)."""
    with connect() as db:
        if project_id is not None:
            get_project(db, project_id, user)
        busy = db.execute("""SELECT 1 FROM agent_history WHERE user_id=%s AND project_id IS NOT DISTINCT FROM %s
            AND status='pending' AND coalesce(heartbeat_at,created_at) >= now() - make_interval(secs => %s) LIMIT 1""",
            (user["id"], project_id, AGENT_PENDING_SECONDS)).fetchone()
        if busy:
            raise HTTPException(409, "Wait for the current answer to finish before starting a new conversation.")
        db.execute("DELETE FROM agent_history WHERE user_id=%s AND project_id IS NOT DISTINCT FROM %s", (user["id"], project_id))


class AgentApplied(BaseModel):
    index: int = Field(ge=0, lt=50)


@app.post("/api/agent/history/{entry_id}/applied", status_code=204)
def mark_agent_applied(entry_id: TaskId, data: AgentApplied, user: User):
    with connect() as db:
        row = db.execute("""UPDATE agent_history SET applied = CASE WHEN applied @> to_jsonb(%s::int) THEN applied
            ELSE applied || to_jsonb(%s::int) END WHERE id=%s AND user_id=%s AND role='assistant' RETURNING id""",
            (data.index, data.index, entry_id, user["id"])).fetchone()
        if not row:
            raise HTTPException(404, "Conversation entry not found.")


@app.post("/api/agent/chat")
async def agent_chat(request: Request, data: agent.Chat, user: User):
    # Client history is untrusted. Only server-stored, currently authorized turns
    # may be replayed; this remains true if document/model flags later change.
    with connect() as db:
        if data.project_id is not None:
            get_project(db, data.project_id, user)
        rows = db.execute("""SELECT role,content,sources,payload FROM agent_history
            WHERE user_id=%s AND project_id IS NOT DISTINCT FROM %s AND status='done'
              AND created_at >= now() - interval '30 days'
            ORDER BY created_at DESC,id DESC LIMIT 25""", (user['id'], data.project_id)).fetchall()
        rows.reverse()
        for row in rows:
            if row['role'] == 'assistant' and row['payload']:
                row['content'] = agent_plain_text({'message': row['content'], **row['payload']})
        if rows and rows[-1]['role'] == 'user' and rows[-1]['content'] == data.message:
            rows.pop()
        history = [agent.Turn(role=row['role'], content=row['content'][:6000], sources=row['sources'])
                   for row in rows if valid_sources(db, user['id'], data.project_id, row['sources']) is not None][-12:]
        if not document_storage.enabled() and data.history and not any(turn.sources for turn in data.history):
            used = db.execute("SELECT used_document_evidence FROM users WHERE id=%s", (user["id"],)).fetchone()
            if used and not used["used_document_evidence"]:
                history = data.history
    chat = data.model_copy(update={'history': history})
    if not data.request_key:
        return await agent.run_chat(request, chat, user)
    return await run_stored_chat(request, chat, user)


def agent_plain_text(result):
    proposals = ", ".join(str(item.get("name")) for item in result.get("proposals") or [])
    receipts = "\n".join(f"{item.get('name')} · {item.get('status')} {item.get('path')}" for item in result.get("receipts") or [])
    options = " / ".join((result.get("question") or {}).get("options") or [])
    return "\n".join(part for part in [result.get("message"), options, proposals and "Proposed actions: " + proposals, receipts] if part)[:30000]


def agent_stored_result(assistant, role=None):
    payload = agent_history_payload(assistant, role)
    return {"message": assistant["content"], "status": assistant["status"], "history_id": assistant["id"],
            "sources": assistant["sources"], **payload}


async def run_stored_chat(request: Request, data: agent.Chat, user):
    """Persist both turns on the server so a closed tab or navigation never loses the answer."""
    key = data.request_key
    def begin():
        with connect() as db:
            role = None
            if data.project_id is not None:
                role = get_project(db, data.project_id, user)["role"]
            fresh = db.execute("""INSERT INTO agent_history(user_id,project_id,role,content,request_key,status)
                VALUES(%s,%s,'user',%s,%s,'done') ON CONFLICT DO NOTHING RETURNING id""",
                (user["id"], data.project_id, data.message[:30000], key)).fetchone()
            if fresh:
                busy = db.execute("""SELECT count(*) FILTER (WHERE status='pending' AND role='assistant'
                        AND coalesce(heartbeat_at,created_at) > now() - make_interval(secs => %s)) AS running,
                    count(*) FILTER (WHERE role='user' AND request_key IS NOT NULL AND created_at > now() - interval '1 minute') AS recent
                    FROM agent_history WHERE user_id=%s AND created_at > now() - interval '1 hour'""",
                    (AGENT_PENDING_SECONDS, user["id"])).fetchone()
                if busy["running"] >= AGENT_MAX_CONCURRENT or busy["recent"] > AGENT_MAX_PER_MINUTE:
                    db.rollback()
                    raise HTTPException(429, "Too many assistant requests. Wait for the current answers and try again.")
                assistant = db.execute("""INSERT INTO agent_history(user_id,project_id,role,content,request_key,status,heartbeat_at)
                    VALUES(%s,%s,'assistant','',%s,'pending',now()) RETURNING id""", (user["id"], data.project_id, key)).fetchone()
                return True, assistant["id"], None, role
            row = db.execute("""SELECT id,content,sources,status,payload,applied FROM agent_history
                WHERE user_id=%s AND request_key=%s AND role='assistant'""", (user["id"], key)).fetchone()
            return False, row["id"] if row else None, row, role
    first, entry_id, existing, role = await asyncio.to_thread(begin)
    if not first:
        if not existing:
            raise HTTPException(409, "This request key was already used.")
        return agent_stored_result(existing, role)

    def finish(status, content, payload, sources):
        with connect() as db:
            db.execute("UPDATE agent_history SET status=%s,content=%s,payload=%s::jsonb,sources=%s::jsonb WHERE id=%s",
                       (status, content, json.dumps(jsonable_encoder(payload)), json.dumps(jsonable_encoder(sources)), entry_id))

    def beat():
        with connect() as db:
            db.execute("UPDATE agent_history SET heartbeat_at=now() WHERE id=%s AND status='pending'", (entry_id,))

    async def keep_alive():
        while True:
            await asyncio.sleep(AGENT_HEARTBEAT_SECONDS)
            try:
                await asyncio.to_thread(beat)
            except Exception:
                logging.getLogger(__name__).exception("Assistant heartbeat failed")

    async def work():
        heartbeat = asyncio.ensure_future(keep_alive())
        try:
            return await work_inner()
        finally:
            heartbeat.cancel()

    async def work_inner():
        started = time.monotonic()
        try:
            result = await agent.run_chat(request, data, user)
        except HTTPException as failure:
            await asyncio.to_thread(finish, "failed", "", {"error": str(failure.detail)}, [])
            raise
        except Exception:
            logging.getLogger(__name__).exception("Assistant request failed")
            await asyncio.to_thread(finish, "failed", "", {"error": "The assistant request failed."}, [])
            raise
        payload = {k: result.get(k) for k in ("proposals", "question", "tools", "receipts")}
        await asyncio.to_thread(finish, "done", result.get("message") or "", payload, result.get("sources") or [])
        if time.monotonic() - started > 20:
            def tell():
                with connect() as db:
                    notifications.notify(db, user["id"], "agent_reply", project_id=data.project_id, title=data.message[:120], body=(result.get("message") or "")[:200])
            await asyncio.to_thread(tell)
        return {**result, "history_id": entry_id, "status": "done"}

    # The model call runs as its own task: a dropped connection must not cancel it or lose the stored answer.
    task = asyncio.ensure_future(work())
    task.add_done_callback(lambda finished: finished.cancelled() or finished.exception())
    return await asyncio.shield(task)


class ProgressInput(BaseModel):
    percent: int = Field(ge=0, le=100, multiple_of=10)


class OrderInput(BaseModel):
    target_id: TaskId
    after: bool = False


class MemberTarget(BaseModel):
    user_id: TaskId


class RoleInput(BaseModel):
    role: Literal["developer", "admin", "viewer", "requester"]


class TagInput(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]


@app.post("/api/projects/{project_id}/visit", status_code=204)
def visit_project(project_id: TaskId, user: User):
    with connect() as db:
        get_project(db, project_id, user)
        db.execute("""INSERT INTO project_visits(user_id,project_id) VALUES(%s,%s)
                   ON CONFLICT(user_id,project_id) DO UPDATE SET visited_at=clock_timestamp()""", (user["id"],project_id))


@app.put("/api/projects/{project_id}/tasks/{task_id}/progress", status_code=204)
def set_progress(project_id: TaskId, task_id: TaskId, data: ProgressInput, user: User):
    with connect() as db:
        require_task_editor(db, project_id, user)
        task = get_task(db, project_id, task_id)
        if has_children(db, project_id, task_id) or task["assignee_id"] != user["id"] or task["status"] != "doing":
            raise HTTPException(409, "Set progress on a leaf task you are working on.")
        db.execute("""UPDATE tasks SET manual_progress=%s,
            status=CASE WHEN %s=100 THEN 'done' ELSE status END,
            ended_at=CASE WHEN %s=100 THEN now() ELSE ended_at END WHERE id=%s""",
            (data.percent,data.percent,data.percent,task_id))


@app.put("/api/projects/{project_id}/tasks/{task_id}/order", status_code=204)
def order_task(project_id: TaskId, task_id: TaskId, data: OrderInput, user: User):
    with connect() as db:
        require_task_editor(db, project_id, user)
        get_task(db, project_id, task_id)
        rows = db.execute("""SELECT id FROM tasks WHERE project_id=%s AND parent_id IS NOT DISTINCT FROM
                          (SELECT parent_id FROM tasks WHERE id=%s) ORDER BY sort_position,id""",
                          (project_id,task_id)).fetchall()
        ids = [row["id"] for row in rows]
        if data.target_id not in ids:
            raise HTTPException(409, "Only tasks with the same parent can be reordered.")
        if task_id == data.target_id:
            return
        ids.remove(task_id)
        ids.insert(ids.index(data.target_id) + int(data.after), task_id)
        db.execute("""UPDATE tasks t SET sort_position=s.pos FROM unnest(%s::bigint[]) WITH ORDINALITY s(id,pos)
                      WHERE t.id=s.id AND t.sort_position<>s.pos""", (ids,))


@app.post("/api/projects/{project_id}/tags")
def create_tag(project_id: TaskId, data: TagInput, user: User):
    with connect() as db:
        require_manager(db,project_id,user)
        return db.execute("""INSERT INTO project_tags(project_id,name) VALUES(%s,%s) ON CONFLICT(project_id,name)
                          DO UPDATE SET name=excluded.name RETURNING id,name""",(project_id,data.name)).fetchone()


@app.put("/api/projects/{project_id}/tags/{tag_id}", status_code=204)
def rename_tag(project_id: TaskId, tag_id: TaskId, data: TagInput, user: User):
    with connect() as db:
        require_manager(db, project_id, user)
        try:
            result = db.execute("UPDATE project_tags SET name=%s WHERE project_id=%s AND id=%s",
                                (data.name, project_id, tag_id))
        except UniqueViolation:
            raise HTTPException(409, "This tag name is already in use.") from None
        if not result.rowcount:
            raise HTTPException(404, "Tag not found.")


@app.delete("/api/projects/{project_id}/tags/{tag_id}", status_code=204)
def delete_project_tag(project_id: TaskId, tag_id: TaskId, user: User):
    with connect() as db:
        require_manager(db, project_id, user)
        db.execute("DELETE FROM project_tags WHERE project_id=%s AND id=%s", (project_id, tag_id))


@app.put("/api/projects/{project_id}/tasks/{task_id}/tags/{tag_id}", status_code=204)
def tag_task(project_id: TaskId, task_id: TaskId, tag_id: TaskId, user: User):
    with connect() as db:
        require_task_editor(db,project_id,user)
        get_task(db,project_id,task_id)
        if not db.execute("SELECT 1 FROM project_tags WHERE project_id=%s AND id=%s",(project_id,tag_id)).fetchone():
            raise HTTPException(404,"Project tag not found.")
        db.execute("INSERT INTO task_tags VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",(project_id,task_id,tag_id))


@app.delete("/api/projects/{project_id}/tasks/{task_id}/tags/{tag_id}", status_code=204)
def untag_task(project_id: TaskId, task_id: TaskId, tag_id: TaskId, user: User):
    with connect() as db:
        require_task_editor(db,project_id,user)
        get_task(db,project_id,task_id)
        db.execute("DELETE FROM task_tags WHERE project_id=%s AND task_id=%s AND tag_id=%s",(project_id,task_id,tag_id))


def project_member(db, project_id, user_id):
    if not db.execute("SELECT 1 FROM project_members WHERE project_id=%s AND user_id=%s",(project_id,user_id)).fetchone():
        raise HTTPException(422,"Select a member assigned to the project.")


@app.put("/api/projects/{project_id}/tasks/{task_id}/assignee", status_code=204)
def reassign_task(project_id: TaskId, task_id: TaskId, data: MemberTarget, user: User):
    with connect() as db:
        require_manager(db,project_id,user)
        task=get_task(db,project_id,task_id)
        project_member(db,project_id,data.user_id)
        if task["status"]!="doing" or has_children(db,project_id,task_id):
            raise HTTPException(409,"Only active leaf tasks can be reassigned.")
        db.execute("UPDATE tasks SET assignee_id=%s WHERE id=%s",(data.user_id,task_id))
        notifications.notify(db, data.user_id, "assigned", actor_id=user["id"], project_id=project_id, task_id=task_id,
                             title=notifications.task_people(db, task_id)["title"])


@app.delete("/api/projects/{project_id}/tasks/{task_id}", status_code=204)
def delete_task(project_id: TaskId, task_id: TaskId, user: User):
    with connect() as db:
        require_manager(db,project_id,user)
        task=get_task(db,project_id,task_id)
        if task["status"] not in ("done","rejected") or has_children(db,project_id,task_id):
            raise HTTPException(409,"Only completed or rejected leaf tasks can be deleted.")
        db.execute("DELETE FROM tasks WHERE id=%s",(task_id,))
        refresh_due_dates(db, project_id)


def check_owner_transfer(db, project_id, member_id, user):
    project = require_manager(db, project_id, user)
    if not user["is_admin"] and project["owner_id"] != user["id"]:
        raise HTTPException(403, "Only the owner or a system administrator can transfer ownership.")
    project_member(db, project_id, member_id)
    return project


@app.get("/api/projects/{project_id}/owner/preview")
def preview_owner_transfer(project_id: TaskId, user_id: TaskId, user: User):
    with connect() as db:
        project = check_owner_transfer(db, project_id, user_id, user)
        member = db.execute("""SELECT u.id,u.name,m.role FROM users u JOIN project_members m ON m.user_id=u.id
            WHERE m.project_id=%s AND u.id=%s""", (project_id, user_id)).fetchone()
        return {"project_id": project_id, "current_owner_id": project['owner_id'],
                "new_owner": member, "new_owner_role": "admin", "previous_owner_role_unchanged": True}


@app.put("/api/projects/{project_id}/owner", status_code=204)
def transfer_owner(project_id: TaskId, data: MemberTarget, user: User):
    with connect() as db:
        check_owner_transfer(db, project_id, data.user_id, user)
        db.execute("UPDATE project_members SET role='admin' WHERE project_id=%s AND user_id=%s",(project_id,data.user_id))
        db.execute("UPDATE projects SET owner_id=%s WHERE id=%s",(data.user_id,project_id))
        ops.audit(db, user["id"], "owner_transferred", project_id=project_id, target_user_id=data.user_id)


@app.put("/api/projects/{project_id}/members/{member_id}/role", status_code=204)
def member_role(project_id: TaskId, member_id: TaskId, data: RoleInput, user: User):
    with connect() as db:
        project=require_manager(db,project_id,user)
        project_member(db,project_id,member_id)
        if project["owner_id"]==member_id and data.role!="admin":
            raise HTTPException(409,"The owner must be an administrator.")
        db.execute("UPDATE project_members SET role=%s WHERE project_id=%s AND user_id=%s",(data.role,project_id,member_id))
        ops.audit(db, user["id"], "member_role_changed", project_id=project_id, target_user_id=member_id, role=data.role)


@app.get("/api/projects/{project_id}/history")
def project_history(project_id: TaskId, user: User, task_id: TaskId | None=None, before: TaskId | None=None,
                    limit: Annotated[int, Field(ge=1, le=100)] = 100):
    with connect() as db:
        get_project(db,project_id,user)
        return db.execute("""SELECT h.*,u.name AS actor FROM task_history h LEFT JOIN users u ON u.id=h.actor_id
                WHERE project_id=%s AND (%s::bigint IS NULL OR task_id=%s) AND (%s::bigint IS NULL OR h.id<%s)
                AND (coalesce(current_setting('taskline.task_scope',true),'')<>'own' OR taskline_requester_can_see(h.project_id,h.task_id,%s))
                ORDER BY h.id DESC LIMIT %s""",(project_id,task_id,task_id,before,before,user["id"],limit)).fetchall()


@app.get("/api/projects/{project_id}/trend")
def completion_trend(project_id: TaskId, user: User):
    with connect() as db:
        get_project(db,project_id,user)
        return db.execute("""WITH months AS (SELECT generate_series(date_trunc('month',now())-interval '12 months',
                           date_trunc('month',now()),interval '1 month') AS m)
                SELECT to_char(m,'YYYY-MM') AS month,count(DISTINCT h.task_id) AS completed FROM months
                LEFT JOIN task_history h ON h.project_id=%s AND h.created_at>=m AND h.created_at<m+interval '1 month'
                    AND (h.action='legacy_complete' OR (h.action='status' AND h.detail->>'to'='done'))
                    AND (coalesce(current_setting('taskline.task_scope',true),'')<>'own' OR taskline_requester_can_see(h.project_id,h.task_id,%s))
                GROUP BY m ORDER BY m""",(project_id,user["id"])).fetchall()


DASHBOARD_PROJECTS_SQL = """
    SELECT p.id, p.name, p.description, u.name AS owner_name, r.role
    FROM projects p LEFT JOIN users u ON u.id=p.owner_id
    CROSS JOIN LATERAL (SELECT taskline_project_role(p.id,%s) AS role) r
    WHERE r.role IS NOT NULL AND p.archived_at IS NULL
"""


@app.get("/api/dashboard/developers")
def developer_dashboard(user: User):
    with connect() as db:
        rows = db.execute(f"""
            WITH visible AS (SELECT * FROM ({DASHBOARD_PROJECTS_SQL}) v WHERE v.role<>'requester'), work AS (
                SELECT t.* FROM tasks t JOIN visible p ON p.id=t.project_id
                WHERE t.status='doing' AND t.assignee_id IS NOT NULL AND NOT EXISTS (
                    SELECT 1 FROM tasks c WHERE c.parent_id=t.id AND c.project_id=t.project_id)
            ), people AS (
                SELECT m.project_id,m.user_id FROM project_members m JOIN visible p ON p.id=m.project_id
                UNION
                SELECT project_id,assignee_id FROM work
            )
            SELECT u.id,u.name,p.id AS project_id,p.name AS project_name,
                m.user_id IS NOT NULL AS member,t.id AS task_id,t.title,t.manual_progress AS progress,
                t.due_date,coalesce(t.due_date<current_date,false) AS overdue
            FROM people x JOIN users u ON u.id=x.user_id JOIN visible p ON p.id=x.project_id
            LEFT JOIN project_members m ON m.project_id=p.id AND m.user_id=u.id
            LEFT JOIN work t ON t.project_id=p.id AND t.assignee_id=u.id
            ORDER BY t.due_date NULLS LAST,t.id,p.name,p.id
            """, (user["id"],)).fetchall()
    people = {}
    participation = defaultdict(set)
    for row in rows:
        person = people.setdefault(row["id"], {"id": row["id"], "name": row["name"], "tasks": [], "overdue": 0})
        if row["member"]:
            participation[row["id"]].add(row["project_id"])
        if row["task_id"] is not None:
            person["tasks"].append({
                "id": row["task_id"], "title": row["title"], "progress": row["progress"],
                "due_date": row["due_date"], "overdue": row["overdue"],
                "project": {"id": row["project_id"], "name": row["project_name"]},
            })
            person["overdue"] += int(row["overdue"])
    for person in people.values():
        person["project_count"] = len(participation[person["id"]])
    return sorted(people.values(), key=lambda person: (-person["overdue"], -len(person["tasks"]), person["name"], person["id"]))


@app.get("/api/admin/dashboard")
def admin_dashboard(user: User):
    if not user["is_admin"]:
        raise HTTPException(403,"System administrator access is required.")
    return dashboard(user)


@app.get("/api/dashboard")
def dashboard(user: User):
    with connect() as db:
        return db.execute(f"""
            WITH RECURSIVE visible AS ({DASHBOARD_PROJECTS_SQL}), scoped AS (
                SELECT t.id, t.project_id, t.parent_id, t.title, t.status, t.due_date, t.assignee_id,
                    NOT EXISTS (SELECT 1 FROM tasks c WHERE c.parent_id=t.id AND c.project_id=t.project_id) AS is_leaf
                FROM tasks t JOIN visible p ON p.id=t.project_id
                WHERE p.role<>'requester' OR taskline_requester_can_see(t.project_id,t.id,%s)
            ), open_nodes(id, parent_id) AS (
                SELECT id, parent_id FROM scoped WHERE is_leaf AND status IN ('todo','doing')
                UNION
                SELECT p.id, p.parent_id FROM scoped p JOIN open_nodes c ON p.id=c.parent_id
            ), ranked AS (
                SELECT t.*, o.id IS NOT NULL AS is_open, row_number() OVER (
                    PARTITION BY t.project_id ORDER BY
                    CASE WHEN o.id IS NOT NULL THEN t.due_date END NULLS LAST, t.id
                ) AS due_rank
                FROM scoped t LEFT JOIN open_nodes o ON o.id=t.id
            )
            SELECT p.id, p.name, p.description, p.owner_name,
                CASE WHEN p.role='requester' THEN 0 ELSE (SELECT count(*) FROM project_members m WHERE m.project_id=p.id) END AS member_count,
                count(t.id) FILTER (WHERE t.is_leaf AND t.status='todo') AS todo,
                count(t.id) FILTER (WHERE t.is_leaf AND t.status='doing') AS doing,
                count(t.id) FILTER (WHERE t.is_leaf AND t.status='done') AS done,
                count(t.id) FILTER (WHERE t.is_open AND t.due_date<current_date) AS overdue,
                count(t.id) FILTER (WHERE t.is_open AND t.due_date BETWEEN current_date AND current_date+7) AS soon,
                coalesce(jsonb_agg(jsonb_build_object('id',t.id,'title',t.title,'date',t.due_date,
                    'assignee',a.name,'is_leaf',t.is_leaf,'days',t.due_date-current_date) ORDER BY t.due_date,t.id)
                    FILTER (WHERE t.due_rank<=5 AND t.is_open AND t.due_date IS NOT NULL),'[]') AS deadlines,
                coalesce(jsonb_agg(jsonb_build_object('id',t.id,'title',t.title,'date',t.due_date,
                    'days',t.due_date-current_date) ORDER BY t.due_date,t.id)
                    FILTER (WHERE t.is_leaf AND t.assignee_id=%s AND t.is_open),'[]') AS my_tasks
            FROM visible p LEFT JOIN ranked t ON t.project_id=p.id LEFT JOIN users a ON a.id=t.assignee_id
            GROUP BY p.id,p.name,p.description,p.owner_name,p.role ORDER BY overdue DESC,soon DESC,p.name,p.id
            """, (user["id"], user["id"], user["id"])).fetchall()


class CapacityInput(BaseModel):
    day: date
    capacity: int = Field(ge=0,le=100)


@app.put("/api/availability/me", status_code=204)
def set_availability(data: CapacityInput,user: User):
    with connect() as db:
        db.execute("""INSERT INTO availability VALUES(%s,%s,%s) ON CONFLICT(user_id,day) DO UPDATE SET
                   capacity=excluded.capacity""",(user["id"],data.day,data.capacity))


@app.get("/api/availability/me")
def my_availability(user: User):
    with connect() as db:
        return db.execute("SELECT day,capacity FROM availability WHERE user_id=%s ORDER BY day",(user["id"],)).fetchall()


@app.get("/api/projects/{project_id}/availability")
def team_availability(project_id: TaskId, day: date, user: User):
    with connect() as db:
        if not permissions.sees_all_tasks(get_project(db,project_id,user)["role"]):
            raise HTTPException(403,"Team availability is not available to requesters.")
        return db.execute("""SELECT u.id,u.name,coalesce(a.capacity,%s) AS capacity FROM project_members m
                JOIN users u ON u.id=m.user_id LEFT JOIN availability a ON a.user_id=u.id AND a.day=%s
                WHERE m.project_id=%s ORDER BY u.name,u.id""",(100 if day.weekday()<5 else 0,day,project_id)).fetchall()


class ProjectFeatures(BaseModel):
    model_config = {'extra': 'forbid'}
    roster_enabled: bool | None = None
    documents_enabled: bool | None = None

    @model_validator(mode='after')
    def valid_features(self):
        if not self.model_fields_set or any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError('Provide at least one non-null project feature.')
        return self


@app.put("/api/projects/{project_id}/features", status_code=204)
def set_project_features(project_id: TaskId, data: ProjectFeatures, user: User):
    with connect() as db:
        require_manager(db, project_id, user)
        if data.documents_enabled is True and not document_storage.enabled():
            raise HTTPException(409, 'Documents are disabled on this server.')
        db.execute("""UPDATE projects SET roster_enabled=COALESCE(%s,roster_enabled),
            documents_enabled=COALESCE(%s,documents_enabled) WHERE id=%s""",
            (data.roster_enabled, data.documents_enabled, project_id))


def roster_project(db, project_id, user):
    project = get_project(db, project_id, user)
    if not project["roster_enabled"] or not permissions.sees_all_tasks(project["role"]):
        raise HTTPException(404, "The roster is disabled for this project.")
    return project


@app.get("/api/projects/{project_id}/roster")
def monthly_roster(project_id: TaskId, month: date, user: User):
    with connect() as db:
        roster_project(db, project_id, user)
        return db.execute("""SELECT a.user_id,a.day,CASE WHEN a.capacity > 0 THEN 100 ELSE 0 END AS capacity FROM availability a
            JOIN project_members m ON m.user_id=a.user_id AND m.project_id=%s
            JOIN users u ON u.id=m.user_id
            WHERE u.roster_managed AND a.day >= %s AND a.day < %s::date + interval '1 month' ORDER BY a.user_id,a.day""",
            (project_id, month.replace(day=1), month.replace(day=1))).fetchall()


class RosterMembership(BaseModel):
    managed: bool


def require_roster_editor(db, project_id, member_id, user):
    project = roster_project(db, project_id, user)
    if project["role"] != "admin" and (project["role"] in ("requester", "viewer") or member_id != user["id"]):
        raise HTTPException(403, "Only administrators can edit another member’s roster.")


@app.put("/api/projects/{project_id}/roster/members/{member_id}", status_code=204)
def roster_membership(project_id: TaskId, member_id: TaskId, data: RosterMembership, user: User):
    with connect() as db:
        require_roster_editor(db, project_id, member_id, user)
        if not db.execute("UPDATE users u SET roster_managed=%s FROM project_members m WHERE m.project_id=%s AND m.user_id=%s AND u.id=m.user_id",
                          (data.managed, project_id, member_id)).rowcount:
            raise HTTPException(422, "Select a project member.")


class RosterDates(BaseModel):
    user_id: TaskId
    start: date
    end: date


class RosterRange(RosterDates):
    capacity: Literal[0, 100]


class RosterBatch(BaseModel):
    user_ids: list[TaskId] = Field(min_length=1, max_length=500)
    start: date
    end: date


def check_roster_range(db, project_id, data, user):
    if data.start > data.end or data.start.replace(day=1) != data.end.replace(day=1):
        raise HTTPException(422, "Select start and end dates in the same month.")
    require_roster_editor(db, project_id, data.user_id, user)
    member = db.execute("SELECT u.roster_managed FROM users u JOIN project_members m ON m.user_id=u.id WHERE m.project_id=%s AND u.id=%s FOR SHARE",
                        (project_id, data.user_id)).fetchone()
    if not member:
        raise HTTPException(422, "Select a project member.")
    if not member["roster_managed"]:
        raise HTTPException(409, "Add the member to scheduling before entering availability.")


@app.delete("/api/projects/{project_id}/roster/members/{member_id}/month", status_code=204)
def reset_roster_month(project_id: TaskId, member_id: TaskId, month: date, user: User):
    first_day = month.replace(day=1)
    with connect() as db:
        check_roster_range(db, project_id, RosterDates(user_id=member_id, start=first_day, end=first_day), user)
        db.execute("""INSERT INTO availability(user_id,day,capacity)
            SELECT %s, %s::date + n, 0 FROM generate_series(0,
                (%s::date + interval '1 month')::date - %s::date - 1) AS n
            ON CONFLICT(user_id,day) DO UPDATE SET capacity=0""",
            (member_id, first_day, first_day, first_day))


@app.put("/api/projects/{project_id}/roster", status_code=204)
def update_roster(project_id: TaskId, data: RosterRange, user: User):
    with connect() as db:
        check_roster_range(db, project_id, data, user)
        db.execute("""INSERT INTO availability(user_id,day,capacity)
            SELECT %s,%s::date+n,%s FROM generate_series(0,%s::date-%s::date) AS n
            ON CONFLICT(user_id,day) DO UPDATE SET capacity=excluded.capacity""",
            (data.user_id, data.start, data.capacity, data.end, data.start))

@app.post("/api/projects/{project_id}/roster/toggle")
def toggle_roster(project_id: TaskId, data: RosterDates, user: User):
    with connect() as db:
        check_roster_range(db, project_id, data, user)
        return db.execute("""INSERT INTO availability(user_id, day, capacity)
            SELECT %s, day, CASE WHEN extract(isodow FROM day) >= 6 THEN 100 ELSE 0 END
            FROM (SELECT %s::date + n AS day FROM generate_series(0,%s::date-%s::date) AS n) dates
            ORDER BY day
            ON CONFLICT(user_id,day) DO UPDATE SET capacity=CASE WHEN availability.capacity>0 THEN 0 ELSE 100 END
            RETURNING day,capacity""", (data.user_id, data.start, data.end, data.start)).fetchall()


@app.post("/api/projects/{project_id}/roster/toggle/batch")
def toggle_roster_batch(project_id: TaskId, data: RosterBatch, user: User):
    member_ids = sorted(set(data.user_ids))
    with connect() as db:
        for member_id in member_ids:
            check_roster_range(db, project_id, RosterDates(user_id=member_id, start=data.start, end=data.end), user)
        return db.execute("""INSERT INTO availability(user_id,day,capacity)
            SELECT member_id, day, CASE WHEN extract(isodow FROM day) >= 6 THEN 100 ELSE 0 END
            FROM unnest(%s::bigint[]) AS member_id
            CROSS JOIN (SELECT %s::date + n AS day FROM generate_series(0,%s::date-%s::date) AS n) dates
            ORDER BY member_id,day
            ON CONFLICT(user_id,day) DO UPDATE SET capacity=CASE WHEN availability.capacity>0 THEN 0 ELSE 100 END
            RETURNING user_id,day,capacity""", (member_ids, data.start, data.end, data.start)).fetchall()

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

document_search.install_document_search(app)
app.include_router(document_sharing.router_for(sys.modules[__name__]))
documents.install_documents(app, connect, User)
app.include_router(document_wiki.router_for(sys.modules[__name__]))

app.include_router(wiki_images.router_for(sys.modules[__name__]))
app.include_router(wiki_pages.router_for(sys.modules[__name__]))
app.include_router(notifications.router_for(sys.modules[__name__]))
app.include_router(lifecycle.router_for(sys.modules[__name__]))
app.include_router(account_recovery.router_for(sys.modules[__name__]))
