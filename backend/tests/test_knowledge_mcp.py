"""Real bearer-authenticated knowledge workflows across MCP, browser review and the indexing worker."""
import os
import tempfile
import unittest
from unittest.mock import patch

from backend import app, document_search
from backend.tests import test_mcp_postgres as fixtures


@unittest.skipUnless(os.getenv("TASKLINE_TEST_DATABASE_URL"), "requires PostgreSQL test database")
class KnowledgeMCPTest(unittest.IsolatedAsyncioTestCase):
    rpc_packet = fixtures.MCPPostgresTest.rpc_packet
    rpc = fixtures.MCPPostgresTest.rpc
    call = fixtures.MCPPostgresTest.call

    async def asyncSetUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, TASKLINE_DOCUMENT_STORAGE="filesystem",
                                    TASKLINE_DOCUMENT_DIR=directory, TASKLINE_DOCUMENTS_ENABLED="true",
                                    TASKLINE_DOCUMENT_MODEL_ENABLED="true", TASKLINE_WIKI_ENABLED="true",
                                    OPENAI_MODEL="fixture",
                                    TASKLINE_DOCUMENT_EMBEDDINGS_MODEL=""))
        await fixtures.MCPPostgresTest.asyncSetUp(self)
        self.addAsyncCleanup(fixtures.MCPPostgresTest.asyncTearDown, self)
        self.client.headers["Accept-Language"] = "ko-KR"
        project = await self.call("owner", "create_project", body={"name": "Knowledge", "public_intake": True})
        self.pid = project["id"]
        with app.connect() as db:
            db.execute("UPDATE service_settings SET document_mcp_enabled=true")
            db.execute("UPDATE projects SET document_mcp_enabled=true WHERE id=%s", (self.pid,))
        self.base = f"/api/projects/{self.pid}"
        await self.call("owner", "assign_member", project_id=self.pid, confirm=True,
                        body={"email": "dev@example.test", "role": "developer"})
        await self.call("owner", "set_project_features", project_id=self.pid, confirm=True,
                        body={"documents_enabled": True, "roster_enabled": False})

    async def write(self, name, actor="dev", **args):
        args["project_id"] = self.pid
        denied = await self.rpc_packet(actor, name, args)
        self.assertEqual(denied["error"]["code"], -32602, denied)
        return await self.call(actor, name, confirm=True, **args)

    async def test_private_draft_metadata_and_revision_conflict(self):
        draft = await self.write("create_wiki_draft", actor="owner", body={"title": "Private", "body": "Unpublished"})
        args = {"project_id": self.pid, "page_id": draft["id"]}
        tool = "wiki_draft_metadata"
        self.assertEqual((await self.call("dev", tool, **args))["items"], [])
        denied, _ = await self.rpc("outsider", tool, args)
        self.assertTrue(denied)
        row, = (await self.call("owner", tool, **args))["items"]
        self.assertEqual(set(row), {"id", "edit_version", "draft_edited_at"})
        update = {"title": "New", "body": "Revised", "expected_version": row["edit_version"]}
        await self.write("update_wiki_draft", actor="owner", page_id=draft["id"], body=update)
        failed, stale = await self.rpc("owner", "update_wiki_draft", dict(args, body=update, confirm=True))
        self.assertTrue(failed)
        self.assertEqual(stale["status"], 409)
        self.assertEqual((await self.call("owner", tool, **args))["items"][0]["edit_version"], row["edit_version"] + 1)
        with app.connect() as db:
            db.execute("UPDATE projects SET document_mcp_enabled=false WHERE id=%s", (self.pid,))
        self.assertEqual((await self.rpc_packet("owner", tool, args))["error"]["code"], -32602)

    async def test_agent_status_reports_project_specific_tools(self):
        url = f"/api/agent/status?project_id={self.pid}"
        headers = {"Cookie": "taskline_session=session-dev"}
        with app.connect() as db:
            db.execute("UPDATE projects SET document_ai_enabled=true WHERE id=%s", (self.pid,))
        status = (await self.client.get(url, headers=headers)).json()
        self.assertTrue(status["document_access"])
        self.assertEqual(len(status["tools"]), status["tool_count"])
        self.assertIn("wiki_draft_metadata", status["tools"])
        self.assertNotIn("monthly_roster", status["tools"])
        with app.connect() as db:
            db.execute("UPDATE projects SET document_ai_enabled=false WHERE id=%s", (self.pid,))
        status = (await self.client.get(url, headers=headers)).json()
        self.assertFalse(status["document_access"])
        self.assertNotIn("wiki_draft_metadata", status["tools"])

    async def test_mcp_created_document_to_indexed_revision_and_comparison(self):
        doc = await self.write("create_markdown_document", body={"title": "일정", "body": "배포 예정"})
        target = {"project_id": self.pid, "document_id": doc["id"]}
        pending = await self.call("dev", "list_project_documents", project_id=self.pid, status="pending")
        self.assertEqual([d["document_id"] for d in pending["items"]], [doc["id"]])
        metadata = await self.call("dev", "document_metadata", **target)
        self.assertEqual((metadata["status"], metadata["version_id"]), ("pending", doc["current_version_id"]))
        self.assertTrue(document_search.process_one())
        with app.connect() as db:
            language = db.execute("SELECT overview_language FROM project_wiki_jobs WHERE project_id=%s",
                                  (self.pid,)).fetchone()["overview_language"]
        self.assertEqual(language, "ko")
        result = await self.call("dev", "search_knowledge", project_id=self.pid, q="배포")
        self.assertFalse(result["errors"])
        self.assertEqual(result["passages"][0]["document_id"], doc["id"])
        version = await self.write("create_document_version_markdown", document_id=doc["id"],
                                   body={"body": "배포 완료", "expected_current_version": metadata["version_id"]})
        self.assertEqual(version["revision"], 2)
        self.assertTrue(document_search.process_one())
        indexed = await self.call("dev", "document_metadata", **target)
        self.assertEqual([v["revision"] for v in indexed["versions"]], [2, 1])
        old = await self.call("dev", "read_document_passages", **target, revision=1)
        self.assertIn("예정", old["passages"][0]["content"])
        diff = await self.call("dev", "compare_document_versions", **target, from_revision=1, to_revision=2)
        self.assertIn("예정", diff["changes"][0]["before"])
        self.assertIn("완료", diff["changes"][0]["after"])
        self.assertEqual({s["revision"] for s in diff["sources"]}, {1, 2})
        await self.write("regenerate_wiki", actor="owner")
        status = await self.call("owner", "overview_status", project_id=self.pid)
        self.assertEqual(status["status"], "queued")
        error, response = await self.rpc("dev", "overview_status", {"project_id": self.pid})
        self.assertTrue(error)
        self.assertEqual(response["status"], 403)

    async def test_mcp_linked_task_and_wiki_require_review_and_respect_visibility(self):
        doc = await self.write("create_markdown_document", body={"title": "Plan", "body": "Timeline"})
        did = doc["id"]
        target = {"project_id": self.pid, "document_id": did}
        task = await self.write("create_task_from_document", document_id=did,
                                body={"title": "Review timeline", "source_revision": 1})
        draft = await self.write("create_wiki_draft", body={
            "title": "Plan", "body": "Draft", "source_document_id": did, "source_revision": 1})
        page = await self.write("update_wiki_draft", page_id=draft["id"], body={
            "title": "Plan", "body": f"Updated plan [[document:{did}]]", "expected_version": draft["edit_version"]})
        impact = await self.call("dev", "document_impact", **target)
        self.assertEqual([t["id"] for t in impact["tasks"]], [task["id"]])
        self.assertEqual(impact["pages"], [])
        # Publication remains a manual decision made by an authorized editor.
        publish = await self.client.post(f"{self.base}/wiki/pages/{page['id']}/publish",
                                         headers={"Cookie": "taskline_session=session-dev"},
                                         json={"visibility": "members", "expected_version": page["edit_version"]})
        self.assertEqual(publish.status_code, 204, publish.text)
        impact = await self.call("owner", "document_impact", **target)
        self.assertEqual([p["id"] for p in impact["pages"]], [page["id"]])
        graph = await self.call("dev", "knowledge_relations", project_id=self.pid, kind="document", id=did)
        self.assertEqual({(node["kind"], node["direction"]) for node in graph["items"]},
                         {("task", "linked"), ("wiki", "incoming")})
        reverse = await self.call("dev", "knowledge_relations", project_id=self.pid, kind="wiki", id=page["id"])
        self.assertEqual([item["id"] for item in reverse["items"]], [did])
        with app.connect() as db:
            db.execute("UPDATE project_documents SET access_level='everyone' WHERE id=%s", (did,))
        public = await self.call("outsider", "document_metadata", **target)
        self.assertEqual(public["task_ids"], [])
        guest_impact = await self.call("outsider", "document_impact", **target)
        self.assertEqual((guest_impact["task_count"], guest_impact["page_count"]), (0, 0))
        guest_links = await self.call("outsider", "list_task_documents", project_id=self.pid, task_id=task["id"])
        self.assertEqual(guest_links["items"], [])

    async def test_links_retry_and_scoped_tokens(self):
        doc = await self.write("create_markdown_document", body={"title": "Release", "body": "Notes"})
        target = {"project_id": self.pid, "document_id": doc["id"]}
        task = await self.call("dev", "create_task", project_id=self.pid, body={"title": "Review"})
        args = {"task_id": task["id"], "document_id": doc["id"]}
        await self.write("link_document_task", **args)
        linked = await self.call("dev", "list_task_documents", project_id=self.pid, task_id=task["id"])
        self.assertEqual([d["document_id"] for d in linked["items"]], [doc["id"]])
        await self.write("unlink_document_task", **args)
        self.assertEqual((await self.call("dev", "document_metadata", **target))["task_ids"], [])
        with app.connect() as db:
            db.execute("UPDATE document_jobs SET status='failed',error='extraction_limit' WHERE version_id=%s",
                       (doc["current_version_id"],))
        retry = await self.write("retry_document_index", document_id=doc["id"], version_id=doc["current_version_id"])
        self.assertEqual(retry["status"], "pending")
        self.assertTrue(document_search.process_one())
        token = await self.client.post("/api/auth/token", headers={"Cookie": "taskline_session=session-dev"},
                                       json={"scope": "read", "allowed_tools": ["document_metadata"]})
        self.assertEqual(token.status_code, 201, token.text)
        self.tokens["dev"] = token.json()["token"]
        self.assertEqual((await self.call("dev", "document_metadata", **target))["status"], "ready")
        for name, arguments in (("read_document_passages", target),
                                ("link_document_task", dict(target, task_id=task["id"], confirm=True))):
            packet = await self.rpc_packet("dev", name, arguments)
            self.assertEqual(packet["error"]["code"], -32602)
        with app.connect() as db:
            db.execute("UPDATE service_settings SET document_mcp_enabled=false")
        packet = await self.rpc_packet("owner", "document_metadata", target)
        self.assertEqual(packet["error"]["code"], -32602)
