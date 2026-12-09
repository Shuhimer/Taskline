"""Administrator-issued, single-use password reset links; no mail server is required."""
import hashlib
import secrets

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

RESET_HOURS = 1


class ResetIssue(BaseModel):
    model_config = {"extra": "forbid"}
    email: str = Field(min_length=3, max_length=254)


class ResetRedeem(BaseModel):
    model_config = {"extra": "forbid"}
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=8, max_length=128)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def router_for(main):
    router = APIRouter(tags=["Accounts"])
    User = main.User

    @router.post("/api/admin/password-resets", status_code=201)
    def issue_reset(data: ResetIssue, user: User):
        if not user["is_admin"]:
            raise HTTPException(403, "System administrator access is required.")
        if main.sso.auth_mode() != "local":
            raise HTTPException(404, "Local sign-in is unavailable.")
        with main.connect() as db:
            target = db.execute("SELECT id,name FROM users WHERE email=%s AND password_hash IS NOT NULL", (data.email.strip().lower(),)).fetchone()
            if not target:
                raise HTTPException(404, "The registered account was not found.")
            token = secrets.token_urlsafe(32)
            db.execute("DELETE FROM password_resets WHERE user_id=%s AND used_at IS NULL", (target["id"],))
            expires = db.execute("""INSERT INTO password_resets(user_id,token_hash,created_by,expires_at)
                VALUES(%s,%s,%s,now()+make_interval(hours => %s)) RETURNING expires_at""",
                (target["id"], digest(token), user["id"], RESET_HOURS)).fetchone()["expires_at"]
            main.ops.audit(db, user["id"], "password_reset_issued", target_user_id=target["id"])
        return {"name": target["name"], "path": "/reset-password?token=" + token, "expires_at": expires}

    @router.post("/api/auth/password-reset", status_code=204)
    def redeem_reset(data: ResetRedeem, request: Request):
        ip = main.ops.client_ip(request)
        with main.connect() as db:
            main.ops.check_login_allowed(db, "reset:" + ip, ip)
        with main.connect() as db:
            row = db.execute("""SELECT r.id,r.user_id FROM password_resets r WHERE r.token_hash=%s AND r.used_at IS NULL AND r.expires_at > now()
                FOR UPDATE""", (digest(data.token),)).fetchone()
            if not row:
                main.ops.record_login(db, "reset:" + ip, ip, False)
                db.commit()
                raise HTTPException(400, "The reset link is invalid or has expired.")
            salt = secrets.token_bytes(16)
            stored = salt.hex() + ":" + main.password_digest(data.password, salt)
            db.execute("UPDATE users SET password_hash=%s WHERE id=%s", (stored, row["user_id"]))
            db.execute("UPDATE password_resets SET used_at=now() WHERE id=%s", (row["id"],))
            db.execute("DELETE FROM sessions WHERE user_id=%s", (row["user_id"],))
            main.ops.audit(db, row["user_id"], "password_reset_completed", target_user_id=row["user_id"])

    return router
