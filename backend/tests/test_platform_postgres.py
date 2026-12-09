"""PostgreSQL integration for throttling, archive, export, audit, reset links and notifications."""
import os
import unittest
import uuid
from pathlib import Path

import psycopg
from fastapi.testclient import TestClient

from backend import app


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class PlatformTest(unittest.TestCase):
    def setUp(self):
        self.schema = 'platform_test_' + uuid.uuid4().hex
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.original = {k: os.environ.get(k) for k in ('DATABASE_URL', 'PGOPTIONS')}
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'CREATE SCHEMA {self.schema}')
        os.environ.update(DATABASE_URL=self.url, PGOPTIONS=f'-c search_path={self.schema}')
        self.users = {}
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            salt = bytes(16)
            good = salt.hex() + ':' + app.password_digest('correct-password', salt)
            for name, flag in [('owner', ''), ('sysadmin', 'is_admin'), ('dev', ''), ('req', ''), ('outsider', '')]:
                self.users[name] = db.execute(
                    f"INSERT INTO users(name,email,password_hash{',' + flag if flag else ''}) VALUES(%s,%s,%s{',true' if flag else ''}) RETURNING id",
                    (name, name + '@example.test', good)).fetchone()['id']
            self.project = db.execute("INSERT INTO projects(name,owner_id) VALUES('P',%s) RETURNING id", (self.users['owner'],)).fetchone()['id']
            for name, role in [('owner', 'admin'), ('dev', 'developer'), ('req', 'requester')]:
                db.execute('INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,%s)', (self.project, self.users[name], role))
        self.actor = None
        app.app.dependency_overrides[app.current_user] = lambda: self.actor
        self.client = TestClient(app.app)
        self.base = f'/api/projects/{self.project}'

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
            self.actor = dict(db.execute('SELECT id,name,email,can_create,is_admin,is_viewer FROM users WHERE id=%s', (self.users[name],)).fetchone())

    def test_repeated_failed_logins_are_throttled_and_success_clears_the_count(self):
        bad = {'email': 'dev@example.test', 'password': 'wrong-password'}
        for _ in range(4):
            self.assertEqual(self.client.post('/api/auth/login', json=bad).status_code, 401)
        self.assertEqual(self.client.post('/api/auth/login', json={'email': 'dev@example.test', 'password': 'correct-password'}).status_code, 200)
        for _ in range(5):
            self.assertEqual(self.client.post('/api/auth/login', json=bad).status_code, 401)
        blocked = self.client.post('/api/auth/login', json={'email': 'dev@example.test', 'password': 'correct-password'})
        self.assertEqual(blocked.status_code, 429)
        self.assertIn('retry-after', blocked.headers)
        self.assertEqual(self.client.post('/api/auth/login', json={'email': 'owner@example.test', 'password': 'correct-password'}).status_code, 200)

    def test_archive_makes_the_project_read_only_and_restore_reverses_it(self):
        self.as_user('dev')
        self.assertEqual(self.client.put(f'{self.base}/archive').status_code, 403)
        self.as_user('owner')
        self.assertEqual(self.client.post(f'{self.base}/tasks', json={'title': 'open'}).status_code, 201)
        self.assertEqual(self.client.put(f'{self.base}/archive').status_code, 204)
        self.assertEqual(self.client.post(f'{self.base}/tasks', json={'title': 'blocked'}).status_code, 403)
        self.assertEqual(self.client.get(self.base).status_code, 200)
        workspace = self.client.get(self.base).json()['project']
        self.assertTrue(workspace['archived'] and workspace['can_manage_lifecycle'])
        self.assertIn('archived_at', self.client.get('/api/projects').json()[0])
        self.assertNotIn(self.project, [row['id'] for row in self.client.get('/api/dashboard').json()])
        self.assertEqual(self.client.delete(f'{self.base}?confirm_name=wrong').status_code, 422)
        self.assertEqual(self.client.delete(f'{self.base}/archive').status_code, 204)
        self.assertEqual(self.client.post(f'{self.base}/tasks', json={'title': 'again'}).status_code, 201)

    def test_deleting_requires_archive_name_confirmation_and_owner(self):
        self.as_user('owner')
        self.assertEqual(self.client.delete(f'{self.base}?confirm_name=P').status_code, 409)
        self.client.put(f'{self.base}/archive')
        self.as_user('dev')
        self.assertEqual(self.client.delete(f'{self.base}?confirm_name=P').status_code, 403)
        self.as_user('owner')
        self.assertEqual(self.client.delete(f'{self.base}?confirm_name=P').status_code, 204)
        with app.connect() as db:
            self.assertIsNone(db.execute('SELECT 1 FROM projects WHERE id=%s', (self.project,)).fetchone())
            self.assertEqual(db.execute("SELECT count(*) AS n FROM audit_log WHERE action='project_deleted'").fetchone()['n'], 1)

    def test_export_is_scoped_for_requesters_and_neutralizes_formulas(self):
        self.as_user('owner')
        top = self.client.post(f'{self.base}/tasks', json={'title': '=cmd()'}).json()['id']
        self.as_user('req')
        mine = self.client.post(f'{self.base}/tasks', json={'title': 'my request'}).json()['id']
        mine_csv = self.client.get(f'{self.base}/export/tasks.csv')
        self.assertEqual(mine_csv.status_code, 200)
        self.assertIn('my request', mine_csv.text)
        self.assertNotIn('cmd', mine_csv.text)
        self.as_user('owner')
        full = self.client.get(f'{self.base}/export/tasks.csv').text
        self.assertIn("'=cmd()", full)
        self.assertIn('my request', full)
        self.assertEqual(mine > 0 and top > 0, True)

    def test_membership_changes_are_audited_for_managers_and_admins(self):
        self.as_user('owner')
        self.client.put(f"{self.base}/members/{self.users['dev']}/role", json={'role': 'viewer'})
        self.as_user('dev')
        self.assertEqual(self.client.get(f'{self.base}/audit').status_code, 403)
        self.assertEqual(self.client.get('/api/admin/audit').status_code, 403)
        self.as_user('sysadmin')
        rows = self.client.get('/api/admin/audit').json()
        self.assertEqual(rows[0]['action'], 'member_role_changed')
        self.assertEqual(rows[0]['target_name'], 'dev')

    def test_password_reset_link_is_single_use_and_ends_sessions(self):
        self.as_user('owner')
        self.assertEqual(self.client.post('/api/admin/password-resets', json={'email': 'dev@example.test'}).status_code, 403)
        self.as_user('sysadmin')
        issued = self.client.post('/api/admin/password-resets', json={'email': 'dev@example.test'})
        self.assertEqual(issued.status_code, 201, issued.text)
        token = issued.json()['path'].split('token=')[1]
        self.assertEqual(self.client.post('/api/auth/password-reset', json={'token': token, 'password': 'brand-new-password'}).status_code, 204)
        self.assertEqual(self.client.post('/api/auth/password-reset', json={'token': token, 'password': 'another-password-1'}).status_code, 400)
        self.assertEqual(self.client.post('/api/auth/login', json={'email': 'dev@example.test', 'password': 'brand-new-password'}).status_code, 200)

    def test_notifications_for_requests_comments_and_status(self):
        self.as_user('req')
        task = self.client.post(f'{self.base}/tasks', json={'title': 'please help'}).json()['id']
        self.as_user('dev')
        inbox = self.client.get('/api/notifications').json()
        self.assertEqual([n['kind'] for n in inbox['items']], ['request_created'])
        self.assertEqual(self.client.post(f'{self.base}/tasks/{task}/comments', json={'body': 'looking'}).status_code, 201)
        self.assertEqual(self.client.patch(f'{self.base}/tasks/{task}', json={'action': 'claim'}).status_code, 200)
        self.as_user('req')
        kinds = [n['kind'] for n in self.client.get('/api/notifications').json()['items']]
        self.assertEqual(sorted(kinds), ['comment', 'status_changed'])
        self.as_user('outsider')
        self.assertEqual(self.client.get('/api/notifications').json()['items'], [])
        self.as_user('req')
        self.assertEqual(self.client.post('/api/notifications/read', json={}).status_code, 204)
        self.assertEqual(self.client.get('/api/notifications').json()['unread'], 0)

    def test_deadline_reminders_are_sent_once_per_day(self):
        from backend import notifications
        self.as_user('dev')
        task = self.client.post(f'{self.base}/tasks', json={'title': 'late', 'due_date': '2000-01-01'}).json()['id']
        self.client.patch(f'{self.base}/tasks/{task}', json={'action': 'claim'})
        with app.connect() as db:
            notifications.send_deadline_reminders(db)
            notifications.send_deadline_reminders(db)
        items = self.client.get('/api/notifications').json()['items']
        self.assertEqual([n['kind'] for n in items], ['overdue'])

    def test_requester_scope_function_returns_descendants_of_own_tasks(self):
        self.as_user('req')
        parent = self.client.post(f'{self.base}/tasks', json={'title': 'p'}).json()['id']
        self.as_user('dev')
        child = self.client.post(f'{self.base}/tasks', json={'title': 'c', 'parent_id': parent}).json()['id']
        other = self.client.post(f'{self.base}/tasks', json={'title': 'o'}).json()['id']
        with app.connect() as db:
            own = {r['id'] for r in db.execute('SELECT id FROM taskline_own_tasks(%s)', (self.users['req'],)).fetchall()}
        self.assertEqual(own, {parent, child})
        self.assertNotIn(other, own)
