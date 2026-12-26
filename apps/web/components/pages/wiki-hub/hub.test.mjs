/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { test } from "node:test";
import { deepStrictEqual, strictEqual, ok } from "node:assert/strict";
import { appParams, homeRows, fileProblem } from "./hub.ts";

test("允许 16 MiB 内的单个离线网页或压缩包，拒绝空文件和伪扩展名", () => {
  const limit = 16 * 1024 * 1024;
  for (const name of ["离线.HTML", "Read.me.htm", "a.ZIP"]) strictEqual(fileProblem({ name, size: limit }), undefined);
  ok(fileProblem({ name: "a.html.exe", size: 1 }));
  ok(fileProblem({ name: "a.html", size: 0 }));
  ok(fileProblem({ name: "a.zip", size: limit + 1 }));
});

test("切换和关闭应用只清理应用及旧词条，不影响现有筛选条件", () => {
  const params = new URLSearchParams("app=original&term=a&mode=answer&tag=1&tag=2");
  const switched = appParams(params, "other");
  strictEqual(switched.get("app"), "other");
  strictEqual(switched.has("term"), false);
  strictEqual(appParams(params).toString(), "mode=answer&tag=1&tag=2");
  strictEqual(params.get("term"), "a");
});

const pages = [
  { id: "a", name: "文档 A", updated: 1, favorite: true },
  { id: "b", name: "私有文档", updated: 2, access: 1 },
  { id: "d", name: "文档 D", updated: 3, favorite: true },
];
const apps = [{ id: "a", project_id: "wiki", title: "交互式案例", is_private: true }];
const page = {
  kind: "page",
  id: "a",
  updated_at: "2026-12-24",
  visited_at: "2026-12-25",
  project_id: "wiki",
  title: "过时标题",
};
const app = { ...page, kind: "app" };
const assigned = [{ kind: "issue", id: "issue-id", project_id: "other", title: "A-1 待办事项", issue_key: "A-1" }];
const home = {
  recent: [app, page, { ...page, id: "other" }, app, { ...page, project_id: "another", id: "b" }],
  updates: [{ ...page, id: "b" }, app, page],
  assigned,
};
test("最近阅读按服务端顺序呈现应用与普通文档，去重且忽略历史标题和跨项目条目", () => {
  const { recent, updates } = homeRows("工作空间", "wiki", home, pages, apps);
  deepStrictEqual(
    recent.map((row) => row.title),
    ["交互式案例", "文档 A"]
  );
  deepStrictEqual(
    updates.map((row) => row.title),
    ["私有文档", "交互式案例", "文档 A"]
  );
  strictEqual(recent[0].private, true);
  strictEqual(updates[0].private, true);
  strictEqual(recent[0].date, "2026-12-25");
  strictEqual(updates[0].date, "2026-12-24");
  strictEqual(recent[0].url, "/" + encodeURIComponent("工作空间") + "/projects/wiki/pages?app=a");
  strictEqual(recent[1].url, "/" + encodeURIComponent("工作空间") + "/projects/wiki/pages/a");
});
test("撤权或切换账号后，旧指针不再显示已不可访问或移入回收站的文档和应用", () => {
  const changed = homeRows("slug", "wiki", home, [pages[1]], []);
  deepStrictEqual(changed.recent, []);
  deepStrictEqual(changed.favorites, []);
  deepStrictEqual(
    changed.updates.map((row) => row.id),
    ["b"]
  );
  const next = homeRows("slug", "wiki", undefined, [], []);
  deepStrictEqual(next, { assigned: [], recent: [], updates: [], favorites: [] });
});
test("负责的卡片跳往原项目，卡号只显示一次；收藏由新版到旧版，不改动目录顺序", () => {
  const rows = homeRows("slug", "wiki", home, pages, apps);
  strictEqual(rows.assigned[0].title, "待办事项");
  strictEqual(rows.assigned[0].issueKey, "A-1");
  strictEqual(rows.assigned[0].url, "/slug/projects/other/issues/issue-id");
  deepStrictEqual(
    rows.favorites.map((row) => row.id),
    ["d", "a"]
  );
  strictEqual(pages[0].id, "a");
});
