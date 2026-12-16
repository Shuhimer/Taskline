import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from backend import app
from backend.agent import Chat, run_chat


class AgentEvidenceTest(unittest.IsolatedAsyncioTestCase):
    async def chat(self, calls, responses, **context):
        self.prompts, self.requests = [], []
        client = httpx.AsyncClient

        def local(request):
            if request.url.path.endswith('/capabilities'):
                return httpx.Response(200, json={'role': 'developer', 'project': {'view_documents': True},
                                                 'document_ai_enabled': True})
            self.requests.append(request.url)
            return responses[len(self.requests) - 1]

        def provider(request):
            self.prompts.append(json.loads(request.content)['messages'])
            message = {'role': 'assistant', 'content': 'Done'}
            if len(self.prompts) <= len(calls):
                name, args = calls[len(self.prompts) - 1]
                message['tool_calls'] = [{'id': str(len(self.prompts)), 'type': 'function', 'function': {
                    'name': name, 'arguments': json.dumps({'project_id': 1, **args})}}]
            return httpx.Response(200, json={'choices': [{'message': message}]})

        def create_client(**kwargs):
            kwargs['transport'] = httpx.MockTransport(local if 'transport' in kwargs else provider)
            return client(**kwargs)

        with patch.dict(os.environ, OPENAI_MODEL='test'), patch('backend.app.connect'), \
                patch('backend.agent.httpx.AsyncClient', side_effect=create_client), \
                patch('backend.agent.document_ai_enabled', return_value=True), \
                patch('backend.agent.valid_sources', side_effect=lambda db, uid, pid, sources: sources):
            return await run_chat(SimpleNamespace(headers={}, app=app.app),
                                  Chat(message='Summarize', project_id=1, **context),
                                  {'id': 1, 'is_admin': False, 'can_create': False})

    async def test_full_history_leaves_room_for_wiki_and_passages(self):
        sources = [dict(project_id=1, document_id=3, revision=1, ordinal=i) for i in range(30)]
        history = [dict(role='user', content='old question'),
                   dict(role='assistant', content='old answer', sources=sources),
                   dict(role='user', content='recent question'),
                   dict(role='assistant', content='recent answer', sources=sources[:15])]
        pages = [dict(id=i, revision=1) for i in range(25, 0, -1)]
        result = await self.chat([
            ('list_published_wiki_pages', {}), ('read_wiki_page', {'page_id': 25}),
            ('read_document_passages', {'document_id': 4})], [
            httpx.Response(200, json=dict(items=pages, next=None)),
            httpx.Response(200, json=dict(page_id=25, revision=1, content='wiki text')),
            httpx.Response(200, json=dict(document_id=4, revision=1,
                                          passages=[dict(ordinal=i, content='new text') for i in range(5)]))
        ], history=history)
        self.assertEqual([m['content'] for m in self.prompts[0][1:-1]], ['recent question', 'recent answer'])
        self.assertEqual(json.loads(self.prompts[1][-1]['content']), dict(items=pages[:10], next=16))
        self.assertIn('wiki text', self.prompts[2][-1]['content'])
        self.assertIn('new text', self.prompts[3][-1]['content'])
        self.assertEqual(len(result['sources']), 30)
        self.assertEqual(result['sources'][-1]['document_id'], 4)

    async def test_rejected_evidence_reports_failure(self):
        result = await self.chat([('recent_documents', {})] * 2, [
            httpx.Response(200, json={'results': [{'content': 'invalid preview'}]}),
            httpx.Response(200, json={'results': [dict(document_id=4, revision=1, ordinal=1, content='x' * 50000)]})
        ])
        self.assertEqual([tool['status'] for tool in result['tools']], [422, 413])
        self.assertNotIn('sources', result)
        self.assertIn('error', json.loads(self.prompts[1][-1]['content']))
        self.assertTrue(json.loads(self.prompts[2][-1]['content'])['result_too_large'])

    async def test_selected_pending_revision_cannot_fall_back_to_other_upload(self):
        result = await self.chat([('read_document_passages', {'document_id': 4}), ('recent_documents', {})],
                                 [httpx.Response(409)], screen=dict(document_id=4, document_revision=2))
        self.assertEqual(self.requests[0].params['revision'], '2')
        self.assertEqual(len(self.prompts), 1)
        self.assertIn('not ready', result['message'])
        self.assertNotIn('sources', result)
