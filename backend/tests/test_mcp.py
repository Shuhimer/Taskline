import json
import unittest
from unittest.mock import MagicMock, patch

import httpx

from backend.app import app, token_digest
from backend.mcp_service import CSV_MAX_BYTES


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

    async def test_post_requires_json_content_type(self):
        headers = {"Authorization": HEADERS["Authorization"]}
        body = b'{"jsonrpc":"2.0","method":"ping","id":1}'
        for content_type in (None, "text/plain", "application/jsonp", "application/problem+json"):
            with self.subTest(content_type=content_type):
                request_headers = headers if content_type is None else {**headers, "Content-Type": content_type}
                response = await self.client.post("/api/mcp", content=body, headers=request_headers)
                self.assertEqual(response.status_code, 415)
                self.assertEqual(response.json()["error"]["code"], -32600)
        response = await self.client.post(
            "/api/mcp", content=body, headers={**headers, "Content-Type": "Application/JSON; charset=utf-8"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["result"], {})

    async def test_post_negotiates_json_response(self):
        for accept in ("application/json", "application/*", "*/*", "text/event-stream, Application/JSON; Q=0.5"):
            with self.subTest(accept=accept):
                response = await self.rpc("ping", headers={**HEADERS, "Accept": accept})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers["content-type"], "application/json")
        request = self.client.build_request(
            "POST", "/api/mcp", headers=HEADERS, json={"jsonrpc": "2.0", "method": "ping", "id": 1},
        )
        del request.headers["accept"]
        self.assertEqual((await self.client.send(request)).status_code, 200)
        for accept in ("", "text/event-stream", "application/jsonp", "application/json;q=0, */*"):
            with self.subTest(accept=accept):
                response = await self.rpc("ping", headers={**HEADERS, "Accept": accept})
                self.assertEqual(response.status_code, 406)
                self.assertEqual(response.json()["error"]["code"], -32600)
        response = await self.rpc("ping", headers=[
            ("Authorization", HEADERS["Authorization"]),
            ("Accept", "text/event-stream"),
            ("Accept", "application/json"),
        ])
        self.assertEqual(response.status_code, 200)

    async def test_protocol_version_negotiation_and_header_validation(self):
        for requested, expected in (
            ("2025-06-18", "2025-06-18"), ("2025-11-25", "2025-11-25"), ("unsupported", "2025-11-25"),
        ):
            with self.subTest(requested=requested):
                response = await self.rpc("initialize", {"protocolVersion": requested})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["result"]["protocolVersion"], expected)
                response = await self.rpc("ping", headers={**HEADERS, "MCP-Protocol-Version": expected})
                self.assertEqual(response.status_code, 200)
        for version in ("", "unsupported"):
            with self.subTest(version=version):
                response = await self.rpc("ping", headers={**HEADERS, "MCP-Protocol-Version": version})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["error"]["message"], "Unsupported MCP protocol version.")

    async def test_origin_rejection_precedes_media_validation(self):
        response = await self.rpc("ping", headers={
            **HEADERS, "Origin": "https://example.com", "Content-Type": "text/plain",
        })
        self.assertEqual(response.status_code, 403)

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

    async def test_monthly_roster_defaults_and_access(self):
        tools = (await self.rpc("tools/list")).json()["result"]["tools"]
        roster = next(tool for tool in tools if tool["name"] == "monthly_roster")
        self.assertIs(roster["inputSchema"]["properties"]["effective"]["default"], True)
        args = {"project_id": 3, "month": "2026-12-01"}
        self.db.execute.return_value.fetchall.return_value = []
        with patch("backend.app.get_project", return_value={"role": "viewer", "roster_enabled": True}) as project:
            for options in ({}, {"effective": True}, {"effective": False}):
                response = await self.rpc("tools/call", {"name": "monthly_roster", "arguments": {**args, **options}})
                result = response.json()["result"]
                self.assertFalse(result["isError"])
                expected = {"month": "2026-12", "members": []} if options.get("effective", True) else []
                self.assertEqual(json.loads(result["content"][0]["text"]), expected)
            rest = await self.client.get("/api/projects/3/roster", params={"month": args["month"]}, headers=HEADERS)
            self.assertEqual(rest.json(), [])
            for role, enabled in (("requester", True), ("admin", False)):
                project.return_value = {"role": role, "roster_enabled": enabled}
                response = await self.rpc("tools/call", {"name": "monthly_roster", "arguments": args})
                result = response.json()["result"]
                self.assertTrue(result["isError"])
                self.assertEqual(json.loads(result["content"][0]["text"])["status"], 404)

    async def test_nested_contract_is_enforced_before_dispatch(self):
        with patch("backend.mcp_service.dispatch") as dispatch:
            for name, args in [
                ("create_project", {"body": {"name": "P", "labels": ["Secret"]}}),
                ("import_tasks", {"project_id": 3, "body": {"tasks": [{"title": "T", "extra": "Secret"}]}}),
                ("create_task", {"project_id": 3, "body": {"tag_ids": ["Secret"], "title": "T"}}),
            ]:
                with self.subTest(name=name):
                    response = await self.rpc("tools/call", {"name": name, "arguments": args})
                    self.assertEqual(response.json()["error"]["code"], -32602)
                    self.assertNotIn("Secret", response.text)
            dispatch.assert_not_awaited()

    async def test_unknown_tool_and_invalid_arguments_fail(self):
        for name, arguments in (("no_such_tool", {}), ("add_comment", {"project_id": "bad", "task_id": 4, "body": {"body": "hello"}})):
            response = await self.rpc("tools/call", {"name": name, "arguments": arguments})
            self.assertEqual(response.status_code, 200)
            payload = response.json()
            self.assertTrue("error" in payload or payload.get("result", {}).get("isError"), payload)

    async def test_csv_export_returns_utf8_text_and_rejects_oversized_output(self):
        with patch("backend.app.get_project", return_value={"role": "admin"}) as project:
            self.db.execute.return_value.fetchall.return_value = [{
                "id": 8, "parent_id": None, "title": "会議", "description": "",
                "priority": "normal", "status": "done", "planned_start": None, "due_date": None,
                "assignee": None, "manual_progress": 100, "task_kind": "task",
            }]
            response = await self.rpc("tools/call", {"name": "export_tasks", "arguments": {"project_id": 3}})
            result = response.json()["result"]
            self.assertFalse(result["isError"])
            self.assertTrue(result["content"][0]["text"].startswith("\ufefftitle,depth,"))
            self.assertIn("会議,0,,normal,,,done,,100,task", result["content"][0]["text"])
            project.assert_called_once_with(self.db, 3, USER)
            self.db.execute.return_value.fetchall.return_value[0]["description"] = "会" * (CSV_MAX_BYTES // 3)
            response = await self.rpc("tools/call", {"name": "export_tasks", "arguments": {"project_id": 3}})
            result = response.json()["result"]
            self.assertTrue(result["isError"])
            self.assertEqual(json.loads(result["content"][0]["text"])["path"], "/api/projects/3/export/tasks.csv")

    async def test_sensitive_tools_require_explicit_confirmation(self):
        response = await self.rpc("tools/list")
        tools = {item["name"]: item["inputSchema"] for item in response.json()["result"]["tools"]}
        self.assertFalse({"issue_reset", "totp_reset"} & tools.keys())
        self.assertIn("export_tasks", tools)
        for name, arguments in (
            ("administrator_permission", {"body": {"email": "test@example.com", "allowed": False}}),
            ("delete_project", {"project_id": 3, "confirm_name": "Test"}),
            ("set_task_kind", {"project_id": 3, "task_id": 5,
                               "body": {"task_kind": "group", "base_kind": "task", "base_version": 1}}),
            ("transfer_owner", {"project_id": 3, "body": {"user_id": 9}}),
            ("project_settings", {"project_id": 3, "body": {"public_intake": False}}),
            ("set_project_features", {"project_id": 3, "body": {"documents_enabled": True}}),
        ):
            with self.subTest(name=name):
                self.assertIs(tools[name]["properties"]["confirm"]["const"], True)
                params = {"name": name, "arguments": arguments}
                for invalid in ({}, {"confirm": False}, {"confirm": 1}, {"confirm": "true"}):
                    arguments.update(invalid)
                    response = await self.rpc("tools/call", params)
                    self.assertEqual(response.json()["error"]["code"], -32602)
        with patch("backend.mcp_service.call_tool", return_value={"isError": False}) as dispatch:
            params = {"name": "delete_project", "arguments": {"project_id": 3, "confirm_name": "Test", "confirm": True}}
            response = await self.rpc("tools/call", params)
            self.assertFalse(response.json()["result"]["isError"])
            dispatch.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
