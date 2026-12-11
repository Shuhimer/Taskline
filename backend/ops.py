"""Operational helpers: audit log, sign-in throttling, request metrics and logging."""
import json
import logging
import os
import time
from collections import defaultdict

from fastapi import HTTPException, Request

LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_MAX_FAILURES = 5
IP_MAX_FAILURES = 30
REGISTER_MAX_PER_HOUR = 10

request_log = logging.getLogger("taskline.request")


def audit(db, actor_id, action, *, project_id=None, target_user_id=None, **detail):
    db.execute("INSERT INTO audit_log(actor_id,action,project_id,target_user_id,detail) VALUES(%s,%s,%s,%s,%s::jsonb)",
               (actor_id, action, project_id, target_user_id, json.dumps(detail)))


def client_ip(request: Request):
    # Only trust forwarding headers when a reverse proxy is known to set them.
    if os.getenv("TASKLINE_TRUST_PROXY", "").lower() == "true":
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        if forwarded:
            return forwarded
    return request.client.host if request.client else "unknown"


def _failures(db, kind, identity):
    return db.execute("""SELECT count(*) AS n FROM auth_attempts WHERE kind=%s AND identity=%s AND NOT success
        AND created_at > now() - make_interval(secs => %s)""", (kind, identity, LOGIN_WINDOW_SECONDS)).fetchone()["n"]


def check_login_allowed(db, email, ip):
    if _failures(db, "login", email.lower()) >= LOGIN_MAX_FAILURES or _failures(db, "login-ip", ip) >= IP_MAX_FAILURES:
        raise HTTPException(429, "Too many sign-in attempts. Try again in 15 minutes.", headers={"Retry-After": str(LOGIN_WINDOW_SECONDS)})


def record_login(db, email, ip, success):
    db.execute("INSERT INTO auth_attempts(kind,identity,success) VALUES('login',%s,%s),('login-ip',%s,%s)", (email.lower(), success, ip, success))
    if success:
        db.execute("DELETE FROM auth_attempts WHERE kind='login' AND identity=%s", (email.lower(),))


def check_register_allowed(db, ip):
    recent = db.execute("SELECT count(*) AS n FROM auth_attempts WHERE kind='register' AND identity=%s AND created_at > now() - interval '1 hour'", (ip,)).fetchone()["n"]
    if recent >= REGISTER_MAX_PER_HOUR:
        raise HTTPException(429, "Too many sign-up attempts. Try again later.", headers={"Retry-After": "3600"})
    db.execute("INSERT INTO auth_attempts(kind,identity,success) VALUES('register',%s,true)", (ip,))


def purge(db):
    db.execute("DELETE FROM auth_attempts WHERE created_at < now() - interval '1 day'")
    db.execute("DELETE FROM password_resets WHERE expires_at < now() - interval '1 day'")
    db.execute("DELETE FROM notification_deliveries WHERE status<>'pending' AND created_at < now() - interval '14 days'")
    db.execute("DELETE FROM notifications WHERE created_at < now() - interval '90 days'")
    db.execute("DELETE FROM audit_log WHERE created_at < now() - interval '2 years'")
    db.execute("DELETE FROM project_revisions r WHERE NOT EXISTS (SELECT 1 FROM projects p WHERE p.id=r.project_id)")


class Metrics:
    BUCKETS = (0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)

    def __init__(self):
        self.requests = defaultdict(int)
        self.buckets = defaultdict(int)
        self.sum = 0.0
        self.count = 0

    def observe(self, method, route, status, seconds):
        self.requests[(method, route, status)] += 1
        self.sum += seconds
        self.count += 1
        for bound in self.BUCKETS:
            if seconds <= bound:
                self.buckets[bound] += 1

    def render(self, extra=()):
        lines = ["# TYPE taskline_http_requests_total counter"]
        for (method, route, status), n in sorted(self.requests.items()):
            lines.append(f'taskline_http_requests_total{{method="{method}",route="{route}",status="{status}"}} {n}')
        lines.append("# TYPE taskline_http_request_seconds histogram")
        for bound in self.BUCKETS:
            lines.append(f'taskline_http_request_seconds_bucket{{le="{bound}"}} {self.buckets[bound]}')
        lines += [f'taskline_http_request_seconds_bucket{{le="+Inf"}} {self.count}',
                  f"taskline_http_request_seconds_sum {self.sum:.6f}", f"taskline_http_request_seconds_count {self.count}"]
        for name, value in extra:
            lines += [f"# TYPE {name} gauge", f"{name} {value}"]
        return "\n".join(lines) + "\n"


metrics = Metrics()


async def observe_requests(request: Request, call_next):
    started = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        elapsed = time.perf_counter() - started
        route = getattr(request.scope.get("route"), "path", None) or "unmatched"
        metrics.observe(request.method, route, status, elapsed)
        if os.getenv("TASKLINE_JSON_LOGS", "").lower() == "true":
            request_log.info(json.dumps({"method": request.method, "route": route, "status": status, "ms": round(elapsed * 1000, 1)}))
