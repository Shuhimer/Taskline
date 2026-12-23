import unittest

from backend.agent import catalog
from backend.app import app


class AgentCatalogTest(unittest.TestCase):
    def test_requester_scope(self):
        tools = catalog(app, {"is_admin": False, "can_create": False}, 4, "requester")
        self.assertIn("project_workspace", tools)
        self.assertIn("add_comment", tools)
        self.assertNotIn("change_task", tools)
        self.assertNotIn("create_project", tools)
        self.assertNotIn("project_access", tools)
        self.assertTrue(all(path.startswith("/api/projects/{project_id}") for _, _, path in tools.values()))

    def test_task_schema_contains_required_title_and_nested_import_items(self):
        tools = catalog(app, {"is_admin": True, "can_create": True}, None, None)
        for name in ("create_task", "import_tasks"):
            schema = tools[name][0]["function"]["parameters"]["properties"]["body"]
            task = schema if name == "create_task" else schema["properties"]["tasks"]["items"]
            self.assertIn("title", task["required"])
            self.assertEqual(task["properties"]["title"]["type"], "string")

    def test_group_creation_and_conversion_permissions(self):
        for role in ("admin", "developer", "viewer", "requester"):
            tools = catalog(app, {"is_admin": False, "can_create": False}, 4, role)
            self.assertEqual("set_task_kind" in tools, role == "admin")
            for name in ("create_task", "import_tasks"):
                if role == "viewer":
                    self.assertNotIn(name, tools)
                    continue
                fields = tools[name][0]["function"]["parameters"]["properties"]["body"]["properties"]
                if name == "import_tasks":
                    fields = fields["tasks"]["items"]["properties"]
                if role == "requester":
                    self.assertEqual(fields["task_kind"]["const"], "task")
                else:
                    self.assertIn("group", fields["task_kind"]["enum"])

    def test_model_cannot_call_credentials_or_itself(self):
        tools = catalog(app, {"is_admin": True, "can_create": True}, None, None)
        for name in ("login", "register", "agent_chat"):
            self.assertNotIn(name, tools)
        self.assertIn("creation_permission", tools)


if __name__ == "__main__":
    unittest.main()
