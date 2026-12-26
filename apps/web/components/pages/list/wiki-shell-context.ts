/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { createContext, useContext } from "react";
import type { WikiNode } from "./wiki-position";

export type CreateTarget = {
  kind: "create";
  anchor?: WikiNode;
  placement?: "after" | "inside";
  access: number;
};

export type TreeTask = CreateTarget | { kind: "move" | "archive" | "rename"; anchor: WikiNode };
export const WikiShellContext = createContext<{
  collapsed: boolean;
  toggle: () => void;
  create: (isPrivate: boolean) => void;
  canCreate: boolean;
  loading: boolean;
  failed: boolean;
  refresh: () => void;
  visibleIds: Set<string>;
  nodes: WikiNode[];
} | null>(null);

export function useWikiShell() {
  return useContext(WikiShellContext);
}
