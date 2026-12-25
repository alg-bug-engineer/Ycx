# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Stateless Plane MCP. Use a same-origin reverse proxy."""
import os

import uvicorn
from plane_mcp.server import get_header_mcp
from starlette.requests import Request
from starlette.responses import JSONResponse

import ycx


port = int(os.getenv("YCX_MCP_PORT", "8765"))
server = get_header_mcp()
for tool in (
    ycx.get_my_tasks, ycx.get_task_context, ycx.save_progress, ycx.get_delivery, ycx.set_card_time, ycx.set_card_state
):
    server.tool()(tool)
transport = server.http_app(path="/mcp", stateless_http=True, json_response=True)


async def app(scope, receive, send):
    if scope["type"] != "http":
        return await transport(scope, receive, send)
    req = Request(scope)
    if req.url.path == "/mcp/health" and req.method == "GET":
        return await JSONResponse({"service": "plane", "version": 2})(scope, receive, send)
    if req.url.path != "/mcp" or req.headers.get("origin"):
        return await JSONResponse({"error": "forbidden"}, 403)(scope, receive, send)
    if req.method != "POST":
        return await JSONResponse({}, 405, headers={"Allow": "POST"})(scope, receive, send)
    keys = req.headers.getlist("x-api-key")
    if len(keys) != 1 or not 0 < len(keys[0]) <= 512 or not keys[0].isascii() or not keys[0].isprintable():
        return await JSONResponse({"error": "X-API-Key required"}, 401)(scope, receive, send)
    # Bind both the SDK and the delivery tools to this caller and the configured workspace.
    headers = [(k, v) for k, v in scope["headers"] if k.lower() not in
               (b"authorization", b"x-api-key", b"x-workspace-slug")]
    headers.extend([
        (b"authorization", b"Bearer " + keys[0].encode("ascii")),
        (b"x-workspace-slug", os.getenv("PLANE_WORKSPACE_SLUG", "ycx").encode("ascii")),
    ])
    token = ycx.request_key.set(keys[0])
    try:
        return await transport({**scope, "headers": headers}, receive, send)
    finally:
        ycx.request_key.reset(token)


if __name__ == "__main__":
    uvicorn.run(app, host=os.getenv("YCX_BIND", "127.0.0.1"), port=port, access_log=False, proxy_headers=False)
