/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import useSWR from "swr";
import { AddOutline, FolderOutline, HomeOutline, PagesOutline } from "@makeplane/propel/icons";
import { EPageAccess } from "@plane/constants";
import { setToast } from "@plane/blocks/toast";
import { EPageStoreType, usePageStore } from "@/hooks/store";
import { wikiFolders } from "@/components/pages/list/tree";

type Props = { workspaceSlug: string; projectId: string; onOpen: () => void; canCreate: boolean };
export const WikiNavigation = observer(function WikiNavigation({ workspaceSlug, projectId, onOpen, canCreate }: Props) {
  const store = usePageStore(EPageStoreType.PROJECT);
  const router = useRouter();
  const pathname = usePathname().replace(/\/$/, "");
  const listType = useSearchParams().get("type");
  const base = `/${workspaceSlug}/projects/${projectId}/pages`;
  const [draft, setDraft] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const { error, mutate } = useSWR(`PROJECT_PAGES_${projectId}`, () => store.fetchPagesList(workspaceSlug, projectId), {
    revalidateOnFocus: false,
  });
  const pages = store.getCurrentProjectPageIds(projectId).flatMap((id) => store.getPageById(id) ?? []);
  const folders = wikiFolders(pages);
  async function create() {
    const name = draft?.trim();
    if (!name || saving || !canCreate) return;
    if (folders.some((p) => p.name?.trim() === name)) {
      setToast({ type: "error", title: "已有同名目录，请换一个名称" });
      return;
    }
    setSaving(true);
    try {
      const page = await store.createPage(
        { name, parent: null, access: EPageAccess.PUBLIC, logo_props: { in_use: "emoji", emoji: { value: "128193" } } },
        { workspaceSlug, projectId }
      );
      if (!page?.id) throw new Error("Missing page ID");
      setDraft(null);
      router.push(base + "/" + page.id);
      onOpen();
    } catch {
      setToast({ type: "error", title: "新建目录失败，请检查项目权限" });
    } finally {
      setSaving(false);
    }
  }
  const row =
    "flex min-h-8 min-w-0 items-center gap-2 rounded px-2 text-sm text-secondary hover:bg-layer-2 aria-[current=page]:bg-layer-3 aria-[current=page]:text-primary";
  return (
    <>
      <Link
        className={row}
        href={base}
        onClick={onOpen}
        aria-current={pathname === base && !listType ? "page" : undefined}
      >
        <HomeOutline className="size-4" />
        知识库首页
      </Link>
      <Link
        className={row}
        href={base + "?type=public"}
        onClick={onOpen}
        aria-current={pathname === base && listType ? "page" : undefined}
      >
        <PagesOutline className="size-4" />
        全部文档
      </Link>
      {folders.map((page) => (
        <Link
          key={page.id}
          className={row}
          href={base + "/" + page.id}
          onClick={onOpen}
          title={page.name}
          aria-current={pathname === base + "/" + page.id ? "page" : undefined}
        >
          <FolderOutline className="size-4 shrink-0" />
          <span className="truncate">{page.name || "未命名目录"}</span>
        </Link>
      ))}
      {error && (
        <button type="button" className={row} onClick={() => void mutate()}>
          重新加载目录
        </button>
      )}
      {canCreate &&
        (draft === null ? (
          <button type="button" className={row} onClick={() => setDraft("")}>
            <AddOutline className="size-4" />
            新建同级目录
          </button>
        ) : (
          <form
            className="p-1"
            onSubmit={(e) => {
              e.preventDefault();
              void create();
            }}
          >
            <input
              ref={(el) => {
                if (el && document.activeElement !== el) el.focus();
              }}
              aria-label="目录名称"
              placeholder="目录名称"
              disabled={saving}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              maxLength={100}
              onKeyDown={(e) => {
                e.stopPropagation();
                if (e.key === "Escape") setDraft(null);
              }}
              className="text-sm w-full rounded border border-strong bg-surface-1 px-2 py-1"
            />
            <div className="text-xs mt-1 flex items-center gap-2">
              <span className="mr-auto text-tertiary">项目内公开</span>
              <button type="button" disabled={saving} onClick={() => setDraft(null)}>
                取消
              </button>
              <button type="submit" disabled={saving || !draft.trim()} className="text-accent-primary">
                创建
              </button>
            </div>
          </form>
        ))}
    </>
  );
});
