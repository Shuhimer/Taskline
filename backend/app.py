import hashlib
import os
import re
import secrets
from datetime import date
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote

import psycopg
from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from pydantic import BaseModel, Field, StringConstraints, model_validator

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

    @model_validator(mode="after")
    def valid_interval(self):
        if self.planned_start and self.due_date and self.planned_start > self.due_date:
            raise ValueError("마감일은 계획 시작일 이후여야 합니다.")
        return self


class TaskFields(TaskSchedule):
    title: Name
    description: Description = ""
    priority: Priority = "normal"


class TaskInput(TaskFields):
    parent_id: TaskId | None = None


class ImportTask(TaskFields):
    key: ImportKey
    parent_key: ImportKey | None = None


class TaskImport(BaseModel):
    parent_id: TaskId | None = None
    tasks: list[ImportTask] = Field(min_length=1, max_length=500)


class ParentChange(BaseModel):
    parent_id: TaskId | None


class TaskAction(BaseModel):
    action: Literal["claim", "complete", "release", "reject", "reopen"]


class CommentInput(BaseModel):
    body: CommentText


class TokenRequest(BaseModel):
    pass


def connect():
    return psycopg.connect(os.getenv("DATABASE_URL", ""), row_factory=dict_row)


@asynccontextmanager
async def lifespan(_app):
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(78516431)")
        db.execute(Path(__file__).with_name("schema.sql").read_text())
    yield


app = FastAPI(lifespan=lifespan, title="Taskline API", docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)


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
        raise HTTPException(401, "로그인이 필요합니다.")
    with connect() as db:
        user = db.execute(
            """SELECT u.id, u.name, u.email, u.can_create, u.is_admin FROM sessions s JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = %s AND s.expires_at > now()""",
            (token_digest(token),),
        ).fetchone()
    if user is None:
        raise HTTPException(401, "로그인 세션이 만료되었습니다.")
    return user


bearer = HTTPBearer(auto_error=False, scheme_name="TasklineToken")


def current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
):
    if "authorization" not in request.headers:
        return session_user(request)
    if credentials is not None:
        with connect() as db:
            user = db.execute(
                """SELECT u.id, u.name, u.email, u.can_create, u.is_admin FROM api_tokens t JOIN users u ON u.id = t.user_id
                WHERE t.token_hash = %s AND t.expires_at > now()""",
                (token_digest(credentials.credentials),),
            ).fetchone()
        if user is not None:
            return user
    raise HTTPException(401, "유효한 API 토큰이 필요합니다.", headers={"WWW-Authenticate": "Bearer"})


User = Annotated[dict, Depends(current_user)]
SessionUser = Annotated[dict, Depends(session_user)]


@app.get("/api/health")
def health():
    with connect() as db:
        db.execute("SELECT 1")
    return {"status": "ok"}


@app.get("/api/auth/config")
def auth_config():
    return {"signup_code_required": bool(os.getenv("SIGNUP_CODE"))}


@app.post("/api/auth/register", status_code=201)
def register(data: Registration, response: Response):
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", data.email):
        raise HTTPException(422, "이메일 주소를 확인하세요.")
    signup_code = os.getenv("SIGNUP_CODE")
    if signup_code and not secrets.compare_digest(signup_code.encode(), data.signup_code.encode()):
        raise HTTPException(403, "가입 코드가 올바르지 않습니다.")
    salt = secrets.token_bytes(16)
    stored = salt.hex() + ":" + password_digest(data.password, salt)
    try:
        with connect() as db:
            user = db.execute(
                "INSERT INTO users (name, email, password_hash) VALUES (%s, %s, %s) RETURNING id, name, email, can_create, is_admin",
                (data.name, data.email, stored),
            ).fetchone()
            start_session(db, response, user["id"])
    except UniqueViolation:
        raise HTTPException(409, "이미 가입한 이메일입니다.") from None
    return user


@app.post("/api/auth/login")
def login(data: Credentials, response: Response):
    with connect() as db:
        user = db.execute(
            "SELECT id, name, email, password_hash, can_create, is_admin FROM users WHERE email = %s", (data.email,)
        ).fetchone()
        salt, digest = user.pop("password_hash").split(":") if user else ("00" * 16, "0" * 128)
        matches = secrets.compare_digest(password_digest(data.password, bytes.fromhex(salt)), digest)
        if user is None or not matches:
            raise HTTPException(401, "이메일 또는 비밀번호를 확인하세요.")
        start_session(db, response, user["id"])
    return user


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


class MemberRole(MemberInput):
    role: Literal["admin", "developer"] = "developer"


class ProjectAccess(BaseModel):
    public_intake: bool


class CreationPermission(MemberInput):
    allowed: bool


@app.get("/api/admin/project-creation")
def list_creators(user: User):
    if not user["is_admin"]:
        raise HTTPException(403, "관리자 권한이 필요합니다.")
    with connect() as db:
        return db.execute("SELECT name, email, is_admin FROM users WHERE is_admin OR can_create ORDER BY name, id").fetchall()


@app.put("/api/admin/project-creation")
def creation_permission(data: CreationPermission, user: User):
    if not user["is_admin"]:
        raise HTTPException(403, "관리자 권한이 필요합니다.")
    with connect() as db:
        if not data.allowed and db.execute("SELECT 1 FROM users WHERE email=%s AND is_admin", (data.email,)).fetchone():
            raise HTTPException(409, "전체 관리자는 항상 프로젝트를 생성할 수 있습니다.")
        account = db.execute("UPDATE users SET can_create = %s WHERE email = %s RETURNING id, name, can_create",
                             (data.allowed, data.email)).fetchone()
        if not account:
            raise HTTPException(404, "등록된 계정을 찾을 수 없습니다.")
        return account


@app.get("/api/projects")
def projects(user: User):
    with connect() as db:
        return db.execute("""SELECT p.id, p.name, p.description, p.owner_id, p.public_intake FROM projects p
            WHERE p.public_intake OR %s OR EXISTS (SELECT 1 FROM project_members m WHERE m.project_id=p.id AND m.user_id=%s)
            ORDER BY p.id""", (user["is_admin"], user["id"])).fetchall()


@app.post("/api/projects", status_code=201)
def create_project(data: ProjectInput, user: User):
    if not (user["is_admin"] or user["can_create"]):
        raise HTTPException(403, "프로젝트 생성 권한이 필요합니다.")
    with connect() as db:
        project = db.execute(
            "INSERT INTO projects (name, description, owner_id, public_intake) VALUES (%s, %s, %s, %s) RETURNING id, name, description, owner_id, public_intake",
            (data.name, data.description, user["id"], data.public_intake),
        ).fetchone()
        db.execute("INSERT INTO project_members (project_id,user_id,role) VALUES (%s, %s, 'admin')", (project["id"], user["id"]))
        return project


def get_project(db, project_id, user, *, lock=False):
    query = "SELECT id, name, description, owner_id, public_intake FROM projects WHERE id=%s"
    project = db.execute(query + (" FOR UPDATE" if lock else " FOR SHARE"), (project_id,)).fetchone()
    member = db.execute("SELECT role FROM project_members WHERE project_id=%s AND user_id=%s",
                        (project_id, user["id"])).fetchone()
    if not project or not (project["public_intake"] or member or user["is_admin"]):
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    project["role"] = "admin" if user["is_admin"] or project["owner_id"] == user["id"] else member["role"] if member else "guest"
    return project


def require_manager(db, project_id, user):
    project = get_project(db, project_id, user, lock=True)
    if project["role"] != "admin":
        raise HTTPException(403, "프로젝트 관리자 권한이 필요합니다.")
    return project


@app.put("/api/projects/{project_id}/access")
def project_access(project_id: TaskId, data: ProjectAccess, user: User):
    with connect() as db:
        require_manager(db, project_id, user)
        return db.execute("UPDATE projects SET public_intake=%s WHERE id=%s RETURNING public_intake",
                          (data.public_intake, project_id)).fetchone()


@app.post("/api/projects/{project_id}/members")
def assign_member(project_id: TaskId, data: MemberRole, user: User):
    with connect() as db:
        project = require_manager(db, project_id, user)
        member = db.execute("SELECT id, name FROM users WHERE email=%s", (data.email,)).fetchone()
        if not member:
            raise HTTPException(404, "등록된 계정을 찾을 수 없습니다.")
        if member["id"] == project["owner_id"] and data.role != "admin":
            raise HTTPException(409, "소유자의 관리자 권한은 유지해야 합니다.")
        db.execute("""INSERT INTO project_members (project_id,user_id,role) VALUES (%s,%s,%s)
                   ON CONFLICT (project_id,user_id) DO UPDATE SET role=excluded.role""",
                   (project_id, member["id"], data.role))
        return member


@app.delete("/api/projects/{project_id}/members/{member_id}", status_code=204)
def remove_member(project_id: TaskId, member_id: TaskId, user: User):
    with connect() as db:
        project = require_manager(db, project_id, user)
        if project["owner_id"] == member_id:
            raise HTTPException(409, "프로젝트 소유자는 해제할 수 없습니다.")
        if db.execute("SELECT 1 FROM tasks WHERE project_id=%s AND assignee_id=%s AND status='doing'",
                      (project_id, member_id)).fetchone():
            raise HTTPException(409, "진행 중인 작업을 먼저 완료하거나 반납하세요.")
        db.execute("DELETE FROM project_members WHERE project_id=%s AND user_id=%s", (project_id, member_id))


def get_task(db, project_id, task_id):
    task = db.execute(
        "SELECT id, status, assignee_id FROM tasks WHERE project_id = %s AND id = %s",
        (project_id, task_id),
    ).fetchone()
    if task is None:
        raise HTTPException(404, "태스크를 찾을 수 없습니다.")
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
        raise HTTPException(409, "진행 중인 작업을 먼저 완료하거나 반납하세요.")
    if parent["status"] == "rejected":
        raise HTTPException(409, "반려된 태스크에는 하위 태스크를 추가할 수 없습니다.")
    db.execute("UPDATE tasks SET status = 'todo', assignee_id = NULL, started_at=NULL, ended_at=NULL WHERE id = %s", (parent_id,))


def insert_task(db, project_id, parent_id, data):
    return db.execute(
        """INSERT INTO tasks (project_id, parent_id, title, description, priority, planned_start, due_date)
        VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id""",
        (project_id, parent_id, data.title, data.description, data.priority, data.planned_start, data.due_date),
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
        task["progress"] = task["completed"] * 100 // task["total"] if task["total"] else 0

    roots = children[None]
    totals = {key: sum(root[key] for root in roots) for key in ("total", "completed", "active")}
    totals["progress"] = totals["completed"] * 100 // totals["total"] if totals["total"] else 0
    return ordered, totals


@app.get("/api/projects/{project_id}")
def project_workspace(project_id: TaskId, user: User, include_closed: bool = False):
    with connect() as db:
        project = get_project(db, project_id, user)
        tasks = db.execute(
            """SELECT t.id, t.parent_id, t.title, t.description, t.priority, t.status,
            t.planned_start, t.due_date, t.started_at, t.ended_at, t.assignee_id, u.name AS assignee_name FROM tasks t
            LEFT JOIN users u ON u.id = t.assignee_id
            WHERE t.project_id = %s ORDER BY t.id""",
            (project_id,),
        ).fetchall()
        links = defaultdict(list)
        for edge in db.execute("SELECT first_id, second_id FROM task_relations WHERE project_id=%s ORDER BY first_id, second_id", (project_id,)):
            links[edge["first_id"]].append(edge["second_id"])
            links[edge["second_id"]].append(edge["first_id"])
        for task in tasks:
            task["related_ids"] = links[task["id"]]
        members = db.execute("""SELECT u.id, u.name, m.role FROM users u JOIN project_members m ON m.user_id=u.id
                                WHERE m.project_id=%s ORDER BY u.name, u.id""", (project_id,)).fetchall()

    tasks, totals = summarize(tasks)
    if not include_closed:
        tasks = [task for task in tasks if task["status"] in ("todo", "doing")]
    return {"project": project, "tasks": tasks, "totals": totals, "members": members}


@app.post("/api/projects/{project_id}/tasks", status_code=201)
def create_task(project_id: TaskId, data: TaskInput, user: User):
    with connect() as db:
        project = get_project(db, project_id, user, lock=True)
        if project["role"] == "guest" and data.parent_id is not None:
            raise HTTPException(403, "공개 접수는 최상위에 등록하세요.")
        prepare_parent(db, project_id, data.parent_id)
        return insert_task(db, project_id, data.parent_id, data)


def order_import(tasks):
    by_key = {task.key: task for task in tasks}
    if len(by_key) != len(tasks):
        raise HTTPException(422, "가져오기 파일에 중복된 key가 있습니다.")

    children = defaultdict(list)
    for task in tasks:
        if task.parent_key is not None and task.parent_key not in by_key:
            raise HTTPException(422, f"상위 태스크 key를 찾을 수 없습니다. ({task.parent_key})")
        children[task.parent_key].append(task)

    queue = deque(children[None])
    ordered = []
    while queue:
        task = queue.popleft()
        ordered.append(task)
        queue.extend(children[task.key])
    if len(ordered) != len(tasks):
        raise HTTPException(422, "태스크의 상위 관계가 순환합니다.")
    return ordered


@app.post("/api/projects/{project_id}/tasks/import", status_code=201)
def import_tasks(project_id: TaskId, data: TaskImport, user: User):
    ordered = order_import(data.tasks)
    ids = {}
    with connect() as db:
        project = get_project(db, project_id, user, lock=True)
        if project["role"] == "guest" and data.parent_id is not None:
            raise HTTPException(403, "공개 접수는 최상위에 등록하세요.")
        prepare_parent(db, project_id, data.parent_id)
        for task in ordered:
            parent_id = data.parent_id if task.parent_key is None else ids[task.parent_key]
            ids[task.key] = insert_task(db, project_id, parent_id, task)["id"]
    return {"count": len(ids), "ids": ids}


def require_task_editor(db, project_id, user):
    if get_project(db, project_id, user, lock=True)["role"] == "guest":
        raise HTTPException(403, "프로젝트 개발자 권한이 필요합니다.")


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
                raise HTTPException(409, "자신이나 하위 태스크로 이동할 수 없습니다.")
        prepare_parent(db, project_id, data.parent_id)
        old_parent = db.execute("SELECT parent_id FROM tasks WHERE id=%s", (task_id,)).fetchone()["parent_id"]
        db.execute("UPDATE tasks SET parent_id=%s WHERE id=%s", (data.parent_id, task_id))
        if old_parent and not has_children(db, project_id, old_parent):
            db.execute("UPDATE tasks SET started_at=NULL, ended_at=NULL WHERE id=%s", (old_parent,))


@app.put("/api/projects/{project_id}/tasks/{task_id}/related/{other_id}", status_code=204)
def link_tasks(project_id: TaskId, task_id: TaskId, other_id: TaskId, user: User):
    with connect() as db:
        require_task_editor(db, project_id, user)
        get_task(db, project_id, task_id)
        get_task(db, project_id, other_id)
        if task_id == other_id:
            raise HTTPException(422, "다른 태스크를 선택하세요.")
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
        return db.execute(
            "UPDATE tasks SET planned_start = %s, due_date = %s WHERE id = %s RETURNING planned_start, due_date",
            (data.planned_start, data.due_date, task_id),
        ).fetchone()


@app.patch("/api/projects/{project_id}/tasks/{task_id}")
def change_task(project_id: TaskId, task_id: TaskId, data: TaskAction, user: User):
    with connect() as db:
        require_task_editor(db, project_id, user)
        task = get_task(db, project_id, task_id)
        if has_children(db, project_id, task_id):
            raise HTTPException(409, "최하위 태스크에서만 작업 상태를 바꿀 수 있습니다.")

        status, owner = task["status"], task["assignee_id"]
        if data.action == "claim":
            if status == "todo":
                status, owner = "doing", user["id"]
            elif status != "doing" or owner != user["id"]:
                raise HTTPException(409, "이미 배정되었거나 완료된 작업입니다.")
        elif data.action == "complete":
            if owner != user["id"] or status not in ("doing", "done"):
                raise HTTPException(409, "본인이 가져온 작업만 완료할 수 있습니다.")
            status = "done"
        elif data.action == "reject":
            if status == "todo" or (status == "doing" and owner == user["id"]):
                status, owner = "rejected", None
            elif status != "rejected":
                raise HTTPException(409, "미배정 태스크 또는 본인이 진행 중인 태스크만 반려할 수 있습니다.")
        elif data.action == "reopen":
            if status not in ("done", "rejected", "todo"):
                raise HTTPException(409, "이미 진행 중인 작업입니다.")
            status, owner = "todo", None
        elif status == "doing" and owner == user["id"]:
            status, owner = "todo", None
        elif status != "todo":
            raise HTTPException(409, "본인이 진행 중인 작업만 반납할 수 있습니다.")

        if status == task["status"]:
            return task
        return db.execute(
            """UPDATE tasks SET started_at = CASE WHEN %s = 'doing' THEN now()
                WHEN %s = 'todo' THEN NULL ELSE started_at END,
            ended_at = CASE WHEN %s IN ('done', 'rejected') THEN now() ELSE NULL END,
            status = %s, assignee_id = %s WHERE id = %s RETURNING id, status, assignee_id""",
            (status, status, status, status, owner, task_id),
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
            """SELECT a.id, a.filename, a.size_bytes, a.created_at, u.name AS uploader_name
            FROM task_attachments a JOIN users u ON u.id = a.uploaded_by
            WHERE a.task_id = %s ORDER BY a.id""",
            (task_id,),
        ).fetchall()
    return {"comments": comments, "attachments": attachments}


@app.post("/api/projects/{project_id}/tasks/{task_id}/comments", status_code=201)
def add_comment(project_id: TaskId, task_id: TaskId, comment: CommentInput, user: User):
    with connect() as db:
        get_project(db, project_id, user)
        get_task(db, project_id, task_id)
        return db.execute(
            """INSERT INTO task_comments (task_id, author_id, body)
            VALUES (%s, %s, %s) RETURNING id""",
            (task_id, user["id"], comment.body),
        ).fetchone()


@app.post("/api/projects/{project_id}/tasks/{task_id}/attachments", status_code=201)
def add_attachment(
    project_id: TaskId, task_id: TaskId, user: User, file: Annotated[UploadFile, File()],
):
    filename = re.split(r"[/\\]", file.filename or "")[-1].strip()
    if not filename or len(filename) > 255 or any(ord(char) < 32 for char in filename):
        raise HTTPException(422, "첨부파일 이름을 확인하세요.")
    content = file.file.read(MAX_ATTACHMENT + 1)
    if not content or len(content) > MAX_ATTACHMENT:
        raise HTTPException(422, "첨부파일은 1바이트 이상 10MB 이하여야 합니다.")
    with connect() as db:
        get_project(db, project_id, user)
        get_task(db, project_id, task_id)
        return db.execute(
            """INSERT INTO task_attachments (task_id, uploaded_by, filename, size_bytes, content)
            VALUES (%s, %s, %s, %s, %s) RETURNING id""",
            (task_id, user["id"], filename, len(content), content),
        ).fetchone()


@app.get("/api/projects/{project_id}/tasks/{task_id}/attachments/{attachment_id}")
def download_attachment(project_id: TaskId, task_id: TaskId, attachment_id: TaskId, user: User):
    with connect() as db:
        get_project(db, project_id, user)
        attachment = db.execute(
            """SELECT a.filename, a.content FROM task_attachments a JOIN tasks t ON t.id = a.task_id
            WHERE t.project_id = %s AND t.id = %s AND a.id = %s""",
            (project_id, task_id, attachment_id),
        ).fetchone()
    if attachment is None:
        raise HTTPException(404, "첨부파일을 찾을 수 없습니다.")
    return Response(
        content=attachment["content"], media_type="application/octet-stream",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(attachment["filename"], safe=""),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


if __package__:
    from . import agent
else:
    import agent


@app.get("/api/agent/status")
def agent_status(user: User):
    return agent.status()


@app.post("/api/agent/chat")
async def agent_chat(request: Request, data: agent.Chat, user: User):
    return await agent.run_chat(request, data, user)
