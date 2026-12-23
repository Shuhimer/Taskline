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

    def test_transfer_subtree_preserves_related_data_and_permissions(self):
        d1, d2 = date(2026, 1, 1), date(2026, 2, 1)
        root = self.create('root', due=d2)
        branch = self.create('branch', root, d2)
        leaf = self.create('leaf', branch, d2)
        closed = self.create('closed', branch, d1)
        active = self.create('active', branch, d1)
        other = self.create('other', root, d1)
        with app.connect() as db:
            outsider = db.execute("INSERT INTO users(name,email,password_hash) VALUES('B','b@example.test','x') RETURNING id").fetchone()['id']
            dest = db.execute("INSERT INTO projects(name,owner_id,public_intake) VALUES('D',%s,true) RETURNING id", (outsider,)).fetchone()['id']
            db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,'developer')", (dest, self.user['id']))
            db.execute("UPDATE tasks SET status='doing',assignee_id=%s,manual_progress=50,started_at=now() WHERE id=%s", (outsider, leaf))
            db.execute("UPDATE tasks SET status='done',assignee_id=%s,ended_at=now() WHERE id=%s", (outsider, closed))
            db.execute("UPDATE tasks SET status='doing',assignee_id=%s,manual_progress=30 WHERE id=%s", (self.user['id'], active))
            tag = db.execute("INSERT INTO project_tags(project_id,name) VALUES(%s,'Urgent') RETURNING id", (self.project,)).fetchone()['id']
            dest_tag = db.execute("INSERT INTO project_tags(project_id,name) VALUES(%s,'Urgent') RETURNING id", (dest,)).fetchone()['id']
            db.execute("INSERT INTO task_tags(project_id,task_id,tag_id) VALUES(%s,%s,%s)", (self.project, leaf, tag))
            db.execute("INSERT INTO task_relations VALUES(%s,%s,%s),(%s,%s,%s)", (self.project, branch, leaf, self.project, leaf, other))
            db.execute("INSERT INTO task_comments(task_id,author_id,body) VALUES(%s,%s,'note')", (leaf, outsider))
            db.execute("INSERT INTO task_attachments(task_id,uploaded_by,filename,size_bytes,content) VALUES(%s,%s,'file',1,%s)", (leaf, outsider, b'x'))
        result = app.transfer_tasks(self.project, app.TaskTransfer(destination_project_id=dest, task_ids=[branch, leaf, branch]), self.user)
        self.assertEqual(result, {'moved_count': 4})
        with app.connect() as db:
            rows = {r['id']: r for r in db.execute('SELECT * FROM tasks')}
            self.assertEqual((rows[branch]['project_id'], rows[branch]['parent_id']), (dest, None))
            self.assertEqual((rows[leaf]['project_id'], rows[leaf]['parent_id'], rows[leaf]['status'], rows[leaf]['assignee_id'], rows[leaf]['manual_progress']), (dest, branch, 'todo', None, 0))
            self.assertEqual((rows[closed]['status'], rows[closed]['assignee_id']), ('done', outsider))
            self.assertEqual((rows[active]['status'], rows[active]['assignee_id'], rows[active]['manual_progress']), ('doing', self.user['id'], 30))
            self.assertEqual(rows[root]['due_date'], d1)
            self.assertEqual(db.execute('SELECT project_id,task_id,tag_id FROM task_tags').fetchone(), {'project_id': dest, 'task_id': leaf, 'tag_id': dest_tag})
            self.assertEqual(db.execute('SELECT project_id,first_id,second_id FROM task_relations').fetchall(), [{'project_id': dest, 'first_id': branch, 'second_id': leaf}])
            self.assertEqual(db.execute('SELECT body FROM task_comments').fetchone()['body'], 'note')
            self.assertEqual(db.execute('SELECT content FROM task_attachments').fetchone()['content'], b'x')
            self.assertFalse(db.execute('SELECT 1 FROM task_history WHERE task_id=%s AND project_id<>%s', (leaf, dest)).fetchone())
            self.assertTrue(db.execute("SELECT 1 FROM task_history WHERE task_id=%s AND project_id=%s AND action='transfer'", (leaf, dest)).fetchone())
        self.assertEqual({p['id']: p['role'] for p in app.projects(self.user)}[dest], 'developer')
        with self.assertRaises(HTTPException) as error:
            app.transfer_tasks(dest, app.TaskTransfer(destination_project_id=self.project, task_ids=[leaf, 999999]), self.user)
        self.assertEqual(error.exception.status_code, 404)
        with app.connect() as db:
            db.execute('DELETE FROM project_members WHERE project_id=%s AND user_id=%s', (dest, self.user['id']))
            db.execute('UPDATE projects SET owner_id=%s WHERE id=%s', (outsider, dest))
        with self.assertRaises(HTTPException) as error:
            app.transfer_tasks(self.project, app.TaskTransfer(destination_project_id=dest, task_ids=[other]), self.user)
        self.assertEqual(error.exception.status_code, 403)
        self.assertEqual(self.dates()[other], d1)

    def test_paged_task_search_and_detail_match_workspace(self):
        root = self.create('Root', due=date(2026, 6, 1))
        branch = self.create('Branch', root, date(2026, 5, 1))
        done = self.create('Done leaf', branch, date(2026, 4, 1))
        doing = self.create('Doing leaf', branch, date(2026, 5, 1))
        rejected = self.create('Rejected leaf', root, date(2026, 6, 1))
        todo = self.create('Todo leaf', root, date(2026, 3, 1))
        with app.connect() as db:
            db.execute("UPDATE tasks SET status='done',assignee_id=%s,started_at=now(),ended_at=now() WHERE id=%s", (self.user['id'], done))
            db.execute("UPDATE tasks SET status='doing',assignee_id=%s,manual_progress=60,started_at=now() WHERE id=%s", (self.user['id'], doing))
            db.execute("UPDATE tasks SET status='rejected' WHERE id=%s", (rejected,))
            tag = db.execute("INSERT INTO project_tags(project_id,name) VALUES(%s,'Find me') RETURNING id", (self.project,)).fetchone()['id']
            db.execute("INSERT INTO task_tags VALUES(%s,%s,%s)", (self.project, doing, tag))
            db.execute("INSERT INTO task_comments(task_id,author_id,body) VALUES(%s,%s,'hello')", (done, self.user['id']))
        expected = {r['id']: r for r in app.project_workspace(self.project, self.user, include_closed=True)['tasks']}
        for task_id in expected:
            actual = app.get_task_detail(self.project, task_id, self.user)
            self.assertEqual(actual, expected[task_id])
        page = app.search_tasks(self.project, self.user, limit=2)
        self.assertTrue(page['has_more'])
        self.assertEqual([r['id'] for r in page['tasks']], [todo, doing])
        page2 = app.search_tasks(self.project, self.user, limit=2, offset=2)
        self.assertEqual([r['id'] for r in page2['tasks']], [branch, root])
        self.assertFalse(page2['has_more'])
        self.assertEqual([r['id'] for r in app.search_tasks(self.project, self.user, status='done')['tasks']], [done])
        self.assertEqual([r['id'] for r in app.search_tasks(self.project, self.user, status='doing')['tasks']], [doing, branch, root])
        self.assertEqual([r['id'] for r in app.search_tasks(self.project, self.user, tag_id=tag, q='DOING', assignee_id=self.user['id'], parent_id=branch, due_from=date(2026, 5, 1), due_to=date(2026, 5, 1))['tasks']], [doing])
        self.assertEqual([r['id'] for r in app.search_tasks(self.project, self.user, root_only=True)['tasks']], [root])
        self.assertEqual([r['id'] for r in app.search_tasks(self.project, self.user, task_id=done, include_closed=True)['tasks']], [done])
        ids = [doing, done, root, root, 999999]
        page = app.search_tasks(self.project, self.user, task_ids=ids, include_closed=True, limit=2)
        self.assertEqual([r['id'] for r in page['tasks']], [doing, done])
        self.assertTrue(page['has_more'])
        page2 = app.search_tasks(self.project, self.user, task_ids=ids, include_closed=True, limit=2, offset=2)
        self.assertEqual([r['id'] for r in page2['tasks']], [root])
        self.assertFalse(page2['has_more'])
        self.assertEqual([r['id'] for r in app.search_tasks(self.project, self.user, task_ids=ids)['tasks']], [doing, root])
        with self.assertRaises(HTTPException):
            app.get_task_detail(self.project, 999999, self.user)

    def test_task_search_http_validation_and_authorization(self):
        from fastapi.testclient import TestClient
        task = self.create('Find by title')
        app.app.dependency_overrides[app.current_user] = lambda: self.user
        try:
            client = TestClient(app.app)
            base = f'/api/projects/{self.project}/tasks'
            response = client.get(base, params={'q': 'FIND', 'limit': 1})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['tasks'][0]['id'], task)
            response = client.get(base, params={'task_ids': [task, task + 1000]})
            self.assertEqual(response.status_code, 200)
            self.assertEqual([row['id'] for row in response.json()['tasks']], [task])
            self.assertEqual(client.get(base, params={'task_ids': [task, 0]}).status_code, 422)
            self.assertEqual(client.get(base, params={'limit': 101}).status_code, 422)
            self.assertEqual(client.get(base + '/' + str(task)).status_code, 200)
            outsider = {'id': self.user['id'] + 99999, 'is_admin': False}
            app.app.dependency_overrides[app.current_user] = lambda: outsider
            self.assertEqual(client.get(base).status_code, 404)
            self.assertEqual(client.get(base, params={'task_ids': [task]}).status_code, 404)
            self.assertEqual(client.get(base + '/' + str(task)).status_code, 404)
        finally:
            app.app.dependency_overrides.pop(app.current_user, None)

    def group(self, parent=None):
        data = app.TaskInput(title='Folder', parent_id=parent, task_kind='group')
        return app.create_task(self.project, data, self.user)['id']

    def test_nested_groups_pass_through_dates_and_progress_without_own_deadlines(self):
        yesterday = date(2001, 1, 1)
        root = self.create('Root')
        group = self.group(root)
        nested = self.group(group)
        empty = self.group(nested)
        leaves = [self.create(str(i), parent, yesterday) for i, parent in enumerate([nested, group, root])]
        with app.connect() as db:
            for task, value in zip(leaves, [20, 40, 90]):
                db.execute("UPDATE tasks SET status='doing', manual_progress=%s, assignee_id=%s WHERE id=%s",
                           (value, self.user['id'], task))
            db.execute("SELECT taskline_refresh_due_dates()")
        workspace = app.project_workspace(self.project, self.user)
        self.assertEqual(workspace['totals'], dict(total=3, active=3, completed=0, progress=50))
        rows = {r['id']: r for r in workspace['tasks']}
        self.assertEqual(rows[root]['due_date'], yesterday)
        self.assertTrue(rows[root]['overdue'])
        self.assertEqual(rows[group]['progress'], 30)
        self.assertEqual(rows[nested]['progress'], 20)
        self.assertIsNone(rows[empty]['progress'])
        for key in (group, nested, empty):
            self.assertFalse(rows[key]['is_actionable'] or rows[key]['overdue'])
            self.assertIsNone(rows[key]['planned_start'])
            self.assertIsNone(rows[key]['due_date'])
        self.assertEqual(rows, {r['id']: r for r in app.search_tasks(self.project, self.user)['tasks']})
        for key in rows:
            self.assertEqual(rows[key], app.get_task_detail(self.project, key, self.user))
        app.move_task(self.project, group, app.ParentChange(parent_id=None), self.user)
        self.assertEqual(app.project_workspace(self.project, self.user)['totals']['progress'], 50)
        app.move_task(self.project, leaves[0], app.ParentChange(parent_id=root), self.user)
        app.delete_task(self.project, empty, self.user)
        self.assertIsNone(self.dates()[nested])
        app.delete_task(self.project, nested, self.user)

    def test_converting_a_completed_parent_clears_only_its_own_dates(self):
        root = self.create("Root")
        branch = self.create("Parent", root)
        leaf = self.create("Work", branch, date(2026, 6, 2))
        for action in ("claim", "complete"):
            app.change_task(self.project, leaf, app.TaskAction(action=action), self.user)

        def convert(kind):
            row = app.get_task_detail(self.project, branch, self.user)
            data = app.TaskKindChange(task_kind=kind, base_kind=row["task_kind"], base_version=row["kind_version"])
            app.set_task_kind(self.project, branch, data, self.user)

        convert("group")
        rows = {r["id"]: r for r in app.project_workspace(self.project, self.user, include_closed=True)["tasks"]}
        self.assertEqual(rows[branch]["task_kind"], "group")
        self.assertEqual(rows[branch]["progress"], 100)
        self.assertEqual(rows[branch], app.get_task_detail(self.project, branch, self.user))
        for field in ("planned_start", "due_date", "started_at", "ended_at"):
            self.assertIsNone(rows[branch][field])
        convert("task")
        restored = app.get_task_detail(self.project, branch, self.user)
        self.assertEqual(restored["task_kind"], "task")
        for field in ("due_date", "started_at", "ended_at"):
            self.assertIsNotNone(rows[leaf][field])
            self.assertEqual(rows[root][field], rows[leaf][field])
            self.assertEqual(restored[field], rows[leaf][field])

    def test_group_conversion_permissions_history_and_concurrent_edits(self):
        from fastapi.testclient import TestClient
        task = self.create('Convert', due=date(2026, 7, 1))
        base = f'/api/projects/{self.project}/tasks'
        path = f'{base}/{task}'
        with app.connect() as db:
            dev = db.execute("INSERT INTO users(name,email,password_hash) VALUES('Dev','dev@test.com','x') RETURNING id").fetchone()
            guest = db.execute("INSERT INTO users(name,email,password_hash) VALUES('Guest','guest@test.com','x') RETURNING id").fetchone()
            db.execute("INSERT INTO project_members VALUES(%s,%s,'developer')", (self.project, dev['id']))
            db.execute("UPDATE projects SET public_intake=true WHERE id=%s", (self.project,))
        actor = dict(guest, is_admin=False)
        app.app.dependency_overrides[app.current_user] = lambda: actor
        self.addCleanup(app.app.dependency_overrides.pop, app.current_user)
        client = TestClient(app.app)
        self.addCleanup(client.close)
        body = dict(title='Folder', task_kind='group')
        self.assertEqual(client.post(base, json=body).status_code, 403)
        self.assertEqual(client.post(base+'/import', json={'tasks':[body]}).status_code, 403)
        actor = dict(dev, is_admin=False)
        self.assertEqual(client.post(base, json=body).status_code, 201)
        self.assertEqual(client.post(base, json=dict(body, due_date='2026-01-01')).status_code, 422)
        change = dict(base_kind='task', task_kind='group', base_version=client.get(path).json()['kind_version'])
        self.assertEqual(client.put(path+'/kind', json=change).status_code, 403)
        actor = self.user
        self.assertTrue(client.put(path+'/schedule', json={'due_date':'2026-07-02'}).is_success)
        self.assertEqual(client.put(path+'/kind', json=change).status_code, 409)
        change['base_version'] = client.get(path).json()['kind_version']
        converted = client.put(path+'/kind', json=change)
        self.assertEqual(converted.status_code, 200, converted.text)
        self.assertEqual(client.put(path+'/kind', json=change).status_code, 409)
        self.assertIsNone(self.dates()[task])
        self.assertEqual(client.patch(path, json={'action':'claim'}).status_code, 409)
        self.assertEqual(client.put(path+'/schedule', json={'due_date':'2026-01-01'}).status_code, 409)
        child = self.create('Child', task, date(2027, 5, 2))
        self.assertEqual(client.delete(path).status_code, 409)
        restore = dict(base_kind='group', task_kind='task', base_version=client.get(path).json()['kind_version'])
        self.assertEqual(client.put(path+'/kind', json=restore).status_code, 200)
        self.assertEqual(self.dates()[task], self.dates()[child])
        with app.connect() as db:
            log = db.execute("SELECT detail->>'to' AS kind FROM task_history WHERE task_id=%s AND action='task_kind' ORDER BY id", (task,))
            self.assertEqual([r['kind'] for r in log], ['group', 'task'])

    def test_group_rejects_incompatible_work_and_survives_migration(self):
        task = self.create('Active')
        app.change_task(self.project, task, app.TaskAction(action='claim'), self.user)
        active = app.get_task_detail(self.project, task, self.user)
        change = app.TaskKindChange(task_kind='group', base_kind='task', base_version=active['kind_version'])
        with self.assertRaises(HTTPException) as error:
            app.set_task_kind(self.project, task, change, self.user)
        self.assertEqual(error.exception.status_code, 409)
        empty = self.group()
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            with self.assertRaises(psycopg.errors.CheckViolation), db.transaction():
                db.execute('UPDATE tasks SET due_date=current_date WHERE id=%s', (empty,))
        self.assertIsNone(self.dates()[empty])
        self.assertEqual(app.project_workspace(self.project, self.user)['totals']['total'], 1)
