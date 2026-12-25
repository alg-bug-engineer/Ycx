/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import assert from "node:assert/strict";
import test from "node:test";
import { adminEntry } from "../helpers/admin-entry.ts";

test("hide admin links until instance access is confirmed", () => {
  assert.equal(adminEntry(undefined, ""), null);
  assert.equal(adminEntry(false, "/god-mode"), null);
});
test("admin navigation respects custom deployments and the bundled default", () => {
  assert.equal(adminEntry(true, ""), "/god-mode/");
  assert.equal(adminEntry(true, "https://admin.example.org/manage/"), "https://admin.example.org/manage/");
});
