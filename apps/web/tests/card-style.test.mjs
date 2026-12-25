/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */
import assert from "node:assert/strict";
import test from "node:test";
import { cardStyle, identityHue } from "../helpers/card-style.ts";
test("category and recurrence are independently identifiable", () => {
  const cards = ["数据", "系统", "日常"].map((category) => cardStyle({ category, frequency: "", run: false }));
  assert.equal(new Set(cards.map((c) => c.accent)).size, 3);
  assert.equal(cardStyle({ category: "数据", frequency: "daily", run: false }).label, "数据 · 周期父卡");
  assert.equal(cardStyle({ category: "", frequency: "", run: true }, true).label, "周期子卡");
  assert.equal(cardStyle(undefined, true).kind, "子任务");
  assert.equal(cardStyle().kind, "普通任务");
});
test("owner color follows the member id", () => {
  assert.equal(identityHue("member1"), identityHue("member1"));
  assert.notEqual(identityHue("member1"), identityHue("member2"));
});
