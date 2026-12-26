/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */
import assert from "node:assert/strict";
import test from "node:test";
import { wikiLink, runnerUrl, issueCitation } from "./links.ts";

const site = "https://plane.example.test";

test("stable links preserve IDs without injecting query parameters or pinning a release", () => {
  const term = "中文/#?&app=bad";
  const target = new URL(wikiLink("演示项目", "project", "abc", term), site);
  assert.equal(decodeURIComponent(target.pathname), "/演示项目/projects/project/pages");
  assert.deepEqual(
    [...target.searchParams],
    [
      ["app", "abc"],
      ["term", term],
    ]
  );
  assert.equal(wikiLink("team", "project", "abc"), "/team/projects/project/pages?app=abc");
});

test("the preview runner receives only a nonce in its fragment", () => {
  for (const origin of [site, "https://preview.example.test", "http://127.0.0.1:51377"]) {
    assert.equal(runnerUrl(origin, site, "abcd"), origin + "/wiki-runner.html#abcd");
  }
  assert.equal(runnerUrl("", site, "abcd"), site + "/wiki-runner.html#abcd");
});

test("reject insecure remote, credential-bearing and non-root preview URLs", () => {
  for (const bad of [
    "http://insecure.example.test",
    "https://user@host",
    site + "/redirect",
    site + "?q=1",
    site + "#abc",
    "data:text/html,abc",
    "javascript:void(0)",
  ]) {
    assert.throws(() => runnerUrl(bad, site, "abcd"));
  }
});

test("only discussion and delivery evidence link to a comment", () => {
  const base = "/team/projects/project/issues/item";
  for (const type of ["comment", "delivery"])
    assert.equal(issueCitation("team", "project", "item", type, "note"), base + "#comment-note");
  for (const type of ["issue", "progress", "activity"])
    assert.equal(issueCitation("team", "project", "item", type, "note"), base);
});
