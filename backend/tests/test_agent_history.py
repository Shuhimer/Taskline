"""Set TASKLINE_TEST_DATABASE_URL to run history integration tests."""
import os
import unittest
import uuid
from pathlib import Path

import psycopg
from fastapi import HTTPException
from pydantic import ValidationError

from backend import app


class HistoryValidationTest(unittest.TestCase):
    def test_only_plain_user_or_assistant_text(self):
        for values in [dict(role='tool', content='x'), dict(role='user', content=''),
                       dict(role='assistant', content='x', proposals=[{'method': 'DELETE'}])]:
            with self.assertRaises(ValidationError):
                app.AgentHistoryEntry(**values)


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class HistoryPostgresTest(unittest.TestCase):
    def setUp(self):
        self.schema = 'history_test_' + uuid.uuid4().hex
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.previous_url = os.environ.get('DATABASE_URL')
        self.previous_options = os.environ.get('PGOPTIONS')
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'CREATE SCHEMA {self.schema}')
        os.environ['DATABASE_URL'] = self.url
        os.environ['PGOPTIONS'] = f'-c search_path={self.schema}'
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            self.ids = [db.execute('INSERT INTO users(name,email,password_hash) VALUES(%s,%s,%s) RETURNING id',
                                   (str(i), f'{i}@example.test', 'x')).fetchone()['id'] for i in range(2)]
            self.project = db.execute("INSERT INTO projects(name,owner_id) VALUES('P',%s) RETURNING id", (self.ids[0],)).fetchone()['id']
            db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,'admin')", (self.project, self.ids[0]))
            db.execute("INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,'developer')", (self.project, self.ids[1]))
        self.users = [{'id': uid, 'is_admin': False} for uid in self.ids]

    def tearDown(self):
        for key, value in [('DATABASE_URL', self.previous_url), ('PGOPTIONS', self.previous_options)]:
            if value is None: os.environ.pop(key, None)
            else: os.environ[key] = value
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def add(self, user, text, project=None):
        app.add_agent_history(app.AgentHistoryEntry(role='user', content=text), user, project)

    def test_user_project_isolation_and_revocation(self):
        self.add(self.users[0], 'global')
        self.add(self.users[0], 'first', self.project)
        self.add(self.users[0], 'second', self.project)
        self.add(self.users[1], 'other', self.project)
        self.assertEqual([r['content'] for r in app.get_agent_history(self.users[0])], ['global'])
        self.assertEqual([r['content'] for r in app.get_agent_history(self.users[0], self.project)], ['first', 'second'])
        self.assertEqual([r['content'] for r in app.get_agent_history(self.users[1], self.project)], ['other'])
        with app.connect() as db:
            db.execute('DELETE FROM project_members WHERE project_id=%s AND user_id=%s', (self.project, self.ids[1]))
        with self.assertRaises(HTTPException) as failure:
            app.get_agent_history(self.users[1], self.project)
        self.assertEqual(failure.exception.status_code, 404)
        with self.assertRaises(HTTPException):
            self.add(self.users[1], 'blocked', self.project)

    def test_reset_only_clears_own_scope_and_waits_for_pending_answers(self):
        self.add(self.users[0], 'global')
        self.add(self.users[0], 'first', self.project)
        self.add(self.users[1], 'other', self.project)
        app.reset_agent_history(self.users[0], self.project)
        self.assertEqual(app.get_agent_history(self.users[0], self.project), [])
        self.assertEqual([r['content'] for r in app.get_agent_history(self.users[0])], ['global'])
        self.assertEqual([r['content'] for r in app.get_agent_history(self.users[1], self.project)], ['other'])
        with app.connect() as db:
            db.execute("INSERT INTO agent_history(user_id,project_id,role,content,status) VALUES(%s,%s,'assistant','','pending')", (self.ids[0], self.project))
        with self.assertRaises(HTTPException) as busy:
            app.reset_agent_history(self.users[0], self.project)
        self.assertEqual(busy.exception.status_code, 409)
        with app.connect() as db:
            db.execute("UPDATE agent_history SET heartbeat_at=now()-interval '1 hour', created_at=now()-interval '1 hour' WHERE status='pending'")
        app.reset_agent_history(self.users[0], self.project)
        self.assertEqual(app.get_agent_history(self.users[0], self.project), [])

    def test_expired_rows_hidden_and_purged(self):
        self.add(self.users[0], 'old')
        with app.connect() as db:
            db.execute("UPDATE agent_history SET created_at=now()-interval '31 days'")
        self.add(self.users[0], 'recent')
        self.assertEqual([r['content'] for r in app.get_agent_history(self.users[0])], ['recent'])
        app.purge_agent_history()
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM agent_history').fetchone()['n'], 1)

    def test_cleanup_preserves_old_task_comments_and_change_history(self):
        self.add(self.users[0], 'expired conversation')
        with app.connect() as db:
            db.execute("UPDATE agent_history SET created_at=now()-interval '31 days'")
            task_id = db.execute("INSERT INTO tasks(project_id,title,sort_position) VALUES(%s,'Task',1) RETURNING id", (self.project,)).fetchone()['id']
            comment_id = db.execute("""INSERT INTO task_comments(task_id,author_id,body,created_at)
                VALUES(%s,%s,'Old comment',now()-interval '31 days') RETURNING id""", (task_id, self.ids[0])).fetchone()['id']
            db.execute("UPDATE task_history SET created_at=now()-interval '31 days' WHERE task_id=%s", (task_id,))
            history_ids = [row['id'] for row in db.execute('SELECT id FROM task_history WHERE task_id=%s ORDER BY id', (task_id,))]
        self.assertTrue(history_ids)
        app.purge_agent_history()
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM agent_history').fetchone()['n'], 0)
            self.assertEqual(db.execute('SELECT body FROM task_comments WHERE id=%s', (comment_id,)).fetchone()['body'], 'Old comment')
            self.assertEqual([row['id'] for row in db.execute('SELECT id FROM task_history WHERE task_id=%s ORDER BY id', (task_id,))], history_ids)


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class StoredChatTest(HistoryPostgresTest):
    def chat(self, user, text, key, project=None, result=None, error=None):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, patch
        from backend import agent
        calls = []
        async def fake(request, data, who):
            calls.append(data.message)
            if error:
                raise error
            return result or {'message': 'Answer', 'proposals': [], 'receipts': [], 'tools': [], 'question': None}
        data = agent.Chat(message=text, project_id=project, request_key=key)
        request = SimpleNamespace(headers={})
        with patch.object(agent, 'run_chat', side_effect=fake):
            outcome = asyncio.run(app.run_stored_chat(request, data, user))
        return outcome, calls

    def test_both_turns_are_stored_and_retry_does_not_rerun_the_model(self):
        proposal = {'name': 'create_task', 'method': 'POST', 'path': '/api/projects/1/tasks', 'body': {'title': 'T'}}
        result = {'message': 'Done?', 'proposals': [proposal], 'receipts': [], 'tools': [], 'question': {'question': 'Which?', 'options': ['A', 'B']}}
        first, calls = self.chat(self.users[0], 'Create', 'key-12345678', self.project, result)
        self.assertEqual(calls, ['Create'])
        rows = app.get_agent_history(self.users[0], self.project)
        self.assertEqual([(r['role'], r['status']) for r in rows], [('user', 'done'), ('assistant', 'done')])
        self.assertEqual(rows[1]['proposals'][0]['name'], 'create_task')
        self.assertEqual(rows[1]['question']['options'], ['A', 'B'])
        again, calls = self.chat(self.users[0], 'Create', 'key-12345678', self.project, result)
        self.assertEqual(calls, [])
        self.assertEqual(again['history_id'], first['history_id'])
        self.assertEqual(len(app.get_agent_history(self.users[0], self.project)), 2)

    def test_failure_is_recorded_and_hidden_from_model_replay(self):
        with self.assertRaises(HTTPException):
            self.chat(self.users[0], 'Break', 'key-failing01', None, error=HTTPException(503, 'down'))
        rows = app.get_agent_history(self.users[0])
        self.assertEqual([r['status'] for r in rows], ['done', 'failed'])
        self.assertEqual(rows[1]['error'], 'down')

    def test_stale_pending_turn_reads_as_failed(self):
        with app.connect() as db:
            db.execute("INSERT INTO agent_history(user_id,role,content,request_key,status,created_at) VALUES(%s,'assistant','','old-key-1234','pending',now()-interval '10 minutes')", (self.ids[0],))
        self.assertEqual(app.get_agent_history(self.users[0])[0]['status'], 'failed')

    def test_read_only_roles_do_not_get_write_proposals_back(self):
        with app.connect() as db:
            db.execute("UPDATE project_members SET role='viewer' WHERE user_id=%s", (self.ids[1],))
            db.execute("""INSERT INTO agent_history(user_id,project_id,role,content,payload) VALUES(%s,%s,'assistant','x',%s::jsonb)""",
                       (self.ids[1], self.project, '{"proposals":[{"name":"a","method":"POST"},{"name":"b","method":"GET"}]}'))
        rows = app.get_agent_history(self.users[1], self.project)
        self.assertEqual([p['name'] for p in rows[0]['proposals']], ['b'])

    def test_applied_marker_is_owner_only_and_idempotent(self):
        outcome, _ = self.chat(self.users[0], 'Hi', 'key-applied01')
        entry = outcome['history_id']
        for _ in range(2):
            app.mark_agent_applied(entry, app.AgentApplied(index=0), self.users[0])
        self.assertEqual(app.get_agent_history(self.users[0])[1]['applied'], [0])
        with self.assertRaises(HTTPException) as denied:
            app.mark_agent_applied(entry, app.AgentApplied(index=0), self.users[1])
        self.assertEqual(denied.exception.status_code, 404)


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class StoredChatLimitsTest(StoredChatTest):
    def send_chat(self, key, message, screen=None, result=None, **kwargs):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import patch
        from backend import agent

        data = agent.Chat(message=message, project_id=self.project, request_key=key, screen=screen, **kwargs)
        with patch.object(agent, 'run_chat', return_value=result or {'message': 'OK'}) as model:
            reply = asyncio.run(app.agent_chat(SimpleNamespace(headers={}), data, self.users[0]))
        return reply, model.call_args.args[1] if model.called else None

    def test_rollup_and_followup_are_hidden_when_child_is_unlinked(self):
        self.send_chat("before-link", "Ordinary task", result={"message": "Independent"})
        with app.connect() as db:
            child = db.execute("INSERT INTO projects(name) VALUES('Child') RETURNING id").fetchone()['id']
            db.execute("INSERT INTO project_relations(parent_project_id,child_project_id) VALUES(%s,%s)",
                       (self.project, child))
        self.send_chat("read-rollup", "Combine", result={"message": "Child details", "tools": [{"name": "project_rollup"}]})
        self.send_chat("read-followup", "Explain", result={"message": "Child followup"})
        with app.connect() as db:
            db.execute("DELETE FROM project_relations WHERE child_project_id=%s", (child,))
        history = app.get_agent_history(self.users[0], self.project)
        self.assertEqual([r['content'] for r in history if r['role'] == 'assistant'], ['Independent'])

    def test_explicit_answer_new_question_and_dismissal(self):
        q = {'message': 'Which?', 'question': {'question': 'Which?'}}
        first, _ = self.send_chat('choose-task', 'Which task?', {'task_id': 10}, q)
        _, chat = self.send_chat('ask-another', 'Read this', {'task_id': 20}, answer_to=None)
        self.assertEqual(chat.screen.task_id, 20)
        self.assertFalse(chat.history)
        with self.assertRaises(HTTPException) as stale:
            self.send_chat('stale-answer', 'First', answer_to=first['history_id'])
        self.assertEqual(stale.exception.status_code, 409)
        second, _ = self.send_chat('ask-more', 'Choose', {'task_id': 20}, q)
        result, chat = self.send_chat('reply-key', 'First', {'task_id': 30}, q,
                                      answer_to=second['history_id'], apply_changes=True)
        self.assertEqual(chat.screen.task_id, 20)
        self.assertFalse(chat.apply_changes)
        replay, _ = self.send_chat('reply-key', 'First', {'task_id': 30}, q,
                                   answer_to=second['history_id'], apply_changes=True)
        self.assertEqual(replay['history_id'], result['history_id'])
        from backend.agent_chat import router_for
        dismiss = next(r.endpoint for r in router_for(app).routes if getattr(r, 'path', '').endswith('/dismiss'))
        with self.assertRaises(HTTPException):
            dismiss(result['history_id'], self.users[1])
        dismiss(result['history_id'], self.users[0])
        self.assertIsNone(app.get_agent_history(self.users[0], self.project)[-1]['question'])
        with self.assertRaises(HTTPException):
            self.send_chat('dismissed-key', 'First', answer_to=result['history_id'])

    def test_clarification_retains_original_screen_and_requires_review_after_switch(self):
        question = {'message': 'Which?', 'question': {'question': 'Which?', 'options': ['A', 'B']}}
        for i, (original, current) in enumerate([
            ({'task_id': 10}, {'task_id': 20}),
            ({'document_id': 3, 'document_revision': 1}, {'document_id': 3, 'document_revision': 2}),
            ({'roster_months': ['2026-01']}, {'roster_months': ['2026-02']}),
        ]):
            with self.subTest(screen=original):
                self.send_chat(f'question-{i}', 'Please change this', original, question)
                self.assertNotIn('screen', app.get_agent_history(self.users[0], self.project)[-1])
                key = f'follow-up-{i}'
                reply, chat = self.send_chat(key, 'A', current, {
                    'message': 'Review', 'screen_action': {'type': 'set_wbs_view'},
                }, apply_changes=True)
                self.assertEqual(chat.screen.model_dump(exclude_none=True), original)
                self.assertFalse(chat.apply_changes)
                self.assertEqual(chat.history[-2].content, 'Please change this')
                self.assertIn('Which?', chat.history[-1].content)
                self.assertIsNone(reply.get('screen_action'))
                replay, retry = self.send_chat(key, 'A', current, apply_changes=True)
                self.assertIsNone(retry)
                self.assertEqual(replay['history_id'], reply['history_id'])

    def test_clarification_chain_reuses_screen_and_respects_apply_toggle(self):
        question = {'message': 'Which?', 'question': {'question': 'Which?'}}
        self.send_chat('original-key', 'Create', {'task_id': 10, 'search': None}, question)
        _, chat = self.send_chat('changed-key', 'A', None, question, apply_changes=True)
        self.assertFalse(chat.apply_changes)
        _, chat = self.send_chat('returned-key', 'B', {'task_id': 10}, question, apply_changes=True)
        self.assertTrue(chat.apply_changes)
        _, chat = self.send_chat('disabled-key', 'C', {'task_id': 10})
        self.assertFalse(chat.apply_changes)

    def test_model_history_excludes_failed_pending_and_client_prompts(self):
        with self.assertRaises(HTTPException):
            self.chat(self.users[0], 'Failed', 'failing-key', self.project, error=HTTPException(503, 'down'))
        self.send_chat('pending-key', 'Pending')
        with app.connect() as db:
            db.execute("UPDATE agent_history SET status='pending' WHERE role='assistant' AND request_key='pending-key'")
        _, chat = self.send_chat('fresh-key', 'Next', history=[{'role': 'user', 'content': 'Failed'}])
        self.assertEqual(chat.history, [])

    def test_only_completed_server_approvals_are_reported_as_applied(self):
        proposals = [{'name': name, 'method': 'POST'} for name in ('create_task', 'add_comment')]
        reply, _ = self.send_chat('proposal-key', 'Create', result={'message': 'Review', 'proposals': proposals})
        entry = reply['history_id']
        app.mark_agent_applied(entry, app.AgentApplied(index=1), self.users[0])
        with app.connect() as db:
            db.execute("INSERT INTO agent_approvals VALUES (%s, 0, 'done')", (entry,))
        _, chat = self.send_chat('outcome-key', 'What happened?')
        self.assertIn('create_task (applied)', chat.history[-1].content)
        self.assertNotIn('add_comment (applied)', chat.history[-1].content)

    def test_live_heartbeat_keeps_a_slow_reply_pending_and_silence_fails_it(self):
        with app.connect() as db:
            db.execute("INSERT INTO agent_history(user_id,role,content,request_key,status,created_at,heartbeat_at) VALUES(%s,'assistant','','slow-key-1234','pending',now()-interval '10 minutes',now()-interval '10 seconds')", (self.ids[0],))
        self.assertEqual(app.get_agent_history(self.users[0])[0]['status'], 'pending')
        with app.connect() as db:
            db.execute("UPDATE agent_history SET heartbeat_at=now()-interval '3 minutes'")
        self.assertEqual(app.get_agent_history(self.users[0])[0]['status'], 'failed')

    def test_concurrent_and_rapid_requests_are_limited(self):
        with app.connect() as db:
            for n in range(app.AGENT_MAX_CONCURRENT):
                db.execute("INSERT INTO agent_requests(user_id) VALUES(%s)", (self.ids[0],))
        with self.assertRaises(HTTPException) as limited:
            self.chat(self.users[0], 'one more', 'key-limited01')
        self.assertEqual(limited.exception.status_code, 429)
        self.assertEqual(self.chat(self.users[1], 'other user', 'key-otheruser')[0]['status'], 'done')

    def test_retry_filters_stored_proposals_for_the_current_role(self):
        result = {'message': 'x', 'proposals': [{'name': 'a', 'method': 'POST'}, {'name': 'b', 'method': 'GET'}], 'receipts': [], 'tools': [], 'question': None}
        self.chat(self.users[1], 'Hi', 'key-rolecheck1', self.project, result)
        with app.connect() as db:
            db.execute("UPDATE project_members SET role='viewer' WHERE user_id=%s", (self.ids[1],))
        again, calls = self.chat(self.users[1], 'Hi', 'key-rolecheck1', self.project, result)
        self.assertEqual(calls, [])
        self.assertEqual([p['name'] for p in again['proposals']], ['b'])

    def test_retry_is_bound_to_scope_and_original_request(self):
        user = self.users[1]
        key = 'retry-secret-123'
        self.chat(user, 'Review', key, self.project, {'message': 'Confidential'})
        with app.connect() as db:
            other = db.execute("INSERT INTO projects(name,owner_id,public_intake) VALUES('B',%s,true) RETURNING id",
                               (self.ids[0],)).fetchone()['id']
        for text, project in [('Review', other), ('Review', None), ('Different', self.project)]:
            with self.assertRaises(HTTPException) as conflict:
                self.chat(user, text, key, project)
            self.assertEqual(conflict.exception.status_code, 409)
        with app.connect() as db:
            db.execute('DELETE FROM project_members WHERE user_id=%s', (user['id'],))
        for project, status in [(self.project, 404), (None, 409)]:
            with self.assertRaises(HTTPException) as revoked:
                self.chat(user, 'Review', key, project)
            self.assertEqual(revoked.exception.status_code, status)

    def test_requester_restores_only_permitted_proposals_and_original_indices(self):
        with app.connect() as db:
            db.execute("UPDATE projects SET public_intake=true WHERE id=%s", (self.project,))
            db.execute("DELETE FROM project_members WHERE user_id=%s", (self.ids[1],))
        proposals = [{'name': name, 'method': 'POST'} for name in
                     ('delete_task', 'create_task', 'import_tasks', 'add_comment')]
        proposals.append({'name': 'create_task', 'method': 'POST', 'body': {'parent_id': 42}})
        proposals.extend([
            {"name": "create_task", "method": "POST", "body": {"task_kind": "group"}},
            {"name": "import_tasks", "method": "POST", "body": {"tasks": [{"task_kind": "group"}]}},
            {"name": "set_task_kind", "method": "PUT"},
        ])
        args = (self.users[1], 'Create', 'requester-key', self.project)
        first, _ = self.chat(*args, result={'message': 'Review', 'proposals': proposals})
        app.mark_agent_applied(first['history_id'], app.AgentApplied(index=1), self.users[1])
        retry, calls = self.chat(*args)
        self.assertEqual(calls, [])
        for row in (app.get_agent_history(self.users[1], self.project)[1], retry):
            self.assertEqual([p['name'] for p in row['proposals']], ['create_task', 'import_tasks', 'add_comment'])
            self.assertEqual([p['history_index'] for p in row['proposals']], [1, 2, 3])
            self.assertEqual(row['applied'], [1])

    def test_wbs_action_is_correlated_to_request(self):
        action = {'type': 'set_wbs_view', 'period_mode': 'auto'}
        args = (self.users[0], 'WBS', 'screen-key-123', self.project)
        self.chat(*args, result={'message': 'Updating', 'screen_action': action})
        row = app.get_agent_history(self.users[0], self.project)[1]
        self.assertEqual(row['request_key'], args[2])
        self.assertEqual(row['screen_action'], action)
        self.assertEqual(self.chat(*args)[0]['screen_action'], action)

    def test_keyless_chat_shares_limits_and_does_not_store_content(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import patch
        from backend import agent

        async def send(key=None):
            data = agent.Chat(message='Test', request_key=key)
            return await app.agent_chat(SimpleNamespace(headers={}), data, self.users[0])

        with patch.object(agent, 'run_chat', return_value={'message': 'OK'}) as model:
            for _ in range(app.AGENT_MAX_PER_MINUTE):
                self.assertEqual(asyncio.run(send()), {'message': 'OK'})
            for key in (None, 'another-key'):
                with self.assertRaises(HTTPException) as limited:
                    asyncio.run(send(key))
                self.assertEqual(limited.exception.status_code, 429)
            self.assertEqual(model.call_count, app.AGENT_MAX_PER_MINUTE)
        self.assertEqual(app.get_agent_history(self.users[0]), [])

    def test_simultaneous_keyed_and_keyless_requests_share_slots(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import patch
        from backend import agent

        async def exercise():
            release = asyncio.Event()
            started = asyncio.Event()
            count = 0

            async def wait_for_release(*args):
                nonlocal count
                count += 1
                if count == app.AGENT_MAX_CONCURRENT:
                    started.set()
                await release.wait()
                return {'message': 'OK'}

            async def send(key):
                return await app.agent_chat(SimpleNamespace(headers={}), agent.Chat(message='Test', request_key=key), self.users[0])

            with patch.object(agent, 'run_chat', side_effect=wait_for_release):
                active = [asyncio.create_task(send(key)) for key in ('active-key', None)]
                try:
                    await asyncio.wait_for(started.wait(), 5)
                    self.assertEqual((await send('active-key'))['status'], 'pending')
                    for key in (None, 'extra-key'):
                        with self.assertRaises(HTTPException) as limited:
                            await asyncio.wait_for(send(key), 5)
                        self.assertEqual(limited.exception.status_code, 429)
                finally:
                    release.set()
                    await asyncio.gather(*active)
                self.assertEqual((await send('extra-key'))['status'], 'done')
                self.assertEqual(count, 3)

        asyncio.run(exercise())

    def test_public_intake_downgrade_hides_project_and_home_answers(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import patch
        from backend import agent

        user = self.users[1]
        with app.connect() as db:
            db.execute("UPDATE projects SET public_intake=true WHERE id=%s", (self.project,))
        scopes = [(self.project, 'project-summary'), (None, 'home-summary')]
        for project, key in scopes:
            self.chat(user, 'Review', key, project, result={'message': 'Private task title'})
            self.assertEqual(len(app.get_agent_history(user, project)), 2)
        with app.connect() as db:
            db.execute("DELETE FROM project_members WHERE user_id=%s", (user['id'],))
        for project, key in scopes:
            self.assertEqual(app.get_agent_history(user, project), [])
            with self.assertRaises(HTTPException) as denied:
                self.chat(user, 'Review', key, project)
            self.assertEqual(denied.exception.status_code, 409)
            with patch.object(agent, 'run_chat', return_value={'message': 'Fresh'}) as model:
                data = agent.Chat(project_id=project, message='Follow up')
                asyncio.run(app.agent_chat(SimpleNamespace(headers={}), data, user))
                self.assertEqual(model.call_args.args[1].history, [])
        self.chat(user, 'My tasks', 'requester-summary', self.project)
        self.assertEqual(len(app.get_agent_history(user, self.project)), 2)
