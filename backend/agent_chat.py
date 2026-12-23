"""AI agent conversation history and stored chat turns."""
from fastapi import HTTPException
from fastapi import Request
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel
from pydantic import Field
from typing import Literal
import asyncio
import hashlib
import json
import logging
import time
from fastapi import APIRouter

try:
    from . import agent_approval
except ImportError:
    import agent_approval

EXPORTS = ['AGENT_HEARTBEAT_SECONDS', 'AGENT_MAX_CONCURRENT', 'AGENT_MAX_PER_MINUTE', 'AGENT_PENDING_SECONDS', 'AgentApplied', 'AgentHistoryEntry', 'add_agent_history', 'agent_chat', 'agent_history_payload', 'agent_plain_text', 'agent_stored_result', 'get_agent_history', 'mark_agent_applied', 'reset_agent_history', 'run_stored_chat']


def router_for(main):
    router = APIRouter()
    class AgentHistoryEntry(BaseModel):
        model_config = {"extra": "forbid"}
        role: Literal["user", "assistant"]
        content: str = Field(min_length=1, max_length=30000)
        sources: list[main.EvidenceSource] = Field(default_factory=list, max_length=30)


    AGENT_PENDING_SECONDS = 120  # a pending reply is failed once its worker has not reported for this long
    AGENT_HEARTBEAT_SECONDS = 20
    AGENT_MAX_CONCURRENT = 2
    AGENT_MAX_PER_MINUTE = 10


    # Viewers and developers can read the same tasks. Write access is checked separately.
    read_level = {"requester": 1, "viewer": 2, "developer": 2, "admin": 3}

    hierarchy_tools = {"project_rollup", "project_hierarchy", "parent_projects", "child_projects", "inherited_permissions"}

    def access_snapshot(db, user, project_id):
        if project_id is not None:
            project = main.get_project(db, project_id, user)
            role = project["role"]
            snapshot = {"projects": {str(project_id): 1 if project.get("requester_scope") else read_level[role]}}
            # Aggregate answers can disclose other projects even if the root role never changes.
            if role != "requester" and not project.get("archived") and db.execute(
                "SELECT 1 FROM project_relations WHERE parent_project_id=%s OR child_project_id=%s LIMIT 1",
                (project_id, project_id),
            ).fetchone():
                snapshot["related"] = sorted([up, item["id"], item["direct_admin"]] for up in (True, False)
                    for item in main.project_relations.related(db, project_id, user["id"], up=up))
            return role, snapshot
        # Home can combine any accessible projects in a single answer.
        rows = db.execute("""SELECT id,taskline_project_read_role(id,%s) AS role FROM projects""",
                          (user["id"],)).fetchall()
        admin = db.execute("SELECT is_admin FROM users WHERE id=%s", (user["id"],)).fetchone()
        return None, {"admin": bool(admin and admin["is_admin"]),
                      "projects": {str(r["id"]): read_level[r["role"]] for r in rows if r["role"]}}

    def can_replay(row, current):
        payload = row.get("payload") or {}
        if any(item.get("name") in ("issue_reset", "totp_reset")
               for field in ("tools", "proposals", "receipts") for item in payload.get(field) or []):
            return False
        saved = payload.get("access")
        if saved is None:
            # Pre-upgrade entries cannot establish a safe Home or requester scope.
            if "admin" in current:
                return not row.get("content") and not payload
            return min(current["projects"].values()) >= read_level["viewer"]
        if "related" in saved and saved["related"] != current.get("related", []):
            return False
        if saved.get("admin") and not current.get("admin"):
            return False
        return all(current["projects"].get(pid, 0) >= level for pid, level in saved["projects"].items())

    def source_ids(sources):
        # Older stored results include display metadata. Always resolve it afresh.
        return [{k: v for k, v in item.items() if k not in ("title", "page", "superseded")}
                if isinstance(item, dict) else item for item in sources]


    def agent_history_payload(row, role):
        payload = row.get("payload") or {}
        proposals = []
        for index, item in enumerate(payload.get("proposals") or []):
            name = item.get("name")
            if not main.agent.role_allows_action(role, name, item.get("method", "")):
                continue
            if role == "requester" and name in ("create_task", "import_tasks"):
                body = item.get("body") or {}
                tasks = body.get("tasks", []) if name == "import_tasks" else [body]
                if body.get("parent_id") or any(task.get("task_kind") == "group" for task in tasks):
                    continue
            # Applied markers refer to the original, unfiltered array.
            proposals.append(item if index == len(proposals) else {**item, "history_index": index})
        return {"proposals": proposals, "question": payload.get("question"), "tools": payload.get("tools") or [],
                "screen_action": payload.get("screen_action"),
                "receipts": payload.get("receipts") or [], "error": payload.get("error")}


    @router.get("/api/agent/history")
    def get_agent_history(user: main.User, project_id: main.TaskId | None = None):
        with main.connect() as db:
            role, access = access_snapshot(db, user, project_id)
            rows = db.execute("""SELECT id,role,content,created_at,sources,status,payload,applied,request_key,
                  (status='pending' AND coalesce(heartbeat_at,created_at) < now() - make_interval(secs => %s)) AS timed_out
                FROM agent_history
                WHERE user_id=%s AND project_id IS NOT DISTINCT FROM %s
                  AND created_at >= now() - interval '30 days'
                ORDER BY created_at,id""", (AGENT_PENDING_SECONDS, user["id"], project_id)).fetchall()
            visible = []
            for row in rows:
                if not can_replay(row, access):
                    continue
                verified = main.valid_sources(db, user["id"], project_id, source_ids(row["sources"]))
                if verified is not None:
                    row["sources"] = verified
                    if row.pop("timed_out"):
                        row["status"] = "failed"
                    row.update(agent_history_payload(row, role))
                    row.pop("payload", None)
                    visible.append(row)
            return visible


    @router.post("/api/agent/history", status_code=204)
    def add_agent_history(data: AgentHistoryEntry, user: main.User, project_id: main.TaskId | None = None):
        with main.connect() as db:
            _, access = access_snapshot(db, user, project_id)
            sources = [source.model_dump() for source in data.sources]
            if sources and (data.role != "assistant" or main.valid_sources(db, user["id"], project_id, sources) is None):
                raise HTTPException(422, "Document sources are unavailable.")
            if sources:
                # Explicitly saved citations follow live document/wiki visibility.
                # Generated turns can mix task and document data and retain both checks.
                access = {"projects": {str(project_id): read_level["requester"]}}
                db.execute("UPDATE users SET used_document_evidence=true WHERE id=%s AND NOT used_document_evidence", (user["id"],))
            db.execute("INSERT INTO agent_history(user_id,project_id,role,content,sources,payload) VALUES(%s,%s,%s,%s,%s::jsonb,%s::jsonb)",
                       (user["id"], project_id, data.role, data.content, json.dumps(sources), json.dumps({"access": access})))


    @router.delete("/api/agent/history", status_code=204)
    def reset_agent_history(user: main.User, project_id: main.TaskId | None = None):
        """Start a fresh conversation: drop this user's stored turns for one scope (a project or the global chat)."""
        with main.connect() as db:
            if project_id is not None:
                main.get_project(db, project_id, user)
            busy = db.execute("""SELECT 1 FROM agent_history WHERE user_id=%s AND project_id IS NOT DISTINCT FROM %s
                AND status='pending' AND coalesce(heartbeat_at,created_at) >= now() - make_interval(secs => %s) LIMIT 1""",
                (user["id"], project_id, AGENT_PENDING_SECONDS)).fetchone()
            if busy:
                raise HTTPException(409, "Wait for the current answer to finish before starting a new conversation.")
            db.execute("DELETE FROM agent_history WHERE user_id=%s AND project_id IS NOT DISTINCT FROM %s", (user["id"], project_id))


    def authorized_entry(db, entry_id, user):
        row = db.execute("""SELECT id,project_id,content,payload,sources,applied FROM agent_history
            WHERE id=%s AND user_id=%s AND role='assistant' AND status='done'
              AND created_at >= now() - interval '30 days'""", (entry_id, user["id"])).fetchone()
        if not row:
            raise HTTPException(404, "Conversation entry not found.")
        role, access = access_snapshot(db, user, row["project_id"])
        if not can_replay(row, access) or main.valid_sources(
                db, user["id"], row["project_id"], source_ids(row["sources"])) is None:
            raise HTTPException(404, "Conversation entry not found.")
        return {**row, "role": role, **agent_history_payload(row, role)}

    router.include_router(agent_approval.router_for(main, authorized_entry))

    @router.post("/api/agent/history/{entry_id}/dismiss", status_code=204)
    def dismiss_question(entry_id: main.TaskId, user: main.User):
        with main.connect() as db:
            authorized_entry(db, entry_id, user)
            db.execute("""UPDATE agent_history
                SET payload = (payload - 'question' - 'screen') || '{"dismissed":true}'::jsonb
                WHERE id=%s AND user_id=%s AND jsonb_typeof(payload->'question')='object'""",
                (entry_id, user["id"]))

    class AgentApplied(BaseModel):
        index: int = Field(ge=0, lt=50)


    @router.post("/api/agent/history/{entry_id}/applied", status_code=204)
    def mark_agent_applied(entry_id: main.TaskId, data: AgentApplied, user: main.User):
        with main.connect() as db:
            authorized_entry(db, entry_id, user)
            row = db.execute("""UPDATE agent_history SET applied = CASE WHEN applied @> to_jsonb(%s::int) THEN applied
                ELSE applied || to_jsonb(%s::int) END WHERE id=%s AND user_id=%s AND role='assistant' RETURNING id""",
                (data.index, data.index, entry_id, user["id"])).fetchone()
            if not row:
                raise HTTPException(404, "Conversation entry not found.")


    def screen_snapshot(screen):
        return screen.model_dump(mode="json", exclude_none=True) if screen else None


    @router.post("/api/agent/chat")
    async def agent_chat(request: Request, data: main.agent.Chat, user: main.User):
        # Client history cannot establish completion, access or approval outcomes.
        with main.connect() as db:
            role, access = access_snapshot(db, user, data.project_id)
            rows = db.execute("""SELECT h.id,role,content,sources,payload,request_key,
                    ARRAY(SELECT proposal_index FROM agent_approvals
                          WHERE entry_id=h.id AND status='done') AS approved
                FROM agent_history h
                WHERE user_id=%s AND project_id IS NOT DISTINCT FROM %s AND status='done'
                  AND created_at >= now() - interval '30 days'
                ORDER BY created_at DESC,id DESC LIMIT 25""", (user['id'], data.project_id)).fetchall()
            visible = []
            for row in rows:
                if not can_replay(row, access):
                    continue
                row['sources'] = source_ids(row['sources'])
                if main.valid_sources(db, user['id'], data.project_id, row['sources']) is not None:
                    visible.append(row)

        # Keyed prompts are marked done even if their answer failed, is pending,
        # or has lost access. Keep both halves together through the history limit.
        prompts = {r['request_key']: r for r in visible if r['role'] == 'user' and r['request_key']}
        history = []
        question = None
        related_history = False
        for row in visible:
            key = row['request_key']
            if key and (row['role'] == 'user' or key not in prompts):
                continue
            if len(history) + (2 if key else 1) > 12:
                break
            payload = row['payload'] or {}
            if payload.get('dismissed'):
                continue
            if key and payload.get('question') and not history:
                # Clients predating answer_to replied implicitly. New clients send
                # null for a new request or the exact history ID for an answer.
                if 'answer_to' in data.model_fields_set and data.answer_to != row['id']:
                    continue
                question = payload
            related_history |= "related" in (payload.get("access") or {})
            content = row['content']
            if row['role'] == 'assistant':
                content = agent_plain_text({'message': content, **agent_history_payload(row, role),
                                            'approved': row['approved']})
            history.append(main.agent.Turn(role=row['role'], content=content[:6000], sources=row['sources']))
            if key:
                history.append(main.agent.Turn(role='user', content=prompts[key]['content'][:6000]))
        if history and history[0].role == 'user' and history[0].content == data.message:
            history.pop(0)

        chat = data.model_copy(update={'history': history[::-1]})
        if question:
            # Revalidate as ordinary untrusted screen input. run_chat still checks
            # project membership and resolves resources through authorized tools.
            saved = question.get('screen')
            chat.screen = main.agent.Screen.model_validate(saved) if saved is not None else None
            if 'screen' not in question or saved != screen_snapshot(data.screen):
                chat.apply_changes = False
                notice = ("[Screen changed or unavailable. The supplied screen belongs to "
                          "the original request. Confirm the target before changes.]\n")
                chat.history[-1].content = (notice + chat.history[-1].content)[:6000]
        return await run_stored_chat(request, chat, user, original=data, initial_access=access, answering=bool(question), related_history=related_history)


    def agent_plain_text(result):
        approved = result.get("approved") or []
        proposals = ", ".join(
            str(item.get("name")) + (" (applied)" if item.get("history_index", i) in approved else "")
            for i, item in enumerate(result.get("proposals") or []))
        receipts = "\n".join(f"{item.get('name')} · {item.get('status')} {item.get('path')}" for item in result.get("receipts") or [])
        options = " / ".join((result.get("question") or {}).get("options") or [])
        return "\n".join(part for part in [result.get("message"), options, proposals and "Proposed actions: " + proposals, receipts] if part)[:30000]


    def agent_stored_result(assistant, role=None):
        payload = agent_history_payload(assistant, role)
        return {"message": assistant["content"], "status": assistant["status"], "history_id": assistant["id"],
                "sources": assistant["sources"], "applied": assistant["applied"], **payload}


    async def run_stored_chat(request: Request, data: main.agent.Chat, user, *, original=None, initial_access=None, answering=False, related_history=False):
        """Keyed requests persist both turns. Stateless requests share the same limits."""
        key = data.request_key
        # Hash the client input, never the changing server-side conversation.
        fingerprint = hashlib.sha256((original or data).model_dump_json().encode()).hexdigest()

        def begin():
            with main.connect() as db:
                role, access = access_snapshot(db, user, data.project_id)
                if initial_access is not None and access != initial_access:
                    raise HTTPException(409, "Project access changed. Please ask again.")
                # Serialize admission only, never hold this lock during a model call.
                db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"agent:{user['id']}",))
                entry_id = None
                if key:
                    fresh = db.execute("""INSERT INTO agent_history(user_id,project_id,role,content,request_key,status,payload)
                        VALUES(%s,%s,'user',%s,%s,'done',%s::jsonb) ON CONFLICT DO NOTHING RETURNING id""",
                        (user["id"], data.project_id, data.message, key, json.dumps({"fingerprint": fingerprint, "access": {k:v for k,v in access.items() if k != "related"}}))).fetchone()
                    if not fresh:
                        row = db.execute("""SELECT a.id,a.content,a.sources,a.status,a.payload,a.applied,
                                (a.status='pending' AND coalesce(a.heartbeat_at,a.created_at) < now() - make_interval(secs => %s)) AS timed_out
                            FROM agent_history a JOIN agent_history u USING(user_id,request_key)
                            WHERE a.user_id=%s AND a.request_key=%s AND a.role='assistant' AND u.role='user'
                              AND a.project_id IS NOT DISTINCT FROM %s AND u.project_id IS NOT DISTINCT FROM a.project_id
                              AND u.payload->>'fingerprint'=%s AND u.created_at >= now() - interval '30 days'""",
                            (AGENT_PENDING_SECONDS, user["id"], key, data.project_id, fingerprint)).fetchone()
                        if not row or not can_replay(row, access):
                            raise HTTPException(409, "This request key was already used.")
                        row["sources"] = main.valid_sources(db, user["id"], data.project_id, source_ids(row["sources"]))
                        if row["sources"] is None:
                            raise HTTPException(409, "Document sources are unavailable.")
                        if row["timed_out"]:
                            row["status"] = "failed"
                        return None, None, agent_stored_result(row, role), access
                    entry_id = db.execute("""INSERT INTO agent_history(user_id,project_id,role,content,request_key,status,heartbeat_at,payload)
                        VALUES(%s,%s,'assistant','',%s,'pending',now(),%s::jsonb) RETURNING id""",
                        (user["id"], data.project_id, key, json.dumps({'access': access}))).fetchone()["id"]
                if data.answer_to is not None:
                    # Check after idempotent replay so a lost response can be retried.
                    latest = db.execute("""SELECT id,jsonb_typeof(payload->'question')='object' AS active
                        FROM agent_history WHERE user_id=%s AND project_id IS NOT DISTINCT FROM %s
                        AND role='assistant' AND status='done' AND created_at >= now()-interval '30 days'
                        ORDER BY created_at DESC,id DESC LIMIT 1 FOR UPDATE""", (user["id"], data.project_id)).fetchone()
                    if not answering or not latest or latest["id"] != data.answer_to or not latest["active"]:
                        raise HTTPException(409, "This question is no longer active. Refresh the conversation.")
                busy = db.execute("""SELECT count(*) FILTER (WHERE heartbeat_at > now() - make_interval(secs => %s)) AS running,
                        count(*) FILTER (WHERE created_at > now() - interval '1 minute') AS recent
                    FROM agent_requests WHERE user_id=%s""", (AGENT_PENDING_SECONDS, user["id"])).fetchone()
                if busy["running"] >= AGENT_MAX_CONCURRENT or busy["recent"] >= AGENT_MAX_PER_MINUTE:
                    raise HTTPException(429, "Too many assistant requests. Wait for the current answers and try again.")
                lease = db.execute("INSERT INTO agent_requests(user_id) VALUES(%s) RETURNING id", (user["id"],)).fetchone()
                return lease["id"], entry_id, None, access

        lease_id, entry_id, existing, access = await asyncio.to_thread(begin)
        if existing:
            return existing

        def finish(status, content, payload, sources):
            with main.connect() as db:
                db.execute("UPDATE agent_requests SET heartbeat_at=NULL WHERE id=%s", (lease_id,))
                if entry_id:
                    db.execute("UPDATE agent_history SET status=%s,content=%s,payload=%s::jsonb,sources=%s::jsonb WHERE id=%s",
                               (status, content, json.dumps(jsonable_encoder({**payload, "access": access})), json.dumps(source_ids(jsonable_encoder(sources))), entry_id))

        def check_current_access():
            with main.connect() as db:
                _, current = access_snapshot(db, user, data.project_id)
                return can_replay({"payload": {"access": access}}, current)

        def beat():
            with main.connect() as db:
                db.execute("UPDATE agent_requests SET heartbeat_at=now() WHERE id=%s AND heartbeat_at IS NOT NULL", (lease_id,))
                if entry_id:
                    db.execute("UPDATE agent_history SET heartbeat_at=now() WHERE id=%s AND status='pending'", (entry_id,))

        async def keep_alive():
            while True:
                await asyncio.sleep(AGENT_HEARTBEAT_SECONDS)
                try:
                    await asyncio.to_thread(beat)
                except Exception:
                    logging.getLogger(__name__).exception("Assistant heartbeat failed")

        async def work():
            heartbeat = asyncio.ensure_future(keep_alive())
            try:
                return await work_inner()
            finally:
                heartbeat.cancel()

        async def work_inner():
            started = time.monotonic()
            try:
                result = await main.agent.run_chat(request, data, user)
            except HTTPException as failure:
                await asyncio.to_thread(finish, "failed", "", {"error": str(failure.detail)}, [])
                raise
            except Exception:
                logging.getLogger(__name__).exception("Assistant request failed")
                await asyncio.to_thread(finish, "failed", "", {"error": "The assistant request failed."}, [])
                raise
            if original and screen_snapshot(data.screen) != screen_snapshot(original.screen):
                result.pop("screen_action", None)
            payload = {k: result.get(k) for k in ("proposals", "question", "tools", "receipts", "screen_action")}
            if data.project_id is not None:
                if related_history or any(t.get("name") in hierarchy_tools for t in payload["tools"] or []):
                    access.setdefault("related", [])
                else:
                    access.pop("related", None)
            if payload["question"]:
                payload["screen"] = screen_snapshot(data.screen)
            await asyncio.to_thread(finish, "done", result.get("message") or "", payload, result.get("sources") or [])
            if not await asyncio.to_thread(check_current_access):
                lang = main.agent.language(request.headers.get("accept-language"))
                return {"message": {
                    "en": "The requested information is no longer available. Please ask again.",
                    "ko": "접근 권한이 변경되어 답변을 표시할 수 없습니다. 다시 질문해 주세요.",
                    "ja": "アクセス権が変更されたため回答を表示できません。再度質問してください。",
                }[lang], "proposals": [], "receipts": [], "tools": [], "question": None}
            if not entry_id:
                return result
            if time.monotonic() - started > 20:
                def tell():
                    with main.connect() as db:
                        main.notifications.notify(db, user["id"], "agent_reply", project_id=data.project_id, title="Taskline", body="")
                await asyncio.to_thread(tell)
            return {**result, "history_id": entry_id, "status": "done"}

        # The model call runs as its own task: a dropped connection must not cancel it or lose the stored answer.
        task = asyncio.ensure_future(work())
        task.add_done_callback(lambda finished: finished.cancelled() or finished.exception())
        return await asyncio.shield(task)

    main.__dict__.update({name: value for name, value in locals().items() if name in EXPORTS})
    return router
