"""Per-project consent for assistant retrieval and overview suggestions."""
import json
import os
import time
from typing import Literal

import httpx

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, StrictBool, model_validator

if __package__:
    from . import document_storage
else:
    import document_storage


class DocumentMCPSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool


def global_mcp_enabled(db):
    row = db.execute("SELECT document_mcp_enabled FROM service_settings WHERE singleton").fetchone()
    return bool(row and row["document_mcp_enabled"])


def mcp_enabled(db, project_id):
    if not document_storage.enabled():
        return False
    if project_id is None:
        return global_mcp_enabled(db)
    if type(project_id) is not int or not 0 < project_id < 2**63:
        return False
    return bool(db.execute("""SELECT 1 FROM projects p CROSS JOIN service_settings s
        WHERE p.id=%s AND p.documents_enabled AND p.document_mcp_enabled AND s.document_mcp_enabled""",
        (project_id,)).fetchone())


def check_model(mode="connection"):
    """Send a fixed probe without user data. Never execute a returned tool call."""
    model = os.getenv("OPENAI_MODEL", "").strip()
    if not model:
        return {"ok": False, "latency_ms": 0, "reason": "unconfigured"}
    url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/") + "/chat/completions"
    key = os.getenv("OPENAI_API_KEY", "")
    payload = {"model": model, "messages": [{"role": "user", "content": "Reply only with OK."}]}
    if mode == "tools":
        payload["messages"][0]["content"] = "Call the taskline_probe function with value ready."
        # Use the same automatic tool-selection request shape as the assistant.
        payload["tools"] = [{"type": "function", "function": {
            "name": "taskline_probe", "description": "Report readiness without performing any operation.",
            "parameters": {"type": "object", "properties": {"value": {"type": "string", "enum": ["ready"]}},
                           "required": ["value"], "additionalProperties": False},
        }}]
    started = time.monotonic()
    reason = None
    try:
        response = httpx.post(url, timeout=10, follow_redirects=False,
                              headers={"Authorization": f"Bearer {key}"} if key else {}, json=payload)
        response.raise_for_status()
        message = response.json()["choices"][0]["message"]
        if not isinstance(message, dict):
            reason = "invalid_response"
        elif mode == "tools":
            calls = message.get("tool_calls")
            if not calls:
                reason = "tool_call_missing"
            else:
                call, = calls
                function = call["function"]
                if (call["type"] != "function" or not isinstance(call.get("id"), str)
                        or not call["id"] or function["name"] != "taskline_probe"
                        or json.loads(function["arguments"]) != {"value": "ready"}):
                    reason = "invalid_response"
        elif not isinstance(message.get("content"), str) or not message["content"].strip():
            reason = "invalid_response"
    except httpx.TimeoutException:
        reason = "timeout"
    except httpx.HTTPStatusError as error:
        status = error.response.status_code
        reason = {400: "request_rejected", 401: "authentication_failed", 403: "permission_denied",
                  404: "model_or_endpoint_not_found", 422: "request_rejected",
                  429: "rate_limited"}.get(status, "provider_error" if 500 <= status < 600 else "unavailable")
    except (httpx.HTTPError, httpx.InvalidURL):
        reason = "unavailable"
    except (TypeError, KeyError, IndexError, ValueError):
        reason = "invalid_response"
    return {"ok": reason is None, "latency_ms": round((time.monotonic() - started) * 1000), "reason": reason}


class AISettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_ai_enabled: StrictBool | None = None
    wiki_enabled: StrictBool | None = None
    document_mcp_enabled: StrictBool | None = None

    @model_validator(mode="after")
    def check_changes(self):
        if not self.model_fields_set or any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Specify a boolean for each setting to change.")
        return self


def settings(db, project_id):
    # NULL preserves deployment defaults until an administrator changes that switch.
    return db.execute("""SELECT documents_enabled, archived_at, document_mcp_enabled,
        coalesce(document_ai_enabled,%s) AS document_ai_enabled,
        coalesce(wiki_enabled,%s) AS wiki_enabled FROM projects WHERE id=%s""",
        (os.getenv("TASKLINE_DOCUMENT_MODEL_ENABLED", "").lower() == "true",
         os.getenv("TASKLINE_WIKI_ENABLED", "").lower() == "true", project_id)).fetchone()


def document_ai_enabled(db, project_id):
    if not project_id or not document_storage.enabled():
        return False
    row = settings(db, project_id)
    return bool(row and row["documents_enabled"] and row["document_ai_enabled"])


def generation_available():
    return document_storage.enabled() and bool(os.getenv("OPENAI_MODEL", "").strip())


def generation_enabled(db, project_id):
    if not generation_available():
        return False
    row = settings(db, project_id)
    return bool(row and row["archived_at"] is None and row["documents_enabled"]
                and row["document_ai_enabled"] and row["wiki_enabled"])


def router_for(main):
    router = APIRouter()
    path = "/api/projects/{project_id}/ai-settings"

    @router.get("/api/admin/document-mcp")
    def get_document_mcp(user: main.SessionUser):
        if not user["is_admin"]:
            raise HTTPException(403, "System administrator access is required.")
        with main.connect() as db:
            return {"enabled": global_mcp_enabled(db)}

    @router.put("/api/admin/document-mcp")
    def set_document_mcp(data: DocumentMCPSettings, user: main.SessionUser):
        if not user["is_admin"]:
            raise HTTPException(403, "System administrator access is required.")
        with main.connect() as db:
            db.execute("UPDATE service_settings SET document_mcp_enabled=%s WHERE singleton", (data.enabled,))
            main.ops.audit(db, user["id"], "document_mcp_global", enabled=data.enabled)
            return {"enabled": data.enabled}

    @router.post(path + "/test")
    def test_project_model(project_id: main.TaskId, user: main.SessionUser,
                           mode: Literal["connection", "tools"] = "connection"):
        with main.connect() as db:
            main.require_manager(db, project_id, user, lock=False)
        return check_model(mode)

    def response(db, project_id, user):
        row = settings(db, project_id)
        worker = db.execute("SELECT last_success_at FROM job_heartbeats WHERE name='document_worker'").fetchone()
        counts = db.execute("""SELECT count(*) FILTER (WHERE j.status='ready') AS ready,
                count(*) FILTER (WHERE j.status IN ('pending','processing')) AS pending,
                count(*) FILTER (WHERE j.status='failed' AND j.error IS DISTINCT FROM 'unsupported_format') AS failed,
                count(*) FILTER (WHERE j.error='unsupported_format') AS storage_only
            FROM project_documents d JOIN document_jobs j ON j.version_id=d.current_version_id
            WHERE d.project_id=%s AND d.archived_at IS NULL AND %s""",
            (project_id, row["documents_enabled"] and document_storage.enabled())).fetchone()
        global_enabled = global_mcp_enabled(db)
        return {"worker_last_seen": worker["last_success_at"] if worker else None, "index_counts": counts,
                "mcp_global_enabled": global_enabled, "document_mcp_enabled": row["document_mcp_enabled"],
                "mcp_enabled": global_enabled and row["document_mcp_enabled"] and row["documents_enabled"]
                               and document_storage.enabled(),
                "document_ai_enabled": row["document_ai_enabled"], "wiki_enabled": row["wiki_enabled"],
                "model_configured": bool(os.getenv("OPENAI_MODEL", "").strip()),
                "can_manage_document_ai": bool(user["is_admin"]), "can_manage_wiki": True}

    @router.get(path)
    def project_ai_settings(project_id: main.TaskId, user: main.SessionUser):
        with main.connect() as db:
            main.require_manager(db, project_id, user, lock=False)
            return response(db, project_id, user)

    @router.put(path)
    def update_project_ai_settings(project_id: main.TaskId, data: AISettings, user: main.SessionUser):
        with main.connect() as db:
            project = main.require_manager(db, project_id, user)
            if data.document_ai_enabled is not None and not user["is_admin"]:
                raise HTTPException(403, "Only system administrators can change document AI access.")
            if data.document_mcp_enabled is not None:
                if data.document_mcp_enabled and not (project["documents_enabled"] and global_mcp_enabled(db)):
                    raise HTTPException(409, "Enable project documents and global external document MCP access first.")
                main.ops.audit(db, user["id"], "document_mcp_project", project_id=project_id,
                               enabled=data.document_mcp_enabled)
            db.execute("""UPDATE projects SET document_ai_enabled=coalesce(%s,document_ai_enabled),
                wiki_enabled=coalesce(%s,wiki_enabled),
                document_mcp_enabled=coalesce(%s,document_mcp_enabled) WHERE id=%s""",
                (data.document_ai_enabled, data.wiki_enabled, data.document_mcp_enabled, project_id))
            if data.document_ai_enabled is False or data.wiki_enabled is False:
                db.execute("""UPDATE project_wiki_jobs SET status='failed',error='Generation disabled',
                    locked_at=NULL,claim_token=NULL,updated_at=now()
                    WHERE project_id=%s AND status IN ('queued','running')""", (project_id,))
            return response(db, project_id, user)

    return router
