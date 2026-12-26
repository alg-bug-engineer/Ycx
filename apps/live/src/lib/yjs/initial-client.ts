/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { createHash } from "node:crypto";

// Replicas and reconnects loading HTML before the first edit must produce
// identical Yjs operations. Reserve this ID for a one-shot bootstrap Doc.
// The actual workspace and its editors keep their own random client IDs.
export const initialClientId = (room: string, part: "body" | "title") =>
  createHash("sha256").update(`${room}/${part}`).digest().readUInt32LE(0);
