import unittest
from datetime import date
from unittest.mock import patch

from fastapi import HTTPException

from backend.app import reset_roster_month


class Result:
    def __init__(self, row=None):
        self.row = row

    def fetchone(self):
        return self.row


class RosterDB:
    def __init__(self, managed=True):
        self.managed = managed
        self.deleted = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def execute(self, query, params):
        if 'SELECT u.roster_managed' in query:
            return Result(None if self.managed is None else {'roster_managed': self.managed})
        if 'INSERT INTO availability' in query:
            self.deleted = (query, params)
            return Result()
        raise AssertionError(query)


class RosterResetTest(unittest.TestCase):
    def setUp(self):
        self.db = RosterDB()
        self.project = {'role': 'member', 'roster_enabled': True}
        self.connect = patch('backend.app.connect', return_value=self.db)
        self.get_project = patch('backend.app.get_project', side_effect=lambda *args: self.project)
        self.connect.start()
        self.get_project.start()
        self.addCleanup(self.connect.stop)
        self.addCleanup(self.get_project.stop)

    def reset(self, member=7, month=date(2024, 2, 29)):
        try:
            reset_roster_month(1, member, month, {'id': 7, 'is_admin': False})
            return 204
        except HTTPException as exc:
            return exc.status_code

    def test_normalizes_month_and_limits_delete_to_member_and_month(self):
        self.assertEqual(self.reset(), 204)
        query, params = self.db.deleted
        self.assertEqual(params, (7, date(2024, 2, 1), date(2024, 2, 1), date(2024, 2, 1)))
        self.assertIn('generate_series', query)
        self.assertIn("interval '1 month'", query)
        self.assertIn('DO UPDATE SET capacity=0', query)

    def test_same_permissions_and_membership_as_toggle(self):
        self.assertEqual(self.reset(member=8), 403)
        self.project['role'] = 'requester'
        self.assertEqual(self.reset(), 404)
        self.project['role'] = 'viewer'
        self.assertEqual(self.reset(), 403)
        self.project['role'] = 'admin'
        self.db.managed = None
        self.assertEqual(self.reset(member=8), 422)
        self.db.managed = False
        self.assertEqual(self.reset(member=8), 409)
        self.project['roster_enabled'] = False
        self.assertEqual(self.reset(member=8), 404)
        self.assertIsNone(self.db.deleted)

