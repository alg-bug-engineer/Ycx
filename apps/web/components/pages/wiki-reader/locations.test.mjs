/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { blockHash, blockFragment, parseFragment, resolveBlock, changesBetween } from "./locations.ts";

const id = "11111111-1111-4111-8111-111111111111";
const position = (i, text, uid) => ({ anchor: "wiki-block-" + i + "-" + blockHash(text), block_id: uid });
test("block hashes use UTF-8 and ignore HTML spacing", () => {
  assert.equal(blockHash("超温\u00a0时间点   前后各 5 分钟🌳"), "cd31c6cd");
  assert.equal(blockHash("he llo"), "4f9f2cab");
  assert.equal(blockHash("核验\n ±5 分钟"), blockHash("核验±5分钟"));
});
test("a stable block can move, but a removed or replaced block does not silently retarget", () => {
  const old = position(0, "超温", id);
  assert.deepEqual(parseFragment(blockFragment(old)), old);
  assert.equal(resolveBlock([position(0, "新"), position(1, "超温", id)], old)?.block_id, id);
  assert.equal(resolveBlock([position(0, "超温")], old), undefined);
  assert.equal(resolveBlock([position(0, "新", id)], old), undefined);
  assert.equal(parseFragment("#not-a-position"), undefined);
});
test("legacy anchors find unique moved paragraphs only", () => {
  const target = position(6, "复核");
  assert.equal(resolveBlock([position(0, "复核")], target)?.anchor, position(0, "复核").anchor);
  assert.equal(resolveBlock([position(0, "复核"), position(1, "复核")], target), undefined);
});
test("history shows changed lines while skipping untouched rows", () => {
  assert.deepEqual(changesBetween(["表头", "原文", "相同", "旧"], ["表头", "修订", "相同"]), [
    { line: 2, text: "原文", removed: true },
    { line: 2, text: "修订", removed: false },
    { line: 4, text: "旧", removed: true },
  ]);
  assert.deepEqual(changesBetween(["a"], ["a"]), []);
});
