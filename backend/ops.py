"""Operational helpers: audit log, sign-in throttling, request metrics and logging."""
import json
import logging
import os
import re
import time
import uuid
from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar

from fastapi import HTTPException, Request

LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_MAX_FAILURES = 5
IP_MAX_FAILURES = 30
REGISTER_MAX_PER_HOUR = 10

# True while an HTTP request is handled, also in the worker threads it uses. Background jobs never see it.
in_request = ContextVar("taskline_in_request", default=False)

request_log = logging.getLogger("taskline.request")
STARTED = time.monotonic()
_beat_written = {}
HEARTBEAT_WRITE_SECONDS = 60
# The last in-process loop starts after 60 seconds (deadline reminders).
RESTART_GRACE_SECONDS = 90


def _milliseconds(name, default):
    try:
        return max(0, int(float(os.getenv(name) or default) * 1000))
    except ValueError:
        return default * 1000


@contextmanager
def limited(connection):
    """Bound how long one statement of a request may run or wait for a lock, so it cannot hold up everyone else.

    The limits end with the transaction. That keeps them off pooled connections later used by background jobs."""
    with connection as db:
        db.execute("SELECT set_config('statement_timeout',%s,true), set_config('lock_timeout',%s,true)",
                   (str(_milliseconds("TASKLINE_DB_STATEMENT_TIMEOUT", 30)), str(_milliseconds("TASKLINE_DB_LOCK_TIMEOUT", 10))))
        yield db


def beat(connect, name, interval, error=None):
    """Record that a background loop ran (or failed). Successes are written at most once a minute per loop."""
    now = time.monotonic()
    if error is None and now - _beat_written.get(name, -HEARTBEAT_WRITE_SECONDS) < HEARTBEAT_WRITE_SECONDS:
        return
    _beat_written[name] = now
    with connect() as db:
        if error is None:
            db.execute("""INSERT INTO job_heartbeats(name,interval_seconds,last_success_at) VALUES(%s,%s,now())
                ON CONFLICT (name) DO UPDATE SET interval_seconds=EXCLUDED.interval_seconds, last_success_at=now(), updated_at=now()""", (name, interval))
        else:
            db.execute("""INSERT INTO job_heartbeats(name,interval_seconds,last_error,last_error_at) VALUES(%s,%s,%s,now())
                ON CONFLICT (name) DO UPDATE SET last_error=EXCLUDED.last_error, last_error_at=now(), updated_at=now()""", (name, interval, error[:200]))


JOBS = {"cleanup": 3600, "deadline_reminders": 3600, "notification_delivery": 15, "recurring_scheduler": 60}


def _flag(name, default=""):
    return os.getenv(name, default).strip().lower() == "true"


def optional_jobs():
    """Jobs that exist only when their feature is configured. They show in the status but never fail readiness:
    the document worker runs in its own container, and a stalled overview queue should not take the API down."""
    jobs = {}
    documents = _flag("TASKLINE_DOCUMENTS_ENABLED")
    if documents or _flag("TASKLINE_ATTACHMENTS_EXTERNAL"):
        jobs["document_worker"] = 60
    if documents and _flag("TASKLINE_WIKI_API_FALLBACK", "true") and os.getenv("OPENAI_MODEL", "").strip():
        jobs["overview_generation"] = 60
    if _flag("TASKLINE_BACKUP_ENABLED"):
        jobs["backup"] = 43200  # daily, written by scripts/backup-job; late after 36 hours
    return jobs


def job_status(db):
    """Per job: seconds since the last success and whether that is overdue (three intervals, at least five minutes)."""
    rows = {r["name"]: r for r in db.execute("SELECT name,interval_seconds,last_error,last_error_at,last_success_at,details,"
                                             "extract(epoch FROM now()-last_success_at) AS age FROM job_heartbeats").fetchall()}
    result = {}
    optional = optional_jobs()
    uptime = time.monotonic() - STARTED
    for name, interval in {**JOBS, **optional}.items():
        row = rows.get(name)
        limit = max(3 * interval, 300)
        if row is None or row["age"] is None:
            ok = uptime < max(limit, 600)  # not reported yet: fine during start-up only
            age = None
        else:
            age = float(row["age"])
            ok = age <= limit or (name in JOBS and uptime < RESTART_GRACE_SECONDS)
        if name == "backup" and row and row["last_error"]:
            ok = False  # A failed run needs attention even if the previous snapshot is recent.
        result[name] = {"ok": ok, "critical": name not in optional, "age_seconds": None if age is None else round(age), "interval_seconds": interval,
                        "last_error": row["last_error"] if row else None,
                        "last_error_at": row["last_error_at"] if row else None}
        if name == "backup" and row:
            result[name].update(last_success_at=row["last_success_at"], details=row["details"])
    return result


def background_problems(db):
    """Backlogs and failures shown in the status panel and exported as metrics."""
    deliveries = db.execute("""SELECT count(*) FILTER (WHERE status='pending') AS pending,
        count(*) FILTER (WHERE status='pending' AND claim_token IS NOT NULL AND next_attempt_at>now()) AS leased,
        count(*) FILTER (WHERE status='pending' AND attempts>0 AND claim_token IS NULL) AS retrying,
        extract(epoch FROM now()-min(created_at) FILTER (WHERE status='pending'))::bigint AS oldest_seconds,
        count(*) FILTER (WHERE status='failed' AND coalesce(failed_at,created_at) > now() - interval '24 hours') AS failed_24h FROM notification_deliveries""").fetchone()
    # Waiting for an open task or an archived project is intended, not an error.
    rules = db.execute("""SELECT count(*) AS n FROM recurring_rules WHERE last_error NOT IN ('previous_open','project_archived')
        AND (enabled OR last_error='schedule_invalid')""").fetchone()["n"]
    return {"deliveries": deliveries, "recurring_rules_with_errors": rules}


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


def retention_days(name, default, minimum):
    """Retention from the environment; invalid or too-small values fall back to the default / minimum."""
    try:
        return max(int(os.getenv(name, default)), minimum)
    except ValueError:
        return default


def purge(db):
    db.execute("DELETE FROM auth_attempts WHERE created_at < now() - interval '1 day'")
    db.execute("DELETE FROM password_resets WHERE expires_at < now() - interval '1 day'")
    db.execute("DELETE FROM notification_deliveries WHERE status<>'pending' AND coalesce(failed_at,created_at) < now() - interval '14 days'")
    db.execute("DELETE FROM notifications WHERE created_at < now() - make_interval(days=>%s)", (retention_days("TASKLINE_NOTIFICATION_RETENTION_DAYS", 90, 1),))
    db.execute("DELETE FROM audit_log WHERE created_at < now() - make_interval(days=>%s)", (retention_days("TASKLINE_AUDIT_RETENTION_DAYS", 730, 30),))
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
            lines.append(f"# TYPE {name} gauge")
            # A dict holds one value per background job.
            lines += [f'{name}{{job="{job}"}} {n}' for job, n in value.items()] if isinstance(value, dict) else [f"{name} {value}"]
        return "\n".join(lines) + "\n"


metrics = Metrics()


async def observe_requests(request: Request, call_next):
    started = time.perf_counter()
    status = 500
    supplied = request.headers.get("x-request-id", "")
    request_id = supplied if re.fullmatch(r"[A-Za-z0-9._-]{8,64}", supplied) else uuid.uuid4().hex
    in_request.set(True)
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        elapsed = time.perf_counter() - started
        route = getattr(request.scope.get("route"), "path", None) or "unmatched"
        metrics.observe(request.method, route, status, elapsed)
        if os.getenv("TASKLINE_JSON_LOGS", "").lower() == "true":
            request_log.info(json.dumps({"id": request_id, "method": request.method, "route": route, "status": status, "ms": round(elapsed * 1000, 1)}))
