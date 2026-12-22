"""Optional project document embeddings. PostgreSQL owns both ACLs and passage text."""
import argparse
import json
import logging
import math
import os
import secrets
import sys
import time

import httpx
import psycopg


LOG = logging.getLogger(__name__)
LEASE = "30 minutes"
# While the provider or its setup is unavailable, this process leaves every document alone until then.
_paused_until = 0.0
_outages = 0


class NotInitialized(RuntimeError):
    pass


SCHEMA = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS document_embeddings (
    version_id bigint NOT NULL,
    ordinal integer NOT NULL,
    model text NOT NULL,
    dimensions integer NOT NULL,
    embedding vector NOT NULL,
    PRIMARY KEY (version_id, ordinal, model, dimensions),
    FOREIGN KEY (version_id, ordinal) REFERENCES document_passages(version_id,ordinal) ON DELETE CASCADE,
    CHECK (vector_dims(embedding) = dimensions)
);
"""


def wanted():
    """Whether semantic search is switched on, even if the rest of its configuration is wrong."""
    return (all(os.getenv(key, "").lower() == "true" for key in ("TASKLINE_DOCUMENTS_ENABLED", "TASKLINE_DOCUMENT_MODEL_ENABLED"))
            and bool(os.getenv("TASKLINE_DOCUMENT_EMBEDDINGS_MODEL", "").strip()))


def _configuration():
    if not wanted():
        return None
    model = os.getenv("TASKLINE_DOCUMENT_EMBEDDINGS_MODEL", "").strip()
    dimensions = int(os.getenv("TASKLINE_DOCUMENT_EMBEDDINGS_DIMENSIONS", "0"))
    if not 1 <= dimensions <= 16000:
        raise ValueError("Set TASKLINE_DOCUMENT_EMBEDDINGS_DIMENSIONS to the model's output dimension")
    return model, dimensions


def _vectors(texts, model, dimensions):
    key = os.getenv("OPENAI_API_KEY")
    url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/") + "/embeddings"
    response = httpx.post(url, json={"model": model, "input": texts},
                          headers={"Authorization": f"Bearer {key}"} if key else {}, timeout=20)
    response.raise_for_status()
    rows = sorted(response.json()["data"], key=lambda row: row["index"])
    if [row["index"] for row in rows] != list(range(len(texts))):
        raise ValueError("Incomplete embedding response")
    vectors = []
    for row in rows:
        values = row["embedding"]
        if (not isinstance(values, list) or len(values) != dimensions or
                not all(type(x) in (int, float) and math.isfinite(x) for x in values) or not any(values)):
            raise ValueError("Invalid embedding vector")
        vectors.append(json.dumps(values, allow_nan=False))
    return vectors


def _installed(db):
    return db.execute("SELECT to_regclass('document_embeddings') IS NOT NULL AS installed").fetchone()["installed"]


def _current(db, version_id, *, lock=False):
    return db.execute("""SELECT d.id FROM project_documents d JOIN projects p ON p.id=d.project_id
                         WHERE d.current_version_id=%s AND d.archived_at IS NULL
                           AND p.archived_at IS NULL AND p.documents_enabled""" +
                      (' FOR SHARE OF p, d' if lock else ''),
                      (version_id,)).fetchone() is not None


def embed_passages(version_id, passages, connect):
    """Index one version. False when it no longer applies (disabled, archived or superseded)."""
    config = _configuration()
    if not config:
        return False
    if not passages:
        return True
    model, dimensions = config
    with connect() as db:
        if not _installed(db):
            raise NotInitialized("Run document_semantic.py init before indexing embeddings")
        if not _current(db, version_id):
            return False
    # Publish vectors only after every batch succeeded, leaving the prior index usable on error.
    records = []
    for start in range(0, len(passages), 16):
        with connect() as db:
            if _configuration() != config or not _current(db, version_id):
                return False
        batch = passages[start:start + 16]
        vectors = _vectors([p["content"] for p in batch], model, dimensions)
        records.extend((version_id, p["ordinal"], model, dimensions, vec) for p, vec in zip(batch, vectors))
    with connect() as db:
        if _configuration() == config and _current(db, version_id, lock=True):
            with db.cursor() as cursor:
                cursor.executemany("""INSERT INTO document_embeddings(version_id,ordinal,model,dimensions,embedding)
                                      VALUES(%s,%s,%s,%s,%s::vector)
                                      ON CONFLICT(version_id,ordinal,model,dimensions)
                                      DO UPDATE SET embedding=excluded.embedding""", records)
            return True
    return False


ACTIVE = """FROM document_versions v JOIN project_documents d ON d.current_version_id=v.id
    JOIN projects p ON p.id=d.project_id JOIN document_jobs j ON j.version_id=v.id AND j.status='ready'
    WHERE d.archived_at IS NULL AND p.archived_at IS NULL AND p.documents_enabled"""


def enqueue(db, version_id=None):
    """Leave embedding work in the caller's transaction, for one version or for every active document."""
    if wanted():
        source = f"SELECT v.id {ACTIVE}" if version_id is None else "VALUES(%(id)s::bigint)"
        db.execute(f"""INSERT INTO document_semantic_jobs(version_id) {source}
            ON CONFLICT(version_id) DO UPDATE SET status='pending',attempts=0,claim_token=NULL,available_at=now(),
                error=NULL,updated_at=now()""", {"id": version_id})


def _failure(error):
    """A code for the failure, and whether it affects every document rather than this one."""
    if isinstance(error, NotInitialized):
        return "not_initialized", True
    if isinstance(error, httpx.HTTPStatusError):
        code = error.response.status_code
        return f"provider_http_{code}", code in (401, 402, 403, 404, 408, 429) or code >= 500
    if isinstance(error, httpx.HTTPError):
        return "provider_unavailable", True
    return "embedding_failed", False


def process_one(connect):
    """Embed the next waiting document. True when the queue moved on, False when there is nothing to do now."""
    global _paused_until, _outages
    if not wanted() or time.monotonic() < _paused_until:
        return False
    token = secrets.token_urlsafe(16)
    with connect() as db:
        job = db.execute(f"""UPDATE document_semantic_jobs s SET status='processing',attempts=s.attempts+1,claim_token=%s,
                available_at=now()+interval '{LEASE}',updated_at=now()
            WHERE s.version_id=(SELECT q.version_id FROM document_semantic_jobs q WHERE q.status<>'done' AND q.available_at<=now()
                AND EXISTS (SELECT 1 {ACTIVE} AND v.id=q.version_id)
                ORDER BY q.available_at,q.version_id FOR UPDATE SKIP LOCKED LIMIT 1)
            RETURNING s.version_id,s.attempts""", (token,)).fetchone()
        if not job:
            return False
        passages = db.execute("SELECT ordinal,content FROM document_passages WHERE version_id=%s ORDER BY ordinal",
                              (job["version_id"],)).fetchall()
    error, everyone = None, False
    try:
        done = embed_passages(job["version_id"], passages, connect)
    except Exception as failure:
        done = False
        error, everyone = _failure(failure)
        # A traceback only for failures without a clear cause. Never log the text sent to the provider.
        LOG.warning("Semantic indexing failed for version %s (attempt %s): %s; it will be retried",
                    job["version_id"], job["attempts"], error, exc_info=error == "embedding_failed")
    # An outage is retried at least hourly, a document the provider keeps refusing at least daily.
    minutes = min(60 if everyone else 1440, 2 ** min(job["attempts"] - 1, 11)) if error else 1
    with connect() as db:
        # The token no longer matches when the document was queued again meanwhile; that work then stays queued.
        db.execute("""UPDATE document_semantic_jobs SET status=%s,claim_token=NULL,error=%s,
                available_at=now()+make_interval(mins=>%s),updated_at=now() WHERE version_id=%s AND claim_token=%s""",
                   ("done" if done else "pending", error, minutes, job["version_id"], token))
    if everyone:
        _outages += 1
        _paused_until = time.monotonic() + 60 * min(15, 2 ** min(_outages - 1, 4))
        return False
    _outages = 0
    return True


def search_vector(project_id, query, limit, connect, *, role, task_id=None, user_id=None, errors=None):
    """Called after authorization; caller rechecks access before returning fused results."""
    try:
        config = _configuration()
        if not config:
            return []
        model, dimensions = config
        with connect() as db:
            if (not _installed(db) or _configuration() != config or not db.execute(
                    'SELECT 1 FROM projects WHERE id=%s AND documents_enabled', (project_id,)).fetchone()):
                return []
        vector, = _vectors([query], model, dimensions)
        if __package__:
            from .document_access import linked_task_params, linked_task_sql, visible_sql
        else:
            from document_access import linked_task_params, linked_task_sql, visible_sql
        visibility = visible_sql(role, d='d')
        with connect() as db:
            return db.execute(f"""SELECT d.id AS document_id,d.title,v.id AS version_id,v.filename,v.revision,
                    c.ordinal,c.page,c.content FROM project_documents d
                    JOIN projects pr ON pr.id=d.project_id AND pr.documents_enabled
                    JOIN document_versions v ON v.id=d.current_version_id
                    JOIN document_jobs j ON j.version_id=v.id AND j.status='ready'
                    JOIN document_passages c ON c.version_id=v.id
                    JOIN document_embeddings e ON (e.version_id,e.ordinal)=(c.version_id,c.ordinal)
                    WHERE d.project_id=%s AND d.archived_at IS NULL AND ({visibility}) AND e.model=%s AND e.dimensions=%s
                    AND {linked_task_sql(role)}
                    ORDER BY e.embedding <=> %s::vector, d.id,c.ordinal LIMIT %s""",
                              (project_id, model, dimensions, *linked_task_params(role, task_id, user_id), vector, limit)).fetchall()
    except (ValueError, KeyError, TypeError, httpx.HTTPError, psycopg.Error):
        if errors is not None:
            errors.append("semantic")
        LOG.warning("Semantic document search unavailable; using lexical matches")
        return []


def queue_status(db):
    """Counts for active documents, in the form of the other document queues. Failed work is retried."""
    return db.execute(f"""SELECT count(*) FILTER (WHERE s.status='pending' AND s.error IS NULL) AS pending,
            count(*) FILTER (WHERE s.status='processing') AS running,
            count(*) FILTER (WHERE s.status='pending' AND s.error IS NOT NULL) AS failed,
            max(s.updated_at) FILTER (WHERE s.status='done') AS last_success_at
        FROM document_semantic_jobs s WHERE EXISTS (SELECT 1 {ACTIVE} AND v.id=s.version_id)""").fetchone()


def main():
    from app import connect
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["init", "reindex"])
    command = parser.parse_args().command
    if command == "init":
        with connect() as db:
            db.execute(SCHEMA)
        return
    if not _configuration():
        parser.error("Enable document processing and configure the embedding model first")
    with connect() as db:
        enqueue(db)
    while process_one(connect):
        pass
    with connect() as db:
        left = queue_status(db)
    waiting = left["pending"] + left["running"] + left["failed"]
    if waiting:
        sys.exit(f"{waiting} document(s) are not indexed yet ({left['failed']} failed). The document worker keeps retrying; see the log for the cause.")
    print("Semantic index is complete.")


if __name__ == "__main__":
    main()
