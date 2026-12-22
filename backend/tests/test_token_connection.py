import os
import unittest

from backend.tests import test_mcp_postgres as fixtures


@unittest.skipUnless(os.getenv("TASKLINE_TEST_DATABASE_URL"), "requires PostgreSQL test database")
class TokenConnectionTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.MCPPostgresTest.asyncSetUp
    asyncTearDown = fixtures.MCPPostgresTest.asyncTearDown

    async def test_connection_checks_issued_token_through_mcp_discovery(self):
        cookie = {"Cookie": "taskline_session=session-owner"}
        path = "/api/auth/token/test"

        async def check(token, session=cookie):
            return await self.client.post(path, headers={**session, "X-Taskline-Test-Token": f"Bearer {token}",
                                                          "Origin": "http://test"})

        result = await self.client.post("/api/auth/token", headers=cookie,
                                        json={"scope": "read", "allowed_tools": ["search_tasks"]})
        token = result.json()["token"]
        self.assertEqual((await check(self.tokens["owner"])).status_code, 403)
        self.assertEqual((await check(self.tokens["dev"])).status_code, 403)
        self.assertEqual((await check(token, {})).status_code, 401)
        verified = await check(token)
        self.assertEqual(verified.status_code, 200, verified.text)
        self.assertEqual(verified.json(), {"tools": ["search_tasks"]})
        self.assertEqual(verified.headers.get("cache-control"), "no-store")
        await self.client.delete("/api/auth/token", headers=cookie)
        self.assertEqual((await check(token)).status_code, 403)
