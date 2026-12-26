/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { decision, retryTarget, reviewState, retainChanges, indexLabels, historyLabels } from "./review.ts";
const row = { status: "pending", updated_at: "v1", can_review: true, audience_allowed: true };
test("cannot approve without reviewer rights, audience or a valid source", () => {
  for (const missing of [
    { can_review: false },
    { audience_allowed: false },
    { status: "published" },
    { status: "recheck" },
    { status: "failed" },
  ]) {
    assert.equal(decision({ ...row, ...missing }, "approve", "draft", "", true), undefined);
  }
  assert.equal(decision(row, "approve", "draft", "", false), undefined);
});
test("reviewer decisions bind to the version they actually saw", () => {
  assert.deepEqual(decision(row, "approve", " updated ", " note ", true), {
    expected_updated_at: "v1",
    action: "approve",
    note: "note",
    proposal: "updated",
    confirm_audience: true,
    use_ai: false,
  });
  assert.equal(decision({ ...row, status: "failed" }, "retry", "", "", false).use_ai, true);
});

const origin = "https://example.test";
const project = "a541f9fb-75e8-4112-9f9e-d785f5e639c3";
const id = "bf23fefa-c40c-4701-82fc-0f62da788eec";
const base = "/team/projects/" + project + "/pages";
const parse = (mode, address) => retryTarget(mode, address, origin, "team", project);
test("same-project links unambiguously identify the document or a new draft parent", () => {
  assert.deepEqual(parse("update", origin + base + "/" + id + "?view=full#p"), { page_id: id });
  assert.deepEqual(parse("draft", base + "/" + id + "/"), { parent_id: id });
  assert.equal(parse("current", base + "/" + id), undefined);
  for (const wrong of [
    "https://other.test" + base + "/" + id,
    base.replace("team", "test") + "/" + id,
    base.replace(project, id) + "/" + id,
    base + "/" + id + "/other",
    base + "/not-an-id",
    base + "/" + id + "?app=" + id,
    base,
  ]) {
    assert.equal(parse("update", wrong), undefined);
  }
});
test("HTML reminders require one app and one valid term on this wiki", () => {
  const link = base + "?app=" + id + "&term=";
  assert.deepEqual(parse("html", link + encodeURIComponent("巡检 / 1")), { app_id: id, term_id: "巡检 / 1" });
  for (const value of [
    link,
    link + " ",
    link + "a".repeat(129),
    link + "abc&term=more",
    link + "t&app=" + id,
    base + "?term=t",
    base + "/" + id,
    link.replace(project, id) + "t",
  ]) {
    assert.equal(parse("html", value), undefined);
  }
});
test("a destination is only valid on retry and cannot redirect a published revision", () => {
  const target = { parent_id: id };
  const payload = decision(row, "retry", "", "", false, target);
  assert.equal(payload.expected_updated_at, row.updated_at);
  assert.equal(payload.parent_id, id);
  assert.equal(payload.use_ai, true);
  for (const action of ["approve", "edit", "reject"])
    assert.equal(decision(row, action, "abc", "", true, target), undefined);
  assert.equal(decision({ ...row, published_version: "v2" }, "retry", "", "", false, target), undefined);
  assert.equal(decision({ ...row, published_page_id: id }, "retry", "", "", false, target), undefined);
  assert.equal(decision({ ...row, published_version: "v2" }, "retry", "", "", false).use_ai, true);
});
test("a conflicting revision retains local text but requires a fresh audience check", () => {
  const draft = { version: row.updated_at, status: row.status, proposal: "mine", note: "note", consent: true };
  const latest = { ...row, updated_at: "v2", proposal: "new suggestion" };
  const local = reviewState(latest, draft);
  assert.equal(local.conflict, true);
  assert.equal(local.consent, false);
  assert.equal(local.proposal, "mine");
  assert.equal(local.note, "note");
  assert.equal(reviewState({ ...row, status: "recheck" }, draft).conflict, true);
  const retained = reviewState(latest, retainChanges(latest, draft));
  assert.equal(retained.conflict, false);
  assert.equal(retained.proposal, "mine");
  assert.equal(retained.consent, false);
  assert.equal(reviewState(latest).proposal, "new suggestion");
  assert.equal(reviewState(latest, { version: "v1", status: "pending", consent: true }).consent, false);
});
test("index failure status and audit history distinguish search failure from publication", () => {
  assert.match(indexLabels.failed, /未发布/);
  assert.equal(historyLabels.index_failed, indexLabels.failed);
});
