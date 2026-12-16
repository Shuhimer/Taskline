"""Apply saved assistant proposals through the authenticated application routes."""
import re

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

try:
    from .agent_executions import dispatch
    from .tool_calls import resolve_call
except ImportError:
    from agent_executions import dispatch
    from tool_calls import resolve_call


CLIENT_OR_CREDENTIAL_ACTIONS = {
    "add_attachment", "replace_attachment", "download_attachment", "preview_attachment",
    "create_task_with_attachments", "issue_reset", "totp_reset", "issue_token", "revoke_token", "logout",
}


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    index: int = Field(ge=0, strict=True)


def resolve_proposal(catalog, proposal, project_id):
    name = proposal.get("name")
    if not isinstance(name, str) or name in CLIENT_OR_CREDENTIAL_ACTIONS:
        raise ValueError("Unsupported proposal.")
    entry = catalog[name]
    tool, method, template = entry
    if method not in ("POST", "PUT", "PATCH", "DELETE") or method != proposal.get("method"):
        raise ValueError("Unsupported proposal method.")
    pattern = re.sub(r"\\\{(\w+)\\\}", r"(?P<\1>[1-9][0-9]*)", re.escape(template))
    match = re.fullmatch(pattern, proposal["path"])
    if not match:
        raise ValueError("Invalid proposal path.")
    path_arguments = {key: int(value) for key, value in match.groupdict().items()}
    if project_id is not None and path_arguments.get("project_id") != project_id:
        raise ValueError("Proposal is outside the conversation project.")
    query = proposal.get("query", {})
    if not isinstance(query, dict) or query.keys() & (path_arguments.keys() | {"body"}):
        raise ValueError("Invalid proposal query.")
    body = proposal.get("body")
    if name == "schedule_task" and (
        not isinstance(body, dict) or body.get("has_base") is not True
        or not {"base_planned_start", "base_due_date"} <= body.keys()
    ):
        raise ValueError("The saved schedule lacks current-date safeguards.")
    arguments = {**query, **path_arguments}
    if "body" in tool["function"]["parameters"]["properties"] or body is not None:
        arguments["body"] = body
    path, params, body, _ = resolve_call(entry, arguments)
    return method, path, params, body


def router_for(main, authorized_entry):
    router = APIRouter()

    @router.post("/api/agent/history/{entry_id}/apply")
    async def apply_agent_proposal(request: Request, entry_id: main.TaskId, data: Approval, user: main.User):
        with main.connect() as db:
            row = authorized_entry(db, entry_id, user)
            proposal = next(
                (item for position, item in enumerate(row["proposals"])
                 if item.get("history_index", position) == data.index),
                None,
            )
            if proposal is None:
                raise HTTPException(404, "Proposal not found.")
            if data.index in row["applied"]:
                return {"applied": True}
            document_mode = main.document_ai.document_ai_enabled(db, row["project_id"])
            catalog = main.agent.catalog(request.app, user, row["project_id"], row["role"], document_mode=document_mode)
            try:
                method, path, params, body = resolve_proposal(catalog, proposal, row["project_id"])
            except (KeyError, TypeError, ValueError, OverflowError):
                raise HTTPException(422, "This saved proposal cannot be applied. Ask the assistant for a new proposal.") from None
            reserved = db.execute("""INSERT INTO agent_approvals(entry_id, proposal_index, status)
                VALUES (%s,%s,'pending') ON CONFLICT DO NOTHING RETURNING status""",
                (entry_id, data.index)).fetchone()
            if not reserved:
                existing = db.execute("""SELECT status FROM agent_approvals
                    WHERE entry_id=%s AND proposal_index=%s""", (entry_id, data.index)).fetchone()
                if existing and existing["status"] == "done":
                    return {"applied": True}
                raise HTTPException(409, "This proposal was already attempted. Check the current state before requesting another change.")

        credentials = {key: request.headers[key] for key in ("cookie", "authorization", "accept-language") if key in request.headers}
        try:
            transport = httpx.ASGITransport(app=request.app, raise_app_exceptions=False)
            async with httpx.AsyncClient(transport=transport, base_url="http://taskline", headers=credentials) as local:
                response = await dispatch(request, local, user, "agent", proposal["name"], method, path, params=params, json=body)
        except httpx.HTTPError:
            raise HTTPException(502, "The proposal outcome could not be confirmed.") from None

        if not response.is_success:
            # Keep the reservation even when a route returns an error after writing.
            # A new proposal can use the current state and a new approval key.
            detail = "The proposal outcome could not be confirmed."
            if response.is_client_error:
                try:
                    detail = response.json().get("detail") or detail
                except (AttributeError, ValueError):
                    pass
            raise HTTPException(response.status_code if response.is_client_error else 502, detail)

        with main.connect() as db:
            db.execute("""UPDATE agent_history SET applied = CASE WHEN applied @> to_jsonb(%s::int)
                THEN applied ELSE applied || to_jsonb(%s::int) END WHERE id=%s""",
                (data.index, data.index, entry_id))
            db.execute("""UPDATE agent_approvals SET status='done'
                WHERE entry_id=%s AND proposal_index=%s""", (entry_id, data.index))
        receipt = {"applied": True}
        if proposal["name"] in {"create_task_from_document", "create_markdown_document",
                                "create_document_version_markdown", "create_wiki_draft", "update_wiki_draft"}:
            # Only the destination and version are needed for navigation and follow-up edits.
            output = response.json()
            receipt.update({key: output[key] for key in ("id", "revision", "edit_version") if key in output})
        return receipt

    return router
