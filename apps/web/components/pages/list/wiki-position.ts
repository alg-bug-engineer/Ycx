/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

export type WikiNode = {
  id: string;
  name: string;
  parent: string | null;
  sort_order?: number;
  access: number;
  folder: boolean;
  favorite?: boolean;
  updated?: number;
  editable: boolean;
  canArchive: boolean;
};

export type Placement = "before" | "inside" | "after";
export type Position = { parent: string | null; before_id: string | null };

export function byPosition(a: Pick<WikiNode, "id" | "sort_order">, b: Pick<WikiNode, "id" | "sort_order">) {
  return (a.sort_order ?? 0) - (b.sort_order ?? 0) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
}

// The server assigns ranks. Anchor moves to a sibling so equal or renumbered ranks remain unambiguous.
export function placeAt(nodes: WikiNode[], anchor: WikiNode, placement: Placement, omit?: string): Position {
  if (placement === "inside") return { parent: anchor.id, before_id: null };
  if (placement === "before") return { parent: anchor.parent, before_id: anchor.id };
  const next = nodes.find(
    (node) =>
      node.parent === anchor.parent && node.access === anchor.access && node.id !== omit && byPosition(node, anchor) > 0
  );
  return { parent: anchor.parent, before_id: next?.id ?? null };
}

export function moveAllowed(nodes: WikiNode[], source: WikiNode, position: Position) {
  const byId = new Map(nodes.map((item) => [item.id, item]));
  const current = byId.get(source.id);
  if (
    !source.editable ||
    !Number.isFinite(source.sort_order) ||
    !current?.editable ||
    current.access !== source.access ||
    current.parent !== source.parent ||
    current.sort_order !== source.sort_order
  )
    return false;
  const seen = new Set([source.id]);
  let parent = position.parent;
  while (parent) {
    const target = byId.get(parent);
    if (!target || seen.has(parent) || target.access !== source.access) return false;
    if (parent === position.parent && !target.editable) return false;
    seen.add(parent);
    parent = target.parent;
  }
  if (position.before_id) {
    const next = byId.get(position.before_id);
    if (!next || next.id === source.id || next.parent !== position.parent || next.access !== source.access)
      return false;
  }
  return position.parent !== source.parent || position.before_id !== placeAt(nodes, source, "after").before_id;
}

export function stepPosition(nodes: WikiNode[], source: WikiNode, delta: -1 | 1): Position | undefined {
  const siblings = nodes.filter((n) => n.parent === source.parent && n.access === source.access);
  const index = siblings.findIndex((n) => n.id === source.id);
  const next = siblings[index + delta];
  if (index < 0 || !next) return;
  return placeAt(nodes, next, delta < 0 ? "before" : "after", source.id);
}

export function dropPlacement(offset: number): Placement {
  if (offset < 0.27) return "before";
  if (offset > 0.73) return "after";
  return "inside";
}

export type LastMove = {
  id: string;
  name: string;
  from: Position;
  parent: string | null;
  sort_order: number;
};

export function canUndoMove(nodes: WikiNode[], undo: LastMove) {
  const current = nodes.find((n) => n.id === undo.id);
  return (
    !!current &&
    current.parent === undo.parent &&
    current.sort_order === undo.sort_order &&
    moveAllowed(nodes, current, undo.from)
  );
}
