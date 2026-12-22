"""Project list metrics and visibility checks against a disposable PostgreSQL schema."""
import os
import unittest

from backend import app
from backend.tests import test_mcp_postgres as fixtures


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class ProjectMetricsTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await fixtures.MCPPostgresTest.asyncSetUp(self)
        self.addAsyncCleanup(fixtures.MCPPostgresTest.asyncTearDown, self)

    async def request(self, method, path, actor='owner', **kwargs):
        return await self.client.request(method, '/api' + path,
                                         headers={'Cookie': 'taskline_session=session-' + actor}, **kwargs)

    async def project(self, name, *, public=False):
        response = await self.request('POST', '/projects', json={'name': name, 'public_intake': public})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()['id']

    def task(self, pid, *, status='todo', parent=None, creator='owner', progress=0, overdue=False):
        assignee = self.ids['owner'] if status in ('doing', 'done') else None
        with app.connect() as db:
            return db.execute("""INSERT INTO tasks(project_id,title,parent_id,created_by,assignee_id,status,
                manual_progress,sort_position,due_date)
                VALUES (%s,'Task',%s,%s,%s,%s,%s,0,CASE WHEN %s THEN current_date-1 END) RETURNING id""",
                (pid, parent, self.ids[creator], assignee, status, progress, overdue)).fetchone()['id']

    async def listings(self, actor='owner'):
        response = await self.request('GET', '/projects', actor)
        self.assertEqual(response.status_code, 200, response.text)
        legacy = response.json()
        explicit = await self.request('GET', '/projects', actor, params={'include_metrics': 'false'})
        self.assertEqual(explicit.status_code, 200, explicit.text)
        self.assertEqual(explicit.json(), legacy)
        response = await self.request('GET', '/projects', actor, params={'include_metrics': 'true'})
        self.assertEqual(response.status_code, 200, response.text)
        enriched = response.json()
        self.assertEqual([{key: value for key, value in row.items() if key not in ('progress', 'overdue')}
                          for row in enriched], legacy)
        return {row['id']: row for row in enriched}

    async def test_progress_and_dashboard_deadlines_per_project(self):
        pid = await self.project('Parent')
        child = await self.project('Child')
        empty = await self.project('Empty')
        linked = await self.request('PUT', f'/projects/{pid}/children/{child}')
        self.assertEqual(linked.status_code, 204, linked.text)

        parent = self.task(pid, overdue=True)
        self.task(pid, parent=parent, status='doing', progress=30, overdue=True)
        self.task(pid, parent=parent)
        self.task(pid, status='done', overdue=True)
        self.task(pid, status='rejected', overdue=True)
        closed_parent = self.task(pid, overdue=True)
        self.task(pid, parent=closed_parent, status='rejected', overdue=True)
        self.task(child, status='rejected', overdue=True)

        projects = await self.listings()
        self.assertEqual(projects[child]['parent_ids'], [pid])
        self.assertEqual(projects[pid]['progress'], 43.3)
        self.assertEqual(projects[pid]['overdue'], 2)
        for ident in (child, empty):
            self.assertIsNone(projects[ident]['progress'])
            self.assertEqual(projects[ident]['overdue'], 0)
        dashboard = await self.request('GET', '/dashboard')
        self.assertEqual(dashboard.status_code, 200, dashboard.text)
        self.assertEqual({row['id']: row['overdue'] for row in dashboard.json()},
                         {ident: row['overdue'] for ident, row in projects.items()})

    async def test_requester_metrics_stay_scoped_when_project_is_archived(self):
        private = await self.project('Private')
        intake = await self.project('Intake', public=True)
        linked = await self.request('PUT', f'/projects/{private}/children/{intake}')
        self.assertEqual(linked.status_code, 204, linked.text)

        self.task(private, overdue=True)
        visible_parent = self.task(intake, creator='outsider', overdue=True)
        self.task(intake, parent=visible_parent, status='doing', progress=40, overdue=True)
        hidden_parent = self.task(intake, overdue=True)
        self.task(intake, parent=hidden_parent, creator='outsider')
        self.task(intake, overdue=True)
        self.task(intake, status='done')

        for expected_role in ('requester', 'viewer'):
            projects = await self.listings('outsider')
            self.assertEqual(list(projects), [intake])
            row = projects[intake]
            self.assertEqual(row['role'], expected_role)
            self.assertEqual(row['parent_ids'], [])
            self.assertEqual((row['leaf_count'], row['todo'], row['doing']), (2, 1, 1))
            self.assertEqual((row['progress'], row['overdue']), (20, 2))
            if expected_role == 'requester':
                response = await self.request('PUT', f'/projects/{intake}/archive')
                self.assertEqual(response.status_code, 204, response.text)
