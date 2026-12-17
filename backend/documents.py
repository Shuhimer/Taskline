"""Project-scoped document metadata and immutable private file revisions."""
import hashlib
import json
import logging
import mimetypes
import os
import re
import secrets
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, StringConstraints, model_validator

if __package__:
    from .locale_messages import language
else:
    from locale_messages import language

MAX_DOCUMENT = 10 * 1024 * 1024
RETAINED_VERSIONS = 3
log = logging.getLogger(__name__)


# get_project marks a requester's transaction; this limits their view of task links to their own tasks.
TASK_SCOPE = (" AND (coalesce(current_setting('taskline.task_scope',true),'')<>'own' OR taskline_requester_can_see("
              "{p},{t},nullif(current_setting('taskline.actor',true),'')::bigint))")


def require_document_access(db, project_id, user, write=False, *, lock=False):
    try:
        from .app import get_project
    except ImportError:
        from app import get_project
    project = get_project(db, project_id, user, lock=lock)
    if not project.get('documents_enabled'):
        raise HTTPException(404, 'Documents are not available in this project.')
    if write and project['role'] not in ('admin', 'developer'):
        raise HTTPException(403, 'Project developer access is required.')
    return project


def require_document_mutation_access(db, project_id, user, *, lock=True):
    # Lock project first, matching other project writes, then refresh the actor
    # for upload and metadata mutations, including after storage I/O.
    db.execute('SELECT id FROM projects WHERE id=%s ' + ('FOR UPDATE' if lock else 'FOR SHARE'), (project_id,))
    actor = db.execute('SELECT id,is_admin FROM users WHERE id=%s FOR SHARE', (user['id'],)).fetchone()
    if not actor:
        raise HTTPException(404, 'Documents are not available in this project.')
    return require_document_access(db, project_id, actor, write=True, lock=lock)


def document_access_module():
    try:
        from . import document_access
    except ImportError:
        import document_access
    return document_access


def storage_module():
    try:
        from . import document_storage
    except ImportError:
        import document_storage
    return document_storage


class DocumentPatch(BaseModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)] | None = None
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] | None = None
    access_level: Literal['everyone', 'developer', 'admin'] | None = None

    @model_validator(mode='after')
    def not_empty(self):
        if not self.model_fields_set or any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError('Provide at least one document field.')
        return self


def document_row(db, project_id, document_id, *, role, lock=False):
    visible = document_access_module().visible_sql(role, 'd')
    row = db.execute('SELECT d.* FROM project_documents d WHERE d.project_id=%s AND d.id=%s AND d.archived_at IS NULL AND (' + visible + ')' + (' FOR UPDATE OF d' if lock else ''),
                     (project_id, document_id)).fetchone()
    if row is None:
        raise HTTPException(404, 'Document not found.')
    return row


def require_audience_change(role, target, current=None):
    if role == 'admin':
        return
    if target == 'everyone':
        raise HTTPException(403, 'Only project administrators can make a document visible to everyone.')
    rank = {'admin': 0, 'developer': 1, 'everyone': 2}
    if current is not None and rank[target] > rank[current]:
        raise HTTPException(403, 'Only project administrators can widen a document audience.')


def require_upload_policy(db, project_id, document_id, access_level, project, *, lock=False):
    if document_id is None:
        require_audience_change(project['role'], access_level or 'developer')
        return None
    doc = document_row(db, project_id, document_id, role=project['role'], lock=lock)
    if doc['access_level'] == 'everyone' and project['role'] != 'admin':
        raise HTTPException(403, 'Only project administrators can upload a new version of a document visible to everyone.')
    return doc


def document_info(db, project_id, document_id, *, role, user_id, include_versions=True):
    row = document_row(db, project_id, document_id, role=role)
    if role != 'admin' and row['created_by'] != user_id:
        row.pop('recommended_access_level', None)
    if role == 'requester':
        include_versions = False
        row.pop('shared_version_id', None)
    # Storage keys are never exposed to clients.
    # A requester only learns about links to tasks they may see.
    row['task_ids'] = [x['task_id'] for x in db.execute(
        'SELECT task_id FROM document_task_links l WHERE project_id=%s AND document_id=%s' + TASK_SCOPE.format(p='l.project_id', t='l.task_id') + ' ORDER BY task_id', (project_id, document_id))]
    versions = db.execute('''SELECT v.id,v.revision,v.filename,v.content_type,v.size_bytes,v.sha256,v.created_by,v.created_at,
        coalesce(j.status,'pending') AS processing_status,j.error AS processing_error FROM document_versions v
        LEFT JOIN document_jobs j ON j.version_id=v.id WHERE v.document_id=%s
        AND (%s OR v.id=%s) ORDER BY v.revision DESC''', (document_id,include_versions,row['current_version_id'])).fetchall()
    row['current_version'] = next((v for v in versions if v['id'] == row['current_version_id']), None)
    row['processing_status'] = row['current_version']['processing_status'] if row['current_version'] else None
    row['processing_error'] = row['current_version']['processing_error'] if row['current_version'] else None
    if include_versions:
        row['versions'] = versions
    return row


def upload_response(db, project_id, document_id, project, user):
    """An author can manage an admin-only upload without reading its contents."""
    try:
        return document_info(db, project_id, document_id, role=project['role'], user_id=user['id'])
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        row = db.execute('''SELECT id,title,access_level,recommended_access_level FROM project_documents
            WHERE project_id=%s AND id=%s AND created_by=%s AND archived_at IS NULL''',
            (project_id,document_id,user['id'])).fetchone()
        if not row:
            raise
        return row


def upload_bytes(file):
    filename = (file.filename or '').replace('\\', '/').split('/')[-1].strip()
    if not filename or len(filename) > 255 or any(ord(c) < 32 or ord(c) == 127 for c in filename):
        raise HTTPException(422, 'Invalid document filename.')
    data = file.file.read(MAX_DOCUMENT + 1)
    if not data or len(data) > MAX_DOCUMENT:
        raise HTTPException(422, 'Documents must be between 1 byte and 10 MB.')
    content_type = mimetypes.guess_type(filename)[0] or 'application/octet-stream'
    return filename, content_type, data


def prune_versions(db, document_id):
    """Called with the document locked. Keep current bytes and the newest prior revisions."""
    obsolete = db.execute("""SELECT v.id FROM document_versions v
        JOIN project_documents d ON d.id=v.document_id WHERE v.document_id=%s
        ORDER BY (v.id=d.current_version_id) DESC, v.revision DESC OFFSET %s""",
        (document_id, RETAINED_VERSIONS)).fetchall()
    if not obsolete:
        return
    ids = [row['id'] for row in obsolete]
    # Retain the completed request receipt so an old retry cannot create another upload.
    db.execute("UPDATE document_upload_intents SET version_id=NULL WHERE version_id=ANY(%s)", (ids,))
    db.execute("""UPDATE project_documents SET shared_version_id=NULL
        WHERE id=%s AND shared_version_id=ANY(%s)""", (document_id, ids))
    db.execute("""WITH removed AS (
            DELETE FROM document_versions WHERE document_id=%s AND id=ANY(%s) RETURNING storage_key)
        INSERT INTO document_object_cleanup(storage_key) SELECT storage_key FROM removed
        ON CONFLICT(storage_key) DO NOTHING""", (document_id, ids))


def upload_document(connect, project_id, user, file, request_key, *, document_id=None,
                    expected_current_version=None, title=None, description='', task_id=None, access_level=None,
                    overview_language='en'):
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', request_key):
        raise HTTPException(422, 'Invalid document request key.')
    # Authorize before consuming or storing the uploaded content.
    with connect() as db:
        project = require_document_mutation_access(db, project_id, user, lock=False)
        require_upload_policy(db, project_id, document_id, access_level, project)
        if task_id is not None and not db.execute('SELECT 1 FROM tasks WHERE project_id=%s AND id=%s', (project_id,task_id)).fetchone():
            raise HTTPException(404, 'Task not found.')
    filename, content_type, data = upload_bytes(file)
    if document_id is None:
        title = (title or filename).strip()
        description = description.strip()
        if not title or len(title) > 120 or len(description) > 2000:
            raise HTTPException(422, 'Please check the document details.')
    access_level = access_level or 'developer'
    digest = hashlib.sha256(data).hexdigest()
    fingerprint_fields = [document_id,expected_current_version,title,description,task_id,filename,digest]
    if access_level != 'developer':
        fingerprint_fields.append(access_level)
    fingerprint = hashlib.sha256(json.dumps(fingerprint_fields, ensure_ascii=False).encode()).hexdigest()
    token = secrets.token_urlsafe(24)
    key = 'documents/' + secrets.token_urlsafe(32)
    # Reserve an idempotency intent; release the transaction before storage I/O.
    with connect() as db:
        project = require_document_mutation_access(db, project_id, user, lock=False)
        require_upload_policy(db, project_id, document_id, access_level, project, lock=True)
        inserted = db.execute('''INSERT INTO document_upload_intents(project_id,user_id,request_key,fingerprint,state,claim_token,lease_until,storage_key)
            VALUES(%s,%s,%s,%s,'pending',%s,now()+interval '10 minutes',%s) ON CONFLICT DO NOTHING''',
            (project_id,user['id'],request_key,fingerprint,token,key)).rowcount
        intent = db.execute('''SELECT *, lease_until>now() AS active FROM document_upload_intents
            WHERE project_id=%s AND user_id=%s AND request_key=%s FOR UPDATE''', (project_id,user['id'],request_key)).fetchone()
        if intent['fingerprint'] != fingerprint:
            raise HTTPException(409, 'The document request key was already used for different content.')
        if intent['state'] == 'complete':
            return upload_response(db, project_id, intent['document_id'], project, user)
        if not inserted and intent['state'] == 'pending' and intent['active']:
            raise HTTPException(409, 'This document upload is already in progress.')
        if not inserted:
            db.execute("""INSERT INTO document_object_cleanup(storage_key,available_at) VALUES(%s,now()+interval '1 hour')
                ON CONFLICT(storage_key) DO NOTHING""", (intent['storage_key'],))
            db.execute('''UPDATE document_upload_intents SET state='pending',claim_token=%s,lease_until=now()+interval '10 minutes',
                storage_key=%s,updated_at=now() WHERE project_id=%s AND user_id=%s AND request_key=%s''',
                (token,key,project_id,user['id'],request_key))
    try:
        storage_module().put(key, data)
        with connect() as db:
            project = require_document_mutation_access(db, project_id, user)
            doc = require_upload_policy(db, project_id, document_id, access_level, project, lock=True)
            intent = db.execute('''SELECT * FROM document_upload_intents WHERE project_id=%s AND user_id=%s AND request_key=%s FOR UPDATE''',
                                (project_id,user['id'],request_key)).fetchone()
            if not intent or intent['state'] != 'pending' or intent['claim_token'] != token:
                raise HTTPException(409, 'This document upload was superseded.')
            if document_id is None:
                document_id = db.execute('''INSERT INTO project_documents(project_id,title,description,created_by,access_level)
                    VALUES(%s,%s,%s,%s,%s) RETURNING id''', (project_id,title,description,user['id'],access_level)).fetchone()['id']
                revision = 1
                if task_id is not None:
                    if not db.execute('SELECT 1 FROM tasks WHERE project_id=%s AND id=%s', (project_id,task_id)).fetchone():
                        raise HTTPException(404, 'Task not found.')
                    db.execute('INSERT INTO document_task_links(project_id,document_id,task_id,created_by) VALUES(%s,%s,%s,%s)',
                               (project_id,document_id,task_id,user['id']))
            else:
                if doc['current_version_id'] != expected_current_version:
                    raise HTTPException(409, 'The document has changed. Refresh and try again.')
                revision = db.execute('SELECT coalesce(max(revision),0)+1 AS revision FROM document_versions WHERE document_id=%s',
                                      (document_id,)).fetchone()['revision']
            version_id = db.execute('''INSERT INTO document_versions(document_id,revision,storage_key,filename,content_type,size_bytes,sha256,created_by)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id''',
                (document_id,revision,key,filename,content_type,len(data),digest,user['id'])).fetchone()['id']
            db.execute('UPDATE project_documents SET current_version_id=%s,recommended_access_level=NULL,updated_at=now() WHERE id=%s', (version_id,document_id))
            db.execute('INSERT INTO document_jobs(version_id,overview_language) VALUES(%s,%s)', (version_id,overview_language))
            db.execute('''UPDATE document_upload_intents SET state='complete',document_id=%s,version_id=%s,claim_token=NULL,lease_until=NULL,updated_at=now()
                WHERE project_id=%s AND user_id=%s AND request_key=%s''', (document_id,version_id,project_id,user['id'],request_key))
            if revision > RETAINED_VERSIONS:
                prune_versions(db, document_id)
            return upload_response(db, project_id, document_id, project, user)
    except Exception:
        # A commit may have succeeded even if its acknowledgement was lost. Only
        # queue deletion after a fresh transaction proves this key was not accepted.
        try:
            with connect() as db:
                # Keep the same project-before-intent lock order as reservation
                # and commit, even if the actor's permission was revoked.
                db.execute('SELECT id FROM projects WHERE id=%s FOR UPDATE', (project_id,))
                intent = db.execute('''SELECT * FROM document_upload_intents
                    WHERE project_id=%s AND user_id=%s AND request_key=%s FOR UPDATE''',
                    (project_id,user['id'],request_key)).fetchone()
                if intent and intent['state'] == 'complete' and intent['storage_key'] == key:
                    project = require_document_mutation_access(db, project_id, user)
                    require_upload_policy(db, project_id, document_id, access_level, project, lock=True)
                    return upload_response(db,project_id,intent['document_id'],project,user)
                db.execute("""INSERT INTO document_object_cleanup(storage_key,available_at)
                    VALUES(%s,now()+interval '1 hour') ON CONFLICT(storage_key) DO NOTHING""", (key,))
                db.execute('''UPDATE document_upload_intents SET state='failed',claim_token=NULL,lease_until=NULL,updated_at=now()
                    WHERE project_id=%s AND user_id=%s AND request_key=%s AND claim_token=%s AND state='pending' ''',
                    (project_id,user['id'],request_key,token))
        except Exception:
            # The still-pending intent is recovered when its lease expires.
            log.exception('Failed to schedule uncommitted document cleanup')
        raise


def cleanup_document_storage():
    """Apply retention policies, then drain a bounded batch of queued objects."""
    try:
        from .app import connect
    except ImportError:
        from app import connect
    try:
        retention = max(1, int(os.getenv('TASKLINE_DOCUMENT_RETENTION_DAYS', '30')))
    except ValueError:
        retention = 30
    with connect() as db:
        expired = db.execute("""SELECT project_id,user_id,request_key,storage_key FROM document_upload_intents
            WHERE state='pending' AND lease_until<now() ORDER BY lease_until FOR UPDATE SKIP LOCKED LIMIT 100""").fetchall()
        for row in expired:
            db.execute("""INSERT INTO document_object_cleanup(storage_key,available_at) VALUES(%s,now()+interval '1 hour')
                ON CONFLICT(storage_key) DO NOTHING""", (row['storage_key'],))
            db.execute("""UPDATE document_upload_intents SET state='failed',claim_token=NULL,lease_until=NULL,updated_at=now()
                WHERE project_id=%s AND user_id=%s AND request_key=%s""", (row['project_id'],row['user_id'],row['request_key']))
        db.execute("""DELETE FROM document_upload_intents WHERE state IN ('failed','complete')
            AND updated_at < now()-interval '30 days'""")
        archived = db.execute("""SELECT id FROM project_documents WHERE archived_at < now()-(%s * interval '1 day')
            ORDER BY archived_at FOR UPDATE SKIP LOCKED LIMIT 20""", (retention,)).fetchall()
        for doc in archived:
            doc_id = doc['id']
            db.execute("""INSERT INTO document_object_cleanup(storage_key)
                SELECT storage_key FROM document_versions WHERE document_id=%s ON CONFLICT(storage_key) DO NOTHING""", (doc_id,))
            db.execute('DELETE FROM document_upload_intents WHERE document_id=%s', (doc_id,))
            db.execute('UPDATE project_documents SET current_version_id=NULL WHERE id=%s', (doc_id,))
            db.execute('DELETE FROM project_documents WHERE id=%s', (doc_id,))
        # Gradually apply the limit to existing libraries, including recently archived files.
        over_limit = db.execute("""SELECT d.id FROM project_documents d WHERE EXISTS (
            SELECT 1 FROM document_versions v WHERE v.document_id=d.id OFFSET %s)
            ORDER BY d.id LIMIT 20 FOR UPDATE OF d SKIP LOCKED""", (RETAINED_VERSIONS,)).fetchall()
        for doc in over_limit:
            prune_versions(db, doc['id'])
    deleted = False
    for _ in range(20):
        if not delete_next_object(connect):
            break
        deleted = True
    return deleted


def delete_next_object(connect):
    token = secrets.token_urlsafe(24)
    with connect() as db:
        job = db.execute("""SELECT storage_key FROM document_object_cleanup
            WHERE available_at<=now() AND (lease_until IS NULL OR lease_until<now())
            ORDER BY available_at,storage_key FOR UPDATE SKIP LOCKED LIMIT 1""").fetchone()
        if job:
            db.execute("""UPDATE document_object_cleanup SET claim_token=%s,lease_until=now()+interval '5 minutes',
                attempts=attempts+1,updated_at=now() WHERE storage_key=%s""", (token,job['storage_key']))
    if not job:
        return False
    try:
        storage_module().delete(job['storage_key'])
    except Exception:
        log.exception('Document object cleanup failed')
        with connect() as db:
            db.execute("""UPDATE document_object_cleanup SET claim_token=NULL,lease_until=NULL,
                available_at=now()+interval '5 minutes',updated_at=now() WHERE storage_key=%s AND claim_token=%s""", (job['storage_key'],token))
        return False
    with connect() as db:
        db.execute('DELETE FROM document_object_cleanup WHERE storage_key=%s AND claim_token=%s', (job['storage_key'],token))
    return True



def install_documents(app, connect, User):
    @app.get('/api/projects/{project_id}/documents/my-access-settings')
    def my_document_access_settings(project_id: int, user: User,
                                    offset: Annotated[int, Query(ge=0)] = 0,
                                    limit: Annotated[int, Query(ge=1, le=100)] = 25):
        with connect() as db:
            require_document_access(db, project_id, user)
            rows = db.execute('''SELECT id,title,access_level,recommended_access_level FROM project_documents
                WHERE project_id=%s AND created_by=%s AND archived_at IS NULL
                ORDER BY updated_at DESC,id DESC LIMIT %s OFFSET %s''',
                (project_id,user['id'],limit+1,offset)).fetchall()
            return {'documents': rows[:limit], 'offset':offset, 'limit':limit, 'has_more':len(rows)>limit}

    @app.get('/api/projects/{project_id}/documents/management')
    def document_management(project_id: int, user: User):
        """Count active documents by current status and bytes across all their retained versions."""
        with connect() as db:
            project = document_access_module().read_project(db, project_id, user)
            if project['role'] != 'admin':
                raise HTTPException(403, 'Project administrator access is required.')
            return db.execute("""SELECT count(*) AS document_count,
                coalesce(sum(v.versions),0)::bigint AS version_count,
                coalesce(sum(v.bytes),0)::bigint AS storage_bytes,
                count(*) FILTER (WHERE j.status='ready') AS ready,
                count(*) FILTER (WHERE coalesce(j.status,'pending') IN ('pending','processing')) AS pending,
                count(*) FILTER (WHERE j.status='failed' AND j.error IS DISTINCT FROM 'unsupported_format') AS failed,
                count(*) FILTER (WHERE j.error='unsupported_format') AS storage_only,
                count(*) FILTER (WHERE d.recommended_access_level<>d.access_level) AS recommendations
                FROM project_documents d LEFT JOIN document_jobs j ON j.version_id=d.current_version_id
                CROSS JOIN LATERAL (SELECT count(*) AS versions,sum(size_bytes) AS bytes FROM document_versions
                    WHERE document_id=d.id) v
                WHERE d.project_id=%s AND d.archived_at IS NULL AND d.current_version_id IS NOT NULL""",
                (project_id,)).fetchone()

    @app.get('/api/projects/{project_id}/documents')
    def list_documents(project_id: int, user: User, task_id: Annotated[int | None, Query(gt=0)] = None, offset: Annotated[int, Query(ge=0)] = 0,
                       limit: Annotated[int, Query(ge=1, le=100)] = 25,
                       name: Annotated[str, Query(max_length=120)] = '',
                       status: Literal['ready', 'pending', 'failed', 'storage_only', 'recommendations'] | None = None):
        with connect() as db:
            access = document_access_module()
            project = access.read_project(db,project_id,user)
            role = project['role']
            if status == 'recommendations' and role != 'admin':
                raise HTTPException(403, 'Project administrator access is required.')
            visible = access.visible_sql(role)
            status_filter = {
                None: 'TRUE', 'ready': "j.status='ready'",
                'pending': "coalesce(j.status,'pending') IN ('pending','processing')",
                'failed': "j.status='failed' AND j.error IS DISTINCT FROM 'unsupported_format'",
                'storage_only': "j.error='unsupported_format'",
                'recommendations': 'd.recommended_access_level<>d.access_level',
            }[status]
            term = name.strip()
            name_filter = " AND (position(lower(%s) in lower(d.title)) > 0 OR position(lower(%s) in lower(v.filename)) > 0)" if term else ""
            rows = db.execute("""SELECT d.*, ARRAY(SELECT l.task_id FROM document_task_links l
                    WHERE l.project_id=d.project_id AND l.document_id=d.id""" + TASK_SCOPE.format(p='l.project_id', t='l.task_id') + """ ORDER BY l.task_id) AS task_ids,
                    to_jsonb(v) - 'storage_key' - 'document_id' - 'recommend_after' ||
                        jsonb_build_object('processing_status',coalesce(j.status,'pending'),'processing_error',j.error)
                        AS current_version,
                    coalesce(j.status,'pending') AS processing_status,j.error AS processing_error
                FROM project_documents d JOIN document_versions v ON v.id=d.current_version_id
                LEFT JOIN document_jobs j ON j.version_id=v.id
                WHERE d.project_id=%s AND d.archived_at IS NULL AND (""" + visible + """)
                AND """ + access.linked_task_sql(role) + " AND (" + status_filter + ")" + name_filter + """
                ORDER BY d.updated_at DESC,d.id DESC LIMIT %s OFFSET %s""",
                (project_id, *access.linked_task_params(role, task_id, user['id']), *((term, term) if term else ()), limit + 1, offset)).fetchall()
            if project['role'] == 'requester':
                for row in rows:
                    row.pop('shared_version_id', None)
            if project['role'] != 'admin':
                for row in rows:
                    if row['created_by'] != user['id']:
                        row.pop('recommended_access_level', None)
            return {"documents": rows[:limit], "offset": offset, "limit": limit, "has_more": len(rows) > limit}

    @app.get('/api/projects/{project_id}/documents/{document_id}')
    def get_document(project_id: int, document_id: int, user: User):
        with connect() as db:
            project = document_access_module().read_project(db,project_id,user)
            return document_info(db,project_id,document_id,role=project['role'],user_id=user['id'])

    @app.post('/api/projects/{project_id}/documents', status_code=201)
    def create_document(project_id: int, user: User, file: Annotated[UploadFile, File()], request_key: Annotated[str, Form()],
                        title: Annotated[str | None, Form()] = None, description: Annotated[str, Form()] = '',
                        task_id: Annotated[int | None, Form(gt=0)] = None,
                        access_level: Annotated[Literal['everyone', 'developer', 'admin'] | None, Form()] = None,
                        accept_language: Annotated[str | None, Header()] = None):
        return upload_document(connect,project_id,user,file,request_key,title=title,description=description,task_id=task_id,access_level=access_level,
                               overview_language=language(accept_language))

    @app.post('/api/projects/{project_id}/documents/{document_id}/versions', status_code=201)
    def create_document_version(project_id: int, document_id: int, user: User, file: Annotated[UploadFile, File()],
                                request_key: Annotated[str, Form()], expected_current_version: Annotated[int, Form(gt=0)],
                                accept_language: Annotated[str | None, Header()] = None):
        return upload_document(connect,project_id,user,file,request_key,document_id=document_id,expected_current_version=expected_current_version,
                               overview_language=language(accept_language))

    @app.patch('/api/projects/{project_id}/documents/{document_id}')
    def update_document(project_id: int, document_id: int, data: DocumentPatch, user: User):
        with connect() as db:
            project = require_document_mutation_access(db,project_id,user)
            allowed = db.execute('''SELECT id,access_level FROM project_documents WHERE project_id=%s AND id=%s
                AND archived_at IS NULL AND (created_by=%s OR %s) FOR UPDATE''',
                (project_id,document_id,user['id'],project['role']=='admin')).fetchone()
            if not allowed:
                if project['role'] != 'admin' and data.access_level == 'everyone':
                    # Preserve 404 for hidden/missing records, but give a clear
                    # policy denial for a document the caller can already see.
                    document_row(db, project_id, document_id, role=project['role'])
                    require_audience_change(project['role'], data.access_level)
                raise HTTPException(404, 'Document not found.')
            changes = data.model_dump(exclude_unset=True)
            if 'access_level' in changes:
                require_audience_change(project['role'], changes['access_level'], allowed['access_level'])
            if project['role'] != 'admin' and set(changes) != {'access_level'}:
                raise HTTPException(403, 'Project administrator access is required.')
            clear_share = ',shared_version_id=NULL' if 'access_level' in changes else ''
            db.execute('UPDATE project_documents SET '+','.join(k+'=%s' for k in changes)+clear_share+',updated_at=now() WHERE id=%s', (*changes.values(),document_id))
            return upload_response(db,project_id,document_id,project,user)

    @app.delete('/api/projects/{project_id}/documents/{document_id}', status_code=204)
    def archive_document(project_id: int, document_id: int, user: User):
        with connect() as db:
            project = require_document_access(db,project_id,user,write=True,lock=True)
            document_row(db,project_id,document_id,role=project['role'],lock=True)
            if project['role'] != 'admin':
                raise HTTPException(403, 'Project administrator access is required.')
            db.execute('UPDATE project_documents SET archived_at=now(),updated_at=now() WHERE id=%s', (document_id,))

    @app.get('/api/projects/{project_id}/documents/{document_id}/versions/{version_id}/download')
    def download_document(project_id: int, document_id: int, version_id: int, user: User, preview: bool = False):
        with connect() as db:
            project = document_access_module().read_project(db,project_id,user)
            doc = document_row(db,project_id,document_id,role=project['role'])
            if project['role'] == 'requester' and doc['current_version_id'] != version_id:
                raise HTTPException(404, 'Document version not found.')
            version = db.execute('SELECT filename,storage_key FROM document_versions WHERE document_id=%s AND id=%s', (document_id,version_id)).fetchone()
            if not version:
                raise HTTPException(404, 'Document version not found.')
        data = storage_module().get(version['storage_key'])
        # Permissions and lifecycle may have changed while the object was fetched.
        with connect() as db:
            project = document_access_module().read_project(db,project_id,user)
            doc = document_row(db,project_id,document_id,role=project['role'])
            if project['role'] == 'requester' and doc['current_version_id'] != version_id:
                raise HTTPException(404, 'Document version not found.')
            if not db.execute('SELECT 1 FROM document_versions WHERE document_id=%s AND id=%s', (document_id,version_id)).fetchone():
                raise HTTPException(404, 'Document version not found.')
        if preview:
            if __package__:
                from .wiki_images import validate_image
            else:
                from wiki_images import validate_image
            return Response(data, media_type=validate_image(data), headers={
                'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff',
                'Content-Security-Policy': "default-src 'none'; sandbox",
            })
        return Response(data,media_type='application/octet-stream',headers={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(version['filename'],safe=''), 'Cache-Control':'private, no-store', 'X-Content-Type-Options':'nosniff'})

    @app.put('/api/projects/{project_id}/documents/{document_id}/tasks/{task_id}', status_code=204)
    def link_document_task(project_id: int, document_id: int, task_id: int, user: User):
        with connect() as db:
            project = require_document_access(db,project_id,user,write=True)
            document_row(db,project_id,document_id,role=project['role'])
            if not db.execute('SELECT 1 FROM tasks WHERE project_id=%s AND id=%s', (project_id,task_id)).fetchone():
                raise HTTPException(404, 'Task not found.')
            db.execute('''INSERT INTO document_task_links(project_id,document_id,task_id,created_by)
                VALUES(%s,%s,%s,%s) ON CONFLICT(document_id,task_id) DO NOTHING''', (project_id,document_id,task_id,user['id']))

    @app.delete('/api/projects/{project_id}/documents/{document_id}/tasks/{task_id}', status_code=204)
    def unlink_document_task(project_id: int, document_id: int, task_id: int, user: User):
        with connect() as db:
            project = require_document_access(db,project_id,user,write=True)
            document_row(db,project_id,document_id,role=project['role'])
            if not db.execute('SELECT 1 FROM tasks WHERE project_id=%s AND id=%s', (project_id,task_id)).fetchone():
                raise HTTPException(404, 'Task not found.')
            db.execute('DELETE FROM document_task_links WHERE project_id=%s AND document_id=%s AND task_id=%s', (project_id,document_id,task_id))

    return list_documents
