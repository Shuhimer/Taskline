"""PostgreSQL tests: readiness, job heartbeats and the administrator status."""
import asyncio
import os
import re
import unittest
import uuid
from pathlib import Path
from unittest import mock

import psycopg
from fastapi import HTTPException

from backend import app, ops


@unittest.skipUnless(os.getenv("TASKLINE_TEST_DATABASE_URL"), "requires PostgreSQL test database")
class StatusTest(unittest.TestCase):
    def setUp(self):
        self.schema = 'status_' + uuid.uuid4().hex
        self.url = os.environ['TASKLINE_TEST_DATABASE_URL']
        self.env = mock.patch.dict(os.environ, {'DATABASE_URL': self.url, 'PGOPTIONS': f'-c search_path={self.schema}'})
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'CREATE SCHEMA {self.schema}')
        self.env.start()
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name('schema.sql').read_text())
        ops._beat_written.clear()

    def tearDown(self):
        self.env.stop()
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def jobs(self):
        with app.connect() as db:
            return ops.job_status(db)

    def test_start_up_grace_then_stale(self):
        self.assertTrue(all(job['ok'] for job in self.jobs().values()))
        with mock.patch.object(ops, 'STARTED', ops.time.monotonic() - 100000):
            self.assertFalse(any(job['ok'] for job in self.jobs().values()))

    def test_heartbeat_marks_a_job_healthy_and_records_errors(self):
        ops.beat(app.connect, 'recurring_scheduler', 60)
        with mock.patch.object(ops, 'STARTED', ops.time.monotonic() - 100000):
            jobs = self.jobs()
        self.assertTrue(jobs['recurring_scheduler']['ok'])
        self.assertFalse(jobs['cleanup']['ok'])
        ops.beat(app.connect, 'recurring_scheduler', 60, 'boom')
        self.assertEqual(self.jobs()['recurring_scheduler']['last_error'], 'boom')

    def test_old_success_is_overdue(self):
        ops.beat(app.connect, 'recurring_scheduler', 60)
        with app.connect() as db:
            db.execute("UPDATE job_heartbeats SET last_success_at=now()-interval '1 hour'")
        with mock.patch.object(ops, 'STARTED', ops.time.monotonic() - 120):
            self.assertFalse(self.jobs()['recurring_scheduler']['ok'])

    def test_restart_grace_is_bounded_and_only_applies_to_local_jobs(self):
        for name in ('cleanup', 'deadline_reminders', 'recurring_scheduler', 'notification_delivery', 'document_worker'):
            ops.beat(app.connect, name, ops.JOBS.get(name, 60))
        with app.connect() as db:
            db.execute("UPDATE job_heartbeats SET last_success_at=now()-interval '4 hours'")
        route = next(r for r in app.auth_routes.router_for(app).routes if r.path == '/api/health/ready')
        with mock.patch.dict(os.environ, {'TASKLINE_DOCUMENTS_ENABLED': 'true', 'OPENAI_MODEL': ''}):
            with mock.patch.object(ops, 'STARTED', ops.time.monotonic() - 10):
                body = route.endpoint()
                self.assertEqual(body['status'], 'ok')
                self.assertEqual(body['warnings'], ['document_worker'])
            with mock.patch.object(ops, 'STARTED', ops.time.monotonic() - 120):
                self.assertEqual(route.endpoint().status_code, 503)

    def test_successful_beats_are_throttled(self):
        ops.beat(app.connect, 'cleanup', 3600)
        with app.connect() as db:
            db.execute("UPDATE job_heartbeats SET last_success_at=now()-interval '1 hour'")
        ops.beat(app.connect, 'cleanup', 3600)  # within a minute of the previous write: skipped
        self.assertGreaterEqual(self.jobs()['cleanup']['age_seconds'], 3600)

    @mock.patch.dict(os.environ, {"TASKLINE_BACKUP_ENABLED": "true"})
    def test_failed_backup_keeps_last_verified_details_but_warns_immediately(self):
        with app.connect() as db:
            db.execute("""INSERT INTO job_heartbeats(name,interval_seconds,last_success_at,details,last_error,last_error_at)
                VALUES('backup',86400,now()-interval '1 hour','{"version":2,"document_count":3}','backup failed',now())""")
        job = self.jobs()["backup"]
        self.assertFalse(job["ok"])
        self.assertFalse(job["critical"])
        self.assertEqual(job["details"]["document_count"], 3)
        self.assertIsNotNone(job["last_success_at"])

    def test_ready_endpoint_and_admin_panel(self):
        route = next(r for r in app.auth_routes.router_for(app).routes if r.path == '/api/health/ready')
        self.assertEqual(route.endpoint()['status'], 'ok')
        with mock.patch.object(ops, 'STARTED', ops.time.monotonic() - 100000):
            response = route.endpoint()
        self.assertEqual(response.status_code, 503)
        panel = next(r for r in app.lifecycle.router_for(app).routes if r.path == '/api/admin/system')
        with self.assertRaises(HTTPException):
            panel.endpoint({'id': 1, 'is_admin': False})
        result = panel.endpoint({'id': 1, 'is_admin': True})
        self.assertEqual(set(result), {'jobs', 'deliveries', 'recurring_rules_with_errors', 'document_queues'})


    def test_optional_jobs_follow_configuration_and_only_warn(self):
        with mock.patch.dict(os.environ, {'TASKLINE_DOCUMENTS_ENABLED': 'false', 'TASKLINE_ATTACHMENTS_EXTERNAL': 'false'}):
            self.assertNotIn('document_worker', self.jobs())
        env = {'TASKLINE_DOCUMENTS_ENABLED': 'true', 'OPENAI_MODEL': 'm', 'TASKLINE_WIKI_API_FALLBACK': 'true'}
        with mock.patch.dict(os.environ, env):
            jobs = self.jobs()
            self.assertEqual({jobs['document_worker']['critical'], jobs['overview_generation']['critical']}, {False})
            self.assertTrue(jobs['cleanup']['critical'])
            for name, interval in ops.JOBS.items():
                ops._beat_written.pop(name, None)
                ops.beat(app.connect, name, interval)
            with mock.patch.object(ops, 'STARTED', ops.time.monotonic() - 100000):
                route = next(r for r in app.auth_routes.router_for(app).routes if r.path == '/api/health/ready')
                body = route.endpoint()
            self.assertEqual(body['status'], 'ok')
            self.assertEqual(body['warnings'], ['document_worker', 'overview_generation'])
        with mock.patch.dict(os.environ, {'TASKLINE_DOCUMENTS_ENABLED': 'true', 'OPENAI_MODEL': ''}):
            self.assertIn('document_worker', self.jobs())
            self.assertNotIn('overview_generation', self.jobs())

    def test_metrics_export_job_health_and_failures(self):
        ops.beat(app.connect, 'cleanup', 3600)
        with app.connect() as db:
            pid = db.execute("INSERT INTO projects(name) VALUES('P') RETURNING id").fetchone()['id']
            for error, enabled in (('create_failed', True), ('schedule_invalid', False), ('previous_open', True), (None, True)):
                db.execute("""INSERT INTO recurring_rules(project_id,name,cron,title,next_run_at,last_error,enabled)
                    VALUES(%s,'r','0 9 * * *','r',now(),%s,%s)""", (pid, error, enabled))
        request = mock.Mock(headers={'authorization': 'Bearer secret'})
        route = next(r for r in app.lifecycle.router_for(app).routes if r.path == '/api/metrics')
        with mock.patch.dict(os.environ, {'TASKLINE_METRICS_TOKEN': 'secret'}), \
                mock.patch.object(ops, 'STARTED', ops.time.monotonic() - 100000):
            lines = route.endpoint(request).body.decode().splitlines()
        for line in ('taskline_job_ok{job="cleanup"} 1', 'taskline_job_ok{job="recurring_scheduler"} 0',
                     'taskline_job_last_success_age_seconds{job="cleanup"} 0', 'taskline_notification_deliveries_failed_24h 0',
                     'taskline_recurring_rules_with_errors 2'):
            self.assertIn(line, lines)
        self.assertEqual(lines.count('# TYPE taskline_job_ok gauge'), 1)

    def test_worker_health_follows_its_heartbeat(self):
        from backend import document_search
        with mock.patch.dict(os.environ, {'TASKLINE_DOCUMENTS_ENABLED': 'true'}):
            self.assertEqual(document_search.health(), 1)
            ops.beat(app.connect, 'document_worker', 60)
            self.assertEqual(document_search.health(), 0)
            with app.connect() as db:
                db.execute("UPDATE job_heartbeats SET last_success_at=now()-interval '1 hour'")
            self.assertEqual(document_search.health(), 1)
        with mock.patch.dict(os.environ, {'TASKLINE_DOCUMENTS_ENABLED': '', 'TASKLINE_ATTACHMENTS_EXTERNAL': ''}):
            self.assertEqual(document_search.health(), 0)

    def test_retention_is_configurable_with_floors(self):
        self.assertEqual(ops.retention_days('X_UNSET_RETENTION', 90, 1), 90)
        with mock.patch.dict(os.environ, {'X_R': '400'}):
            self.assertEqual(ops.retention_days('X_R', 730, 30), 400)
        with mock.patch.dict(os.environ, {'X_R': '3'}):
            self.assertEqual(ops.retention_days('X_R', 730, 30), 30)
        with mock.patch.dict(os.environ, {'X_R': 'abc'}):
            self.assertEqual(ops.retention_days('X_R', 730, 30), 730)

    def test_purge_honours_audit_retention(self):
        with app.connect() as db:
            db.execute("INSERT INTO audit_log(action,detail,created_at) VALUES('old','{}'::jsonb,now()-interval '100 days'),('new','{}'::jsonb,now()-interval '5 days')")
        with mock.patch.dict(os.environ, {'TASKLINE_AUDIT_RETENTION_DAYS': '60'}), app.connect() as db:
            ops.purge(db)
            self.assertEqual([r['action'] for r in db.execute("SELECT action FROM audit_log").fetchall()], ['new'])


class AdvisoryLockTest(unittest.TestCase):
    def test_each_purpose_has_its_own_lock_number(self):
        numbers = [n for path in Path(app.__file__).parent.glob('*.py') for n in re.findall(r'advisory_xact_lock\((\d+)\)', path.read_text())]
        self.assertGreater(len(numbers), 3)
        self.assertEqual(len(numbers), len(set(numbers)))


class RequestIdTest(unittest.TestCase):
    def test_generated_and_echoed_ids(self):
        from fastapi.testclient import TestClient
        client = TestClient(app.app)
        generated = client.get('/api/auth/config').headers['x-request-id']
        self.assertRegex(generated, r'^[0-9a-f]{32}$')
        self.assertEqual(client.get('/api/auth/config', headers={'X-Request-ID': 'trace-abc_123'}).headers['x-request-id'], 'trace-abc_123')
        self.assertNotEqual(client.get('/api/auth/config', headers={'X-Request-ID': 'bad id!\n'}).headers['x-request-id'], 'bad id!')



class CleanupStartTest(unittest.IsolatedAsyncioTestCase):
    async def test_cleanup_reports_a_real_pass_before_sleeping(self):
        from backend import jobs
        main = mock.Mock()
        with mock.patch.object(jobs.asyncio, 'sleep', side_effect=asyncio.CancelledError) as sleep:
            with self.assertRaises(asyncio.CancelledError):
                await jobs._cleanup(main)
        main.purge_agent_history.assert_called_once_with()
        main.heartbeat.assert_called_once_with('cleanup', 3600)
        sleep.assert_awaited_once_with(3600)


class JobRegistryTest(unittest.TestCase):
    def test_external_attachments_alone_require_only_the_worker(self):
        env = {'TASKLINE_DOCUMENTS_ENABLED': 'false', 'TASKLINE_ATTACHMENTS_EXTERNAL': 'true',
               'TASKLINE_WIKI_API_FALLBACK': 'true', 'OPENAI_MODEL': 'm'}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(ops.optional_jobs(), {'document_worker': 60})

    def test_every_loop_is_listed_for_the_status_panel(self):
        from backend import jobs
        env = {'TASKLINE_DOCUMENTS_ENABLED': 'true', 'OPENAI_MODEL': 'm', 'TASKLINE_WIKI_API_FALLBACK': 'true'}
        with mock.patch.dict(os.environ, env):
            known = set(ops.JOBS) | set(ops.optional_jobs())
        coroutines = jobs.loops(mock.MagicMock())
        for coroutine in coroutines.values():
            if hasattr(coroutine, 'close'):
                coroutine.close()
        self.assertLessEqual(set(coroutines), known)
        self.assertIn('document_worker', known)  # reported by the separate worker process


if __name__ == '__main__':
    unittest.main()
