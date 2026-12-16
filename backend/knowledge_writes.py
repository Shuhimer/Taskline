"""Bounded JSON entry points for assistant-authored Markdown and wiki drafts."""
import os
from io import BytesIO
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, HTTPException, UploadFile
from pydantic import Field, StringConstraints, model_validator

try:
    from . import document_storage, documents, wiki_pages
except ImportError:
    import document_storage
    import documents
    import wiki_pages


class WikiDraft(wiki_pages.PageContent):
    @model_validator(mode="after")
    def valid_text(self):
        if "\x00" in self.title or "\x00" in self.body:
            raise ValueError("Title and body cannot contain null characters.")
        return self


class MarkdownDocument(WikiDraft):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    description: str = Field(default="", max_length=2000)
    task_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def valid_description(self):
        if "\x00" in self.description:
            raise ValueError("Description cannot contain null characters.")
        return self


def require_knowledge_writes(main, db, project_id):
    enabled = (os.getenv("TASKLINE_DOCUMENT_MCP_ENABLED", "").lower() == "true"
               or main.document_ai.document_ai_enabled(db, project_id))
    if not enabled or not document_storage.enabled():
        raise HTTPException(404, "Assistant knowledge creation is unavailable.")


def router_for(main):
    router = APIRouter()
    base = "/api/projects/{project_id}"

    @router.post(base + "/documents/markdown", status_code=201)
    def create_markdown_document(project_id: main.TaskId, data: MarkdownDocument, user: main.User):
        with main.connect() as db:
            require_knowledge_writes(main, db, project_id)
            project = documents.require_document_mutation_access(db, project_id, user, lock=False)
            access_level = "admin" if project["role"] == "admin" else "developer"
        with BytesIO(data.body.encode("utf-8")) as stream:
            upload = UploadFile(stream, filename="document.md")
            result = documents.upload_document(main.connect, project_id, user, upload, uuid4().hex,
                                               title=data.title, description=data.description, task_id=data.task_id,
                                               access_level=access_level)
        return {"id": result["id"]}

    @router.post(base + "/wiki/drafts", status_code=201)
    def create_wiki_draft(project_id: main.TaskId, data: WikiDraft, user: main.User):
        with main.connect() as db:
            require_knowledge_writes(main, db, project_id)
            _, draft = wiki_pages.insert_wiki_draft(main, db, project_id, data, user)
        return {"id": draft["id"]}

    return router
