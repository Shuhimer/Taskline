"""Optional delivery of in-app notifications by webhook (Slack-compatible) and e-mail.

Each user may configure one webhook and one e-mail channel. A trigger queues one delivery per notification and
channel; a background worker sends them with retries. Nothing is sent unless the operator enabled the feature
(`TASKLINE_NOTIFY_WEBHOOKS`, `TASKLINE_SMTP_HOST`)."""
import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor, wait
import ipaddress
import json
import logging
import os
import smtplib
import socket
import ssl
import time
from email.message import EmailMessage
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

KINDS = ("assigned", "comment", "mention", "status_changed", "request_created", "overdue", "due_soon", "agent_reply", "recurring_failed")
RETRY_SECONDS = (60, 300, 1800, 7200)   # delays after the 1st..4th failed attempt; the 5th failure is final
LEASE_SECONDS = 180
POLL_SECONDS = 15
BATCH = 20
PER_CHANNEL = 3   # at most this many per pass, so one slow address cannot fill a batch
SENDERS = 5
STOP_WAIT_SECONDS = 8   # Docker allows ten seconds before it kills the process
TEST_INTERVAL_SECONDS = 10
_last_test = {}

LABELS = {
    "assigned": "was assigned to you",
    "comment": "has a new comment",
    "mention": "You were mentioned",
    "status_changed": "changed status",
    "request_created": "New request",
    "overdue": "is overdue",
    "due_soon": "is due soon",
    "agent_reply": "The AI agent finished answering",
    "recurring_failed": "recurring rule could not create its tasks",
}


def webhooks_enabled():
    return os.getenv("TASKLINE_NOTIFY_WEBHOOKS", "").lower() == "true"


def email_enabled():
    return bool(os.getenv("TASKLINE_SMTP_HOST"))


def available():
    return {"webhook": webhooks_enabled(), "email": email_enabled()}


class ChannelInput(BaseModel):
    model_config = {"extra": "forbid"}
    target: Annotated[str | None, Field(max_length=500)] = None
    enabled: bool = True
    kinds: Annotated[list[Literal[KINDS]], Field(max_length=len(KINDS))] = []


# ---- webhook target validation and delivery -------------------------------------------------------------------

def allow_private():
    return os.getenv("TASKLINE_WEBHOOK_ALLOW_PRIVATE", "").lower() == "true"


def public_address(address):
    ip = ipaddress.ip_address(address)
    return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified)


def resolve_target(url):
    """Validate a webhook URL and return (scheme, host, port, path, ip). Raises ValueError with a safe message."""
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.hostname or parts.username or parts.password:
        raise ValueError("Enter a full https:// webhook address.")
    if parts.scheme == "http" and not allow_private():
        raise ValueError("Enter a full https:// webhook address.")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)
    except OSError:
        raise ValueError("The webhook address could not be resolved.") from None
    addresses = [info[4][0] for info in infos]
    if not addresses or (not allow_private() and not all(public_address(a) for a in addresses)):
        raise ValueError("The webhook address must be a public internet host.")
    path = (parts.path or "/") + ("?" + parts.query if parts.query else "")
    return parts.scheme, parts.hostname, port, path, addresses[0]


def post_webhook(url, payload, timeout=5, *, delivery_key=None):
    """POST JSON without following redirects, connecting to the address that was validated."""
    scheme, host, port, path, ip = resolve_target(url)
    body = json.dumps(payload).encode()
    sock = socket.create_connection((ip, port), timeout=timeout)
    try:
        if scheme == "https":
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
        sock.settimeout(timeout)
        host_header = host if port in (80, 443) else f"{host}:{port}"
        key_header = f"Idempotency-Key: {delivery_key}\r\n" if delivery_key else ""
        sock.sendall((f"POST {path} HTTP/1.1\r\nHost: {host_header}\r\nContent-Type: application/json\r\n"
                      f"{key_header}Content-Length: {len(body)}\r\nConnection: close\r\nUser-Agent: Taskline\r\n\r\n").encode() + body)
        status_line = b""
        deadline = time.monotonic() + 2 * timeout
        while b"\r\n" not in status_line and len(status_line) < 512:
            if time.monotonic() > deadline:
                raise RuntimeError("The webhook took too long to answer.")
            chunk = sock.recv(256)
            if not chunk:
                break
            status_line += chunk
    finally:
        sock.close()
    try:
        status = int(status_line.split(b" ", 2)[1])
    except (IndexError, ValueError):
        raise RuntimeError("The webhook returned an invalid response.") from None
    if not 200 <= status < 300:
        raise RuntimeError(f"The webhook answered HTTP {status}.")


def send_email(to, subject, text, *, delivery_key=None):
    host = os.environ["TASKLINE_SMTP_HOST"]
    security = os.getenv("TASKLINE_SMTP_SECURITY", "starttls").lower()
    port = int(os.getenv("TASKLINE_SMTP_PORT", "465" if security == "ssl" else "587"))
    message = EmailMessage()
    message["From"] = os.getenv("TASKLINE_SMTP_FROM") or os.getenv("TASKLINE_SMTP_USER") or "taskline@localhost"
    message["To"] = to
    message["Subject"] = subject
    if delivery_key:
        message["Message-ID"] = f"<{delivery_key}@taskline.invalid>"
    message.set_content(text)
    client = smtplib.SMTP_SSL(host, port, timeout=10) if security == "ssl" else smtplib.SMTP(host, port, timeout=10)
    with client:
        if security == "starttls":
            client.starttls(context=ssl.create_default_context())
        if os.getenv("TASKLINE_SMTP_USER"):
            client.login(os.environ["TASKLINE_SMTP_USER"], os.getenv("TASKLINE_SMTP_PASSWORD", ""))
        client.send_message(message)


def compose(kind, title, project_id, task_id, body=""):
    """(subject, text) for one notification. Only the task title and a link are included, never descriptions."""
    label = LABELS.get(kind, kind)
    subject = f"[Taskline] {title}: {label}" if title and kind not in ("mention", "request_created", "agent_reply") else f"[Taskline] {label}" + (f": {title}" if title else "")
    link = ""
    base = os.getenv("TASKLINE_PUBLIC_URL", "").rstrip("/")
    if base and project_id:
        link = f"{base}/projects/{project_id}" + (f"?task={task_id}" if task_id else "")
    text = subject + ("\n" + link if link else "")
    return subject, text


def deliver(channel, user_email, notification):
    subject, text = compose(notification["kind"], notification["title"], notification["project_id"], notification["task_id"])
    if channel["kind"] == "webhook":
        if not webhooks_enabled():
            raise RuntimeError("Webhook delivery is disabled.")
        post_webhook(channel["target"], {"text": text}, delivery_key=notification.get("delivery_key"))
    else:
        if not email_enabled():
            raise RuntimeError("E-mail delivery is disabled.")
        send_email(user_email, subject, text, delivery_key=notification.get("delivery_key"))


# ---- queue worker ----------------------------------------------------------------------------------------------

def claim(db):
    """Lease due deliveries so a crashed worker's rows come back after LEASE_SECONDS."""
    return db.execute("""
        WITH due AS (
            SELECT id FROM notification_deliveries WHERE status='pending' AND next_attempt_at <= now() AND id IN (
                SELECT id FROM (SELECT id, row_number() OVER (PARTITION BY channel_id ORDER BY next_attempt_at, id) AS place
                    FROM notification_deliveries WHERE status='pending' AND next_attempt_at <= now()) ranked WHERE place <= %s)
            ORDER BY next_attempt_at, id LIMIT %s FOR UPDATE SKIP LOCKED)
        UPDATE notification_deliveries d SET attempts=d.attempts+1, claim_token=gen_random_uuid(),
            delivery_key=coalesce(d.delivery_key,gen_random_uuid()), next_attempt_at=now()+make_interval(secs=>%s)
        FROM due WHERE d.id=due.id
        RETURNING d.id, d.attempts, d.claim_token, d.notification_id, d.channel_id""", (PER_CHANNEL, BATCH, LEASE_SECONDS)).fetchall()


def renew(connect, items):
    """Keep slow sends and queued items leased. A completed or reclaimed row has a different token."""
    with connect() as db:
        db.execute("""UPDATE notification_deliveries SET next_attempt_at=clock_timestamp()+make_interval(secs=>%s)
            WHERE id=ANY(%s) AND claim_token=ANY(%s) AND status='pending' AND next_attempt_at>clock_timestamp()""",
                   (LEASE_SECONDS, [item["id"] for item in items], [item["claim_token"] for item in items]))


def process(connect, item):
    """Send one claimed delivery. No database connection is held while the network call runs."""
    with connect() as db:
        # Check ownership again just before sending. A stalled worker can resume
        # after another instance has already reclaimed and delivered the message.
        row = db.execute("""UPDATE notification_deliveries d SET next_attempt_at=clock_timestamp()+make_interval(secs=>%s)
            FROM notifications n, notification_channels c JOIN users u ON u.id=c.user_id
            WHERE d.id=%s AND d.claim_token=%s AND d.attempts=%s AND d.status='pending' AND d.next_attempt_at>clock_timestamp()
                AND d.notification_id=n.id AND d.channel_id=c.id
            RETURNING d.delivery_key,n.kind,n.title,n.project_id,n.task_id, c.kind AS channel_kind, c.target, u.email,
                c.enabled AND (n.kind NOT IN ('overdue','due_soon') OR EXISTS (
                    SELECT 1 FROM tasks t JOIN projects p ON p.id=t.project_id AND p.archived_at IS NULL
                    WHERE t.id=n.task_id AND t.project_id=n.project_id AND t.task_kind='task'
                      AND t.assignee_id=n.user_id AND t.status='doing'
                      AND NOT EXISTS (SELECT 1 FROM tasks child WHERE child.parent_id=t.id)
                      AND ((n.kind='overdue' AND t.due_date<current_date) OR
                           (n.kind='due_soon' AND t.due_date BETWEEN current_date AND current_date+1))
                )) AS enabled""",
            (LEASE_SECONDS, item["id"], item["claim_token"], item["attempts"])).fetchone()
    if row is None:
        return
    status, error, delay = "sent", None, 0
    if not row["enabled"]:
        status = "skipped"
    else:
        try:
            deliver({"kind": row["channel_kind"], "target": row["target"]}, row["email"], row)
        except Exception as failure:  # noqa: BLE001 - any delivery error is recorded and retried
            error = str(failure)[:200] if isinstance(failure, (RuntimeError, ValueError)) else type(failure).__name__
            if item["attempts"] > len(RETRY_SECONDS):
                status = "failed"
            else:
                status, delay = "pending", RETRY_SECONDS[item["attempts"] - 1]
    with connect() as db:
        db.execute("""UPDATE notification_deliveries SET status=%s, last_error=%s, next_attempt_at=now()+make_interval(secs=>%s),
                claim_token=NULL, failed_at=CASE WHEN %s THEN now() END
            WHERE id=%s AND claim_token=%s AND attempts=%s AND status='pending'""",
            (status, error, delay, status == "failed", item["id"], item["claim_token"], item["attempts"]))


def release(connect, items):
    """Hand back claimed deliveries that were never tried, without using up an attempt."""
    with connect() as db:
        for item in items:
            db.execute("""UPDATE notification_deliveries SET attempts=attempts-1, next_attempt_at=now(), claim_token=NULL
                WHERE id=%s AND claim_token=%s AND status='pending'""", (item["id"], item["claim_token"]))


def run_once(connect, stopping=None):
    if not (webhooks_enabled() or email_enabled()):
        return 0
    with connect() as db:
        items = claim(db)
    channels = {}
    for item in sorted(items, key=lambda item: item["id"]):
        channels.setdefault(item["channel_id"], []).append(item)

    failed = threading.Event()

    def send(queue):
        for index, item in enumerate(queue):
            if stopping is not None and stopping.is_set():
                release(connect, queue[index:])
                return
            try:
                process(connect, item)
            except Exception:  # the lease brings it back; other deliveries continue
                failed.set()
                logging.getLogger(__name__).exception("Could not process notification delivery %s", item["id"])

    # One channel is handled by one sender, in order; different channels do not wait for each other.
    if channels:
        with ThreadPoolExecutor(max_workers=min(SENDERS, len(channels)), thread_name_prefix="notify") as senders:
            futures = [senders.submit(send, queue) for queue in channels.values()]
            while wait(futures, timeout=LEASE_SECONDS / 3).not_done:
                try:
                    renew(connect, items)
                except Exception:
                    failed.set()
                    logging.getLogger(__name__).exception("Could not renew notification leases")
            for future in futures:
                future.result()
    if failed.is_set():
        raise RuntimeError("Notification processing failed")
    return len(items)


def purge(db):
    db.execute("DELETE FROM notification_deliveries WHERE status<>'pending' AND coalesce(failed_at,created_at) < now() - interval '14 days'")


async def delivery_loop(connect, beat=None):
    stopping = threading.Event()
    await asyncio.sleep(20)
    while True:
        handled = 0
        try:
            pass_ = asyncio.ensure_future(asyncio.to_thread(run_once, connect, stopping))
            try:
                handled = await asyncio.shield(pass_)
            except asyncio.CancelledError:
                # Let messages already on the wire record their result, or they would be sent again after a restart.
                stopping.set()
                await asyncio.wait({pass_}, timeout=STOP_WAIT_SECONDS)
                raise
            if beat:
                await asyncio.to_thread(beat, "notification_delivery", POLL_SECONDS)
        except Exception:
            logging.getLogger(__name__).exception("Failed to deliver external notifications")
            if beat:
                await asyncio.to_thread(beat, "notification_delivery", POLL_SECONDS, "failed")
        if not handled:  # keep going while there is a backlog
            await asyncio.sleep(POLL_SECONDS)


# ---- account API -----------------------------------------------------------------------------------------------

def mask(url):
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.hostname}/…{url[-4:]}"


def router_for(main):
    router = APIRouter(tags=["Notifications"])
    User = main.User

    def view(row):
        return {"kind": row["kind"], "enabled": row["enabled"], "kinds": row["kinds"],
                "target": mask(row["target"]) if row["kind"] == "webhook" and row["target"] else None}

    @router.get("/api/notification-channels")
    def list_channels(user: User):
        with main.connect() as db:
            rows = db.execute("SELECT kind,target,enabled,kinds FROM notification_channels WHERE user_id=%s ORDER BY kind", (user["id"],)).fetchall()
        return {"available": available(), "channels": [view(r) for r in rows]}

    @router.put("/api/notification-channels/{kind}")
    def save_channel(kind: Literal["webhook", "email"], data: ChannelInput, user: User):
        if not available()[kind]:
            raise HTTPException(404, "This notification channel is not enabled on this server.")
        with main.connect() as db:
            existing = db.execute("SELECT target FROM notification_channels WHERE user_id=%s AND kind=%s", (user["id"], kind)).fetchone()
            target = None
            if kind == "webhook":
                target = (data.target or "").strip() or (existing and existing["target"])
                if not target:
                    raise HTTPException(422, "Enter a full https:// webhook address.")
                if data.target:
                    try:
                        resolve_target(target)
                    except ValueError as failure:
                        raise HTTPException(422, str(failure)) from None
            row = db.execute("""INSERT INTO notification_channels(user_id,kind,target,enabled,kinds) VALUES(%s,%s,%s,%s,%s)
                ON CONFLICT (user_id,kind) DO UPDATE SET target=EXCLUDED.target, enabled=EXCLUDED.enabled, kinds=EXCLUDED.kinds
                RETURNING kind,target,enabled,kinds""", (user["id"], kind, target, data.enabled, sorted(set(data.kinds)))).fetchone()
            main.ops.audit(db, user["id"], "notification_channel_saved", target_user_id=user["id"], channel=kind, enabled=data.enabled)
        return view(row)

    @router.delete("/api/notification-channels/{kind}", status_code=204)
    def delete_channel(kind: Literal["webhook", "email"], user: User):
        with main.connect() as db:
            if db.execute("DELETE FROM notification_channels WHERE user_id=%s AND kind=%s", (user["id"], kind)).rowcount:
                main.ops.audit(db, user["id"], "notification_channel_deleted", target_user_id=user["id"], channel=kind)

    @router.post("/api/notification-channels/{kind}/test")
    def test_channel(kind: Literal["webhook", "email"], user: User):
        if not available()[kind]:
            raise HTTPException(404, "This notification channel is not enabled on this server.")
        key = (user["id"], kind)
        if time.monotonic() - _last_test.get(key, -TEST_INTERVAL_SECONDS) < TEST_INTERVAL_SECONDS:
            raise HTTPException(429, "Wait a few seconds before sending another test.")
        _last_test[key] = time.monotonic()
        with main.connect() as db:
            channel = db.execute("SELECT kind,target FROM notification_channels WHERE user_id=%s AND kind=%s", (user["id"], kind)).fetchone()
            email = db.execute("SELECT email FROM users WHERE id=%s", (user["id"],)).fetchone()["email"]
        if channel is None:
            raise HTTPException(404, "Save the channel before sending a test.")
        try:
            deliver(channel, email, {"kind": "mention", "title": "Test notification", "project_id": None, "task_id": None})
        except (RuntimeError, ValueError) as failure:
            return {"ok": False, "error": str(failure)[:200]}
        except Exception as failure:  # noqa: BLE001
            return {"ok": False, "error": type(failure).__name__}
        return {"ok": True}

    return router
