"""Shared tool contracts for the built-in assistant and external MCP clients."""
import json

DESCRIPTIONS = {
    "projects": "List accessible projects and their IDs. Start here to choose a project.",
    "project_workspace": "Read project members, tags and the task tree. Tasks are paged in groups of 25; use offset and task_count.",
    "project_capabilities": "Check the caller's role, permitted operations and roster availability. Pass task_id for task-specific actions.",
    "transfer_destinations": "List destination project IDs and names eligible for moving tasks from this project.",
    "update_project_fields": "Project administrators: change only supplied project fields. Omitted name, description and public_intake stay unchanged.",
    "search_tasks": "Find tasks by title, ID, state, assignee, parent, tag or due dates. For closed work set include_closed or an explicit closed status. Use offset and limit for paging.",
    "get_task_detail": "Read one task by project and ID, including closed work and derived parent progress.",
    "create_task": "Create a task in the project. Provide body.title; optionally set parent_id, dates, priority and tag_ids in body.",
    "change_task": "Change a task state: claim, release, complete, reject or reopen.",
    "import_tasks": "Create up to 500 tasks in one transaction. Optional depth creates a hierarchy in input order.",
    "preview_task_transfer": "Read the proposed subtree transfer impact, including affected tasks and relationships. Makes no changes.",
    "transfer_tasks": "Move the selected subtrees to another editable project. Inspect preview_task_transfer for requeued tasks and removed links first.",
    "preview_owner_transfer": "Check the proposed new owner's eligibility and resulting roles. Makes no changes.",
    "transfer_owner": "Owner or system administrator: transfer project ownership to an existing member. See preview_owner_transfer for the role changes.",
    "edit_task_text": "Replace both task title and description. Read the task first to preserve any unchanged field.",
    "schedule_task": "Set planned start and due date together. Read current dates first; omitted dates can clear existing values.",
    "reassign_task": "Project administrator: reassign an in-progress leaf task to a project member.",
    "delete_task": "Project administrator: permanently delete a completed or rejected leaf task.",
    "set_progress": "Update progress for an in-progress leaf task in increments of ten; parent progress is derived.",
    "delete_project_tag": "Project administrator: delete a project tag and remove it from every linked task.",
    "reset_roster_month": "Set every day in the specified month inactive for the member across their projects. The month query is required.",
    "roster_membership": "Enable or disable work schedule management for this person across projects.",
    "toggle_roster_batch": "Toggle each selected member and day's availability. Repeating this operation reverses it.",
    "administrator_permission": "System administrator: grant or revoke system administrator privileges for a registered account.",
    "creation_permission": "System administrator: grant or revoke project creation permission for a registered account.",
}


def resolve_call(entry, arguments):
    definition, _, path = entry
    schema = definition["function"]["parameters"]
    if not isinstance(arguments, dict) or arguments.keys() - schema["properties"].keys():
        raise ValueError("Unknown or invalid tool arguments.")
    if set(schema["required"]) - arguments.keys():
        raise ValueError("Missing required tool arguments.")
    query = dict(arguments)
    for part in path.split("/"):
        if part.startswith("{") and part.endswith("}"):
            value = query.pop(part[1:-1])
            if type(value) is not int or value < 1:
                raise ValueError("Path IDs must be positive integers.")
            path = path.replace(part, str(value))
    body = query.pop("body", None)
    offset = 0
    if definition["function"]["name"] == "project_workspace":
        offset = query.pop("offset", 0)
        if type(offset) is not int or offset < 0:
            raise ValueError("offset must be a nonnegative integer.")
    return path, {k: v for k, v in query.items() if v is not None}, body, offset


def bounded_tool_text(output):
    text = json.dumps(output, ensure_ascii=False)
    if len(text) <= 50000:
        return text
    return json.dumps({"result_too_large": True, "characters": len(text),
                       "guidance": "Request a smaller search_tasks page or get_task_detail for a known ID. Do not repeat a mutation to retrieve its output."})
