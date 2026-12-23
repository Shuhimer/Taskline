"""Project history, completion trend, dashboards and personal availability."""
from collections import defaultdict
from datetime import date
from fastapi import HTTPException
from pydantic import BaseModel
from pydantic import Field
from typing import Annotated
from fastapi import APIRouter

EXPORTS = ['CapacityInput', 'DASHBOARD_PROJECTS_SQL', 'admin_dashboard', 'completion_trend', 'dashboard', 'developer_dashboard', 'my_availability', 'project_history', 'set_availability', 'team_availability']


def router_for(main):
    router = APIRouter()
    @router.get("/api/projects/{project_id}/history")
    def project_history(project_id: main.TaskId, user: main.User, task_id: main.TaskId | None=None, before: main.TaskId | None=None,
                        limit: Annotated[int, Field(ge=1, le=100)] = 100):
        with main.connect() as db:
            main.get_project(db,project_id,user)
            return db.execute("""SELECT h.*,u.name AS actor FROM task_history h LEFT JOIN users u ON u.id=h.actor_id
                    WHERE project_id=%s AND (%s::bigint IS NULL OR task_id=%s) AND (%s::bigint IS NULL OR h.id<%s)
                    AND (coalesce(current_setting('taskline.task_scope',true),'')<>'own' OR taskline_requester_can_see(h.project_id,h.task_id,%s))
                    ORDER BY h.id DESC LIMIT %s""",(project_id,task_id,task_id,before,before,user["id"],limit)).fetchall()


    @router.get("/api/projects/{project_id}/trend")
    def completion_trend(project_id: main.TaskId, user: main.User):
        with main.connect() as db:
            main.get_project(db,project_id,user)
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


    @router.get("/api/dashboard/developers")
    def developer_dashboard(user: main.User):
        with main.connect() as db:
            rows = db.execute(f"""
                WITH visible AS (SELECT * FROM ({DASHBOARD_PROJECTS_SQL}) v WHERE v.role<>'requester'), work AS (
                    SELECT t.* FROM tasks t JOIN visible p ON p.id=t.project_id
                    WHERE t.task_kind='task' AND t.status='doing' AND t.assignee_id IS NOT NULL AND NOT EXISTS (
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
            person["project_ids"] = sorted(participation[person["id"]])
            person["project_count"] = len(person["project_ids"])
        return sorted(people.values(), key=lambda person: (-person["overdue"], -len(person["tasks"]), person["name"], person["id"]))


    @router.get("/api/admin/dashboard")
    def admin_dashboard(user: main.User):
        if not user["is_admin"]:
            raise HTTPException(403,"System administrator access is required.")
        return dashboard(user)


    @router.get("/api/dashboard")
    def dashboard(user: main.User):
        with main.connect() as db:
            return db.execute(f"""
                WITH RECURSIVE visible AS ({DASHBOARD_PROJECTS_SQL}), scoped AS (
                    SELECT t.id, t.project_id, t.parent_id, t.title, t.status, t.due_date, t.assignee_id,
                        t.task_kind='task' AND NOT EXISTS (SELECT 1 FROM tasks c WHERE c.parent_id=t.id AND c.project_id=t.project_id) AS is_leaf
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


    @router.put("/api/availability/me", status_code=204)
    def set_availability(data: CapacityInput,user: main.User):
        with main.connect() as db:
            db.execute("""INSERT INTO availability VALUES(%s,%s,%s) ON CONFLICT(user_id,day) DO UPDATE SET
                       capacity=excluded.capacity""",(user["id"],data.day,data.capacity))


    @router.get("/api/availability/me")
    def my_availability(user: main.User):
        with main.connect() as db:
            return db.execute("SELECT day,capacity FROM availability WHERE user_id=%s ORDER BY day",(user["id"],)).fetchall()


    @router.get("/api/projects/{project_id}/availability")
    def team_availability(project_id: main.TaskId, day: date, user: main.User):
        with main.connect() as db:
            if not main.permissions.sees_all_tasks(main.get_project(db,project_id,user)["role"]):
                raise HTTPException(403,"Team availability is not available to requesters.")
            return db.execute("""SELECT u.id,u.name,coalesce(a.capacity,%s) AS capacity FROM project_members m
                    JOIN users u ON u.id=m.user_id LEFT JOIN availability a ON a.user_id=u.id AND a.day=%s
                    WHERE m.project_id=%s ORDER BY u.name,u.id""",(100 if day.weekday()<5 else 0,day,project_id)).fetchall()

    main.__dict__.update({name: value for name, value in locals().items() if name in EXPORTS})
    return router
