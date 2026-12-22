"""PostgreSQL tests: webhook / e-mail delivery of notifications."""
import os
import threading
import time
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import psycopg
from fastapi import HTTPException

from backend import app, external_notifications as ext


class Receiver(BaseHTTPRequestHandler):
    received = []
    status = 200

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
        Receiver.received.append((self.path, self.headers.get('Host'), body))
        self.send_response(Receiver.status)
        self.end_headers()

    def log_message(self, *args):
        pass


class AddressTest(unittest.TestCase):
    def test_private_and_odd_targets_are_refused(self):
        with mock.patch.dict(os.environ, {'TASKLINE_WEBHOOK_ALLOW_PRIVATE': ''}):
            for url in ('http://example.com/hook', 'https://user:pw@example.com/x', 'ftp://example.com/x', 'https://127.0.0.1/x',
                        'https://10.0.0.5/x', 'https://169.254.169.254/latest', 'https://[::1]/x', 'https://localhost/x', 'not a url'):
                with self.assertRaises(ValueError, msg=url):
                    ext.resolve_target(url)

    def test_public_address_is_accepted(self):
        with mock.patch.dict(os.environ, {'TASKLINE_WEBHOOK_ALLOW_PRIVATE': ''}):
            scheme, host, port, path, ip = ext.resolve_target('https://93.184.216.34/hook?x=1')
        self.assertEqual((scheme, host, port, path, ip), ('https', '93.184.216.34', 443, '/hook?x=1', '93.184.216.34'))

    def test_compose_has_title_and_link_only(self):
        with mock.patch.dict(os.environ, {'TASKLINE_PUBLIC_URL': 'https://tl.example/'}):
            subject, text = ext.compose('assigned', 'Fix it', 7, 9)
        self.assertEqual(subject, '[Taskline] Fix it: was assigned to you')
        self.assertTrue(text.endswith('https://tl.example/projects/7?task=9'))


@unittest.skipUnless(os.getenv("TASKLINE_TEST_DATABASE_URL"), "requires PostgreSQL test database")
class DeliveryTest(unittest.TestCase):
    def setUp(self):
        self.schema = 'ext_notify_' + uuid.uuid4().hex
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.server = HTTPServer(('127.0.0.1', 0), Receiver)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        Receiver.received, Receiver.status = [], 200
        self.hook = f'http://127.0.0.1:{self.server.server_port}/hook/secret1234'
        self.env = mock.patch.dict(os.environ, {'DATABASE_URL': self.url, 'PGOPTIONS': f'-c search_path={self.schema}',
                                                'TASKLINE_NOTIFY_WEBHOOKS': 'true', 'TASKLINE_WEBHOOK_ALLOW_PRIVATE': 'true',
                                                'TASKLINE_SMTP_HOST': 'smtp.test', 'TASKLINE_PUBLIC_URL': 'https://tl.example'})
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'CREATE SCHEMA {self.schema}')
        self.env.start()
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
            self.uid = db.execute("INSERT INTO users(name,email,password_hash) VALUES('A','a@example.test','x') RETURNING id").fetchone()['id']
            self.pid = db.execute("INSERT INTO projects(name,owner_id) VALUES('P',%s) RETURNING id", (self.uid,)).fetchone()['id']
        self.user = {'id': self.uid, 'is_admin': False}
        ext._last_test.clear()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.env.stop()
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def notify(self, kind='assigned'):
        with app.connect() as db:
            app.notifications.notify(db, self.uid, kind, actor_id=None, project_id=self.pid, task_id=5, title='Task')

    def statuses(self):
        with app.connect() as db:
            return [(r['status'], r['attempts'], r['last_error']) for r in db.execute('SELECT status,attempts,last_error FROM notification_deliveries ORDER BY id')]

    def save(self, kind='webhook', **fields):
        body = ext.ChannelInput(target=fields.pop('target', self.hook if kind == 'webhook' else None), **fields)
        route = next(r for r in ext.router_for(app).routes if r.path == '/api/notification-channels/{kind}' and 'PUT' in r.methods)
        return route.endpoint(kind, body, self.user)

    def test_webhook_receives_slack_style_message_and_is_marked_sent(self):
        self.save()
        self.notify('mention')
        self.assertEqual(ext.run_once(app.connect), 1)
        (path, host, body), = Receiver.received
        self.assertEqual(path, '/hook/secret1234')
        self.assertIn(b'"text"', body)
        self.assertIn(b'https://tl.example/projects', body)
        self.assertEqual(self.statuses(), [('sent', 1, None)])
        self.assertEqual(ext.run_once(app.connect), 0)

    def test_kind_filter_and_disabled_channels_queue_nothing(self):
        self.save(kinds=['comment'])
        self.notify('assigned')
        self.assertEqual(self.statuses(), [])
        self.save(kinds=[], enabled=False)
        self.notify('comment')
        self.assertEqual(self.statuses(), [])

    def test_failures_retry_then_give_up(self):
        self.save()
        Receiver.status = 500
        self.notify()
        for attempt in range(1, 6):
            with app.connect() as db:
                db.execute("UPDATE notification_deliveries SET next_attempt_at=now()")
            self.assertEqual(ext.run_once(app.connect), 1)
        state, attempts, error = self.statuses()[0]
        self.assertEqual((state, attempts), ('failed', 5))
        self.assertIn('HTTP 500', error)
        with app.connect() as db:
            db.execute("UPDATE notification_deliveries SET next_attempt_at=now()")
        self.assertEqual(ext.run_once(app.connect), 0)

    def test_retry_waits_between_attempts(self):
        self.save()
        Receiver.status = 500
        self.notify()
        ext.run_once(app.connect)
        self.assertEqual(ext.run_once(app.connect), 0)
        self.assertEqual(self.statuses()[0][:2], ('pending', 1))

    def slow_channel(self):
        """A second account whose webhook is slow, with more notifications than one pass may take."""
        with app.connect() as db:
            uid = db.execute("INSERT INTO users(name,email,password_hash) VALUES('S','s@example.test','x') RETURNING id").fetchone()['id']
            db.execute("INSERT INTO notification_channels(user_id,kind,target) VALUES(%s,'webhook','https://slow.test/')", (uid,))
            for _ in range(ext.BATCH + 5):
                app.notifications.notify(db, uid, 'comment', title='Slow')

    def test_a_slow_channel_neither_fills_the_batch_nor_delays_others(self):
        self.slow_channel()
        self.save()
        self.notify()
        order, connections = [], []

        def post(url, payload):
            if 'slow' in url:
                with psycopg.connect(self.url, autocommit=True) as db:  # nobody may hold a transaction while sending
                    connections.extend(db.execute("""SELECT state FROM pg_stat_activity WHERE state LIKE 'idle in transaction%%'
                        AND query LIKE '%%notification_channels%%'""").fetchall())
                time.sleep(0.3)
            order.append('slow' if 'slow' in url else 'fast')

        with mock.patch.object(ext, 'post_webhook', post):
            self.assertEqual(ext.run_once(app.connect), ext.PER_CHANNEL + 1)
        self.assertEqual(order, ['fast'] + ['slow'] * ext.PER_CHANNEL)
        self.assertEqual(connections, [])

    def test_stopping_hands_back_unsent_deliveries(self):
        self.slow_channel()
        stopping = threading.Event()
        with mock.patch.object(ext, 'post_webhook', side_effect=lambda *_: stopping.set()) as post:
            ext.run_once(app.connect, stopping)
        post.assert_called_once()
        self.assertEqual(sorted(set(self.statuses())), [('pending', 0, None), ('sent', 1, None)])

    def test_late_result_does_not_overwrite_a_newer_claim(self):
        self.save()
        self.notify()
        with app.connect() as db:
            item, = ext.claim(db)
            db.execute('UPDATE notification_deliveries SET attempts=attempts+1')
        Receiver.status = 500
        ext.process(app.connect, item)
        self.assertEqual(self.statuses(), [('pending', 2, None)])

    def test_email_goes_through_smtp(self):
        self.save('email')
        self.notify('assigned')
        with mock.patch.object(ext, 'send_email') as send:
            ext.run_once(app.connect)
        send.assert_called_once()
        self.assertEqual(send.call_args.args[0], 'a@example.test')
        self.assertIn('Task', send.call_args.args[1])

    def test_private_address_is_refused_unless_explicitly_allowed(self):
        with mock.patch.dict(os.environ, {'TASKLINE_WEBHOOK_ALLOW_PRIVATE': ''}):
            with self.assertRaises(HTTPException) as raised:
                self.save(target='https://127.0.0.1/x')
        self.assertEqual(raised.exception.status_code, 422)

    def test_settings_hide_the_secret_address(self):
        saved = self.save()
        self.assertNotIn('secret1234', str(saved))
        self.assertTrue(saved['target'].endswith('1234'))

    def test_feature_off_means_channels_cannot_be_saved(self):
        with mock.patch.dict(os.environ, {'TASKLINE_NOTIFY_WEBHOOKS': ''}):
            with self.assertRaises(HTTPException) as raised:
                self.save()
        self.assertEqual(raised.exception.status_code, 404)

    def test_test_message_is_rate_limited(self):
        self.save()
        route = next(r for r in ext.router_for(app).routes if r.path.endswith('/test'))
        self.assertEqual(route.endpoint('webhook', self.user), {'ok': True})
        with self.assertRaises(HTTPException) as raised:
            route.endpoint('webhook', self.user)
        self.assertEqual(raised.exception.status_code, 429)


if __name__ == '__main__':
    unittest.main()
