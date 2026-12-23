import unittest
from unittest.mock import MagicMock, patch

import httpx

from backend.app import app
from backend.locale_messages import language, translate


class LocaleTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_authentication_and_validation_errors(self):
        for header, expected in (({}, "Please sign in."), ({"Accept-Language": "ko-KR, en;q=0.8"}, "로그인이 필요합니다."), ({"Accept-Language": "ja-JP"}, "ログインしてください。")):
            response = await self.client.get('/api/auth/me', headers=header)
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.json()['detail'], expected)
        for header, expected in (({}, 'Field required'), ({'Accept-Language': 'ko'}, '입력값을 확인하세요.'), ({'Accept-Language': 'ja'}, '入力内容を確認してください。')):
            response = await self.client.post('/api/auth/login', json={}, headers=header)
            self.assertEqual(response.status_code, 422)
            self.assertEqual(response.json()['detail'][0]['msg'], expected)

    async def test_custom_validation_message(self):
        payload = {'title': 'Task', 'planned_start': '2026-02-01', 'due_date': '2026-01-01'}
        db = MagicMock()
        db.__enter__.return_value = db
        db.execute.return_value.fetchone.return_value = {'id': 1, 'is_admin': True}
        for lang, expected in (('ko', '마감일은 계획 시작일 이후여야 합니다.'), ('ja', '期限日は開始予定日以降にしてください。')):
            with patch('backend.app.connect', return_value=db):
                response = await self.client.post('/api/projects/1/tasks', json=payload, headers={'Authorization': 'Bearer token', 'Accept-Language': lang})
            self.assertEqual(response.status_code, 422)
            self.assertEqual(response.json()['detail'][0]['msg'], expected)

    async def test_mcp_errors_follow_language(self):
        db = MagicMock()
        db.__enter__.return_value = db
        db.execute.return_value.fetchone.return_value = {'id': 1, 'is_admin': True}
        for lang, expected in (('ko', '메서드를 찾을 수 없습니다.'), ('ja', 'メソッドが見つかりません。')):
            with patch('backend.app.connect', return_value=db):
                response = await self.client.post('/api/mcp', json={'jsonrpc': '2.0', 'id': 1, 'method': 'nope'}, headers={'Authorization': 'Bearer token', 'Accept-Language': lang})
            self.assertEqual(response.json()['error']['message'], expected)

    def test_language_quality(self):
        self.assertEqual(language('ko;q=0.5,en;q=0.9'), 'en')
        self.assertEqual(language('fr, ko-KR;q=0.9'), 'ko')
        self.assertEqual(language('ko;q=0'), 'en')
        self.assertEqual(language('ja-JP, en;q=0.8'), 'ja')
        self.assertEqual(language('ja;q=0, fr'), 'en')
        self.assertEqual(language('ko;q=0.4,ja;q=0.8'), 'ja')

    def test_classification_tools_and_errors_are_localized(self):
        from backend.tool_calls import DESCRIPTIONS
        for lang in ("ko", "ja"):
            for name in ("create_task", "get_task_detail", "import_tasks", "search_tasks", "set_task_kind", "delete_task", "schedule_task"):
                message = DESCRIPTIONS[name]
                self.assertNotEqual(translate(message, lang), message)
            for message in ("Groups cannot have a schedule or priority.", "Only empty groups can be deleted.",
                            "Project developer access is required to create groups."):
                self.assertNotEqual(translate(message, lang), message)

    def test_wiki_conflicts_are_localized(self):
        message = 'The page changed; reload before editing.'
        self.assertEqual(translate(message, 'ko'), '페이지가 변경되었습니다. 새로 고친 후 수정하세요.')
        self.assertEqual(translate(message, 'ja'), 'ページが変更されました。再読み込みしてから編集してください。')
