/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { test } from "node:test";
import { deepStrictEqual } from "node:assert";
import { lineage } from "./tree.ts";
test("filtered ancestors, nesting and cycles", () => {
  const parents = new Map([
    ["a", "b"],
    ["b", "c"],
    ["c", "d"],
  ]);
  deepStrictEqual(lineage("a", parents), ["b", "c"]);
  parents.set("c", "a");
  deepStrictEqual(lineage("a", parents), []);
});
import { directory } from "./tree.ts";
test("search expands matching paths and moving excludes descendants and current parent", () => {
  const entries = ["指南", "巡检", "告警", "发布"].map((name, i) => ({
    id: String(i),
    name,
    parent: i === 1 ? "0" : i === 2 ? "1" : null,
    editable: true,
  }));
  const closed = new Set(["0"]);
  deepStrictEqual(
    directory(entries, "", closed).rows.map((r) => r.name),
    ["指南", "发布"]
  );
  const tree = directory(entries, "告警", closed);
  deepStrictEqual(
    tree.rows.map((r) => r.depth),
    [0, 1, 2]
  );
  deepStrictEqual(
    tree.targets("1").map((r) => r.name),
    ["发布"]
  );
  deepStrictEqual(
    tree.ancestors("2").map((r) => r.name),
    ["指南", "巡检"]
  );
});

import { wikiName } from "./tree.ts";
test("shared title and legacy project defaults", () => {
  deepStrictEqual(
    [wikiName(), wikiName({ wiki_title: "  " }), wikiName({ wiki_title: "  研发手册 " })],
    ["知识库", "知识库", "研发手册"]
  );
});
import { wikiFolders } from "./tree.ts";
test("wiki only lists public root folders, including empty peers", () => {
  const folder = { access: 0, logo_props: { emoji: { value: "128193" } } };
  deepStrictEqual(
    wikiFolders([
      { id: "a", access: 0 },
      { ...folder, id: "b", parent: "a" },
      { ...folder, id: "c" },
      { ...folder, id: "d", access: 1 },
      { ...folder, id: "e", archived_at: "y" },
      { id: "f", access: 0 },
    ]).map((p) => p.id),
    ["a", "c"]
  );
});

import { removalTarget } from "./tree.ts";
test("移入回收站后留在原目录，排除已移走的子树", () => {
  const entries = [{ id: "a" }, { id: "b" }, { id: "c", parent: "b" }, { id: "d" }];
  deepStrictEqual(removalTarget(entries, "b", new Set(["a", "d"])), "d");
  deepStrictEqual(removalTarget(entries, "d", new Set(["a", "b", "c"])), "b");
  deepStrictEqual(removalTarget(entries, "c", new Set(["a", "b", "d"])), "b");
  deepStrictEqual(removalTarget(entries, "c", new Set(["a", "d"])), "a");
  deepStrictEqual(removalTarget(entries, "a", new Set()), undefined);
});

import { hasWikiNavigation } from "./tree.ts";
test("只有启用了文档的团队 Wiki 提供页面入口", () => {
  deepStrictEqual(hasWikiNavigation({ identifier: "YCX", page_view: true }), false);
  deepStrictEqual(hasWikiNavigation({ identifier: "WIKI", page_view: true }), true);
  deepStrictEqual(hasWikiNavigation({ identifier: "WIKI", page_view: false }), false);
  deepStrictEqual(hasWikiNavigation(), false);
});
