/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */
import assert from "node:assert/strict";
import test from "node:test";
import { boardShortcuts } from "../helpers/board-shortcuts.ts";
test("shortcuts respect available filters and each personal selection", () => {
  const fields = ["priority", "assignee_id", "created_by_id", "label_id"];
  assert.deepEqual(
    boardShortcuts(fields, ["created_by_id"]).map(([id]) => id),
    ["assignee_id", "priority"]
  );
  assert.equal(boardShortcuts(fields, [])[0][0], "created_by_id");
  assert.deepEqual(boardShortcuts(["priority"], []), [["priority", "优先级"]]);
});
