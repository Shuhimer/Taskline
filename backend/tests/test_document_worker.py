"""Concurrency and fencing checks; set TASKLINE_TEST_DATABASE_URL for PostgreSQL."""
import hashlib
import os
import unittest
import uuid
from pathlib import Path

import psycopg

from backend import app, document_search


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class DocumentWorkerTest(unittest.TestCase):
    def setUp(self):
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.schema = 'document_worker_' + uuid.uuid4().hex
        self.old = {key: os.environ.get(key) for key in ('DATABASE_URL', 'PGOPTIONS', 'TASKLINE_DOCUMENTS_ENABLED', 'TASKLINE_WIKI_ENABLED')}
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'CREATE SCHEMA {self.schema}')
        os.environ.update(DATABASE_URL=self.url, PGOPTIONS=f'-c search_path={self.schema}', TASKLINE_DOCUMENTS_ENABLED='true', TASKLINE_WIKI_ENABLED='false')
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            uid = db.execute("INSERT INTO users(name,email) VALUES('User','worker@example.test') RETURNING id").fetchone()['id']
            pid = db.execute("INSERT INTO projects(name,owner_id,documents_enabled) VALUES('Project',%s,true) RETURNING id", (uid,)).fetchone()['id']
            doc = db.execute("INSERT INTO project_documents(project_id,title,created_by) VALUES(%s,'Doc',%s) RETURNING id", (pid, uid)).fetchone()['id']
            version = db.execute("""INSERT INTO document_versions(document_id,revision,storage_key,filename,content_type,size_bytes,sha256,created_by)
                VALUES(%s,1,'key','file.txt','text/plain',4,%s,%s) RETURNING id""", (doc, hashlib.sha256(b'text').hexdigest(), uid)).fetchone()['id']
            db.execute('UPDATE project_documents SET current_version_id=%s WHERE id=%s', (version, doc))
            db.execute('INSERT INTO document_jobs(version_id) VALUES(%s)', (version,))
        self.uid, self.pid, self.doc, self.version = uid, pid, doc, version

    def tearDown(self):
        for key, value in self.old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def test_expired_worker_cannot_publish_after_reclaim(self):
        old = document_search.claim_job()
        with app.connect() as db:
            db.execute("UPDATE document_jobs SET lease_until=now()-interval '1 second' WHERE version_id=%s", (self.version,))
        new = document_search.claim_job()
        self.assertNotEqual(old['claim_token'], new['claim_token'])
        self.assertFalse(document_search.finish_job(old, [{'ordinal': 0, 'page': None, 'content': 'stale'}]))
        self.assertTrue(document_search.finish_job(new, [{'ordinal': 0, 'page': None, 'content': 'fresh'}]))
        with app.connect() as db:
            text = db.execute('SELECT content FROM document_passages WHERE version_id=%s', (self.version,)).fetchone()['content']
        self.assertEqual(text, 'fresh')

    def test_disabling_during_extraction_defers_publication_and_preserves_retry(self):
        for setting in ('project', 'global'):
            with self.subTest(setting=setting):
                job = document_search.claim_job()
                if setting == 'project':
                    with app.connect() as db:
                        db.execute('UPDATE projects SET documents_enabled=false WHERE id=%s', (self.pid,))
                else:
                    os.environ['TASKLINE_DOCUMENTS_ENABLED'] = 'false'
                self.assertFalse(document_search.finish_job(job, [{'ordinal': 0, 'page': None, 'content': 'private'}]))
                with app.connect() as db:
                    row = db.execute('SELECT status,attempt FROM document_jobs WHERE version_id=%s', (self.version,)).fetchone()
                    self.assertEqual((row['status'], row['attempt']), ('pending', 0))
                    self.assertEqual(db.execute('SELECT count(*) AS n FROM document_passages').fetchone()['n'], 0)
                    db.execute('UPDATE projects SET documents_enabled=true WHERE id=%s', (self.pid,))
                os.environ['TASKLINE_DOCUMENTS_ENABLED'] = 'true'
        job = document_search.claim_job()
        self.assertTrue(document_search.finish_job(job, [{'ordinal': 0, 'page': None, 'content': 'ready'}]))

    def test_transient_failure_retries_bounded_and_disabled_project_not_claimed(self):
        with app.connect() as db:
            db.execute('UPDATE projects SET documents_enabled=false WHERE id=%s', (self.pid,))
        self.assertIsNone(document_search.claim_job())
        with app.connect() as db:
            db.execute('UPDATE projects SET documents_enabled=true WHERE id=%s', (self.pid,))
        for attempt in range(1, 4):
            job = document_search.claim_job()
            self.assertEqual(job['attempt'], attempt)
            self.assertFalse(document_search.finish_job(job, retry=True, error_code='storage_unavailable'))
            with app.connect() as db:
                row = db.execute('SELECT status,error FROM document_jobs WHERE version_id=%s', (self.version,)).fetchone()
                self.assertEqual(row['status'], 'pending' if attempt < 3 else 'failed')
                self.assertEqual(row['error'], 'storage_unavailable')
                db.execute("UPDATE document_jobs SET updated_at=now()-interval '1 second' WHERE version_id=%s", (self.version,))
        self.assertIsNone(document_search.claim_job())

    def test_superseded_version_never_published(self):
        claim = document_search.claim_job()
        with app.connect() as db:
            newer = db.execute("""INSERT INTO document_versions(document_id,revision,storage_key,filename,content_type,size_bytes,sha256,created_by)
                VALUES(%s,2,'key2','file.txt','text/plain',4,%s,%s) RETURNING id""", (self.doc, hashlib.sha256(b'text').hexdigest(), self.uid)).fetchone()['id']
            db.execute('UPDATE project_documents SET current_version_id=%s WHERE id=%s', (newer, self.doc))
        self.assertFalse(document_search.finish_job(claim, [{'ordinal': 0, 'page': None, 'content': 'stale'}]))
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM document_passages').fetchone()['n'], 0)


if __name__ == '__main__':
    unittest.main()
