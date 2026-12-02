"""PostgreSQL tests for atomic task creation with attachments."""
import io
import json
import os
import unittest
import uuid
from pathlib import Path

import psycopg
from fastapi import HTTPException, UploadFile
from backend import app


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class TaskAttachmentsTest(unittest.TestCase):
    def setUp(self):
        self.schema = 'attach_test_' + uuid.uuid4().hex
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.previous_url, self.previous_options = os.environ.get('DATABASE_URL'), os.environ.get('PGOPTIONS')
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'CREATE SCHEMA {self.schema}')
        os.environ['DATABASE_URL'] = self.url
        os.environ['PGOPTIONS'] = f'-c search_path={self.schema}'
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            self.uid = db.execute("INSERT INTO users(name,email,password_hash) VALUES('A','a@example.test','x') RETURNING id").fetchone()['id']
            self.project = db.execute("INSERT INTO projects(name,owner_id) VALUES('P',%s) RETURNING id", (self.uid,)).fetchone()['id']
            db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,'admin')", (self.project, self.uid))
        self.user = {'id': self.uid, 'is_admin': False}

    def tearDown(self):
        for key, value in [('DATABASE_URL', self.previous_url), ('PGOPTIONS', self.previous_options)]:
            if value is None: os.environ.pop(key, None)
            else: os.environ[key] = value
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def create(self, key='key1', title='Task', files=None, **fields):
        files = files if files is not None else [('one.txt', b'one'), ('two.txt', b'two')]
        uploads = [UploadFile(filename=name, file=io.BytesIO(content)) for name, content in files]
        return app.create_task_with_attachments(self.project, self.user, json.dumps({'title': title, **fields}), key, uploads)

    def counts(self):
        with app.connect() as db:
            return [db.execute(f'SELECT count(*) AS n FROM {table}').fetchone()['n'] for table in ('tasks', 'task_attachments', 'task_creation_requests')]

    def test_atomic_multi_file_and_retry(self):
        task = self.create()
        self.assertEqual(self.counts(), [1, 2, 1])
        self.assertEqual(self.create()['id'], task['id'])
        self.assertEqual(self.counts(), [1, 2, 1])
        with self.assertRaises(HTTPException) as failure:
            self.create(title='Other')
        self.assertEqual(failure.exception.status_code, 409)
        self.assertEqual(self.counts(), [1, 2, 1])

    def test_file_creation_honors_project_intake_and_guest_parent_rules(self):
        parent = self.create()['id']
        with app.connect() as db:
            guest = db.execute("INSERT INTO users(name,email,password_hash) VALUES('Guest','guest@example.test','x') RETURNING id").fetchone()
        self.user = {'id': guest['id'], 'is_admin': False}
        with self.assertRaises(HTTPException) as denied:
            self.create(key='guest')
        self.assertEqual(denied.exception.status_code, 404)
        with app.connect() as db:
            db.execute('UPDATE projects SET public_intake=true WHERE id=%s', (self.project,))
        with self.assertRaises(HTTPException) as denied:
            self.create(key='guest', parent_id=parent)
        self.assertEqual(denied.exception.status_code, 403)
        self.create(key='guest')
        self.assertEqual(self.counts(), [2, 4, 2])

    def test_invalid_file_or_tags_create_nothing(self):
        with self.assertRaises(HTTPException):
            self.create(files=[('valid.txt', b'yes'), ('empty.txt', b'')])
        with self.assertRaises(HTTPException):
            self.create(tag_ids=[999999])
        self.assertEqual(self.counts(), [0, 0, 0])

    def test_attachment_insert_failure_rolls_back_task_and_all_files(self):
        with app.connect() as db:
            db.execute("""CREATE FUNCTION fail_second_attachment() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN IF NEW.filename='two.txt' THEN RAISE EXCEPTION 'simulated failure'; END IF; RETURN NEW; END $$""")
            db.execute('CREATE TRIGGER fail_second BEFORE INSERT ON task_attachments FOR EACH ROW EXECUTE FUNCTION fail_second_attachment()')
        with self.assertRaises(psycopg.Error):
            self.create()
        self.assertEqual(self.counts(), [0, 0, 0])
        with app.connect() as db:
            db.execute('DROP TRIGGER fail_second ON task_attachments')
        self.create()
        self.assertEqual(self.counts(), [1, 2, 1])
