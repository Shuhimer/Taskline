"""Project archive and deletion, CSV export, audit log and operational metrics."""
import csv
import io
import os
import secrets
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request, Response

if __package__:
    from . import document_semantic, project_labels
else:
    import document_semantic, project_labels


def spreadsheet_safe(value):
    text = "" if value is None else str(value)
    # Cells that start like a formula are neutralized so exports are safe to open in a spreadsheet.
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def document_queues(db):
    """Summarize active work without exposing projects, titles, model responses or storage keys."""
    indexing = db.execute("""
        SELECT count(*) FILTER (WHERE j.status='pending') AS pending,
               count(*) FILTER (WHERE j.status='processing') AS running,
               count(*) FILTER (WHERE j.status='failed' AND j.error IS DISTINCT FROM 'unsupported_format') AS failed,
               max(j.updated_at) FILTER (WHERE j.status='ready') AS last_success_at
        FROM document_jobs j
        JOIN project_documents d ON d.current_version_id=j.version_id
        JOIN projects p ON p.id=d.project_id
        WHERE d.archived_at IS NULL AND p.archived_at IS NULL AND p.documents_enabled
    """).fetchone()
    overviews = db.execute("""
        SELECT count(*) FILTER (WHERE j.status='queued') AS pending,
               count(*) FILTER (WHERE j.status='running') AS running,
               count(*) FILTER (WHERE j.status='failed') AS failed,
               max(j.updated_at) FILTER (WHERE j.status='done') AS last_success_at
        FROM project_wiki_jobs j JOIN projects p ON p.id=j.project_id
        WHERE p.archived_at IS NULL AND p.documents_enabled
    """).fetchone()
    queues = {"indexing": indexing, "overviews": overviews}
    if document_semantic.wanted():
        queues["semantic"] = document_semantic.queue_status(db)
    return queues


def router_for(main):
    router = APIRouter()
    User = main.User
    TaskId = main.TaskId
    ops = main.ops

    def lifecycle_access(db, project_id, user):
        """System administrators, the owner and project administrators may archive or restore."""
        row = db.execute("""SELECT p.id,p.name,p.owner_id,p.archived_at,
                (SELECT is_admin FROM users WHERE id=%s) AS is_admin,
                (SELECT role FROM project_members WHERE project_id=p.id AND user_id=%s) AS member_role
            FROM projects p WHERE p.id=%s AND taskline_project_role(p.id,%s) IS NOT NULL FOR UPDATE OF p""",
            (user["id"], user["id"], project_id, user["id"])).fetchone()
        if not row:
            raise HTTPException(404, "Project not found.")
        if not (row["is_admin"] or row["owner_id"] == user["id"] or row["member_role"] == "admin"):
            raise HTTPException(403, "Project administrator access is required.")
        return row

    @router.put("/api/projects/{project_id}/archive", status_code=204, tags=["Projects"])
    def archive_project(project_id: TaskId, user: User):
        with main.connect() as db:
            project = lifecycle_access(db, project_id, user)
            if project["archived_at"] is None:
                db.execute("UPDATE projects SET archived_at=now() WHERE id=%s", (project_id,))
                ops.audit(db, user["id"], "project_archived", project_id=project_id, name=project["name"])

    @router.delete("/api/projects/{project_id}/archive", status_code=204, tags=["Projects"])
    def restore_project(project_id: TaskId, user: User):
        with main.connect() as db:
            project = lifecycle_access(db, project_id, user)
            if project["archived_at"] is not None:
                db.execute("UPDATE projects SET archived_at=NULL WHERE id=%s", (project_id,))
                ops.audit(db, user["id"], "project_restored", project_id=project_id, name=project["name"])

    @router.delete("/api/projects/{project_id}", status_code=204, tags=["Projects"])
    def delete_project(project_id: TaskId, confirm_name: Annotated[str, Query(max_length=120)], user: User):
        with main.connect() as db:
            project = lifecycle_access(db, project_id, user)
            if not (project["is_admin"] or project["owner_id"] == user["id"]):
                raise HTTPException(403, "Only the project owner or a system administrator can delete a project.")
            if project["archived_at"] is None:
                raise HTTPException(409, "Archive the project before deleting it.")
            if confirm_name != project["name"]:
                raise HTTPException(422, "Type the project name to confirm deletion.")
            ops.audit(db, user["id"], "project_deleted", name=project["name"], project_id_deleted=project_id)
            project_labels.replace_labels(db, project_id, [], user["id"])
            db.execute("DELETE FROM projects WHERE id=%s", (project_id,))

    @router.get("/api/projects/{project_id}/export/tasks.csv", tags=["Projects"])
    def export_tasks(project_id: TaskId, user: User):
        with main.connect() as db:
            main.get_project(db, project_id, user)
            rows = db.execute("""SELECT t.id,t.parent_id,t.title,t.description,t.priority,t.status,t.planned_start,t.due_date,
                    t.manual_progress,u.name AS assignee FROM tasks t LEFT JOIN users u ON u.id=t.assignee_id
                WHERE t.project_id=%s""" + main.scope_sql() + " ORDER BY t.sort_position,t.id", (project_id,)).fetchall()
            ops.audit(db, user["id"], "tasks_exported", project_id=project_id, rows=len(rows))
        ids = {row["id"] for row in rows}
        children = {}
        for row in rows:
            children.setdefault(row["parent_id"] if row["parent_id"] in ids else None, []).append(row)
        out = io.StringIO()
        out.write("﻿")
        writer = csv.writer(out)
        writer.writerow(["title", "depth", "description", "priority", "planned_start", "due_date", "status", "assignee", "progress"])
        stack = [(row, 0) for row in reversed(children.get(None, []))]
        while stack:
            row, depth = stack.pop()
            writer.writerow([spreadsheet_safe(row["title"]), depth, spreadsheet_safe(row["description"]), row["priority"],
                             row["planned_start"] or "", row["due_date"] or "", row["status"], spreadsheet_safe(row["assignee"]),
                             row["manual_progress"] if row["manual_progress"] is not None else ""])
            stack.extend((child, depth + 1) for child in reversed(children.get(row["id"], [])))
        filename = "tasks-" + str(project_id) + ".csv"
        return Response(out.getvalue(), media_type="text/csv; charset=utf-8", headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename), "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff"})

    def audit_rows(db, where, params, before, limit):
        return db.execute("""SELECT a.id,a.action,a.project_id,a.detail,a.created_at,actor.name AS actor_name,target.name AS target_name
            FROM audit_log a LEFT JOIN users actor ON actor.id=a.actor_id LEFT JOIN users target ON target.id=a.target_user_id
            WHERE """ + where + """ AND (%s::bigint IS NULL OR a.id < %s) ORDER BY a.id DESC LIMIT %s""", (*params, before, before, limit)).fetchall()

    @router.get("/api/admin/audit", tags=["Admin"])
    def admin_audit(user: User, before: Annotated[int | None, Query(gt=0)] = None, limit: Annotated[int, Query(ge=1, le=200)] = 50):
        if not user["is_admin"]:
            raise HTTPException(403, "System administrator access is required.")
        with main.connect() as db:
            return audit_rows(db, "TRUE", (), before, limit)

    @router.get("/api/projects/{project_id}/audit", tags=["Projects"])
    def project_audit(project_id: TaskId, user: User, before: Annotated[int | None, Query(gt=0)] = None,
                      limit: Annotated[int, Query(ge=1, le=200)] = 50):
        with main.connect() as db:
            main.require_manager(db, project_id, user, lock=False)
            return audit_rows(db, "a.project_id=%s", (project_id,), before, limit)

    @router.get("/api/admin/system")
    def system_status(user: User):
        if not user["is_admin"]:
            raise HTTPException(403, "System administrator access is required.")
        with main.connect() as db:
            jobs = ops.job_status(db)
            queues = document_queues(db) if main.document_storage.enabled() else {}
            problems = ops.background_problems(db)
        return {"jobs": jobs, "document_queues": queues, **problems}

    @router.get("/api/metrics", include_in_schema=False)
    def metrics(request: Request):
        token = os.getenv("TASKLINE_METRICS_TOKEN", "")
        supplied = request.headers.get("authorization", "")
        if not (token and secrets.compare_digest(supplied, "Bearer " + token)):
            raise HTTPException(404, "Not found.")
        with main.connect() as db:
            pending = db.execute("SELECT count(*) AS n FROM agent_history WHERE status='pending' AND coalesce(heartbeat_at,created_at) > now() - interval '2 minutes'").fetchone()["n"]
            jobs = db.execute("SELECT count(*) AS n FROM document_jobs WHERE status IN ('pending','processing')").fetchone()["n"] if db.execute("SELECT to_regclass('document_jobs') AS t").fetchone()["t"] else 0
            failed = db.execute("""SELECT count(*) AS n FROM document_jobs WHERE status='failed' AND updated_at > now() - interval '24 hours'""").fetchone()["n"]
            semantic = document_semantic.queue_status(db)
            background = ops.job_status(db)
            problems = ops.background_problems(db)
        return Response(ops.metrics.render([
            ("taskline_agent_replies_pending", pending), ("taskline_document_jobs_queued", jobs),
            ("taskline_document_jobs_failed_24h", failed),
            ("taskline_semantic_jobs_pending", semantic["pending"] + semantic["running"]), ("taskline_semantic_jobs_failed", semantic["failed"]),
            ("taskline_job_ok", {name: int(job["ok"]) for name, job in background.items()}),
            ("taskline_job_last_success_age_seconds", {name: job["age_seconds"] for name, job in background.items() if job["age_seconds"] is not None}),
            ("taskline_notification_deliveries_pending", problems["deliveries"]["pending"]),
            ("taskline_notification_deliveries_failed_24h", problems["deliveries"]["failed_24h"]),
            ("taskline_recurring_rules_with_errors", problems["recurring_rules_with_errors"])]),
                        media_type="text/plain; version=0.0.4")

    return router
