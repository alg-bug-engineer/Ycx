/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { test } from "node:test";
import { deepStrictEqual, strictEqual } from "node:assert/strict";
import { byPosition, canUndoMove, dropPlacement, moveAllowed, placeAt, stepPosition } from "./wiki-position.ts";
import { directory } from "./tree.ts";

function page(id, order, parent = null, opts = {}) {
  return { id, name: id, access: 0, editable: true, parent, sort_order: order, ...opts };
}
const first = page("a", 10);
const second = page("b", 10);
const last = page("c", 20);
const child = page("d", 15, "b");
const grandchild = page("e", 1, "d");
const personal = page("p", 12, null, { access: 1 });
const nodes = [last, second, personal, child, grandchild, first].toSorted(byPosition);

test("普通根文档、文件夹、子页按服务端排序，等位次按 id 排序", () => {
  deepStrictEqual(
    directory(nodes).rows.map((row) => row.id),
    ["a", "b", "d", "e", "p", "c"]
  );
  deepStrictEqual(
    directory(nodes)
      .ancestors("e")
      .map((item) => item.id),
    ["b", "d"]
  );
});
test("同级上移、下移、边界及插入排序不会混入私有文档和不同层级", () => {
  deepStrictEqual(stepPosition(nodes, first, 1), { parent: null, before_id: "c" });
  deepStrictEqual(stepPosition(nodes, last, -1), { parent: null, before_id: "b" });
  deepStrictEqual(stepPosition(nodes, second, 1), { parent: null, before_id: null });
  strictEqual(stepPosition(nodes, first, -1), undefined);
  strictEqual(stepPosition(nodes, last, 1), undefined);
  strictEqual(stepPosition(nodes, personal, 1), undefined);
  deepStrictEqual(placeAt(nodes, second, "after"), { parent: null, before_id: "c" });
  deepStrictEqual(placeAt(nodes, second, "inside"), { parent: "b", before_id: null });
});
test("拖放命中上方、下级、下方，拒绝空操作、自身与后代", () => {
  deepStrictEqual([0.1, 0.5, 0.95].map(dropPlacement), ["before", "inside", "after"]);
  strictEqual(moveAllowed(nodes, first, placeAt(nodes, second, "before")), false);
  strictEqual(moveAllowed(nodes, second, placeAt(nodes, first, "after", "b")), false);
  strictEqual(moveAllowed(nodes, second, placeAt(nodes, second, "inside")), false);
  strictEqual(moveAllowed(nodes, second, placeAt(nodes, grandchild, "after")), false);
  strictEqual(moveAllowed(nodes, first, placeAt(nodes, grandchild, "before")), true);
});
test("锁定、越权、失效位置与未加载位次不发移动请求", () => {
  const locked = page("l", 30, null, { editable: false });
  const others = [...nodes, locked];
  for (const pos of [
    { parent: "p", before_id: null },
    { parent: null, before_id: "p" },
    { parent: "l", before_id: null },
    { parent: "missing", before_id: null },
    { parent: "b", before_id: "c" },
    { parent: null, before_id: "missing" },
  ])
    strictEqual(moveAllowed(others, first, pos), false);
  for (const source of [
    locked,
    { ...first, sort_order: undefined },
    { ...first, sort_order: 12 },
    { ...first, editable: false },
    { ...first, access: 1 },
  ]) {
    strictEqual(moveAllowed(others, source, { parent: "b", before_id: null }), false);
  }
  strictEqual(moveAllowed(nodes.slice(1), grandchild, { parent: null, before_id: null }), false);
});
test("撤销跨层移动保留原相邻文档，文件已移动或相邻项消失时停止撤销", () => {
  const from = placeAt(nodes, first, "after");
  const moved = { ...first, parent: "d", sort_order: 30 };
  const current = [...nodes.filter((node) => node !== first), moved];
  const undo = { ...moved, from };
  strictEqual(canUndoMove(current, undo), true);
  strictEqual(canUndoMove(current, { ...undo, sort_order: 29 }), false);
  strictEqual(canUndoMove(current, { ...undo, parent: "b" }), false);
  strictEqual(
    canUndoMove(
      current.filter((node) => node.id !== "b"),
      undo
    ),
    false
  );
  strictEqual(
    canUndoMove(
      current.filter((node) => node.id !== "a"),
      undo
    ),
    false
  );
});
