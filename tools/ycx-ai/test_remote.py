# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import asyncio
import unittest
from unittest.mock import patch

import httpx
from plane_mcp.auth.plane_header_auth_provider import PlaneHeaderAuthProvider

import remote
import ycx


class Remote(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = await self.enterAsyncContext(
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=remote.app),
                base_url="http://127.0.0.1:8765",
                headers={"Accept": "application/json, text/event-stream"},
            )
        )

    async def rpc(self, key, method="tools/list", params=None):
        return await self.client.post(
            "/mcp",
            headers={"X-API-Key": key, "x-workspace-slug": "other"},
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
        )

    async def test_service(self):
        async with remote.transport.router.lifespan_context(remote.transport):
            await self.guards()
            await self.tools_and_isolation()

    async def guards(self):
        with self.assertRaises(ValueError):
            ycx.credential()
        self.assertEqual((await self.client.post("/mcp")).status_code, 401)
        self.assertEqual(
            (
                await self.client.post(
                    "/mcp", headers={"origin": "https://example.org"}
                )
            ).status_code,
            403,
        )
        self.assertEqual(
            (await self.client.get("/mcp/health")).json()["service"], "plane"
        )
        with patch.object(
            PlaneHeaderAuthProvider, "_validate_api_key", return_value=False
        ):
            self.assertEqual((await self.rpc("bad")).status_code, 401)

    async def tools_and_isolation(self):
        with patch.object(
            PlaneHeaderAuthProvider, "_validate_api_key", return_value=True
        ):
            response = await self.rpc("first")
            names = {tool["name"] for tool in response.json()["result"]["tools"]}
            self.assertTrue(
                {"workitem", "project", "member", "get_my_tasks", "set_card_time", "set_card_state"}
                <= names
            )
            self.assertEqual(len(names), 39)

            def delivery(path):
                return {"rows": [{"caller": ycx.credential()}]}

            with patch.object(ycx, "api", side_effect=delivery):
                calls = await asyncio.gather(
                    *[
                        self.rpc(
                            key, "tools/call", {"name": "get_delivery", "arguments": {}}
                        )
                        for key in ("first", "second")
                    ]
                )
                self.assertEqual(
                    [
                        r.json()["result"]["structuredContent"]["rows"][0]["caller"]
                        for r in calls
                    ],
                    ["first", "second"],
                )
            workspace = await self.rpc(
                "first",
                "tools/call",
                {"name": "workspace", "arguments": {"action": "retrieve"}},
            )
            self.assertIn("ycx", workspace.text)
            self.assertNotIn("other", workspace.text)
            self.assertIsNone(ycx.request_key.get())
