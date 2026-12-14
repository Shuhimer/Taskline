"""Minimal operational events for dispatched tools. Do not persist arguments or results."""
import asyncio
import logging
import re
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response


def _record(actor, channel, tool, project_id, status):
    try:
        if __package__:
            from .app import connect
        else:
            from app import connect
        with connect() as db:
            db.execute("""INSERT INTO agent_executions(user_id,channel,tool,project_id,status)
                          VALUES (%s,%s,%s,%s,%s)""", (actor, channel, tool, project_id, status))
    except Exception:
        # A telemetry failure must never cause a completed mutation to be retried.
        logging.getLogger(__name__).warning("Could not record tool execution")


async def dispatch(request, client, user, channel, name, method, path, **kwargs):
    status = 500
    try:
        response = await client.request(method, path, **kwargs)
        status = response.status_code
        return response
    finally:
        if isinstance(request, Request):
            match = re.match(r"/api/projects/([0-9]{1,19})(?:/|$)", path)
            project_id = int(match[1]) if match and int(match[1]) < 2**63 else None
            await asyncio.to_thread(_record, user["id"], channel, name, project_id, status)


def router_for(main):
    router = APIRouter()

    @router.get("/api/auth/token/tools")
    def token_tools(request: Request, user: main.SessionUser):
        tools = main.mcp_service.external_tools(request.app, user, main.agent.catalog)
        lang = main.language(request.headers.get("accept-language"))
        return [{"name": name, "method": entry[1],
                 "description": main.translate(entry[0]["function"]["description"], lang)}
                for name, entry in sorted(tools.items())]

    @router.get("/api/agent/executions")
    def executions(response: Response, user: main.SessionUser, channel: Literal["agent", "mcp"] | None = None,
                   all_users: bool = False, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
        if all_users and not user["is_admin"]:
            raise HTTPException(403, "System administrator access is required.")
        filters = ["e.created_at >= now() - interval '30 days'"]
        args = []
        if not all_users:
            filters.append("e.user_id=%s")
            args.append(user["id"])
        if channel:
            filters.append("e.channel=%s")
            args.append(channel)
        response.headers["Cache-Control"] = "no-store"
        with main.connect() as db:
            return db.execute("""SELECT e.id,e.created_at,e.channel,e.tool,e.project_id,e.status,u.name AS actor_name
                FROM agent_executions e JOIN users u ON e.user_id=u.id WHERE """ + " AND ".join(filters) +
                " ORDER BY e.created_at DESC,e.id DESC LIMIT %s OFFSET %s", (*args, limit, offset)).fetchall()

    return router
