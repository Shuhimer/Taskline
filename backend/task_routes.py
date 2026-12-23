"""Project workspace, task search and detail, creation, import, transfer, scheduling, comments and status changes."""
from collections import defaultdict
from datetime import date
from fastapi import File
from fastapi import Form
from fastapi import HTTPException
from fastapi import Header
from fastapi import Query
from fastapi import Response
from fastapi.encoders import jsonable_encoder
from fastapi import UploadFile
from pydantic import ValidationError
from typing import Annotated
from typing import Literal
import hashlib
import json
import re
from fastapi import APIRouter

EXPORTS = ['set_task_kind', 'add_comment', 'change_task', 'change_task_in', 'create_task', 'create_task_with_attachments', 'edit_comment', 'edit_task_text', 'get_task_detail', 'import_tasks', 'link_tasks', 'move_task', 'preview_task_transfer', 'project_workspace', 'schedule_task', 'search_tasks', 'task_discussion', 'task_mentionable', 'transfer_tasks', 'unlink_tasks']


def router_for(main):
    router = APIRouter()
    @router.put("/api/projects/{project_id}/tasks/{task_id}/text", status_code=204)
    def edit_task_text(project_id: main.TaskId, task_id: main.TaskId, data: main.TaskText, user: main.User):
        with main.connect() as db:
            main.require_task_editor(db, project_id, user)
            main.get_task(db, project_id, task_id)
            if data.base_title is not None and data.base_description is not None:
                # Browsers submit textareas with \n line endings; compare on that basis.
                changed = db.execute(
                    "UPDATE tasks SET title=%s, description=%s WHERE id=%s AND title=%s AND replace(description, E'\\r\\n', E'\\n')=%s",
                    (data.title, data.description, task_id, data.base_title, data.base_description.replace("\r\n", "\n").strip())).rowcount
                if not changed:
                    raise HTTPException(409, "Someone else changed this task first.")
                return
            db.execute("UPDATE tasks SET title=%s, description=%s WHERE id=%s",
                       (data.title, data.description, task_id))


    @router.get("/api/projects/{project_id}")
    def project_workspace(project_id: main.TaskId, user: main.User, include_closed: bool = False,
                          response: Response = None, if_none_match: Annotated[str | None, Header()] = None):
        with main.connect() as db:
            project = main.get_project(db, project_id, user)
            etag_headers = None
            if response is not None:
                # Everything the response shows comes from rows that bump project_revisions, plus the project
                # row and the caller's role (hashed here), and the date (overdue flags).
                row = db.execute("SELECT rev FROM project_revisions WHERE project_id=%s", (project_id,)).fetchone()
                key = json.dumps([row["rev"] if row else 0, user["id"], include_closed, date.today().isoformat(),
                                  jsonable_encoder(project)], sort_keys=True)
                etag = 'W/"' + hashlib.sha1(key.encode()).hexdigest() + '"'
                etag_headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
                if if_none_match and etag in [value.strip() for value in if_none_match.split(",")]:
                    return Response(status_code=304, headers=etag_headers)
            tasks = db.execute(
                """SELECT t.id, t.parent_id, t.title, t.description, t.priority, t.status,
                t.group_hue, t.manual_progress, t.sort_position, t.task_kind, t.kind_version, t.recurring_rule_id,
                (SELECT count(*) FROM task_comments c WHERE c.task_id=t.id) AS comment_count,
                (SELECT count(*) FROM task_attachments a WHERE a.task_id=t.id) AS attachment_count,
                ARRAY(SELECT tag_id FROM task_tags tt WHERE tt.task_id=t.id ORDER BY tag_id) AS tag_ids,
                t.planned_start, t.due_date, t.started_at, t.ended_at, t.assignee_id, u.name AS assignee_name FROM tasks t
                LEFT JOIN users u ON u.id = t.assignee_id
                WHERE t.project_id = %s""" + main.scope_sql() + """ ORDER BY t.sort_position,t.id""",
                (project_id,),
            ).fetchall()
            visible_ids = {task["id"] for task in tasks}
            for task in tasks:
                if task["parent_id"] not in visible_ids:
                    task["parent_id"] = None  # A requester's own request stands alone.
            links = defaultdict(list)
            for edge in db.execute("SELECT first_id, second_id FROM task_relations WHERE project_id=%s ORDER BY first_id, second_id", (project_id,)):
                if edge["first_id"] in visible_ids and edge["second_id"] in visible_ids:
                    links[edge["first_id"]].append(edge["second_id"])
                    links[edge["second_id"]].append(edge["first_id"])
            for task in tasks:
                task["related_ids"] = links[task["id"]]
            tags = db.execute("SELECT id,name FROM project_tags WHERE project_id=%s ORDER BY name", (project_id,)).fetchall()
            members = [] if not main.permissions.sees_all_tasks(project["role"]) else db.execute(
                """SELECT u.id, u.name, m.role, u.roster_managed FROM users u JOIN project_members m ON m.user_id=u.id
                   WHERE m.project_id=%s ORDER BY u.name, u.id""", (project_id,)).fetchall()

        tasks, totals = main.summarize(tasks)
        if not include_closed:
            tasks = [task for task in tasks if task["status"] in ("todo", "doing")]
        result = {"project": project, "tasks": tasks, "totals": totals, "members": members, "tags":tags}
        if response is None:  # called directly (tests, internal callers)
            return result
        response.headers.update(etag_headers)
        return result


    @router.get("/api/projects/{project_id}/tasks")
    def search_tasks(project_id: main.TaskId, user: main.User, task_id: main.TaskId | None = None,
                     q: Annotated[str | None, Query(max_length=120)] = None,
                     status: Literal['todo', 'doing', 'done', 'rejected'] | None = None,
                     task_kind: Literal['task','group'] | None = None,
                     assignee_id: main.TaskId | None = None, tag_id: main.TaskId | None = None,
                     parent_id: main.TaskId | None = None, root_only: bool = False,
                     due_from: date | None = None, due_to: date | None = None,
                     include_closed: bool = False,
                     offset: Annotated[int, Query(ge=0, le=1000000)] = 0,
                     limit: Annotated[int, Query(ge=1, le=100)] = 25,
                     task_ids: Annotated[list[main.TaskId] | None, Query(min_length=1, max_length=500)] = None):
        filters = ["t.project_id=%s", main.scope_sql()[5:]]
        params = [project_id]
        for condition, value in (
            ("t.task_kind=%s", task_kind), ("t.id=%s", task_id), ("strpos(lower(t.title),lower(%s))>0", q),
            ("t.assignee_id=%s", assignee_id), ("t.parent_id=%s", parent_id),
            ("t.due_date >= %s", due_from), ("t.due_date <= %s", due_to),
        ):
            if value is not None:
                filters.append(condition)
                params.append(value)
        if root_only:
            filters.append("t.parent_id IS NULL")
        if task_ids is not None:
            filters.append("t.id = ANY(%s)")
            params.append(task_ids)
        if tag_id is not None:
            filters.append("EXISTS (SELECT 1 FROM task_tags tt WHERE tt.task_id=t.id AND tt.tag_id=%s)")
            params.append(tag_id)
        if status or not include_closed:
            # Leaf status is stored directly; only candidate groups need a subtree walk.
            # The ordered index scan can stop as soon as a page of matches is found.
            derived_status = """CASE WHEN (SELECT 1 FROM tasks c WHERE c.parent_id=t.id LIMIT 1) IS NULL
                THEN t.status ELSE (
                    WITH RECURSIVE descendants(id,status,task_kind) AS (
                        SELECT t.id,t.status,t.task_kind
                        UNION ALL SELECT child.id,child.status,child.task_kind FROM descendants d
                            JOIN tasks child ON child.parent_id=d.id
                    ) SELECT CASE
                        WHEN count(*)=0 THEN 'todo'
                        WHEN count(*) FILTER (WHERE d.status<>'rejected')=0 THEN 'rejected'
                        WHEN count(*) FILTER (WHERE d.status<>'rejected')=count(*) FILTER (WHERE d.status='done') THEN 'done'
                        WHEN count(*) FILTER (WHERE d.status IN ('done','doing'))>0 THEN 'doing'
                        ELSE 'todo' END
                    FROM descendants d WHERE d.task_kind='task' AND (SELECT 1 FROM tasks c WHERE c.parent_id=d.id LIMIT 1) IS NULL
                ) END"""
            if status:
                filters.append(derived_status + "=%s")
                params.append(status)
            else:
                filters.append(derived_status + " IN ('todo','doing')")
        with main.connect() as db:
            main.get_project(db, project_id, user)
            rows = db.execute("SELECT t.id FROM tasks t WHERE " + " AND ".join(filters) +
                              " ORDER BY t.id DESC LIMIT %s OFFSET %s", (*params, limit + 1, offset)).fetchall()
            ids = [row['id'] for row in rows[:limit]]
            return {'tasks': main.lookup_task_rows(db, project_id, ids), 'offset': offset,
                    'limit': limit, 'has_more': len(rows) > limit}


    @router.get("/api/projects/{project_id}/tasks/{task_id}")
    def get_task_detail(project_id: main.TaskId, task_id: main.TaskId, user: main.User):
        with main.connect() as db:
            main.get_project(db, project_id, user)
            main.get_task(db, project_id, task_id)
            return main.lookup_task_rows(db, project_id, [task_id])[0]


    @router.post("/api/projects/{project_id}/tasks", status_code=201)
    def create_task(project_id: main.TaskId, data: main.TaskInput, user: main.User):
        with main.connect() as db:
            project = main.get_project(db, project_id, user, lock=True)
            return main.create_task_in_db(db, project_id, data, project, user["id"])


    @router.post("/api/projects/{project_id}/tasks/with-attachments", status_code=201)
    def create_task_with_attachments(project_id: main.TaskId, user: main.User,
            task: Annotated[str, Form()], request_key: Annotated[str, Form()],
            files: Annotated[list[UploadFile], File()]):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", request_key):
            raise HTTPException(422, "Invalid creation request key.")
        if not 1 <= len(files) <= 10:
            raise HTTPException(422, "Choose between 1 and 10 attachments.")
        try:
            data = main.TaskInput.model_validate_json(task)
        except ValidationError:
            raise HTTPException(422, "Please check the task details.")
        attachments = [main.read_attachment(file) for file in files]
        # Use the submitted dates so an unchanged retry across midnight keeps its identity.
        digest = hashlib.sha256(json.dumps(json.loads(task), sort_keys=True).encode())
        for filename, content in attachments:
            for part in (filename.encode(), content):
                digest.update(len(part).to_bytes(8, 'big'))
                digest.update(part)
        fingerprint = digest.hexdigest()
        main.check_task_creation_access(project_id, data, user)   # before anything is written to object storage
        staged = [main.stage_attachment(content) for _, content in attachments]
        with main.connect() as db:
            project = main.get_project(db, project_id, user, lock=True)
            prior = db.execute("""SELECT task_id,payload_hash FROM task_creation_requests
                WHERE user_id=%s AND project_id=%s AND request_key=%s""", (user['id'], project_id, request_key)).fetchone()
            if prior:
                if prior['payload_hash'] != fingerprint:
                    raise HTTPException(409, "The creation request key was already used for different content.")
                existing = main.get_task(db, project_id, prior['task_id'])
                return {"id": existing["id"]}
            created = main.create_task_in_db(db, project_id, data, project, user["id"])
            for (filename, content), (stored, key, head) in zip(attachments, staged):
                db.execute("""INSERT INTO task_attachments(task_id,uploaded_by,filename,size_bytes,content,storage_key,head)
                    VALUES(%s,%s,%s,%s,%s,%s,%s)""", (created['id'], user['id'], filename, len(content), stored, key, head))
                main.commit_attachment(db, key)
            db.execute("""INSERT INTO task_creation_requests(user_id,project_id,request_key,payload_hash,task_id)
                VALUES(%s,%s,%s,%s,%s)""", (user['id'], project_id, request_key, fingerprint, created['id']))
            return created


    @router.post("/api/projects/{project_id}/tasks/import", status_code=201)
    def import_tasks(project_id: main.TaskId, data: main.TaskImport, user: main.User):
        ordered = main.order_import(data.tasks)
        ids = {}
        with main.connect() as db:
            project = main.get_project(db, project_id, user, lock=True)
            kind = 'group' if any(item.task_kind == 'group' for item in ordered) else 'task'
            main.require_task_creator(project, data.parent_id, kind)
            main.prepare_parent(db, project_id, data.parent_id)
            for task in ordered:
                parent_id = data.parent_id if task.parent_key is None else ids[task.parent_key]
                ids[task.key] = main.insert_task(db, project_id, parent_id, task, user["id"])["id"]
            main.refresh_due_dates(db, project_id)
        return {"count": len(ids), "ids": ids}


    @router.get("/api/projects/{project_id}/tasks/transfer/preview")
    def preview_task_transfer(project_id: main.TaskId, destination_project_id: main.TaskId,
                              task_ids: Annotated[list[main.TaskId], Query(min_length=1, max_length=5000)], user: main.User):
        data = main.TaskTransfer(destination_project_id=destination_project_id, task_ids=task_ids)
        with main.connect() as db:
            ids, old_parents = main.task_transfer_plan(db, project_id, data, user)
            project = main.get_project(db, project_id, user)
            visibility = main.document_access.visible_sql(project["role"])
            effects = db.execute(f"""SELECT
                (SELECT count(*) FROM tasks t WHERE t.project_id=%s AND t.id=ANY(%s) AND t.status='doing'
                    AND NOT EXISTS (SELECT 1 FROM project_members m WHERE m.project_id=%s AND m.user_id=t.assignee_id)) AS requeued_count,
                (SELECT count(*) FROM task_relations r WHERE r.project_id=%s AND
                    ((r.first_id=ANY(%s)) <> (r.second_id=ANY(%s)))) AS removed_cross_project_links,
                (SELECT count(*) FROM task_comments WHERE task_id=ANY(%s)) AS comment_count,
                (SELECT count(*) FROM task_attachments WHERE task_id=ANY(%s)) AS attachment_count,
                (SELECT count(*) FROM document_task_links l JOIN project_documents d ON (d.project_id,d.id)=(l.project_id,l.document_id)
                    WHERE l.project_id=%s AND l.task_id=ANY(%s) AND d.archived_at IS NULL AND {visibility}) AS removed_document_links,
                (SELECT count(*) FROM task_history WHERE project_id=%s AND task_id=ANY(%s)) AS history_count,
                (SELECT count(DISTINCT pt.name) FROM task_tags tt JOIN project_tags pt
                    ON pt.id=tt.tag_id AND pt.project_id=tt.project_id WHERE tt.project_id=%s AND tt.task_id=ANY(%s)
                    AND NOT EXISTS (SELECT 1 FROM project_tags d WHERE d.project_id=%s AND d.name=pt.name)) AS new_tag_count""",
                (project_id, ids, destination_project_id, project_id, ids, ids, ids, ids, project_id, ids, project_id, ids, project_id, ids, destination_project_id)).fetchone()
            if not project.get('documents_enabled'):
                effects.pop('removed_document_links', None)
            return {"source_project_id": project_id, "destination_project_id": destination_project_id,
                    "task_ids": ids, "moved_count": len(ids), "old_parent_ids": old_parents, **effects}


    @router.post("/api/projects/{project_id}/tasks/transfer")
    def transfer_tasks(project_id: main.TaskId, data: main.TaskTransfer, user: main.User):
        destination = data.destination_project_id
        with main.connect() as db:
            ids, old_parents = main.task_transfer_plan(db, project_id, data, user)
            db.execute("""INSERT INTO project_tags(project_id,name)
                SELECT DISTINCT %s,pt.name FROM task_tags tt
                JOIN project_tags pt ON pt.project_id=tt.project_id AND pt.id=tt.tag_id
                WHERE tt.project_id=%s AND tt.task_id=ANY(%s)
                ON CONFLICT (project_id,name) DO NOTHING""", (destination, project_id, ids))
            tags = db.execute("""SELECT tt.task_id, dest.id AS tag_id FROM task_tags tt
                JOIN project_tags src ON src.project_id=tt.project_id AND src.id=tt.tag_id
                JOIN project_tags dest ON dest.project_id=%s AND dest.name=src.name
                WHERE tt.project_id=%s AND tt.task_id=ANY(%s)""", (destination, project_id, ids)).fetchall()
            links = db.execute("""SELECT first_id,second_id FROM task_relations
                WHERE project_id=%s AND first_id=ANY(%s) AND second_id=ANY(%s)""",
                (project_id, ids, ids)).fetchall()
            # Remove dependencies before changing the composite project/task keys.
            db.execute("DELETE FROM document_task_links WHERE project_id=%s AND task_id=ANY(%s)", (project_id, ids))
            db.execute("DELETE FROM task_tags WHERE project_id=%s AND task_id=ANY(%s)", (project_id, ids))
            db.execute("DELETE FROM task_relations WHERE project_id=%s AND (first_id=ANY(%s) OR second_id=ANY(%s))",
                       (project_id, ids, ids))
            db.execute("UPDATE task_history SET project_id=%s WHERE project_id=%s AND task_id=ANY(%s)",
                       (destination, project_id, ids))
            db.execute("""WITH ordered AS (
                    SELECT t.id, row_number() OVER (ORDER BY t.sort_position,t.id) AS position,
                        t.status='doing' AND NOT EXISTS
                            (SELECT 1 FROM project_members m WHERE m.project_id=%s AND m.user_id=t.assignee_id) AS requeue
                    FROM tasks t WHERE t.project_id=%s AND t.id=ANY(%s)
                ), base AS (SELECT coalesce(max(sort_position),0) AS position FROM tasks WHERE project_id=%s)
                UPDATE tasks t SET project_id=%s,
                    parent_id=CASE WHEN t.parent_id=ANY(%s) THEN t.parent_id ELSE NULL END,
                    sort_position=base.position+ordered.position,
                    status=CASE WHEN ordered.requeue THEN 'todo' ELSE t.status END,
                    assignee_id=CASE WHEN ordered.requeue THEN NULL ELSE t.assignee_id END,
                    manual_progress=CASE WHEN ordered.requeue THEN 0 ELSE t.manual_progress END,
                    started_at=CASE WHEN ordered.requeue THEN NULL ELSE t.started_at END,
                    ended_at=CASE WHEN ordered.requeue THEN NULL ELSE t.ended_at END
                FROM ordered,base WHERE t.id=ordered.id""",
                (destination, project_id, ids, destination, destination, ids))
            if tags:
                db.execute("""INSERT INTO task_tags(project_id,task_id,tag_id)
                    SELECT %s,task_id,tag_id FROM unnest(%s::bigint[],%s::bigint[]) AS x(task_id,tag_id)""",
                    (destination, [tag["task_id"] for tag in tags], [tag["tag_id"] for tag in tags]))
            if links:
                db.execute("""INSERT INTO task_relations(project_id,first_id,second_id)
                    SELECT %s,first_id,second_id FROM unnest(%s::bigint[],%s::bigint[]) AS x(first_id,second_id)""",
                    (destination, [link["first_id"] for link in links], [link["second_id"] for link in links]))
            db.execute("""UPDATE tasks p SET started_at=NULL,ended_at=NULL WHERE p.project_id=%s AND p.id=ANY(%s)
                AND NOT EXISTS (SELECT 1 FROM tasks c WHERE c.project_id=p.project_id AND c.parent_id=p.id)""",
                (project_id, old_parents))
            db.execute("""SELECT taskline_history(%s,task_id,'transfer',
                jsonb_build_object('from_project_id',%s,'to_project_id',%s)) FROM unnest(%s::bigint[]) AS task_id""",
                (destination, project_id, destination, ids))
            main.refresh_due_dates(db, project_id)
            main.refresh_due_dates(db, destination)
            return {"moved_count": len(ids)}


    @router.put("/api/projects/{project_id}/tasks/{task_id}/parent", status_code=204)
    def move_task(project_id: main.TaskId, task_id: main.TaskId, data: main.ParentChange, user: main.User):
        with main.connect() as db:
            main.require_task_editor(db, project_id, user)
            main.get_task(db, project_id, task_id)
            if data.parent_id is not None:
                cycle = db.execute("""WITH RECURSIVE ancestors AS (
                        SELECT id, parent_id FROM tasks WHERE project_id=%s AND id=%s
                        UNION ALL
                        SELECT t.id, t.parent_id FROM tasks t JOIN ancestors a ON t.id=a.parent_id
                    ) SELECT 1 FROM ancestors WHERE id=%s""", (project_id, data.parent_id, task_id)).fetchone()
                if cycle:
                    raise HTTPException(409, "A task cannot be moved under itself or a descendant.")
            main.prepare_parent(db, project_id, data.parent_id)
            old_parent = db.execute("SELECT parent_id FROM tasks WHERE id=%s", (task_id,)).fetchone()["parent_id"]
            db.execute("UPDATE tasks SET parent_id=%s WHERE id=%s", (data.parent_id, task_id))
            main.refresh_due_dates(db, project_id)
            if old_parent and not main.has_children(db, project_id, old_parent):
                db.execute("UPDATE tasks SET started_at=NULL, ended_at=NULL WHERE id=%s", (old_parent,))


    @router.put("/api/projects/{project_id}/tasks/{task_id}/related/{other_id}", status_code=204)
    def link_tasks(project_id: main.TaskId, task_id: main.TaskId, other_id: main.TaskId, user: main.User):
        with main.connect() as db:
            main.require_task_editor(db, project_id, user)
            main.get_task(db, project_id, task_id)
            main.get_task(db, project_id, other_id)
            if task_id == other_id:
                raise HTTPException(422, "Select a different task.")
            first, second = sorted((task_id, other_id))
            db.execute("INSERT INTO task_relations VALUES (%s,%s,%s) ON CONFLICT DO NOTHING", (project_id, first, second))


    @router.delete("/api/projects/{project_id}/tasks/{task_id}/related/{other_id}", status_code=204)
    def unlink_tasks(project_id: main.TaskId, task_id: main.TaskId, other_id: main.TaskId, user: main.User):
        with main.connect() as db:
            main.require_task_editor(db, project_id, user)
            main.get_task(db, project_id, task_id)
            main.get_task(db, project_id, other_id)
            first, second = sorted((task_id, other_id))
            db.execute("DELETE FROM task_relations WHERE project_id=%s AND first_id=%s AND second_id=%s",
                       (project_id, first, second))


    @router.put("/api/projects/{project_id}/tasks/{task_id}/kind")
    def set_task_kind(project_id: main.TaskId, task_id: main.TaskId, data: main.TaskKindChange, user: main.User):
        with main.connect() as db:
            main.require_manager(db, project_id, user)
            task = main.get_task(db, project_id, task_id)
            if (task["task_kind"], task["kind_version"]) != (data.base_kind, data.base_version):
                raise HTTPException(409, "Someone else changed this task first.")
            if task["task_kind"] != data.task_kind:
                if task["status"] != "todo" or task["assignee_id"] or task["recurring_rule_id"] is not None:
                    raise HTTPException(409, "Only unassigned, non-recurring tasks can become groups.")
                db.execute("""UPDATE tasks SET task_kind=%s, priority='normal', planned_start=NULL, due_date=NULL,
                              started_at=NULL, ended_at=NULL, manual_progress=0 WHERE id=%s""",
                           (data.task_kind, task_id))
                main.refresh_due_dates(db, project_id)
            return db.execute("SELECT task_kind,kind_version FROM tasks WHERE id=%s", (task_id,)).fetchone()


    @router.put("/api/projects/{project_id}/tasks/{task_id}/schedule")
    def schedule_task(project_id: main.TaskId, task_id: main.TaskId, data: main.ScheduleUpdate, user: main.User):
        with main.connect() as db:
            main.require_task_editor(db, project_id, user)
            task = main.get_task(db, project_id, task_id)
            if task["task_kind"] == "group":
                raise HTTPException(409, "Groups cannot have a schedule or priority.")
            current = db.execute("SELECT planned_start, due_date FROM tasks WHERE id=%s FOR UPDATE", (task_id,)).fetchone()
            has_children = main.has_children(db, project_id, task_id)
            if getattr(data, "has_base", False) and (current["planned_start"] != data.base_planned_start or
                                  (not has_children and current["due_date"] != data.base_due_date)):
                raise HTTPException(409, "Someone else changed this task first.")
            # Merge under the row lock. An omitted date is different from explicit JSON null.
            start = data.planned_start if "planned_start" in data.model_fields_set else current["planned_start"]
            due = data.due_date if "due_date" in data.model_fields_set and not has_children else current["due_date"]
            if not has_children and start and due and start > due:
                raise HTTPException(422, "The due date must be on or after the planned start date.")
            if (start, due) == (current["planned_start"], current["due_date"]):
                return current
            if has_children:
                return db.execute(
                    "UPDATE tasks SET planned_start = %s WHERE id = %s RETURNING planned_start, due_date",
                    (start, task_id),
                ).fetchone()
            result = db.execute(
                "UPDATE tasks SET planned_start = %s, due_date = %s WHERE id = %s RETURNING planned_start, due_date",
                (start, due, task_id),
            ).fetchone()
            main.refresh_due_dates(db, project_id)
            return result


    def change_task_in(db, project_id, task_id, action, user):
        """Apply a status action to one task inside the caller's transaction."""
        task = main.get_task(db, project_id, task_id)
        if task["task_kind"] == "group" or main.has_children(db, project_id, task_id):
            raise HTTPException(409, "Only leaf task status can be changed.")

        status, owner = task["status"], task["assignee_id"]
        if action == "claim":
            if status == "todo":
                status, owner = "doing", user["id"]
            elif status != "doing" or owner != user["id"]:
                raise HTTPException(409, "This task is already assigned or completed.")
        elif action == "complete":
            if owner != user["id"] or status not in ("doing", "done"):
                raise HTTPException(409, "You can only complete tasks you claimed.")
            status = "done"
        elif action == "reject":
            if status == "todo" or (status == "doing" and owner == user["id"]):
                status, owner = "rejected", None
            elif status != "rejected":
                raise HTTPException(409, "You can only reject unassigned tasks or tasks you are working on.")
        elif action == "reopen":
            if status not in ("done", "rejected", "todo"):
                raise HTTPException(409, "This task is already in progress.")
            status, owner = "todo", None
        elif status == "doing" and owner == user["id"]:
            status, owner = "todo", None
        elif status != "todo":
            raise HTTPException(409, "You can only release tasks you are working on.")

        if status == task["status"]:
            return task
        main.notifications.notify(db, main.notifications.task_people(db, task_id)["created_by"], "status_changed", actor_id=user["id"], project_id=project_id,
                             task_id=task_id, title=main.notifications.task_people(db, task_id)["title"], body=status)
        return db.execute(
            """UPDATE tasks SET started_at = CASE WHEN %s = 'doing' THEN now()
                WHEN %s = 'todo' THEN NULL ELSE started_at END,
            ended_at = CASE WHEN %s IN ('done', 'rejected') THEN now() ELSE NULL END,
            manual_progress = CASE WHEN %s='done' THEN 100 ELSE 0 END, status = %s, assignee_id = %s WHERE id = %s RETURNING id, status, assignee_id""",
            (status, status, status, status, status, owner, task_id),
        ).fetchone()


    @router.patch("/api/projects/{project_id}/tasks/{task_id}")
    def change_task(project_id: main.TaskId, task_id: main.TaskId, data: main.TaskAction, user: main.User):
        with main.connect() as db:
            main.require_task_editor(db, project_id, user)
            return change_task_in(db, project_id, task_id, data.action, user)


    @router.get("/api/projects/{project_id}/tasks/{task_id}/discussion")
    def task_discussion(project_id: main.TaskId, task_id: main.TaskId, user: main.User):
        with main.connect() as db:
            main.get_project(db, project_id, user)
            main.get_task(db, project_id, task_id)
            comments = db.execute(
                """SELECT c.id, c.author_id, u.name AS author_name, c.body, c.created_at
                FROM task_comments c JOIN users u ON u.id = c.author_id
                WHERE c.task_id = %s ORDER BY c.id""",
                (task_id,),
            ).fetchall()
            attachments = db.execute(
                """SELECT a.id, a.uploaded_by, a.filename, a.size_bytes, a.created_at, u.name AS uploader_name,
                (substring(COALESCE(a.content, a.head) from 1 for 8) = decode('89504e470d0a1a0a', 'hex')
                 OR substring(COALESCE(a.content, a.head) from 1 for 3) = decode('ffd8ff', 'hex')
                 OR substring(COALESCE(a.content, a.head) from 1 for 6) IN (decode('474946383761', 'hex'), decode('474946383961', 'hex'))
                 OR (substring(COALESCE(a.content, a.head) from 1 for 4) = decode('52494646', 'hex') AND substring(COALESCE(a.content, a.head) from 9 for 4) = decode('57454250', 'hex'))) AS preview_candidate, a.xmin::text AS preview_revision
                FROM task_attachments a JOIN users u ON u.id = a.uploaded_by
                WHERE a.task_id = %s ORDER BY a.id""",
                (task_id,),
            ).fetchall()
        return {"comments": comments, "attachments": attachments}


    @router.post("/api/projects/{project_id}/tasks/{task_id}/comments", status_code=201)
    def add_comment(project_id: main.TaskId, task_id: main.TaskId, comment: main.CommentInput, user: main.User):
        with main.connect() as db:
            main.require_participant(db, project_id, user)
            main.get_task(db, project_id, task_id)
            body, mentioned = main.notifications.resolve_mentions(db, project_id, task_id, comment.body)
            if len(body) > 2000:
                raise HTTPException(422, "The comment is too long.")
            created = db.execute(
                """INSERT INTO task_comments (task_id, author_id, body)
                VALUES (%s, %s, %s) RETURNING id""",
                (task_id, user["id"], body),
            ).fetchone()
            people = main.notifications.task_people(db, task_id)
            for target in mentioned:
                main.notifications.notify(db, target, "mention", actor_id=user["id"], project_id=project_id, task_id=task_id,
                                          title=people["title"], body=main.notifications.plain_text(body))
            for target in {people["created_by"], people["assignee_id"]} - set(mentioned):
                main.notifications.notify(db, target, "comment", actor_id=user["id"], project_id=project_id, task_id=task_id,
                                     title=people["title"], body=main.notifications.plain_text(body))
            return created


    @router.put("/api/projects/{project_id}/tasks/{task_id}/comments/{comment_id}", status_code=204)
    def edit_comment(project_id: main.TaskId, task_id: main.TaskId, comment_id: main.TaskId, data: main.CommentInput, user: main.User):
        with main.connect() as db:
            main.require_participant(db, project_id, user)
            main.get_task(db, project_id, task_id)
            previous = db.execute("SELECT body FROM task_comments WHERE id=%s AND task_id=%s AND author_id=%s FOR UPDATE",
                                  (comment_id, task_id, user["id"])).fetchone()
            if previous is None:
                raise HTTPException(404, "Editable comment not found.")
            body, mentioned = main.notifications.resolve_mentions(db, project_id, task_id, data.body)
            if len(body) > 2000:
                raise HTTPException(422, "The comment is too long.")
            db.execute("UPDATE task_comments SET body=%s WHERE id=%s", (body, comment_id))
            already = {int(m.group(2)) for m in main.notifications.MENTION.finditer(previous["body"])}
            title = main.notifications.task_people(db, task_id)["title"]
            for target in set(mentioned) - already:
                main.notifications.notify(db, target, "mention", actor_id=user["id"], project_id=project_id, task_id=task_id,
                                          title=title, body=main.notifications.plain_text(body))

    @router.get("/api/projects/{project_id}/tasks/{task_id}/mentionable")
    def task_mentionable(project_id: main.TaskId, task_id: main.TaskId, user: main.User,
                         q: Annotated[str, Query(max_length=60)] = ""):
        with main.connect() as db:
            main.require_participant(db, project_id, user)
            main.get_task(db, project_id, task_id)
            return main.notifications.mentionable(db, project_id, task_id, q.strip())

    main.__dict__.update({name: value for name, value in locals().items() if name in EXPORTS})
    return router
