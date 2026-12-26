/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { computed } from "mobx";
import { observer } from "mobx-react";
import { useNavigate } from "react-router";
import useSWR from "swr";
import { EPageAccess } from "@plane/constants";
import type { TPage } from "@plane/types";
import { setToast } from "@plane/blocks/toast";
import { EPageStoreType, usePageStore } from "@/hooks/store";
import { useUser } from "@/hooks/store/user";
import useSize from "@/hooks/use-window-size";
import { MoveDocument } from "./directory";
import { WikiShellContext } from "./wiki-shell-context";
import type { TreeTask } from "./wiki-shell-context";
import { byPosition, canUndoMove, moveAllowed, placeAt } from "./wiki-position";
import type { WikiNode, Position, LastMove } from "./wiki-position";
import { WikiTree } from "./wiki-tree";
import { WikiTaskDialog } from "./wiki-dialogs";

type Props = { workspaceSlug: string; projectId: string; pageId?: string; title: string; children: ReactNode };

export const WikiShell = observer(function WikiShell({ workspaceSlug, projectId, pageId, title, children }: Props) {
  const base = `/${workspaceSlug}/projects/${projectId}/pages`;
  const navigate = useNavigate();
  const store = usePageStore(EPageStoreType.PROJECT);
  const { data: user } = useUser();
  const { data, error, mutate } = useSWR(user?.id ? ["wiki-pages", workspaceSlug, projectId, user.id] : null, () =>
    store.fetchPagesList(workspaceSlug, projectId)
  );
  const [task, setTask] = useState<TreeTask>();
  const [busy, setBusy] = useState(false);
  const [undo, setUndo] = useState<LastMove>();
  const [expanded, setExpanded] = useState<string[]>([]);
  const [minimized, setMinimized] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const [width] = useSize();
  const mobile = width < 820;
  const collapsed = mobile ? !drawer : minimized;
  const toggle = useCallback(() => (mobile ? setDrawer((value) => !value) : setMinimized((value) => !value)), [mobile]);
  const canCreate = !!data && !error && store.canCurrentUserCreatePage;

  // MobX observes property changes even when SWR retains the same list of IDs.
  const { nodes, visibleIds } = useMemo(
    () =>
      computed(() => {
        const items: WikiNode[] = [];
        const ids = new Set<string>();
        if (!error)
          for (const { id } of data ?? []) {
            const page = id && store.getPageById(id);
            if (!id || !page || page.deleted_at || !page.canCurrentUserAccessPage || page.access === undefined)
              continue;
            ids.add(id);
            if (page.archived_at) continue;
            items.push({
              id,
              parent: page.parent ?? null,
              access: page.access,
              sort_order: page.sort_order,
              name: page.name?.trim() || "未命名文档",
              favorite: !!page.is_favorite,
              updated: page.updated_at ? new Date(page.updated_at).getTime() : 0,
              folder: page.logo_props?.emoji?.value === "128193",
              editable: canCreate && page.canCurrentUserEditPage && !page.is_locked,
              canArchive: canCreate && page.canCurrentUserArchivePage,
            });
          }
        items.sort((a, b) => a.access - b.access || byPosition(a, b));
        return { nodes: items, visibleIds: ids };
      }),
    [canCreate, data, error, store]
  ).get();
  const create = useCallback(
    (isPrivate: boolean) => {
      if (canCreate) setTask({ kind: "create", access: isPrivate ? EPageAccess.PRIVATE : EPageAccess.PUBLIC });
    },
    [canCreate]
  );
  const requestMove = useMemo(
    () =>
      !canCreate
        ? null
        : (id: string) => {
            const anchor = nodes.find((node) => node.id === id);
            if (anchor?.editable) setTask({ kind: "move", anchor });
          },
    [nodes, canCreate]
  );
  const refresh = useCallback(() => {
    void mutate().catch(() => setToast({ type: "error", title: "无法刷新目录，请重新加载。" }));
  }, [mutate]);
  const context = useMemo(
    () => ({ collapsed, toggle, create, nodes, visibleIds, canCreate, refresh, loading: !data, failed: !!error }),
    [collapsed, toggle, create, nodes, visibleIds, canCreate, refresh, data, error]
  );
  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    try {
      await action();
      setTask(undefined);
    } catch {
      setToast({ type: "error", title: "操作未完成，请检查权限和最新目录后重试。" });
    } finally {
      refresh();
      setBusy(false);
    }
  }
  function move(source: WikiNode, position: Position, reverse = false) {
    const page = store.getPageById(source.id);
    if (!page || !moveAllowed(nodes, source, position)) {
      setToast({ type: "error", title: "此位置不可用，请重新选择。" });
      return;
    }
    const from = placeAt(nodes, source, "after");
    const payload = { ...position, expected_parent: source.parent, expected_sort_order: source.sort_order };
    // Wait for the atomic write before changing the tree, including expanded folders.
    void run(async () => {
      const result = await page.update(payload);
      if (!result || typeof result.sort_order !== "number") throw new Error("Missing page position");
      setUndo(
        reverse
          ? undefined
          : { id: source.id, name: source.name, from, parent: result.parent ?? null, sort_order: result.sort_order }
      );
      setExpanded([source.id]);
      if (reverse) setToast({ type: "success", title: "已撤销移动" });
    });
  }
  function revert() {
    if (!undo || busy) return;
    const current = nodes.find((n) => n.id === undo.id);
    if (!current || !canUndoMove(nodes, undo)) {
      setUndo(undefined);
      setToast({ type: "error", title: "目录已变化，无法直接撤销。请使用「移动到」重新选择位置。" });
      return;
    }
    move(current, undo.from, true);
  }
  function confirmCreation(payload: Partial<TPage> & { before_id: string | null }) {
    void run(async () => {
      const page = await store.createPage(payload, { workspaceSlug, projectId });
      if (!page?.id) throw new Error("Missing page");
      setDrawer(false);
      setExpanded([page.id]);
      void navigate(base + "/" + page.id + "?edit=1");
    });
  }
  return (
    <WikiShellContext.Provider value={context}>
      <WikiTree
        nodes={nodes}
        base={base}
        title={title}
        current={pageId}
        workspaceSlug={workspaceSlug}
        busy={busy}
        canCreate={canCreate}
        loading={!data}
        error={!!error}
        refresh={refresh}
        task={setTask}
        expanded={expanded}
        undo={undo}
        dismiss={() => setUndo(undefined)}
        revert={revert}
        move={move}
        collapsed={collapsed}
        toggle={toggle}
        mobile={mobile}
        closeDrawer={() => setDrawer(false)}
      />
      <MoveDocument.Provider value={requestMove}>
        <div inert={mobile && !collapsed} className="flex h-full min-w-0 flex-1">
          {children}
        </div>
      </MoveDocument.Provider>
      {task && (
        <WikiTaskDialog
          task={task}
          nodes={nodes}
          busy={busy}
          canCreate={canCreate}
          onClose={() => setTask(undefined)}
          create={confirmCreation}
          move={move}
          archive={(id) =>
            void run(async () => {
              const page = store.getPageById(id);
              if (!page?.canCurrentUserArchivePage) throw new Error("Page is not available");
              await page.archive({});
              setToast({ type: "success", title: "已移入回收站，可在「归档与回收站」恢复。" });
            })
          }
          rename={(id, name) => {
            store.getPageById(id)?.updateTitle(name);
            setTask(undefined);
          }}
        />
      )}
    </WikiShellContext.Provider>
  );
});
