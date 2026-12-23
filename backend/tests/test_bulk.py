"""PostgreSQL tests: bulk task changes are all-or-nothing."""
import os
import unittest
import uuid
from pathlib import Path

import psycopg
from fastapi import HTTPException
from pydantic import ValidationError
from starlette.requests import Request

from backend import app, bulk


def request():
    return Request({'type': 'http', 'headers': [], 'method': 'POST', 'path': '/'})


@unittest.skipUnless(os.getenv("TASKLINE_TEST_DATABASE_URL"), "requires PostgreSQL test database")
class BulkTest(unittest.TestCase):
    def setUp(self):
        self.schema = 'bulk_' + uuid.uuid4().hex
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.previous = (os.environ.get('DATABASE_URL'), os.environ.get('PGOPTIONS'))
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'CREATE SCHEMA {self.schema}')
        os.environ['DATABASE_URL'] = self.url
        os.environ['PGOPTIONS'] = f'-c search_path={self.schema}'
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            def user(name):
                return db.execute("INSERT INTO users(name,email,password_hash) VALUES(%s,%s,'x') RETURNING id", (name, name + '@example.test')).fetchone()['id']
            self.admin, self.dev, self.req = user('admin'), user('dev'), user('req')
            self.project = db.execute("INSERT INTO projects(name,owner_id) VALUES('P',%s) RETURNING id", (self.admin,)).fetchone()['id']
            for uid, role in ((self.admin, 'admin'), (self.dev, 'developer'), (self.req, 'requester')):
                db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,%s)", (self.project, uid, role))
            self.tag = db.execute("INSERT INTO project_tags(project_id,name) VALUES(%s,'t') RETURNING id", (self.project,)).fetchone()['id']
        self.users = {uid: {'id': uid, 'is_admin': False} for uid in (self.admin, self.dev, self.req)}
        self.tasks = [app.create_task(self.project, app.TaskInput(title=f'T{i}'), self.users[self.admin])['id'] for i in range(4)]

    def tearDown(self):
        for key, value in zip(('DATABASE_URL', 'PGOPTIONS'), self.previous):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def run_bulk(self, who, **body):
        route = next(r for r in bulk.router_for(app).routes if r.path.endswith('/tasks/bulk'))
        return route.endpoint(self.project, bulk.BulkInput(**body), request(), self.users[who])

    def statuses(self):
        with app.connect() as db:
            return {r['id']: (r['status'], r['assignee_id']) for r in db.execute('SELECT id,status,assignee_id FROM tasks')}

    def test_claim_many(self):
        result = self.run_bulk(self.dev, task_ids=self.tasks, action='claim')
        self.assertEqual(result, {'changed': 4})
        self.assertEqual({v for v in self.statuses().values()}, {('doing', self.dev)})

    def test_group_tags_allowed_but_even_empty_groups_block_bulk_scheduling_and_claim(self):
        group = app.create_task(self.project, app.TaskInput(title="Group", task_kind="group"), self.users[self.dev])["id"]
        targets = [self.tasks[0], group]
        self.assertEqual(self.run_bulk(self.dev, task_ids=targets, action="tag", tag_id=self.tag), {"changed": 2})
        for action in ("claim", "due_date"):
            result = self.run_bulk(self.dev, task_ids=targets, action=action)
            self.assertEqual(result.status_code, 409)
        self.assertEqual(self.statuses()[self.tasks[0]], ("todo", None))
        with app.connect() as db:
            self.assertIsNotNone(db.execute("SELECT due_date FROM tasks WHERE id=%s", (self.tasks[0],)).fetchone()["due_date"])
            self.assertIsNone(db.execute("SELECT due_date FROM tasks WHERE id=%s", (group,)).fetchone()["due_date"])

    def test_one_refusal_changes_nothing(self):
        app.change_task(self.project, self.tasks[0], app.TaskAction(action='claim'), self.users[self.admin])  # someone else owns it
        response = self.run_bulk(self.dev, task_ids=self.tasks, action='claim')
        self.assertEqual(response.status_code, 409)
        import json
        body = json.loads(response.body)
        self.assertEqual([f['task_id'] for f in body['failures']], [self.tasks[0]])
        self.assertEqual(self.statuses()[self.tasks[1]], ('todo', None))

    def test_assign_requires_manager_and_member(self):
        self.run_bulk(self.dev, task_ids=self.tasks[:2], action='claim')
        with self.assertRaises(HTTPException) as raised:
            self.run_bulk(self.dev, task_ids=self.tasks[:2], action='assign', user_id=self.dev)
        self.assertEqual(raised.exception.status_code, 403)
        self.assertEqual(self.run_bulk(self.admin, task_ids=self.tasks[:2], action='assign', user_id=self.admin), {'changed': 2})
        response = self.run_bulk(self.admin, task_ids=self.tasks[:2], action='assign', user_id=self.req + 999)
        self.assertEqual(response.status_code, 409)

    def test_tag_untag_and_due_date(self):
        self.run_bulk(self.dev, task_ids=self.tasks, action='tag', tag_id=self.tag)
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM task_tags').fetchone()['n'], 4)
        self.run_bulk(self.dev, task_ids=self.tasks[:2], action='untag', tag_id=self.tag)
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM task_tags').fetchone()['n'], 2)
        from datetime import date
        self.run_bulk(self.dev, task_ids=self.tasks, action='due_date', due_date=date(2030, 5, 1))
        with app.connect() as db:
            self.assertEqual({r['due_date'] for r in db.execute('SELECT due_date FROM tasks')}, {date(2030, 5, 1)})

    def test_requesters_and_foreign_ids_are_refused(self):
        with self.assertRaises(HTTPException) as raised:
            self.run_bulk(self.req, task_ids=self.tasks, action='claim')
        self.assertEqual(raised.exception.status_code, 403)
        response = self.run_bulk(self.dev, task_ids=[self.tasks[0], 999999], action='claim')
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.statuses()[self.tasks[0]], ('todo', None))

    def test_input_limits(self):
        for body in ({'task_ids': [], 'action': 'claim'}, {'task_ids': list(range(1, 202)), 'action': 'claim'},
                     {'task_ids': [1], 'action': 'assign'}, {'task_ids': [1], 'action': 'tag'}, {'task_ids': [1], 'action': 'nope'}):
            with self.assertRaises(ValidationError):
                bulk.BulkInput(**body)
        self.assertEqual(bulk.BulkInput(task_ids=[3, 3, 4], action='claim').task_ids, [3, 4])


if __name__ == '__main__':
    unittest.main()
