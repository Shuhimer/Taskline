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

    def test_visibility_is_applied_before_vector_limit(self):
        from backend import document_access
        db = Mock()
        db.execute.return_value.fetchall.return_value = []
        context = Mock()
        context.__enter__ = Mock(return_value=db)
        context.__exit__ = Mock(return_value=False)
        with patch.dict(os.environ, {'TASKLINE_DOCUMENTS_ENABLED': 'true',
                                     'TASKLINE_DOCUMENT_MODEL_ENABLED': 'true',
                                     'TASKLINE_DOCUMENT_EMBEDDINGS_MODEL': 'test',
                                     'TASKLINE_DOCUMENT_EMBEDDINGS_DIMENSIONS': '2'}), \
             patch.object(semantic, '_installed', return_value=True), \
             patch.object(semantic, '_vectors', return_value=['[1,0]']), \
             patch.object(document_access, 'visible_sql', return_value='d.shared_version_id=d.current_version_id'):
            semantic.search_vector(1, 'query', 5, lambda: context, role='guest')
        sql = db.execute.call_args.args[0]
        self.assertLess(sql.index('d.shared_version_id=d.current_version_id'), sql.index('ORDER BY'))
        self.assertIn("j.status='ready'", sql)

    def test_disabled_processing_makes_no_provider_call(self):
        with patch.dict(os.environ, {"TASKLINE_DOCUMENT_MODEL_ENABLED": "false"}):
            self.assertEqual(semantic.search_vector(1, "private", 3, None, role="developer"), [])
            semantic.embed_passages(1, [{"ordinal": 0, "content": "private"}], None)

    def test_disable_after_first_batch_prevents_further_egress_and_publication(self):
        config = {'TASKLINE_DOCUMENTS_ENABLED': 'true', 'TASKLINE_DOCUMENT_MODEL_ENABLED': 'true',
                  'TASKLINE_DOCUMENT_EMBEDDINGS_MODEL': 'test', 'TASKLINE_DOCUMENT_EMBEDDINGS_DIMENSIONS': '2'}
        db = Mock()
        context = Mock()
        context.__enter__ = Mock(return_value=db)
        context.__exit__ = Mock(return_value=False)
        passages = [{'ordinal': i, 'content': 'private'} for i in range(17)]
        def provider(texts, model, dimensions):
            os.environ['TASKLINE_DOCUMENTS_ENABLED'] = 'false'
            return ['[1,0]'] * len(texts)
        with patch.dict(os.environ, config), patch.object(semantic, '_installed', return_value=True), \
             patch.object(semantic, '_current', return_value=True), patch.object(semantic, '_vectors', side_effect=provider) as vectors:
            semantic.embed_passages(1, passages, lambda: context)
            self.assertEqual(vectors.call_count, 1)
            db.cursor.assert_not_called()

    def test_project_disabled_between_batches_prevents_second_call(self):
        config = {'TASKLINE_DOCUMENTS_ENABLED': 'true', 'TASKLINE_DOCUMENT_MODEL_ENABLED': 'true',
                  'TASKLINE_DOCUMENT_EMBEDDINGS_MODEL': 'test', 'TASKLINE_DOCUMENT_EMBEDDINGS_DIMENSIONS': '2'}
        db = Mock()
        context = Mock()
        context.__enter__ = Mock(return_value=db)
        context.__exit__ = Mock(return_value=False)
        passages = [{'ordinal': i, 'content': 'private'} for i in range(17)]
        with patch.dict(os.environ, config), patch.object(semantic, '_installed', return_value=True), \
             patch.object(semantic, '_current', side_effect=[True, True, False]), \
             patch.object(semantic, '_vectors', return_value=['[1,0]'] * 16) as vectors:
            semantic.embed_passages(1, passages, lambda: context)
            self.assertEqual(vectors.call_count, 1)
            db.cursor.assert_not_called()

    def test_disabled_project_does_not_send_search_query(self):
        config = {'TASKLINE_DOCUMENTS_ENABLED': 'true', 'TASKLINE_DOCUMENT_MODEL_ENABLED': 'true',
                  'TASKLINE_DOCUMENT_EMBEDDINGS_MODEL': 'test', 'TASKLINE_DOCUMENT_EMBEDDINGS_DIMENSIONS': '2'}
        db = Mock()
        db.execute.return_value.fetchone.return_value = None
        context = Mock()
        context.__enter__ = Mock(return_value=db)
        context.__exit__ = Mock(return_value=False)
        with patch.dict(os.environ, config), patch.object(semantic, '_installed', return_value=True), \
             patch.object(semantic, '_vectors') as vectors:
            self.assertEqual(semantic.search_vector(1, 'private', 3, lambda: context, role='developer'), [])
            vectors.assert_not_called()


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
                pid = db.execute("INSERT INTO projects(name,documents_enabled) VALUES('Private',true) RETURNING id").fetchone()["id"]
                project_ids.append(pid)
                doc = db.execute("INSERT INTO project_documents(project_id,title,created_by) VALUES(%s,'Spec',%s) RETURNING id",
                                 (pid, uid)).fetchone()["id"]
                version = db.execute("""INSERT INTO document_versions(document_id,revision,storage_key,filename,content_type,
                    size_bytes,sha256,created_by) VALUES(%s,1,%s,'notes.txt','text/plain',5,%s,%s) RETURNING id""",
                                     (doc, f"test-{i}", "a"*64, uid)).fetchone()["id"]
                db.execute("UPDATE project_documents SET current_version_id=%s WHERE id=%s", (version, doc))
                db.execute("INSERT INTO document_jobs(version_id,status) VALUES(%s,'ready')", (version,))
                db.execute("INSERT INTO document_passages(version_id,ordinal,content) VALUES(%s,1,'acceptance criteria')", (version,))
                records.append(version)
        config = {"TASKLINE_DOCUMENTS_ENABLED": "true", "TASKLINE_DOCUMENT_MODEL_ENABLED": "true",
                  "TASKLINE_DOCUMENT_EMBEDDINGS_MODEL": "sample", "TASKLINE_DOCUMENT_EMBEDDINGS_DIMENSIONS": "2"}
        with patch.dict(os.environ, config), patch.object(semantic, "_vectors", return_value=["[0.8,0.2]"]):
            for version in records:
                semantic.embed_passages(version, [{"ordinal": 1, "content": "acceptance criteria"}], connect)
            rows = semantic.search_vector(project_ids[0], "release conditions", 5, connect, role="developer")
            self.assertEqual([r["version_id"] for r in rows], records[:1])
            self.assertEqual(semantic.search_vector(project_ids[0], "release conditions", 5, connect, role="developer", task_id=999), [])
            with connect() as db:
                db.execute("UPDATE project_documents SET access_level='admin' WHERE current_version_id=%s", (records[0],))
                visible_doc = db.execute("INSERT INTO project_documents(project_id,title,created_by,access_level) VALUES(%s,'Public',%s,'everyone') RETURNING id", (project_ids[0], uid)).fetchone()['id']
                visible_version = db.execute("""INSERT INTO document_versions(document_id,revision,storage_key,filename,content_type,size_bytes,sha256,created_by)
                    VALUES(%s,1,'public-key','notes.txt','text/plain',5,%s,%s) RETURNING id""", (visible_doc, 'b'*64, uid)).fetchone()['id']
                db.execute('UPDATE project_documents SET current_version_id=%s WHERE id=%s', (visible_version, visible_doc))
                db.execute("INSERT INTO document_jobs(version_id,status) VALUES(%s,'ready')", (visible_version,))
                db.execute("INSERT INTO document_passages(version_id,ordinal,content) VALUES(%s,1,'acceptance criteria')", (visible_version,))
            semantic.embed_passages(visible_version, [{'ordinal': 1, 'content': 'acceptance criteria'}], connect)
            self.assertEqual([r['version_id'] for r in semantic.search_vector(project_ids[0], 'release conditions', 1, connect, role='requester')], [visible_version])
            self.assertEqual([r['version_id'] for r in semantic.search_vector(project_ids[0], 'release conditions', 1, connect, role='developer')], [visible_version])
            with connect() as db:
                db.execute("UPDATE project_documents SET archived_at=now() WHERE current_version_id=ANY(%s)", ([records[0],visible_version],))
            self.assertEqual(semantic.search_vector(project_ids[0], "release conditions", 5, connect, role="developer"), [])
            with connect() as db:
                self.assertFalse(semantic._current(db, visible_version))
                db.execute("UPDATE projects SET archived_at=now() WHERE id=%s", (project_ids[1],))
                self.assertFalse(semantic._current(db, records[1]))
