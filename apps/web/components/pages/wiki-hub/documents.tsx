/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { Link } from "react-router";
import type { SWRResponse } from "swr";
import { Button } from "@makeplane/propel/components/button";
import { Tab, Tabs, TabsList, TabsPanel } from "@makeplane/propel/components/tabs";
import { CodeOutline, FolderOutline, LockedOutline, PagesOutline, StarFilled } from "@makeplane/propel/icons";
import { useWikiShell } from "../list/wiki-shell-context";
import type { WikiApp } from "../wiki-app/api";
import { calendarDate, homeRows } from "./hub";
import type { HomeRow, WikiHome } from "./hub";

const groups = [
  { id: "recent", label: "最近阅读", empty: "最近打开的文档和知识应用会显示在这里。" },
  { id: "updates", label: "最近更新", empty: "暂无更新。新建文档或发布知识应用后，就能在这里找到它。" },
  { id: "favorites", label: "我的收藏", empty: "点击文档右上角的星标，即可加入收藏。" },
] as const;

type Props = {
  workspaceSlug: string;
  projectId: string;
  home: SWRResponse<WikiHome>;
  apps: SWRResponse<WikiApp[]>;
};

function Rows({ items, empty, loading }: { items: HomeRow[]; empty: string; loading: boolean }) {
  const [expanded, setExpanded] = useState(false);
  if (!items.length)
    return (
      <p role="status" className="py-5 text-body-sm-regular text-secondary">
        {loading ? "正在加载…" : empty}
      </p>
    );
  return (
    <ul className="mt-1">
      {items.slice(0, expanded ? items.length : 8).map((row) => {
        const Symbol = row.kind === "app" ? CodeOutline : row.folder ? FolderOutline : PagesOutline;
        return (
          <li key={row.kind + ":" + row.id}>
            <Link
              to={row.url}
              preventScrollReset={row.kind === "app"}
              className="-mx-2 flex min-h-11 items-center gap-2 rounded-lg px-2 hover:bg-layer-1"
            >
              {row.kind === "issue" ? (
                <span className="max-w-[40%] shrink-0 truncate text-body-xs-medium text-secondary">{row.issueKey}</span>
              ) : (
                <Symbol
                  aria-label={row.kind === "app" ? "知识应用" : "文档"}
                  className={
                    row.kind === "app" ? "size-4 shrink-0 text-accent-primary" : "size-4 shrink-0 text-tertiary"
                  }
                />
              )}
              <span className="truncate text-body-sm-medium" title={row.title}>
                {row.title}
              </span>
              {row.private && <LockedOutline aria-label="私有" className="size-3.5 shrink-0 text-tertiary" />}
              {row.favorite && (
                <StarFilled aria-label="已收藏" className="size-3.5 shrink-0 text-label-yellow-icon-strong" />
              )}
              <span className="ml-auto shrink-0 text-caption-md-regular text-tertiary">{calendarDate(row.date)}</span>
            </Link>
          </li>
        );
      })}
      {items.length > 8 && (
        <li className="mt-2">
          <Button
            variant="ghost"
            size="sm"
            stretch="auto"
            aria-expanded={expanded}
            label={expanded ? "收起" : "再显示 " + (items.length - 8) + " 篇"}
            onClick={() => setExpanded(!expanded)}
          />
        </li>
      )}
    </ul>
  );
}

function Failed({ refresh }: { refresh: () => void }) {
  return (
    <div role="alert" className="flex items-center gap-3 py-5 text-body-sm-regular text-secondary">
      加载失败
      <Button variant="secondary" size="sm" stretch="auto" label="重试" onClick={refresh} />
    </div>
  );
}

export function WikiDocuments({ workspaceSlug, projectId, home, apps }: Props) {
  const wiki = useWikiShell();
  const [selected, setSelected] = useState<string>();
  const rows = homeRows(
    workspaceSlug,
    projectId,
    home.error ? undefined : home.data,
    wiki?.nodes ?? [],
    apps.error ? [] : (apps.data ?? [])
  );
  function retry() {
    if (home.error) void home.mutate();
    if (apps.error) void apps.mutate();
    if (wiki?.failed) wiki.refresh();
  }
  return (
    <div className="min-w-0 space-y-7">
      <section aria-label="知识库文档">
        <Tabs
          variant="underline"
          value={selected ?? (!rows.recent.length && rows.updates.length ? "updates" : "recent")}
          onValueChange={setSelected}
        >
          <div className="flex min-h-10 w-full items-end overflow-x-auto border-b border-subtle">
            <TabsList aria-label="文档列表">
              {groups.map(({ id, label }) => (
                <Tab key={id} value={id} label={label} />
              ))}
            </TabsList>
          </div>
          {groups.map(({ id, empty }) => {
            const favorites = id === "favorites";
            const failed = wiki?.failed || (!favorites && (home.error || (apps.error && !rows[id].length)));
            const loading = !!wiki?.loading || (!favorites && (home.isLoading || apps.isLoading));
            return (
              <TabsPanel key={id} value={id}>
                {failed ? <Failed refresh={retry} /> : <Rows items={rows[id]} loading={loading} empty={empty} />}
              </TabsPanel>
            );
          })}
        </Tabs>
      </section>
      <section aria-label="我负责的卡片">
        <h2 className="border-b border-subtle pb-2 text-body-sm-semibold">我负责的卡片</h2>
        {home.error ? (
          <Failed refresh={retry} />
        ) : (
          <Rows items={rows.assigned} loading={home.isLoading} empty="当前没有指派给你的卡片。" />
        )}
      </section>
    </div>
  );
}
