"""Project roles and the task-visibility rule shared by REST, MCP and the assistant.

Stored role values: ``admin`` (owner level), ``developer``, ``viewer`` and ``requester``.
A non-member reaching a public-intake project is a requester; an integrated viewer
(``users.is_viewer``) is a read-only viewer everywhere. Direct administrators of an
active ancestor have the effective ``admin`` role in active descendants.
"""
EDITOR_ROLES = ("admin", "developer")
MEMBER_ROLES = ("admin", "developer", "viewer", "requester")


def can_edit(role):
    return role in EDITOR_ROLES


def can_create_task(role):
    return role in ("admin", "developer", "requester")


def can_participate(role):
    """Comment and attach: everyone who can see a task except read-only viewers."""
    return role in ("admin", "developer", "requester")


def sees_all_tasks(role):
    return role != "requester"


def reads_internal_documents(role):
    """Roles that read developer-level project material."""
    return role in ("admin", "developer", "viewer")
