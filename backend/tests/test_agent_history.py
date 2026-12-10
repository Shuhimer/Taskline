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
                db.execute("INSERT INTO agent_history(user_id,role,content,request_key,status,heartbeat_at) VALUES(%s,'assistant','',%s,'pending',now())", (self.ids[0], f'running-key-{n}'))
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
