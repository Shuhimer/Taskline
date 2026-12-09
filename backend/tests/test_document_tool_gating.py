import os
import unittest
from unittest.mock import patch

from fastapi import FastAPI

from backend.agent import catalog
from backend.mcp_service import external_tools


class DocumentToolGatingTest(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()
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
        self.user = {'is_admin': False, 'can_create': False}

    def test_assistant_is_opt_in_and_read_only(self):
        default = catalog(self.app, self.user, 1, 'developer')
        self.assertNotIn('search_documents', default)
        self.assertNotIn('get_wiki', default)
        self.assertNotIn('read_project_wiki', default)
        self.assertNotIn('read_wiki_page', default)
        self.assertNotIn('list_published_wiki_pages', default)
        enabled = catalog(self.app, self.user, 1, 'developer', document_mode=True)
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
