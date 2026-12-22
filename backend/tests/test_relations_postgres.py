"""Authenticated project hierarchy integration tests against a disposable schema."""
import asyncio
import json
import os
import unittest

from backend import app
from backend.tests import test_mcp_postgres as fixtures


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL')
class RelationsTest(unittest.IsolatedAsyncioTestCase):
    rpc_packet = fixtures.MCPPostgresTest.rpc_packet
    rpc = fixtures.MCPPostgresTest.rpc
    call = fixtures.MCPPostgresTest.call

    async def asyncSetUp(self):
        await fixtures.MCPPostgresTest.asyncSetUp(self)
        self.addAsyncCleanup(fixtures.MCPPostgresTest.asyncTearDown, self)
        self.a, self.b, self.c, self.d = [
            (await self.call("owner", "create_project", body={"name": name, "public_intake": False}))["id"]
            for name in "ABCD"]
        await self.call("owner", "assign_member", project_id=self.a, confirm=True,
                        body={"email": "dev@example.test", "role": "admin"})

    async def request(self, method, path, actor="owner", **kw):
        return await self.client.request(method, "/api/projects" + path,
                                         headers={"Cookie": "taskline_session=session-" + actor}, **kw)

    async def link(self, a, b, remove=False):
        await self.call("owner", "unlink_project" if remove else "link_project", project_id=a, child_id=b, confirm=True)

    async def diamond(self):
        for parent, child in [(self.a, self.b), (self.a, self.c), (self.b, self.d), (self.c, self.d)]:
            await self.link(parent, child)

    async def test_diamond_and_direct_membership(self):
        a,b,c,d = self.a,self.b,self.c,self.d
        await self.call("owner", "assign_member", project_id=d, confirm=True,
                        body={"email": "dev@example.test", "role": "developer"})
        await self.diamond()
        hierarchy = await self.call("dev", "project_hierarchy", project_id=a)
        self.assertEqual([p["id"] for p in hierarchy["descendants"]], [b,c,d])
        rows = {p['id']: p for p in (await self.request("GET", "", "dev")).json()}
        self.assertEqual(rows[d]["parent_ids"], [b,c])
        self.assertFalse(rows[d]["direct_admin"])
        self.assertEqual(rows[d]["role"], "admin")
        sources = (await self.call("dev", "inherited_permissions", project_id=d))["items"]
        self.assertEqual([s["source_id"] for s in sources if s["id"] == self.ids["dev"]], [a])
        self.assertEqual((await self.request("PUT", f"/{d}/archive", "dev")).status_code, 403)
        self.assertEqual((await self.request("DELETE", f"/{b}/children/{d}", "dev")).status_code, 403)
        self.assertEqual((await self.request("POST", f"/{d}/members", "dev",
            json={"role":"admin", "email":"dev@example.test"})).status_code, 403)
        for parent, expected in [(b,"admin"), (c,"developer")]:
            await self.link(parent,d,True)
            self.assertEqual((await self.call("dev","project_capabilities",project_id=d))["role"],expected)
        self.assertEqual((await self.request("GET", f"/{d}/inherited-permissions","dev")).status_code,403)

    async def test_aggregate_uses_distinct_leaves_and_keeps_independent_data(self):
        await self.diamond()
        a,d = self.a,self.d
        async def create(pid, title, **body):
            return (await self.call("owner", "create_task", project_id=pid, body=dict(title=title, **body)))["id"]
        parent = await create(d, "Parent")
        done = await create(d, "Done", parent_id=parent)
        rejected = await create(d, "Rejected", parent_id=parent)
        await create(a, "Overdue", planned_start="2020-01-01", due_date="2020-01-02")
        for tid, action in [(done, "claim"), (done, "complete"), (rejected, "reject")]:
            await self.call("owner", "change_task", project_id=d, task_id=tid, body={"action": action})
        result = await self.call("dev","project_rollup",project_id=a)
        self.assertEqual(len(result["projects"]),4)
        self.assertEqual(result["totals"], dict(total=3,done=1,rejected=1,todo=1,doing=0,overdue=1,progress=50))
        self.assertEqual((await self.request("PUT",f"/{a}/archive")).status_code,204)
        self.assertEqual((await self.request("GET",f"/{d}", "dev")).status_code,404)
        self.assertEqual((await self.request("DELETE",f"/{a}/archive")).status_code,204)
        self.assertEqual((await self.request("GET",f"/{d}", "dev")).status_code,200)
        await self.request("PUT",f"/{a}/archive")
        self.assertEqual((await self.request("DELETE",f"/{a}?confirm_name=A")).status_code,204)
        self.assertEqual((await self.request("GET",f"/{d}", "dev")).status_code,404)
        self.assertEqual(len((await self.request("GET",f"/{d}?include_closed=true")).json()["tasks"]),3)
        self.assertEqual(len(await self.call("owner","parent_projects",project_id=d)),2)

    async def test_concurrent_inverse_links_and_confirm(self):
        a,b,c = self.a,self.b,self.c
        args = dict(project_id=a,child_id=b)
        self.assertIn("error", await self.rpc_packet("owner","link_project",args))
        self.assertEqual(await self.call("owner","child_projects",project_id=a),[])
        responses = await asyncio.gather(*(self.request("PUT",f"/{x}/children/{y}") for x,y in [(a,b),(b,a)]))
        self.assertEqual(sorted(r.status_code for r in responses),[204,409])
        if responses[0].status_code != 204:
            a,b = b,a
        await self.link(a,b)
        await self.link(b,c)
        for key in (a,c):
            self.assertEqual((await self.request("PUT",f"/{c}/children/{key}")).status_code,409)
        self.assertEqual(len(await self.call("owner","child_projects",project_id=a)),1)

    async def test_hidden_links_and_no_developer_inheritance(self):
        a,b = self.a,self.b
        await self.call("owner", "assign_member", project_id=a, confirm=True,
                        body={"email": "outsider@example.test", "role": "developer"})
        await self.link(a,b)
        self.assertEqual(await self.call("outsider","child_projects",project_id=a),[])
        self.assertEqual((await self.request("GET",f"/{b}/hierarchy","outsider")).status_code,404)
        self.assertEqual(len((await self.call("outsider","project_rollup",project_id=a))["projects"]),1)
        await self.call("owner","remove_member",project_id=a,member_id=self.ids['dev'],confirm=True)
        self.assertEqual((await self.request("GET",f"/{b}","dev")).status_code,404)

    async def test_assistant_approval_checks_both_projects_again(self):
        a, b = self.a, self.b
        proposal = {"name": "link_project", "method": "PUT", "path": f"/api/projects/{a}/children/{b}"}
        with app.connect() as db:
            entry = db.execute("""INSERT INTO agent_history(user_id,project_id,role,content,payload)
                VALUES(%s,%s,'assistant','Review',%s::jsonb) RETURNING id""", (self.ids["dev"], a,
                json.dumps({"proposals": [proposal], "access": {"projects": {str(a): 3}}}))).fetchone()["id"]
        headers = {"Cookie": "taskline_session=session-dev"}
        path = f"/api/agent/history/{entry}/apply"
        denied = await self.client.post(path, headers=headers, json={"index": 0})
        self.assertIn(denied.status_code, (403, 404), denied.text)
        self.assertEqual(await self.call("dev", "child_projects", project_id=a), [])
        await self.call("owner", "assign_member", project_id=b, confirm=True,
                        body={"email": "dev@example.test", "role": "admin"})
        # A failed proposal is spent. Only a fresh approval may use newly granted access.
        retry = await self.client.post(path, headers=headers, json={"index": 0})
        self.assertEqual(retry.status_code, 409)
        with app.connect() as db:
            fresh = db.execute("""INSERT INTO agent_history(user_id,project_id,role,content,payload)
                SELECT user_id,project_id,role,content,payload FROM agent_history WHERE id=%s RETURNING id""",
                (entry,)).fetchone()["id"]
        approved = await self.client.post(f"/api/agent/history/{fresh}/apply", headers=headers, json={"index": 0})
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual([item["id"] for item in await self.call("dev", "child_projects", project_id=a)], [b])
