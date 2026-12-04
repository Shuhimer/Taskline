"""Exercise the optional embedding provider contract and PostgreSQL vector query."""
import os
import unittest
import uuid
from pathlib import Path
from unittest.mock import Mock, patch

import psycopg
from psycopg.rows import dict_row

from backend import document_semantic as semantic


class EmbeddingTest(unittest.TestCase):
    def test_provider_order_and_dimensions(self):
        response = Mock()
        response.json.return_value = {"data": [{"index": 1, "embedding": [0, 1]}, {"index": 0, "embedding": [1, 0]}]}
        with patch.object(semantic.httpx, "post", return_value=response):
            self.assertEqual(semantic._vectors(["first", "second"], "test", 2), ["[1, 0]", "[0, 1]"])
            with self.assertRaises(ValueError):
                semantic._vectors(["first", "second"], "test", 3)

    def test_disabled_processing_makes_no_provider_call(self):
        with patch.dict(os.environ, {"TASKLINE_DOCUMENT_MODEL_ENABLED": "false"}):
            self.assertEqual(semantic.search_vector(1, "private", 3, None), [])
            semantic.embed_passages(1, [{"ordinal": 0, "content": "private"}], None)


@unittest.skipUnless(os.getenv("TASKLINE_TEST_VECTOR_DATABASE_URL"), "requires disposable PostgreSQL with pgvector")
class VectorQueryTest(unittest.TestCase):
    def test_only_current_project_passages_are_ranked(self):
        url = os.environ["TASKLINE_TEST_VECTOR_DATABASE_URL"]
        schema = "semantic_" + uuid.uuid4().hex
        with psycopg.connect(url) as db:
            db.execute(f"CREATE SCHEMA {schema}")
        def cleanup():
            with psycopg.connect(url) as db:
                db.execute(f"DROP SCHEMA {schema} CASCADE")
        self.addCleanup(cleanup)
        def connect():
            return psycopg.connect(url, options=f"-c search_path={schema},public", row_factory=dict_row)
        with connect() as db:
            db.execute(Path(semantic.__file__).with_name("schema.sql").read_text())
            db.execute(semantic.SCHEMA)
            uid = db.execute("INSERT INTO users(name,email) VALUES('A','a@test.example') RETURNING id").fetchone()["id"]
            project_ids = []
            records = []
            for i in range(2):
                pid = db.execute("INSERT INTO projects(name) VALUES('Private') RETURNING id").fetchone()["id"]
                project_ids.append(pid)
                doc = db.execute("INSERT INTO project_documents(project_id,title,created_by) VALUES(%s,'Spec',%s) RETURNING id",
                                 (pid, uid)).fetchone()["id"]
                version = db.execute("""INSERT INTO document_versions(document_id,revision,storage_key,filename,content_type,
                    size_bytes,sha256,created_by) VALUES(%s,1,%s,'notes.txt','text/plain',5,%s,%s) RETURNING id""",
                                     (doc, f"test-{i}", "a"*64, uid)).fetchone()["id"]
                db.execute("UPDATE project_documents SET current_version_id=%s WHERE id=%s", (version, doc))
                db.execute("INSERT INTO document_passages(version_id,ordinal,content) VALUES(%s,1,'acceptance criteria')", (version,))
                records.append(version)
        config = {"TASKLINE_DOCUMENTS_ENABLED": "true", "TASKLINE_DOCUMENT_MODEL_ENABLED": "true",
                  "TASKLINE_DOCUMENT_EMBEDDINGS_MODEL": "sample", "TASKLINE_DOCUMENT_EMBEDDINGS_DIMENSIONS": "2"}
        with patch.dict(os.environ, config), patch.object(semantic, "_vectors", return_value=["[0.8,0.2]"]):
            for version in records:
                semantic.embed_passages(version, [{"ordinal": 1, "content": "acceptance criteria"}], connect)
            rows = semantic.search_vector(project_ids[0], "release conditions", 5, connect)
            self.assertEqual([r["version_id"] for r in rows], records[:1])
            self.assertEqual(semantic.search_vector(project_ids[0], "release conditions", 5, connect, task_id=999), [])
            with connect() as db:
                db.execute("UPDATE project_documents SET archived_at=now() WHERE current_version_id=%s", (records[0],))
            self.assertEqual(semantic.search_vector(project_ids[0], "release conditions", 5, connect), [])
