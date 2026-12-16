"""Small, role-filtered document projections shared by interactive and external tools."""
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query

if __package__:
    from . import document_access, documents
else:
    import document_access
    import documents


Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=20)]
Status = Literal['pending', 'ready', 'failed', 'storage_only']


def version_summary(version):
    return {
        'version_id': version['id'], 'revision': version['revision'], 'filename': version['filename'],
        'status': ('storage_only' if version.get('processing_error') == 'unsupported_format'
                   else version['processing_status']),
    }


def summary(row):
    return {'document_id': row['id'], 'title': row['title'], 'task_ids': row['task_ids'][:50],
            'task_count': len(row['task_ids']), **version_summary(row['current_version'])}


def router_for(main, list_documents):
    router = APIRouter()
    base = '/api/projects/{project_id}'

    def catalog(project_id, user, offset, limit, task_id=None, status=None):
        page = list_documents(project_id, user, task_id=task_id, offset=offset, limit=limit, status=status)
        return {'items': [summary(row) for row in page['documents']], 'offset': offset,
                'has_more': page['has_more']}

    @router.get(base + '/documents/catalog')
    def list_project_documents(project_id: main.TaskId, user: main.User, offset: Offset = 0,
                               limit: Limit = 10, status: Status | None = None):
        """List accessible files including uploads that have no searchable text yet."""
        return catalog(project_id, user, offset, limit, status=status)

    @router.get(base + '/documents/task/{task_id}')
    def list_task_documents(project_id: main.TaskId, task_id: main.TaskId, user: main.User,
                            offset: Offset = 0, limit: Limit = 10):
        """List accessible documents linked to a visible task, without requiring a keyword."""
        return catalog(project_id, user, offset, limit, task_id=task_id)

    @router.get(base + '/documents/{document_id}/metadata')
    def document_metadata(project_id: main.TaskId, document_id: main.TaskId, user: main.User):
        """Get processing status, retained versions and linked task IDs, without file contents."""
        with main.connect() as db:
            project = document_access.read_project(db, project_id, user)
            doc = documents.document_info(db, project_id, document_id, role=project['role'], user_id=user['id'])
            versions = doc.get('versions', [doc['current_version']])
            result = {**summary(doc), 'versions': [version_summary(v) for v in versions]}
            if project['role'] != 'requester':
                result['access_level'] = doc['access_level']
            return result

    @router.get(base + '/wiki/overview-status')
    def overview_status(project_id: main.TaskId, user: main.User):
        """Check overview generation progress without exposing editorial content."""
        with main.connect() as db:
            project = document_access.read_project(db, project_id, user)
            if project['role'] != 'admin':
                raise HTTPException(403, 'Project administrator access is required.')
            row = db.execute("""SELECT j.status,j.attempt,w.status='published' AS published,
                                w.suggestion IS NOT NULL AS has_suggestion
                                FROM project_wiki w LEFT JOIN project_wiki_jobs j USING(project_id)
                                WHERE project_id=%s""", (project_id,)).fetchone()
            return {'status': 'idle', 'attempt': 0, 'published': False, 'has_suggestion': False} | {
                key: value for key, value in (row or {}).items() if value is not None
            }

    return router
