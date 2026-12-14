"""Shared visibility rules for authenticated project document reads."""
from fastapi import HTTPException


def read_project(db, project_id, user):
    if __package__:
        from .app import get_project
    else:
        from app import get_project
    # A storage fetch or model call may outlive a system administrator grant.
    actor = db.execute("SELECT id,is_admin FROM users WHERE id=%s", (user["id"],)).fetchone()
    if actor is None:
        raise HTTPException(404, "Project documents are unavailable.")
    project = get_project(db, project_id, actor)
    if not (project["documents_enabled"] or project["shared_documents_available"]):
        raise HTTPException(404, "Project documents are unavailable.")
    if project.get("requester_scope"):
        project["role"] = "requester"
    return project


def visible_sql(role, d="d"):
    """Build a predicate for a trusted table alias in an already scoped project."""
    if role == "admin":
        return "TRUE"
    if role in ("developer", "viewer"):
        return f"{d}.access_level IN ('everyone','developer')"
    if role == "requester":
        return (f"({d}.access_level='everyone' OR ({d}.access_level='developer' AND "
                f"{d}.shared_version_id={d}.current_version_id))")
    return "FALSE"
