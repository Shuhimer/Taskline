"""Set TASKLINE_TEST_DATABASE_URL to run roster integration tests with PostgreSQL."""
import os
import unittest
import uuid
from datetime import date
from pathlib import Path

import psycopg
from fastapi import HTTPException
from backend import app


@unittest.skipUnless(os.getenv('TASKLINE_TEST_DATABASE_URL'), 'requires PostgreSQL test database')
class RosterPostgresTest(unittest.TestCase):
    def setUp(self):
        self.schema = 'roster_test_' + uuid.uuid4().hex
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
                                  (str(i), f'{i}@example.test', 'x')).fetchone()['id'] for i in range(3)]
            self.project = db.execute("INSERT INTO projects(name,owner_id,roster_enabled) VALUES('P',%s,true) RETURNING id", (self.ids[0],)).fetchone()['id']
            for i, uid in enumerate(self.ids):
                db.execute('INSERT INTO project_members(project_id,user_id,role) VALUES(%s,%s,%s)', (self.project, uid, 'admin' if i == 0 else 'developer'))
        self.admin = {'id': self.ids[0], 'is_admin': False}

    def tearDown(self):
        for key, value in [('DATABASE_URL', self.previous_url), ('PGOPTIONS', self.previous_options)]:
            if value is None: os.environ.pop(key, None)
            else: os.environ[key] = value
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f'DROP SCHEMA {self.schema} CASCADE')

    def rows(self):
        with app.connect() as db:
            return {(r['user_id'], r['day']): r['capacity'] for r in db.execute('SELECT * FROM availability')}

    def test_effective_roster_includes_defaults_and_only_managed_members(self):
        with app.connect() as db:
            db.execute("UPDATE users SET roster_managed=false WHERE id=%s", (self.ids[2],))
            db.execute("INSERT INTO availability VALUES (%s,'2024-02-01',0),(%s,'2024-02-03',100)",
                       (self.ids[1], self.ids[1]))
        month = date(2024, 2, 15)
        self.assertEqual(len(app.monthly_roster(self.project, month, self.admin)), 2)
        data = app.monthly_roster(self.project, month, self.admin, effective=True)
        self.assertEqual(data['month'], '2024-02')
        days = {m['user_id']: m['working_days'] for m in data['members']}
        defaults = [n for n in range(1, 30) if date(2024, 2, n).weekday() < 5]
        self.assertEqual(days, {self.ids[0]: defaults, self.ids[1]: sorted(defaults[1:] + [3])})

    def test_reset_leap_month_only_and_global_user(self):
        with app.connect() as db:
            db.execute('INSERT INTO availability VALUES (%s,%s,100),(%s,%s,100),(%s,%s,100)',
                       (self.ids[1], date(2024, 1, 31), self.ids[1], date(2024, 3, 1), self.ids[2], date(2024, 2, 1)))
        app.reset_roster_month(self.project, self.ids[1], date(2024, 2, 20), self.admin)
        rows = self.rows()
        self.assertEqual(len(rows), 32)
        self.assertTrue(all(rows[self.ids[1], date(2024, 2, n)] == 0 for n in range(1, 30)))
        self.assertEqual(rows[self.ids[1], date(2024, 1, 31)], 100)
        self.assertEqual(rows[self.ids[1], date(2024, 3, 1)], 100)
        self.assertEqual(rows[self.ids[2], date(2024, 2, 1)], 100)

    def test_batch_atomic_authorization_and_toggle(self):
        batch = app.RosterBatch(user_ids=self.ids[1:], start=date(2024, 2, 2), end=date(2024, 2, 3))
        with self.assertRaises(HTTPException) as failure:
            app.toggle_roster_batch(self.project, batch, {'id': self.ids[1], 'is_admin': False})
        self.assertEqual(failure.exception.status_code, 403)
        self.assertEqual(self.rows(), {})
        with app.connect() as db:
            db.execute('UPDATE users SET roster_managed=false WHERE id=%s', (self.ids[2],))
        with self.assertRaises(HTTPException) as failure:
            app.toggle_roster_batch(self.project, batch, self.admin)
        self.assertEqual(failure.exception.status_code, 409)
        self.assertEqual(self.rows(), {})
        with app.connect() as db:
            db.execute('UPDATE users SET roster_managed=true WHERE id=%s', (self.ids[2],))
        result = app.toggle_roster_batch(self.project, batch, self.admin)
        self.assertEqual(len(result), 4)
        self.assertEqual(set(self.rows().values()), {0, 100})
        app.toggle_roster_batch(self.project, batch, self.admin)
        self.assertEqual(self.rows()[self.ids[1], date(2024, 2, 2)], 100)
        self.assertEqual(self.rows()[self.ids[1], date(2024, 2, 3)], 0)
