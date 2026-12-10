"""PostgreSQL tests for attachments stored in object storage."""
import io
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

import psycopg
from fastapi import UploadFile

from backend import app, document_storage, documents, move_attachments

PNG = b'\x89PNG\r\n\x1a\n' + b'0' * 32


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class ExternalAttachmentTest(unittest.TestCase):
    def setUp(self):
        self.schema = 'ext_att_' + uuid.uuid4().hex
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.dir = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {
            'DATABASE_URL': self.url, 'PGOPTIONS': f'-c search_path={self.schema}',
            'TASKLINE_ATTACHMENTS_EXTERNAL': 'true', 'TASKLINE_DOCUMENT_STORAGE': 'filesystem',
            'TASKLINE_DOCUMENT_DIR': self.dir.name})
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'CREATE SCHEMA {self.schema}')
        self.env.start()
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            uid = db.execute("INSERT INTO users(name,email,password_hash) VALUES('o','o@example.test','x') RETURNING id").fetchone()['id']
            self.project = db.execute("INSERT INTO projects(name,owner_id) VALUES('P',%s) RETURNING id", (uid,)).fetchone()['id']
            db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,'admin')", (self.project, uid))
            self.task = db.execute("INSERT INTO tasks(project_id,title,sort_position) VALUES(%s,'T',1) RETURNING id", (self.project,)).fetchone()['id']
        self.user = {'id': uid, 'name': 'o', 'email': 'o@example.test', 'is_admin': False}

    def tearDown(self):
        self.env.stop()
        self.dir.cleanup()
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def upload(self, data, name='a.png'):
        return UploadFile(io.BytesIO(data), filename=name)

    def rows(self):
        with app.connect() as db:
            return db.execute('SELECT id,content,storage_key,head FROM task_attachments ORDER BY id').fetchall()

    def queue(self):
        with app.connect() as db:
            return [r['storage_key'] for r in db.execute('SELECT storage_key FROM document_object_cleanup').fetchall()]

    def test_new_attachment_is_external_and_downloadable(self):
        created = app.add_attachment(self.project, self.task, self.user, self.upload(PNG))
        row, = self.rows()
        self.assertIsNone(row['content'])
        self.assertEqual(document_storage.get(row['storage_key']), PNG)
        self.assertEqual(self.queue(), [])
        response = app.download_attachment(self.project, self.task, created['id'], self.user)
        self.assertEqual(response.body, PNG)
        info = app.task_discussion(self.project, self.task, self.user)
        self.assertTrue(info['attachments'][0]['preview_candidate'])

    def test_replace_and_delete_queue_old_objects(self):
        created = app.add_attachment(self.project, self.task, self.user, self.upload(PNG))
        first = self.rows()[0]['storage_key']
        app.replace_attachment(self.project, self.task, created['id'], self.user, self.upload(b'new', 'b.txt'))
        second = self.rows()[0]['storage_key']
        self.assertNotEqual(first, second)
        self.assertEqual(self.queue(), [first])
        with app.connect() as db:
            db.execute('DELETE FROM tasks WHERE id=%s', (self.task,))
        self.assertCountEqual(self.queue(), [first, second])
        while documents.delete_next_object(app.connect):
            pass
        self.assertEqual(self.queue(), [])
        with self.assertRaises(FileNotFoundError):
            document_storage.get(second)

    def test_unauthorized_upload_stores_no_object(self):
        from fastapi import HTTPException
        with app.connect() as db:
            uid = db.execute("INSERT INTO users(name,email,password_hash) VALUES('x','x@example.test','x') RETURNING id").fetchone()['id']
        outsider = {'id': uid, 'name': 'x', 'email': 'x@example.test', 'is_admin': False}
        with self.assertRaises(HTTPException):
            app.add_attachment(self.project, self.task, outsider, self.upload(PNG))
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.queue(), [])
        self.assertEqual([p for p in Path(self.dir.name).rglob('*') if p.is_file()], [])

    def test_failed_storage_leaves_no_row(self):
        with mock.patch.object(document_storage, 'put', side_effect=OSError('down')):
            with self.assertRaises(app.HTTPException) as caught:
                app.add_attachment(self.project, self.task, self.user, self.upload(PNG))
        self.assertEqual(caught.exception.status_code, 503)
        self.assertEqual(self.rows(), [])

    def test_legacy_rows_still_work_and_can_be_moved(self):
        with app.connect() as db:
            db.execute("INSERT INTO task_attachments(task_id,uploaded_by,filename,size_bytes,content) VALUES(%s,%s,'old.png',%s,%s)",
                       (self.task, self.user['id'], len(PNG), PNG))
        aid = self.rows()[0]['id']
        self.assertEqual(app.download_attachment(self.project, self.task, aid, self.user).body, PNG)
        self.assertEqual(move_attachments.move(5), 1)
        row, = self.rows()
        self.assertIsNone(row['content'])
        self.assertEqual(app.download_attachment(self.project, self.task, aid, self.user).body, PNG)
        self.assertEqual(self.queue(), [])


if __name__ == '__main__':
    unittest.main()
