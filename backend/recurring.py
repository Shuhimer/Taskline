"""Task templates and recurring rules (owner and developer access; requesters and viewers have none)."""
import asyncio
import json
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, model_validator

try:
    from . import cron
except ImportError:
    import cron

MAX_TEMPLATES = 50
MAX_RULES = 50
MAX_ITEMS = 100
SCHEDULER_INTERVAL_SECONDS = 60
RETRY_MINUTES = (1, 5, 15)   # after the 1st..3rd failed attempt; the 4th gives up until the next period
Offset = Annotated[int, Field(ge=-3650, le=3650)]


def models(main):
    """Pydantic models built from the app's shared field types."""
    class TemplateItem(BaseModel):
        task_kind: Literal["task", "group"] = "task"
        title: main.Name
        description: main.Description = ""
        priority: main.Priority = "normal"
        parent: int | None = Field(default=None, ge=0)
        start_offset: Offset | None = None
        due_offset: Offset | None = None

        @model_validator(mode="after")
        def ordered_offsets(self):
            if self.task_kind == "group" and (
                    self.priority != "normal" or self.start_offset is not None or self.due_offset is not None):
                raise ValueError("A classification group cannot have a schedule or priority.")
            if None not in (self.start_offset, self.due_offset) and self.start_offset > self.due_offset:
                raise ValueError("The due offset must not be before the start offset.")
            return self

    class TemplateInput(BaseModel):
        name: main.Name
        items: list[TemplateItem] = Field(min_length=1, max_length=MAX_ITEMS)

        @model_validator(mode="after")
        def parents_come_first(self):
            for index, item in enumerate(self.items):
                if item.parent is not None and item.parent >= index:
                    raise ValueError("A parent must appear before its children.")
            return self

    class TemplateApply(BaseModel):
        start_date: date | None = None
        parent_id: main.TaskId | None = None

    class TemplateFromTask(BaseModel):
        name: main.Name
        task_id: main.TaskId
        include_dates: bool = True

    class RuleFields(BaseModel):
        task_kind: Literal["task"] = "task"
        name: main.Name
        cron: Annotated[str, Field(min_length=9, max_length=100)]
        timezone: Annotated[str, Field(min_length=1, max_length=64)] = "UTC"
        template_id: main.TaskId | None = None
        title: main.Name | None = None
        description: main.Description = ""
        priority: main.Priority = "normal"
        due_offset_days: Annotated[int, Field(ge=0, le=3650)] | None = None
        skip_if_open: bool = False
        enabled: bool = True

    class RuleInput(RuleFields):
        @model_validator(mode="after")
        def has_content(self):
            if self.template_id is None and not self.title:
                raise ValueError("Choose a template or enter a task title.")
            return self

    class RulePatch(BaseModel):
        task_kind: Literal["task"] = "task"
        name: main.Name | None = None
        cron: Annotated[str, Field(min_length=9, max_length=100)] | None = None
        timezone: Annotated[str, Field(min_length=1, max_length=64)] | None = None
        template_id: main.TaskId | None = None
        title: main.Name | None = None
        description: main.Description | None = None
        priority: main.Priority | None = None
        due_offset_days: Annotated[int, Field(ge=0, le=3650)] | None = None
        skip_if_open: bool | None = None
        enabled: bool | None = None

    return TemplateItem, TemplateInput, TemplateApply, TemplateFromTask, RuleInput, RulePatch


def instantiate(main, db, project, user_id, items, base, parent_id=None, rule_id=None):
    """Create the template's tasks under ``parent_id``; dates are offsets from ``base``. Returns the new top-level ids."""
    created, roots = [], []
    # Top-level groups organize a template but are not recurring work themselves.
    work_branches = set()
    for index, item in enumerate(items):
        parent = created[item["parent"]] if item.get("parent") is not None else parent_id
        start = base + timedelta(days=item["start_offset"]) if item.get("start_offset") is not None else None
        due = base + timedelta(days=item["due_offset"]) if item.get("due_offset") is not None else None
        kind = item.get("task_kind", "task")
        data = main.TaskInput(title=item["title"], description=item.get("description", ""), task_kind=kind,
                              priority=item.get("priority", "normal"),
                              planned_start=start, due_date=due, parent_id=parent)
        task = main.create_task_in_db(db, project["id"], data, project, user_id)
        created.append(task["id"])
        if item.get("parent") is None:
            roots.append(task["id"])
        if item.get("parent") in work_branches:
            work_branches.add(index)
        elif kind == "task":
            work_branches.add(index)
            if rule_id is not None:
                db.execute("UPDATE tasks SET recurring_rule_id=%s WHERE id=%s", (rule_id, task["id"]))
    return roots


def rule_items(rule, template):
    if template:
        return template["items"]
    offset = rule["due_offset_days"]
    return [{"title": rule["title"], "description": rule["description"], "priority": rule["priority"],
             "parent": None, "start_offset": 0, "due_offset": offset or 0}]


def record_failure(main, db, rule, now, following):
    """Retry this run a few times; then wait for the next period and tell the rule's author."""
    if rule["failures"] < len(RETRY_MINUTES):
        retry_at = min(now + timedelta(minutes=RETRY_MINUTES[rule["failures"]]), following)
        db.execute("UPDATE recurring_rules SET next_run_at=%s, failures=failures+1, last_error='create_retrying' WHERE id=%s",
                   (retry_at, rule["id"]))
        return "create_retrying"
    db.execute("UPDATE recurring_rules SET next_run_at=%s, failures=0, last_error='create_failed' WHERE id=%s", (following, rule["id"]))
    main.notifications.notify(db, rule["created_by"], "recurring_failed", project_id=rule["project_id"], title=rule["name"])
    return "create_failed"


def generate(main, db, rule, now):
    """Run one due rule inside the caller's transaction. Returns the created root ids (empty when skipped)."""
    try:
        following = cron.Cron(rule["cron"]).next_after(now, rule["timezone"])
    except cron.CronError:
        # Validated when saved, so only a time zone or schedule rule that changed since can end up here.
        db.execute("UPDATE recurring_rules SET enabled=false, failures=0, last_error='schedule_invalid' WHERE id=%s", (rule["id"],))
        main.notifications.notify(db, rule["created_by"], "recurring_failed", project_id=rule["project_id"], title=rule["name"])
        return [], "schedule_invalid"
    creator = db.execute("SELECT id,is_admin FROM users WHERE id=%s", (rule["created_by"],)).fetchone() if rule["created_by"] else None
    skip = None
    if creator is None:
        skip = "disable:author_missing"
    else:
        try:
            project = main.get_project(db, rule["project_id"], creator, lock=True)
        except HTTPException:
            project = None
        if project is not None and project["archived"]:
            # Archived projects report every role as viewer, so check this before access.
            skip = "pause:project_archived"
        elif project is None or project["role"] not in ("admin", "developer"):
            skip = "disable:author_no_access"
        elif rule["skip_if_open"] and db.execute("""WITH RECURSIVE previous AS (
                SELECT id, status, task_kind FROM tasks WHERE recurring_rule_id=%s
                UNION
                SELECT t.id, t.status, t.task_kind FROM tasks t JOIN previous p ON t.parent_id=p.id
            )
            SELECT 1 FROM previous p WHERE p.task_kind='task' AND p.status IN ('todo','doing')
              AND NOT EXISTS (SELECT 1 FROM tasks c WHERE c.parent_id=p.id) LIMIT 1""", (rule["id"],)).fetchone():
            skip = "pause:previous_open"
    roots = []
    if skip is None:
        template = db.execute("SELECT items FROM task_templates WHERE id=%s", (rule["template_id"],)).fetchone() if rule["template_id"] else None
        if rule["template_id"] and not template:
            skip = "disable:template_missing"
        else:
            try:
                zone = cron.timezone_for(rule["timezone"])
                with db.transaction():
                    roots = instantiate(main, db, project, creator["id"], rule_items(rule, template), now.astimezone(zone).date(), None, rule["id"])
            except Exception:
                logging.getLogger(__name__).exception("Recurring rule %s failed", rule["id"])
                return [], record_failure(main, db, rule, now, following)
    enabled = rule["enabled"]
    message = None
    if skip:
        kind, _, message = skip.partition(":")
        enabled = enabled and kind != "disable"
    db.execute("""UPDATE recurring_rules SET next_run_at=%s, last_run_at=CASE WHEN %s THEN %s ELSE last_run_at END,
        last_error=%s, enabled=%s, failures=0 WHERE id=%s""", (following, bool(roots), now, message, enabled, rule["id"]))
    return roots, message


def run_due(main, limit=20):
    """Create the tasks of every rule whose time has come; missed periods collapse into a single run."""
    done = 0

    def locked(db, rule_id):
        return db.execute("""SELECT * FROM recurring_rules WHERE id=%s AND enabled AND next_run_at<=now()
            FOR UPDATE SKIP LOCKED""", (rule_id,)).fetchone()

    with main.connect() as db:
        ids = [row["id"] for row in db.execute("""SELECT id FROM recurring_rules WHERE enabled AND next_run_at<=now()
            ORDER BY next_run_at LIMIT %s""", (limit,)).fetchall()]
    for rule_id in ids:
        try:
            with main.connect() as db:
                rule = locked(db, rule_id)
                if rule:
                    generate(main, db, rule, datetime.now(timezone.utc))
                    done += 1
        except Exception:
            # One broken rule must not hold up the others. A database outage fails here again and ends the pass.
            logging.getLogger(__name__).exception("Recurring rule %s could not be processed", rule_id)
            with main.connect() as db:
                rule = locked(db, rule_id)
                if rule:
                    now = datetime.now(timezone.utc)
                    record_failure(main, db, rule, now, cron.Cron(rule["cron"]).next_after(now, rule["timezone"]))
    return done


async def scheduler_loop(main):
    await asyncio.sleep(30)
    while True:
        try:
            await asyncio.to_thread(run_due, main)
            await asyncio.to_thread(main.heartbeat, "recurring_scheduler", SCHEDULER_INTERVAL_SECONDS)
        except Exception:
            logging.getLogger(__name__).exception("Recurring task scheduler failed")
            await asyncio.to_thread(main.heartbeat, "recurring_scheduler", SCHEDULER_INTERVAL_SECONDS, "failed")
        await asyncio.sleep(SCHEDULER_INTERVAL_SECONDS)


def router_for(main):
    router = APIRouter(tags=["Recurring tasks"])
    User = main.User
    TaskId = main.TaskId
    TemplateItem, TemplateInput, TemplateApply, TemplateFromTask, RuleInput, RulePatch = models(main)

    def editor(db, project_id, user, *, lock=False):
        project = main.get_project(db, project_id, user, lock=lock)
        if project["role"] not in ("admin", "developer"):
            raise HTTPException(403, "Project developer access is required.")
        return project

    def may_change(project, user, row):
        return bool(project["role"] == "admin" or user.get("is_admin") or row["created_by"] == user["id"])

    def check_schedule(expression, tz):
        try:
            return cron.parse(expression, tz)
        except cron.CronError as failure:
            raise HTTPException(422, str(failure))

    def template_row(db, project_id, template_id):
        row = db.execute("SELECT * FROM task_templates WHERE id=%s AND project_id=%s", (template_id, project_id)).fetchone()
        if not row:
            raise HTTPException(404, "Template not found.")
        return row

    def require_recurring_work(items):
        parents = {item.get("parent") for item in items}
        if not any(index not in parents and item.get("task_kind", "task") == "task"
                   for index, item in enumerate(items)):
            raise HTTPException(422, "A recurring template needs at least one actionable task.")

    def template_summary(row, project, user):
        return {"id": row["id"], "name": row["name"], "item_count": len(row["items"]), "created_by": row["created_by"],
                "created_by_name": row.get("created_by_name"), "can_edit": may_change(project, user, row), "updated_at": row["updated_at"]}

    @router.get("/api/projects/{project_id}/templates")
    def list_templates(project_id: TaskId, user: User):
        with main.connect() as db:
            project = editor(db, project_id, user)
            rows = db.execute("""SELECT t.*, u.name AS created_by_name FROM task_templates t LEFT JOIN users u ON u.id=t.created_by
                WHERE t.project_id=%s ORDER BY t.name,t.id""", (project_id,)).fetchall()
            return [template_summary(row, project, user) for row in rows]

    @router.get("/api/projects/{project_id}/templates/{template_id}")
    def get_template(project_id: TaskId, template_id: TaskId, user: User):
        with main.connect() as db:
            project = editor(db, project_id, user)
            row = template_row(db, project_id, template_id)
            return {**template_summary(row, project, user), "items": row["items"]}

    def dump(items):
        return [item.model_dump(mode="json") for item in items]

    @router.post("/api/projects/{project_id}/templates", status_code=201)
    def create_template(project_id: TaskId, data: TemplateInput, user: User):
        with main.connect() as db:
            editor(db, project_id, user, lock=True)
            if db.execute("SELECT count(*) AS n FROM task_templates WHERE project_id=%s", (project_id,)).fetchone()["n"] >= MAX_TEMPLATES:
                raise HTTPException(409, "A project can have up to 50 templates.")
            row = db.execute("INSERT INTO task_templates(project_id,name,items,created_by) VALUES(%s,%s,%s::jsonb,%s) RETURNING id",
                             (project_id, data.name, json.dumps(dump(data.items)), user["id"])).fetchone()
            main.ops.audit(db, user["id"], "template_created", project_id=project_id, template_id=row["id"], name=data.name)
            return row

    @router.put("/api/projects/{project_id}/templates/{template_id}", status_code=204)
    def update_template(project_id: TaskId, template_id: TaskId, data: TemplateInput, user: User):
        with main.connect() as db:
            project = editor(db, project_id, user, lock=True)
            row = template_row(db, project_id, template_id)
            if not may_change(project, user, row):
                raise HTTPException(403, "Only the template's author or a project owner can change it.")
            items = dump(data.items)
            if db.execute("SELECT 1 FROM recurring_rules WHERE template_id=%s LIMIT 1", (template_id,)).fetchone():
                require_recurring_work(items)
            db.execute("UPDATE task_templates SET name=%s, items=%s::jsonb, updated_at=now() WHERE id=%s",
                       (data.name, json.dumps(items), template_id))

    @router.delete("/api/projects/{project_id}/templates/{template_id}", status_code=204)
    def delete_template(project_id: TaskId, template_id: TaskId, user: User):
        with main.connect() as db:
            project = editor(db, project_id, user, lock=True)
            row = template_row(db, project_id, template_id)
            if not may_change(project, user, row):
                raise HTTPException(403, "Only the template's author or a project owner can delete it.")
            if db.execute("SELECT 1 FROM recurring_rules WHERE template_id=%s LIMIT 1", (template_id,)).fetchone():
                raise HTTPException(409, "A recurring rule uses this template. Change or delete the rule first.")
            db.execute("DELETE FROM task_templates WHERE id=%s", (template_id,))
            main.ops.audit(db, user["id"], "template_deleted", project_id=project_id, template_id=template_id, name=row["name"])

    @router.post("/api/projects/{project_id}/templates/from-task", status_code=201)
    def template_from_task(project_id: TaskId, data: TemplateFromTask, user: User):
        with main.connect() as db:
            editor(db, project_id, user, lock=True)
            if db.execute("SELECT count(*) AS n FROM task_templates WHERE project_id=%s", (project_id,)).fetchone()["n"] >= MAX_TEMPLATES:
                raise HTTPException(409, "A project can have up to 50 templates.")
            main.get_task(db, project_id, data.task_id)
            rows = db.execute("""WITH RECURSIVE tree AS (
                    SELECT id,parent_id,title,description,priority,planned_start,due_date,task_kind,sort_position,0 AS depth FROM tasks WHERE project_id=%s AND id=%s
                  UNION ALL
                    SELECT c.id,c.parent_id,c.title,c.description,c.priority,c.planned_start,c.due_date,c.task_kind,c.sort_position,tree.depth+1
                    FROM tasks c JOIN tree ON c.parent_id=tree.id WHERE c.project_id=%s)
                SELECT * FROM tree ORDER BY depth,sort_position,id""", (project_id, data.task_id, project_id)).fetchall()
            if len(rows) > MAX_ITEMS:
                raise HTTPException(422, "A template can have up to 100 tasks.")
            base = rows[0]["planned_start"] or rows[0]["due_date"]
            if rows[0]["task_kind"] == "group":
                base = min((d for row in rows if (d := row["planned_start"] or row["due_date"])), default=None)
            position = {row["id"]: index for index, row in enumerate(rows)}
            items = []
            for row in rows:
                item = {"title": row["title"], "description": row["description"], "priority": row["priority"],
                        "task_kind": row["task_kind"],
                        "parent": position.get(row["parent_id"]) if row["id"] != data.task_id else None}
                if data.include_dates and base:
                    item["start_offset"] = (row["planned_start"] - base).days if row["planned_start"] else None
                    item["due_offset"] = (row["due_date"] - base).days if row["due_date"] else None
                items.append(item)
            parsed = TemplateInput(name=data.name, items=items)
            row = db.execute("INSERT INTO task_templates(project_id,name,items,created_by) VALUES(%s,%s,%s::jsonb,%s) RETURNING id",
                             (project_id, data.name, json.dumps(dump(parsed.items)), user["id"])).fetchone()
            main.ops.audit(db, user["id"], "template_created", project_id=project_id, template_id=row["id"], name=data.name)
            return row

    @router.post("/api/projects/{project_id}/templates/{template_id}/apply", status_code=201)
    def apply_template(project_id: TaskId, template_id: TaskId, data: TemplateApply, user: User):
        with main.connect() as db:
            project = editor(db, project_id, user, lock=True)
            if project["archived"]:
                raise HTTPException(409, "This project is archived.")
            row = template_row(db, project_id, template_id)
            roots = instantiate(main, db, project, user["id"], row["items"], data.start_date or date.today(), data.parent_id)
            return {"ids": roots}

    def rule_view(row, project, user):
        return {key: row[key] for key in ("id", "name", "cron", "timezone", "template_id", "title", "description", "priority",
                                           "due_offset_days", "skip_if_open", "enabled", "next_run_at", "last_run_at", "last_error",
                                           "created_by", "template_name", "created_by_name")} | {"can_edit": may_change(project, user, row)}

    RULE_SELECT = """SELECT r.*, t.name AS template_name, u.name AS created_by_name FROM recurring_rules r
        LEFT JOIN task_templates t ON t.id=r.template_id LEFT JOIN users u ON u.id=r.created_by"""

    @router.get("/api/projects/{project_id}/recurring")
    def list_rules(project_id: TaskId, user: User):
        with main.connect() as db:
            project = editor(db, project_id, user)
            rows = db.execute(RULE_SELECT + " WHERE r.project_id=%s ORDER BY r.id", (project_id,)).fetchall()
            return [rule_view(row, project, user) for row in rows]

    @router.get("/api/projects/{project_id}/recurring/preview")
    def preview_schedule(project_id: TaskId, user: User, cron_expression: Annotated[str, Query(alias="cron", max_length=100)],
                         timezone_name: Annotated[str, Query(alias="timezone", max_length=64)] = "UTC"):
        with main.connect() as db:
            editor(db, project_id, user)
        rule = check_schedule(cron_expression, timezone_name)
        runs, current = [], datetime.now(timezone.utc)
        for _ in range(3):
            current = rule.next_after(current, timezone_name)
            runs.append(current)
        return {"runs": runs}

    @router.post("/api/projects/{project_id}/recurring", status_code=201)
    def create_rule(project_id: TaskId, data: RuleInput, user: User):
        with main.connect() as db:
            project = editor(db, project_id, user, lock=True)
            if project["archived"]:
                raise HTTPException(409, "This project is archived.")
            check_schedule(data.cron, data.timezone)
            if data.template_id is not None:
                require_recurring_work(template_row(db, project_id, data.template_id)["items"])
            if db.execute("SELECT count(*) AS n FROM recurring_rules WHERE project_id=%s", (project_id,)).fetchone()["n"] >= MAX_RULES:
                raise HTTPException(409, "A project can have up to 50 recurring rules.")
            following = cron.Cron(data.cron).next_after(datetime.now(timezone.utc), data.timezone)
            row = db.execute("""INSERT INTO recurring_rules(project_id,name,cron,timezone,template_id,title,description,priority,
                due_offset_days,skip_if_open,enabled,next_run_at,created_by) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                (project_id, data.name, data.cron, data.timezone, data.template_id, None if data.template_id else data.title,
                 data.description, data.priority, data.due_offset_days, data.skip_if_open, data.enabled, following, user["id"])).fetchone()
            main.ops.audit(db, user["id"], "recurring_rule_created", project_id=project_id, rule_id=row["id"], name=data.name)
            return row

    @router.patch("/api/projects/{project_id}/recurring/{rule_id}", status_code=204)
    def update_rule(project_id: TaskId, rule_id: TaskId, data: RulePatch, user: User):
        with main.connect() as db:
            project = editor(db, project_id, user, lock=True)
            row = db.execute("SELECT * FROM recurring_rules WHERE id=%s AND project_id=%s FOR UPDATE", (rule_id, project_id)).fetchone()
            if not row:
                raise HTTPException(404, "Recurring rule not found.")
            if not may_change(project, user, row):
                raise HTTPException(403, "Only the rule's author or a project owner can change it.")
            changes = data.model_dump(exclude_unset=True)
            merged = {**row, **changes}
            if "template_id" in changes and changes["template_id"] is not None:
                require_recurring_work(template_row(db, project_id, changes["template_id"])["items"])
                merged["title"] = None
            if merged["template_id"] is None and not merged["title"]:
                raise HTTPException(422, "Choose a template or enter a task title.")
            check_schedule(merged["cron"], merged["timezone"])
            if {"cron", "timezone"} & changes.keys() or (changes.get("enabled") and not row["enabled"]):
                merged["next_run_at"] = cron.Cron(merged["cron"]).next_after(datetime.now(timezone.utc), merged["timezone"])
                merged["last_error"] = None
                merged["failures"] = 0
            columns = ["name", "cron", "timezone", "template_id", "title", "description", "priority", "due_offset_days",
                       "skip_if_open", "enabled", "next_run_at", "last_error", "failures"]
            db.execute("UPDATE recurring_rules SET " + ",".join(f"{c}=%s" for c in columns) + " WHERE id=%s",
                       [merged[c] for c in columns] + [rule_id])
            main.ops.audit(db, user["id"], "recurring_rule_updated", project_id=project_id, rule_id=rule_id, name=merged["name"])

    @router.delete("/api/projects/{project_id}/recurring/{rule_id}", status_code=204)
    def delete_rule(project_id: TaskId, rule_id: TaskId, user: User):
        with main.connect() as db:
            project = editor(db, project_id, user, lock=True)
            row = db.execute("SELECT * FROM recurring_rules WHERE id=%s AND project_id=%s FOR UPDATE", (rule_id, project_id)).fetchone()
            if not row:
                raise HTTPException(404, "Recurring rule not found.")
            if not may_change(project, user, row):
                raise HTTPException(403, "Only the rule's author or a project owner can delete it.")
            db.execute("DELETE FROM recurring_rules WHERE id=%s", (rule_id,))
            db.execute("UPDATE tasks SET recurring_rule_id=NULL WHERE recurring_rule_id=%s", (rule_id,))
            main.ops.audit(db, user["id"], "recurring_rule_deleted", project_id=project_id, rule_id=rule_id, name=row["name"])

    @router.post("/api/projects/{project_id}/recurring/{rule_id}/run", status_code=201)
    def run_rule_now(project_id: TaskId, rule_id: TaskId, user: User):
        """Create the rule's tasks immediately as the caller; the schedule is not changed."""
        with main.connect() as db:
            project = editor(db, project_id, user, lock=True)
            if project["archived"]:
                raise HTTPException(409, "This project is archived.")
            row = db.execute("SELECT * FROM recurring_rules WHERE id=%s AND project_id=%s FOR UPDATE", (rule_id, project_id)).fetchone()
            if not row:
                raise HTTPException(404, "Recurring rule not found.")
            template = template_row(db, project_id, row["template_id"]) if row["template_id"] else None
            zone = cron.timezone_for(row["timezone"])
            roots = instantiate(main, db, project, user["id"], rule_items(row, template), datetime.now(zone).date(), None, rule_id)
            db.execute("UPDATE recurring_rules SET last_run_at=now() WHERE id=%s", (rule_id,))
            if row["failures"]:  # this run replaces the pending retry
                following = cron.Cron(row["cron"]).next_after(datetime.now(timezone.utc), row["timezone"])
                db.execute("UPDATE recurring_rules SET next_run_at=%s, failures=0, last_error=NULL WHERE id=%s", (following, rule_id))
            return {"ids": roots}

    return router
