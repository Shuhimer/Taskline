"""Optional project links. Navigation never grants access through an invisible node."""
from fastapi import APIRouter, HTTPException, Response
from psycopg.errors import CheckViolation


def related(db, project_id, user_id, *, up=False, recursive=True):
    source, target = ('child_project_id', 'parent_project_id') if up else ('parent_project_id', 'child_project_id')
    # UNION over IDs visits shared subgraphs once, even in a diamond with many paths.
    step = f"""SELECT e.{target} FROM project_relations e
        JOIN projects p ON p.id=e.{target} AND p.archived_at IS NULL
        JOIN reachable r ON r.id=e.{source}
        WHERE taskline_project_role(p.id,%(uid)s) IN ('admin','developer','viewer')"""
    if not recursive:
        step += " AND r.id=%(pid)s"
    return db.execute(f"""WITH RECURSIVE reachable(id) AS (
        SELECT %(pid)s::bigint UNION {step})
        SELECT p.id,p.name,coalesce(taskline_direct_project_role(p.id,%(uid)s)='admin',false) AS direct_admin
        FROM reachable r JOIN projects p ON p.id=r.id
        WHERE r.id<>%(pid)s ORDER BY lower(p.name),p.id""", {"pid": project_id, "uid": user_id}).fetchall()


def accessible(main, db, pid, user):
    project = main.get_project(db, pid, user)
    if project['archived'] or project['role'] == 'requester':
        raise HTTPException(403, "An active project with member access is required.")
    return project


def change_link(main, pid, child_id, user, *, remove):
    if pid == child_id:
        raise HTTPException(409, "A project cannot be its own ancestor.")
    with main.connect() as db:
        db.execute("SELECT taskline_lock_project_relations()")
        for key in sorted((pid, child_id)):
            project = accessible(main, db, key, user)
            if not project['direct_admin']:
                raise HTTPException(403, "Direct administrator access to both projects is required.")
        if remove:
            changed = db.execute("""DELETE FROM project_relations
                WHERE parent_project_id=%s AND child_project_id=%s""", (pid, child_id))
        else:
            try:
                changed = db.execute("""INSERT INTO project_relations(parent_project_id,child_project_id,created_by)
                    VALUES (%s,%s,%s) ON CONFLICT DO NOTHING""", (pid, child_id, user['id']))
            except CheckViolation as exc:
                if exc.diag.constraint_name != 'project_relations_acyclic':
                    raise
                raise HTTPException(409, "A project cannot be its own ancestor.") from None
        if changed.rowcount:
            for key in (pid, child_id):
                main.ops.audit(db, user['id'], 'project_unlinked' if remove else 'project_linked',
                               project_id=key, parent_id=pid, child_id=child_id)
    return Response(status_code=204)


def router_for(main):
    router = APIRouter(prefix="/api/projects/{project_id}")

    @router.put("/children/{child_id}", status_code=204)
    def link_project(project_id: main.TaskId, child_id: main.TaskId, user: main.User):
        """Link an independent child. Parent administrators gain management of the child and descendants. Requires direct administration of both projects and explicit approval."""
        return change_link(main, project_id, child_id, user, remove=False)

    @router.delete("/children/{child_id}", status_code=204)
    def unlink_project(project_id: main.TaskId, child_id: main.TaskId, user: main.User):
        """Remove only this link after approval. Direct roles, other links and project data remain intact."""
        return change_link(main, project_id, child_id, user, remove=True)

    @router.get("/parents")
    def parent_projects(project_id: main.TaskId, user: main.User):
        """List immediate visible parents."""
        with main.connect() as db:
            accessible(main, db, project_id, user)
            return related(db, project_id, user['id'], up=True, recursive=False)

    @router.get("/children")
    def child_projects(project_id: main.TaskId, user: main.User):
        """List immediate visible child projects."""
        with main.connect() as db:
            accessible(main, db, project_id, user)
            return related(db, project_id, user['id'], recursive=False)

    @router.get("/hierarchy")
    def project_hierarchy(project_id: main.TaskId, user: main.User):
        """Find direct parents and children, all visible ancestors and all distinct visible descendants."""
        with main.connect() as db:
            accessible(main, db, project_id, user)
            return {name: related(db, project_id, user['id'], up=up, recursive=recursive)
                    for name, up, recursive in [('parents', True, False), ('children', False, False),
                                                 ('ancestors', True, True), ('descendants', False, True)]}

    @router.get("/inherited-permissions")
    def inherited_permissions(project_id: main.TaskId, user: main.User):
        """Show inherited administrators. Source names are limited to projects accessible to the caller."""
        with main.connect() as db:
            main.require_manager(db, project_id, user, lock=False)
            rows = db.execute("""WITH RECURSIVE ancestors(id) AS (
                SELECT %s::bigint UNION
                SELECT p.id FROM ancestors a JOIN project_relations r ON r.child_project_id=a.id
                JOIN projects p ON p.id=r.parent_project_id AND p.archived_at IS NULL
            ), sources AS (
                SELECT p.id,p.name,taskline_project_role(p.id,%s) IN ('admin','developer','viewer') AS visible,
                       p.owner_id FROM ancestors a JOIN projects p ON p.id=a.id WHERE a.id<>%s
            ), candidates AS (
                SELECT id,owner_id AS uid FROM sources
                UNION SELECT s.id,m.user_id FROM sources s JOIN project_members m ON m.project_id=s.id AND m.role='admin'
            )
            SELECT DISTINCT u.id,u.name,CASE WHEN s.visible THEN s.id END AS source_id,
                CASE WHEN s.visible THEN s.name END AS source_name
            FROM sources s JOIN candidates c ON c.id=s.id JOIN users u ON u.id=c.uid
            WHERE taskline_direct_project_role(s.id,u.id)='admin' AND NOT u.is_admin
            ORDER BY u.name,u.id,source_id""", (project_id, user['id'], project_id)).fetchall()
            return {"items": rows}

    @router.get("/rollup")
    def project_rollup(project_id: main.TaskId, user: main.User):
        """Summarize the current project and distinct accessible descendants. Progress averages non-rejected leaves. Counts include closed leaves."""
        with main.connect() as db:
            root = accessible(main, db, project_id, user)
            ids = [root['id'], *(p['id'] for p in related(db, project_id, user['id']))]
            rows = db.execute("""WITH scope AS (
                SELECT id,name FROM projects WHERE id=ANY(%s) AND archived_at IS NULL
                AND taskline_project_role(id,%s) IN ('admin','developer','viewer')
            ), leaves AS (
                SELECT t.* FROM tasks t JOIN scope s ON s.id=t.project_id
                WHERE t.task_kind='task' AND NOT EXISTS (SELECT 1 FROM tasks c WHERE c.parent_id=t.id)
            )
            SELECT s.id,s.name,count(l.id) AS total,
                count(*) FILTER(WHERE l.status='todo') AS todo,
                count(*) FILTER(WHERE l.status='doing') AS doing,
                count(*) FILTER(WHERE l.status='done') AS done,
                count(*) FILTER(WHERE l.status='rejected') AS rejected,
                count(*) FILTER(WHERE l.status IN ('todo','doing') AND l.due_date<CURRENT_DATE) AS overdue,
                coalesce(round(avg(CASE WHEN l.status='done' THEN 100 WHEN l.status='doing'
                    THEN l.manual_progress ELSE 0 END) FILTER(WHERE l.status<>'rejected'),1),0) AS progress
            FROM scope s LEFT JOIN leaves l ON l.project_id=s.id
            GROUP BY GROUPING SETS ((s.id,s.name),()) ORDER BY s.id NULLS LAST""", (ids, user['id'])).fetchall()
            totals = rows.pop()
            del totals['id'], totals['name']
            return {"project_id": project_id, "projects": rows, "totals": totals}

    return router
