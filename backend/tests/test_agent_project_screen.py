"""Assistant screen scope is always intersected with authenticated dashboard results."""
import json
import os
import unittest
from unittest.mock import patch

import httpx
from pydantic import ValidationError

from backend import app
from backend.agent import Chat, Screen
from backend.tests import test_mcp_postgres as fixtures


class ScreenFieldsTest(unittest.TestCase):
    def test_library_context_and_project_id_bounds(self):
        screen = {"view": "documents", "document_status_filter": "failed", "search": "plan",
                  "visible_document_count": 1, "visible_document_ids": [3], "documents_has_more": True}
        self.assertEqual(Screen(**screen).model_dump(exclude_unset=True), screen)
        for field in ("visible_project_ids", "project_label_ids", "visible_document_ids"):
            for invalid in ([1, True], [0], list(range(1, 502))):
                with self.subTest(field=field), self.assertRaises(ValidationError):
                    Screen(**{field: invalid})

    def test_home_graph_selection_must_be_a_visible_project(self):
        screen = {"view": "home", "project_display": "graph", "selected_project_id": 3,
                  "visible_project_ids": [3, 4], "visible_project_count": 2}
        self.assertEqual(Screen(**screen).model_dump(exclude_unset=True), screen)
        for invalid in ({"view": "dashboard_projects"}, {"project_display": "cards"},
                        {"project_display": "unknown"}, {"visible_project_ids": []},
                        {"selected_project_id": 0}, {"selected_project_id": True}, {"selected_project_id": "3"}):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                Screen(**{**screen, **invalid})
        with self.assertRaises(ValidationError):
            Chat(message="Review", project_id=3, screen=screen)


@unittest.skipUnless(os.getenv("TASKLINE_TEST_DATABASE_URL"), "requires PostgreSQL test database")
class ProjectScreenTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.MCPPostgresTest.asyncSetUp
    asyncTearDown = fixtures.MCPPostgresTest.asyncTearDown

    async def test_filtered_global_tools_and_private_projects(self):
        ids = []
        with app.connect() as db:
            for title, owner in (("Shown", "owner"), ("Excluded", "owner"), ("Private", "outsider")):
                uid = self.ids[owner]
                pid = db.execute("INSERT INTO projects(name,owner_id) VALUES(%s,%s) RETURNING id",
                                 (title, uid)).fetchone()["id"]
                ids.append(pid)
                db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,'admin')", (pid, uid))
                db.execute("""INSERT INTO tasks(project_id,title,status,assignee_id,due_date,sort_position)
                           VALUES(%s,%s,'doing',%s,current_date-1,1)""", (pid, title, uid))
        shown, excluded, private = ids
        names = ("projects", "dashboard", "developer_dashboard")
        original = httpx.AsyncClient

        def provider(request):
            body = json.loads(request.content)
            if body["messages"][-1]["role"] == "tool":
                results.extend(json.loads(m["content"]) for m in body["messages"][-3:])
                message = {"role": "assistant", "content": "Checked."}
            else:
                message = {"role": "assistant", "content": None, "tool_calls": [
                    {"id": name, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}
                    for name in names]}
            return httpx.Response(200, json={"choices": [{"message": message}]})

        def create_client(**kwargs):
            kwargs.setdefault("transport", httpx.MockTransport(provider))
            return original(**kwargs)

        with patch.dict(os.environ, OPENAI_MODEL="test"), patch("backend.agent.httpx.AsyncClient", side_effect=create_client):
            for visible, arguments, expected in (([shown, private], {}, [shown]), ([], {}, []),
                                                 ([], {"use_screen_filter": False}, [shown, excluded])):
                results = []
                response = await self.client.post("/api/agent/chat", headers={"Cookie": "taskline_session=session-owner"},
                    json={"message": "Review", "screen": {"view": "dashboard_developers",
                          "visible_project_ids": visible, "visible_project_count": len(visible), "project_label_ids": [1]}})
                self.assertEqual(response.status_code, 200, response.text)
                projects, dashboard, developers = results
                for rows in (projects, dashboard):
                    self.assertCountEqual([r["id"] for r in rows], expected)
                if not expected:
                    self.assertEqual(developers, [])
                else:
                    self.assertEqual(len(developers), 1)
                    person = developers[0]
                    self.assertEqual(person["project_ids"], expected)
                    self.assertEqual(person["project_count"], len(expected))
                    self.assertEqual(person["overdue"], len(expected))
                    self.assertCountEqual([t["project"]["id"] for t in person["tasks"]], expected)
