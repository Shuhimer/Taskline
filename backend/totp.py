"""Optional two-step verification (TOTP, RFC 6238) for local password accounts.

Needs `TASKLINE_SECRET_KEY`, which protects the stored authenticator secrets. Only standard-library primitives are used."""
import base64
import hashlib
import hmac
import os
import secrets
import struct
import time
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

STEP_SECONDS = 30
DIGITS = 6
WINDOW = 1                  # accept the previous and next code to tolerate clock drift
CHALLENGE_MINUTES = 5
CHALLENGE_MAX_ATTEMPTS = 5
USER_MAX_FAILURES = 10      # wrong second-step codes per user per 15 minutes
RECOVERY_CODES = 10
ISSUER = "Taskline"


def secret_key():
    value = os.getenv("TASKLINE_SECRET_KEY", "")
    return hashlib.sha256(b"taskline-totp|" + value.encode()).digest() if value else None


def available():
    return secret_key() is not None


# ---- RFC 4226 / 6238 -------------------------------------------------------------------------------------------

def code_for(secret, step, digits=DIGITS):
    digest = hmac.new(secret, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 10 ** digits
    return str(number).zfill(digits)


def verify(secret, code, last_step=0, now=None, digits=DIGITS):
    """Return the matching time step, or None. A step at or before `last_step` is refused so a code works once."""
    code = "".join(code.split())
    if not code.isdigit() or len(code) != digits:
        return None
    current = int((time.time() if now is None else now) // STEP_SECONDS)
    for step in range(current - WINDOW, current + WINDOW + 1):
        if step > last_step and hmac.compare_digest(code_for(secret, step, digits), code):
            return step
    return None


def provisioning_uri(secret, account):
    label = quote(f"{ISSUER}:{account}")
    return f"otpauth://totp/{label}?secret={base64.b32encode(secret).decode().rstrip('=')}&issuer={ISSUER}&digits={DIGITS}&period={STEP_SECONDS}"


# ---- storage: the authenticator secret is encrypted with a keystream derived from TASKLINE_SECRET_KEY ----------------

def seal(secret):
    key = secret_key()
    nonce = os.urandom(16)
    stream = hmac.new(key, b"enc" + nonce, hashlib.sha256).digest()
    ciphertext = bytes(a ^ b for a, b in zip(secret, stream))
    tag = hmac.new(key, b"mac" + nonce + ciphertext, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(nonce + ciphertext + tag).decode()


def unseal(text):
    key = secret_key()
    raw = base64.urlsafe_b64decode(text.encode())
    nonce, ciphertext, tag = raw[:16], raw[16:-32], raw[-32:]
    if not hmac.compare_digest(tag, hmac.new(key, b"mac" + nonce + ciphertext, hashlib.sha256).digest()):
        raise ValueError("The stored authenticator secret cannot be read with this TASKLINE_SECRET_KEY.")
    stream = hmac.new(key, b"enc" + nonce, hashlib.sha256).digest()
    return bytes(a ^ b for a, b in zip(ciphertext, stream))


def new_recovery_code():
    raw = base64.b32encode(secrets.token_bytes(5)).decode().lower()
    return raw[:4] + "-" + raw[4:8]


def recovery_hash(code):
    return hashlib.sha256(("recovery|" + "".join(c for c in code.lower() if c.isalnum())).encode()).hexdigest()


class PasswordInput(BaseModel):
    model_config = {"extra": "forbid"}
    password: Annotated[str, Field(min_length=1, max_length=128)]


class CodeInput(BaseModel):
    model_config = {"extra": "forbid"}
    code: Annotated[str, Field(min_length=6, max_length=40)]


class DisableInput(PasswordInput):
    code: Annotated[str, Field(min_length=6, max_length=40)]


class MfaLogin(BaseModel):
    model_config = {"extra": "forbid"}
    challenge: Annotated[str, Field(min_length=20, max_length=200)]
    code: Annotated[str, Field(min_length=6, max_length=40)]


class ResetInput(BaseModel):
    model_config = {"extra": "forbid"}
    email: Annotated[str, Field(min_length=3, max_length=254)]


# ---- shared with the sign-in route -----------------------------------------------------------------------------

def enabled_for(db, user_id):
    return db.execute("SELECT 1 FROM user_totp WHERE user_id=%s AND enabled", (user_id,)).fetchone() is not None


def start_challenge(db, user_id):
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM mfa_challenges WHERE expires_at <= now()")
    db.execute("INSERT INTO mfa_challenges(token_hash,user_id,expires_at) VALUES(%s,%s,now()+make_interval(mins=>%s))",
               (hashlib.sha256(token.encode()).hexdigest(), user_id, CHALLENGE_MINUTES))
    return token


def check_code(db, user_id, code):
    """Verify a TOTP or recovery code for sign-in or sensitive changes; consumes it. Raises on failure."""
    if not available():
        raise HTTPException(503, "Two-step verification needs TASKLINE_SECRET_KEY to be configured.")
    failures = db.execute("""SELECT count(*) AS n FROM auth_attempts WHERE kind='mfa' AND identity=%s AND NOT success
        AND created_at > now() - interval '15 minutes'""", (str(user_id),)).fetchone()["n"]
    if failures >= USER_MAX_FAILURES:
        raise HTTPException(429, "Too many sign-in attempts. Try again in 15 minutes.")
    row = db.execute("SELECT secret_enc,last_step FROM user_totp WHERE user_id=%s AND enabled FOR UPDATE", (user_id,)).fetchone()
    if row is None:
        raise HTTPException(401, "The verification code is not valid.")
    try:
        secret = unseal(row["secret_enc"])
    except ValueError:
        raise HTTPException(503, "Two-step verification needs TASKLINE_SECRET_KEY to be configured.") from None
    step = verify(secret, code, row["last_step"])
    if step is not None:
        db.execute("UPDATE user_totp SET last_step=%s WHERE user_id=%s", (step, user_id))
        return "totp"
    if db.execute("UPDATE user_recovery_codes SET used_at=now() WHERE user_id=%s AND code_hash=%s AND used_at IS NULL",
                  (user_id, recovery_hash(code))).rowcount:
        return "recovery"
    db.execute("INSERT INTO auth_attempts(kind,identity,success) VALUES('mfa',%s,false)", (str(user_id),))
    db.commit()
    raise HTTPException(401, "The verification code is not valid.")


def router_for(main):
    router = APIRouter(tags=["Accounts"])
    User = main.User
    SessionUser = main.SessionUser

    def local_only():
        if main.sso.auth_mode() != "local":
            raise HTTPException(404, "Local sign-in is unavailable.")
        if not available():
            raise HTTPException(404, "Two-step verification is not enabled on this server.")

    def check_password(db, user, password):
        row = db.execute("SELECT password_hash FROM users WHERE id=%s", (user["id"],)).fetchone()
        stored = row["password_hash"] if row else None
        salt, digest = stored.split(":") if stored else ("00" * 16, "0" * 128)
        if not (stored and hmac.compare_digest(main.password_digest(password, bytes.fromhex(salt)), digest)):
            raise HTTPException(401, "Please check your email address or password.")

    @router.get("/api/auth/totp")
    def totp_status(user: SessionUser):
        with main.connect() as db:
            row = db.execute("SELECT enabled FROM user_totp WHERE user_id=%s", (user["id"],)).fetchone()
            left = db.execute("SELECT count(*) AS n FROM user_recovery_codes WHERE user_id=%s AND used_at IS NULL", (user["id"],)).fetchone()["n"]
        return {"available": available() and main.sso.auth_mode() == "local", "enabled": bool(row and row["enabled"]), "recovery_codes_remaining": left}

    @router.post("/api/auth/totp/setup")
    def totp_setup(data: PasswordInput, user: SessionUser):
        local_only()
        with main.connect() as db:
            check_password(db, user, data.password)
            if enabled_for(db, user["id"]):
                raise HTTPException(409, "Two-step verification is already on.")
            secret = secrets.token_bytes(20)
            db.execute("""INSERT INTO user_totp(user_id,secret_enc,enabled,last_step) VALUES(%s,%s,false,0)
                ON CONFLICT (user_id) DO UPDATE SET secret_enc=EXCLUDED.secret_enc, enabled=false, last_step=0""", (user["id"], seal(secret)))
        return {"secret": base64.b32encode(secret).decode().rstrip("="), "uri": provisioning_uri(secret, user["email"])}

    @router.post("/api/auth/totp/enable")
    def totp_enable(data: CodeInput, user: SessionUser):
        local_only()
        with main.connect() as db:
            row = db.execute("SELECT secret_enc FROM user_totp WHERE user_id=%s AND NOT enabled FOR UPDATE", (user["id"],)).fetchone()
            if row is None:
                raise HTTPException(409, "Start the setup first.")
            step = verify(unseal(row["secret_enc"]), data.code)
            if step is None:
                raise HTTPException(401, "The verification code is not valid.")
            codes = [new_recovery_code() for _ in range(RECOVERY_CODES)]
            db.execute("UPDATE user_totp SET enabled=true, last_step=%s WHERE user_id=%s", (step, user["id"]))
            db.execute("DELETE FROM user_recovery_codes WHERE user_id=%s", (user["id"],))
            for code in codes:
                db.execute("INSERT INTO user_recovery_codes(user_id,code_hash) VALUES(%s,%s)", (user["id"], recovery_hash(code)))
            main.ops.audit(db, user["id"], "totp_enabled", target_user_id=user["id"])
        return {"recovery_codes": codes}

    @router.delete("/api/auth/totp", status_code=204)
    def totp_disable(data: DisableInput, user: SessionUser):
        local_only()
        with main.connect() as db:
            check_password(db, user, data.password)
            check_code(db, user["id"], data.code)
            db.execute("DELETE FROM user_totp WHERE user_id=%s", (user["id"],))
            db.execute("DELETE FROM user_recovery_codes WHERE user_id=%s", (user["id"],))
            main.ops.audit(db, user["id"], "totp_disabled", target_user_id=user["id"])

    @router.post("/api/auth/login/mfa")
    def login_mfa(data: MfaLogin, response: Response, request: Request):
        if main.sso.auth_mode() != "local":
            raise HTTPException(404, "Local sign-in is unavailable.")
        digest = hashlib.sha256(data.challenge.encode()).hexdigest()
        with main.connect() as db:
            challenge = db.execute("""UPDATE mfa_challenges SET attempts=attempts+1 WHERE token_hash=%s AND expires_at > now()
                RETURNING user_id, attempts""", (digest,)).fetchone()
            if challenge is None or challenge["attempts"] > CHALLENGE_MAX_ATTEMPTS:
                db.execute("DELETE FROM mfa_challenges WHERE token_hash=%s", (digest,))
                db.commit()
                raise HTTPException(401, "The sign-in expired. Enter your password again.")
        # Persist the attempt even if verification fails. Start a new limited
        # transaction because both PostgreSQL timeouts are transaction-local.
        with main.connect() as db:
            kind = check_code(db, challenge["user_id"], data.code)
            user = db.execute("SELECT id, name, email, can_create, is_admin, is_viewer FROM users WHERE id=%s", (challenge["user_id"],)).fetchone()
            db.execute("DELETE FROM mfa_challenges WHERE token_hash=%s", (digest,))
            if kind == "recovery":
                main.ops.audit(db, user["id"], "totp_recovery_code_used", target_user_id=user["id"])
            main.start_session(db, response, user["id"])
        return user

    @router.post("/api/admin/totp-reset", status_code=204)
    def totp_reset(data: ResetInput, user: User):
        if not user["is_admin"]:
            raise HTTPException(403, "System administrator access is required.")
        with main.connect() as db:
            target = db.execute("SELECT id FROM users WHERE email=%s", (data.email.strip().lower(),)).fetchone()
            if not target:
                raise HTTPException(404, "The registered account was not found.")
            db.execute("DELETE FROM user_totp WHERE user_id=%s", (target["id"],))
            db.execute("DELETE FROM user_recovery_codes WHERE user_id=%s", (target["id"],))
            main.ops.audit(db, user["id"], "totp_reset_by_admin", target_user_id=target["id"])

    return router
