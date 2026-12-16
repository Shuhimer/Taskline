"""Optional project document embeddings. PostgreSQL owns both ACLs and passage text."""
import argparse
import json
import logging
import math
import os

import httpx
import psycopg


LOG = logging.getLogger(__name__)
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


def _configuration():
    if not all(os.getenv(key, "").lower() == "true"
               for key in ("TASKLINE_DOCUMENTS_ENABLED", "TASKLINE_DOCUMENT_MODEL_ENABLED")):
        return None
    model = os.getenv("TASKLINE_DOCUMENT_EMBEDDINGS_MODEL", "").strip()
    if not model:
        return None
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
    config = _configuration()
    if not config or not passages:
        return
    model, dimensions = config
    with connect() as db:
        if not _installed(db):
            raise RuntimeError("Run document_semantic.py init before indexing embeddings")
        if not _current(db, version_id):
            return
    # Publish vectors only after every batch succeeded, leaving the prior index usable on error.
    records = []
    for start in range(0, len(passages), 16):
        with connect() as db:
            if _configuration() != config or not _current(db, version_id):
                return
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
        versions = db.execute("""SELECT current_version_id AS id FROM project_documents d JOIN projects p
            ON p.id=d.project_id WHERE d.archived_at IS NULL AND p.archived_at IS NULL
              AND p.documents_enabled AND d.current_version_id IS NOT NULL""").fetchall()
    for version in versions:
        with connect() as db:
            passages = db.execute("SELECT ordinal,content FROM document_passages WHERE version_id=%s ORDER BY ordinal",
                                  (version["id"],)).fetchall()
        embed_passages(version["id"], passages, connect)


if __name__ == "__main__":
    main()
