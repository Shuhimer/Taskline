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


class FailureTest(unittest.TestCase):
    def test_outages_are_told_apart_from_a_refused_document(self):
        def status(code):
            return semantic.httpx.HTTPStatusError('x', request=Mock(), response=Mock(status_code=code))
        for error, expected in ((status(429), ('provider_http_429', True)), (status(401), ('provider_http_401', True)),
                                (status(503), ('provider_http_503', True)), (status(400), ('provider_http_400', False)),
                                (semantic.httpx.ReadTimeout('x'), ('provider_unavailable', True)),
                                (semantic.NotInitialized('x'), ('not_initialized', True)),
                                (ValueError('Invalid embedding vector'), ('embedding_failed', False))):
            self.assertEqual(semantic._failure(error), expected)


@unittest.skipUnless(os.getenv("TASKLINE_TEST_DATABASE_URL") or os.getenv("TASKLINE_TEST_VECTOR_DATABASE_URL"), "requires PostgreSQL test database")
class RetryTest(unittest.TestCase):
    """The queue needs no pgvector: `embed_passages` is replaced, except in the end-to-end test."""

    def setUp(self):
        url = os.getenv("TASKLINE_TEST_VECTOR_DATABASE_URL") or os.environ["TASKLINE_TEST_DATABASE_URL"]
        schema = "semantic_" + uuid.uuid4().hex
        with psycopg.connect(url) as db:
            db.execute(f"CREATE SCHEMA {schema}")

        def cleanup():
            with psycopg.connect(url) as db:
                db.execute(f"DROP SCHEMA {schema} CASCADE")
        self.addCleanup(cleanup)
        self.connect = lambda: psycopg.connect(url, options=f"-c search_path={schema},public", row_factory=dict_row)
        config = patch.dict(os.environ, {"TASKLINE_DOCUMENTS_ENABLED": "true", "TASKLINE_DOCUMENT_MODEL_ENABLED": "true",
                                         "TASKLINE_DOCUMENT_EMBEDDINGS_MODEL": "sample", "TASKLINE_DOCUMENT_EMBEDDINGS_DIMENSIONS": "2"})
        config.start()
        self.addCleanup(config.stop)
        self.resume()
        self.addCleanup(self.resume)
        with self.connect() as db:
            db.execute(Path(semantic.__file__).with_name("schema.sql").read_text())
            self.user = db.execute("INSERT INTO users(name,email) VALUES('A','a@test.example') RETURNING id").fetchone()["id"]
            self.project = db.execute("INSERT INTO projects(name,documents_enabled) VALUES('P',true) RETURNING id").fetchone()["id"]
            self.versions = [self.document(db, n) for n in range(3)]

    def resume(self):
        semantic._paused_until, semantic._outages = 0.0, 0

    def document(self, db, n):
        doc = db.execute("INSERT INTO project_documents(project_id,title,created_by) VALUES(%s,'Spec',%s) RETURNING id",
                         (self.project, self.user)).fetchone()["id"]
        version = db.execute("""INSERT INTO document_versions(document_id,revision,storage_key,filename,content_type,size_bytes,sha256,created_by)
            VALUES(%s,1,%s,'n.txt','text/plain',5,%s,%s) RETURNING id""", (doc, f"key-{n}", "a" * 64, self.user)).fetchone()["id"]
        db.execute("UPDATE project_documents SET current_version_id=%s WHERE id=%s", (version, doc))
        db.execute("INSERT INTO document_jobs(version_id,status) VALUES(%s,'ready')", (version,))
        db.execute("INSERT INTO document_passages(version_id,ordinal,content) VALUES(%s,1,'text')", (version,))
        semantic.enqueue(db, version)
        return version

    def jobs(self):
        with self.connect() as db:
            return {r["version_id"]: r for r in db.execute("""SELECT version_id,status,attempts,error,claim_token,
                round(extract(epoch FROM available_at-now())/60)::int AS wait FROM document_semantic_jobs""").fetchall()}

    def due(self):
        self.resume()
        with self.connect() as db:
            db.execute("UPDATE document_semantic_jobs SET available_at=now() WHERE status<>'done'")

    def status(self):
        with self.connect() as db:
            row = semantic.queue_status(db)
        return row["pending"], row["running"], row["failed"], row["last_success_at"] is not None

    def test_an_outage_pauses_all_documents_and_everything_is_indexed_afterwards(self):
        outage = semantic.httpx.ConnectError("down")
        with patch.object(semantic, "embed_passages", side_effect=outage) as embed, self.assertLogs(semantic.LOG, "WARNING"):
            for _ in range(5):
                self.assertFalse(semantic.process_one(self.connect))
            self.assertEqual(embed.call_count, 1)
            self.assertEqual(self.status(), (2, 0, 1, False))
            for expected in (2, 4, 8, 16, 32, 60, 60):
                self.due()
                with self.connect() as db:  # keep one document first in line
                    db.execute("UPDATE document_semantic_jobs SET available_at=now()+interval '1 day' WHERE version_id<>%s", (self.versions[0],))
                semantic.process_one(self.connect)
                self.assertEqual(self.jobs()[self.versions[0]]["wait"], expected)
        self.due()
        with patch.object(semantic, "embed_passages", return_value=True) as embed:
            while semantic.process_one(self.connect):
                pass
        self.assertEqual(sorted(call.args[0] for call in embed.call_args_list), self.versions)
        self.assertEqual(self.status(), (0, 0, 0, True))
        self.assertEqual({r["error"] for r in self.jobs().values()}, {None})

    def test_pause_grows_and_ends_with_the_first_success(self):
        pauses = []
        with patch.object(semantic, "embed_passages", side_effect=semantic.httpx.ReadTimeout("slow")), self.assertLogs(semantic.LOG, "WARNING"):
            for _ in range(6):
                outages = semantic._outages
                self.due()
                semantic._outages = outages
                semantic.process_one(self.connect)
                pauses.append(round((semantic._paused_until - semantic.time.monotonic()) / 60))
        self.assertEqual(pauses, [1, 2, 4, 8, 15, 15])
        outages = semantic._outages
        self.due()
        semantic._outages = outages
        with patch.object(semantic, "embed_passages", return_value=True):
            self.assertTrue(semantic.process_one(self.connect))
        self.assertEqual(semantic._outages, 0)

    def test_one_refused_document_does_not_hold_up_the_others(self):
        def embed(version, passages, connect):
            if version == self.versions[0]:
                raise ValueError("Invalid embedding vector")
            return True
        with patch.object(semantic, "embed_passages", side_effect=embed), self.assertLogs(semantic.LOG, "WARNING"):
            while semantic.process_one(self.connect):
                pass
        jobs = self.jobs()
        self.assertEqual([jobs[v]["status"] for v in self.versions], ["pending", "done", "done"])
        self.assertEqual(jobs[self.versions[0]]["error"], "embedding_failed")
        self.assertEqual(self.status(), (0, 0, 1, True))

    def test_two_workers_never_take_the_same_document(self):
        def embed(version, passages, connect):
            taken.append(version)
            if len(taken) < 3:
                semantic.process_one(self.connect)  # another worker while this one is still busy
            return True
        taken = []
        with patch.object(semantic, "embed_passages", side_effect=embed):
            semantic.process_one(self.connect)
        self.assertEqual(sorted(taken), self.versions)

    def test_a_killed_worker_is_taken_over_and_newer_work_is_kept(self):
        def killed(*_):
            raise KeyboardInterrupt
        with patch.object(semantic, "embed_passages", side_effect=killed), self.assertRaises(KeyboardInterrupt):
            semantic.process_one(self.connect)
        first = self.jobs()[self.versions[0]]
        self.assertEqual((first["status"], first["wait"]), ("processing", 30))
        self.due()

        def queued_again(version, *_):
            with self.connect() as db:
                semantic.enqueue(db, version)
            return True
        with patch.object(semantic, "embed_passages", side_effect=queued_again):
            semantic.process_one(self.connect)
        self.assertIn("pending", {r["status"] for r in self.jobs().values()})
        self.assertNotIn("done", {r["status"] for r in self.jobs().values()})

    def test_inactive_documents_wait_and_resume(self):
        with self.connect() as db:
            db.execute("UPDATE projects SET archived_at=now()")
        with patch.object(semantic, "embed_passages", return_value=True) as embed:
            self.assertFalse(semantic.process_one(self.connect))
            embed.assert_not_called()
            self.assertEqual(self.status(), (0, 0, 0, False))
            with self.connect() as db:
                db.execute("UPDATE projects SET archived_at=NULL")
            self.assertTrue(semantic.process_one(self.connect))

    def test_nothing_is_queued_or_sent_when_switched_off(self):
        with self.connect() as db, patch.dict(os.environ, {"TASKLINE_DOCUMENT_EMBEDDINGS_MODEL": ""}):
            db.execute("DELETE FROM document_semantic_jobs")
            semantic.enqueue(db)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM document_semantic_jobs").fetchone()["n"], 0)
            self.assertFalse(semantic.process_one(self.connect))

    def reindex(self):
        with patch("sys.argv", ["document_semantic.py", "reindex"]), patch.dict("sys.modules", {"app": Mock(connect=self.connect)}):
            semantic.main()

    def test_reindex_reports_what_is_left(self):
        with patch.object(semantic, "embed_passages", side_effect=semantic.httpx.ConnectError("down")), self.assertLogs(semantic.LOG, "WARNING"):
            with self.assertRaisesRegex(SystemExit, r"3 document\(s\) are not indexed yet \(1 failed\)"):
                self.reindex()
        self.resume()
        with patch.object(semantic, "embed_passages", return_value=True), patch("builtins.print") as said:
            self.reindex()
        said.assert_called_once_with("Semantic index is complete.")

    @unittest.skipUnless(os.getenv("TASKLINE_TEST_VECTOR_DATABASE_URL"), "requires disposable PostgreSQL with pgvector")
    def test_documents_uploaded_during_an_outage_become_searchable(self):
        with self.assertLogs(semantic.LOG, "WARNING"):
            semantic.process_one(self.connect)
        self.assertEqual(self.jobs()[self.versions[0]]["error"], "not_initialized")
        with self.connect() as db:
            db.execute(semantic.SCHEMA)
        self.due()
        refused = Mock(raise_for_status=Mock(side_effect=semantic.httpx.HTTPStatusError("x", request=Mock(), response=Mock(status_code=503))))
        with patch.object(semantic.httpx, "post", return_value=refused), self.assertLogs(semantic.LOG, "WARNING"):
            semantic.process_one(self.connect)
        self.due()
        works = Mock(json=Mock(return_value={"data": [{"index": 0, "embedding": [1, 0]}]}))
        with patch.object(semantic.httpx, "post", return_value=works):
            while semantic.process_one(self.connect):
                pass
            found = semantic.search_vector(self.project, "query", 5, self.connect, role="developer")
        self.assertEqual(sorted(r["version_id"] for r in found), self.versions)
