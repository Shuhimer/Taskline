"""Monthly work roster and project feature switches."""
from datetime import date
from fastapi import HTTPException
from pydantic import BaseModel
from pydantic import Field
from pydantic import model_validator
from typing import Literal
from fastapi import APIRouter

EXPORTS = ['ProjectFeatures', 'RosterBatch', 'RosterDates', 'RosterMembership', 'RosterRange', 'check_roster_range', 'monthly_roster', 'require_roster_editor', 'reset_roster_month', 'roster_membership', 'roster_project', 'set_project_features', 'toggle_roster', 'toggle_roster_batch', 'update_roster']


def router_for(main):
    router = APIRouter()
    class ProjectFeatures(BaseModel):
        model_config = {'extra': 'forbid'}
        roster_enabled: bool | None = None
        documents_enabled: bool | None = None

        @model_validator(mode='after')
        def valid_features(self):
            if not self.model_fields_set or any(getattr(self, key) is None for key in self.model_fields_set):
                raise ValueError('Provide at least one non-null project feature.')
            return self


    @router.put("/api/projects/{project_id}/features", status_code=204)
    def set_project_features(project_id: main.TaskId, data: ProjectFeatures, user: main.User):
        with main.connect() as db:
            main.require_manager(db, project_id, user)
            if data.documents_enabled is True and not main.document_storage.enabled():
                raise HTTPException(409, 'Documents are disabled on this server.')
            db.execute("""UPDATE projects SET roster_enabled=COALESCE(%s,roster_enabled),
                documents_enabled=COALESCE(%s,documents_enabled) WHERE id=%s""",
                (data.roster_enabled, data.documents_enabled, project_id))


    def roster_project(db, project_id, user):
        project = main.get_project(db, project_id, user)
        if not project["roster_enabled"] or not main.permissions.sees_all_tasks(project["role"]):
            raise HTTPException(404, "The roster is disabled for this project.")
        return project


    @router.get("/api/projects/{project_id}/roster")
    def monthly_roster(project_id: main.TaskId, month: date, user: main.User, effective: bool = False):
        with main.connect() as db:
            roster_project(db, project_id, user)
            if effective:
                # Match the calendar defaults even when nobody has entered an override.
                members = db.execute("""WITH days AS (
                        SELECT %s::date + n AS day FROM generate_series(0,30) n
                        WHERE %s::date + n < %s::date + interval '1 month'
                    )
                    SELECT u.id AS user_id,u.name,
                        coalesce(array_agg(extract(day FROM d.day)::int ORDER BY d.day)
                            FILTER (WHERE coalesce(a.capacity>0,extract(isodow FROM d.day)<=5)), '{}') AS working_days
                    FROM project_members m JOIN users u ON u.id=m.user_id CROSS JOIN days d
                    LEFT JOIN availability a ON a.user_id=u.id AND a.day=d.day
                    WHERE m.project_id=%s AND u.roster_managed
                    GROUP BY u.id ORDER BY u.name,u.id""", (month.replace(day=1),)*3 + (project_id,)).fetchall()
                return {"month": month.strftime("%Y-%m"), "members": members}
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


    @router.put("/api/projects/{project_id}/roster/members/{member_id}", status_code=204)
    def roster_membership(project_id: main.TaskId, member_id: main.TaskId, data: RosterMembership, user: main.User):
        with main.connect() as db:
            require_roster_editor(db, project_id, member_id, user)
            if not db.execute("UPDATE users u SET roster_managed=%s FROM project_members m WHERE m.project_id=%s AND m.user_id=%s AND u.id=m.user_id",
                              (data.managed, project_id, member_id)).rowcount:
                raise HTTPException(422, "Select a project member.")


    class RosterDates(BaseModel):
        user_id: main.TaskId
        start: date
        end: date


    class RosterRange(RosterDates):
        capacity: Literal[0, 100]


    class RosterBatch(BaseModel):
        user_ids: list[main.TaskId] = Field(min_length=1, max_length=500)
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


    @router.delete("/api/projects/{project_id}/roster/members/{member_id}/month", status_code=204)
    def reset_roster_month(project_id: main.TaskId, member_id: main.TaskId, month: date, user: main.User):
        first_day = month.replace(day=1)
        with main.connect() as db:
            check_roster_range(db, project_id, RosterDates(user_id=member_id, start=first_day, end=first_day), user)
            db.execute("""INSERT INTO availability(user_id,day,capacity)
                SELECT %s, %s::date + n, 0 FROM generate_series(0,
                    (%s::date + interval '1 month')::date - %s::date - 1) AS n
                ON CONFLICT(user_id,day) DO UPDATE SET capacity=0""",
                (member_id, first_day, first_day, first_day))


    @router.put("/api/projects/{project_id}/roster", status_code=204)
    def update_roster(project_id: main.TaskId, data: RosterRange, user: main.User):
        with main.connect() as db:
            check_roster_range(db, project_id, data, user)
            db.execute("""INSERT INTO availability(user_id,day,capacity)
                SELECT %s,%s::date+n,%s FROM generate_series(0,%s::date-%s::date) AS n
                ON CONFLICT(user_id,day) DO UPDATE SET capacity=excluded.capacity""",
                (data.user_id, data.start, data.capacity, data.end, data.start))

    @router.post("/api/projects/{project_id}/roster/toggle")
    def toggle_roster(project_id: main.TaskId, data: RosterDates, user: main.User):
        with main.connect() as db:
            check_roster_range(db, project_id, data, user)
            return db.execute("""INSERT INTO availability(user_id, day, capacity)
                SELECT %s, day, CASE WHEN extract(isodow FROM day) >= 6 THEN 100 ELSE 0 END
                FROM (SELECT %s::date + n AS day FROM generate_series(0,%s::date-%s::date) AS n) dates
                ORDER BY day
                ON CONFLICT(user_id,day) DO UPDATE SET capacity=CASE WHEN availability.capacity>0 THEN 0 ELSE 100 END
                RETURNING day,capacity""", (data.user_id, data.start, data.end, data.start)).fetchall()


    @router.post("/api/projects/{project_id}/roster/toggle/batch")
    def toggle_roster_batch(project_id: main.TaskId, data: RosterBatch, user: main.User):
        member_ids = sorted(set(data.user_ids))
        with main.connect() as db:
            for member_id in member_ids:
                check_roster_range(db, project_id, RosterDates(user_id=member_id, start=data.start, end=data.end), user)
            return db.execute("""INSERT INTO availability(user_id,day,capacity)
                SELECT member_id, day, CASE WHEN extract(isodow FROM day) >= 6 THEN 100 ELSE 0 END
                FROM unnest(%s::bigint[]) AS member_id
                CROSS JOIN (SELECT %s::date + n AS day FROM generate_series(0,%s::date-%s::date) AS n) dates
                ORDER BY member_id,day
                ON CONFLICT(user_id,day) DO UPDATE SET capacity=CASE WHEN availability.capacity>0 THEN 0 ELSE 100 END
                RETURNING user_id,day,capacity""", (member_ids, data.start, data.end, data.start)).fetchall()

    main.__dict__.update({name: value for name, value in locals().items() if name in EXPORTS})
    return router
