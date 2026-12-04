"""Map verified external identities to stable Taskline users within the caller's transaction."""
import json
import re

from fastapi import HTTPException
from psycopg.errors import UniqueViolation


def _lock_identity(db, issuer, subject):
    if not all(isinstance(value, str) and value.strip() and len(value.encode()) <= 1024
               and "\x00" not in value for value in (issuer, subject)):
        raise HTTPException(422, "The identity provider returned an invalid identifier.")
    # Serialize first login, explicit account linking and directory provisioning for the same person.
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (json.dumps([issuer, subject]),))
    return db.execute("SELECT user_id FROM external_identities WHERE issuer=%s AND subject=%s",
                      (issuer, subject)).fetchone()


def link_identity(db, issuer, subject, user_id):
    """Bind an operator-verified identity. A conflicting binding requires manual review."""
    existing = _lock_identity(db, issuer, subject)
    if existing and existing["user_id"] == user_id:
        return
    if existing:
        raise HTTPException(409, "This identity already belongs to another account.")
    if not db.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (user_id,)).fetchone():
        raise HTTPException(404, "The registered account was not found.")
    try:
        db.execute("INSERT INTO external_identities(issuer,subject,user_id) VALUES(%s,%s,%s)",
                   (issuer, subject, user_id))
    except UniqueViolation:
        raise HTTPException(409, "This account already has an identity from this issuer.") from None


def resolve_identity(db, issuer, subject, name, email):
    existing = _lock_identity(db, issuer, subject)
    name = name.strip() if isinstance(name, str) else ""
    email = email.strip().lower() if isinstance(email, str) else ""
    if (not name or len(name) > 120 or len(email) > 254 or "\x00" in name + email
            or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email)):
        raise HTTPException(422, "The identity provider returned an invalid name or email.")
    try:
        if existing:
            return db.execute("""UPDATE users SET name=%s,email=%s WHERE id=%s
                                 RETURNING id,name,email,is_admin,can_create""",
                              (name, email, existing["user_id"])).fetchone()
        user = db.execute("""INSERT INTO users(name,email) VALUES(%s,%s)
                             RETURNING id,name,email,is_admin,can_create""", (name, email)).fetchone()
    except UniqueViolation:
        raise HTTPException(409, "This email is already in use. Ask an administrator to verify the account mapping.") from None
    db.execute("INSERT INTO external_identities(issuer,subject,user_id) VALUES(%s,%s,%s)",
               (issuer, subject, user["id"]))
    return user
