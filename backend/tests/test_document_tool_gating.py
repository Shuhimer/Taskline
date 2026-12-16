import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi import FastAPI

from backend.agent import Chat, catalog, run_chat
from backend.mcp_service import external_tools


class DocumentToolGatingTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.app = FastAPI()
        @self.app.get('/api/projects/{project_id}/ai-settings')
        def read_ai_settings(project_id: int): return {}
        @self.app.put('/api/projects/{project_id}/ai-settings')
        def save_ai_settings(project_id: int): return {}
        @self.app.get('/api/projects/{project_id}/documents/recent')
        def recent_documents(project_id: int): return {}
        @self.app.get('/api/projects/{project_id}/documents/search')
        def search_documents(project_id: int, q: str): return {}
        @self.app.get('/api/projects/{project_id}/documents/{document_id}/passages')
        def document_passages(project_id: int, document_id: int): return {}
        @self.app.get('/api/projects/{project_id}/documents/{document_id}/download')
        def download_document(project_id: int, document_id: int): return {}
        @self.app.post('/api/projects/{project_id}/documents')
        def upload_document(project_id: int): return {}
        @self.app.get('/api/projects/{project_id}/wiki')
        def get_wiki(project_id: int): return {}
        @self.app.get('/api/projects/{project_id}/wiki/published/{page_id}')
        def read_project_wiki(project_id: int, page_id: int): return {}
        @self.app.get('/api/projects/{project_id}/wiki/published-pages')
        def list_published_wiki_pages(project_id: int): return {}
        @self.app.get('/api/projects/{project_id}/wiki/pages/{page_id}/published')
        def read_wiki_page(project_id: int, page_id: int): return {}
        @self.app.get('/api/projects/{project_id}/wiki/pages/{page_id}')
        def get_wiki_page(project_id: int, page_id: int): return {}
        @self.app.post('/api/projects/{project_id}/wiki/publish')
        def publish_wiki(project_id: int): return {}
        self.user = {'id': 1, 'is_admin': False, 'can_create': False}

    def test_assistant_is_opt_in_and_read_only(self):
        default = catalog(self.app, self.user, 1, 'developer')
        self.assertNotIn('recent_documents', default)
        self.assertNotIn('search_documents', default)
        self.assertNotIn('get_wiki', default)
        self.assertNotIn('read_project_wiki', default)
        self.assertNotIn('read_wiki_page', default)
        self.assertNotIn('list_published_wiki_pages', default)
        enabled = catalog(self.app, self.user, 1, 'developer', document_mode=True)
        self.assertIn('recent_documents', enabled)
        self.assertIn('search_documents', enabled)
        self.assertIn('document_passages', enabled)
        self.assertIn('read_project_wiki', enabled)
        self.assertIn('read_wiki_page', enabled)
        self.assertIn('list_published_wiki_pages', enabled)
        self.assertNotIn('get_wiki_page', enabled)
        guest = catalog(self.app, self.user, 1, 'requester', document_mode=True)
        self.assertIn('read_wiki_page', guest)
        self.assertNotIn('read_project_wiki', guest)
        self.assertNotIn('get_wiki_page', guest)
        self.assertNotIn('get_wiki', enabled)
        self.assertNotIn('publish_wiki', enabled)
        self.assertNotIn('download_document', enabled)
        self.assertNotIn('upload_document', enabled)

    def test_ai_settings_are_never_assistant_tools(self):
        for project, role in ((1, "admin"), (None, None)):
            tools = catalog(self.app, dict(self.user, is_admin=True), project, role, document_mode=True)
            self.assertNotIn("read_ai_settings", tools)
            self.assertNotIn("save_ai_settings", tools)

    async def test_recent_uploads_follow_project_setting_and_revalidate_sources(self):
        source = {"document_id": 12, "revision": 2, "ordinal": 0}
        client = httpx.AsyncClient

        def local(request):
            if request.url.path.endswith("/capabilities"):
                return httpx.Response(200, json={"role": "developer", "project": {"view_documents": True},
                                                 "document_ai_enabled": enabled})
            self.assertEqual(request.url.path, "/api/projects/1/documents/recent")
            return httpx.Response(200, json={"results": [dict(source, content="opening passage")]})

        def provider(request):
            prompts.append(json.loads(request.content))
            message = {"role": "assistant", "content": "Done"}
            if enabled and len(prompts) == 1:
                message["tool_calls"] = [{"id": "one", "type": "function", "function": {
                    "name": "recent_documents", "arguments": json.dumps({"project_id": 1})}}]
            return httpx.Response(200, json={"choices": [{"message": message}]})

        def create_client(**kwargs):
            kwargs["transport"] = httpx.MockTransport(local if "transport" in kwargs else provider)
            return client(**kwargs)

        for enabled, still_allowed in ((False, False), (True, True), (True, False)):
            prompts = []
            with patch.dict(os.environ, OPENAI_MODEL="test", TASKLINE_DOCUMENT_MODEL_ENABLED=str(not enabled)), \
                    patch("backend.agent.httpx.AsyncClient", side_effect=create_client), \
                    patch("backend.app.connect"), patch("backend.agent.document_ai_enabled", return_value=still_allowed), \
                    patch("backend.agent.valid_sources", side_effect=lambda db, uid, pid, sources: sources):
                result = await run_chat(SimpleNamespace(headers={}, app=self.app),
                                        Chat(message="What was uploaded?", project_id=1), self.user)
            self.assertEqual("recent_documents" in {t["function"]["name"] for t in prompts[0]["tools"]}, enabled)
            system = prompts[0]["messages"][0]["content"]
            self.assertIn("page_id=project_id" if enabled else "tools are unavailable", system)
            if still_allowed:
                self.assertIn("opening passage", prompts[1]["messages"][-1]["content"])
                self.assertEqual(result["sources"], [dict(source, project_id=1)])
            else:
                self.assertEqual(len(prompts), 1)
                self.assertNotIn("sources", result)

    def test_mcp_has_separate_opt_in(self):
        with patch.dict(os.environ, {'TASKLINE_DOCUMENT_MODEL_ENABLED': 'true'}, clear=True):
            self.assertNotIn('search_documents', external_tools(self.app, self.user, catalog))
        with patch.dict(os.environ, {'TASKLINE_DOCUMENT_MCP_ENABLED': 'true'}, clear=True):
            tools = external_tools(self.app, self.user, catalog)
            self.assertIn('search_documents', tools)
            self.assertIn('document_passages', tools)
            self.assertIn('read_project_wiki', tools)
            self.assertIn('read_wiki_page', tools)
            self.assertIn('list_published_wiki_pages', tools)
            self.assertNotIn('get_wiki_page', tools)
            self.assertNotIn('get_wiki', tools)
            self.assertNotIn('publish_wiki', tools)
            self.assertNotIn('download_document', tools)
            self.assertNotIn('upload_document', tools)

    def test_real_knowledge_tools_require_consent_confirmation_and_editor_permissions(self):
        from backend.app import app
        from backend.tool_calls import KNOWLEDGE_WRITES

        reads = {'document_metadata', 'list_task_documents', 'list_project_documents', 'search_knowledge',
                 'knowledge_relations', 'compare_document_versions', 'document_impact', 'overview_status'}
        tools = reads | KNOWLEDGE_WRITES
        self.assertFalse(tools.intersection(catalog(app, self.user, 1, 'admin')))
        manager = catalog(app, self.user, 1, 'admin', document_mode=True)
        self.assertTrue(tools.issubset(manager))
        self.assertFalse({'get_wiki', 'publish_wiki', 'reset_wiki', 'update_document', 'download_document'} & manager.keys())
        for role in ('requester', 'viewer'):
            limited = catalog(app, self.user, 1, role, document_mode=True)
            self.assertFalse(KNOWLEDGE_WRITES.intersection(limited))
            self.assertNotIn('overview_status', limited)
        with patch.dict(os.environ, TASKLINE_DOCUMENT_MCP_ENABLED='true'):
            mcp = external_tools(app, self.user, catalog)
            self.assertTrue(tools.issubset(mcp))
            for name in KNOWLEDGE_WRITES:
                self.assertIn('confirm', mcp[name][0]['function']['parameters']['required'])
            readonly = external_tools(app, dict(self.user, token_scope='read'), catalog)
            self.assertFalse(KNOWLEDGE_WRITES.intersection(readonly))
            restricted = external_tools(app, dict(self.user, token_tools=['search_knowledge']), catalog)
            self.assertEqual(set(restricted), {'search_knowledge'})
