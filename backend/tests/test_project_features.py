"""Project opt-in migration and API checks; PostgreSQL required."""
import os
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import psycopg
from fastapi.testclient import TestClient
from backend import app


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class ProjectFeaturesTest(unittest.TestCase):
    def setUp(self):
        self.schema = 'features_test_' + uuid.uuid4().hex
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'CREATE SCHEMA {self.schema}')
        self.env = patch.dict(os.environ, {'DATABASE_URL':self.url, 'PGOPTIONS':'-c search_path='+self.schema, 'TASKLINE_DOCUMENTS_ENABLED':'true'})
        self.env.start()
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            self.ids = [db.execute('INSERT INTO users(name,email,password_hash) VALUES(%s,%s,%s) RETURNING id', (str(i), f'{i}@test.example','x')).fetchone()['id'] for i in range(2)]
            self.project = db.execute("INSERT INTO projects(name,owner_id,roster_enabled) VALUES('P',%s,true) RETURNING id", (self.ids[0],)).fetchone()['id']
            for uid, role in zip(self.ids, ('admin','developer')):
                db.execute('INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,%s)', (self.project, uid, role))
        self.actor = {'id':self.ids[0], 'is_admin':False, 'can_create':True}
        app.app.dependency_overrides[app.current_user] = lambda: self.actor
        self.client = TestClient(app.app)

    def tearDown(self):
        app.app.dependency_overrides.pop(app.current_user, None)
        self.client.close()
        self.env.stop()
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def flags(self, pid=None):
        with app.connect() as db:
            return db.execute('SELECT roster_enabled,documents_enabled FROM projects WHERE id=%s', (pid or self.project,)).fetchone()

    def test_independent_updates_auth_and_master_switch(self):
        path = f'/api/projects/{self.project}/features'
        self.assertEqual(self.flags(), {'roster_enabled':True,'documents_enabled':False})
        self.assertEqual(self.client.put(path,json={'documents_enabled':True}).status_code,204)
        self.assertEqual(self.flags(), {'roster_enabled':True,'documents_enabled':True})
        self.assertEqual(self.client.put(path,json={'roster_enabled':False}).status_code,204)
        self.assertEqual(self.flags(), {'roster_enabled':False,'documents_enabled':True})
        for payload in ({}, {'documents_enabled':None}, {'other':True}):
            self.assertEqual(self.client.put(path,json=payload).status_code,422)
        self.actor = {'id':self.ids[1],'is_admin':False}
        self.assertEqual(self.client.put(path,json={'documents_enabled':False}).status_code,403)
        self.actor = {'id':self.ids[0],'is_admin':False}
        with patch.dict(os.environ, {'TASKLINE_DOCUMENTS_ENABLED':'false'}):
            response = self.client.get(f'/api/projects/{self.project}')
            self.assertEqual(response.status_code,200)
            self.assertFalse(response.json()['project']['documents_enabled'])
            self.assertEqual(self.client.put(path,json={'documents_enabled':True}).status_code,409)
            self.assertEqual(self.client.put(path,json={'roster_enabled':True}).status_code,204)
            self.assertTrue(self.flags()['documents_enabled'])
            self.assertEqual(self.client.put(path,json={'documents_enabled':False}).status_code,204)
            self.assertFalse(self.flags()['documents_enabled'])
        self.assertEqual(self.client.put(path,json={'documents_enabled':True}).status_code,204)
        self.assertTrue(self.client.get(f'/api/projects/{self.project}').json()['project']['documents_enabled'])
        self.actor['can_create'] = True
        created = self.client.post('/api/projects', json={'name':'New'})
        self.assertEqual(created.status_code,201)
        self.assertFalse(self.flags(created.json()['id'])['documents_enabled'])

    def test_one_time_legacy_migration_and_idempotency(self):
        with app.connect() as db:
            db.execute("DELETE FROM taskline_schema_migrations WHERE name='documents_project_opt_in_v1'")
            db.execute('ALTER TABLE projects ALTER COLUMN documents_enabled SET DEFAULT true')
            def project(name, enabled=True):
                return db.execute('INSERT INTO projects(name,owner_id,documents_enabled) VALUES(%s,%s,%s) RETURNING id', (name,self.ids[0],enabled)).fetchone()['id']
            empty, document, overview, page, image, disabled = [project(name) for name in ('empty','document','overview','page','image','disabled')]
            db.execute('UPDATE projects SET documents_enabled=false WHERE id=%s',(disabled,))
            for pid in (document,disabled):
                db.execute("INSERT INTO project_documents(project_id,title,created_by,archived_at) VALUES(%s,'Archived',%s,now())",(pid,self.ids[0]))
            db.execute('INSERT INTO project_wiki(project_id) VALUES(%s)',(overview,))
            db.execute("INSERT INTO wiki_pages(project_id,author_id,draft_title,draft_body,archived_at) VALUES(%s,%s,'Draft','Body',now())",(page,self.ids[0]))
            db.execute("""INSERT INTO wiki_images(project_id,created_by,storage_key,media_type,size_bytes,sha256)
                VALUES(%s,%s,'example-image','image/png',1,'hash')""", (image,self.ids[0]))
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            rows = db.execute('SELECT id,documents_enabled FROM projects WHERE id=ANY(%s)',([empty,document,overview,page,image,disabled],)).fetchall()
            values = {r['id']:r['documents_enabled'] for r in rows}
            self.assertEqual(values, {empty:False,document:True,overview:True,page:True,image:True,disabled:False})
            db.execute('UPDATE projects SET documents_enabled=true WHERE id=%s',(empty,))
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            self.assertTrue(db.execute('SELECT documents_enabled FROM projects WHERE id=%s',(empty,)).fetchone()['documents_enabled'])
            self.assertFalse(db.execute("INSERT INTO projects(name) VALUES('new') RETURNING documents_enabled").fetchone()['documents_enabled'])
