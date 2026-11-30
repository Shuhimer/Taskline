"""PostgreSQL integration tests; set TASKLINE_TEST_DATABASE_URL to run."""
import os
import unittest
import uuid
from datetime import date
from pathlib import Path

import psycopg
from fastapi import HTTPException

from backend import app


@unittest.skipUnless(os.getenv("TASKLINE_TEST_DATABASE_URL"), "requires PostgreSQL test database")
class DueDatesTest(unittest.TestCase):
    def setUp(self):
        self.schema = 'due_test_' + uuid.uuid4().hex
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.previous_url = os.environ.get('DATABASE_URL')
        self.previous_options = os.environ.get('PGOPTIONS')
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'CREATE SCHEMA {self.schema}')
        os.environ['DATABASE_URL'] = self.url
        os.environ['PGOPTIONS'] = f'-c search_path={self.schema}'
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            uid = db.execute("INSERT INTO users(name,email,password_hash) VALUES('A','a@example.test','x') RETURNING id").fetchone()['id']
            self.project = db.execute("INSERT INTO projects(name,owner_id) VALUES('P',%s) RETURNING id", (uid,)).fetchone()['id']
            db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,'admin')", (self.project, uid))
        self.user = {'id': uid, 'is_admin': False}

    def tearDown(self):
        if self.previous_url is None:
            os.environ.pop('DATABASE_URL', None)
        else:
            os.environ['DATABASE_URL'] = self.previous_url
        if self.previous_options is None:
            os.environ.pop('PGOPTIONS', None)
        else:
            os.environ['PGOPTIONS'] = self.previous_options
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def create(self, title, parent=None, due=None):
        return app.create_task(self.project, app.TaskInput(title=title, parent_id=parent, planned_start=None, due_date=due), self.user)['id']

    def dates(self):
        with app.connect() as db:
            return {r['id']: r['due_date'] for r in db.execute('SELECT id,due_date FROM tasks')}

    def test_tree_updates_and_existing_data(self):
        d1, d2 = date(2026, 1, 1), date(2026, 2, 1)
        root = self.create('root', due=d2)
        branch = self.create('branch', root, d2)
        leaf = self.create('leaf', branch, d1)
        sibling = self.create('sibling', root, d2)
        self.assertEqual(self.dates(), {root: d2, branch: d1, leaf: d1, sibling: d2})
        result = app.schedule_task(self.project, root, app.TaskSchedule(planned_start=date(2027, 1, 1), due_date=d1), self.user)
        self.assertEqual(result['due_date'], d2)
        with self.assertRaises(HTTPException):
            app.schedule_task(self.project, leaf, app.TaskSchedule(planned_start=d2, due_date=d1), self.user)
        app.schedule_task(self.project, sibling, app.TaskSchedule(due_date=None), self.user)
        self.assertEqual(self.dates()[root], d1)
        app.move_task(self.project, leaf, app.ParentChange(parent_id=root), self.user)
        self.assertEqual(self.dates()[branch], d1)  # Last derived date becomes the leaf's own date.
        app.schedule_task(self.project, leaf, app.TaskSchedule(due_date=d2), self.user)
        with app.connect() as db:
            db.execute('UPDATE tasks SET due_date=NULL WHERE id=%s', (root,))
            db.execute('SELECT taskline_refresh_due_dates()')
        self.assertEqual(self.dates()[root], d2)
        app.change_task(self.project, leaf, app.TaskAction(action='reject'), self.user)
        app.delete_task(self.project, leaf, self.user)
        self.assertEqual(self.dates()[root], d1)
