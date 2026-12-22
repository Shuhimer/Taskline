"""Validate document evidence before exposing saved assistant answers."""
import os
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field
from fastapi import HTTPException


class DocumentSource(BaseModel):
    model_config = ConfigDict(extra='forbid')
    project_id: Annotated[int, Field(gt=0)]
    document_id: Annotated[int, Field(gt=0)]
    revision: Annotated[int, Field(gt=0)]
    ordinal: Annotated[int, Field(ge=0)]


class DocumentMetadataSource(BaseModel):
    # A visible upload need not be searchable (for example, while indexing).
    model_config = ConfigDict(extra='forbid')
    kind: Literal['document_metadata']
    project_id: Annotated[int, Field(gt=0)]
    document_id: Annotated[int, Field(gt=0)]
    revision: Annotated[int, Field(gt=0)]


class WikiSource(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['wiki']
    project_id: Annotated[int, Field(gt=0)]
    page_id: Annotated[int, Field(gt=0)]
    revision: Annotated[int, Field(gt=0)]


class WikiPageSource(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['wiki_page']
    project_id: Annotated[int, Field(gt=0)]
    page_id: Annotated[int, Field(gt=0)]
    revision: Annotated[int, Field(gt=0)]


EvidenceSource = DocumentSource | DocumentMetadataSource | WikiSource | WikiPageSource


def valid_sources(db, user_id, project_id, sources):
    """Resolve evidence for the current viewer; None means suppress the answer."""
    if not sources:
        return []
    if project_id is None or os.getenv('TASKLINE_DOCUMENTS_ENABLED', '').lower() != 'true':
        return None
    verified = []
    try:
        try:
            from .document_access import read_project, visible_sql
            from .document_wiki import inaccessible
        except ImportError:
            from document_access import read_project, visible_sql
            from document_wiki import inaccessible
        role = read_project(db, project_id, {'id': user_id})['role']
        for raw in sources:
            source_type = {'wiki': WikiSource, 'wiki_page': WikiPageSource, 'document_metadata': DocumentMetadataSource}.get(raw.get('kind'), DocumentSource)
            source = source_type.model_validate(raw)
            if source.project_id != project_id:
                return None
            if isinstance(source, WikiPageSource):
                allowed = {'admin': ('everyone', 'members', 'admin'), 'developer': ('everyone', 'members'), 'viewer': ('everyone', 'members'), 'requester': ('everyone',)}.get(role, ())
                row = db.execute('''SELECT published_title,published_visibility FROM wiki_pages
                    WHERE project_id=%s AND id=%s AND published_revision=%s
                      AND published_revision>0 AND archived_at IS NULL''',
                    (project_id, source.page_id, source.revision)).fetchone()
                if row is None or row['published_visibility'] not in allowed:
                    return None
                verified.append({**source.model_dump(), 'title': row['published_title']})
                continue
            if isinstance(source, WikiSource):
                if role == 'requester':
                    return None
                row = db.execute('''SELECT w.published_title,w.published_citations,w.published_dependencies FROM project_wiki w
                    JOIN projects project ON project.id=w.project_id AND project.documents_enabled
                    JOIN users actor ON actor.id=%s
                    LEFT JOIN project_members m ON m.project_id=w.project_id AND m.user_id=actor.id
                    WHERE w.project_id=%s AND w.project_id=%s AND w.published_revision=%s AND w.status='published'
                      AND (m.user_id IS NOT NULL OR actor.is_admin OR project.owner_id=actor.id
                           OR taskline_project_role(project.id,actor.id)='admin')''',
                    (user_id, source.project_id, source.page_id, source.revision)).fetchone()
                if row is None or inaccessible(db, project_id, row['published_dependencies'],
                                               row['published_citations'], role):
                    return None
                verified.append({**source.model_dump(), 'title': row['published_title']})
                continue
            visibility = visible_sql(role, 'd')
            current_only = 'AND v.id=d.current_version_id' if role == 'requester' else ''
            if isinstance(source, DocumentMetadataSource):
                row = db.execute(f'''SELECT d.title,v.id IS DISTINCT FROM d.current_version_id AS superseded
                    FROM project_documents d JOIN document_versions v ON v.document_id=d.id
                    WHERE d.project_id=%s AND d.id=%s AND v.revision=%s AND d.archived_at IS NULL
                      AND ({visibility}) {current_only}''', (project_id, source.document_id, source.revision)).fetchone()
                if not row:
                    return None
                verified.append({**source.model_dump(), **row})
                continue
            row = db.execute(f'''SELECT d.title,p.page,(v.id IS DISTINCT FROM d.current_version_id) AS superseded
                FROM project_documents d
                JOIN projects project ON project.id=d.project_id AND project.documents_enabled
                JOIN users actor ON actor.id=%s
                LEFT JOIN project_members m ON m.project_id=d.project_id AND m.user_id=actor.id
                JOIN document_versions v ON v.document_id=d.id
                JOIN document_jobs j ON j.version_id=v.id AND j.status='ready'
                JOIN document_passages p ON p.version_id=v.id AND p.ordinal=%s
                WHERE d.project_id=%s AND d.id=%s AND v.revision=%s AND d.archived_at IS NULL
                  AND (m.user_id IS NOT NULL OR actor.is_admin OR project.owner_id=actor.id OR project.public_intake
                       OR taskline_project_role(project.id,actor.id)='admin')
                  AND ({visibility}) {current_only}''',
                (user_id, source.ordinal, source.project_id, source.document_id, source.revision)).fetchone()
            if row is None:
                return None
            verified.append({**source.model_dump(), 'title': row['title'], 'page': row['page'], 'superseded': row['superseded']})
    except (HTTPException, ValueError, TypeError, KeyError, AttributeError):
        return None
    return verified
