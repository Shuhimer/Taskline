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

    async def test_latest_large_grounded_answer_survives_followup(self):
        sources = [dict(project_id=1, document_id=3, revision=1, ordinal=i) for i in range(30)]
        result = await self.chat([], [], history=[dict(role='user', content='Summary'),
            dict(role='assistant', content='Grounded answer', sources=sources)])
        self.assertIn('Grounded answer', [m['content'] for m in self.prompts[0]])
        self.assertEqual(len(result['sources']), 30)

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

    async def test_first_read_anchors_highlight_then_allows_paging_the_same_revision(self):
        result = await self.chat([
            ('read_document_passages', {'document_id': 4, 'revision': 3, 'offset': 0}),
            ('read_document_passages', {'document_id': 4, 'offset': 125}),
        ], [httpx.Response(200, json={'document_id': 4, 'revision': 2,
                                      'passages': [{'ordinal': index, 'content': 'text'}]})
            for index in [120, 125]], screen={'document_id': 4, 'document_revision': 2, 'passage_ordinal': 120})
        self.assertEqual([(url.params['revision'], url.params['offset']) for url in self.requests],
                         [('2', '120'), ('2', '125')])
        self.assertEqual([row['ordinal'] for row in result['sources']], [120, 125])

    async def test_missing_selection_never_substitutes_current_revision(self):
        for revision in (None, 2):
            result = await self.chat([('read_document_passages', {'document_id': 4}), ('recent_documents', {})],
                                     [httpx.Response(404)], screen={'document_id': 4, 'document_revision': revision})
            self.assertEqual(len(self.requests), int(revision is not None))
            self.assertIn('unavailable', result['message'])
            self.assertEqual(len(self.prompts), 1)

    async def test_overview_uses_one_revalidated_source_across_followups(self):
        chunks = [dict(document_id=3, revision=1, ordinal=i) for i in range(25)]
        result = await self.chat([('read_project_wiki', {'page_id': 1})], [
            httpx.Response(200, json=dict(page_id=1, revision=4, content='Summary', sources=chunks))
        ])
        self.assertEqual(result['sources'], [dict(kind='wiki', project_id=1, page_id=1, revision=4)])
        await self.chat([], [], history=[dict(role='user', content='Overview?'),
                                        dict(role='assistant', content='Result', sources=result['sources'])])
        self.assertIn('Result', [m.get('content') for m in self.prompts[0]])

    async def test_unified_search_and_metadata_return_protected_sources(self):
        result = await self.chat([
            ('search_knowledge', {'q': 'budget'}),
            ('document_metadata', {'document_id': 4}),
            ('knowledge_relations', {'kind': 'document', 'id': 4}),
        ], [
            httpx.Response(200, json={'pages': [dict(id=5, revision=3)], 'overview': dict(page_id=1, revision=2),
                                      'passages': [dict(document_id=4, revision=2, ordinal=1)]}),
            httpx.Response(200, json={'document_id': 4, 'revision': 2, 'versions': [{'revision': 2}, {'revision': 1}]}),
            httpx.Response(200, json={'sources': [dict(kind='wiki_page', project_id=1, page_id=5, revision=3)]}),
        ])
        self.assertEqual([item.get('kind') for item in result['sources']],
                         ['wiki', 'wiki_page', None, 'document_metadata', 'document_metadata'])

    async def test_document_task_requires_approval_even_with_auto_apply(self):
        result = await self.chat([('create_task_from_document', {'document_id': 4, 'body': {
            'title': 'Review', 'source_revision': 2}})], [], apply_changes=True)
        self.assertFalse(self.requests)
        self.assertEqual([p['name'] for p in result['proposals']], ['create_task_from_document'])
