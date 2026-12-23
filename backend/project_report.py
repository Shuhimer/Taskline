"""Read-only aggregates for the tasks visible to a project user."""
from datetime import date
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query


def router_for(main):
    router = APIRouter()

    @router.get("/api/projects/{project_id}/report")
    def project_report(project_id: main.TaskId, user: main.User, due_from: date | None = None,
                       due_to: date | None = None, limit: Annotated[int, Query(ge=1, le=20)] = 10):
        """Report status, overdue work, workload and deadlines for visible leaf tasks."""
        if due_from is not None and due_to is not None and due_from > due_to:
            raise HTTPException(422, "The end date must be on or after the start date.")
        today = date.today()
        with main.connect() as db:
            project = main.get_project(db, project_id, user)
            # Task visibility is established by get_project. Aggregate one snapshot
            # so totals and detail lists agree even when work changes concurrently.
            report = db.execute(f"""
                WITH settings AS (
                    SELECT %(today)s::date AS today, %(due_from)s::date AS due_from,
                           %(due_to)s::date AS due_to, %(limit)s::int AS detail_limit
                ), leaves AS MATERIALIZED (
                    SELECT t.id, t.title, t.status, t.priority, t.assignee_id, t.planned_start, t.due_date,
                           t.status IN ('todo', 'doing') AS is_open,
                           t.status IN ('todo', 'doing') AND t.due_date < s.today AS is_overdue
                    FROM tasks t CROSS JOIN settings s
                    WHERE t.project_id=%(project_id)s AND t.task_kind='task' {main.scope_sql()}
                      AND (s.due_from IS NULL OR t.due_date >= s.due_from)
                      AND (s.due_to IS NULL OR t.due_date <= s.due_to)
                      AND NOT EXISTS (SELECT 1 FROM tasks c WHERE c.parent_id=t.id AND c.project_id=t.project_id)
                ), totals AS (
                    SELECT count(*) AS total,
                           count(*) FILTER (WHERE status='todo') AS todo,
                           count(*) FILTER (WHERE status='doing') AS doing,
                           count(*) FILTER (WHERE status='done') AS done,
                           count(*) FILTER (WHERE status='rejected') AS rejected,
                           count(*) FILTER (WHERE is_open) AS open,
                           count(*) FILTER (WHERE is_overdue) AS overdue,
                           count(*) FILTER (WHERE is_open AND due_date=s.today) AS due_today,
                           count(*) FILTER (WHERE is_open AND due_date>=s.today) AS upcoming,
                           count(*) FILTER (WHERE is_open AND assignee_id IS NULL) AS unassigned_open,
                           count(*) FILTER (WHERE is_open AND due_date IS NULL) AS open_without_due_date
                    FROM leaves CROSS JOIN settings s
                ), workload AS (
                    SELECT assignee_id, count(*) AS open, count(*) FILTER (WHERE is_overdue) AS overdue
                    FROM leaves WHERE is_open AND assignee_id IS NOT NULL
                    GROUP BY assignee_id
                ), assignees AS (
                    SELECT w.assignee_id, u.name AS assignee_name, w.open, w.overdue
                    FROM workload w JOIN users u ON u.id=w.assignee_id
                    ORDER BY w.overdue DESC, w.open DESC, w.assignee_id
                    LIMIT (SELECT detail_limit FROM settings)
                ), due_months AS (
                    SELECT to_char(due_date, 'YYYY-MM') AS month, count(*) AS total,
                           count(*) FILTER (WHERE is_open) AS open,
                           count(*) FILTER (WHERE is_overdue) AS overdue,
                           count(*) FILTER (WHERE status='done') AS done,
                           count(*) FILTER (WHERE status='rejected') AS rejected
                    FROM leaves WHERE due_date IS NOT NULL GROUP BY 1
                ), months AS (
                    SELECT * FROM due_months ORDER BY month LIMIT (SELECT detail_limit FROM settings)
                ), deadlines AS (
                    SELECT t.id, t.title, t.status, t.priority, t.assignee_id, u.name AS assignee_name,
                           t.planned_start, t.due_date, t.is_overdue,
                           row_number() OVER (PARTITION BY t.is_overdue ORDER BY t.due_date, t.id) AS rank
                    FROM leaves t LEFT JOIN users u ON u.id=t.assignee_id
                    WHERE t.is_open AND t.due_date IS NOT NULL
                )
                SELECT to_jsonb(totals) AS totals,
                       (SELECT count(*) FROM workload) AS assignee_count,
                       (SELECT count(*) FROM due_months) AS month_count,
                       (SELECT coalesce(jsonb_agg(to_jsonb(a) ORDER BY a.overdue DESC, a.open DESC, a.assignee_id), '[]')
                          FROM assignees a) AS assignees,
                       (SELECT coalesce(jsonb_agg(to_jsonb(m) ORDER BY m.month), '[]') FROM months m) AS months,
                       (SELECT coalesce(jsonb_agg(to_jsonb(d) - 'rank' - 'is_overdue' ORDER BY d.due_date, d.id)
                                            FILTER (WHERE d.is_overdue), '[]')
                          FROM deadlines d CROSS JOIN settings s WHERE d.rank <= s.detail_limit) AS overdue_tasks,
                       (SELECT coalesce(jsonb_agg(to_jsonb(d) - 'rank' - 'is_overdue' ORDER BY d.due_date, d.id)
                                            FILTER (WHERE NOT d.is_overdue), '[]')
                          FROM deadlines d CROSS JOIN settings s WHERE d.rank <= s.detail_limit) AS upcoming_tasks
                FROM totals
                """, {"project_id": project_id, "today": today, "due_from": due_from, "due_to": due_to,
                       "limit": limit}).fetchone()
        return {
            "project": {"id": project["id"], "name": project["name"]},
            "task_scope": "requester_visible_leaf_tasks" if project["role"] == "requester" or project.get("requester_scope") else "project_leaf_tasks",
            "as_of": today,
            "due_from": due_from,
            "due_to": due_to,
            "limit": limit,
            "totals": report["totals"],
            "overdue_tasks": report["overdue_tasks"],
            "workload": {"assignee_count": report["assignee_count"], "assignees": report["assignees"]},
            "timeline": {"month_count": report["month_count"], "months": report["months"],
                         "upcoming_tasks": report["upcoming_tasks"]},
        }

    return router
