/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import test from "node:test";
import assert from "node:assert/strict";
import {
  IssueResultStore,
  IssueResultCancelled,
  makeIssueResult,
  needsIssueResult,
} from "../store/issue/issue-result.store.ts";

const done = { id: "done", group: "completed", name: "已发布" };
const prompt = { title: "上线", stateName: done.name };

test("只在进入新的终态时索取结果，兼容自定义状态名称", () => {
  assert.equal(needsIssueResult(done), true);
  assert.equal(needsIssueResult(done, "started"), true);
  assert.equal(needsIssueResult(done, done.id), false);
  assert.equal(needsIssueResult({ id: "no", group: "cancelled" }, done.id), true);
  assert.equal(needsIssueResult({ id: "open", group: "started" }, done.id), false);
  assert.equal(needsIssueResult(undefined, "started"), false);
});

test("可填写说明或选择附件，拒绝空白、不可见字符及超长说明", () => {
  assert.equal(makeIssueResult(" \n\u200B\u3000", ""), null);
  assert.equal(makeIssueResult("字".repeat(4001), ""), null);
  assert.deepEqual(makeIssueResult(" 已验证 ", ""), { result_text: "已验证" });
  assert.deepEqual(makeIssueResult("   ", "file"), { result_attachment_id: "file" });
  assert.deepEqual(makeIssueResult("交付", "file"), { result_attachment_id: "file", result_text: "交付" });
});

test("取消后不保存。过期弹窗不能提交或关闭下一次请求", async () => {
  const store = new IssueResultStore();
  let calls = 0;
  const first = store.request(prompt, async () => ++calls);
  const previous = store.prompt;
  previous.cancel();
  await assert.rejects(first, IssueResultCancelled);
  const second = store.request(prompt, async () => ++calls);
  await previous.submit({ result_text: "过期" });
  previous.cancel();
  assert.equal(calls, 0);
  await store.prompt.submit({ result_text: "成功" });
  assert.equal(await second, 1);
  assert.equal(store.prompt, null);
});

test("失败保留弹窗并支持修正后重试，提交期间不能重复写入", async () => {
  const store = new IssueResultStore();
  const writes = [];
  const saved = store.request(prompt, async (result) => {
    writes.push(result);
    if (writes.length === 1) throw new Error("附件已删除");
    return "closed";
  });
  const dialog = store.prompt;
  await assert.rejects(dialog.submit({ result_attachment_id: "removed" }), /附件已删除/);
  assert.equal(store.prompt, dialog);
  const attempt = dialog.submit({ result_text: "改用说明" });
  dialog.cancel();
  await dialog.submit({ result_text: "重复" });
  await attempt;
  assert.equal(await saved, "closed");
  assert.equal(store.prompt, null);
  assert.deepEqual(writes, [{ result_attachment_id: "removed" }, { result_text: "改用说明" }]);
});

test("创建和草稿转正时可取消，普通状态直接通过", async () => {
  const store = new IssueResultStore();
  assert.deepEqual(await store.forCreation({}, { group: "started" }), {});
  const pending = store.forCreation({ name: "发布" }, done);
  assert.equal(store.prompt.card, undefined);
  store.prompt.cancel();
  assert.equal(await pending, null);
  const confirmed = store.forCreation({ name: "发布" }, done);
  await store.prompt.submit({ result_text: "已验收" });
  assert.deepEqual(await confirmed, { result_text: "已验收" });
});
