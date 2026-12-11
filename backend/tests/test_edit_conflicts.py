"""PostgreSQL tests: a save that would overwrite a newer change is refused."""
import os
import unittest
import uuid
from datetime import date
from pathlib import Path

import psycopg
from fastapi import HTTPException

from backend import app


@unittest.skipUnless(os.getenv("TASKLINE_TEST_DATABASE_URL"), "requires PostgreSQL test database")
class EditConflictTest(unittest.TestCase):
    def setUp(self):
        self.schema = 'conflict_' + uuid.uuid4().hex
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.previous = (os.environ.get('DATABASE_URL'), os.environ.get('PGOPTIONS'))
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
        self.task = app.create_task(self.project, app.TaskInput(title='T', description='first', planned_start=date(2026, 1, 1), due_date=date(2026, 1, 9)), self.user)['id']

    def tearDown(self):
        for key, value in zip(('DATABASE_URL', 'PGOPTIONS'), self.previous):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def text(self):
        with app.connect() as db:
            return db.execute('SELECT title,description FROM tasks WHERE id=%s', (self.task,)).fetchone()

    def test_text_saves_when_base_matches(self):
        app.edit_task_text(self.project, self.task, app.TaskText(title='T2', description='second', base_title='T', base_description='first'), self.user)
        self.assertEqual(self.text(), {'title': 'T2', 'description': 'second'})

    def test_text_refused_when_someone_changed_it(self):
        app.edit_task_text(self.project, self.task, app.TaskText(title='T', description='theirs'), self.user)
        with self.assertRaises(HTTPException) as raised:
            app.edit_task_text(self.project, self.task, app.TaskText(title='T', description='mine', base_title='T', base_description='first'), self.user)
        self.assertEqual(raised.exception.status_code, 409)
        self.assertEqual(self.text()['description'], 'theirs')

    def test_text_without_base_still_overwrites(self):
        app.edit_task_text(self.project, self.task, app.TaskText(title='T', description='theirs'), self.user)
        app.edit_task_text(self.project, self.task, app.TaskText(title='T', description='mine'), self.user)
        self.assertEqual(self.text()['description'], 'mine')

    def test_text_base_ignores_line_ending_and_edge_whitespace(self):
        with app.connect() as db:
            db.execute("UPDATE tasks SET description=%s WHERE id=%s", ('a\r\nb', self.task))
        app.edit_task_text(self.project, self.task, app.TaskText(title='T', description='c', base_title='T', base_description='a\nb '), self.user)
        self.assertEqual(self.text()['description'], 'c')

    def test_schedule_conflict(self):
        base = dict(has_base=True, base_planned_start=date(2026, 1, 1), base_due_date=date(2026, 1, 9))
        app.schedule_task(self.project, self.task, app.ScheduleUpdate(planned_start=date(2026, 1, 1), due_date=date(2026, 1, 20)), self.user)
        with self.assertRaises(HTTPException) as raised:
            app.schedule_task(self.project, self.task, app.ScheduleUpdate(planned_start=date(2026, 1, 2), due_date=date(2026, 1, 12), **base), self.user)
        self.assertEqual(raised.exception.status_code, 409)
        ok = app.schedule_task(self.project, self.task, app.ScheduleUpdate(planned_start=date(2026, 1, 2), due_date=date(2026, 1, 12),
                                                                           has_base=True, base_planned_start=date(2026, 1, 1), base_due_date=date(2026, 1, 20)), self.user)
        self.assertEqual(ok['due_date'], date(2026, 1, 12))

    def test_parent_schedule_ignores_derived_due_date_in_base(self):
        child = app.create_task(self.project, app.TaskInput(title='C', parent_id=self.task, planned_start=date(2026, 1, 1), due_date=date(2026, 1, 5)), self.user)['id']
        self.assertTrue(child)
        app.schedule_task(self.project, self.task, app.ScheduleUpdate(planned_start=date(2026, 1, 2), has_base=True,
                                                                      base_planned_start=date(2026, 1, 1), base_due_date=date(2030, 1, 1)), self.user)


if __name__ == '__main__':
    unittest.main()
