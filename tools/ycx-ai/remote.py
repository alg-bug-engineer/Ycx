# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Stateless Plane MCP. Use a same-origin reverse proxy."""
import os

import uvicorn
from mcp.server.fastmcp import FastMCP
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse

import ycx

ycx.remote_only = True
port = int(os.getenv("YCX_MCP_PORT", "8765"))
server = FastMCP("ycx-remote", host="127.0.0.1", port=port, stateless_http=True,
                 json_response=True, max_request_body_size=65536)
for tool in (ycx.get_my_tasks, ycx.get_task_context, ycx.save_progress, ycx.get_delivery, ycx.set_card_time):
    server.tool()(tool)
transport = server.streamable_http_app()


async def app(scope, receive, send):
    if scope["type"] != "http":
        return await transport(scope, receive, send)
    req = Request(scope)
    if req.url.path == "/mcp/health" and req.method == "GET":
        return await JSONResponse({"service": "ycx-remote", "version": 1})(scope, receive, send)
    if req.url.path != "/mcp" or req.headers.get("origin"):
        return await JSONResponse({"error": "forbidden"}, 403)(scope, receive, send)
    if req.method != "POST":
        return await JSONResponse({}, 405, headers={"Allow": "POST"})(scope, receive, send)
    keys = req.headers.getlist("x-api-key")
    if len(keys) != 1 or not 0 < len(keys[0]) <= 512 or not keys[0].isascii() or not keys[0].isprintable():
        return await JSONResponse({"error": "X-API-Key required"}, 401)(scope, receive, send)
    token = ycx.request_key.set(keys[0])
    try:
        try:
            me = await run_in_threadpool(ycx.api, "users/me/")
            if not isinstance(me, dict) or not me.get("id"):
                raise ValueError("invalid identity")
        except ValueError as exc:
            status = 401 if str(exc).startswith(("Plane HTTP 401", "Plane HTTP 403")) else 502
            return await JSONResponse({"error": "Plane authentication failed"}, status)(scope, receive, send)
        return await transport(scope, receive, send)
    finally:
        ycx.request_key.reset(token)


if __name__ == "__main__":
    uvicorn.run(app, host=os.getenv("YCX_BIND", "127.0.0.1"), port=port, access_log=False, proxy_headers=False)
