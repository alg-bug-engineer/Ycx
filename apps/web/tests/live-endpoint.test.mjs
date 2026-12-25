/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import assert from "node:assert/strict";
import test from "node:test";

for (const [value, expected] of [
  [undefined, "/live/collaboration"],
  ["", "/live/collaboration"],
  [" /custom/live/ ", "/custom/live/collaboration"],
  ["/", "/collaboration"],
]) {
  test(`collaboration endpoint for VITE_LIVE_BASE_PATH=${JSON.stringify(value)}`, async (t) => {
    const original = process.env.VITE_LIVE_BASE_PATH;
    t.after(() => {
      if (original === undefined) delete process.env.VITE_LIVE_BASE_PATH;
      else process.env.VITE_LIVE_BASE_PATH = original;
    });
    if (value === undefined) delete process.env.VITE_LIVE_BASE_PATH;
    else process.env.VITE_LIVE_BASE_PATH = value;
    const { LIVE_BASE_PATH } = await import(
      `../../../packages/constants/src/endpoints.ts?case=${encodeURIComponent(value)}`
    );
    assert.equal(`${LIVE_BASE_PATH}/collaboration`, expected);
  });
}
