"""Project list and settings, creation permissions, capabilities, access and membership routes."""
from fastapi import HTTPException
from fastapi import Query
from fastapi import Request
from pydantic import ValidationError
from typing import Annotated
from fastapi import APIRouter
from pydantic.json_schema import SkipJsonSchema

try:
    from .project_labels import LabelNames, replace_labels
except ImportError:
    from project_labels import LabelNames, replace_labels

EXPORTS = ['administrator_permission', 'assign_member', 'create_project', 'creation_permission', 'list_creators', 'project_access', 'project_capabilities', 'project_settings', 'projects', 'remove_member', 'search_directory', 'transfer_destinations', 'update_project_fields', 'viewer_permission']


def router_for(main):
    router = APIRouter()

    class NewProjectInput(main.ProjectInput):
        # Left out of the schema so the assistant's create_project tool does not offer it.
        labels: SkipJsonSchema[LabelNames] = []

    @router.get("/api/admin/project-creation")
    def list_creators(user: main.User):
        if not user["is_admin"]:
            raise HTTPException(403, "Administrator access is required.")
        with main.connect() as db:
            return db.execute("SELECT name, email, is_admin, can_create, is_viewer FROM users WHERE is_admin OR can_create OR is_viewer ORDER BY name, id").fetchall()


    @router.put("/api/admin/administrators")
    def administrator_permission(data: main.CreationPermission, user: main.User):
        with main.connect() as db:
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
            main.ops.audit(db, user["id"], "system_admin_granted" if data.allowed else "system_admin_revoked", target_user_id=target["id"])
            return db.execute("UPDATE users SET is_admin=%s WHERE id=%s RETURNING id, name, is_admin",
                              (data.allowed, target["id"])).fetchone()


    @router.put("/api/admin/viewers")
    def viewer_permission(data: main.CreationPermission, user: main.User):
        """Grant or revoke integrated read-only access to every project."""
        if not user["is_admin"]:
            raise HTTPException(403, "System administrator access is required.")
        with main.connect() as db:
            account = db.execute("UPDATE users SET is_viewer=%s WHERE email=%s RETURNING id, name, is_viewer",
                                 (data.allowed, data.email)).fetchone()
            if not account:
                raise HTTPException(404, "The registered account was not found.")
            main.ops.audit(db, user["id"], "integrated_viewer_granted" if data.allowed else "integrated_viewer_revoked", target_user_id=account["id"])
            return account


    @router.put("/api/admin/project-creation")
    def creation_permission(data: main.CreationPermission, user: main.User):
        if not user["is_admin"]:
            raise HTTPException(403, "Administrator access is required.")
        with main.connect() as db:
            if not data.allowed and db.execute("SELECT 1 FROM users WHERE email=%s AND is_admin", (data.email,)).fetchone():
                raise HTTPException(409, "System administrators can always create projects.")
            account = db.execute("UPDATE users SET can_create = %s WHERE email = %s RETURNING id, name, can_create",
                                 (data.allowed, data.email)).fetchone()
            if not account:
                raise HTTPException(404, "The registered account was not found.")
            main.ops.audit(db, user["id"], "project_creator_granted" if data.allowed else "project_creator_revoked", target_user_id=account["id"])
            return account


    @router.get("/api/projects")
    def projects(user: main.User, include_metrics: bool = False):
        # As in the dashboard, open leaves propagate through visible ancestors only.
        # Keep groups in the recursive walk, but only work leaves can seed open paths.
        open_nodes = """, open_nodes(project_id, id, parent_id) AS (
            SELECT project_id, id, parent_id FROM scoped WHERE is_leaf AND status IN ('todo','doing')
            UNION
            SELECT p.project_id, p.id, p.parent_id FROM scoped p
            JOIN open_nodes c ON c.project_id=p.project_id AND c.parent_id=p.id
        )""" if include_metrics else ""
        metric_counts = """,
            round(avg(CASE WHEN t.status='done' THEN 100 WHEN t.status='doing'
                THEN t.manual_progress ELSE 0 END)
                FILTER (WHERE t.is_leaf AND t.status<>'rejected'),1) AS progress,
            count(*) FILTER (WHERE o.id IS NOT NULL AND t.due_date<current_date) AS overdue
        """ if include_metrics else ""
        open_join = "LEFT JOIN open_nodes o ON o.project_id=t.project_id AND o.id=t.id" if include_metrics else ""
        metric_columns = ", counts.progress, coalesce(counts.overdue,0) AS overdue" if include_metrics else ""
        # Keep the list role while using the task read role for archived projects.
        with main.connect() as db:
            return db.execute(f"""
                WITH RECURSIVE visible AS (
                    SELECT p.id, p.name, p.description, p.owner_id, p.public_intake, p.archived_at,
                        p.roster_enabled, p.documents_enabled, r.role, v.visited_at,
                        CASE WHEN p.archived_at IS NULL THEN r.role
                            ELSE taskline_project_read_role(p.id,%(actor)s) END AS read_role
                    FROM projects p LEFT JOIN project_visits v ON v.project_id=p.id AND v.user_id=%(actor)s
                    CROSS JOIN LATERAL (SELECT taskline_project_role(p.id,%(actor)s) AS role) r
                    WHERE r.role IS NOT NULL
                ), scoped AS (
                    SELECT t.project_id, t.id, t.parent_id, t.status, t.manual_progress, t.due_date,
                        t.task_kind='task' AND NOT EXISTS (SELECT 1 FROM tasks c WHERE c.project_id=t.project_id AND c.parent_id=t.id) AS is_leaf
                    FROM tasks t JOIN visible p ON p.id=t.project_id
                    WHERE p.read_role<>'requester' OR (t.project_id,t.id) IN (
                        SELECT project_id,id FROM taskline_own_tasks(%(actor)s)
                    )
                ){open_nodes}, counts AS (
                    SELECT t.project_id, count(*) FILTER (WHERE t.is_leaf) AS leaf_count,
                        count(*) FILTER (WHERE t.is_leaf AND t.status='todo') AS todo,
                        count(*) FILTER (WHERE t.is_leaf AND t.status='doing') AS doing
                        {metric_counts}
                    FROM scoped t {open_join}
                    GROUP BY t.project_id
                )
                SELECT p.id, p.name, p.description, p.owner_id, p.public_intake, p.archived_at,
                p.roster_enabled, p.documents_enabled,
                p.role, coalesce(taskline_direct_project_role(p.id,%(actor)s)='admin', false) AS direct_admin,
                ARRAY(SELECT parent.id FROM project_relations rel
                    JOIN projects parent ON parent.id=rel.parent_project_id
                    WHERE rel.child_project_id=p.id AND parent.archived_at IS NULL
                    AND p.archived_at IS NULL AND p.role IN ('admin','developer','viewer')
                    AND taskline_project_role(parent.id,%(actor)s) IN ('admin','developer','viewer')
                    ORDER BY parent.id) AS parent_ids,
                coalesce(counts.leaf_count,0) AS leaf_count, coalesce(counts.todo,0) AS todo,
                coalesce(counts.doing,0) AS doing, labels.labels{metric_columns}
                FROM visible p LEFT JOIN counts ON counts.project_id=p.id
                CROSS JOIN LATERAL (
                    SELECT coalesce(jsonb_agg(jsonb_build_object('id',l.id,'name',l.name) ORDER BY lower(l.name),l.id),'[]') AS labels
                    FROM project_label_links x JOIN project_labels l ON l.id=x.label_id WHERE x.project_id=p.id
                ) labels
                ORDER BY p.visited_at DESC NULLS LAST,p.id""", {"actor": user["id"]}).fetchall()


    @router.put("/api/projects/{project_id}/settings", status_code=204)
    def project_settings(project_id: main.TaskId, data: main.ProjectInput, user: main.User):
        with main.connect() as db:
            main.require_manager(db, project_id, user)
            db.execute("UPDATE projects SET name=%s, description=%s, public_intake=%s WHERE id=%s",
                       (data.name, data.description, data.public_intake, project_id))


    @router.patch("/api/projects/{project_id}/settings", status_code=204)
    def update_project_fields(project_id: main.TaskId, data: main.ProjectFields, user: main.User):
        fields = data.model_dump(exclude_unset=True)
        with main.connect() as db:
            main.require_manager(db, project_id, user)
            db.execute("UPDATE projects SET " + ", ".join(f"{name}=%s" for name in fields) + " WHERE id=%s",
                       (*fields.values(), project_id))


    @router.post("/api/projects", status_code=201)
    def create_project(data: NewProjectInput, user: main.User):
        if not (user["is_admin"] or user["can_create"]):
            raise HTTPException(403, "Permission to create projects is required.")
        with main.connect() as db:
            project = db.execute(
                "INSERT INTO projects (name, description, owner_id, public_intake) VALUES (%s, %s, %s, %s) RETURNING id, name, description, owner_id, public_intake",
                (data.name, data.description, user["id"], data.public_intake),
            ).fetchone()
            db.execute("INSERT INTO project_members (project_id,user_id,role) VALUES (%s, %s, 'admin')", (project["id"], user["id"]))
            project["labels"] = replace_labels(db, project["id"], data.labels, user["id"]) if data.labels else []
            return project


    @router.get("/api/projects/{project_id}/capabilities", tags=["Projects"],
             summary="Inspect the current user's project and task capabilities")
    def project_capabilities(project_id: main.TaskId, user: main.User, task_id: main.TaskId | None = None,
                             roster_target_id: main.TaskId | None = None):
        """Report current permission and state checks; mutation endpoints remain authoritative."""
        with main.connect() as db:
            project = main.get_project(db, project_id, user)
            role = project["role"]
            editor = main.permissions.can_edit(role)
            manager = role == "admin"
            owner = project["owner_id"] == user["id"]
            own_roster = None
            if project["roster_enabled"] and editor:
                own_roster = db.execute("""SELECT u.roster_managed FROM users u JOIN project_members m
                    ON m.user_id=u.id WHERE m.project_id=%s AND u.id=%s""",
                    (project_id, user["id"])).fetchone()
            result = {
                "project_id": project_id, "role": project["role"],
                "document_ai_enabled": main.document_ai.document_ai_enabled(db, project_id),
                "is_owner": owner, "is_system_admin": bool(user["is_admin"]),
                "project": {
                    "view": True, "create_top_level_task": main.permissions.can_create_task(role),
                    "view_all_tasks": main.permissions.sees_all_tasks(role),
                    "create_subtask": editor, "create_group": editor, "import_under_existing_parent": editor,
                    "edit_tasks": editor, "transfer_tasks": editor,
                    "manage_settings_members_tags": manager,
                    "transfer_ownership": bool(manager and project["direct_admin"] and (owner or user["is_admin"])),
                    "manage_relations": bool(manager and project["direct_admin"]),
                    "view_roster": bool(project["roster_enabled"] and main.permissions.sees_all_tasks(role)),
                    "view_documents": bool(project.get("documents_enabled") or project.get("shared_documents_available")),
                    "edit_own_roster": bool(own_roster and own_roster["roster_managed"]),
                    "edit_other_members_roster": bool(project["roster_enabled"] and manager),
                    "comment_and_attach": main.permissions.can_participate(role),
                },
            }
            if task_id is not None:
                task = main.get_task(db, project_id, task_id)
                leaf = not main.has_children(db, project_id, task_id)
                kind = task.get("task_kind", "task")
                actionable = leaf and kind == "task"
                can_convert = (manager and task.get("recurring_rule_id") is None
                               and task["status"] == "todo" and task["assignee_id"] is None)
                if not leaf:
                    task = main.lookup_task_rows(db, project_id, [task_id])[0]
                status, mine = task["status"], task["assignee_id"] == user["id"]
                result["task"] = {
                    "id": task_id, "status": status, "is_leaf": leaf,
                    "assigned_to_me": mine, "task_kind": kind, "is_actionable": actionable,
                    "kind_version": task.get("kind_version"),
                    "actions": {
                        "change_kind": can_convert,
                        "edit_text_schedule_tags_relationships": editor and kind == "task",
                        "edit_text_tags_relationships": editor,
                        "edit_schedule": editor and kind == "task",
                        "add_child": editor and (not actionable or status not in ("doing", "rejected")),
                        "schedule_due_date_is_derived": not leaf and kind == "task",
                        "transfer": editor,
                        "claim": editor and actionable and (status == "todo" or (status == "doing" and mine)),
                        "complete": editor and actionable and mine and status in ("doing", "done"),
                        "reject": editor and actionable and (status in ("todo", "rejected") or (status == "doing" and mine)),
                        "release": editor and actionable and (status == "todo" or (status == "doing" and mine)),
                        "reopen": editor and actionable and status in ("todo", "done", "rejected"),
                        "set_progress": editor and actionable and mine and status == "doing",
                        "reassign": manager and actionable and status == "doing",
                        "delete": manager and leaf and (kind == "group" or status in ("done", "rejected")),
                        "comment_and_attach": main.permissions.can_participate(role),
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


    @router.get("/api/projects/{project_id}/transfer-destinations", tags=["Projects"],
             summary="List visible projects and transfer eligibility")
    def transfer_destinations(project_id: main.TaskId, user: main.User):
        """List only projects visible to the caller; transfers require editing both projects."""
        with main.connect() as db:
            source = main.get_project(db, project_id, user)
            source_editable = main.permissions.can_edit(source["role"])
            rows = db.execute("""SELECT p.id, p.name, r.role FROM projects p
                CROSS JOIN LATERAL (SELECT taskline_project_role(p.id,%s) AS role) r
                WHERE p.id<>%s AND r.role IS NOT NULL ORDER BY p.name, p.id""", (user["id"], project_id)).fetchall()
            return {"source_project_id": project_id, "source_editable": source_editable,
                    "destinations": [{**row, "editable": main.permissions.can_edit(row["role"]),
                                      "can_transfer": source_editable and main.permissions.can_edit(row["role"])}
                                     for row in rows]}


    @router.put("/api/projects/{project_id}/access")
    def project_access(project_id: main.TaskId, data: main.ProjectAccess, user: main.User):
        with main.connect() as db:
            main.require_manager(db, project_id, user)
            main.ops.audit(db, user["id"], "public_intake_changed", project_id=project_id, public_intake=data.public_intake)
            return db.execute("UPDATE projects SET public_intake=%s WHERE id=%s RETURNING public_intake",
                              (data.public_intake, project_id)).fetchone()


    @router.get("/api/projects/{project_id}/directory", response_model=main.DirectoryPage)
    def search_directory(project_id: main.TaskId, request: Request, user: main.User,
                         q: Annotated[str, Query(max_length=120)] = "",
                         department: Annotated[str | None, Query(max_length=512)] = None,
                         cursor: Annotated[str | None, Query(max_length=512)] = None):
        with main.connect() as db:
            main.require_manager(db, project_id, user, lock=False)
            provider = main.configured_directory(request)
            try:
                return main.DirectoryPage.model_validate(provider.search(db, query=q.strip(), department=department, cursor=cursor))
            except ValidationError:
                raise HTTPException(502, "The directory provider returned invalid data.") from None


    @router.post("/api/projects/{project_id}/members")
    def assign_member(project_id: main.TaskId, data: main.MemberRole, request: Request, user: main.User):
        with main.connect() as db:
            project = main.require_manager(db, project_id, user)
            if data.email is not None:
                member = db.execute("SELECT id, name FROM users WHERE email=%s", (data.email,)).fetchone()
            else:
                provider = main.configured_directory(request)
                identity = provider.resolve(db, key=data.directory_key)
                if identity is None:
                    raise HTTPException(404, "The directory entry was not found.")
                if type(provider) is main.directory_provider.LocalDirectory:
                    member = db.execute("SELECT id,name FROM users WHERE id=%s", (identity["user_id"],)).fetchone()
                else:
                    try:
                        identity = main.DirectoryIdentity.model_validate(identity)
                    except ValidationError:
                        raise HTTPException(502, "The directory provider returned invalid data.") from None
                    member = main.identities.resolve_identity(db, identity.issuer, identity.subject, identity.name, identity.email)
            if not member:
                raise HTTPException(404, "The registered account was not found.")
            main.require_direct_admin_for_self_grant(project, user, member["id"], data.role)
            if member["id"] == project["owner_id"] and data.role != "admin":
                raise HTTPException(409, "The owner must retain administrator access.")
            db.execute("""INSERT INTO project_members (project_id,user_id,role) VALUES (%s,%s,%s)
                       ON CONFLICT (project_id,user_id) DO UPDATE SET role=excluded.role""",
                       (project_id, member["id"], data.role))
            main.ops.audit(db, user["id"], "member_set", project_id=project_id, target_user_id=member["id"], role=data.role)
            return {"id": member["id"], "name": member["name"]}


    @router.delete("/api/projects/{project_id}/members/{member_id}", status_code=204)
    def remove_member(project_id: main.TaskId, member_id: main.TaskId, user: main.User):
        with main.connect() as db:
            project = main.require_manager(db, project_id, user)
            if project["owner_id"] == member_id:
                raise HTTPException(409, "The project owner cannot be removed.")
            if db.execute("SELECT 1 FROM tasks WHERE project_id=%s AND assignee_id=%s AND status='doing'",
                          (project_id, member_id)).fetchone():
                raise HTTPException(409, "Complete or release the active task first.")
            db.execute("DELETE FROM project_members WHERE project_id=%s AND user_id=%s", (project_id, member_id))
            main.ops.audit(db, user["id"], "member_removed", project_id=project_id, target_user_id=member_id)

    main.__dict__.update({name: value for name, value in locals().items() if name in EXPORTS})
    return router
