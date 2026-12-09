"""PostgreSQL integration for the project role model and requester task scope."""
import os
import unittest
import uuid
from pathlib import Path

import psycopg
from fastapi.testclient import TestClient

from backend import app


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class RoleModelTest(unittest.TestCase):
    def setUp(self):
        self.schema = 'roles_test_' + uuid.uuid4().hex
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.original = {k: os.environ.get(k) for k in ('DATABASE_URL', 'PGOPTIONS')}
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'CREATE SCHEMA {self.schema}')
        os.environ.update(DATABASE_URL=self.url, PGOPTIONS=f'-c search_path={self.schema}')
        self.users = {}
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            for name, extra in [('owner', ''), ('sysadmin', ',is_admin'), ('viewer_all', ',is_viewer'), ('dev', ''),
                                ('project_viewer', ''), ('req', ''), ('req2', ''), ('outsider', '')]:
                flag = extra.lstrip(',')
                sql = f"INSERT INTO users(name,email,password_hash{',' + flag if flag else ''}) VALUES(%s,%s,'x'{',true' if flag else ''}) RETURNING id"
                self.users[name] = db.execute(sql, (name, name + '@example.test')).fetchone()['id']
            self.project = db.execute("INSERT INTO projects(name,owner_id) VALUES('P',%s) RETURNING id", (self.users['owner'],)).fetchone()['id']
            for name, role in [('owner', 'admin'), ('dev', 'developer'), ('project_viewer', 'viewer'), ('req', 'requester'), ('req2', 'requester')]:
                db.execute('INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,%s)', (self.project, self.users[name], role))
        self.actor = None
        app.app.dependency_overrides[app.current_user] = lambda: self.actor
        self.client = TestClient(app.app)
        self.base = f'/api/projects/{self.project}'
        self.as_user('owner')
        self.top = self.make('owner top')
        self.mine = self.make('req mine', user='req', parent=None)
        self.theirs = self.make('req2 theirs', user='req2')
        self.child = self.make('owner child of req task', parent=self.mine)

    def tearDown(self):
        app.app.dependency_overrides.pop(app.current_user, None)
        for key, val in self.original.items():
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def as_user(self, name):
        with app.connect() as db:
            row = db.execute('SELECT id,name,email,can_create,is_admin,is_viewer FROM users WHERE id=%s', (self.users[name],)).fetchone()
        self.actor = dict(row)

    def make(self, title, user='owner', parent=None):
        self.as_user(user)
        body = {'title': title}
        if parent:
            body['parent_id'] = parent
        response = self.client.post(f'{self.base}/tasks', json=body)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()['id']

    def role_of(self, name):
        self.as_user(name)
        response = self.client.get(self.base)
        return response.json()['project']['role'] if response.status_code == 200 else response.status_code

    def test_role_matrix(self):
        expected = {'owner': 'admin', 'sysadmin': 'admin', 'viewer_all': 'viewer', 'dev': 'developer',
                    'project_viewer': 'viewer', 'req': 'requester', 'outsider': 404}
        for name, role in expected.items():
            self.assertEqual(self.role_of(name), role, name)

    def test_public_intake_gives_non_members_requester_and_viewers_stay_viewers(self):
        with app.connect() as db:
            db.execute('UPDATE projects SET public_intake=true WHERE id=%s', (self.project,))
        self.assertEqual(self.role_of('outsider'), 'requester')
        self.assertEqual(self.role_of('viewer_all'), 'viewer')

    def test_integrated_viewer_with_requester_membership_is_viewer(self):
        with app.connect() as db:
            db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,'requester')", (self.project, self.users['viewer_all']))
        self.assertEqual(self.role_of('viewer_all'), 'viewer')

    def test_requester_sees_only_own_tasks_and_their_descendants(self):
        self.as_user('req')
        listed = {task['id'] for task in self.client.get(self.base).json()['tasks']}
        self.assertEqual(listed, {self.mine, self.child})
        self.assertEqual(self.client.get(f'{self.base}/tasks/{self.mine}').status_code, 200)
        found = self.client.get(f'{self.base}/tasks', params={'q': 'theirs'})
        self.assertNotIn('req2 theirs', found.text)
        for hidden in (self.top, self.theirs):
            self.assertEqual(self.client.get(f'{self.base}/tasks/{hidden}').status_code, 404)
            self.assertEqual(self.client.get(f'{self.base}/tasks/{hidden}/discussion').status_code, 404)
            self.assertEqual(self.client.post(f'{self.base}/tasks/{hidden}/comments', json={'body': 'hi'}).status_code, 404)

    def test_requester_cannot_edit_but_can_create_and_comment_on_own(self):
        self.as_user('req')
        self.assertEqual(self.client.patch(f'{self.base}/tasks/{self.mine}', json={'action': 'claim'}).status_code, 403)
        self.assertEqual(self.client.post(f'{self.base}/tasks/{self.mine}/comments', json={'body': 'note'}).status_code, 201)
        created = self.client.post(f'{self.base}/tasks', json={'title': 'another'})
        self.assertEqual(created.status_code, 201)
        self.assertEqual(self.client.get(f'{self.base}/tasks/{created.json()["id"]}').status_code, 200)

    def test_requester_listing_excludes_others_from_counts_and_people(self):
        self.as_user('req')
        projects = self.client.get('/api/projects').json()
        mine = next(item for item in projects if item['id'] == self.project)
        self.assertEqual(mine['role'], 'requester')
        workspace = self.client.get(self.base).json()
        self.assertEqual({t['id'] for t in workspace['tasks']}, {self.mine, self.child})
        self.assertEqual(workspace['members'], [])

    def test_tasks_without_a_creator_are_hidden_from_requesters(self):
        with app.connect() as db:
            db.execute('UPDATE tasks SET created_by=NULL WHERE id=%s', (self.mine,))
        self.as_user('req')
        self.assertEqual(self.client.get(f'{self.base}/tasks/{self.mine}').status_code, 404)

    def test_viewer_reads_everything_but_cannot_write(self):
        for name in ('project_viewer', 'viewer_all'):
            self.as_user(name)
            listed = {task['id'] for task in self.client.get(self.base).json()['tasks']}
            self.assertEqual(listed, {self.top, self.mine, self.theirs, self.child})
            self.assertEqual(self.client.post(f'{self.base}/tasks', json={'title': 'x'}).status_code, 403)
            self.assertEqual(self.client.patch(f'{self.base}/tasks/{self.top}', json={'action': 'claim'}).status_code, 403)
            self.assertEqual(self.client.post(f'{self.base}/tasks/{self.top}/comments', json={'body': 'x'}).status_code, 403)

    def test_requester_only_sees_links_to_their_own_tasks(self):
        with app.connect() as db:
            doc = db.execute("INSERT INTO project_documents(project_id,title,created_by,access_level) VALUES(%s,'D',%s,'everyone') RETURNING id", (self.project, self.users['owner'])).fetchone()['id']
            db.execute("INSERT INTO document_task_links(project_id,document_id,task_id,created_by) VALUES(%s,%s,%s,%s),(%s,%s,%s,%s)", (self.project, doc, self.mine, self.users['owner'], self.project, doc, self.theirs, self.users['owner']))
            version = db.execute("INSERT INTO document_versions(document_id,revision,storage_key,filename,content_type,size_bytes,sha256,created_by) VALUES(%s,1,'k','a.txt','text/plain',1,'h',%s) RETURNING id", (doc, self.users['owner'])).fetchone()['id']
            db.execute('UPDATE project_documents SET current_version_id=%s WHERE id=%s', (version, doc))
            db.execute('UPDATE projects SET documents_enabled=true WHERE id=%s', (self.project,))
        from backend import documents
        self.as_user('req')
        with app.connect() as db:
            project = app.get_project(db, self.project, self.actor)
            info = documents.document_info(db, self.project, doc, role=project['role'], user_id=self.actor['id'])
        self.assertEqual(info['task_ids'], [self.mine])

    def test_developer_and_owner_write(self):
        self.as_user('dev')
        self.assertEqual(self.client.patch(f'{self.base}/tasks/{self.top}', json={'action': 'claim'}).status_code, 200)
        self.assertEqual(len(self.client.get(self.base).json()['tasks']), 4)

    def test_existing_admin_members_keep_their_role_and_migration_is_idempotent(self):
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            roles = {row['user_id']: row['role'] for row in db.execute('SELECT user_id,role FROM project_members WHERE project_id=%s', (self.project,)).fetchall()}
        self.assertEqual(roles[self.users['owner']], 'admin')
        self.assertEqual(roles[self.users['req']], 'requester')

    def test_only_system_administrators_grant_integrated_viewers(self):
        self.as_user('dev')
        denied = self.client.put('/api/admin/viewers', json={'email': 'outsider@example.test', 'allowed': True})
        self.assertEqual(denied.status_code, 403)
        self.as_user('sysadmin')
        granted = self.client.put('/api/admin/viewers', json={'email': 'outsider@example.test', 'allowed': True})
        self.assertEqual(granted.status_code, 200, granted.text)
        self.assertEqual(self.role_of('outsider'), 'viewer')


if __name__ == '__main__':
    unittest.main()
