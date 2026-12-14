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
            self.assertEqual(set(response.json()), {"id"})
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
        self.assertEqual(set(response.json()), {"id"})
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
