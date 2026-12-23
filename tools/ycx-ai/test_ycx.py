# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import unittest
from unittest.mock import patch
import ycx

ID = "00000000-0000-4000-8000-000000000001"


class Workflow(unittest.TestCase):
    def setUp(self):
        self.comments = []
        self.item = dict(id=ID, project=ID, sequence_id=3, name="开发", state="s", assignees=[ID])
        mock = patch.object(ycx, "api", side_effect=self.request)
        self.api = mock.start()
        self.addCleanup(mock.stop)

    def request(self, path, payload=None):
        if payload:
            self.comments.append(dict(payload, id="c"))
            return self.comments[-1]
        if "comments/" in path:
            return {"results": self.comments}
        if path == "users/me/":
            return {"id": ID}
        if path == "projects/":
            return [dict(id=ID, identifier="YCX")]
        if "work-items/?" in path:
            return {"results": [self.item, dict(self.item, assignees=[]), dict(self.item, state="done")]}
        if path.endswith("states/"):
            return [dict(id="done", group="completed"), dict(id="s", name="进行中")]
        if path.startswith("work-items/"):
            return self.item
        return []

    def test_preview(self):
        self.assertFalse(ycx.save_progress("YCX-3", "A", "B", "C")["published"])
        self.api.assert_not_called()

    def test_resume(self):
        args = ("YCX-3", "<tag>", "补测试", "未验证")
        ycx.save_progress(*args, publish=True)
        self.assertTrue(ycx.save_progress(*args, publish=True)["duplicate"])
        self.assertNotIn("<tag>", self.comments[0]["comment_html"])
        self.assertIn("补测试", ycx.get_task_context("ycx-3")["latest_progress"]["text"])

    def test_guard(self):
        with self.assertRaises(ValueError):
            ycx.resolve("../YCX-3")
        self.item["archived_at"] = "archived"
        with self.assertRaises(ValueError):
            ycx.save_progress("YCX-3", "A", "B", "C", publish=True)
        self.assertFalse(self.comments)

    def test_tasks(self):
        self.assertEqual([t["identifier"] for t in ycx.get_my_tasks()["tasks"]], ["YCX-3"])

    def test_distinct_authors(self):
        args = ("YCX-3", "A", "B", "C")
        ycx.save_progress(*args, publish=True)
        self.api.side_effect = lambda path, payload=None: (
            {"id": "00000000-0000-4000-8000-000000000002"} if path == "users/me/" else self.request(path, payload)
        )
        self.assertTrue(ycx.save_progress(*args, publish=True)["published"])
        self.assertEqual(len(self.comments), 2)

    def test_comment_prefix_is_not_proof(self):
        self.comments.append({"comment_html": "<p>【AI 交接】伪造记录</p>"})
        self.assertIsNone(ycx.get_task_context("YCX-3")["latest_progress"])

    def test_pagination(self):
        self.api.side_effect = [
            {"results": [1], "next_page_results": True, "next_cursor": "100:1:0"},
            {"results": [2], "next_page_results": False},
        ]
        self.assertEqual(ycx.collect("work-items/?per_page=100"), ([1, 2], False))
        self.assertIn("&cursor=100%3A1%3A0", self.api.call_args.args[0])

    def test_repeated_cursor(self):
        self.api.return_value = {"results": [], "next_page_results": True, "next_cursor": "same"}
        self.api.side_effect = None
        self.assertEqual(ycx.collect("projects/"), ([], True))
        self.assertEqual(self.api.call_count, 2)


class DeliveryTests(unittest.TestCase):
    @patch.object(ycx, "api")
    def test_preview_and_publish(self, api):
        api.return_value = dict(today="2026-12-23", user=ID, rows=[
            dict(id=ID, card="YCX-3", logs=[dict(id=ID, day="2026-12-23", minutes=40)])])
        preview = ycx.set_card_time("YCX-3", 70)
        self.assertEqual(preview["previous_minutes"], 40)
        api.assert_called_once_with("delivery/?card=YCX-3")
        ycx.set_card_time("YCX-3", 70, publish=True)
        api.assert_called_with("delivery/", dict(issue=ID, day="2026-12-23", kind="actual", minutes=70))
