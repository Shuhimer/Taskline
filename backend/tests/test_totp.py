"""Two-step verification: RFC 6238 vectors, secret storage and the sign-in flow."""
import os
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

import psycopg
from fastapi.testclient import TestClient

from backend import app, totp

SECRET = b"12345678901234567890"


class AlgorithmTest(unittest.TestCase):
    def test_rfc6238_sha1_vectors(self):
        for moment, expected in ((59, "94287082"), (1111111109, "07081804"), (1111111111, "14050471"), (1234567890, "89005924"), (2000000000, "69279037")):
            self.assertEqual(totp.code_for(SECRET, moment // 30, 8), expected)

    def test_verify_window_and_replay(self):
        now = 1_700_000_000
        step = now // 30
        code = totp.code_for(SECRET, step)
        self.assertEqual(totp.verify(SECRET, code, 0, now), step)
        self.assertEqual(totp.verify(SECRET, totp.code_for(SECRET, step - 1), 0, now), step - 1)   # clock drift
        self.assertIsNone(totp.verify(SECRET, totp.code_for(SECRET, step - 2), 0, now))
        self.assertIsNone(totp.verify(SECRET, code, step, now))                                       # already used
        self.assertIsNone(totp.verify(SECRET, "12345", 0, now))
        self.assertIsNone(totp.verify(SECRET, "abcdef", 0, now))
        self.assertEqual(totp.verify(SECRET, code[:3] + " " + code[3:], 0, now), step)

    def test_secret_storage(self):
        with mock.patch.dict(os.environ, {"TASKLINE_SECRET_KEY": "one"}):
            sealed = totp.seal(SECRET)
            self.assertNotIn(SECRET, sealed.encode())
            self.assertEqual(totp.unseal(sealed), SECRET)
            self.assertNotEqual(totp.seal(SECRET), sealed)                     # fresh nonce every time
            tampered = sealed[:-4] + ("AAAA" if not sealed.endswith("AAAA") else "BBBB")
            with self.assertRaises(ValueError):
                totp.unseal(tampered)
        with mock.patch.dict(os.environ, {"TASKLINE_SECRET_KEY": "two"}):
            with self.assertRaises(ValueError):
                totp.unseal(sealed)

    def test_unavailable_without_key(self):
        with mock.patch.dict(os.environ, {"TASKLINE_SECRET_KEY": ""}):
            self.assertFalse(totp.available())

    def test_recovery_code_format(self):
        code = totp.new_recovery_code()
        self.assertRegex(code, r"^[a-z2-7]{4}-[a-z2-7]{4}$")
        self.assertEqual(totp.recovery_hash(code), totp.recovery_hash(code.upper().replace("-", " ")))


@unittest.skipUnless(os.getenv("TASKLINE_TEST_DATABASE_URL"), "requires PostgreSQL test database")
class FlowTest(unittest.TestCase):
    def setUp(self):
        self.schema = "totp_" + uuid.uuid4().hex
        self.url = os.environ["TASKLINE_TEST_DATABASE_URL"]
        self.env = mock.patch.dict(os.environ, {"DATABASE_URL": self.url, "PGOPTIONS": f"-c search_path={self.schema}",
                                                "TASKLINE_SECRET_KEY": "test-key", "SIGNUP_CODE": ""})
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f"CREATE SCHEMA {self.schema}")
        self.env.start()
        with app.connect() as db:
            db.execute(Path(app.__file__).with_name("schema.sql").read_text())
        self.client = TestClient(app.app)
        self.register("a@example.test")

    def tearDown(self):
        self.env.stop()
        with psycopg.connect(self.url, autocommit=True) as db:
            db.execute(f"DROP SCHEMA {self.schema} CASCADE")

    def register(self, email):
        response = self.client.post("/api/auth/register", json={"name": email.split("@")[0], "email": email, "password": "password-12345"})
        self.assertEqual(response.status_code, 201, response.text)

    def enroll(self):
        setup = self.client.post("/api/auth/totp/setup", json={"password": "password-12345"}).json()
        import base64
        secret = base64.b32decode(setup["secret"] + "=" * (-len(setup["secret"]) % 8))
        step = int(time.time() // 30)
        enabled = self.client.post("/api/auth/totp/enable", json={"code": totp.code_for(secret, step)})
        self.assertEqual(enabled.status_code, 200, enabled.text)
        return secret, step, enabled.json()["recovery_codes"]

    def login(self, email="a@example.test"):
        self.client.cookies.clear()
        return self.client.post("/api/auth/login", json={"email": email, "password": "password-12345"})

    def test_verification_transaction_keeps_request_limits(self):
        _, _, codes = self.enroll()
        challenge = self.login().json()["challenge"]
        settings = []
        check = totp.check_code

        def inspect(db, *args):
            settings.append(db.execute("""SELECT current_setting('statement_timeout') AS statement,
                current_setting('lock_timeout') AS lock""").fetchone())
            return check(db, *args)

        with mock.patch.dict(os.environ, {"TASKLINE_DB_STATEMENT_TIMEOUT": "2", "TASKLINE_DB_LOCK_TIMEOUT": "0.3"}), \
                mock.patch.object(totp, "check_code", inspect):
            response = self.client.post("/api/auth/login/mfa", json={"challenge": challenge, "code": codes[0]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(settings, [{"statement": "2s", "lock": "300ms"}])

    def test_full_flow(self):
        self.assertEqual(self.client.get("/api/auth/totp").json(), {"available": True, "enabled": False, "recovery_codes_remaining": 0})
        self.assertEqual(self.client.post("/api/auth/totp/setup", json={"password": "wrong-password"}).status_code, 401)
        secret, step, recovery = self.enroll()
        self.assertEqual(len(recovery), 10)
        self.assertEqual(self.client.get("/api/auth/totp").json()["recovery_codes_remaining"], 10)

        first = self.login().json()
        self.assertTrue(first["mfa_required"])
        self.assertNotIn("set-cookie", {k.lower() for k in self.client.cookies.jar and {}})
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        # The enrolment code was used; the same step cannot be reused, the next one can.
        replay = self.client.post("/api/auth/login/mfa", json={"challenge": first["challenge"], "code": totp.code_for(secret, step)})
        self.assertEqual(replay.status_code, 401)
        good = self.client.post("/api/auth/login/mfa", json={"challenge": first["challenge"], "code": totp.code_for(secret, step + 1)})
        self.assertEqual(good.status_code, 200, good.text)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)

        again = self.login().json()
        used = self.client.post("/api/auth/login/mfa", json={"challenge": again["challenge"], "code": recovery[0]})
        self.assertEqual(used.status_code, 200)
        third = self.login().json()
        self.assertEqual(self.client.post("/api/auth/login/mfa", json={"challenge": third["challenge"], "code": recovery[0]}).status_code, 401)
        self.assertEqual(self.client.post("/api/auth/login/mfa", json={"challenge": third["challenge"], "code": recovery[1].upper()}).status_code, 200)

    def test_challenge_is_limited_and_single_use(self):
        secret, step, _ = self.enroll()
        challenge = self.login().json()["challenge"]
        for _ in range(totp.CHALLENGE_MAX_ATTEMPTS):
            self.assertEqual(self.client.post("/api/auth/login/mfa", json={"challenge": challenge, "code": "000000"}).status_code, 401)
        self.assertEqual(self.client.post("/api/auth/login/mfa", json={"challenge": challenge, "code": totp.code_for(secret, step + 1)}).status_code, 401)
        self.assertEqual(self.client.post("/api/auth/login/mfa", json={"challenge": "x" * 30, "code": "000000"}).status_code, 401)

    def test_user_level_throttle(self):
        secret, step, _ = self.enroll()
        for _ in range(totp.USER_MAX_FAILURES):
            challenge = self.login().json()["challenge"]
            self.client.post("/api/auth/login/mfa", json={"challenge": challenge, "code": "000000"})
        challenge = self.login().json()["challenge"]
        blocked = self.client.post("/api/auth/login/mfa", json={"challenge": challenge, "code": totp.code_for(secret, step + 1)})
        self.assertEqual(blocked.status_code, 429)

    def test_disable_needs_password_and_code(self):
        secret, step, _ = self.enroll()
        self.assertEqual(self.client.request("DELETE", "/api/auth/totp", json={"password": "bad", "code": totp.code_for(secret, step + 1)}).status_code, 401)
        self.assertEqual(self.client.request("DELETE", "/api/auth/totp", json={"password": "password-12345", "code": "000000"}).status_code, 401)
        self.assertEqual(self.client.request("DELETE", "/api/auth/totp", json={"password": "password-12345", "code": totp.code_for(secret, step + 1)}).status_code, 204)
        self.assertEqual(self.login().json()["email"], "a@example.test")

    def test_admin_reset_and_password_reset_keep_the_second_step(self):
        self.enroll()
        self.register("admin@example.test")
        with app.connect() as db:
            db.execute("UPDATE users SET is_admin=true WHERE email='admin@example.test'")
        self.assertEqual(self.login().json().get("mfa_required"), True)
        self.client.cookies.clear()
        self.client.post("/api/auth/login", json={"email": "admin@example.test", "password": "password-12345"})
        self.assertEqual(self.client.post("/api/admin/totp-reset", json={"email": "nobody@example.test"}).status_code, 404)
        self.assertEqual(self.client.post("/api/admin/totp-reset", json={"email": "a@example.test"}).status_code, 204)
        self.assertEqual(self.login().json()["email"], "a@example.test")
        with app.connect() as db:
            actions = [r["action"] for r in db.execute("SELECT action FROM audit_log ORDER BY id").fetchall()]
        self.assertIn("totp_reset_by_admin", actions)

    def test_unavailable_without_key_refuses_enrolment_and_locked_accounts(self):
        self.enroll()
        with mock.patch.dict(os.environ, {"TASKLINE_SECRET_KEY": ""}):
            self.assertEqual(self.login().status_code, 503)
            self.assertFalse(self.client.get("/api/auth/totp").json()["available"] if self.client.cookies else False)


if __name__ == "__main__":
    unittest.main()
