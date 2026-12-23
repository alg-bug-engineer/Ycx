/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

export function lineage(id: string, parents: Map<string, string | null | undefined>) {
  const path: string[] = [];
  const seen = new Set([id]);
  let next = parents.get(id);
  while (next && parents.has(next) && !seen.has(next)) {
    path.push(next);
    seen.add(next);
    next = parents.get(next);
  }
  return next && seen.has(next) ? [] : path;
}

export type Entry = { id: string; name: string; parent?: string | null; editable: boolean };
export function directory(entries: Entry[], query = "", closed = new Set<string>()) {
  const byId = new Map(entries.map((e) => [e.id, e]));
  const parents = new Map(entries.map((e) => [e.id, e.parent]));
  const groups = new Map<string, Entry[]>();
  const paths = new Map<string, string[]>();
  const visible = new Set<string>();
  const term = query.trim().toLowerCase();
  for (const entry of entries) {
    const path = lineage(entry.id, parents);
    paths.set(entry.id, path);
    const key = path[0] ?? "";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key)?.push(entry);
    if (entry.name.toLowerCase().includes(term)) {
      visible.add(entry.id);
      for (const id of path) visible.add(id);
    }
  }
  const rows: (Entry & { depth: number; open: boolean; branch: boolean })[] = [];
  function visit(key: string, depth: number) {
    for (const entry of groups.get(key) ?? []) {
      if (!visible.has(entry.id)) continue;
      const open = !!term || !closed.has(entry.id);
      const branch = groups.get(entry.id)?.some((e) => visible.has(e.id)) ?? false;
      rows.push({ ...entry, depth, open, branch });
      if (open && branch) visit(entry.id, depth + 1);
    }
  }
  visit("", 0);
  const ancestors = (id: string) =>
    (paths.get(id) ?? []).reduceRight<Entry[]>((items, key) => {
      items.push(byId.get(key)!);
      return items;
    }, []);
  return {
    rows,
    ancestors,
    targets: (id: string) =>
      entries.filter((e) => e.id !== id && parents.get(id) !== e.id && !paths.get(e.id)?.includes(id)),
  };
}

export function wikiName(props?: object | null) {
  const title = props && "wiki_title" in props ? props.wiki_title : undefined;
  return typeof title === "string" && title.trim() ? title.trim() : "知识库";
}

type WikiPage = {
  id?: string;
  parent?: string | null;
  access?: number;
  archived_at?: string | null;
  logo_props?: { emoji?: { value?: string } };
};
export function wikiFolders<T extends WikiPage>(pages: T[]) {
  const visible = pages.filter((p) => p.access === 0 && !p.archived_at);
  const parents = new Set(visible.map((p) => p.parent).filter(Boolean));
  return visible.filter((p) => p.id && !p.parent && (parents.has(p.id) || p.logo_props?.emoji?.value === "128193"));
}

// Only navigate within the original directory, never into the removed subtree.
export function removalTarget(entries: Pick<Entry, "id" | "parent">[], id: string, remaining: Set<string>) {
  const index = entries.findIndex((e) => e.id === id);
  if (index < 0) return;
  const parent = entries[index].parent ?? null;
  const sibling = (e: Pick<Entry, "id" | "parent">) => (e.parent ?? null) === parent && remaining.has(e.id);
  for (let i = index + 1; i < entries.length; i++) if (sibling(entries[i])) return entries[i].id;
  for (let i = index - 1; i >= 0; i--) if (sibling(entries[i])) return entries[i].id;
  return parent && remaining.has(parent) ? parent : entries.find((e) => !e.parent && remaining.has(e.id))?.id;
}

export function hasWikiNavigation(project?: { identifier?: string; page_view?: boolean } | null) {
  return project?.identifier === "WIKI" && !!project.page_view;
}
