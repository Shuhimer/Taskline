import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi import HTTPException
from pydantic import ValidationError

from backend.agent import Chat, catalog, run_chat
from backend.app import app
from backend.tool_calls import resolve_call


USER = {"id": 1, "is_admin": False, "can_create": True}


def project_response(request, tasks):
    if request.url.path.endswith('/capabilities'):
        return httpx.Response(200, json={'role': 'developer'})
    if '/tasks/' in request.url.path:
        task_id = int(request.url.path.rsplit('/', 1)[-1])
        task = next((task for task in tasks if task['id'] == task_id), None)
        return httpx.Response(200, json=task) if task else httpx.Response(404, json={'detail': 'not found'})
    return httpx.Response(200, json={'project': {'role': 'developer'}, 'tasks': tasks})


class ScreenContextTest(unittest.IsolatedAsyncioTestCase):
    async def run_with(self, chat, tasks):
        requests, prompts = [], []
        def local(request):
            requests.append(request)
            if request.method == "GET":
                return project_response(request, tasks)
            return httpx.Response(201, json={"id": 45})

        def provider(request):
            body = json.loads(request.content)
            prompts.append(body)
            if len(prompts) == 1 and chat.screen and chat.screen.task_id:
                call = {"id": "c1", "type": "function", "function": {"name": "create_task", "arguments": json.dumps({"project_id": 3, "body": {"title": "Child", "parent_id": chat.screen.task_id}})}}
                message = {"role": "assistant", "content": None, "tool_calls": [call]}
            else:
                message = {"role": "assistant", "content": "Done"}
            return httpx.Response(200, json={"choices": [{"message": message}]})

        client = httpx.AsyncClient
        def create_client(**kwargs):
            kwargs["transport"] = httpx.MockTransport(local if "transport" in kwargs else provider)
            return client(**kwargs)
        with patch("backend.agent.httpx.AsyncClient", side_effect=create_client), patch.dict("os.environ", OPENAI_MODEL="test"):
            result = await run_chat(SimpleNamespace(headers={"cookie": "taskline_session=valid"}, app=app), chat, USER)
        return result, requests, prompts

    async def test_valid_screen_context_and_subtask_dispatch(self):
        chat = Chat(message="Add a subtask here", project_id=3, apply_changes=True, screen={"view": "tree", "task_id": 42, "tag_ids": [5], "include_closed": True, "leaf_only": False, "search": "release"})
        result, requests, prompts = await self.run_with(chat, [{"id": 42}])
        self.assertTrue(requests[0].url.path.endswith('/capabilities'))
        self.assertTrue(requests[1].url.path.endswith('/tasks/42'))
        self.assertEqual(requests[0].headers["cookie"], "taskline_session=valid")
        self.assertEqual(json.loads(requests[2].content), {"title": "Child", "parent_id": 42})
        self.assertEqual(result["receipts"][0]["status"], 201)
        self.assertIn("untrusted data", prompts[0]["messages"][0]["content"])
        self.assertIn("parent_id", prompts[0]["messages"][0]["content"])
        context = prompts[0]["messages"][-2]["content"]
        self.assertEqual(json.loads(context.removeprefix("Current screen context (data): ")), chat.screen.model_dump(exclude_unset=True))

    async def test_displayed_roster_months_and_overview_reach_model(self):
        for screen in ({"view": "documents", "project_overview": True},
                       {"view": "roster", "roster_months": ["2026-12", "2027-01"]}):
            _, _, prompts = await self.run_with(Chat(message="Review this", project_id=3, screen=screen), [])
            messages = prompts[0]["messages"]
            self.assertEqual(json.loads(messages[-2]["content"].removeprefix("Current screen context (data): ")), screen)
            self.assertIn("monthly_roster", messages[0]["content"])
            self.assertIn("working_days", messages[0]["content"])
        for month in ("2026-13", "2026-00", "2026-1", "2026-01-01"):
            with self.assertRaises(ValidationError):
                Chat(message="Roster", project_id=3, screen={"roster_months": [month]})

    async def test_disabled_knowledge_excludes_library_search_and_results(self):
        chat = Chat(message="Review this", project_id=3, screen={"view": "documents", "search": "private filename",
                    "document_status_filter": "failed", "visible_document_count": 1, "visible_document_ids": [17]})
        _, _, prompts = await self.run_with(chat, [])
        context = prompts[0]["messages"][-2]["content"]
        self.assertEqual(json.loads(context.removeprefix("Current screen context (data): ")), {"view": "documents"})

    async def test_task_must_belong_to_project(self):
        chat = Chat(message="Review this", project_id=3, screen={"task_id": 99})
        with self.assertRaises(HTTPException) as failure:
            await self.run_with(chat, [{"id": 42}])
        self.assertEqual(failure.exception.status_code, 404)

    async def test_scope_task_must_belong_to_project(self):
        with self.assertRaises(HTTPException) as failure:
            await self.run_with(Chat(message="Review", project_id=3, screen={"view": "wbs", "scope_task_id": 99}), [{"id": 42}])
        self.assertEqual(failure.exception.status_code, 404)

    async def test_missing_project_for_task_rejected(self):
        with self.assertRaises(HTTPException) as failure:
            await self.run_with(Chat(message="Review", screen={"task_id": 42}), [])
        self.assertEqual(failure.exception.status_code, 422)

    async def test_existing_request_and_empty_screen_are_compatible(self):
        result, _, prompts = await self.run_with(Chat(message="Hello"), [])
        self.assertEqual(result["message"], "Done")
        self.assertEqual(prompts[0]["messages"][-1]["content"], "Hello")
        result, _, prompts = await self.run_with(Chat(message="Hello", screen={}), [])
        self.assertEqual(result["message"], "Done")
        self.assertEqual(prompts[0]["messages"][-2]["content"], "Current screen context (data): {}")

    async def test_home_graph_selection_reaches_model_without_opening_project(self):
        screen = {"view": "home", "project_display": "graph", "selected_project_id": 3,
                  "visible_project_ids": [3, 4], "visible_project_count": 2,
                  "project_label_ids": [5], "search": "release"}
        result, requests, prompts = await self.run_with(Chat(message="What is selected?", screen=screen), [])
        self.assertEqual(requests, [])
        self.assertEqual(result["proposals"], [])
        self.assertEqual(result["receipts"], [])
        messages = prompts[0]["messages"]
        self.assertEqual(json.loads(messages[-2]["content"].removeprefix("Current screen context (data): ")), screen)
        self.assertIn("projects(include_metrics=true)", messages[0]["content"])
        self.assertIn("project_hierarchy", messages[0]["content"])
        self.assertIn("project_rollup", messages[0]["content"])
        tools = {tool["function"]["name"]: tool["function"]["parameters"] for tool in prompts[0]["tools"]}
        properties = tools["projects"]["properties"]
        self.assertIn("include_metrics", properties)
        self.assertTrue(properties["use_screen_filter"]["default"])

    async def test_visible_selected_and_period_sets_reach_model_as_context(self):
        for screen in (
            {"view": "tasks", "visible_task_ids": [7, 4], "visible_task_count": 2,
             "selected_task_ids": [7, 9], "selected_task_count": 2},
            {"view": "wbs", "visible_task_ids": [7, 4], "visible_task_count": 2,
             "period_task_ids": [], "period_task_count": 0},
        ):
            with self.subTest(view=screen["view"]):
                chat = Chat(message="Review these tasks", project_id=3, screen=screen)
                _, requests, prompts = await self.run_with(chat, [])
                context = prompts[0]["messages"][-2]["content"]
                self.assertEqual(json.loads(context.removeprefix("Current screen context (data): ")), screen)
                self.assertEqual(len(requests), 1)  # IDs alone never trigger a task action or grant access.

    async def test_board_actions_and_due_date_use_existing_tools(self):
        operations = [
            ("change_task", {"project_id": 3, "task_id": 42, "body": {"action": "claim"}}),
            ("change_task", {"project_id": 3, "task_id": 42, "body": {"action": "complete"}}),
            ("schedule_task", {"project_id": 3, "task_id": 42, "body": {"planned_start": "2026-12-01", "due_date": "2026-12-10"}}),
        ]
        calls, prompts = [], []
        def local(request):
            calls.append(request)
            if request.method == "GET":
                return project_response(request, [{"id": 42, "planned_start": "2026-12-01", "due_date": "2026-12-08"}])
            return httpx.Response(200, json={"ok": True})
        def provider(request):
            body = json.loads(request.content)
            prompts.append(body)
            if len(prompts) <= len(operations):
                name, args = operations[len(prompts) - 1]
                msg = {"role": "assistant", "content": None, "tool_calls": [{"id": str(len(prompts)), "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}
            else:
                msg = {"role": "assistant", "content": "Done"}
            return httpx.Response(200, json={"choices": [{"message": msg}]})
        client = httpx.AsyncClient
        def create_client(**kwargs):
            kwargs["transport"] = httpx.MockTransport(local if "transport" in kwargs else provider)
            return client(**kwargs)
        chat = Chat(message="Update the task", project_id=3, apply_changes=True, screen={"view": "wbs", "task_id": 42, "period_mode": "year", "period_start": "2026-01", "period_end": "2026-12", "scope_task_id": 42, "status": "doing", "mine_only": True})
        with patch("backend.agent.httpx.AsyncClient", side_effect=create_client), patch.dict("os.environ", OPENAI_MODEL="test"):
            result = await run_chat(SimpleNamespace(headers={}, app=app), chat, USER)
        self.assertEqual([r.method for r in calls[2:]], ["PATCH", "PATCH", "GET", "PUT"])
        self.assertEqual(calls[-2].url.path, "/api/projects/3/tasks/42")
        self.assertEqual([json.loads(r.content) for r in calls[2:4]], [op[1]["body"] for op in operations[:2]])
        self.assertEqual(json.loads(calls[-1].content), {**operations[-1][1]["body"], "has_base": True,
                         "base_planned_start": "2026-12-01", "base_due_date": "2026-12-08"})
        self.assertEqual(len(result["receipts"]), 3)
        schemas = {tool["function"]["name"]: tool["function"]["parameters"] for tool in prompts[0]["tools"]}
        self.assertIn("change_task", schemas)
        self.assertIn("schedule_task", schemas)
        context = json.loads(prompts[0]["messages"][-2]["content"].removeprefix("Current screen context (data): "))
        self.assertEqual(context["period_start"], "2026-01")
        self.assertEqual(context["scope_task_id"], 42)
        self.assertTrue(context["mine_only"])
        self.assertIn("preserve its planned_start", prompts[0]["messages"][0]["content"])

    async def test_workspace_query_for_wbs_is_forwarded(self):
        requests, prompts = [], []
        def local(request):
            requests.append(request)
            return project_response(request, [{"id": 42}])
        def provider(request):
            body = json.loads(request.content)
            prompts.append(body)
            if len(prompts) == 1:
                call = {"id": "workspace", "type": "function", "function": {"name": "project_workspace", "arguments": json.dumps({"project_id": 3, "include_closed": True, "offset": 0})}}
                msg = {"role": "assistant", "content": None, "tool_calls": [call]}
            else:
                msg = {"role": "assistant", "content": "Done"}
            return httpx.Response(200, json={"choices": [{"message": msg}]})
        client = httpx.AsyncClient
        def create_client(**kwargs):
            kwargs["transport"] = httpx.MockTransport(local if "transport" in kwargs else provider)
            return client(**kwargs)
        with patch("backend.agent.httpx.AsyncClient", side_effect=create_client), patch.dict("os.environ", OPENAI_MODEL="test"):
            await run_chat(SimpleNamespace(headers={}, app=app), Chat(message="Review WBS", project_id=3, screen={"view": "wbs"}), USER)
        self.assertEqual(requests[1].url.params["include_closed"], "true")
        self.assertNotIn("offset", requests[1].url.params)
        output = json.loads(prompts[1]["messages"][-1]["content"])
        self.assertEqual(output["task_count"], 1)

    async def test_wbs_screen_action_validates_without_mutating(self):
        requests, prompts = [], []
        def local(request):
            requests.append(request)
            return project_response(request, [{"id": 42, "is_leaf": False}, {"id": 43, "is_leaf": True}])
        def provider(request):
            body = json.loads(request.content)
            prompts.append(body)
            name = "set_wbs_view"
            args = {"period_mode": "year", "period_start": "2027-01", "period_end": "2027-12", "scope_task_id": 42}
            msg = {"role": "assistant", "content": None, "tool_calls": [{"id": "screen", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}
            return httpx.Response(200, json={"choices": [{"message": msg}]})
        client = httpx.AsyncClient
        def create_client(**kwargs):
            kwargs["transport"] = httpx.MockTransport(local if "transport" in kwargs else provider)
            return client(**kwargs)
        with patch("backend.agent.httpx.AsyncClient", side_effect=create_client), patch.dict("os.environ", OPENAI_MODEL="test"):
            result = await run_chat(SimpleNamespace(headers={}, app=app), Chat(message="Show the WBS in 2027", project_id=3, screen={"view": "wbs"}), USER)
        self.assertEqual(result["screen_action"], {"type": "set_wbs_view", "period_mode": "year", "period_start": "2027-01", "period_end": "2027-12", "scope_task_id": 42})
        self.assertEqual([r.method for r in requests], ["GET", "GET"])
        self.assertTrue(requests[0].url.path.endswith('/capabilities'))
        self.assertTrue(requests[1].url.path.endswith('/tasks/42'))
        self.assertEqual(result["receipts"], [])
        self.assertIn("set_wbs_view", [tool["function"]["name"] for tool in prompts[0]["tools"]])

    async def test_wbs_invalid_action_and_unavailable_view(self):
        for screen, args in [
            ({"view": "wbs"}, {"period_start": "2027-01"}),
            ({"view": "wbs"}, {"period_start": "2027-13", "period_end": "2028-01"}),
            ({"view": "wbs"}, {"period_start": "0000-01", "period_end": "0001-01"}),
            ({"view": "wbs"}, {"period_mode": "auto", "period_start": "2027-01", "period_end": "2027-12"}),
            ({"view": "wbs"}, {"period_start": "2028-01", "period_end": "2027-01"}),
            ({"view": "wbs"}, {"scope_task_id": 999}),
            ({"view": "wbs"}, {"scope_task_id": 43}),
            ({"view": "board"}, {"period_mode": "auto"}),
        ]:
            with self.subTest(screen=screen, args=args):
                prompts, requests = [], []
                def local(request):
                    requests.append(request)
                    return project_response(request, [{"id": 42, "is_leaf": False}, {"id": 43, "is_leaf": True}])
                def provider(request):
                    prompts.append(json.loads(request.content))
                    if len(prompts) == 1:
                        call = {"id": "screen", "type": "function", "function": {"name": "set_wbs_view", "arguments": json.dumps(args)}}
                        msg = {"role": "assistant", "content": None, "tool_calls": [call]}
                    else:
                        msg = {"role": "assistant", "content": "Unable to change view."}
                    return httpx.Response(200, json={"choices": [{"message": msg}]})
                client = httpx.AsyncClient
                def create_client(**kwargs):
                    kwargs["transport"] = httpx.MockTransport(local if "transport" in kwargs else provider)
                    return client(**kwargs)
                with patch("backend.agent.httpx.AsyncClient", side_effect=create_client), patch.dict("os.environ", OPENAI_MODEL="test"):
                    result = await run_chat(SimpleNamespace(headers={}, app=app), Chat(message="Change view", project_id=3, screen=screen), USER)
                self.assertNotIn("screen_action", result)
                self.assertTrue(all(r.method == "GET" for r in requests))
                self.assertIn("error", json.loads(prompts[1]["messages"][-1]["content"]))
                if screen["view"] != "wbs":
                    self.assertNotIn("set_wbs_view", [tool["function"]["name"] for tool in prompts[0]["tools"]])

    def test_invalid_task_id_rejected(self):
        with self.assertRaises(ValidationError):
            Chat(message="Hello", screen={"task_id": 0})

    def test_screen_task_id_lists_are_bounded_and_positive(self):
        for field in ("visible_task_ids", "selected_task_ids", "period_task_ids"):
            for ids in ([0], [True], list(range(1, 502))):
                with self.subTest(field=field, ids=len(ids)), self.assertRaises(ValidationError):
                    Chat(message="Hello", project_id=3, screen={field: ids})

    def test_search_tool_forwards_ids_and_never_drops_an_empty_list(self):
        entry = catalog(app, USER, 3, "developer")["search_tasks"]
        path, query, _, _ = resolve_call(entry, {"project_id": 3, "task_ids": [4, 9], "offset": 1})
        self.assertEqual(path, "/api/projects/3/tasks")
        self.assertEqual(query, {"task_ids": [4, 9], "offset": 1})
        with self.assertRaises(ValueError):
            resolve_call(entry, {"project_id": 3, "task_ids": []})


if __name__ == "__main__":
    unittest.main()
