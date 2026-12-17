"""Stateless, JSON-response Streamable HTTP tools backed by Taskline REST handlers."""
import asyncio
import json
import re
from urllib.request import parse_http_list

import httpx
from fastapi import Request
from fastapi.responses import JSONResponse, Response

try:
    from .agent_executions import dispatch
    from .tool_calls import CONFIRMATION_FIELDS, CONFIRMATION_TOOLS, EXCLUDED_TOOLS, requires_confirmation, resolve_call
    from .locale_messages import language, translate
except ImportError:
    from agent_executions import dispatch
    from tool_calls import CONFIRMATION_FIELDS, CONFIRMATION_TOOLS, EXCLUDED_TOOLS, requires_confirmation, resolve_call
    from locale_messages import language, translate

VERSIONS = ("2025-11-25", "2025-06-18")
JSON_MEDIA_TYPE = "application/json"
JSON_MEDIA_RANGES = ("*/*", "application/*", JSON_MEDIA_TYPE)
QUALITY_VALUE = re.compile(r"(?:0(?:\.[0-9]{0,3})?|1(?:\.0{0,3})?)")
CSV_MAX_BYTES = 256 * 1024


def accepts_json(values: list[str]) -> bool:
    if not values:
        return True
    best = (-1, 0.0)
    for item in parse_http_list(",".join(values)):
        media_range, _, parameters = item.partition(";")
        media_range = media_range.strip().lower()
        if media_range not in JSON_MEDIA_RANGES:
            continue
        quality = 1.0
        if parameters:
            # The JSON response has no media type parameters to match before the weight.
            weight, _, _ = parameters.partition(";")
            name, _, value = weight.partition("=")
            value = value.strip()
            if name.strip().lower() != "q" or not QUALITY_VALUE.fullmatch(value):
                continue
            quality = float(value)
        # A more specific range overrides a wildcard, including when its weight is zero.
        best = max(best, (JSON_MEDIA_RANGES.index(media_range), quality))
    return best[1] > 0


def reply(request_id, result):
    return JSONResponse({"jsonrpc": "2.0", "id": request_id, "result": result})


def rpc_error(request_id, code, message, status=200):
    return JSONResponse({"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}, status_code=status)


def external_tools(app, user, catalog, *, document_mode=False):
    tools = {name: entry for name, entry in catalog(app, user, None, None, document_mode=document_mode).items()
             if name not in EXCLUDED_TOOLS and (not entry[2].startswith("/api/auth/") or entry[2] == "/api/auth/me")
             and "/attachments" not in entry[2]}
    if "update_project_fields" in tools:
        # Older clients used this name for the full replacement endpoint.
        definition, method, path = tools["update_project_fields"]
        tools["project_settings"] = ({"type": "function", "function": dict(definition["function"], name="project_settings")}, method, path)
    for name in tools.keys() & (CONFIRMATION_TOOLS | CONFIRMATION_FIELDS.keys()):
        definition, method, path = tools[name]
        function = definition["function"]
        schema = function["parameters"]
        confirmation = "Set to true only after the user confirms this action."
        required = schema["required"]
        if name in CONFIRMATION_TOOLS:
            required = [*required, "confirm"]
        else:
            confirmation = f"Required when changing {CONFIRMATION_FIELDS[name]}. " + confirmation
        schema = dict(schema, properties={**schema["properties"], "confirm": {
            "type": "boolean", "const": True, "description": confirmation,
        }}, required=required)
        tools[name] = ({**definition, "function": dict(function, parameters=schema)}, method, path)
    allowed = user.get("token_tools")
    return {name: entry for name, entry in tools.items()
            if (allowed is None or name in allowed)
            and (user.get("token_scope", "write") == "write" or entry[1] == "GET")}


async def call_tool(request, user, entry, name, arguments):
    _, method, _ = entry
    path, query, body, offset = resolve_call(entry, arguments)
    query.pop("confirm", None)
    if name == "monthly_roster":
        query.setdefault("effective", True)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=request.app), base_url="http://taskline") as client:
        response = await dispatch(request, client, user, "mcp", name, method, path, params=query, json=body,
                                        headers={"Authorization": request.headers["authorization"],
                                                 "Accept-Language": request.headers.get("accept-language", "en")})
    if name == "export_tasks" and response.is_success:
        if len(response.content) <= CSV_MAX_BYTES:
            return {"content": [{"type": "text", "text": response.text}], "isError": False}
        output = {"status": 413, "detail": "CSV exceeds the MCP response limit. Download it from the authenticated REST endpoint.", "path": path}
        return {"content": [{"type": "text", "text": json.dumps(output)}], "isError": True}
    output = response.json() if response.content else {"ok": True}
    if response.is_error:
        output = {"status": response.status_code, "detail": output}
    elif name == "project_workspace":
        tasks = output["tasks"]
        output.update(tasks=tasks[offset:offset+25], offset=offset, task_count=len(tasks))
    return {"content": [{"type": "text", "text": json.dumps(output, ensure_ascii=False)}], "isError": response.is_error}


async def handle(request: Request, user, available_tools):
    lang = language(request.headers.get("accept-language"))

    def error(request_id, code, message, status=200):
        return rpc_error(request_id, code, translate(message, lang), status)

    # This endpoint is for server-to-server agents. Reject browser origins.
    if "origin" in request.headers:
        return error(None, -32600, "Browser origins are not supported.", 403)
    versions = request.headers.getlist("mcp-protocol-version")
    if versions and (len(versions) != 1 or versions[0].strip() not in VERSIONS):
        return error(None, -32600, "Unsupported MCP protocol version.", 400)
    content_types = request.headers.getlist("content-type")
    if len(content_types) != 1 or content_types[0].partition(";")[0].strip().lower() != JSON_MEDIA_TYPE:
        return error(None, -32600, "Content-Type must be application/json.", 415)
    if not accepts_json(request.headers.getlist("accept")):
        return error(None, -32600, "Accept must allow application/json.", 406)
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
                           "instructions": translate("Start with projects and project_capabilities, then search_tasks or get_task_detail. Mutating tools apply immediately. Preview transfers when you need their impact.", lang)})
    if method == "ping":
        return reply(rid, {})
    if method not in ("tools/list", "tools/call"):
        return error(rid, -32601, "Method not found.")
    # Discovery is global. Rebuild the authorized catalog for the exact project on every call.
    arguments = params.get("arguments", {})
    project_id = arguments.get("project_id", 0) if isinstance(arguments, dict) else 0
    tools = await asyncio.to_thread(available_tools, request.app, user,
                                    None if method == "tools/list" else project_id or 0)
    if method == "tools/list":
        return reply(rid, {"tools": [
            {"name": name, "description": translate(entry[0]["function"]["description"], lang),
             "inputSchema": entry[0]["function"]["parameters"], "annotations": {"readOnlyHint": entry[1] == "GET"}}
            for name, entry in tools.items()]})
    name = params.get("name")
    if not isinstance(name, str) or name not in tools:
        return error(rid, -32602, "Unknown tool.")
    if isinstance(arguments, dict) and (
        ("confirm" in arguments or requires_confirmation(name, arguments.get("body"))) and arguments.get("confirm") is not True
    ):
        return error(rid, -32602, "Explicit user confirmation is required. Pass confirm: true after confirmation.")
    try:
        result = await call_tool(request, user, tools[name], name, arguments)
    except ValueError as failure:
        return error(rid, -32602, str(failure))
    return reply(rid, result)
