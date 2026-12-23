"""In-app notifications: assignments, comments, request status changes and deadline reminders."""
import asyncio
import logging
import re
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

STATUS_LABEL = {"todo": "To do", "doing": "In progress", "done": "Done", "rejected": "Rejected"}
REMINDER_INTERVAL_SECONDS = 3600


def notify(db, user_id, kind, *, actor_id=None, project_id=None, task_id=None, title="", body="", dedupe_key=None):
    """Queue one notification; never notifies the person who caused the event."""
    if user_id is None or user_id == actor_id:
        return
    db.execute("""INSERT INTO notifications(user_id,kind,project_id,task_id,actor_id,title,body,dedupe_key)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
        (user_id, kind, project_id, task_id, actor_id, title[:300], body[:500], dedupe_key))


MENTION = re.compile(r"@\[([^\]\n]{1,120})\]\(mention:(\d{1,18})\)")


def plain_text(body):
    """The comment as people read it: mention tokens become @Name."""
    return MENTION.sub(lambda m: "@" + m.group(1), body)


def like_pattern(query):
    return "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def mentionable(db, project_id, task_id, query="", limit=8):
    """People who may be mentioned on a task: those who can see it (requesters only see their own requests)."""
    return db.execute("""WITH pool AS (
            SELECT user_id AS id FROM project_members WHERE project_id=%s
            UNION SELECT owner_id FROM projects WHERE id=%s
            UNION SELECT created_by FROM tasks WHERE id=%s
            UNION SELECT id FROM users WHERE is_admin)
        SELECT u.id, u.name FROM pool JOIN users u ON u.id=pool.id
        WHERE u.name ILIKE %s ESCAPE '\\' AND taskline_project_role(%s,u.id) IS NOT NULL
          AND (taskline_project_role(%s,u.id) <> 'requester' OR (%s,%s) IN (SELECT project_id,id FROM taskline_own_tasks(u.id)))
        ORDER BY u.name, u.id LIMIT %s""",
        (project_id, project_id, task_id, like_pattern(query), project_id, project_id, project_id, task_id, limit)).fetchall()


def resolve_mentions(db, project_id, task_id, body):
    """Canonicalise mention tokens against the database and return (body, mentioned user ids).

    A token whose user cannot see the task is reduced to plain @Name so nobody is notified or exposed."""
    found = {int(m.group(2)) for m in MENTION.finditer(body)}
    if not found:
        return body, []
    allowed = {row["id"]: row["name"] for row in db.execute(
        """SELECT u.id, u.name FROM users u WHERE u.id = ANY(%s) AND taskline_project_role(%s,u.id) IS NOT NULL
           AND (taskline_project_role(%s,u.id) <> 'requester' OR (%s,%s) IN (SELECT project_id,id FROM taskline_own_tasks(u.id)))""",
        (list(found), project_id, project_id, project_id, task_id)).fetchall()}
    def rewrite(m):
        uid = int(m.group(2))
        return f"@[{allowed[uid]}](mention:{uid})" if uid in allowed else "@" + m.group(1)
    return MENTION.sub(rewrite, body), sorted(allowed)


def task_people(db, task_id):
    return db.execute("SELECT title, created_by, assignee_id FROM tasks WHERE id=%s", (task_id,)).fetchone()


def notify_project_managers(db, project_id, kind, *, actor_id, task_id, title, body=""):
    for row in db.execute("SELECT user_id FROM project_members WHERE project_id=%s AND role IN ('admin','developer')", (project_id,)).fetchall():
        notify(db, row["user_id"], kind, actor_id=actor_id, project_id=project_id, task_id=task_id, title=title, body=body)


def send_deadline_reminders(db):
    """One reminder per task and day for assignees whose active task is overdue or due within a day."""
    db.execute("""INSERT INTO notifications(user_id,kind,project_id,task_id,title,body,dedupe_key)
        SELECT t.assignee_id, CASE WHEN t.due_date < current_date THEN 'overdue' ELSE 'due_soon' END, t.project_id, t.id, t.title,
               to_char(t.due_date,'YYYY-MM-DD'),
               CASE WHEN t.due_date < current_date THEN 'overdue' ELSE 'due_soon' END || ':' || t.id || ':' || current_date
        FROM tasks t JOIN projects p ON p.id=t.project_id AND p.archived_at IS NULL
        WHERE t.task_kind='task' AND t.status='doing' AND t.assignee_id IS NOT NULL AND t.due_date IS NOT NULL AND t.due_date <= current_date + 1
          AND NOT EXISTS (SELECT 1 FROM tasks c WHERE c.parent_id=t.id AND c.project_id=t.project_id)
        ON CONFLICT DO NOTHING""")


async def reminder_loop(connect, beat=None):
    # Wait before the first pass so startup stays quick and several instances do not all run at once.
    await asyncio.sleep(60)
    while True:
        try:
            def run():
                with connect() as db:
                    if db.execute("SELECT pg_try_advisory_xact_lock(78516433) AS ok").fetchone()["ok"]:
                        send_deadline_reminders(db)
            await asyncio.to_thread(run)
            if beat:
                await asyncio.to_thread(beat, "deadline_reminders", REMINDER_INTERVAL_SECONDS)
        except Exception:
            logging.getLogger(__name__).exception("Failed to send deadline reminders")
            if beat:
                await asyncio.to_thread(beat, "deadline_reminders", REMINDER_INTERVAL_SECONDS, "failed")
        await asyncio.sleep(REMINDER_INTERVAL_SECONDS)


class ReadRequest(BaseModel):
    model_config = {"extra": "forbid"}
    ids: list[int] | None = Field(default=None, max_length=200)


def router_for(main):
    router = APIRouter(tags=["Notifications"])
    User = main.User

    @router.get("/api/notifications")
    def list_notifications(user: User, unread: bool = False, before: Annotated[int | None, Query(gt=0)] = None,
                           limit: Annotated[int, Query(ge=1, le=100)] = 30):
        with main.connect() as db:
            rows = db.execute("""SELECT n.id,n.kind,n.project_id,n.task_id,n.title,n.body,n.created_at,n.read_at,
                    p.name AS project_name, a.name AS actor_name
                FROM notifications n LEFT JOIN projects p ON p.id=n.project_id LEFT JOIN users a ON a.id=n.actor_id
                WHERE n.user_id=%s AND (NOT %s OR n.read_at IS NULL) AND (%s::bigint IS NULL OR n.id < %s)
                    AND (n.project_id IS NULL OR taskline_project_role(n.project_id,%s) IS NOT NULL)
                ORDER BY n.id DESC LIMIT %s""", (user["id"], unread, before, before, user["id"], limit)).fetchall()
            unread_count = db.execute("""SELECT count(*) AS n FROM notifications n WHERE n.user_id=%s AND n.read_at IS NULL
                AND (n.project_id IS NULL OR taskline_project_role(n.project_id,%s) IS NOT NULL)""", (user["id"], user["id"])).fetchone()["n"]
        return {"items": rows, "unread": unread_count}

    @router.post("/api/notifications/read", status_code=204)
    def mark_read(data: ReadRequest, user: User):
        with main.connect() as db:
            db.execute("""UPDATE notifications SET read_at=now() WHERE user_id=%s AND read_at IS NULL AND (%s::bigint[] IS NULL OR id=ANY(%s))""",
                       (user["id"], data.ids, data.ids))

    return router
