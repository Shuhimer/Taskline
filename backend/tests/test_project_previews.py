"""Set TASKLINE_TEST_DATABASE_URL to run PostgreSQL tests."""
import os
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
from fastapi import HTTPException
from pydantic import ValidationError
from backend import app


class ProjectFieldsTest(unittest.TestCase):
    def test_null_empty_and_unknown_are_rejected(self):
        for values in ({}, {'name': None}, {'public_intake': None}, {'unknown': 'x'}):
            with self.assertRaises(ValidationError): app.ProjectFields(**values)


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class ProjectPreviewsTest(unittest.TestCase):
    def setUp(self):
        self.schema = 'preview_test_' + uuid.uuid4().hex
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.prev_url, self.prev_options = os.environ.get('DATABASE_URL'), os.environ.get('PGOPTIONS')
        with psycopg.connect(self.url, autocommit=True) as db: db.execute(f'CREATE SCHEMA {self.schema}')
        os.environ['DATABASE_URL'] = self.url
        os.environ['PGOPTIONS'] = f'-c search_path={self.schema}'
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            self.ids = [db.execute('INSERT INTO users(name,email,password_hash) VALUES(%s,%s,%s) RETURNING id', (str(i), f'{i}@test.example', 'x')).fetchone()['id'] for i in range(2)]
            self.projects = [db.execute('INSERT INTO projects(name,description,owner_id) VALUES(%s,%s,%s) RETURNING id', (f'P{i}', 'original', self.ids[0])).fetchone()['id'] for i in range(2)]
            for p in self.projects:
                db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,'admin')", (p, self.ids[0]))
            db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,'developer')", (self.projects[0], self.ids[1]))
        self.user = {'id': self.ids[0], 'is_admin': False}

    def tearDown(self):
        for key, value in [('DATABASE_URL', self.prev_url), ('PGOPTIONS', self.prev_options)]:
            if value is None: os.environ.pop(key, None)
            else: os.environ[key] = value
        with psycopg.connect(self.url, autocommit=True) as db: db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def test_partial_updates_preserve_concurrent_fields(self):
        def change(fields): app.update_project_fields(self.projects[0], app.ProjectFields(**fields), self.user)
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(change, [{'description': 'updated'}, {'public_intake': True}]))
        with app.connect() as db:
            project = db.execute('SELECT name,description,public_intake FROM projects WHERE id=%s', (self.projects[0],)).fetchone()
        self.assertEqual(project, {'name': 'P0', 'description': 'updated', 'public_intake': True})

    def test_owner_preview_is_read_only_and_rechecks_permissions(self):
        p = self.projects[0]
        preview = app.preview_owner_transfer(p, self.ids[1], self.user)
        self.assertEqual((preview['current_owner_id'], preview['new_owner']['role'], preview['new_owner_role']), (self.ids[0], 'developer', 'admin'))
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT owner_id FROM projects WHERE id=%s', (p,)).fetchone()['owner_id'], self.ids[0])
            db.execute('DELETE FROM project_members WHERE project_id=%s AND user_id=%s', (p, self.ids[1]))
        with self.assertRaises(HTTPException): app.transfer_owner(p, app.MemberTarget(user_id=self.ids[1]), self.user)

    def test_subtree_preview_and_execution_revalidate(self):
        src, dest = self.projects
        with app.connect() as db:
            root = db.execute("INSERT INTO tasks(project_id,title,sort_position) VALUES(%s,'Root',1) RETURNING id", (src,)).fetchone()['id']
            child = db.execute("INSERT INTO tasks(project_id,parent_id,title,sort_position,status,assignee_id) VALUES(%s,%s,'Child',2,'doing',%s) RETURNING id", (src, root, self.ids[1])).fetchone()['id']
            other = db.execute("INSERT INTO tasks(project_id,title,sort_position) VALUES(%s,'Other',3) RETURNING id", (src,)).fetchone()['id']
            db.execute('INSERT INTO task_relations(project_id,first_id,second_id) VALUES(%s,%s,%s)', (src, min(child,other), max(child,other)))
            db.execute("INSERT INTO task_comments(task_id,author_id,body) VALUES(%s,%s,'comment')", (child, self.ids[0]))
        preview = app.preview_task_transfer(src, dest, [root], self.user)
        self.assertEqual(preview['task_ids'], [root, child])
        self.assertEqual((preview['moved_count'], preview['requeued_count'], preview['removed_cross_project_links'], preview['comment_count']), (2, 1, 1, 1))
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT project_id FROM tasks WHERE id=%s', (child,)).fetchone()['project_id'], src)
            db.execute('DELETE FROM project_members WHERE project_id=%s AND user_id=%s', (dest, self.ids[0]))
        with self.assertRaises(HTTPException): app.transfer_tasks(src, app.TaskTransfer(destination_project_id=dest, task_ids=[root]), self.user)

    def test_preview_matches_completed_transfer(self):
        src, dest = self.projects
        with app.connect() as db:
            root = db.execute("INSERT INTO tasks(project_id,title,sort_position) VALUES(%s,'Root',1) RETURNING id", (src,)).fetchone()['id']
            child = db.execute("INSERT INTO tasks(project_id,parent_id,title,sort_position) VALUES(%s,%s,'Child',2) RETURNING id", (src, root)).fetchone()['id']
        preview = app.preview_task_transfer(src, dest, [root, child], self.user)
        result = app.transfer_tasks(src, app.TaskTransfer(destination_project_id=dest, task_ids=[root, child]), self.user)
        self.assertEqual(result['moved_count'], preview['moved_count'])
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM tasks WHERE project_id=%s AND id=ANY(%s)', (dest, preview['task_ids'])).fetchone()['n'], 2)
