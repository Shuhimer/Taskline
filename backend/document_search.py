"""Background extraction and permission-checked document passage search."""
import argparse
import hashlib
import json
import logging
import os
import secrets
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Annotated

from fastapi import HTTPException, Query

def connect():
    if __package__:
        from .app import connect as app_connect
    else:
        from app import connect as app_connect
    return app_connect()


MAX_BYTES = 10 * 1024 * 1024
log = logging.getLogger(__name__)


class ProcessingError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def claim_job():
    token = secrets.token_urlsafe(32)
    with connect() as db:
        db.execute("""UPDATE document_jobs SET status='failed', error='processing_interrupted',
                   claim_token=NULL, lease_until=NULL, updated_at=now()
                   WHERE status='processing' AND lease_until < now() AND attempt>=3""")
        job = db.execute("""SELECT j.version_id, j.attempt, j.overview_language, v.storage_key, v.filename, v.sha256, v.revision,
                d.id AS document_id, d.project_id
            FROM document_jobs j JOIN document_versions v ON v.id=j.version_id
            JOIN project_documents d ON d.id=v.document_id
            JOIN projects pr ON pr.id=d.project_id
            WHERE pr.documents_enabled AND d.archived_at IS NULL AND d.current_version_id=v.id AND
              ((j.status='pending' AND j.updated_at<=now()) OR (j.status='processing' AND j.lease_until < now())) AND j.attempt<3
            ORDER BY j.updated_at, j.version_id FOR UPDATE OF j SKIP LOCKED LIMIT 1""").fetchone()
        if not job:
            return None
        db.execute("""UPDATE document_jobs SET status='processing', attempt=attempt+1, claim_token=%s,
                   lease_until=now()+interval '5 minutes', error=NULL, updated_at=now() WHERE version_id=%s""",
                   (token, job['version_id']))
    return dict(job, claim_token=token, attempt=job['attempt'] + 1)


def extract_bounded(filename, data):
    if not isinstance(data, bytes) or len(data) > MAX_BYTES or not data:
        raise ProcessingError('extraction_limit' if isinstance(data, bytes) and len(data) > MAX_BYTES else 'invalid_document')
    def limits():
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_CPU, (20, 20))
        resource.setrlimit(resource.RLIMIT_FSIZE, (4 * 1024 * 1024, 4 * 1024 * 1024))
    try:
        result = subprocess.run([sys.executable, str(Path(__file__).with_name('document_extract.py')), filename],
                                input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=30, check=False, preexec_fn=limits)
    except subprocess.TimeoutExpired:
        raise ProcessingError('extraction_limit') from None
    if result.returncode < 0 or len(result.stdout) > 4 * 1024 * 1024:
        raise ProcessingError('extraction_limit')
    try:
        output = json.loads(result.stdout)
    except (ValueError, UnicodeDecodeError):
        raise ProcessingError('invalid_document') from None
    if result.returncode:
        valid_codes = {'no_text', 'unsupported_format', 'invalid_document', 'extraction_limit'}
        code = output.get('error') if isinstance(output, dict) else None
        raise ProcessingError(code if code in valid_codes else 'invalid_document')
    if not isinstance(output, list):
        raise ProcessingError('invalid_document')
    return output


def finish_job(job, passages=None, retry=False, error_code="invalid_document"):
    with connect() as db:
        # Serialize publication with changes to the project's processing setting.
        project = db.execute('SELECT documents_enabled FROM projects WHERE id=%s FOR UPDATE',
                             (job['project_id'],)).fetchone()
        current = db.execute("""SELECT j.version_id, d.current_version_id, d.archived_at FROM document_jobs j
            JOIN document_versions v ON v.id=j.version_id JOIN project_documents d ON d.id=v.document_id
            WHERE j.version_id=%s AND j.status='processing' AND j.claim_token=%s AND j.lease_until>now()
            FOR UPDATE OF j, d""", (job['version_id'], job['claim_token'])).fetchone()
        if not current:
            return False
        if not project or not project['documents_enabled'] or os.getenv('TASKLINE_DOCUMENTS_ENABLED', '').lower() != 'true':
            db.execute("""UPDATE document_jobs SET status='pending', attempt=GREATEST(attempt-1,0),
                       claim_token=NULL, lease_until=NULL, error=NULL, updated_at=now() WHERE version_id=%s""",
                       (job['version_id'],))
            return False
        if current['archived_at'] is not None or current['current_version_id'] != job['version_id']:
            passages = None
            error_code = 'superseded'
        if passages is None:
            retry = retry and job['attempt'] < 3 and current['archived_at'] is None and current['current_version_id'] == job['version_id']
            db.execute("""UPDATE document_jobs SET status=%s, error=%s, claim_token=NULL, lease_until=NULL,
                       updated_at=now() + (%s * interval '1 second') WHERE version_id=%s""",
                       ('pending' if retry else 'failed', error_code,
                        2 ** job['attempt'] if retry else 0, job['version_id']))
            return False
        db.execute('DELETE FROM document_passages WHERE version_id=%s', (job['version_id'],))
        with db.cursor() as cur:
            cur.executemany('INSERT INTO document_passages(version_id,ordinal,page,content) VALUES (%s,%s,%s,%s)',
                            [(job['version_id'], p['ordinal'], p['page'], p['content']) for p in passages])
        db.execute("""UPDATE document_jobs SET status='ready', claim_token=NULL, lease_until=NULL,
                   error=NULL, updated_at=now() WHERE version_id=%s""", (job['version_id'],))
        if __package__:
            from . import document_semantic
        else:
            import document_semantic
        document_semantic.enqueue(db, job['version_id'])
        try:
            if __package__:
                from . import document_wiki
            else:
                import document_wiki
        except ImportError:
            document_wiki = None
        if document_wiki:
            document_wiki.enqueue_document(db, job['project_id'], job['document_id'], job['revision'], job['overview_language'])
    return True


def process_one():
    if os.getenv('TASKLINE_DOCUMENTS_ENABLED', '').lower() != 'true':
        return False
    job = claim_job()
    if not job:
        return False
    try:
        if __package__:
            from . import document_storage
        else:
            import document_storage
        try:
            data = document_storage.get(job['storage_key'])
        except Exception:
            log.warning('Document storage temporarily unavailable for version %s', job['version_id'])
            finish_job(job, retry=True, error_code='storage_unavailable')
            return True
        if hashlib.sha256(data).hexdigest() != job['sha256']:
            raise ProcessingError('integrity_error')
        passages = extract_bounded(job['filename'], data)
    except ProcessingError as error:
        log.warning('Document extraction failed for version %s: %s', job['version_id'], error.code)
        finish_job(job, error_code=error.code)
        return True
    except Exception:
        log.warning('Document extraction failed for version %s', job['version_id'])
        finish_job(job, error_code='invalid_document')
        return True
    finish_job(job, passages)
    return True


def retry_delay(failures):
    """Seconds to wait after consecutive failures: 2, 4, 8 ... capped at one minute."""
    return min(60, 2 ** min(failures, 6))


_stop = False


def request_stop(*_):
    """Signal handler: finish the current job, then leave the loop. Python as PID 1 would otherwise ignore SIGTERM."""
    global _stop
    _stop = True


def pause(seconds):
    """Sleep in short steps so a stop request is noticed within a second."""
    until = time.monotonic() + seconds
    while not _stop and (left := until - time.monotonic()) > 0:
        time.sleep(min(1, left))


def health():
    """Exit status for the container health check: did the worker report within the expected time?"""
    if __package__:
        from . import ops
    else:
        import ops
    if "document_worker" not in ops.optional_jobs():
        return 0
    with connect() as db:
        fresh = db.execute("SELECT 1 FROM job_heartbeats WHERE name='document_worker' AND last_success_at > now()-interval '5 minutes'").fetchone()
    return 0 if fresh else 1


def worker(once=False):
    if __package__:
        from .app import heartbeat
    else:
        from app import heartbeat
    last_cleanup = None
    failures = 0
    enabled = os.getenv('TASKLINE_DOCUMENTS_ENABLED', '').lower() == 'true'
    cleanup_only = not enabled and os.getenv('TASKLINE_ATTACHMENTS_EXTERNAL', '').lower() == 'true'
    while not _stop:
        if last_cleanup is None or time.monotonic() - last_cleanup >= 60:
            try:
                if __package__:
                    from .wiki_images import cleanup_wiki_images
                    from .documents import cleanup_document_storage
                else:
                    from wiki_images import cleanup_wiki_images
                    from documents import cleanup_document_storage
                cleanup_wiki_images()
                cleanup_document_storage()
            except Exception:
                log.exception('Document storage cleanup failed')
                if cleanup_only:
                    heartbeat("document_worker", 60, "storage cleanup failed")
                if once:
                    raise
            else:
                if cleanup_only:
                    heartbeat("document_worker", 60)
            last_cleanup = time.monotonic()
        if cleanup_only:
            # Report only real cleanup passes when there is no indexing queue.
            if once:
                return
            pause(60)
            continue
        try:
            processed = process_one()
        except Exception:
            # Usually the database is briefly unreachable. Keep the worker alive, back off and report it.
            failures += 1
            log.exception('Document job processing failed (attempt %s); retrying', failures)
            if enabled:
                heartbeat("document_worker", 60, "document job processing failed")
            if once:
                raise
            pause(retry_delay(failures))
            continue
        failures = 0
        if enabled:
            heartbeat("document_worker", 60)
        if _stop:
            return
        if not processed:
            try:
                if __package__:
                    from . import document_wiki
                else:
                    import document_wiki
                processed = document_wiki.process_one()
            except ImportError:
                pass
            except Exception:
                log.exception('Wiki indexing failed')
                if once:
                    raise
        if _stop:
            return
        try:
            if __package__:
                from . import document_semantic
            else:
                import document_semantic
            processed = document_semantic.process_one(connect) or processed
        except Exception:
            log.exception('Semantic indexing failed')
            if once:
                raise
        if _stop:
            return
        try:
            if __package__:
                from . import document_recommendations
            else:
                import document_recommendations
            processed = document_recommendations.process_one() or processed
        except ImportError:
            pass
        except Exception:
            log.exception('Document access recommendation failed')
            if once:
                raise
        if once:
            return
        if not processed:
            pause(3)


def install_document_search(app):
    if __package__:
        from .app import User
        from .document_access import linked_task_sql, read_project, visible_sql
        from .document_wiki import inaccessible
    else:
        from app import User
        from document_access import linked_task_sql, read_project, visible_sql
        from document_wiki import inaccessible

    @app.get('/api/projects/{project_id}/documents/recent')
    def recent_documents(project_id: int, user: User, limit: Annotated[int, Query(ge=1, le=10)] = 5):
        """Find recent uploads without a search term. Return one citable preview per ready document."""
        with connect() as db:
            project = read_project(db, project_id, user)
            visibility = visible_sql(project['role'])
            return db.execute(f"""WITH visible AS (
                    SELECT d.id AS document_id,d.title,v.id AS version_id,v.filename,v.revision,
                           j.status,j.error,v.created_at
                    FROM project_documents d JOIN document_versions v ON v.id=d.current_version_id
                    JOIN document_jobs j ON j.version_id=v.id
                    WHERE d.project_id=%s AND d.archived_at IS NULL AND ({visibility})
                ), previews AS (
                    SELECT v.document_id,v.title,v.version_id,v.filename,v.revision,p.ordinal,p.page,
                           left(p.content,600) AS content
                    FROM visible v JOIN LATERAL (
                        SELECT ordinal,page,content FROM document_passages WHERE version_id=v.version_id
                        ORDER BY ordinal LIMIT 1
                    ) p ON true
                    WHERE v.status='ready' ORDER BY v.created_at DESC,v.version_id DESC LIMIT %s
                )
                SELECT count(*) FILTER (WHERE status IN ('pending','processing')) AS pending_count,
                       count(*) FILTER (WHERE status='failed' AND error IS DISTINCT FROM 'unsupported_format') AS failed_count,
                       count(*) FILTER (WHERE error='unsupported_format') AS storage_only_count,
                       coalesce((SELECT json_agg(previews) FROM previews),'[]') AS results
                FROM visible""", (project_id, limit)).fetchone()

    def passage_search(project_id, user, q, limit, offset, task_id, errors=None):
        with connect() as db:
            project = read_project(db, project_id, user)
        try:
            if __package__:
                from . import document_semantic
            else:
                import document_semantic
            # Keep the candidate window independent of page size and offset.
            semantic = document_semantic.search_vector(project_id, q, 100, connect, role=project['role'],
                                                       task_id=task_id, user_id=user['id'], errors=errors)
        except Exception:
            if errors is not None:
                errors.append('semantic')
            log.exception('Optional semantic search failed')
            semantic = []

        # Reauthorize after network I/O. Never return text from the candidate set.
        with connect() as db:
            project = read_project(db, project_id, user)
            visibility = visible_sql(project['role'])
            linked = linked_task_sql(project['role'], '%(task)s', '%(actor)s')
            indexed = db.execute("SELECT to_regclass('document_passages_content_trgm') IS NOT NULL AS available").fetchone()['available']
            params = {'project': project_id, 'task': task_id, 'actor': user['id'], 'q': q, 'limit': limit,
                      'offset': offset, 'versions': [r['version_id'] for r in semantic],
                      'ordinals': [r['ordinal'] for r in semantic]}
            if indexed:
                escaped = q.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
                params['pattern'] = '%' + escaped + '%'
                substring = 'lower(p.content) LIKE lower(%(pattern)s)'
            else:
                substring = 'position(lower(%(q)s) in lower(p.content))>0'

            # Both metadata and full-text branches share the authorized current versions.
            sql = f"""WITH eligible AS (
                    SELECT d.id AS document_id,v.id AS version_id,d.title,v.filename,v.revision,
                           (position(lower(%(q)s) in lower(d.title))>0 OR
                            position(lower(%(q)s) in lower(v.filename))>0) AS metadata_match
                    FROM project_documents d JOIN document_versions v ON v.id=d.current_version_id
                    JOIN document_jobs j ON j.version_id=v.id AND j.status='ready'
                    WHERE d.project_id=%(project)s AND d.archived_at IS NULL AND ({visibility}) AND {linked}
                ), hits AS (
                    SELECT e.*,p.ordinal,p.page,p.content FROM eligible e
                    JOIN document_passages p ON p.version_id=e.version_id WHERE e.metadata_match
                    UNION ALL
                    SELECT e.*,p.ordinal,p.page,p.content FROM eligible e
                    JOIN document_passages p ON p.version_id=e.version_id WHERE NOT e.metadata_match
                    AND ({substring} OR to_tsvector('simple',p.content) @@ plainto_tsquery('simple',%(q)s))
                )"""
            order = """metadata_match DESC,ts_rank_cd(to_tsvector('simple',content),plainto_tsquery('simple',%(q)s)) DESC,
                       document_id,ordinal"""
            if semantic:
                # Fuse before pagination, deduplicating by the immutable passage key.
                sql += f""", lexical AS (
                      SELECT version_id,ordinal,row_number() OVER (ORDER BY {order}) AS lex FROM hits
                    ), semantic AS (
                      SELECT version_id,ordinal,min(rank) AS vec
                      FROM unnest(%(versions)s::bigint[],%(ordinals)s::int[]) WITH ORDINALITY AS v(version_id,ordinal,rank)
                      GROUP BY version_id,ordinal
                    ), scores AS (
                      SELECT version_id,ordinal,coalesce(1.0/(60+lex),0)+coalesce(1.0/(60+vec),0) AS score
                      FROM lexical FULL JOIN semantic USING (version_id,ordinal)
                    )
                    SELECT e.document_id,e.version_id,e.title,e.filename,e.revision,p.ordinal,p.page,p.content
                    FROM scores s JOIN eligible e USING(version_id)
                    JOIN document_passages p ON (p.version_id,p.ordinal)=(s.version_id,s.ordinal)
                    ORDER BY score DESC,e.document_id,p.ordinal"""
            else:
                sql += f""" SELECT document_id,version_id,title,filename,revision,ordinal,page,content FROM hits
                            ORDER BY {order}"""
            return db.execute(sql + " LIMIT %(limit)s OFFSET %(offset)s", params).fetchall()

    @app.get('/api/projects/{project_id}/documents/search')
    def search_documents(project_id: int, user: User, q: Annotated[str, Query(min_length=1, max_length=200)],
                         limit: Annotated[int, Query(ge=1, le=50)] = 20, task_id: int | None = Query(None, gt=0)):
        q = q.strip()
        if not q:
            raise HTTPException(422, 'Enter a search query.')
        return {'q': q, 'results': passage_search(project_id, user, q, limit, 0, task_id)}

    @app.get('/api/projects/{project_id}/documents/knowledge-search')
    def search_knowledge(project_id: int, user: User, q: Annotated[str, Query(min_length=1, max_length=200)],
                         limit: Annotated[int, Query(ge=1, le=50)] = 20,
                         offset: Annotated[int, Query(ge=0, le=2147483647)] = 0,
                         task_id: Annotated[int | None, Query(gt=0)] = None):
        """Find visible passages, published wiki pages and the published overview. A task filter restricts results to linked documents."""
        q = q.strip()
        if not q:
            raise HTTPException(422, 'Enter a search query.')
        errors = []
        try:
            passages = passage_search(project_id, user, q, limit + 1, offset, task_id, errors)
        except HTTPException:
            raise
        except Exception:
            log.exception('Document search unavailable')
            errors.append('documents')
            passages = []
        pages, overview = [], None
        with connect() as db:
            role = read_project(db, project_id, user)['role']
            if task_id is None:
                try:
                    with db.transaction():
                        pages = db.execute("""SELECT id,author_name,published_revision AS revision,
                            published_title AS title,published_visibility AS visibility,published_at,
                            published_editor_name AS editor_name,published_edited_at AS edited_at,
                            published_publisher_name AS publisher_name
                            FROM wiki_pages WHERE project_id=%s AND archived_at IS NULL AND published_revision>0
                            AND (%s='admin' OR published_visibility='everyone'
                                OR (%s IN ('developer','viewer') AND published_visibility='members'))
                            AND (strpos(lower(published_title),lower(%s))>0 OR strpos(lower(published_body),lower(%s))>0)
                            ORDER BY id DESC LIMIT %s OFFSET %s""",
                            (project_id, role, role, q, q, limit+1, offset)).fetchall()
                except Exception:
                    log.exception('Wiki search unavailable')
                    errors.append('wiki')
                if offset == 0 and role in ('admin', 'developer', 'viewer'):
                    try:
                        with db.transaction():
                            row = db.execute("""SELECT published_revision,published_title,published_dependencies,published_citations
                                FROM project_wiki WHERE project_id=%s AND status='published'
                                AND (strpos(lower(published_title),lower(%s))>0 OR strpos(lower(published_body),lower(%s))>0)""",
                                (project_id, q, q)).fetchone()
                            if row and not inaccessible(db, project_id, row['published_dependencies'], row['published_citations'], role):
                                overview = {'page_id': project_id, 'title': row['published_title'], 'revision': row['published_revision']}
                    except Exception:
                        log.exception('Overview search unavailable')
                        errors.append('overview')
        return {'passages': passages[:limit], 'pages': pages[:limit], 'overview': overview,
                'has_more': max(len(passages), len(pages)) > limit, 'errors': errors}

    @app.get('/api/projects/{project_id}/documents/{document_id}/passages')
    def read_document_passages(project_id: int, document_id: int, user: User,
                               offset: Annotated[int, Query(ge=0)] = 0,
                               limit: Annotated[int, Query(ge=1, le=100)] = 25,
                               revision: Annotated[int | None, Query(gt=0)] = None):
        with connect() as db:
            project = read_project(db, project_id, user)
            visibility = visible_sql(project['role'], d='d')
            historical = "AND v.id=d.current_version_id" if project['role'] == 'requester' else ""
            document = db.execute(f"""SELECT d.id AS document_id,d.title,v.id AS version_id,v.filename,v.revision,j.status
                FROM project_documents d JOIN document_versions v ON v.document_id=d.id
                LEFT JOIN document_jobs j ON j.version_id=v.id
                WHERE d.project_id=%s AND d.id=%s AND d.archived_at IS NULL AND ({visibility}) {historical}
                  AND ((%s::int IS NULL AND v.id=d.current_version_id) OR v.revision=%s)""",
                (project_id, document_id, revision, revision)).fetchone()
            if not document:
                raise HTTPException(404, 'Document not found.')
            if document['status'] != 'ready':
                raise HTTPException(409, 'Document is not ready for search.')
            rows = db.execute('SELECT ordinal,page,content FROM document_passages WHERE version_id=%s ORDER BY ordinal LIMIT %s OFFSET %s',
                              (document['version_id'], limit + 1, offset)).fetchall()
        return {k: document[k] for k in ('document_id','version_id','title','filename','revision')} | {
            'passages': rows[:limit], 'offset': offset, 'limit': limit, 'has_more': len(rows) > limit}


    @app.post('/api/projects/{project_id}/documents/{document_id}/versions/{version_id}/retry', status_code=202)
    def retry_document_index(project_id: int, document_id: int, version_id: int, user: User):
        with connect() as db:
            project = read_project(db, project_id, user)
            if project['role'] not in ('admin', 'developer'):
                raise HTTPException(403, 'Project developer access is required.')
            visibility = visible_sql(project['role'], d='d')
            version = db.execute(f"""SELECT v.id FROM document_versions v JOIN project_documents d ON d.id=v.document_id
                WHERE d.project_id=%s AND d.id=%s AND d.archived_at IS NULL AND ({visibility}) AND d.current_version_id=v.id AND v.id=%s""",
                (project_id, document_id, version_id)).fetchone()
            if not version:
                raise HTTPException(404, 'Document version not found.')
            job = db.execute("""UPDATE document_jobs SET status='pending', attempt=0, claim_token=NULL, lease_until=NULL,
                error=NULL, updated_at=now() WHERE version_id=%s AND status='failed' RETURNING version_id""", (version_id,)).fetchone()
            if not job:
                raise HTTPException(409, 'Only failed indexing jobs can be retried.')
        return {'status': 'pending'}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['worker', 'health'])
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args()
    if args.command == 'health':
        sys.exit(health())
    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    worker(args.once)


if __name__ == '__main__':
    main()
