"""External account linking and concurrent provisioning against PostgreSQL."""
import os
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import psycopg
from fastapi import HTTPException
from psycopg.rows import dict_row

from backend.identities import link_identity, resolve_identity


@unittest.skipUnless(os.getenv("TASKLINE_TEST_DATABASE_URL"), "requires PostgreSQL test database")
class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.url = os.environ["TASKLINE_TEST_DATABASE_URL"]
        self.schema = "identity_test_" + uuid.uuid4().hex
        with psycopg.connect(self.url) as db:
            db.execute(f"CREATE SCHEMA {self.schema}")
        self.addCleanup(self.drop_schema)
        with self.connect() as db:
            db.execute((Path(__file__).resolve().parents[1] / "schema.sql").read_text())

    def connect(self):
        return psycopg.connect(self.url, options=f"-c search_path={self.schema}", row_factory=dict_row)

    def drop_schema(self):
        with psycopg.connect(self.url) as db:
            db.execute(f"DROP SCHEMA {self.schema} CASCADE")

    def test_explicit_mapping_retains_account_and_roles(self):
        with self.connect() as db:
            uid = db.execute("""INSERT INTO users(name,email,password_hash,is_admin)
                VALUES ('Original','old@example.com','existing',true) RETURNING id""").fetchone()["id"]
        with self.assertRaises(HTTPException) as conflict, self.connect() as db:
            resolve_identity(db, "issuer", "employee", "New", "old@example.com")
        self.assertEqual(conflict.exception.status_code, 409)
        with self.connect() as db:
            link_identity(db, "issuer", "employee", uid)
            link_identity(db, "issuer", "employee", uid)
            updated = resolve_identity(db, "issuer", "employee", "New", "new@example.com")
        self.assertEqual((updated["id"], updated["email"], updated["is_admin"]), (uid, "new@example.com", True))
        with self.assertRaises(HTTPException) as collision, self.connect() as db:
            link_identity(db, "issuer", "different-subject", uid)
        self.assertEqual(collision.exception.status_code, 409)

    def test_first_login_and_directory_provisioning_share_one_account(self):
        barrier = Barrier(2)
        def provision():
            with self.connect() as db:
                barrier.wait(timeout=10)
                return resolve_identity(db, "issuer", "subject", "Person", "person@example.com")["id"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = [f.result(timeout=15) for f in [pool.submit(provision), pool.submit(provision)]]
        self.assertEqual(first, second)
        with self.connect() as db:
            row = db.execute("SELECT password_hash,is_admin,can_create FROM users WHERE id=%s", (first,)).fetchone()
        self.assertEqual(row, {"password_hash": None, "is_admin": False, "can_create": False})
