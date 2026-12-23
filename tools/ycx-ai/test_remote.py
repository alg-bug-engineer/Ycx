# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import asyncio
import os
import unittest
from unittest.mock import patch

import httpx
import ycx
import remote
ycx.remote_only = False
from starlette.responses import JSONResponse


class Remote(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        mode = patch.object(ycx, "remote_only", True)
        mode.start()
        self.addCleanup(mode.stop)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=remote.app), base_url="http://127.0.0.1:8765")
        self.addAsyncCleanup(self.client.aclose)

    async def test_guards(self):
        with patch.dict(os.environ, {"PLANE_API_KEY": "server-key"}):
            with self.assertRaises(ValueError):
                ycx.credential(ycx.DEFAULT_BASE)
            self.assertEqual((await self.client.post("/mcp")).status_code, 401)
            self.assertEqual((await self.client.post("/mcp", headers={"origin": "https://example.org"})).status_code, 403)
            self.assertEqual((await self.client.get("/mcp/health")).json()["service"], "ycx-remote")
        with patch.object(ycx, "api", side_effect=ValueError("Plane HTTP 401")):
            self.assertEqual((await self.client.post("/mcp", headers={"x-api-key": "bad"})).status_code, 401)

    async def test_parallel(self):
        async def transport(scope, receive, send):
            await asyncio.sleep(0.01)
            await JSONResponse({"user": ycx.credential(ycx.DEFAULT_BASE)})(scope, receive, send)

        def identity(path):
            return {"id": ycx.credential(ycx.DEFAULT_BASE)}

        with patch.object(remote, "transport", transport), patch.object(ycx, "api", identity):
            responses = await asyncio.gather(*[
                self.client.post("/mcp", headers={"x-api-key": actor}) for actor in ("first", "second")
            ])
            self.assertEqual([r.json()["user"] for r in responses], ["first", "second"])
            self.assertIsNone(ycx.request_key.get())
