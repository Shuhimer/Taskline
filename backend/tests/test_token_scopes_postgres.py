"""Scoped API token issuance and REST/MCP enforcement against PostgreSQL."""
import os
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import httpx
import psycopg
from psycopg import sql

from backend import app


@unittest.skipUnless(os.getenv("TASKLINE_TEST_DATABASE_URL"), "requires PostgreSQL test database")
class TokenScopeTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.url = os.environ["TASKLINE_TEST_DATABASE_URL"]
        self.schema = "token_scope_test_" + uuid.uuid4().hex
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.drop_schema)
        environment = patch.dict(os.environ, DATABASE_URL=self.url, PGOPTIONS=f"-c search_path={self.schema}")
        environment.start()
        self.addCleanup(environment.stop)
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name("schema.sql").read_text())
            user_id = db.execute(
                "INSERT INTO users(name,email,password_hash,is_admin) VALUES ('Owner','owner@example.test','unused',true) RETURNING id"
            ).fetchone()["id"]
            db.execute("INSERT INTO sessions(token_hash,user_id) VALUES(%s,%s)", (app.token_digest("owner-session"), user_id))
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)
        self.session = {"Cookie": "taskline_session=owner-session"}

    def drop_schema(self):
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))

    async def issue(self, **options):
        response = await self.client.post("/api/auth/token", headers=self.session, json=options)
        self.assertEqual(response.status_code, 201, response.text)
        issued = response.json()
        return {"Authorization": "Bearer " + issued["token"]}, issued

    async def mcp(self, headers, method, params=None):
        return await self.client.post("/api/mcp", headers=headers, json={
            "jsonrpc": "2.0", "id": 1, "method": method, **({"params": params} if params else {}),
        })

    async def test_read_token_cannot_write_or_mix_with_session_credentials(self):
        bearer, issued = await self.issue(scope="read")
        self.assertEqual((issued["scope"], issued["allowed_tools"]), ("read", None))
        status = await self.client.get("/api/auth/token", headers=self.session)
        self.assertEqual(status.json(), {"expires_at": issued["expires_at"], "scope": "read", "allowed_tools": None})
        me = await self.client.get("/api/auth/me", headers=bearer)
        self.assertEqual(me.status_code, 200)
        self.assertFalse({"scope", "allowed_tools", "token_scope", "token_tools"} & me.json().keys())

        mixed = {**bearer, **self.session}
        self.assertEqual((await self.client.get("/api/auth/me", headers=mixed)).status_code, 403)
        self.assertEqual((await self.mcp(mixed, "ping")).status_code, 403)
        self.assertEqual((await self.client.get("/api/auth/token", headers=mixed)).status_code, 401)
        self.assertEqual((await self.client.post("/api/auth/token", headers=mixed, json={})).status_code, 401)
        self.assertEqual((await self.client.delete("/api/auth/token", headers=mixed)).status_code, 401)
        self.assertEqual((await self.client.post("/api/auth/logout", headers=mixed)).status_code, 401)
        self.assertEqual((await self.client.get("/api/auth/me", headers=self.session)).status_code, 200)

        self.assertEqual((await self.client.get("/api/projects", headers=bearer)).status_code, 200)
        self.assertEqual((await self.client.post("/api/projects", headers=bearer, json={"name": "Denied"})).status_code, 403)
        self.assertEqual((await self.client.post("/api/agent/chat", headers=bearer, json={"message": "Denied"})).status_code, 403)
        approval = await self.client.post("/api/agent/history/1/apply", headers=bearer, json={"index": 0})
        self.assertEqual(approval.status_code, 403)
        listed = await self.mcp(bearer, "tools/list")
        tools = {tool["name"] for tool in listed.json()["result"]["tools"]}
        self.assertIn("projects", tools)
        self.assertNotIn("create_project", tools)

    async def test_tool_allowlist_matches_rest_method_and_mcp_catalog(self):
        project = await self.client.post("/api/projects", headers=self.session, json={"name": "Existing"})
        self.assertEqual(project.status_code, 201, project.text)
        path = f"/api/projects/{project.json()['id']}/settings"
        bearer, issued = await self.issue(allowed_tools=["projects", "project_settings", "projects"])
        self.assertEqual((issued["scope"], issued["allowed_tools"]), ("write", ["projects", "project_settings"]))
        self.assertEqual((await self.client.get("/api/projects", headers=bearer)).status_code, 200)
        self.assertEqual((await self.client.get("/api/dashboard", headers=bearer)).status_code, 403)
        self.assertEqual((await self.client.post("/api/projects", headers=bearer, json={"name": "Denied"})).status_code, 403)
        self.assertEqual((await self.client.put(path, headers=bearer, json={"name": "Denied"})).status_code, 403)
        self.assertEqual((await self.client.patch(path, headers=bearer, json={"name": "Allowed"})).status_code, 204)
        self.assertEqual((await self.client.post("/api/agent/chat", headers=bearer, json={"message": "Denied"})).status_code, 403)
        approval = await self.client.post("/api/agent/history/1/apply", headers=bearer, json={"index": 0})
        self.assertEqual(approval.status_code, 403)

        listed = await self.mcp(bearer, "tools/list")
        self.assertEqual({tool["name"] for tool in listed.json()["result"]["tools"]}, {"projects", "project_settings"})
        response = await self.mcp(bearer, "tools/call", {"name": "projects"})
        self.assertFalse(response.json()["result"]["isError"])
        response = await self.mcp(bearer, "tools/call", {"name": "dashboard"})
        self.assertEqual(response.json()["error"]["code"], -32602)

    async def test_invalid_allowlist_does_not_replace_default_write_token(self):
        bearer, issued = await self.issue()
        self.assertEqual((issued["scope"], issued["allowed_tools"]), ("write", None))
        for options in (
            {"scope": "full"},
            {"allowed_tools": []},
            {"allowed_tools": ["not_a_tool"]},
            {"allowed_tools": ["issue_reset"]},
            {"scope": "read", "allowed_tools": ["create_project"]},
            {"allowed_tool": ["projects"]},
        ):
            with self.subTest(options=options):
                response = await self.client.post("/api/auth/token", headers=self.session, json=options)
                self.assertEqual(response.status_code, 422)
        response = await self.client.post("/api/projects", headers=bearer, json={"name": "Legacy access"})
        self.assertEqual(response.status_code, 201, response.text)
