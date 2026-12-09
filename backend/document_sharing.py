"""Explicit, revision-pinned file sharing for signed-in public-intake visitors."""
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field


if __package__:
    from .document_access import visible_sql
else:
    from document_access import visible_sql


class ShareVersion(BaseModel):
    version_id: int = Field(gt=0)


def router_for(main):
    router = APIRouter()
    user_dep = Depends(main.current_user)
    base = "/api/projects/{project_id}/documents"

    def check(db, project_id, user, manager=False):
        project = main.get_project(db, project_id, user, lock=manager)
        if not project["shared_documents_available"]:
            raise HTTPException(404, "Shared documents are unavailable.")
        if manager and project["role"] != "admin":
            raise HTTPException(403, "Project administrator access is required.")

    shared = f""" FROM project_documents d JOIN document_versions v
        ON (v.document_id,v.id)=(d.id,d.current_version_id)
        WHERE d.project_id=%s AND {visible_sql("requester")} AND d.archived_at IS NULL"""

    @router.get(base + "/shared")
    def list_shared_documents(project_id: main.TaskId, user: dict = user_dep,
                              before: Annotated[int | None, Query(gt=0)] = None):
        with main.connect() as db:
            check(db, project_id, user)
            rows = db.execute("SELECT d.id,d.title,v.id AS version_id,v.filename,v.revision" + shared +
                              " AND (%s::bigint IS NULL OR d.id<%s) ORDER BY d.id DESC LIMIT 51",
                              (project_id, before, before)).fetchall()
            return {"items": rows[:50], "next": rows[49]["id"] if len(rows) > 50 else None}

    @router.get(base + "/shared/{document_id}/versions/{version_id}/download")
    def download_shared_document(project_id: main.TaskId, document_id: main.TaskId, version_id: main.TaskId,
                                 user: dict = user_dep):
        def load():
            with main.connect() as db:
                check(db, project_id, user)
                row = db.execute("SELECT v.filename,v.storage_key" + shared + " AND d.id=%s AND v.id=%s",
                                 (project_id, document_id, version_id)).fetchone()
                if not row:
                    raise HTTPException(404, "Document not found.")
                return row
        row = load()
        data = main.document_storage.get(row["storage_key"])
        load()
        return Response(data, media_type="application/octet-stream", headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(row["filename"], safe=""),
            "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})

    @router.put(base + "/{document_id}/share", status_code=204)
    def share_document_version(project_id: main.TaskId, document_id: main.TaskId, data: ShareVersion,
                               user: dict = user_dep):
        with main.connect() as db:
            check(db, project_id, user, True)
            row = db.execute("SELECT current_version_id,access_level FROM project_documents WHERE project_id=%s AND id=%s "
                             "AND archived_at IS NULL FOR UPDATE", (project_id, document_id)).fetchone()
            if not row:
                raise HTTPException(404, "Document not found.")
            if row["access_level"] != "developer":
                raise HTTPException(409, "Revision sharing is available for developer-level documents only.")
            if row["current_version_id"] != data.version_id:
                raise HTTPException(409, "The document version has changed.")
            db.execute("UPDATE project_documents SET shared_version_id=%s WHERE id=%s", (data.version_id, document_id))

    @router.delete(base + "/{document_id}/share", status_code=204)
    def revoke_document_sharing(project_id: main.TaskId, document_id: main.TaskId, user: dict = user_dep):
        with main.connect() as db:
            check(db, project_id, user, True)
            db.execute("UPDATE project_documents SET shared_version_id=NULL WHERE project_id=%s AND id=%s",
                       (project_id, document_id))

    return router
