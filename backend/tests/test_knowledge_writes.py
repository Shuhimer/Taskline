import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend import app, document_storage
from backend.knowledge_writes import MarkdownDocument, WikiDraft
from backend.tests import test_agent_history as fixtures


class KnowledgeInputTest(unittest.TestCase):
    def test_rejects_oversized_and_blank_items_and_extra_audience_fields(self):
        for model in (MarkdownDocument, WikiDraft):
            for payload in (
                {"title": "Title", "body": " "},
                {"title": "Title", "body": "x" * 30001},
                {"title": "Title", "body": "Draft", "visibility": "everyone"},
                {"title": "Title", "body": "Draft", "access_level": "everyone"},
            ):
                with self.subTest(model=model, payload_keys=payload.keys()), self.assertRaises(ValidationError):
                    model(**payload)


@unittest.skipUnless(os.getenv("TASKLINE_TEST_DATABASE_URL"), "requires PostgreSQL test database")
class KnowledgeWritesPostgresTest(unittest.TestCase):
    def setUp(self):
        fixtures.HistoryPostgresTest.setUp(self)
        self.addCleanup(fixtures.HistoryPostgresTest.tearDown, self)
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {
            "TASKLINE_DOCUMENTS_ENABLED": "true", "TASKLINE_DOCUMENT_MODEL_ENABLED": "true",
            "TASKLINE_DOCUMENT_MCP_ENABLED": "false",
            "TASKLINE_DOCUMENT_STORAGE": "filesystem", "TASKLINE_DOCUMENT_DIR": directory,
        }))
        self.client = TestClient(app.app)
        self.addCleanup(self.client.close)
        self.base = f"/api/projects/{self.project}"
        self.body = {"title": "Release plan", "body": "# Release plan\n\nReview this plan."}
        with app.connect() as db:
            db.execute("UPDATE projects SET documents_enabled=true,public_intake=true WHERE id=%s", (self.project,))
            for label, user_id in zip(("admin", "developer"), self.ids):
                db.execute("INSERT INTO sessions(token_hash,user_id) VALUES(%s,%s)",
                           (app.token_digest("knowledge-" + label), user_id))

    def create(self, path, role="developer"):
        self.client.cookies.set(app.COOKIE, "knowledge-" + role)
        return self.client.post(self.base + path, json=self.body)

    def test_markdown_uses_existing_upload_storage_and_role_specific_audience(self):
        for role in ("developer", "admin"):
            response = self.create("/documents/markdown", role)
            self.assertEqual(response.status_code, 201, response.text)
            self.assertEqual(response.json()["access_level"], role)
            self.assertEqual(response.json()["processing_status"], "pending")
            self.assertEqual(response.json()["revision"], 1)
            self.assertEqual(response.json()["task_ids"], [])
            self.assertNotIn("storage_key", response.json())
            with app.connect() as db:
                row = db.execute("""SELECT d.title,d.access_level,v.filename,v.storage_key,j.status
                    FROM project_documents d JOIN document_versions v ON v.id=d.current_version_id
                    JOIN document_jobs j ON j.version_id=v.id WHERE d.id=%s""", (response.json()["id"],)).fetchone()
            self.assertEqual((row["title"], row["access_level"], row["filename"], row["status"]),
                             (self.body["title"], role, "document.md", "pending"))
            self.assertEqual(document_storage.get(row["storage_key"]).decode("utf-8"), self.body["body"])

    def test_wiki_creates_only_a_draft(self):
        response = self.create("/wiki/drafts")
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["status"], "draft")
        self.assertEqual(response.json()["edit_version"], 1)
        with app.connect() as db:
            row = db.execute("SELECT author_id,draft_title,draft_body,published_revision FROM wiki_pages WHERE id=%s",
                             (response.json()["id"],)).fetchone()
        self.assertEqual((row["author_id"], row["draft_title"], row["draft_body"], row["published_revision"]),
                         (self.ids[1], self.body["title"], self.body["body"], 0))

    def test_wrappers_reject_read_only_roles_and_disabled_flags(self):
        paths = ("/documents/markdown", "/wiki/drafts")
        for role in ("viewer", "requester"):
            with app.connect() as db:
                db.execute("UPDATE project_members SET role=%s WHERE project_id=%s AND user_id=%s",
                           (role, self.project, self.ids[1]))
            for path in paths:
                self.assertIn(self.create(path).status_code, (403, 404))
        for flag in ("TASKLINE_DOCUMENTS_ENABLED", "TASKLINE_DOCUMENT_MODEL_ENABLED"):
            with patch.dict(os.environ, {flag: "false"}):
                for path in paths:
                    self.assertEqual(self.create(path, "admin").status_code, 404)
        with app.connect() as db:
            db.execute("UPDATE projects SET documents_enabled=false WHERE id=%s", (self.project,))
        for path in paths:
            self.assertEqual(self.create(path, "admin").status_code, 404)

    def test_markdown_versions_preserve_language_and_reject_stale_or_public_writes(self):
        self.client.headers["Accept-Language"] = "ko-KR,en;q=0.6"
        doc = self.create("/documents/markdown").json()
        path = f"{self.base}/documents/{doc['id']}/markdown-versions"
        data = {"body": "Updated", "expected_current_version": doc["current_version_id"]}
        response = self.client.post(path, json=data, headers={"Accept-Language": "ja-JP"})
        self.assertEqual(response.status_code, 201, response.text)
        version = response.json()
        self.assertEqual((version["id"], version["revision"]), (doc["id"], 2))
        self.assertEqual(self.client.post(path, json=data).status_code, 409)
        with app.connect() as db:
            jobs = db.execute("""SELECT overview_language FROM document_jobs j
                JOIN document_versions v ON j.version_id=v.id WHERE v.document_id=%s ORDER BY revision""",
                (doc["id"],)).fetchall()
            self.assertEqual([job["overview_language"] for job in jobs], ["ko", "ja"])
            db.execute("UPDATE project_documents SET access_level='everyone' WHERE id=%s", (doc["id"],))
        data["expected_current_version"] = version["current_version_id"]
        self.assertEqual(self.client.post(path, json=data).status_code, 403)
        self.client.cookies.set(app.COOKIE, "knowledge-admin")
        self.assertEqual(self.client.post(path, json=data).status_code, 201)

    def test_linked_task_requires_current_source_and_commits_atomically(self):
        doc = self.create("/documents/markdown").json()
        path = f"{self.base}/documents/{doc['id']}/task-drafts"
        data = {"title": "Review", "description": "Check plan", "source_revision": 1}
        self.assertEqual(self.client.post(path, json=dict(data, source_revision=2)).status_code, 409)
        self.assertEqual(self.client.post(path, json=dict(data, tag_ids=[9876])).status_code, 422)
        with patch.dict(os.environ, TASKLINE_DOCUMENT_MODEL_ENABLED="false"):
            response = self.client.post(path, json=data)
        self.assertEqual(response.status_code, 201, response.text)
        with app.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM tasks").fetchone()["n"], 1)
            task = db.execute("""SELECT t.id, t.description, t.created_by FROM tasks t
                JOIN document_task_links l ON l.task_id=t.id WHERE l.document_id=%s""", (doc["id"],)).fetchone()
        self.assertEqual(task["id"], response.json()["id"])
        self.assertEqual(task["created_by"], self.ids[1])
        self.assertEqual(task["description"], f"Check plan\n\n[[document:{doc['id']}]] (v1)")

    def test_restricted_source_cannot_be_used_without_current_permission_and_consent(self):
        doc = self.create("/documents/markdown", "admin").json()
        path = f"{self.base}/documents/{doc['id']}/task-drafts"
        payload = {"title": "Review", "source_revision": 1}
        self.assertEqual(self.client.post(path, json=payload).status_code, 409)
        payload["allow_member_visibility"] = True
        self.assertEqual(self.client.post(path, json=payload).status_code, 201)
        self.client.cookies.set(app.COOKIE, "knowledge-developer")
        self.assertEqual(self.client.post(path, json=payload).status_code, 404)
        linked = dict(self.body, source_document_id=doc["id"], source_revision=1)
        self.assertEqual(self.client.post(self.base + "/wiki/drafts", json=linked).status_code, 404)

    def test_wiki_source_and_optimistic_draft_edits(self):
        doc = self.create("/documents/markdown").json()
        path = self.base + "/wiki/drafts"
        data = dict(self.body, source_document_id=doc["id"])
        self.assertEqual(self.client.post(path, json=data).status_code, 422)
        self.assertEqual(self.client.post(path, json=dict(data, source_revision=2)).status_code, 409)
        with patch.dict(os.environ, TASKLINE_DOCUMENT_MODEL_ENABLED="false"):
            draft = self.client.post(path, json=dict(data, source_revision=1))
        self.assertEqual(draft.status_code, 201, draft.text)
        page = draft.json()
        edit_path = f"{path}/{page['id']}"
        read_path = f"{self.base}/wiki/pages/{page['id']}"
        details = self.client.get(read_path).json()
        self.assertTrue(details["draft"]["body"].endswith(f"[[document:{doc['id']}]] (v1)"))
        update = {"expected_version": page["edit_version"], "title": "New title", "body": "Edited"}
        response = self.client.patch(edit_path, json=update)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["edit_version"], page["edit_version"] + 1)
        self.assertEqual(self.client.patch(edit_path, json=update).status_code, 409)
        result = self.client.get(read_path).json()
        self.assertIsNone(result["published"])
        self.assertEqual(result["draft"]["body"], "Edited")
        admin_draft = self.create("/wiki/drafts", "admin").json()
        self.client.cookies.set(app.COOKIE, "knowledge-developer")
        self.assertEqual(self.client.patch(f"{path}/{admin_draft['id']}", json=update).status_code, 403)
