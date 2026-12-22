"""Workspace-wide labels that group projects (shown as "project tags"; task tags live in project_tags)."""
import unicodedata
from typing import Annotated

from fastapi import APIRouter
from pydantic import AfterValidator, BaseModel, BeforeValidator, Field, StringConstraints

MAX_LABELS = 10


def normalize(value):
    return " ".join(unicodedata.normalize("NFC", value).split()) if isinstance(value, str) else value


def distinct(names):
    return list({name.lower(): name for name in reversed(names)}.values())[::-1]


LabelName = Annotated[str, BeforeValidator(normalize), StringConstraints(min_length=1, max_length=50)]
LabelNames = Annotated[list[LabelName], Field(max_length=MAX_LABELS), AfterValidator(distinct)]


class LabelsInput(BaseModel):
    model_config = {"extra": "forbid"}
    names: LabelNames


def project_labels(db, project_id):
    return db.execute("""SELECT l.id,l.name FROM project_label_links x JOIN project_labels l ON l.id=x.label_id
        WHERE x.project_id=%s ORDER BY lower(l.name),l.id""", (project_id,)).fetchall()


def replace_labels(db, project_id, names):
    """Attach exactly these labels. Existing names are reused regardless of case; unused labels are removed."""
    # One writer at a time, so a label is never removed as unused while another project attaches it.
    db.execute("SELECT pg_advisory_xact_lock(78516434)")
    db.execute("INSERT INTO project_labels(name) SELECT unnest(%s::text[]) ON CONFLICT (lower(name)) DO NOTHING", (names,))
    db.execute("""DELETE FROM project_label_links x USING project_labels l WHERE l.id=x.label_id AND x.project_id=%s
        AND NOT lower(l.name)=ANY(SELECT lower(n) FROM unnest(%s::text[]) n)""", (project_id, names))
    db.execute("""INSERT INTO project_label_links(project_id,label_id) SELECT %s,l.id FROM project_labels l
        WHERE lower(l.name)=ANY(SELECT lower(n) FROM unnest(%s::text[]) n) ON CONFLICT DO NOTHING""", (project_id, names))
    db.execute("DELETE FROM project_labels l WHERE NOT EXISTS (SELECT 1 FROM project_label_links x WHERE x.label_id=l.id)")
    return project_labels(db, project_id)


def router_for(main):
    router = APIRouter()

    @router.put("/api/projects/{project_id}/labels", tags=["Projects"], summary="Replace a project's tags")
    def set_project_labels(project_id: main.TaskId, data: LabelsInput, user: main.User):
        with main.connect() as db:
            main.require_manager(db, project_id, user)
            before = project_labels(db, project_id)
            labels = replace_labels(db, project_id, data.names)
            if labels != before:
                main.ops.audit(db, user["id"], "project_labels_changed", project_id=project_id,
                               labels=[label["name"] for label in labels])
            return labels

    return router
