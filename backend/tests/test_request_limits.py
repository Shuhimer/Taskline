"""Database time limits apply to HTTP requests only, and end with the request's transaction."""
import os
import threading
import unittest
import uuid
from unittest import mock

import psycopg
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo

from backend import app, ops

URL = os.getenv('TASKLINE_TEST_DATABASE_URL')
SHOW = "SELECT current_setting('statement_timeout') AS statement, current_setting('lock_timeout') AS lock"


@unittest.skipUnless(URL, 'requires PostgreSQL test database')
class RequestLimitsTest(unittest.TestCase):
    pool = '0'

    def setUp(self):
        self.schema = 'limits_' + uuid.uuid4().hex[:12]
        self.admin = psycopg.connect(URL, autocommit=True)
        self.addCleanup(self.admin.close)
        self.admin.execute(f'CREATE SCHEMA {self.schema}')
        self.addCleanup(self.admin.execute, f'DROP SCHEMA {self.schema} CASCADE')
        env = mock.patch.dict(os.environ, {
            'DATABASE_URL': make_conninfo(URL, options=f'-c search_path={self.schema},public'), 'TASKLINE_DB_POOL_SIZE': self.pool,
            'TASKLINE_DB_STATEMENT_TIMEOUT': '1.5', 'TASKLINE_DB_LOCK_TIMEOUT': '0.3', 'TASKLINE_AUTO_MIGRATE': 'true'})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(setattr, app, '_pool', app._pool)
        app._pool = None
        client = TestClient(app.app, raise_server_exceptions=False)
        client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        self.client = client
        made = client.post('/api/auth/register', json={'email': 'a@example.test', 'name': 'A', 'password': 'password-12345'})
        self.assertEqual(made.status_code, 201, made.text)
        with app.connect() as db:
            db.execute('UPDATE users SET can_create=true')
        self.project = client.post('/api/projects', json={'name': 'P'}).json()['id']

    def test_a_request_gives_up_on_a_lock_and_saves_nothing(self):
        path = f'/api/projects/{self.project}/tasks'
        with app.connect() as blocker:
            blocker.execute('SELECT 1 FROM projects WHERE id=%s FOR UPDATE', (self.project,))
            refused = self.client.post(path, json={'title': 'T'}, headers={'Accept-Language': 'ko'})
        self.assertEqual((refused.status_code, refused.headers['retry-after']), (503, '5'), refused.text)
        self.assertIn('다시 시도', refused.json()['detail'])
        self.assertEqual(self.client.get(path).json()['tasks'], [])
        self.assertEqual(self.client.post(path, json={'title': 'T'}).status_code, 201)

    def test_a_slow_statement_is_stopped(self):
        def slow(db):
            db.execute('SELECT pg_sleep(20)')
        with mock.patch.object(app.ops, 'check_login_allowed', lambda db, *_: slow(db)):
            response = self.client.post('/api/auth/login', json={'email': 'a@example.test', 'password': 'password-12345'})
        self.assertEqual(response.status_code, 503)

    def test_background_work_is_not_limited(self):
        seen = {}
        original = ops.check_login_allowed

        def look(db, *args):
            seen['request'] = db.execute(SHOW).fetchone()
            return original(db, *args)
        with mock.patch.object(app.ops, 'check_login_allowed', look):
            self.client.post('/api/auth/login', json={'email': 'a@example.test', 'password': 'password-12345'})
        self.assertEqual(seen['request'], {'statement': '1500ms', 'lock': '300ms'})

        def background():
            # Every pooled connection, including those a request used just before.
            with app.connect() as one, app.connect() as two:
                seen['background'] = [db.execute(SHOW).fetchone() for db in (one, two)]
        worker = threading.Thread(target=background)
        worker.start()
        worker.join()
        self.assertEqual(seen['background'], [{'statement': '0', 'lock': '0'}] * 2)


class PooledRequestLimitsTest(RequestLimitsTest):
    pool = '2'


class SettingTest(unittest.TestCase):
    def test_values(self):
        for value, expected in (('', 30000), ('5', 5000), ('0', 0), ('-1', 0), ('soon', 30000)):
            with mock.patch.dict(os.environ, {'X_TIMEOUT': value}):
                self.assertEqual(ops._milliseconds('X_TIMEOUT', 30), expected)


if __name__ == '__main__':
    unittest.main()
