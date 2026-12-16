"""Background extraction and permission-checked document passage search."""
import argparse
import hashlib
import json
import logging
import os
import secrets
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
    if finish_job(job, passages):
        try:
            if __package__:
                from . import document_semantic
            else:
                import document_semantic
            document_semantic.embed_passages(job['version_id'], passages, connect)
        except ImportError:
            pass
        except Exception:
            log.exception('Optional semantic indexing failed for version %s', job['version_id'])
    return True


def worker(once=False):
    if __package__:
        from .app import heartbeat
    else:
        from app import heartbeat
    last_cleanup = 0
    while True:
        if time.monotonic() - last_cleanup >= 60:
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
            last_cleanup = time.monotonic()
        if os.getenv('TASKLINE_DOCUMENTS_ENABLED', '').lower() == 'true':
            heartbeat("document_worker", 60)
        processed = process_one()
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
            return
        if not processed:
            time.sleep(3)


def install_document_search(app):
    if __package__:
        from .app import User
        from .document_access import read_project, visible_sql
    else:
        from app import User
        from document_access import read_project, visible_sql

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

    @app.get('/api/projects/{project_id}/documents/search')
    def search_documents(project_id: int, user: User, q: Annotated[str, Query(min_length=1, max_length=200)],
                         limit: Annotated[int, Query(ge=1, le=50)] = 20, task_id: int | None = Query(None, gt=0)):
        q = q.strip()
        if not q:
            raise HTTPException(422, 'Enter a search query.')
        with connect() as db:
            project = read_project(db, project_id, user)
            visibility = visible_sql(project['role'], d='d')
            indexed = db.execute("SELECT to_regclass('document_passages_content_trgm') IS NOT NULL AS available").fetchone()['available']
            params = {'project': project_id, 'task': task_id, 'q': q, 'limit': limit}
            if indexed:
                # PostgreSQL LIKE uses backslash as its default escape character.
                escaped = q.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
                params['pattern'] = '%' + escaped + '%'
                substring = 'lower(p.content) LIKE lower(%(pattern)s)'
            else:
                substring = 'position(lower(%(q)s) in lower(p.content))>0'

            # Separate metadata hits from passage hits so the latter can use both
            # GIN indexes. Both branches read the same authorized current versions.
            rows = db.execute(f"""WITH eligible AS (
                    SELECT d.id AS document_id,v.id AS version_id,d.title,v.filename,v.revision,
                           (position(lower(%(q)s) in lower(d.title))>0 OR
                            position(lower(%(q)s) in lower(v.filename))>0) AS metadata_match
                    FROM project_documents d JOIN document_versions v ON v.id=d.current_version_id
                    JOIN document_jobs j ON j.version_id=v.id AND j.status='ready'
                    WHERE d.project_id=%(project)s AND d.archived_at IS NULL AND ({visibility})
                    AND (%(task)s::bigint IS NULL OR EXISTS (SELECT 1 FROM document_task_links l
                         WHERE l.document_id=d.id AND l.task_id=%(task)s))
                ), hits AS (
                    SELECT e.*,p.ordinal,p.page,p.content FROM eligible e
                    JOIN document_passages p ON p.version_id=e.version_id WHERE e.metadata_match
                    UNION ALL
                    SELECT e.*,p.ordinal,p.page,p.content FROM eligible e
                    JOIN document_passages p ON p.version_id=e.version_id WHERE NOT e.metadata_match
                    AND ({substring} OR to_tsvector('simple',p.content) @@ plainto_tsquery('simple',%(q)s))
                )
                SELECT document_id,version_id,title,filename,revision,ordinal,page,content FROM hits
                ORDER BY metadata_match DESC,ts_rank_cd(to_tsvector('simple',content),plainto_tsquery('simple',%(q)s)) DESC,
                         document_id,ordinal LIMIT %(limit)s""", params).fetchall()
        results = [dict(row) for row in rows]
        try:
            if __package__:
                from . import document_semantic
            else:
                import document_semantic
            semantic = document_semantic.search_vector(project_id, q, limit, connect, role=project['role'], task_id=task_id)
        except ImportError:
            semantic = []
        except Exception:
            log.exception('Optional semantic search failed')
            semantic = []
        if semantic:
            # Reciprocal rank fusion rewards agreement while retaining either source's hits.
            scored = {}
            for group in (results, semantic):
                for index, row in enumerate(group):
                    row = dict(row)
                    key = (row['version_id'], row['ordinal'])
                    prior = scored.get(key, (0.0, row))
                    scored[key] = (prior[0] + 1 / (60 + index + 1), prior[1])
            results = [item[1] for item in sorted(scored.values(), key=lambda item: -item[0])]
        # Recheck permission, version and content after external vector service I/O.
        with connect() as db:
            project = read_project(db, project_id, user)
            visibility = visible_sql(project['role'], d='d')
            if results:
                valid = db.execute(f"""SELECT d.id AS document_id,v.id AS version_id,d.title,v.filename,v.revision,
                    p.ordinal,p.page,p.content FROM project_documents d
                  JOIN document_versions v ON v.id=d.current_version_id
                  JOIN document_jobs j ON j.version_id=v.id AND j.status='ready'
                  JOIN document_passages p ON p.version_id=v.id
                  WHERE d.project_id=%s AND d.archived_at IS NULL AND ({visibility})
                    AND (v.id,p.ordinal) IN (SELECT * FROM unnest(%s::bigint[],%s::int[]))
                    AND (%s::bigint IS NULL OR EXISTS (SELECT 1 FROM document_task_links l WHERE l.document_id=d.id AND l.task_id=%s))""",
                  (project_id, [r['version_id'] for r in results], [r['ordinal'] for r in results], task_id, task_id)).fetchall()
                allowed = {(r['document_id'], r['version_id'], r['ordinal']): dict(r) for r in valid}
                results = [allowed[(r['document_id'], r['version_id'], r['ordinal'])] for r in results
                           if (r['document_id'], r['version_id'], r['ordinal']) in allowed]
        return {'q': q, 'results': results[:limit]}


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
    parser.add_argument('command', choices=['worker'])
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args()
    worker(args.once)


if __name__ == '__main__':
    main()
