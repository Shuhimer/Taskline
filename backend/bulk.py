"""Apply one change to many tasks at once, all or nothing."""
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator

MAX_TASKS = 200
ACTIONS = ("claim", "release", "complete", "reject", "reopen", "assign", "tag", "untag", "due_date")
EXPORTS = ["BulkInput", "bulk_change"]


class BulkInput(BaseModel):
    model_config = {"extra": "forbid"}
    task_ids: Annotated[list[Annotated[int, Field(ge=1)]], Field(min_length=1, max_length=MAX_TASKS)]
    action: Literal[ACTIONS]
    user_id: Annotated[int, Field(ge=1)] | None = None
    tag_id: Annotated[int, Field(ge=1)] | None = None
    due_date: date | None = None

    @model_validator(mode="after")
    def needs_parameters(self):
        if self.action == "assign" and self.user_id is None:
            raise ValueError("Select a member assigned to the project.")
        if self.action in ("tag", "untag") and self.tag_id is None:
            raise ValueError("Select a task tag.")
        self.task_ids = list(dict.fromkeys(self.task_ids))
        return self


def router_for(main):
    router = APIRouter(tags=["Tasks"])

    def apply(db, project_id, task_id, data, user):
        if data.action in ("claim", "release", "complete", "reject", "reopen"):
            main.change_task_in(db, project_id, task_id, data.action, user)
        elif data.action == "assign":
            main.reassign_in(db, project_id, task_id, data.user_id, user)
        elif data.action in ("tag", "untag"):
            main.tag_in(db, project_id, task_id, data.tag_id, user, remove=data.action == "untag")
        else:
            task = main.get_task(db, project_id, task_id)
            if task["task_kind"] == "group":
                raise HTTPException(409, "Groups cannot have a schedule or priority.")
            if main.has_children(db, project_id, task_id):
                raise HTTPException(409, "Only leaf tasks have their own due date.")
            row = db.execute("SELECT planned_start FROM tasks WHERE id=%s", (task_id,)).fetchone()
            if data.due_date and row["planned_start"] and row["planned_start"] > data.due_date:
                raise HTTPException(422, "The due date must be on or after the planned start date.")
            db.execute("UPDATE tasks SET due_date=%s WHERE id=%s", (data.due_date, task_id))

    @router.post("/api/projects/{project_id}/tasks/bulk")
    def bulk_change(project_id: main.TaskId, data: BulkInput, request: Request, user: main.User):
        failures = []
        with main.connect() as db:
            if data.action == "assign":
                main.require_manager(db, project_id, user)
            else:
                main.require_task_editor(db, project_id, user)
            for task_id in data.task_ids:
                try:
                    with db.transaction():  # a savepoint, so one refusal does not poison the rest of the check
                        apply(db, project_id, task_id, data, user)
                except HTTPException as refusal:
                    failures.append((task_id, refusal.detail))
            if failures:
                db.rollback()
            else:
                main.refresh_due_dates(db, project_id)
        if failures:
            lang = main.language(request.headers.get("accept-language"))
            return JSONResponse(status_code=409, content={
                "detail": main.translate("Some tasks could not be changed, so nothing was changed.", lang),
                "failures": [{"task_id": task_id, "reason": main.translate(reason, lang)} for task_id, reason in failures]})
        return {"changed": len(data.task_ids)}

    main.__dict__.update({name: value for name, value in locals().items() if name in EXPORTS})
    main.__dict__["BulkInput"] = BulkInput
    return router
