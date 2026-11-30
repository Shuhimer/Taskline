import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from backend.agent import Chat, run_chat
from backend.app import app


class ClarificationTest(unittest.IsolatedAsyncioTestCase):
    async def test_question_stops_execution_until_answer(self):
        calls = []

        def tool(name, args):
            return {"id": name, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}

        ask = tool("ask_user", {"question": "Which project?", "options": ["Alpha", "Beta"]})
        replies = [[ask, tool("create_project", {"body": {"name": "Alpha"}})], [ask]]

        def provider(request):
            body = json.loads(request.content)
            self.assertIn("ask_user", [t["function"]["name"] for t in body["tools"]])
            message = {"role": "assistant", "content": None, "tool_calls": replies.pop(0)}
            return httpx.Response(200, json={"choices": [{"message": message}]})

        def local(request):
            calls.append(request.url.path)
            return httpx.Response(200, json={})

        client = httpx.AsyncClient
        def create_client(**kwargs):
            handler = local if "transport" in kwargs else provider
            kwargs["transport"] = httpx.MockTransport(handler)
            return client(**kwargs)

        with patch("backend.agent.httpx.AsyncClient", side_effect=create_client), patch.dict("os.environ", OPENAI_MODEL="test"):
            reply = await run_chat(SimpleNamespace(headers={}, app=app), Chat(message="Organize projects", apply_changes=True),
                                   {"id": 1, "is_admin": True, "can_create": True})
        self.assertEqual(calls, [])
        self.assertEqual(reply["question"]["options"], ["Alpha", "Beta"])
        self.assertEqual(reply["receipts"], [])

    async def test_japanese_default_prompt_and_fallback(self):
        def provider(request):
            body = json.loads(request.content)
            self.assertIn('Respond in Japanese', body['messages'][0]['content'])
            return httpx.Response(200, json={'choices': [{'message': {'role': 'assistant', 'content': ''}}]})

        client = httpx.AsyncClient
        def create_client(**kwargs):
            kwargs['transport'] = httpx.MockTransport(provider)
            return client(**kwargs)

        with patch('backend.agent.httpx.AsyncClient', side_effect=create_client), patch.dict('os.environ', OPENAI_MODEL='test'):
            result = await run_chat(SimpleNamespace(headers={'accept-language': 'ja'}, app=app), Chat(message='Hello'),
                                    {'id': 1, 'is_admin': True, 'can_create': True})
        self.assertEqual(result['message'], 'リクエストを処理しました。')
