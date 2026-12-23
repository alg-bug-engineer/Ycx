# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import json
import os
import tempfile
import tomllib
import unittest
from pathlib import Path, PureWindowsPath
from unittest.mock import patch

import install
import ycx


class Installation(unittest.TestCase):
    def test_windows_config(self):
        root = PureWindowsPath(r"C:\Users\张 三\.codex\ycx-dev")
        spec = install.command(root, True)
        self.assertEqual(spec["command"], str(root / "venv/Scripts/python.exe"))
        for client, text, parse, key in [
            ("cursor", '{"mcpServers":{"other":{}}}', json.loads, "mcpServers"),
            ("codex", '[mcp_servers.other]\n', tomllib.loads, "mcp_servers"),
        ]:
            result = install.merge(text, client, spec)
            servers = parse(result)[key]
            self.assertEqual(servers["ycx-dev"], spec)
            self.assertEqual(servers["other"], {})
            self.assertEqual(install.merge(result, client, spec), result)

    def test_conflict(self):
        with self.assertRaises(ValueError):
            install.merge('{"mcpServers":{"ycx-dev":{}}}', "cursor", {"command": "foo"})

    def test_token_bom(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "令牌 file"
            path.write_bytes(b"\xef\xbb\xbfexample\r\n")
            with patch.dict(os.environ, {"YCX_TOKEN_FILE": str(path)}, clear=True):
                self.assertEqual(ycx.credential(ycx.DEFAULT_BASE), "example")

    def test_default_key_stays_local(self):
        with patch.dict(os.environ, {}, clear=True), self.assertRaises(ValueError):
            ycx.credential("https://example.org")
