/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { WikiNode } from "../list/wiki-position";
import type { WikiApp } from "../wiki-app/api";

export const applicationFormats = ".html,.htm,.zip";
export const maxTitleLength = 150;

export function fileProblem(file: Pick<File, "name" | "size">) {
  if (!/\.(?:html?|zip)$/i.test(file.name)) return "请选择 HTML 文件或 ZIP 压缩包。";
  if (!file.size) return "文件为空，请重新选择。";
  if (file.size > 16 * 1024 * 1024) return "文件超过 16 MiB，请精简后再导入。";
}

export function appParams(current: URLSearchParams, appId?: string) {
  const next = new URLSearchParams(current);
  next.delete("term");
  if (appId) next.set("app", appId);
  else next.delete("app");
  return next;
}

export type WikiHomeItem = {
  kind: "app" | "page" | "issue";
  id: string;
  project_id: string;
  title: string;
  updated_at: string;
  visited_at?: string;
  issue_key?: string;
};
export type WikiHome = { assigned: WikiHomeItem[]; recent: WikiHomeItem[]; updates: WikiHomeItem[] };
export type HomeRow = {
  id: string;
  kind: WikiHomeItem["kind"];
  title: string;
  date: string | number;
  url: string;
  private?: boolean;
  favorite?: boolean;
  folder?: boolean;
  issueKey?: string;
};

export function homeRows(
  slug: string,
  projectId: string,
  home: WikiHome | undefined,
  pages: WikiNode[],
  apps: Pick<WikiApp, "id" | "project_id" | "title" | "is_private">[]
) {
  const base = "/" + encodeURIComponent(slug) + "/projects/";
  const wiki = base + encodeURIComponent(projectId) + "/pages";
  const documents = new Map<string, HomeRow>();
  const available = new Map<string, HomeRow>();
  for (const item of pages) {
    documents.set(item.id, {
      kind: "page",
      id: item.id,
      title: item.name,
      date: item.updated ?? 0,
      private: item.access === 1,
      favorite: item.favorite,
      folder: item.folder,
      url: wiki + "/" + encodeURIComponent(item.id),
    });
  }
  for (const item of apps) {
    if (item.project_id !== projectId) continue;
    available.set(item.id, {
      kind: "app",
      id: item.id,
      title: item.title,
      date: 0,
      private: item.is_private,
      url: wiki + "?" + new URLSearchParams({ app: item.id }),
    });
  }
  // Visit entries are pointers only. Resolve current names and access before displaying any history.
  function documentsFor(group: "recent" | "updates") {
    const seen = new Set<string>();
    const rows: HomeRow[] = [];
    for (const item of home?.[group] ?? []) {
      const key = item.kind + ":" + item.id;
      if (item.project_id !== projectId || seen.has(key)) continue;
      const row =
        item.kind === "page" ? documents.get(item.id) : item.kind === "app" ? available.get(item.id) : undefined;
      if (!row) continue;
      seen.add(key);
      rows.push({ ...row, date: group === "recent" ? (item.visited_at ?? item.updated_at) : item.updated_at });
    }
    return rows;
  }
  const assigned: HomeRow[] = (home?.assigned ?? []).flatMap((item) =>
    item.kind === "issue" && item.project_id && item.id
      ? [
          {
            kind: "issue" as const,
            id: item.id,
            issueKey: item.issue_key,
            title:
              item.issue_key && item.title.startsWith(item.issue_key + " ")
                ? item.title.slice(item.issue_key.length + 1)
                : item.title,
            date: item.updated_at,
            url: base + encodeURIComponent(item.project_id) + "/issues/" + encodeURIComponent(item.id),
          },
        ]
      : []
  );
  const favorites = Array.from(documents.values()).filter((row) => row.favorite);
  favorites.sort((a, b) => Number(b.date) - Number(a.date));
  return { assigned, recent: documentsFor("recent"), updates: documentsFor("updates"), favorites };
}

const monthDay = new Intl.DateTimeFormat("zh-CN", { month: "short", day: "numeric" });
const fullDate = new Intl.DateTimeFormat("zh-CN");

export function calendarDate(value: number | string) {
  const date = new Date(value);
  if (!value || !Number.isFinite(date.getTime())) return "";
  const today = new Date();
  if (date.toDateString() === today.toDateString()) return "今天";
  return (date.getFullYear() === today.getFullYear() ? monthDay : fullDate).format(date);
}
