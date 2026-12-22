"""PostgreSQL tests: workspace-wide project labels (shown as project tags)."""
import os
import unittest
import uuid
from pathlib import Path

import psycopg
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend import app
from backend.project_labels import LabelsInput
from backend.tool_calls import EXCLUDED_TOOLS


class LabelInputTest(unittest.TestCase):
    def test_names_are_trimmed_and_deduplicated(self):
        self.assertEqual(LabelsInput(names=["  Web   app ", "web APP", "Ops"]).names, ["Web app", "Ops"])

    def test_limits(self):
        for names in ([" "], ["x" * 51], [str(i) for i in range(11)]):
            with self.assertRaises(ValidationError):
                LabelsInput(names=names)

    def test_assistant_cannot_edit_labels(self):
        self.assertIn("set_project_labels", EXCLUDED_TOOLS)
        self.assertNotIn("labels", app.app.openapi()["components"]["schemas"]["NewProjectInput"]["properties"])


@unittest.skipUnless(os.getenv("TASKLINE_TEST_DATABASE_URL"), "requires PostgreSQL test database")
class ProjectLabelTest(unittest.TestCase):
    def setUp(self):
        self.schema = 'labels_' + uuid.uuid4().hex
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.previous = (os.environ.get('DATABASE_URL'), os.environ.get('PGOPTIONS'))
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'CREATE SCHEMA {self.schema}')
        os.environ['DATABASE_URL'] = self.url
        os.environ['PGOPTIONS'] = f'-c search_path={self.schema}'
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            self.users = {name: {**db.execute(
                "INSERT INTO users(name,email,password_hash) VALUES(%s,%s,'x') RETURNING id,name",
                (name, name + '@example.test')).fetchone(), 'is_admin': False, 'can_create': True}
                for name in ('owner', 'dev', 'other')}
        self.client = TestClient(app.app)
        self.addCleanup(app.app.dependency_overrides.clear)
        self.first, self.second = self.create('First', ['Backend']), self.create('Second', [])
        with app.connect() as db:
            db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,'developer')",
                       (self.first, self.users['dev']['id']))

    def tearDown(self):
        for key, value in zip(('DATABASE_URL', 'PGOPTIONS'), self.previous):
            os.environ.pop(key, None) if value is None else os.environ.__setitem__(key, value)
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def call(self, who, method, path, **kwargs):
        app.app.dependency_overrides[app.current_user] = lambda: self.users[who]
        return self.client.request(method, '/api' + path, **kwargs)

    def create(self, name, labels):
        response = self.call('owner', 'POST', '/projects', json={'name': name, 'labels': labels})
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual([label['name'] for label in response.json()['labels']], labels)
        return response.json()['id']

    def put(self, who, project, names):
        return self.call(who, 'PUT', f'/projects/{project}/labels', json={'names': names})

    def names(self, who='owner'):
        return {p['id']: [label['name'] for label in p['labels']] for p in self.call(who, 'GET', '/projects').json()}

    def test_labels_are_shared_between_projects_ignoring_case(self):
        shared = self.put('owner', self.second, [' backend ', 'Alpha']).json()
        self.assertEqual([label['name'] for label in shared], ['Alpha', 'Backend'])
        first = next(p for p in self.call('owner', 'GET', '/projects').json() if p['id'] == self.first)
        self.assertIn(first['labels'][0], shared)

    def test_hidden_labels_do_not_determine_spelling_or_identity(self):
        hidden = self.put('owner', self.first, ['Confidential']).json()[0]
        other = self.call('other', 'POST', '/projects', json={'name': 'Private', 'labels': ['confidential']}).json()
        own = other['labels'][0]
        self.assertNotEqual(hidden['id'], own['id'])
        self.assertEqual(own['name'], 'confidential')
        self.assertEqual(self.put('other', other['id'], ['CONFIDENTIAL']).json(), [own])
        self.assertEqual(self.names('other'), {other['id']: ['confidential']})
        self.assertEqual(self.names('owner')[self.first], ['Confidential'])

    def test_reuse_stops_after_access_is_revoked(self):
        hidden = self.put('owner', self.first, ['Internal']).json()[0]
        other = self.call('other', 'POST', '/projects', json={'name': 'Other'}).json()['id']
        with app.connect() as db:
            db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES (%s,%s,'developer')",
                       (self.first, self.users['other']['id']))
        self.assertEqual(self.put('other', other, ['internal']).json(), [hidden])
        self.put('other', other, [])
        with app.connect() as db:
            db.execute('DELETE FROM project_members WHERE project_id=%s AND user_id=%s',
                       (self.first, self.users['other']['id']))
        own = self.put('other', other, ['internal']).json()[0]
        self.assertNotEqual(hidden['id'], own['id'])
        self.assertEqual(self.names('other'), {other: ['internal']})

    def test_deleting_project_removes_only_last_use(self):
        self.put('owner', self.first, ['Backend', 'Private'])
        self.put('owner', self.second, ['Backend'])
        self.assertEqual(self.call('owner', 'PUT', f'/projects/{self.first}/archive').status_code, 204)
        self.assertEqual(self.call('owner', 'DELETE', f'/projects/{self.first}?confirm_name=First').status_code, 204)
        with app.connect() as db:
            self.assertEqual([row['name'] for row in db.execute('SELECT name FROM project_labels')], ['Backend'])

    def test_upgrade_preserves_links_and_prunes_orphans(self):
        before = self.put('owner', self.first, ['Backend']).json()
        with app.connect() as db:
            db.execute('CREATE UNIQUE INDEX project_labels_name ON project_labels (lower(name))')
            db.execute("INSERT INTO project_labels(name) VALUES ('Unused')")
            app.migrate(db)
            app.migrate(db)
            self.assertEqual([row['name'] for row in db.execute('SELECT name FROM project_labels')], ['Backend'])
            self.assertIsNone(db.execute("SELECT to_regclass('project_labels_name') AS idx").fetchone()['idx'])
        self.assertEqual(self.put('owner', self.first, ['BACKEND']).json(), before)

    def test_unused_labels_are_removed_but_shared_ones_stay(self):
        self.put('owner', self.second, ['Backend', 'Temp'])
        self.assertEqual(self.put('owner', self.second, []).json(), [])
        with app.connect() as db:
            self.assertEqual([r['name'] for r in db.execute('SELECT name FROM project_labels')], ['Backend'])

    def test_only_project_administrators_change_labels(self):
        self.assertEqual(self.put('dev', self.first, ['X']).status_code, 403)
        self.assertIn(self.put('other', self.first, ['X']).status_code, (403, 404))
        self.assertEqual(self.call('owner', 'PUT', f'/projects/{self.first}/archive').status_code, 204)
        self.assertIn(self.put('owner', self.first, ['X']).status_code, (403, 409))
        self.assertEqual(self.names()[self.first], ['Backend'])

    def test_labels_of_inaccessible_projects_are_not_listed(self):
        self.put('owner', self.second, ['Secret'])
        self.assertEqual(self.names('dev'), {self.first: ['Backend']})
        self.assertEqual(self.names('other'), {})

    def test_changes_are_audited_once(self):
        self.put('owner', self.first, ['Ops'])
        self.put('owner', self.first, ['ops'])
        with app.connect() as db:
            rows = db.execute("SELECT detail FROM audit_log WHERE action='project_labels_changed'").fetchall()
        self.assertEqual([r['detail'] for r in rows], [{'labels': ['Ops']}])

    def test_developer_dashboard_lists_member_projects(self):
        people = {p['name']: p for p in self.call('owner', 'GET', '/dashboard/developers').json()}
        self.assertEqual(people['owner']['project_ids'], sorted([self.first, self.second]))
        self.assertEqual((people['dev']['project_ids'], people['dev']['project_count']), ([self.first], 1))
