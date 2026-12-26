/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { test } from "node:test";
import assert from "node:assert/strict";
import { documentChanged, sessionKey, WikiEditSession } from "./edit-session.ts";
import { versionKey } from "../version/cache.ts";

function storage() {
  const values = new Map();
  return {
    values,
    getItem: (key) => values.get(key),
    setItem: (key, value) => values.set(key, value),
    removeItem: (key) => values.delete(key),
  };
}
const account = sessionKey("team", "wiki", "doc", "a");
const editing = { pendingChanges: true, isServerSynced: true };
const synced = { pendingChanges: false, isServerSynced: true };

test("navigation only blocks leaving this document, not pane or fragment changes", () => {
  assert.equal(documentChanged("/wiki/pages/doc", "/wiki/pages/doc/"), false);
  assert.equal(documentChanged("/wiki/pages/doc", "/wiki/pages/other"), true);
  assert.equal(documentChanged("/wiki/pages/doc/", "/wiki/pages"), true);
});

test("only a positive acknowledgment from a dirty session clears its local marker", () => {
  const db = storage();
  const session = new WikiEditSession(account, db);
  const detach = session.bind("", () => "private title and draft");
  session.update("", editing);
  assert.equal(session.pendingRevision, "");
  assert.equal(session.text(), "private title and draft");
  assert.deepEqual([...db.values.values()], [""]);
  session.update("", { pendingChanges: false, isServerSynced: false });
  assert.equal(session.pendingRevision, "");
  session.update("", synced);
  assert.equal(session.pendingRevision, null);
  assert.equal(db.values.size, 0);
  detach();
  assert.equal(session.text(), "");
});

test("lock, archive and session replacement retain a local copy, never clear it on reader startup", () => {
  const db = storage();
  const session = new WikiEditSession(account, db);
  let title = "first";
  const detach = session.bind("v1", () => title);
  session.update("v1", editing);
  title = "last local edit";
  detach();
  session.update("v1", synced);
  assert.equal(session.pendingRevision, "v1");
  assert.equal(session.text(), "last local edit");
  session.update("v2", synced);
  session.update("v2", editing);
  assert.equal(session.changed("v2"), true);
  assert.equal(session.changed("v1"), false);
  assert.equal(session.pendingRevision, "v1");
  assert.equal(session.text(), "last local edit");
  session.clear();
  assert.equal(session.text(), "");
  assert.equal(session.pendingRevision, null);
});

test("reopening, retry and account isolation store only the room id, never the content", () => {
  const db = storage();
  const session = new WikiEditSession(account, db);
  const leave = session.bind("v1", () => "not in storage");
  session.update("v1", editing);
  leave();
  const restored = new WikiEditSession(account, db);
  restored.update("v1", synced);
  assert.equal(restored.pendingRevision, "v1");
  assert.equal(restored.text(), "");
  for (const key of [
    sessionKey("team", "wiki", "doc", "b"),
    sessionKey("other", "wiki", "doc", "a"),
    sessionKey("team", "other", "doc", "a"),
    sessionKey("team", "wiki", "other", "a"),
  ]) {
    assert.equal(new WikiEditSession(key, db).pendingRevision, null);
  }
  restored.update("v1", editing);
  restored.update("v1", synced);
  assert.equal(db.values.size, 0);
});

function fail() {
  throw new Error("blocked");
}
test("blocked storage and editor teardown errors do not remove the navigation warning", () => {
  const session = new WikiEditSession(account, { getItem: fail });
  const detach = session.bind("v1", fail);
  session.update("v1", editing);
  detach();
  assert.equal(session.pendingRevision, "v1");
  assert.equal(session.text(), "");
});

test("version lists and details require identity and cannot cross workspace, account or document", () => {
  assert.equal(versionKey("team", "wiki", undefined, "doc"), null);
  assert.equal(versionKey("team", "wiki", "a", undefined), null);
  const all = ["team", "wiki", "a", "doc"];
  for (const suffix of [[], ["v1"]]) {
    const keyed = versionKey(...all, ...suffix);
    for (let i = 0; i < all.length; i++) {
      assert.notDeepEqual(versionKey(...all.with(i, "other"), ...suffix), keyed);
    }
  }
  assert.notDeepEqual(versionKey(...all, "v1"), versionKey(...all, "v2"));
  assert.notDeepEqual(versionKey(...all, "v1"), versionKey(...all));
});
