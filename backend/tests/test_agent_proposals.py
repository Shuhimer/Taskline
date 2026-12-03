import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from backend.agent import Chat, run_chat
from backend.app import app


class ProposalRequestTest(unittest.IsolatedAsyncioTestCase):
    async def run_actions(self, auto):
        calls, provider_calls = [], []
        def local(request):
            calls.append(request)
            if request.method == 'GET':
                return httpx.Response(200, json={'role': 'admin'})
            return httpx.Response(204)
        def provider(request):
            provider_calls.append(request)
            if len(provider_calls) == 1:
                operations = [
                    ('reset_roster_month', {'project_id': 3, 'member_id': 7, 'month': '2026-01-01'}),
                    ('reset_roster_month', {'project_id': 3, 'member_id': 7, 'month': '2026-02-01'}),
                    ('reset_roster_month', {'project_id': 3, 'member_id': 7, 'month': '2026-01-01'}),
                    ('replace_attachment', {'project_id': 3, 'task_id': 4, 'attachment_id': 5}),
                ]
                message = {'role': 'assistant', 'content': None, 'tool_calls': [
                    {'id': str(i), 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args)}}
                    for i, (name, args) in enumerate(operations)]}
            else:
                message = {'role': 'assistant', 'content': 'Done'}
            return httpx.Response(200, json={'choices': [{'message': message}]})
        client = httpx.AsyncClient
        def create_client(**kwargs):
            kwargs['transport'] = httpx.MockTransport(local if 'transport' in kwargs else provider)
            return client(**kwargs)
        with patch('backend.agent.httpx.AsyncClient', side_effect=create_client), patch.dict('os.environ', OPENAI_MODEL='test'):
            result = await run_chat(SimpleNamespace(headers={}, app=app), Chat(message='Update', project_id=3, apply_changes=auto),
                                    {'id': 1, 'is_admin': True, 'can_create': True})
        return result, calls

    async def test_review_keeps_distinct_query_parameters(self):
        result, calls = await self.run_actions(False)
        self.assertEqual(len(calls), 1)
        self.assertEqual([p['query'] for p in result['proposals']], [
            {'month': '2026-01-01'}, {'month': '2026-02-01'}, {}])
        self.assertEqual(result['proposals'][2]['name'], 'replace_attachment')

    async def test_auto_applies_distinct_months_once_each(self):
        result, calls = await self.run_actions(True)
        self.assertEqual([r.url.params['month'] for r in calls[1:]], ['2026-01-01', '2026-02-01'])
        self.assertEqual(len(result['receipts']), 2)
        self.assertEqual([p['name'] for p in result['proposals']], ['replace_attachment'])
