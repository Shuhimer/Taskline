"""Project member directory adapter.

A configured factory returns an object with synchronous search and resolve methods.
See docs/internal-directory.md for the extension contract.
"""
import importlib
import os

from fastapi import HTTPException

PAGE_SIZE = 50


class LocalDirectory:
    """Search registered Taskline accounts without provisioning new identities."""

    def search(self, db, *, query, department, cursor):
        if department:
            return {"people": [], "departments": [], "next_cursor": None}
        if cursor and (not cursor.isascii() or not cursor.isdecimal() or len(cursor) > 19 or int(cursor) > 9223372036854775807):
            raise HTTPException(422, "Invalid directory cursor.")
        after = int(cursor) if cursor else 0
        rows = db.execute("""SELECT id,name,email FROM users WHERE id>%s
            AND (strpos(lower(name),lower(%s))>0 OR strpos(lower(email),lower(%s))>0)
            ORDER BY id LIMIT %s""", (after, query, query, PAGE_SIZE + 1)).fetchall()
        return {"people": [{"key": f"local:{row['id']}", "name": row['name'], "email": row['email']} for row in rows[:PAGE_SIZE]],
                "departments": [], "next_cursor": str(rows[PAGE_SIZE - 1]['id']) if len(rows) > PAGE_SIZE else None}

    def resolve(self, db, *, key):
        if not key.startswith('local:'):
            return None
        ident = key[6:]
        if not ident.isascii() or not ident.isdecimal() or len(ident) > 19 or not 0 < int(ident) <= 9223372036854775807:
            return None
        row = db.execute("SELECT id,name FROM users WHERE id=%s", (int(ident),)).fetchone()
        return {"user_id": row['id']} if row else None


def load_provider():
    """Load and validate configuration at startup; do not silently fall back."""
    spec = os.getenv('TASKLINE_DIRECTORY_PROVIDER', '').strip()
    if not spec:
        return LocalDirectory()
    module_name, separator, factory_name = spec.partition(':')
    if not separator or not module_name or not factory_name or ':' in factory_name:
        raise RuntimeError('TASKLINE_DIRECTORY_PROVIDER must be module:factory')
    try:
        factory = getattr(importlib.import_module(module_name), factory_name)
        provider = factory()
    except Exception as error:
        raise RuntimeError('Unable to initialize TASKLINE_DIRECTORY_PROVIDER') from error
    if not callable(getattr(provider, 'search', None)) or not callable(getattr(provider, 'resolve', None)):
        raise RuntimeError('Directory provider must implement search and resolve')
    return provider
