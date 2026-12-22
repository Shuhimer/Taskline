"""Bounded JSON entry points for assistant-authored Markdown and linked work."""
from io import BytesIO
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field, StrictBool, StringConstraints, model_validator

try:
    from . import document_storage, documents, wiki_pages
    from .locale_messages import language
except ImportError:
    import document_storage
    import documents
    import wiki_pages
    from locale_messages import language


class KnowledgeText(wiki_pages.PageContent):
    @model_validator(mode="after")
    def valid_text(self):
        if "\x00" in self.title or "\x00" in self.body:
            raise ValueError("Title and body cannot contain null characters.")
        return self


class WikiDraft(KnowledgeText):
    source_document_id: int | None = Field(default=None, gt=0, le=9223372036854775807)
    source_revision: int | None = Field(default=None, gt=0, le=2147483647)

    @model_validator(mode="after")
    def paired_source(self):
        if (self.source_document_id is None) != (self.source_revision is None):
            raise ValueError("Provide both source_document_id and source_revision.")
        return self


class WikiDraftUpdate(KnowledgeText):
    expected_version: int = Field(ge=1)


class MarkdownDocument(KnowledgeText):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    description: str = Field(default="", max_length=2000)
    task_id: int | None = Field(default=None, gt=0, le=9223372036854775807)

    @model_validator(mode="after")
    def valid_description(self):
        if "\x00" in self.description:
            raise ValueError("Description cannot contain null characters.")
        return self


class MarkdownVersion(BaseModel):
    model_config = {"extra": "forbid"}
    body: str = Field(min_length=1, max_length=30000)
    expected_current_version: int = Field(gt=0, le=9223372036854775807, description="Current version ID, not revision number.")

    @model_validator(mode="after")
    def valid_body(self):
        if not self.body.strip() or "\x00" in self.body:
            raise ValueError("Markdown must not be blank or contain null characters.")
        return self


def require_knowledge_writes(main, db, project_id):
    enabled = (main.document_ai.mcp_enabled(db, project_id)
               or main.document_ai.document_ai_enabled(db, project_id))
    if not enabled or not document_storage.enabled():
        raise HTTPException(404, "Assistant knowledge creation is unavailable.")


def linked_source(main, db, project_id, user, request, document_id, revision):
    # A signed-in editor may link work directly in the UI without enabling a model.
    # Bearer tokens still require the knowledge integration and normal token scope.
    if "authorization" in request.headers:
        require_knowledge_writes(main, db, project_id)
    project = documents.require_document_mutation_access(db, project_id, user)
    doc = documents.document_row(db, project_id, document_id, role=project["role"], lock=True)
    current = db.execute("SELECT revision FROM document_versions WHERE document_id=%s AND id=%s",
                         (document_id, doc["current_version_id"])).fetchone()
    if not current or current["revision"] != revision:
        raise HTTPException(409, "The document has changed. Refresh and try again.")
    return project, doc


def with_reference(text, document_id, revision):
    reference = f"[[document:{document_id}]] (v{revision})"
    if reference in text:
        return text
    return f"{text}\n\n{reference}" if text else reference


def save_markdown(main, project_id, user, request, body, **options):
    with BytesIO(body.encode("utf-8")) as stream:
        result = documents.upload_document(
            main.connect, project_id, user, UploadFile(stream, filename="document.md"), uuid4().hex,
            overview_language=language(request.headers.get("accept-language")), **options)
    return {"id": result["id"], "current_version_id": result["current_version_id"],
            "revision": result["current_version"]["revision"], "processing_status": result["processing_status"],
            "access_level": result["access_level"], "task_ids": result["task_ids"]}


def router_for(main):
    router = APIRouter()
    base = "/api/projects/{project_id}"

    class DocumentTask(main.TaskInput):
        model_config = {"extra": "forbid"}
        source_revision: int = Field(gt=0, le=2147483647)
        allow_member_visibility: StrictBool = False

    @router.post(base + "/documents/markdown", status_code=201)
    def create_markdown_document(project_id: main.TaskId, data: MarkdownDocument, user: main.User, request: Request):
        with main.connect() as db:
            require_knowledge_writes(main, db, project_id)
            project = documents.require_document_mutation_access(db, project_id, user, lock=False)
            access_level = "admin" if project["role"] == "admin" else "developer"
        return save_markdown(main, project_id, user, request, data.body, title=data.title,
                             description=data.description, task_id=data.task_id, access_level=access_level)

    @router.post(base + "/documents/{document_id}/markdown-versions", status_code=201)
    def create_document_version_markdown(project_id: main.TaskId, document_id: main.TaskId,
                                         data: MarkdownVersion, user: main.User, request: Request):
        with main.connect() as db:
            require_knowledge_writes(main, db, project_id)
            project = documents.require_document_mutation_access(db, project_id, user, lock=False)
            doc = documents.require_upload_policy(db, project_id, document_id, None, project)
            if doc["current_version_id"] != data.expected_current_version:
                raise HTTPException(409, "The document has changed. Refresh and try again.")
        return save_markdown(main, project_id, user, request, data.body, document_id=document_id,
                             expected_current_version=data.expected_current_version)

    @router.post(base + "/documents/{document_id}/task-drafts", status_code=201)
    def create_task_from_document(project_id: main.TaskId, document_id: main.TaskId,
                                  data: DocumentTask, user: main.User, request: Request):
        """Create a team-visible task and link the current source in the same transaction."""
        with main.connect() as db:
            project, doc = linked_source(main, db, project_id, user, request, document_id, data.source_revision)
            if doc["access_level"] == "admin" and not data.allow_member_visibility:
                raise HTTPException(409, "Confirm that project members may see the new task before proceeding.")
            description = with_reference(data.description, document_id, data.source_revision)
            if len(description) <= 2000:
                data = data.model_copy(update={"description": description})
            task = main.create_task_in_db(db, project_id, data, project, user["id"])
            db.execute("""INSERT INTO document_task_links(project_id,document_id,task_id,created_by)
                          VALUES(%s,%s,%s,%s)""", (project_id, document_id, task["id"], user["id"]))
        return {"id": task["id"], "document_id": document_id, "source_revision": data.source_revision}

    @router.post(base + "/wiki/drafts", status_code=201)
    def create_wiki_draft(project_id: main.TaskId, data: WikiDraft, user: main.User, request: Request):
        with main.connect() as db:
            if data.source_document_id is not None:
                linked_source(main, db, project_id, user, request, data.source_document_id, data.source_revision)
                body = with_reference(data.body, data.source_document_id, data.source_revision)
                if len(body) > 30000:
                    raise HTTPException(422, "Shorten the draft to leave room for the document reference.")
                data = data.model_copy(update={"body": body})
            else:
                require_knowledge_writes(main, db, project_id)
            _, draft = wiki_pages.insert_wiki_draft(main, db, project_id, data, user)
        return {"id": draft["id"], "edit_version": draft["edit_version"], "status": "draft"}

    @router.get(base + "/wiki/drafts")
    def wiki_draft_metadata(project_id: main.TaskId, user: main.User, page_id: main.TaskId | None = None,
                            before: main.TaskId | None = None):
        """List editable draft versions without disclosing unpublished titles, bodies or editor names."""
        with main.connect() as db:
            require_knowledge_writes(main, db, project_id)
            project = main.get_project(db, project_id, user)
            if not project["documents_enabled"] or project["role"] not in ("admin", "developer") or project.get("requester_scope"):
                raise HTTPException(403, "Project member access is required.")
            rows = db.execute("""SELECT id,edit_version,draft_edited_at FROM wiki_pages
                WHERE project_id=%s AND archived_at IS NULL AND (%s OR author_id=%s)
                AND (%s::bigint IS NULL OR id=%s) AND (%s::bigint IS NULL OR id<%s)
                ORDER BY id DESC LIMIT 51""",
                (project_id, project["role"] == "admin", user["id"], page_id, page_id, before, before)).fetchall()
        return {"items": rows[:50], "next": rows[49]["id"] if len(rows) > 50 else None}

    @router.patch(base + "/wiki/drafts/{page_id}")
    def update_wiki_draft(project_id: main.TaskId, page_id: main.TaskId, data: WikiDraftUpdate, user: main.User):
        with main.connect() as db:
            require_knowledge_writes(main, db, project_id)
            version = wiki_pages.update_draft_in_db(main, db, project_id, page_id, data, user)
        return {"id": page_id, "edit_version": version, "status": "draft"}

    return router
