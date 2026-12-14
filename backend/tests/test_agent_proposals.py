import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from backend.agent import Chat, run_chat
from backend.app import app


class ProposalRequestTest(unittest.IsolatedAsyncioTestCase):
    async def run_schedule(self, auto, args):
        calls = []
        def local(request):
            calls.append(request)
            if request.url.path.endswith('/capabilities'):
                return httpx.Response(200, json={'role': 'admin'})
            if request.method == 'GET':
                return httpx.Response(200, json={'planned_start': '2026-01-02', 'due_date': '2026-01-10'})
            return httpx.Response(200, json={'planned_start': request.content.decode()})
        def provider(request):
            if json.loads(request.content)['messages'][-1]['role'] == 'tool':
                return httpx.Response(200, json={'choices': [{'message': {'role': 'assistant', 'content': 'Reviewed'}}]})
            message = {'role': 'assistant', 'content': None, 'tool_calls': [
                {'id': '1', 'type': 'function', 'function': {'name': 'schedule_task', 'arguments': json.dumps(args)}}]}
            return httpx.Response(200, json={'choices': [{'message': message}]})
        client = httpx.AsyncClient
        def create_client(**kwargs):
            kwargs['transport'] = httpx.MockTransport(local if 'transport' in kwargs else provider)
            return client(**kwargs)
        with patch('backend.agent.httpx.AsyncClient', side_effect=create_client), patch.dict('os.environ', OPENAI_MODEL='test'):
            result = await run_chat(SimpleNamespace(headers={}, app=app), Chat(message='Reschedule', project_id=3, apply_changes=auto),
                                    {'id': 1, 'is_admin': True, 'can_create': True})
        return result, calls[1:]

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

    async def test_schedule_proposal_contains_current_base_and_old_new_values(self):
        result, calls = await self.run_schedule(False, {'project_id': 3, 'task_id': 4,
            'body': {'planned_start': '2026-01-03', 'due_date': '2026-01-11'}})
        proposal = result['proposals'][0]
        self.assertEqual(len(calls), 1)
        self.assertEqual(proposal['body']['has_base'], True)
        self.assertEqual(proposal['body']['base_planned_start'], '2026-01-02')
        self.assertEqual(proposal['schedule_values'], {
            'old': {'planned_start': '2026-01-02', 'due_date': '2026-01-10'},
            'new': {'planned_start': '2026-01-03', 'due_date': '2026-01-11'}})

    async def test_schedule_auto_apply_sends_snapshot_and_preserves_model_base(self):
        result, calls = await self.run_schedule(True, {'project_id': 3, 'task_id': 4,
            'body': {'planned_start': '2026-01-03', 'due_date': '2026-01-11', 'has_base': True,
                     'base_planned_start': '2026-01-01', 'base_due_date': '2026-01-09'}})
        self.assertEqual(json.loads(calls[1].content)['base_planned_start'], '2026-01-01')
        self.assertEqual(json.loads(calls[1].content)['base_due_date'], '2026-01-09')
        self.assertEqual(result['receipts'][0]['schedule_values']['old']['planned_start'], '2026-01-01')
