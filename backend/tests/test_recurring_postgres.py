"""PostgreSQL integration for task templates and recurring rules."""
import os
import unittest
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import psycopg
from fastapi.testclient import TestClient

from backend import app, recurring


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class RecurringTest(unittest.TestCase):
    def setUp(self):
        self.schema = 'recurring_test_' + uuid.uuid4().hex
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.original = {k: os.environ.get(k) for k in ('DATABASE_URL', 'PGOPTIONS')}
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'CREATE SCHEMA {self.schema}')
        os.environ.update(DATABASE_URL=self.url, PGOPTIONS=f'-c search_path={self.schema}')
        self.users = {}
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            for name in ('owner', 'dev', 'dev2', 'req', 'viewer', 'outsider'):
                self.users[name] = db.execute("INSERT INTO users(name,email,password_hash) VALUES(%s,%s,'x') RETURNING id",
                                              (name, name + '@example.test')).fetchone()['id']
            self.project = db.execute("INSERT INTO projects(name,owner_id,public_intake) VALUES('P',%s,true) RETURNING id", (self.users['owner'],)).fetchone()['id']
            for name, role in [('owner', 'admin'), ('dev', 'developer'), ('dev2', 'developer'), ('req', 'requester'), ('viewer', 'viewer')]:
                db.execute('INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,%s)', (self.project, self.users[name], role))
        self.actor = None
        app.app.dependency_overrides[app.current_user] = lambda: self.actor
        self.client = TestClient(app.app)
        self.base = f'/api/projects/{self.project}'

    def tearDown(self):
        app.app.dependency_overrides.pop(app.current_user, None)
        for key, val in self.original.items():
            os.environ.pop(key, None) if val is None else os.environ.__setitem__(key, val)
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def as_user(self, name):
        with app.connect() as db:
            self.actor = dict(db.execute('SELECT id,name,email,can_create,is_admin,is_viewer FROM users WHERE id=%s', (self.users[name],)).fetchone())

    def sql(self, query, params=()):
        with app.connect() as db:
            cur = db.execute(query, params)
            return cur.fetchall() if cur.description else None

    def make_rule(self, **fields):
        body = {'name': 'Weekly report', 'cron': '0 9 * * mon', 'timezone': 'Asia/Seoul', 'title': 'Weekly report', **fields}
        response = self.client.post(f'{self.base}/recurring', json=body)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()['id']

    def make_due(self, rule_id, days=0):
        self.sql("UPDATE recurring_rules SET next_run_at=now()-make_interval(days => %s)-interval '1 minute' WHERE id=%s", (days, rule_id))

    def titles(self):
        return [r['title'] for r in self.sql('SELECT title FROM tasks ORDER BY id')]

    def test_only_owners_and_developers_can_use_templates_and_rules(self):
        for name, expected in [('req', 403), ('viewer', 403), ('outsider', 403)]:  # a stranger on a public-intake project is a requester
            self.as_user(name)
            self.assertEqual(self.client.get(f'{self.base}/templates').status_code, expected, name)
            self.assertEqual(self.client.get(f'{self.base}/recurring').status_code, expected, name)
            self.assertEqual(self.client.post(f'{self.base}/recurring', json={'name': 'x', 'cron': '0 9 * * *', 'title': 'x'}).status_code, expected, name)
        self.as_user('dev')
        self.assertEqual(self.client.get(f'{self.base}/templates').status_code, 200)

    def test_template_from_task_and_apply_keep_structure_and_shift_dates(self):
        self.as_user('dev')
        root = self.client.post(f'{self.base}/tasks', json={'title': 'Onboarding', 'planned_start': '2026-03-02', 'due_date': '2026-03-13'}).json()['id']
        child = self.client.post(f'{self.base}/tasks', json={'title': 'Laptop', 'parent_id': root, 'planned_start': '2026-03-02', 'due_date': '2026-03-04'}).json()['id']
        self.client.post(f'{self.base}/tasks', json={'title': 'Account', 'parent_id': root, 'planned_start': '2026-03-05', 'due_date': '2026-03-06'})
        self.client.post(f'{self.base}/tasks', json={'title': 'Install', 'parent_id': child, 'planned_start': '2026-03-03', 'due_date': '2026-03-04'})
        made = self.client.post(f'{self.base}/templates/from-task', json={'name': 'New hire', 'task_id': root})
        self.assertEqual(made.status_code, 201, made.text)
        detail = self.client.get(f"{self.base}/templates/{made.json()['id']}").json()
        self.assertEqual([i['title'] for i in detail['items']], ['Onboarding', 'Laptop', 'Account', 'Install'])
        self.assertEqual(detail['items'][3]['parent'], 1)
        applied = self.client.post(f"{self.base}/templates/{made.json()['id']}/apply", json={'start_date': '2026-06-01'})
        self.assertEqual(applied.status_code, 201, applied.text)
        new_root = applied.json()['ids'][0]
        rows = {r['title']: r for r in self.sql('SELECT id,title,parent_id,planned_start,due_date FROM tasks WHERE id>%s', (child + 2,))}
        self.assertEqual(rows['Onboarding']['id'], new_root)
        self.assertEqual(rows['Laptop']['parent_id'], new_root)
        self.assertEqual(rows['Install']['parent_id'], rows['Laptop']['id'])
        self.assertEqual(rows['Install']['planned_start'], date(2026, 6, 2))
        self.assertEqual(rows['Account']['due_date'], date(2026, 6, 5))

    def test_group_template_preserves_kind_dates_and_only_repeats_work(self):
        self.as_user('dev')
        root = self.client.post(self.base + '/tasks', json={'title': 'Folder', 'task_kind': 'group'}).json()['id']
        self.client.post(self.base + '/tasks', json={'title': 'Work', 'parent_id': root,
                         'planned_start': '2026-02-01', 'due_date': '2026-02-04'}).raise_for_status()
        made = self.client.post(self.base + '/templates/from-task', json={'task_id': root, 'name': 'Plan'})
        self.assertEqual(made.status_code, 201, made.text)
        tid = made.json()['id']
        response = self.client.post(f'{self.base}/templates/{tid}/apply', json={'start_date': '2026-06-01'})
        self.assertEqual(response.status_code, 201, response.text)
        folder, work = self.sql('SELECT * FROM tasks WHERE id >= %s ORDER BY id', (response.json()['ids'][0],))
        self.assertEqual((folder['task_kind'], folder['planned_start'], folder['due_date']), ('group', None, None))
        self.assertEqual((work['parent_id'], work['due_date']), (folder['id'], date(2026, 6, 4)))
        rule = self.make_rule(template_id=tid, skip_if_open=True)
        self.make_due(rule)
        recurring.run_due(app)
        rows = self.sql('SELECT title FROM tasks WHERE recurring_rule_id=%s', (rule,))
        self.assertEqual([r['title'] for r in rows], ['Work'])
        self.make_due(rule)
        recurring.run_due(app)
        self.assertEqual(self.titles().count('Work'), 3)
        self.sql("UPDATE tasks SET status='done',assignee_id=%s WHERE recurring_rule_id=%s", (self.users['dev'], rule))
        self.make_due(rule)
        recurring.run_due(app)
        self.assertEqual(self.titles().count('Work'), 4)
        empty = {'name': 'Empty', 'items': [{'title': 'Only group', 'task_kind': 'group'}]}
        self.assertEqual(self.client.put(f'{self.base}/templates/{tid}', json=empty).status_code, 422)
        template = self.client.post(self.base + '/templates', json=empty).json()['id']
        invalid = {'name': 'Empty group', 'cron': '0 9 * * *', 'template_id': template}
        self.assertEqual(self.client.post(self.base + '/recurring', json=invalid).status_code, 422)
        invalid = {'name': 'Direct group', 'cron': '0 9 * * *', 'task_kind': 'group', 'title': 'Folder'}
        self.assertEqual(self.client.post(self.base + '/recurring', json=invalid).status_code, 422)
        empty['items'][0]['due_offset'] = 1
        self.assertEqual(self.client.post(self.base + '/templates', json=empty).status_code, 422)

    def test_rule_runs_once_even_after_missed_periods_and_moves_forward(self):
        self.as_user('dev')
        rule = self.make_rule(cron='0 9 * * *', timezone='UTC')
        self.assertEqual(recurring.run_due(app), 0)
        self.make_due(rule, days=10)
        self.assertEqual(recurring.run_due(app), 1)
        self.assertEqual(self.titles(), ['Weekly report'])
        row, = self.sql('SELECT next_run_at,last_run_at,last_error FROM recurring_rules')
        self.assertGreater(row['next_run_at'], datetime.now(timezone.utc))
        self.assertIsNotNone(row['last_run_at'])
        self.assertEqual(recurring.run_due(app), 0)
        task, = self.sql('SELECT recurring_rule_id,created_by,due_date,planned_start FROM tasks')
        self.assertEqual((task['recurring_rule_id'], task['created_by']), (rule, self.users['dev']))
        self.assertEqual(task['planned_start'], task['due_date'])

    def test_skip_if_open_waits_for_completion(self):
        self.as_user('dev')
        rule = self.make_rule(cron='0 9 * * *', timezone='UTC', skip_if_open=True)
        self.make_due(rule)
        recurring.run_due(app)
        self.make_due(rule)
        recurring.run_due(app)
        self.assertEqual(len(self.titles()), 1)
        self.assertEqual(self.sql('SELECT last_error FROM recurring_rules')[0]['last_error'], 'previous_open')
        self.sql("UPDATE tasks SET status='done', assignee_id=%s", (self.users['dev'],))
        self.make_due(rule)
        recurring.run_due(app)
        self.assertEqual(len(self.titles()), 2)
        self.assertIsNone(self.sql('SELECT last_error FROM recurring_rules')[0]['last_error'])

    def test_default_creates_even_when_the_previous_task_is_open(self):
        self.as_user('dev')
        rule = self.make_rule(cron='0 9 * * *', timezone='UTC')
        for _ in range(2):
            self.make_due(rule)
            recurring.run_due(app)
        self.assertEqual(len(self.titles()), 2)

    def test_rule_with_template_and_due_offset(self):
        self.as_user('dev')
        template = self.client.post(f'{self.base}/templates', json={'name': 'T', 'items': [
            {'title': 'Parent', 'start_offset': 0, 'due_offset': 7}, {'title': 'Child', 'parent': 0, 'start_offset': 1, 'due_offset': 2}]}).json()['id']
        rule = self.make_rule(template_id=template, title=None, cron='0 9 * * *', timezone='UTC')
        self.assertEqual(self.client.delete(f'{self.base}/templates/{template}').status_code, 409)
        self.make_due(rule)
        recurring.run_due(app)
        rows = {r['title']: r for r in self.sql('SELECT title,parent_id,recurring_rule_id,planned_start,due_date FROM tasks')}
        self.assertEqual(rows['Child']['due_date'] - rows['Child']['planned_start'], timedelta(days=1))
        self.assertEqual((rows['Parent']['recurring_rule_id'], rows['Child']['recurring_rule_id']), (rule, None))

    def test_rule_is_disabled_when_its_author_loses_access_and_paused_when_archived(self):
        self.as_user('dev')
        rule = self.make_rule(cron='0 9 * * *', timezone='UTC')
        self.sql("UPDATE projects SET archived_at=now()")
        self.make_due(rule)
        recurring.run_due(app)
        row, = self.sql('SELECT enabled,last_error,next_run_at FROM recurring_rules')
        self.assertEqual((self.titles(), row['enabled'], row['last_error']), ([], True, 'project_archived'))
        self.assertGreater(row['next_run_at'], datetime.now(timezone.utc))
        self.sql("UPDATE projects SET archived_at=NULL")
        self.sql("DELETE FROM project_members WHERE user_id=%s", (self.users['dev'],))
        self.make_due(rule)
        recurring.run_due(app)
        row, = self.sql('SELECT enabled,last_error FROM recurring_rules')
        self.assertFalse(row['enabled'])
        self.assertEqual(row['last_error'], 'author_no_access')
        self.assertEqual(self.titles(), [])

    def test_a_broken_rule_is_stopped_without_holding_up_the_others(self):
        self.as_user('dev')
        broken, healthy = (self.make_rule(title=title, cron='0 9 * * *', timezone='UTC') for title in ('Broken', 'Healthy'))
        self.make_due(broken, days=2)
        self.make_due(healthy)
        self.sql("UPDATE recurring_rules SET timezone='No/Such' WHERE id=%s", (broken,))
        recurring.run_due(app)
        self.assertEqual(self.titles(), ['Healthy'])
        row, = self.sql('SELECT enabled,last_error FROM recurring_rules WHERE id=%s', (broken,))
        self.assertEqual((row['enabled'], row['last_error']), (False, 'schedule_invalid'))

    def test_an_unexpected_error_is_retried_and_does_not_hold_up_the_others(self):
        self.as_user('dev')
        first, second = (self.make_rule(title=title, cron='0 9 * * *', timezone='UTC') for title in ('First', 'Second'))
        self.make_due(first, days=2)
        self.make_due(second)
        real = app.get_project
        with mock.patch.object(app, 'get_project', side_effect=[RuntimeError('unexpected'), mock.DEFAULT], wraps=real), \
                self.assertLogs('backend.recurring', 'ERROR'):
            recurring.run_due(app)
        self.assertEqual(self.titles(), ['Second'])
        self.assertEqual(self.sql('SELECT failures,last_error FROM recurring_rules WHERE id=%s', (first,)),
                         [{'failures': 1, 'last_error': 'create_retrying'}])

    def test_failed_creation_is_retried_then_reported_to_the_author(self):
        self.as_user('dev')
        rule = self.make_rule(cron='0 9 * * *', timezone='UTC')

        def attempt():
            self.make_due(rule)
            recurring.run_due(app)
            return self.sql('SELECT failures,last_error,next_run_at-now() AS wait FROM recurring_rules')[0]

        with mock.patch.object(app, 'create_task_in_db', side_effect=RuntimeError('temporary')), \
                self.assertLogs('backend.recurring', 'ERROR'):
            for number, minutes in enumerate(recurring.RETRY_MINUTES, 1):
                row = attempt()
                self.assertEqual((row['failures'], row['last_error']), (number, 'create_retrying'))
                self.assertLessEqual(row['wait'], timedelta(minutes=minutes))
            self.assertEqual(self.sql('SELECT 1 FROM notifications'), [])
            row = attempt()
        self.assertEqual((row['failures'], row['last_error']), (0, 'create_failed'))
        self.assertEqual(self.sql('SELECT user_id,kind,title FROM notifications'),
                         [{'user_id': self.users['dev'], 'kind': 'recurring_failed', 'title': 'Weekly report'}])
        self.assertIsNone(attempt()['last_error'])
        self.assertEqual(self.titles(), ['Weekly report'])

    def test_running_now_replaces_a_pending_retry(self):
        self.as_user('dev')
        rule = self.make_rule(cron='0 9 * * *', timezone='UTC')
        self.make_due(rule)
        with mock.patch.object(app, 'create_task_in_db', side_effect=RuntimeError('temporary')), \
                self.assertLogs('backend.recurring', 'ERROR'):
            recurring.run_due(app)
        self.make_due(rule)
        self.assertEqual(self.client.post(f'{self.base}/recurring/{rule}/run').status_code, 201)
        self.assertEqual(recurring.run_due(app), 0)
        self.assertEqual(self.titles(), ['Weekly report'])

    def test_only_the_author_or_an_owner_can_change_a_rule(self):
        self.as_user('dev')
        rule = self.make_rule()
        self.as_user('dev2')
        self.assertEqual(self.client.patch(f'{self.base}/recurring/{rule}', json={'enabled': False}).status_code, 403)
        self.assertEqual(self.client.delete(f'{self.base}/recurring/{rule}').status_code, 403)
        self.assertFalse(self.client.get(f'{self.base}/recurring').json()[0]['can_edit'])
        self.as_user('owner')
        self.assertEqual(self.client.patch(f'{self.base}/recurring/{rule}', json={'enabled': False}).status_code, 204)
        self.as_user('dev')
        self.assertEqual(self.client.patch(f'{self.base}/recurring/{rule}', json={'enabled': True, 'name': 'Renamed'}).status_code, 204)
        self.assertEqual(self.client.delete(f'{self.base}/recurring/{rule}').status_code, 204)
        self.assertEqual(self.client.get(f'{self.base}/recurring').json(), [])

    def test_schedule_validation_and_run_now(self):
        self.as_user('dev')
        for body in [{'cron': '* * * * *'}, {'cron': '0 9 * * *', 'timezone': 'Mars/Base'}, {'cron': '0 9 *'}, {'title': None}]:
            payload = {'name': 'x', 'cron': '0 9 * * *', 'title': 'x', **body}
            self.assertEqual(self.client.post(f'{self.base}/recurring', json=payload).status_code, 422, body)
        rule = self.make_rule()
        before = self.sql('SELECT next_run_at FROM recurring_rules')[0]['next_run_at']
        self.assertEqual(self.client.post(f'{self.base}/recurring/{rule}/run').status_code, 201)
        self.assertEqual(self.titles(), ['Weekly report'])
        self.assertEqual(self.sql('SELECT next_run_at FROM recurring_rules')[0]['next_run_at'], before)

    def test_preview_lists_the_next_runs_and_rejects_bad_schedules(self):
        self.as_user('dev')
        ok = self.client.get(f'{self.base}/recurring/preview', params={'cron': '0 9 * * mon', 'timezone': 'Asia/Seoul'})
        self.assertEqual(ok.status_code, 200)
        runs = ok.json()['runs']
        self.assertEqual(len(runs), 3)
        self.assertLess(runs[0], runs[1])
        for params in [{'cron': '* * * * *'}, {'cron': '0 9 * * *', 'timezone': 'Nowhere/Land'}]:
            self.assertEqual(self.client.get(f'{self.base}/recurring/preview', params=params).status_code, 422)
        self.as_user('req')
        self.assertEqual(self.client.get(f'{self.base}/recurring/preview', params={'cron': '0 9 * * *'}).status_code, 403)

    def test_audit_trail_records_changes(self):
        self.as_user('dev')
        rule = self.make_rule()
        self.client.delete(f'{self.base}/recurring/{rule}')
        actions = [r['action'] for r in self.sql('SELECT action FROM audit_log ORDER BY id')]
        self.assertEqual(actions, ['recurring_rule_created', 'recurring_rule_deleted'])


if __name__ == '__main__':
    unittest.main()
