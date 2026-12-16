"""Per-project consent for assistant retrieval and overview suggestions."""
import os

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, StrictBool, model_validator

if __package__:
    from . import document_storage
else:
    import document_storage


class AISettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_ai_enabled: StrictBool | None = None
    wiki_enabled: StrictBool | None = None

    @model_validator(mode="after")
    def check_changes(self):
        if not self.model_fields_set or any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Specify a boolean for each setting to change.")
        return self


def settings(db, project_id):
    # NULL preserves deployment defaults until an administrator changes that switch.
    return db.execute("""SELECT documents_enabled, archived_at,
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
        return {"worker_last_seen": worker["last_success_at"] if worker else None, "index_counts": counts,
                "mcp_enabled": os.getenv("TASKLINE_DOCUMENT_MCP_ENABLED", "").lower() == "true",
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
            main.require_manager(db, project_id, user)
            if data.document_ai_enabled is not None and not user["is_admin"]:
                raise HTTPException(403, "Only system administrators can change document AI access.")
            db.execute("""UPDATE projects SET document_ai_enabled=coalesce(%s,document_ai_enabled),
                wiki_enabled=coalesce(%s,wiki_enabled) WHERE id=%s""",
                (data.document_ai_enabled, data.wiki_enabled, project_id))
            if data.document_ai_enabled is False or data.wiki_enabled is False:
                db.execute("""UPDATE project_wiki_jobs SET status='failed',error='Generation disabled',
                    locked_at=NULL,claim_token=NULL,updated_at=now()
                    WHERE project_id=%s AND status IN ('queued','running')""", (project_id,))
            return response(db, project_id, user)

    return router
