import json
import unittest
from unittest.mock import MagicMock, patch

import httpx

from backend.app import app, token_digest


USER = {"id": 7, "name": "Test", "email": "test@example.com", "can_create": True, "is_admin": True}
HEADERS = {"Authorization": "Bearer valid-token", "Accept": "application/json, text/event-stream"}


class MCPTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        self.db = MagicMock()
        self.db.__enter__.return_value = self.db
        self.connect = patch("backend.app.connect", return_value=self.db)
        self.connect.start()
        self.addCleanup(self.connect.stop)
        self.db.execute.return_value.fetchone.return_value = USER

    async def asyncTearDown(self):
        await self.client.aclose()

    async def rpc(self, method, params=None, *, request_id=1, headers=HEADERS):
        body = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            body["params"] = params
        if request_id is not None:
            body["id"] = request_id
        return await self.client.post("/api/mcp", json=body, headers=headers)

    async def test_requires_bearer_even_with_session_cookie(self):
        for headers in ({}, {"Cookie": "taskline_session=valid-session"}):
            response = await self.rpc("tools/list", headers=headers)
            self.assertEqual(response.status_code, 401)
        self.db.execute.assert_not_called()
        self.db.execute.return_value.fetchone.return_value = None
        response = await self.rpc("tools/list", headers={"Authorization": "Bearer invalid", "Cookie": "taskline_session=valid-session"})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.headers.get("www-authenticate"), "Bearer")
        self.assertEqual(self.db.execute.call_args.args[1], (token_digest("invalid"),))

    async def test_initialize_list_and_notification(self):
        response = await self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}})
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["jsonrpc"], "2.0")
        self.assertEqual(result["id"], 1)
        self.assertIn("protocolVersion", result["result"])
        self.assertIn("tools", result["result"]["capabilities"])
        response = await self.rpc("tools/list")
        self.assertEqual(response.status_code, 200)
        tools = response.json()["result"]["tools"]
        names = {tool["name"] for tool in tools}
        self.assertIn("add_comment", names)
        self.assertTrue(all("inputSchema" in tool for tool in tools))
        self.assertFalse(names.intersection({"login", "register", "logout", "issue_token", "revoke_token", "add_attachment", "replace_attachment", "download_attachment", "agent_chat"}))
        response = await self.rpc("notifications/initialized", request_id=None)
        self.assertEqual(response.status_code, 202)
        self.assertFalse(response.content)

    async def test_call_dispatches_with_authenticated_user(self):
        def fetchone(sql, params=None):
            result = MagicMock()
            result.fetchone.return_value = {"id": 42} if "INSERT INTO task_comments" in sql else (
                {"title": "T", "created_by": None, "assignee_id": None} if "SELECT title, created_by" in sql else USER)
            return result
        self.db.execute.side_effect = fetchone
        with patch("backend.app.get_project", return_value={"role": "developer"}) as project, patch("backend.app.get_task") as task:
            response = await self.rpc("tools/call", {"name": "add_comment", "arguments": {"project_id": 3, "task_id": 4, "body": {"body": "hello"}}})
        self.assertEqual(response.status_code, 200)
        result = response.json()["result"]
        self.assertFalse(result.get("isError", False))
        self.assertEqual(json.loads(result["content"][0]["text"])["id"], 42)
        project.assert_called_once_with(self.db, 3, USER)
        task.assert_called_once_with(self.db, 3, 4)
        self.assertTrue(any("INSERT INTO task_comments" in call.args[0] and call.args[1] == (4, 7, "hello") for call in self.db.execute.call_args_list))

    async def test_unknown_tool_and_invalid_arguments_fail(self):
        for name, arguments in (("no_such_tool", {}), ("add_comment", {"project_id": "bad", "task_id": 4, "body": {"body": "hello"}})):
            response = await self.rpc("tools/call", {"name": name, "arguments": arguments})
            self.assertEqual(response.status_code, 200)
            payload = response.json()
            self.assertTrue("error" in payload or payload.get("result", {}).get("isError"), payload)


if __name__ == "__main__":
    unittest.main()
