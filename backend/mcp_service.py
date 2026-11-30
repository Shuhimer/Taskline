"""Stateless, JSON-response Streamable HTTP tools backed by Taskline REST handlers."""
import json

import httpx
from fastapi import Request
from fastapi.responses import JSONResponse, Response

try:
    from .locale_messages import language, translate
except ImportError:
    from locale_messages import language, translate

VERSIONS = ("2025-11-25", "2025-06-18")
DESCRIPTIONS = {
    "projects": "List accessible projects and their IDs. Start here to choose a project.",
    "project_workspace": "Read project members, tags and the task tree. Tasks are paged in groups of 25; use offset and task_count.",
    "create_task": "Create a task in the project. Provide body.title; optionally set parent_id, dates, priority and tag_ids in body.",
    "change_task": "Change a task state: claim, release, complete, reject or reopen.",
    "import_tasks": "Create up to 500 tasks in one transaction. Optional depth creates a hierarchy in input order.",
}


def reply(request_id, result):
    return JSONResponse({"jsonrpc": "2.0", "id": request_id, "result": result})


def rpc_error(request_id, code, message, status=200):
    return JSONResponse({"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}, status_code=status)


def external_tools(app, user, catalog):
    return {name: entry for name, entry in catalog(app, user, None, None).items()
            if (not entry[2].startswith("/api/auth/") or entry[2] == "/api/auth/me")
            and "/attachments" not in entry[2]}


async def call_tool(request, entry, name, arguments):
    definition, method, path = entry
    schema = definition["function"]["parameters"]
    if not isinstance(arguments, dict) or arguments.keys() - schema["properties"].keys():
        raise ValueError("Unknown or invalid tool arguments.")
    if set(schema["required"]) - arguments.keys():
        raise ValueError("Missing required tool arguments.")
    query = dict(arguments)
    for part in path.split("/"):
        if part.startswith("{"):
            value = query.pop(part[1:-1])
            if type(value) is not int or value <= 0:
                raise ValueError("Path IDs must be positive integers.")
            path = path.replace(part, str(value))
    body = query.pop("body", None)
    offset = query.pop("offset", 0)
    if type(offset) is not int or offset < 0:
        raise ValueError("offset must be a nonnegative integer.")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=request.app), base_url="http://taskline") as client:
        response = await client.request(method, path, params=query, json=body,
                                        headers={"Authorization": request.headers["authorization"],
                                                 "Accept-Language": request.headers.get("accept-language", "en")})
    output = response.json() if response.content else {"ok": True}
    if response.is_error:
        output = {"status": response.status_code, "detail": output}
    elif name == "project_workspace":
        tasks = output["tasks"]
        output.update(tasks=tasks[offset:offset+25], offset=offset, task_count=len(tasks))
    return {"content": [{"type": "text", "text": json.dumps(output, ensure_ascii=False)}], "isError": response.is_error}


async def handle(request: Request, user, catalog):
    lang = language(request.headers.get("accept-language"))

    def error(request_id, code, message, status=200):
        return rpc_error(request_id, code, translate(message, lang), status)

    # This endpoint is for server-to-server agents. Reject browser origins.
    if "origin" in request.headers:
        return error(None, -32600, "Browser origins are not supported.", 403)
    version = request.headers.get("mcp-protocol-version")
    if version and version not in VERSIONS:
        return error(None, -32600, "Unsupported MCP protocol version.", 400)
    try:
        msg = await request.json()
    except (ValueError, UnicodeError):
        return error(None, -32700, "Invalid JSON.", 400)
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return error(None, -32600, "Invalid JSON-RPC request.", 400)
    method = msg["method"]
    rid = msg.get("id")
    if "id" not in msg and method.startswith("notifications/"):
        return Response(status_code=202)
    if type(rid) not in (str, int):
        return error(None, -32600, "A request ID is required.", 400)
    params = msg.get("params", {})
    if not isinstance(params, dict):
        return error(rid, -32602, "Expected object params.")
    if method == "initialize":
        requested = params.get("protocolVersion")
        return reply(rid, {"protocolVersion": requested if requested in VERSIONS else VERSIONS[0],
                           "capabilities": {"tools": {}}, "serverInfo": {"name": "taskline", "version": "1.0"},
                           "instructions": translate("Start with projects, then project_workspace. Use project_id from the results. Mutating tools apply immediately.", lang)})
    if method == "ping":
        return reply(rid, {})
    if method not in ("tools/list", "tools/call"):
        return error(rid, -32601, "Method not found.")
    tools = external_tools(request.app, user, catalog)
    if method == "tools/list":
        return reply(rid, {"tools": [
            {"name": name, "description": translate(DESCRIPTIONS.get(name, entry[0]["function"]["description"]), lang),
             "inputSchema": entry[0]["function"]["parameters"], "annotations": {"readOnlyHint": entry[1] == "GET"}}
            for name, entry in tools.items()]})
    name = params.get("name")
    if not isinstance(name, str) or name not in tools:
        return error(rid, -32602, "Unknown tool.")
    try:
        result = await call_tool(request, tools[name], name, params.get("arguments", {}))
    except ValueError as failure:
        return error(rid, -32602, str(failure))
    return reply(rid, result)
