/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useLayoutEffect, useRef } from "react";
import { hasWikiNavigation, removalTarget } from "./tree";
import { useWikiShell } from "./wiki-shell-context";
import { observer } from "mobx-react";
import { useParams, useNavigate } from "react-router";
import { setToast } from "@plane/blocks/toast";
import { EPageAccess } from "@plane/constants";
import type { TPageNavigationTabs } from "@plane/types";
import { ListLayout } from "@/components/core/list";
import { EPageStoreType, usePageStore } from "@/hooks/store";
import { useProject } from "@/hooks/store/use-project";
import { PageListBlock } from "./block";
import { PageActions } from "../dropdowns";
import { DocumentDirectory } from "./directory";

type Props = { pageType?: TPageNavigationTabs; storeType?: EPageStoreType; children?: React.ReactNode };
export const PagesListRoot = observer(function PagesListRoot({
  pageType,
  storeType = EPageStoreType.PROJECT,
  children,
}: Props) {
  const { workspaceSlug, projectId, pageId } = useParams();
  const navigate = useNavigate();
  const store = usePageStore(storeType);
  const { currentProjectDetails } = useProject();
  const wiki = useWikiShell();
  const current = pageId ? store.getPageById(pageId) : undefined;
  const previous = useRef<{
    base: string;
    id: string;
    tab: TPageNavigationTabs;
    entries: { id: string; parent?: string | null }[];
  } | null>(null);
  const base = `/${workspaceSlug}/projects/${projectId}/pages`;
  const last = previous.current;
  const removed =
    !pageType &&
    last &&
    last.base === base &&
    last.id === pageId &&
    (!current || (current.archived_at && last.tab !== "archived"))
      ? last
      : null;
  const tab =
    pageType ??
    removed?.tab ??
    (current?.archived_at ? "archived" : current?.access === EPageAccess.PRIVATE ? "private" : "public");
  const indexHref = hasWikiNavigation(currentProjectDetails) ? base + "?type=" + tab : base;
  const storedIds =
    (pageType ? store.getCurrentProjectFilteredPageIdsByTab(tab) : store.getCurrentProjectPageIdsByTab(tab)) ?? [];
  const ids = wiki ? storedIds.filter((id) => wiki.visibleIds.has(id)) : storedIds;
  const entries = ids.flatMap((id) => {
    const page = store.getPageById(id);
    return page
      ? [
          {
            id,
            name: page.name?.trim() || "未命名文档",
            parent: page.parent,
            editable: page.canCurrentUserEditPage && !page.is_locked && !page.archived_at,
          },
        ]
      : [];
  });
  useLayoutEffect(() => {
    if (removed) {
      const target = removalTarget(removed.entries, removed.id, new Set(ids));
      const list = removed.tab === "public" ? indexHref : base + "?type=" + removed.tab;
      void navigate(target ? base + "/" + target : list, { replace: true });
      return;
    }
    const sorted = wiki && tab !== "archived" ? wiki.nodes.filter((page) => page.access === current?.access) : entries;
    previous.current = !pageType && pageId && current ? { base, id: pageId, tab, entries: sorted } : null;
  });
  if (wiki && pageType) {
    return (
      <ListLayout>
        {ids.map((id) => (
          <PageListBlock key={id} pageId={id} storeType={storeType} />
        ))}
      </ListLayout>
    );
  }
  if (wiki) return <div className="relative h-full min-h-0 min-w-0 overflow-hidden">{children}</div>;
  async function create(parent?: string) {
    try {
      const page = await store.createPage({
        parent,
        access: tab === "private" ? EPageAccess.PRIVATE : EPageAccess.PUBLIC,
      });
      if (!page?.id) throw new Error("Missing page");
      void navigate(base + "/" + page.id);
    } catch {
      setToast({ type: "error", title: "新建文档失败，请刷新后重试" });
    }
  }
  async function move(id: string, parent: string | null) {
    try {
      const page = store.getPageById(id);
      if (!page) throw new Error("Missing page");
      await page.update({ parent });
      setToast({ type: "success", title: "文档已移动" });
    } catch {
      setToast({ type: "error", title: "移动失败，请刷新后重试" });
    }
  }
  const content = (
    <DocumentDirectory
      key={projectId}
      entries={entries}
      current={pageId}
      base={base}
      indexHref={indexHref}
      create={store.canCurrentUserCreatePage && tab !== "archived" ? create : undefined}
      move={move}
      actions={(id) => {
        const page = store.getPageById(id);
        return page ? (
          <PageActions
            page={page}
            storeType={storeType}
            optionsOrder={["rename", "directory-move", "copy-link", "make-a-copy", "archive-restore", "delete"]}
          />
        ) : null;
      }}
      listRow={pageType ? (id) => <PageListBlock pageId={id} storeType={storeType} /> : undefined}
    >
      {children}
    </DocumentDirectory>
  );
  return pageType ? <ListLayout>{content}</ListLayout> : content;
});
