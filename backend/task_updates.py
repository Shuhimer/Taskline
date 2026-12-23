"""Task progress, ordering, tags, assignment and deletion; project ownership and member roles."""
from fastapi import HTTPException
from psycopg.errors import UniqueViolation
from pydantic import BaseModel
from pydantic import Field
from pydantic import StringConstraints
from typing import Annotated
from typing import Literal
from fastapi import APIRouter

EXPORTS = ['MemberTarget', 'reassign_in', 'tag_in', 'OrderInput', 'ProgressInput', 'RoleInput', 'TagInput', 'check_owner_transfer', 'create_tag', 'delete_project_tag', 'delete_task', 'member_role', 'order_task', 'preview_owner_transfer', 'project_member', 'reassign_task', 'rename_tag', 'set_progress', 'tag_task', 'transfer_owner', 'untag_task', 'visit_project']


def router_for(main):
    router = APIRouter()
    class ProgressInput(BaseModel):
        percent: int = Field(ge=0, le=100, multiple_of=10)


    class OrderInput(BaseModel):
        target_id: main.TaskId
        after: bool = False


    class MemberTarget(BaseModel):
        user_id: main.TaskId


    class RoleInput(BaseModel):
        role: Literal["developer", "admin", "viewer", "requester"]


    class TagInput(BaseModel):
        name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]


    @router.post("/api/projects/{project_id}/visit", status_code=204)
    def visit_project(project_id: main.TaskId, user: main.User):
        with main.connect() as db:
            main.get_project(db, project_id, user)
            db.execute("""INSERT INTO project_visits(user_id,project_id) VALUES(%s,%s)
                       ON CONFLICT(user_id,project_id) DO UPDATE SET visited_at=clock_timestamp()""", (user["id"],project_id))


    @router.put("/api/projects/{project_id}/tasks/{task_id}/progress", status_code=204)
    def set_progress(project_id: main.TaskId, task_id: main.TaskId, data: ProgressInput, user: main.User):
        with main.connect() as db:
            main.require_task_editor(db, project_id, user)
            task = main.get_task(db, project_id, task_id)
            if main.has_children(db, project_id, task_id) or task["assignee_id"] != user["id"] or task["status"] != "doing":
                raise HTTPException(409, "Set progress on a leaf task you are working on.")
            db.execute("""UPDATE tasks SET manual_progress=%s,
                status=CASE WHEN %s=100 THEN 'done' ELSE status END,
                ended_at=CASE WHEN %s=100 THEN now() ELSE ended_at END WHERE id=%s""",
                (data.percent,data.percent,data.percent,task_id))


    @router.put("/api/projects/{project_id}/tasks/{task_id}/order", status_code=204)
    def order_task(project_id: main.TaskId, task_id: main.TaskId, data: OrderInput, user: main.User):
        with main.connect() as db:
            main.require_task_editor(db, project_id, user)
            main.get_task(db, project_id, task_id)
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


    @router.post("/api/projects/{project_id}/tags")
    def create_tag(project_id: main.TaskId, data: TagInput, user: main.User):
        with main.connect() as db:
            main.require_manager(db,project_id,user)
            return db.execute("""INSERT INTO project_tags(project_id,name) VALUES(%s,%s) ON CONFLICT(project_id,name)
                              DO UPDATE SET name=excluded.name RETURNING id,name""",(project_id,data.name)).fetchone()


    @router.put("/api/projects/{project_id}/tags/{tag_id}", status_code=204)
    def rename_tag(project_id: main.TaskId, tag_id: main.TaskId, data: TagInput, user: main.User):
        with main.connect() as db:
            main.require_manager(db, project_id, user)
            try:
                result = db.execute("UPDATE project_tags SET name=%s WHERE project_id=%s AND id=%s",
                                    (data.name, project_id, tag_id))
            except UniqueViolation:
                raise HTTPException(409, "This tag name is already in use.") from None
            if not result.rowcount:
                raise HTTPException(404, "Tag not found.")


    @router.delete("/api/projects/{project_id}/tags/{tag_id}", status_code=204)
    def delete_project_tag(project_id: main.TaskId, tag_id: main.TaskId, user: main.User):
        with main.connect() as db:
            main.require_manager(db, project_id, user)
            db.execute("DELETE FROM project_tags WHERE project_id=%s AND id=%s", (project_id, tag_id))


    @router.put("/api/projects/{project_id}/tasks/{task_id}/tags/{tag_id}", status_code=204)
    def tag_task(project_id: main.TaskId, task_id: main.TaskId, tag_id: main.TaskId, user: main.User):
        with main.connect() as db:
            main.require_task_editor(db,project_id,user)
            main.get_task(db,project_id,task_id)
            if not db.execute("SELECT 1 FROM project_tags WHERE project_id=%s AND id=%s",(project_id,tag_id)).fetchone():
                raise HTTPException(404,"Task tag not found.")
            db.execute("INSERT INTO task_tags VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",(project_id,task_id,tag_id))


    @router.delete("/api/projects/{project_id}/tasks/{task_id}/tags/{tag_id}", status_code=204)
    def untag_task(project_id: main.TaskId, task_id: main.TaskId, tag_id: main.TaskId, user: main.User):
        with main.connect() as db:
            main.require_task_editor(db,project_id,user)
            main.get_task(db,project_id,task_id)
            db.execute("DELETE FROM task_tags WHERE project_id=%s AND task_id=%s AND tag_id=%s",(project_id,task_id,tag_id))


    def project_member(db, project_id, user_id):
        if not db.execute("SELECT 1 FROM project_members WHERE project_id=%s AND user_id=%s",(project_id,user_id)).fetchone():
            raise HTTPException(422,"Select a member assigned to the project.")


    def reassign_in(db, project_id, task_id, member_id, user):
        task=main.get_task(db,project_id,task_id)
        project_member(db,project_id,member_id)
        if task["status"]!="doing" or main.has_children(db,project_id,task_id):
            raise HTTPException(409,"Only active leaf tasks can be reassigned.")
        db.execute("UPDATE tasks SET assignee_id=%s WHERE id=%s",(member_id,task_id))
        main.notifications.notify(db, member_id, "assigned", actor_id=user["id"], project_id=project_id, task_id=task_id,
                             title=main.notifications.task_people(db, task_id)["title"])


    def tag_in(db, project_id, task_id, tag_id, user, remove=False):
        main.get_task(db,project_id,task_id)
        if not db.execute("SELECT 1 FROM project_tags WHERE project_id=%s AND id=%s",(project_id,tag_id)).fetchone():
            raise HTTPException(404,"Task tag not found.")
        if remove:
            db.execute("DELETE FROM task_tags WHERE project_id=%s AND task_id=%s AND tag_id=%s",(project_id,task_id,tag_id))
        else:
            db.execute("INSERT INTO task_tags VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",(project_id,task_id,tag_id))


    @router.put("/api/projects/{project_id}/tasks/{task_id}/assignee", status_code=204)
    def reassign_task(project_id: main.TaskId, task_id: main.TaskId, data: MemberTarget, user: main.User):
        with main.connect() as db:
            main.require_manager(db,project_id,user)
            reassign_in(db,project_id,task_id,data.user_id,user)


    @router.delete("/api/projects/{project_id}/tasks/{task_id}", status_code=204)
    def delete_task(project_id: main.TaskId, task_id: main.TaskId, user: main.User):
        with main.connect() as db:
            main.require_manager(db,project_id,user)
            task=main.get_task(db,project_id,task_id)
            if task["task_kind"] == "group" and main.has_children(db, project_id, task_id):
                raise HTTPException(409, "Only empty groups can be deleted.")
            if task["task_kind"] != "group" and (task["status"] not in ("done","rejected") or main.has_children(db,project_id,task_id)):
                raise HTTPException(409,"Only completed or rejected leaf tasks can be deleted.")
            db.execute("DELETE FROM tasks WHERE id=%s",(task_id,))
            main.refresh_due_dates(db, project_id)


    def check_owner_transfer(db, project_id, member_id, user):
        project = main.require_manager(db, project_id, user)
        if not project["direct_admin"] or (project["owner_id"] != user["id"] and not db.execute(
            "SELECT 1 FROM users WHERE id=%s AND is_admin", (user["id"],)
        ).fetchone()):
            raise HTTPException(403, "Only the owner or a system administrator can transfer ownership.")
        project_member(db, project_id, member_id)
        return project


    @router.get("/api/projects/{project_id}/owner/preview")
    def preview_owner_transfer(project_id: main.TaskId, user_id: main.TaskId, user: main.User):
        with main.connect() as db:
            project = check_owner_transfer(db, project_id, user_id, user)
            member = db.execute("""SELECT u.id,u.name,m.role FROM users u JOIN project_members m ON m.user_id=u.id
                WHERE m.project_id=%s AND u.id=%s""", (project_id, user_id)).fetchone()
            return {"project_id": project_id, "current_owner_id": project['owner_id'],
                    "new_owner": member, "new_owner_role": "admin", "previous_owner_role_unchanged": True}


    @router.put("/api/projects/{project_id}/owner", status_code=204)
    def transfer_owner(project_id: main.TaskId, data: MemberTarget, user: main.User):
        with main.connect() as db:
            check_owner_transfer(db, project_id, data.user_id, user)
            db.execute("UPDATE project_members SET role='admin' WHERE project_id=%s AND user_id=%s",(project_id,data.user_id))
            db.execute("UPDATE projects SET owner_id=%s WHERE id=%s",(data.user_id,project_id))
            main.ops.audit(db, user["id"], "owner_transferred", project_id=project_id, target_user_id=data.user_id)


    @router.put("/api/projects/{project_id}/members/{member_id}/role", status_code=204)
    def member_role(project_id: main.TaskId, member_id: main.TaskId, data: RoleInput, user: main.User):
        with main.connect() as db:
            project=main.require_manager(db,project_id,user)
            main.require_direct_admin_for_self_grant(project, user, member_id, data.role)
            project_member(db,project_id,member_id)
            if project["owner_id"]==member_id and data.role!="admin":
                raise HTTPException(409,"The owner must be an administrator.")
            db.execute("UPDATE project_members SET role=%s WHERE project_id=%s AND user_id=%s",(data.role,project_id,member_id))
            main.ops.audit(db, user["id"], "member_role_changed", project_id=project_id, target_user_id=member_id, role=data.role)

    main.__dict__.update({name: value for name, value in locals().items() if name in EXPORTS})
    return router
