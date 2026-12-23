import json
import os
import unittest

from fastapi.testclient import TestClient

from backend import agent, app
from backend.agent_approval import resolve_proposal
from backend.tests import test_agent_history as fixtures


class ApprovalRoutingTest(unittest.TestCase):
    def setUp(self):
        self.catalog = agent.catalog(app.app, {"is_admin": True, "can_create": True}, None, None)

    def test_path_must_match_registered_route_and_conversation_project(self):
        proposal = {"name": "create_task", "method": "POST", "path": "/api/projects/12/tasks", "body": {"title": "A"}}
        self.assertEqual(resolve_proposal(self.catalog, proposal, 12),
                         ("POST", "/api/projects/12/tasks", {}, {"title": "A"}))
        for changes in (
            {"path": "/api/projects/11/tasks"},
            {"path": "/api/projects/12/tasks/../wiki"},
            {"path": "/api/projects/12/tasks?project_id=11"},
            {"query": {"project_id": 11}},
            {"method": "DELETE"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                resolve_proposal(self.catalog, {**proposal, **changes}, 12)

    def test_roster_reset_preserves_month_query(self):
        proposal = {"name": "reset_roster_month", "method": "DELETE",
                    "path": "/api/projects/12/roster/members/3/month", "query": {"month": "2026-12-01"}}
        self.assertEqual(resolve_proposal(self.catalog, proposal, 12),
                         ("DELETE", proposal["path"], {"month": "2026-12-01"}, None))

    def test_sensitive_tools_and_unguarded_schedule_are_rejected(self):
        for name in ("issue_reset", "totp_reset", "add_attachment", "logout"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                resolve_proposal(self.catalog, {"name": name}, None)
        schedule = {"name": "schedule_task", "method": "PUT", "path": "/api/projects/12/tasks/2/schedule",
                    "body": {"due_date": "2026-12-30"}}
        with self.assertRaises(ValueError):
            resolve_proposal(self.catalog, schedule, 12)
        schedule["body"].update(has_base=True, base_planned_start=None, base_due_date=None)
        self.assertEqual(resolve_proposal(self.catalog, schedule, 12)[-1], schedule["body"])


@unittest.skipUnless(os.getenv("TASKLINE_TEST_DATABASE_URL"), "requires PostgreSQL test database")
class ApprovalPostgresTest(unittest.TestCase):
    def setUp(self):
        fixtures.HistoryPostgresTest.setUp(self)
        self.client = TestClient(app.app)
        token = "agent-approval-test"
        self.client.cookies.set(app.COOKIE, token)
        self.proposal = {"name": "create_task", "method": "POST", "path": f"/api/projects/{self.project}/tasks",
                         "body": {"title": "Approved task"}, "query": {}}
        with app.connect() as db:
            db.execute("INSERT INTO sessions(token_hash,user_id) VALUES(%s,%s)", (app.token_digest(token), self.ids[1]))
            self.entry = db.execute("""INSERT INTO agent_history(user_id,project_id,role,content,payload)
                VALUES(%s,%s,'assistant','Review',%s::jsonb) RETURNING id""",
                (self.ids[1], self.project, json.dumps({"proposals": [self.proposal], "access": {"projects": {str(self.project): 2}, "admin": False}}))).fetchone()["id"]

    tearDown = fixtures.HistoryPostgresTest.tearDown

    def apply(self):
        return self.client.post(f"/api/agent/history/{self.entry}/apply", json={"index": 0})

    def task_count(self):
        with app.connect() as db:
            return db.execute("SELECT count(*) AS count FROM tasks WHERE project_id=%s", (self.project,)).fetchone()["count"]

    def test_duplicate_approval_returns_success_and_writes_one_task(self):
        for _ in range(2):
            response = self.apply()
            self.assertEqual(response.status_code, 200, response.text)
            self.assertTrue(response.json()["applied"])
        self.assertEqual(self.task_count(), 1)
        self.assertEqual(app.get_agent_history(self.users[1], self.project)[0]["applied"], [0])

    def test_group_conversion_rechecks_current_administrator_on_apply(self):
        item = app.create_task(self.project, app.TaskInput(title="Category"), self.users[1])
        detail = app.get_task_detail(self.project, item["id"], self.users[1])
        proposal = {"name": "set_task_kind", "method": "PUT",
                    "path": f"/api/projects/{self.project}/tasks/{item['id']}/kind",
                    "body": {"task_kind": "group", "base_kind": "task", "base_version": detail["kind_version"]}}
        with app.connect() as db:
            db.execute("UPDATE agent_history SET payload=jsonb_set(payload, '{proposals}', %s::jsonb) WHERE id=%s",
                       (json.dumps([proposal]), self.entry))
        self.assertEqual(self.apply().status_code, 404)
        with app.connect() as db:
            db.execute("UPDATE project_members SET role='admin' WHERE project_id=%s AND user_id=%s",
                       (self.project, self.ids[1]))
        response = self.apply()
        self.assertEqual(response.status_code, 200, response.text)
        updated = app.get_task_detail(self.project, item["id"], self.users[1])
        self.assertEqual(updated["task_kind"], "group")
        self.assertIsNone(updated["due_date"])

    def test_pending_reservation_prevents_a_second_dispatch(self):
        with app.connect() as db:
            db.execute("INSERT INTO agent_approvals VALUES (%s,0,'pending')", (self.entry,))
        response = self.apply()
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.task_count(), 0)

    def test_revoked_membership_blocks_approval(self):
        with app.connect() as db:
            db.execute("DELETE FROM project_members WHERE project_id=%s AND user_id=%s", (self.project, self.ids[1]))
        response = self.apply()
        self.assertEqual(response.status_code, 404, response.text)
        self.assertEqual(self.task_count(), 0)

    def test_delayed_approval_does_not_overwrite_newer_schedule(self):
        with app.connect() as db:
            task = db.execute("""INSERT INTO tasks(project_id,title,sort_position,planned_start,due_date)
                VALUES(%s,'Schedule',1,'2026-01-05','2026-01-10') RETURNING id""", (self.project,)).fetchone()['id']
            proposal = {'name': 'schedule_task', 'method': 'PUT',
                        'path': f'/api/projects/{self.project}/tasks/{task}/schedule',
                        'body': {'planned_start': '2026-01-01', 'due_date': '2026-01-12', 'has_base': True,
                                 'base_planned_start': '2026-01-01', 'base_due_date': '2026-01-10'}}
            db.execute("UPDATE agent_history SET payload=jsonb_set(payload,'{proposals}',%s::jsonb) WHERE id=%s",
                       (json.dumps([proposal]), self.entry))
        self.assertEqual(self.apply().status_code, 409)
        with app.connect() as db:
            row = db.execute("SELECT planned_start,due_date FROM tasks WHERE id=%s", (task,)).fetchone()
            self.assertEqual(str(row['planned_start']), '2026-01-05')
            self.assertEqual(str(row['due_date']), '2026-01-10')
