/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import test from "node:test";
import assert from "node:assert/strict";
import { eligibleRecipients } from "../helpers/daily-reports.ts";

test("日报收件人以成员 ID 为准，去重并剔除已退出的成员", () => {
  const members = ["1", "2"].map((id) => ({ id, name: "李明", email: id + "@example.org" }));
  assert.deepEqual(eligibleRecipients(["2", "3", "2"], members), ["2"]);
  assert.deepEqual(eligibleRecipients(["1", "2"], []), []);
});
