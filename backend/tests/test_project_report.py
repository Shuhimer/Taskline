"""Project report endpoint validation and PostgreSQL permission checks."""
from datetime import date, timedelta
import os
from pathlib import Path
import unittest
from unittest.mock import patch
import uuid

import psycopg
from psycopg import sql
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import app, project_report


def report_app(actor):
    server = FastAPI()
    server.include_router(project_report.router_for(app))
    server.dependency_overrides[app.current_user] = lambda: actor
    return server


class ProjectReportValidationTest(unittest.TestCase):
    def test_route_validates_dates_and_limits_before_querying(self):
        with TestClient(report_app({'id': 1, 'is_admin': False})) as client:
            for query in ('due_from=2027-02-01&due_to=2027-01-01', 'due_from=not-a-date', 'limit=0', 'limit=21'):
                with self.subTest(query=query):
                    self.assertEqual(client.get('/api/projects/1/report?' + query).status_code, 422)


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class ProjectReportPostgresTest(unittest.TestCase):
    def setUp(self):
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.schema = 'report_test_' + uuid.uuid4().hex
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(self.schema)))
        self.addCleanup(self.drop_schema)
        settings = patch.dict(os.environ, DATABASE_URL=self.url, PGOPTIONS=f'-c search_path={self.schema}')
        settings.start()
        self.addCleanup(settings.stop)
        self.today = date.today()
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            self.users = {}
            for name in ('Owner', 'Developer', 'Requester', 'Outsider'):
                uid = db.execute('INSERT INTO users(name,email,password_hash) VALUES(%s,%s,%s) RETURNING id',
                                 (name, name + '@example.test', 'unused')).fetchone()['id']
                self.users[name] = {'id': uid, 'is_admin': False}
            self.project = db.execute('INSERT INTO projects(name,owner_id) VALUES(%s,%s) RETURNING id',
                                      ('Reporting project', self.users['Owner']['id'])).fetchone()['id']
            for name, role in [('Owner', 'admin'), ('Developer', 'developer'), ('Requester', 'requester')]:
                db.execute('INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,%s)',
                           (self.project, self.users[name]['id'], role))

            def task(title, creator='Owner', due=None, status='todo', assignee=None, parent=None):
                return db.execute('''INSERT INTO tasks(project_id,title,created_by,due_date,status,assignee_id,parent_id,sort_position)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,0) RETURNING id''',
                    (self.project, title, self.users[creator]['id'], due, status,
                     self.users[assignee]['id'] if assignee else None, parent)).fetchone()['id']

            group = task('Requester group', 'Requester', self.today - timedelta(days=80))
            self.own_overdue = task('Visible overdue', due=self.today - timedelta(days=45),
                                    status='doing', assignee='Developer', parent=group)
            self.hidden_overdue = task('Other overdue', due=self.today - timedelta(days=60), status='doing', assignee='Owner')
            task('Other future', due=self.today + timedelta(days=45))
            task('Other completed', due=self.today - timedelta(days=45), status='done', assignee='Owner')
            task('Visible unscheduled', 'Requester')
            self.own_today = task('Visible due today', 'Requester', self.today)

    def drop_schema(self):
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(self.schema)))

    def get_report(self, actor, **query):
        with TestClient(report_app(self.users[actor])) as client:
            return client.get(f'/api/projects/{self.project}/report', params=query)

    def test_report_counts_all_leaves_and_limits_only_detail(self):
        response = self.get_report('Developer', limit=1)
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        self.assertEqual(report['task_scope'], 'project_leaf_tasks')
        self.assertEqual(report['totals'], {
            'total': 6, 'todo': 3, 'doing': 2, 'done': 1, 'rejected': 0, 'open': 5, 'overdue': 2,
            'due_today': 1, 'upcoming': 2, 'unassigned_open': 3, 'open_without_due_date': 1,
        })
        self.assertEqual([row['id'] for row in report['overdue_tasks']], [self.hidden_overdue])
        self.assertEqual(report['workload']['assignee_count'], 2)
        self.assertEqual(len(report['workload']['assignees']), 1)
        self.assertGreaterEqual(report['timeline']['month_count'], 3)
        self.assertEqual(len(report['timeline']['months']), 1)
        self.assertEqual([row['id'] for row in report['timeline']['upcoming_tasks']], [self.own_today])

        day = self.today.isoformat()
        ranged = self.get_report('Owner', due_from=day, due_to=day).json()
        self.assertEqual(ranged['totals']['total'], 1)
        self.assertEqual(ranged['totals']['due_today'], 1)
        self.assertEqual(ranged['totals']['overdue'], 0)
        self.assertEqual(ranged['timeline']['months'][0]['month'], day[:7])

    def test_requester_report_uses_visible_requests_and_descendants_only(self):
        response = self.get_report('Requester')
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        self.assertEqual(report['task_scope'], 'requester_visible_leaf_tasks')
        self.assertEqual(report['totals']['total'], 3)
        self.assertEqual(report['totals']['overdue'], 1)
        self.assertEqual([row['id'] for row in report['overdue_tasks']], [self.own_overdue])
        self.assertEqual([row['assignee_name'] for row in report['workload']['assignees']], ['Developer'])
        self.assertNotIn('Other overdue', response.text)
        self.assertEqual(self.get_report('Outsider').status_code, 404)

    def test_archive_does_not_expand_requester_or_public_intake_report(self):
        with app.connect() as db:
            db.execute("UPDATE projects SET public_intake=true,archived_at=now() WHERE id=%s", (self.project,))
        for actor, expected in [('Requester', 3), ('Outsider', 0), ('Developer', 6)]:
            response = self.get_report(actor)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['totals']['total'], expected)
