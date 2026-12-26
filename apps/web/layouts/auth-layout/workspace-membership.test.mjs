/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { test } from "node:test";
import assert from "node:assert/strict";
import { matchesMembership, verifyMembership } from "./workspace-membership.ts";

const member = { id: "membership", member: "alice", workspace: "wiki" };

test("a verified workspace membership cannot be reused across accounts or workspaces", async () => {
  assert.equal(matchesMembership(member, "alice", "wiki"), true);
  assert.equal(matchesMembership(member, "bob", "wiki"), false);
  assert.equal(matchesMembership(member, "alice", "other"), false);
  assert.equal(matchesMembership({ ...member, is_active: false }, "alice", "wiki"), false);
  assert.equal(await verifyMembership(async () => ({}), "alice", "wiki"), false);
});

test("a permission denial replaces the previous result, even if a later refresh fails", async () => {
  const denials = await Promise.all(
    [401, 403, 404].map((status) =>
      verifyMembership(
        async () => {
          throw { status };
        },
        "alice",
        "wiki"
      )
    )
  );
  assert.deepEqual(denials, [false, false, false]);
  let verified = denials[0];
  await assert.rejects(async () => {
    verified = await verifyMembership(
      async () => {
        throw undefined;
      },
      "alice",
      "wiki"
    );
  });
  assert.equal(verified, false);
});

test("a transient network failure leaves a previously verified editor mounted", async () => {
  let verified = await verifyMembership(async () => member, "alice", "wiki");
  await assert.rejects(async () => {
    verified = await verifyMembership(
      async () => {
        throw new Error("offline");
      },
      "alice",
      "wiki"
    );
  });
  assert.equal(verified, true);
});
