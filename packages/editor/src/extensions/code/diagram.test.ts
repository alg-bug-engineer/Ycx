/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { it, expect } from "vitest";
import { diagramSource } from "./diagram";
it("recognizes imported fences and language blocks only", () => {
  expect(diagramSource("```mermaid\nflowchart TD\nA --> B\n```")).toBe("flowchart TD\nA --> B");
  expect(diagramSource("graph TD", "mermaid")).toBe("graph TD");
  expect(diagramSource("graph TD", "js")).toBe("");
});
