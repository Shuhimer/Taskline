"""Exercise cross-channel reporting, approvals and private execution history."""
import json
import os
import unittest
from unittest.mock import patch

import httpx

from backend import app
from backend.tests import test_mcp_postgres as fixtures


@unittest.skipUnless(os.getenv("TASKLINE_TEST_DATABASE_URL"), "requires PostgreSQL test database")
class ExecutionTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.MCPPostgresTest.asyncSetUp
    asyncTearDown = fixtures.MCPPostgresTest.asyncTearDown
    call = fixtures.MCPPostgresTest.call
    rpc = fixtures.MCPPostgresTest.rpc
    rpc_packet = fixtures.MCPPostgresTest.rpc_packet

    def session(self, actor):
        return {"Cookie": "taskline_session=session-" + actor}

    async def test_history_is_private_sanitized_and_expires(self):
        path = "/api/agent/executions"
        owner = self.session("owner")
        tools = await self.client.get("/api/auth/token/tools", headers=owner)
        self.assertTrue(any(row["name"] == "project_report" and row["method"] == "GET" for row in tools.json()))
        project = await self.call("owner", "create_project", body={"name": "Confidential project"})
        pid = project["id"]
        error, detail = await self.rpc("outsider", "project_report", {"project_id": pid})
        self.assertTrue(error)
        self.assertEqual(detail["status"], 404)
        own = await self.client.get(path, headers=owner)
        self.assertEqual([e["tool"] for e in own.json()], ["create_project"])
        self.assertNotIn("Confidential", own.text)
        self.assertEqual((await self.client.get(path + "?all_users=true", headers=owner)).status_code, 403)
        admin = self.session("admin")
        listing = await self.client.get(path + "?all_users=true&channel=mcp", headers=admin)
        self.assertEqual([e["status"] for e in listing.json()], [404, 201])
        self.assertEqual(listing.json()[0]["project_id"], pid)
        self.assertEqual(set(listing.json()[0]), {"id", "actor_name", "tool", "created_at", "project_id", "channel", "status"})
        page = await self.client.get(path + "?all_users=true&limit=1&offset=1", headers=admin)
        self.assertEqual(page.json(), listing.json()[1:])
        with app.connect() as db:
            db.execute("UPDATE agent_executions SET created_at=now()-interval '31 days'")
        self.assertEqual((await self.client.get(path, headers=owner)).json(), [])
        app.purge_agent_history()
        with app.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) AS n FROM agent_executions").fetchone()["n"], 0)

    async def test_report_to_unpublished_draft_requires_approval(self):
        pid = (await self.call("owner", "create_project", body={"name": "Review"}))["id"]
        with app.connect() as db:
            db.execute("UPDATE projects SET documents_enabled=true WHERE id=%s", (pid,))
        owner = self.session("owner")
        turns = []
        def model(request):
            prompt = json.loads(request.content)
            turns.append(prompt)
            if len(turns) == 1:
                name, args = "project_report", {"project_id": pid}
            elif len(turns) == 2:
                self.assertEqual(json.loads(prompt["messages"][-1]["content"])["totals"]["total"], 0)
                name = "create_wiki_draft"
                args = {"project_id": pid, "body": {"title": "Plan", "body": "# Confidential report"}}
            else:
                return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "Review draft."}}]})
            call = {"id": str(len(turns)), "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
            return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "tool_calls": [call]}}]})
        client = httpx.AsyncClient
        def factory(**kwargs):
            kwargs.setdefault("transport", httpx.MockTransport(model))
            return client(**kwargs)
        with patch.dict(os.environ, TASKLINE_DOCUMENTS_ENABLED="true", TASKLINE_DOCUMENT_MODEL_ENABLED="true",
                        OPENAI_MODEL="test"), patch.object(httpx, "AsyncClient", side_effect=factory):
            response = await self.client.post("/api/agent/chat", headers=owner, json={
                "message": "Draft a report", "request_key": "draft-123456", "project_id": pid, "apply_changes": True})
            self.assertEqual(response.status_code, 200, response.text)
            result = response.json()
            self.assertEqual([p["name"] for p in result["proposals"]], ["create_wiki_draft"])
            with app.connect() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) AS n FROM wiki_pages").fetchone()["n"], 0)
            for _ in range(2):
                response = await self.client.post(f"/api/agent/history/{result['history_id']}/apply", headers=owner, json={"index": 0})
                self.assertEqual(response.status_code, 200, response.text)
        events = await self.client.get("/api/agent/executions?channel=agent", headers=owner)
        self.assertEqual([e["tool"] for e in events.json()], ["create_wiki_draft", "project_report"])
        self.assertNotIn("Confidential", events.text)
        with app.connect() as db:
            self.assertEqual(db.execute("SELECT published_revision FROM wiki_pages").fetchall(), [{"published_revision": 0}])

    async def test_mcp_knowledge_writes_are_explicit_and_opt_in(self):
        pid = (await self.call("owner", "create_project", body={"name": "Review"}))["id"]
        with app.connect() as db:
            db.execute("UPDATE projects SET documents_enabled=true WHERE id=%s", (pid,))
            db.execute("UPDATE service_settings SET document_mcp_enabled=true")
            db.execute("UPDATE projects SET document_mcp_enabled=true WHERE id=%s", (pid,))
        headers = {"Authorization": "Bearer " + self.tokens["owner"]}
        args = {"project_id": pid, "body": {"title": "Review", "body": "Private notes"}}
        data = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "create_wiki_draft", "arguments": args}}
        with patch.dict(os.environ, TASKLINE_DOCUMENTS_ENABLED="true",
                        TASKLINE_DOCUMENT_MODEL_ENABLED="false"):
            denied = await self.client.post("/api/mcp", headers=headers, json=data)
            self.assertIn("confirmation", denied.json()["error"]["message"])
            draft = await self.call("owner", "create_wiki_draft", **args, confirm=True)
            self.assertGreater(draft["id"], 0)
        with app.connect() as db:
            db.execute("UPDATE service_settings SET document_mcp_enabled=false")
        denied = await self.client.post("/api/mcp", headers=headers, json=data)
        self.assertEqual(denied.json()["error"]["message"], "Unknown tool.")

    async def test_mcp_requires_both_switches_and_rechecks_each_project(self):
        self.enterContext(patch.dict(os.environ, TASKLINE_DOCUMENTS_ENABLED="true",
                                     TASKLINE_DOCUMENT_MODEL_ENABLED="true"))
        endpoint = "/api/admin/document-mcp"
        owner, admin = self.session("owner"), self.session("admin")
        a, b = [(await self.call("owner", "create_project", body={"name": name}))["id"]
                for name in ("Alpha", "Beta")]
        for pid in (a, b):
            await self.call("owner", "set_project_features", project_id=pid, confirm=True,
                            body={"documents_enabled": True})
        path = f"/api/projects/{a}/ai-settings"
        enable = {"document_mcp_enabled": True}
        self.assertFalse((await self.client.get(endpoint, headers=admin)).json()["enabled"])
        self.assertEqual((await self.client.put(endpoint, headers=owner, json={"enabled": True})).status_code, 403)
        self.assertEqual((await self.client.put(path, headers=owner, json=enable)).status_code, 409)
        self.assertTrue((await self.client.put(endpoint, headers=admin, json={"enabled": True})).json()["enabled"])
        self.assertEqual((await self.client.put(path, headers=self.session("outsider"), json=enable)).status_code, 404)
        self.assertTrue((await self.client.put(path, headers=owner, json=enable)).json()["mcp_enabled"])
        tools = await self.client.get("/api/auth/token/tools", headers=admin)
        self.assertFalse({"set_document_mcp", "test_project_model", "update_project_ai_settings"} &
                         {x["name"] for x in tools.json()})
        await self.call("owner", "list_project_documents", project_id=a)
        for pid in (b, None, "1"):
            result = await self.rpc_packet("owner", "list_project_documents", {"project_id": pid})
            self.assertIn("error", result)
        self.assertEqual((await self.client.put(path, headers={"Authorization": "Bearer " + self.tokens["owner"]},
                                                json=enable)).status_code, 401)
        await self.client.put(endpoint, headers=admin, json={"enabled": False})
        state = (await self.client.get(path, headers=owner)).json()
        self.assertTrue(state["document_mcp_enabled"])
        self.assertFalse(state["mcp_enabled"])
        self.assertIn("error", await self.rpc_packet("owner", "list_project_documents", {"project_id": a}))
        self.assertTrue((await self.call("owner", "project_capabilities", project_id=a))["document_ai_enabled"])

    async def test_model_check_is_manual_and_sends_no_project_data(self):
        pid = (await self.call("owner", "create_project", body={"name": "Confidential"}))["id"]
        path = f"/api/projects/{pid}/ai-settings/test"
        with patch.dict(os.environ, OPENAI_MODEL="test"), patch.object(httpx, "post") as post:
            self.assertEqual((await self.client.post(path, headers=self.session("dev"))).status_code, 404)
            post.assert_not_called()
            post.return_value.json.return_value = {"choices": [{"message": {"content": "OK"}}]}
            result = await self.client.post(path, headers=self.session("owner"))
            self.assertTrue(result.json()["ok"])
            self.assertNotIn("Confidential", str(post.call_args))
            post.return_value.json.return_value = {}
            self.assertEqual((await self.client.post(path, headers=self.session("owner"))).json()["reason"], "invalid_response")
            post.side_effect = httpx.ReadTimeout("sensitive details")
            response = await self.client.post(path, headers=self.session("owner"))
            self.assertEqual(response.json()["reason"], "timeout")
            self.assertNotIn("sensitive details", response.text)

    async def test_tool_probe_uses_fixed_parameters_and_checks_actual_tool_calls(self):
        pid = (await self.call("owner", "create_project", body={"name": "Private project"}))["id"]
        path = f"/api/projects/{pid}/ai-settings/test?mode=tools"
        with patch.dict(os.environ, OPENAI_MODEL="test"), patch.object(httpx, "post") as post:
            self.assertEqual((await self.client.post(path, headers=self.session("dev"))).status_code, 404)
            post.assert_not_called()
            post.return_value.json.return_value = {"choices": [{"message": {"content": "OK"}}]}
            response = await self.client.post(path, headers=self.session("owner"))
            self.assertEqual(response.json()["reason"], "tool_call_missing")
            payload = post.call_args.kwargs["json"]
            self.assertEqual(payload["tools"][0]["function"]["name"], "taskline_probe")
            self.assertNotIn("Private project", json.dumps(payload))
            self.assertNotIn("tool_choice", payload)
            message = {"tool_calls": [{"type": "function", "id": "probe1", "function": {
                "name": "taskline_probe", "arguments": '{"value":"ready"}',
            }}]}
            post.return_value.json.return_value = {"choices": [{"message": message}]}
            response = await self.client.post(path, headers=self.session("owner"))
            self.assertTrue(response.json()["ok"])
            for arguments in ("not JSON", '{"value":"wrong"}', '{"value":"ready","extra":true}'):
                message["tool_calls"][0]["function"]["arguments"] = arguments
                response = await self.client.post(path, headers=self.session("owner"))
                self.assertEqual(response.json()["reason"], "invalid_response")
            response = await self.client.post(path.replace("tools", "other"), headers=self.session("owner"))
            self.assertEqual(response.status_code, 422)


class ModelProbeErrorsTest(unittest.TestCase):
    def test_provider_errors_have_distinct_safe_codes(self):
        from backend.document_ai import check_model

        request = httpx.Request("POST", "https://model.example/v1/chat/completions")
        failures = {400: "request_rejected", 401: "authentication_failed", 403: "permission_denied",
                    404: "model_or_endpoint_not_found", 422: "request_rejected",
                    429: "rate_limited", 503: "provider_error"}
        with patch.dict(os.environ, OPENAI_MODEL="test"):
            for status, reason in failures.items():
                with self.subTest(status=status), patch.object(httpx, "post", return_value=httpx.Response(
                    status, request=request, json={"message": "sensitive upstream details"},
                )):
                    result = check_model()
                    self.assertFalse(result["ok"])
                    self.assertEqual(result["reason"], reason)
                    self.assertNotIn("sensitive", str(result))
