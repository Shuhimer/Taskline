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


def replace_labels(db, project_id, names, user_id):
    """Reuse names only from accessible projects. Prefer this project's existing IDs."""
    # Serialize removal of the last link with reuse by another project.
    db.execute("SELECT pg_advisory_xact_lock(78516434)")
    if names:
        db.execute("""WITH requested AS (
                SELECT DISTINCT ON (lower(name)) name FROM unnest(%s::text[]) AS n(name)
            ), matched AS (
                SELECT n.name, existing.id FROM requested n LEFT JOIN LATERAL (
                    SELECT l.id FROM project_labels l JOIN project_label_links x ON x.label_id=l.id
                    WHERE lower(l.name)=lower(n.name) AND taskline_project_role(x.project_id,%s) IS NOT NULL
                    ORDER BY (x.project_id=%s) DESC,l.id LIMIT 1
                ) existing ON true
            ), created AS (
                INSERT INTO project_labels(name) SELECT name FROM matched WHERE id IS NULL RETURNING id
            )
            INSERT INTO project_label_links(project_id,label_id)
            SELECT %s,id FROM (SELECT id FROM matched WHERE id IS NOT NULL UNION ALL SELECT id FROM created) ids
            ON CONFLICT DO NOTHING""", (names, user_id, project_id, project_id))
    removed = db.execute("""DELETE FROM project_label_links x USING project_labels l
        WHERE l.id=x.label_id AND x.project_id=%s
        AND NOT lower(l.name)=ANY(SELECT lower(n) FROM unnest(%s::text[]) n)
        RETURNING x.label_id""", (project_id, names)).fetchall()
    if removed:
        db.execute("""DELETE FROM project_labels l WHERE l.id=ANY(%s) AND NOT EXISTS
            (SELECT FROM project_label_links x WHERE x.label_id=l.id)""", ([row["label_id"] for row in removed],))
    return project_labels(db, project_id)


def router_for(main):
    router = APIRouter()

    @router.put("/api/projects/{project_id}/labels", tags=["Projects"], summary="Replace a project's tags")
    def set_project_labels(project_id: main.TaskId, data: LabelsInput, user: main.User):
        with main.connect() as db:
            main.require_manager(db, project_id, user)
            before = project_labels(db, project_id)
            labels = replace_labels(db, project_id, data.names, user["id"])
            if labels != before:
                main.ops.audit(db, user["id"], "project_labels_changed", project_id=project_id,
                               labels=[label["name"] for label in labels])
            return labels

    return router
