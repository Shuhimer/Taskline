import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from backend.agent import Chat, run_chat
from backend.app import app


class SensitiveActionTest(unittest.IsolatedAsyncioTestCase):
    async def run_actions(self, operations, project_id=None):
        local_requests, provider_payloads = [], []

        def local(request):
            local_requests.append((request.method, request.url.path))
            if request.url.path.endswith("/tasks/8"):
                return httpx.Response(200, json={"task_kind": "task", "kind_version": 7})
            return httpx.Response(200, json={"role": "admin"})

        def provider(request):
            provider_payloads.append(json.loads(request.content))
            if len(provider_payloads) == 1:
                message = {"role": "assistant", "tool_calls": [
                    {"id": str(index), "type": "function",
                     "function": {"name": name, "arguments": json.dumps(arguments)}}
                    for index, (name, arguments) in enumerate(operations)
                ]}
            else:
                message = {"role": "assistant", "content": "Review these actions."}
            return httpx.Response(200, json={"choices": [{"message": message}]})

        client = httpx.AsyncClient

        def create_client(**options):
            transport = local if "transport" in options else provider
            return client(**dict(options, transport=httpx.MockTransport(transport)))

        with patch("backend.agent.httpx.AsyncClient", side_effect=create_client), patch.dict("os.environ", OPENAI_MODEL="test"):
            result = await run_chat(SimpleNamespace(headers={}, app=app),
                                    Chat(message="Review actions", project_id=project_id, apply_changes=True),
                                    {"id": 1, "is_admin": True, "can_create": True})
        return result, local_requests, provider_payloads

    async def test_conversion_requires_a_matching_read_and_explicit_approval(self):
        target = {"project_id": 3, "task_id": 8}
        body = {"task_kind": "group", "base_kind": "task", "base_version": 7}
        action = ("set_task_kind", dict(target, body=body))
        for operations in ([action], [("get_task_detail", target), ("set_task_kind", dict(target, body=dict(body, base_version=6)))]):
            result, _, _ = await self.run_actions(operations, project_id=3)
            self.assertFalse(result["proposals"])
            self.assertFalse(result["receipts"])
        result, requests, _ = await self.run_actions([("get_task_detail", target), action], project_id=3)
        self.assertEqual(requests, [("GET", "/api/projects/3/capabilities"), ("GET", "/api/projects/3/tasks/8")])
        self.assertEqual(result["proposals"], [{"name": "set_task_kind", "method": "PUT",
                                               "path": "/api/projects/3/tasks/8/kind", "body": body, "query": {}}])
        self.assertFalse(result["receipts"])

    async def test_unlisted_and_nested_fields_are_not_proposed_or_applied(self):
        result, requests, _ = await self.run_actions([
            ("create_project", {"body": {"name": "Demo", "labels": ["Private"]}}),
            ("import_tasks", {"project_id": 3, "body": {"tasks": [{"title": "T", "unlisted": True}]}}),
        ])
        self.assertFalse(requests)
        self.assertFalse(result["proposals"])
        self.assertFalse(result["receipts"])

    async def test_project_sensitive_actions_and_csv_stay_with_the_client(self):
        result, requests, payloads = await self.run_actions([
            ("delete_project", {"project_id": 3, "confirm_name": "Project"}),
            ("delete_task", {"project_id": 3, "task_id": 9}),
            ("update_project_fields", {"project_id": 3, "body": {"public_intake": False}}),
            ("export_tasks", {"project_id": 3}),
        ], project_id=3)
        self.assertEqual(requests, [("GET", "/api/projects/3/capabilities")])
        self.assertEqual([item["name"] for item in result["proposals"]], ["delete_project", "delete_task", "update_project_fields", "export_tasks"])
        self.assertEqual(result["proposals"][-1], {"name": "export_tasks", "method": "GET",
                                                  "path": "/api/projects/3/export/tasks.csv", "body": None, "query": {}})
        self.assertFalse(result["receipts"])
        self.assertTrue(json.loads(payloads[1]["messages"][-1]["content"])["download_available"])

    async def test_account_recovery_is_excluded_and_permissions_are_always_proposed(self):
        result, requests, payloads = await self.run_actions([
            ("issue_reset", {"body": {"email": "test@example.com"}}),
            ("totp_reset", {"body": {"email": "test@example.com"}}),
            ("administrator_permission", {"body": {"email": "test@example.com", "allowed": True}}),
            ("viewer_permission", {"body": {"email": "test@example.com", "allowed": True}}),
            ("creation_permission", {"body": {"email": "test@example.com", "allowed": True}}),
        ])
        names = {entry["function"]["name"] for entry in payloads[0]["tools"]}
        self.assertFalse({"issue_reset", "totp_reset"} & names)
        self.assertFalse(requests)
        self.assertEqual([p["name"] for p in result["proposals"]],
                         ["administrator_permission", "viewer_permission", "creation_permission"])
        self.assertFalse(result["receipts"])
