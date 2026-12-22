"""Health, sign-up, sign-in, SSO, session and API token routes."""
from fastapi.responses import JSONResponse
from fastapi import HTTPException
from fastapi import Request
from fastapi import Response
from fastapi.responses import RedirectResponse
from psycopg.errors import UniqueViolation
import logging
import os
import re
import secrets
from fastapi import APIRouter
import httpx

EXPORTS = ['auth_config', 'health', 'issue_token', 'login', 'logout', 'me', 'register', 'revoke_token', 'sso_callback', 'sso_start', 'token_status']


def router_for(main):
    router = APIRouter()
    @router.get("/api/health")
    def health():
        with main.connect() as db:
            db.execute("SELECT 1")
        return {"status": "ok"}


    @router.get("/api/health/ready")
    def ready():
        """Database reachable and every background loop reporting; for load balancers and orchestrators."""
        with main.connect() as db:
            jobs = main.ops.job_status(db)
        healthy = all(job["ok"] for job in jobs.values() if job["critical"])
        body = {"status": "ok" if healthy else "degraded", "jobs": {name: job["ok"] for name, job in jobs.items()},
                "warnings": sorted(name for name, job in jobs.items() if not job["ok"] and not job["critical"])}
        return body if healthy else JSONResponse(body, status_code=503)


    @router.get("/api/auth/config")
    def auth_config():
        return {"auth_mode": main.sso.auth_mode(), "signup_code_required": bool(os.getenv("SIGNUP_CODE"))}


    @router.post("/api/auth/register", status_code=201)
    def register(data: main.Registration, response: Response, request: Request):
        if main.sso.auth_mode() != "local":
            raise HTTPException(404, "Local sign-in is unavailable.")
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", data.email):
            raise HTTPException(422, "Please check the email address.")
        signup_code = os.getenv("SIGNUP_CODE")
        if signup_code and not secrets.compare_digest(signup_code.encode(), data.signup_code.encode()):
            raise HTTPException(403, "The signup code is invalid.")
        salt = secrets.token_bytes(16)
        stored = salt.hex() + ":" + main.password_digest(data.password, salt)
        with main.connect() as db:
            main.ops.check_register_allowed(db, main.ops.client_ip(request))
        try:
            with main.connect() as db:
                user = db.execute(
                    "INSERT INTO users (name, email, password_hash) VALUES (%s, %s, %s) RETURNING id, name, email, can_create, is_admin, is_viewer",
                    (data.name, data.email, stored),
                ).fetchone()
                main.start_session(db, response, user["id"])
        except UniqueViolation:
            raise HTTPException(409, "This email address is already registered.") from None
        return user


    @router.post("/api/auth/login")
    def login(data: main.Credentials, response: Response, request: Request):
        if main.sso.auth_mode() != "local":
            raise HTTPException(404, "Local sign-in is unavailable.")
        ip = main.ops.client_ip(request)
        with main.connect() as db:
            main.ops.check_login_allowed(db, data.email, ip)
        with main.connect() as db:
            user = db.execute(
                "SELECT id, name, email, password_hash, can_create, is_admin, is_viewer FROM users WHERE email = %s", (data.email,)
            ).fetchone()
            stored = user.pop("password_hash", None) if user else None
            salt, digest = stored.split(":") if stored else ("00" * 16, "0" * 128)
            matches = secrets.compare_digest(main.password_digest(data.password, bytes.fromhex(salt)), digest)
            if user is None or not stored or not matches:
                main.ops.record_login(db, data.email, ip, False)
                db.commit()
                raise HTTPException(401, "Please check your email address or password.")
            main.ops.record_login(db, data.email, ip, True)
            if main.totp.enabled_for(db, user["id"]):
                if not main.totp.available():
                    raise HTTPException(503, "Two-step verification needs TASKLINE_SECRET_KEY to be configured.")
                return {"mfa_required": True, "challenge": main.totp.start_challenge(db, user["id"])}
            main.start_session(db, response, user["id"])
        return user


    @router.get("/api/auth/sso/start")
    async def sso_start(request: Request):
        provider = getattr(request.app.state, "sso_provider", None)
        if main.sso.auth_mode() == "local" or provider is None:
            raise HTTPException(404, "SSO is unavailable.")
        try:
            return await provider.start(request)
        except Exception:
            logging.getLogger(__name__).exception("SSO authorization failed")
            raise HTTPException(502, "SSO authorization failed.") from None


    @router.get("/api/auth/sso/callback")
    async def sso_callback(request: Request):
        provider = getattr(request.app.state, "sso_provider", None)
        if main.sso.auth_mode() == "local" or provider is None:
            raise HTTPException(404, "SSO is unavailable.")
        try:
            profile = await provider.callback(request)
        except Exception:
            logging.getLogger(__name__).warning("SSO callback rejected")
            raise HTTPException(401, "SSO sign-in failed.") from None
        response = RedirectResponse(url="/", status_code=303, headers={"Cache-Control": "no-store"})
        with main.connect() as db:
            user = main.identities.resolve_identity(db, profile["issuer"], profile["subject"], profile["name"], profile["email"])
            main.start_session(db, response, user["id"])
        return response


    @router.get("/api/auth/me")
    def me(user: main.User):
        return user


    @router.post("/api/auth/logout", status_code=204)
    def logout(request: Request):
        token = request.cookies.get(main.COOKIE)
        if token:
            if "authorization" in request.headers:
                raise HTTPException(401, "Please sign in with a browser session.")
            with main.connect() as db:
                db.execute("DELETE FROM sessions WHERE token_hash = %s", (main.token_digest(token),))
        response = Response(status_code=204)
        response.delete_cookie(main.COOKIE)
        return response


    @router.get("/api/auth/token")
    def token_status(user: main.SessionUser, response: Response):
        with main.connect() as db:
            token = db.execute(
                "SELECT expires_at, scope, allowed_tools FROM api_tokens WHERE user_id = %s AND expires_at > now()",
                (user["id"],),
            ).fetchone()
        response.headers["Cache-Control"] = "no-store"
        return token or {"expires_at": None, "scope": None, "allowed_tools": None}


    @router.post("/api/auth/token", status_code=201)
    def issue_token(data: main.TokenRequest, user: main.SessionUser, response: Response, request: Request):
        allowed_tools = list(dict.fromkeys(data.allowed_tools)) if data.allowed_tools is not None else None
        if allowed_tools is not None:
            tools = main.available_tools(request.app, user)
        token = "tl_" + secrets.token_urlsafe(32)
        with main.connect() as db:
            if allowed_tools is not None:
                current = db.execute("SELECT scope,allowed_tools FROM api_tokens WHERE user_id=%s AND expires_at>now()",
                                     (user["id"],)).fetchone()
                previous = set(current["allowed_tools"] or []) if current and current["scope"] == data.scope else set()
                if any(name not in previous and (name not in tools or (data.scope == "read" and tools[name][1] != "GET"))
                       for name in allowed_tools):
                    raise HTTPException(422, "Choose available tools that match the token scope.")
            saved = db.execute(
                """INSERT INTO api_tokens (user_id, token_hash, scope, allowed_tools) VALUES (%s, %s, %s, %s)
                ON CONFLICT (user_id) DO UPDATE SET
                    token_hash = EXCLUDED.token_hash, expires_at = EXCLUDED.expires_at,
                    scope = EXCLUDED.scope, allowed_tools = EXCLUDED.allowed_tools
                RETURNING expires_at, scope, allowed_tools""",
                (user["id"], main.token_digest(token), data.scope, allowed_tools),
            ).fetchone()
        response.headers["Cache-Control"] = "no-store"
        return {"token": token, **saved}


    @router.post("/api/auth/token/test")
    async def test_token(user: main.SessionUser, response: Response, request: Request):
        token = request.headers.get("x-taskline-test-token", "")
        if not re.fullmatch(r"Bearer tl_[A-Za-z0-9_-]{43}", token):
            raise HTTPException(400, "Send the issued API token.")
        with main.connect() as db:
            owner = db.execute("SELECT 1 FROM api_tokens WHERE user_id=%s AND token_hash=%s AND expires_at>now()",
                               (user["id"], main.token_digest(token[7:]))).fetchone()
        if not owner:
            raise HTTPException(403, "This API token has expired or was replaced.")
        headers = {"Authorization": token, "Accept-Language": request.headers.get("accept-language", "en")}
        transport = httpx.ASGITransport(app=request.app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://taskline", headers=headers) as client:
            result = await client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        if not result.is_success:
            raise HTTPException(502, "Taskline MCP discovery failed.")
        tools = result.json().get("result", {}).get("tools")
        if not isinstance(tools, list):
            raise HTTPException(502, "Taskline MCP discovery failed.")
        response.headers["Cache-Control"] = "no-store"
        return {"tools": [item["name"] for item in tools]}


    @router.delete("/api/auth/token", status_code=204)
    def revoke_token(user: main.SessionUser):
        with main.connect() as db:
            db.execute("DELETE FROM api_tokens WHERE user_id = %s", (user["id"],))

    main.__dict__.update({name: value for name, value in locals().items() if name in EXPORTS})
    return router
