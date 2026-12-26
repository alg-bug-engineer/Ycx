/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useRef, useState } from "react";
import type { KeyboardEvent, DragEvent } from "react";
import { Link, useSearchParams } from "react-router";
import { Button } from "@makeplane/propel/components/button";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from "@makeplane/propel/components/menu";
import {
  AddOutline,
  ArchiveOutline,
  ArrowNarrowLeftOutline,
  ArrowDownOutline,
  ArrowUpOutline,
  ChevronRightOutline,
  CloseOutline,
  FolderOutline,
  HomeOutline,
  LeftSidePaneOutline,
  LockedOutline,
  MoreHorizontalOutline,
  PagesOutline,
  SearchOutline,
} from "@makeplane/propel/icons";
import { EPageAccess } from "@plane/constants";
import { cn } from "@plane/utils";
import { directory } from "./tree";
import type { TreeTask } from "./wiki-shell-context";
import type { WikiNode, LastMove, Placement, Position } from "./wiki-position";
import { dropPlacement, moveAllowed, placeAt, stepPosition } from "./wiki-position";

type Props = {
  nodes: WikiNode[];
  base: string;
  title: string;
  current?: string;
  workspaceSlug: string;
  busy: boolean;
  canCreate: boolean;
  loading: boolean;
  error: boolean;
  refresh: () => void;
  task: (task: TreeTask) => void;
  expanded: string[];
  undo?: LastMove;
  dismiss: () => void;
  revert: () => void;
  move: (source: WikiNode, position: Position) => void;
  collapsed: boolean;
  toggle: () => void;
  mobile: boolean;
  closeDrawer: () => void;
};

const destinations = [
  ["", "知识库首页", HomeOutline],
  ["public", "全部文档", PagesOutline],
  ["private", "私有文档", LockedOutline],
  ["archived", "归档与回收站", ArchiveOutline],
] as const;

type ActionsProps = Pick<Props, "task" | "move" | "nodes" | "busy"> & { node: WikiNode; canPlaceSibling: boolean };
function RowActions({ node, canPlaceSibling, nodes, task, move, busy }: ActionsProps) {
  const [open, setOpen] = useState(false);
  const up = open && stepPosition(nodes, node, -1);
  const down = open && stepPosition(nodes, node, 1);
  function create(placement: "inside" | "after") {
    task({ kind: "create", anchor: node, access: node.access, placement });
  }
  return (
    <div
      className={cn(
        "flex shrink-0 items-center gap-0.5 group-focus-within:opacity-100 group-hover:opacity-100",
        !open && "md:opacity-0"
      )}
    >
      {node.editable && (
        <IconButton
          aria-label={"在「" + node.name + "」下新建"}
          variant="ghost"
          size="sm"
          icon={<Icon icon={AddOutline} />}
          disabled={busy}
          onClick={() => create("inside")}
        />
      )}
      <Menu open={open} onOpenChange={setOpen}>
        <MenuTrigger
          render={
            <IconButton
              aria-label={node.name + "的更多操作"}
              disabled={busy}
              variant="ghost"
              size="sm"
              icon={<Icon icon={MoreHorizontalOutline} />}
            />
          }
        />
        <MenuContent side="bottom" align="end">
          {node.editable && (
            <>
              <MenuItem label="新建子文档" onClick={() => create("inside")} />
              <MenuItem label="下方新建同级文档" disabled={!canPlaceSibling} onClick={() => create("after")} />
              <MenuItem label="重命名" onClick={() => task({ kind: "rename", anchor: node })} />
              <MenuSeparator />
              <MenuItem
                label="上移"
                icon={<Icon icon={ArrowUpOutline} />}
                disabled={!up || !canPlaceSibling}
                onClick={() => up && move(node, up)}
              />
              <MenuItem
                label="下移"
                icon={<Icon icon={ArrowDownOutline} />}
                disabled={!down || !canPlaceSibling}
                onClick={() => down && move(node, down)}
              />
              <MenuItem label="移动到…" onClick={() => task({ kind: "move", anchor: node })} />
            </>
          )}
          {node.canArchive && (
            <MenuItem label="移入回收站" variant="danger" onClick={() => task({ kind: "archive", anchor: node })} />
          )}
        </MenuContent>
      </Menu>
    </div>
  );
}

export function WikiTree({
  nodes,
  base,
  title,
  current,
  workspaceSlug,
  busy,
  canCreate,
  loading,
  error,
  refresh,
  task,
  expanded,
  undo,
  dismiss,
  revert,
  move,
  collapsed,
  toggle,
  mobile,
  closeDrawer,
}: Props) {
  const [params] = useSearchParams();
  const active = params.get("type") ?? "";
  const [query, setQuery] = useState("");
  const [closed, setClosed] = useState(new Set<string>());
  const [dragged, setDragged] = useState<WikiNode>();
  const [drop, setDrop] = useState<{ id: string; placement: Placement }>();
  const nav = useRef<HTMLElement>(null);
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const tree = directory(nodes, query, closed);
  const path = JSON.stringify(tree.ancestors(current ?? "").map((n) => n.id));
  const movePath = JSON.stringify(tree.ancestors(expanded[0] ?? "").map((n) => n.id));
  useEffect(() => {
    const ancestors = new Set<string>(JSON.parse(path));
    setQuery("");
    setClosed((prev) => new Set([...prev].filter((id) => !ancestors.has(id))));
  }, [current, path]);
  useEffect(() => {
    if (!expanded.length) return;
    const ancestors = new Set<string>(JSON.parse(movePath));
    setQuery("");
    setClosed((prev) => new Set([...prev].filter((id) => !ancestors.has(id))));
  }, [expanded, movePath]);
  useEffect(() => {
    if (collapsed) return;
    const frame = requestAnimationFrame(() =>
      nav.current?.querySelector('[aria-current="page"]')?.scrollIntoView({ block: "nearest" })
    );
    return () => cancelAnimationFrame(frame);
  }, [current, path, collapsed, nodes.length]);
  useEffect(() => {
    if (!mobile || collapsed) return;
    nav.current?.querySelector("a")?.focus();
  }, [mobile, collapsed]);

  function expand(id: string) {
    const next = new Set(closed);
    if (!next.delete(id)) next.add(id);
    setClosed(next);
  }
  function onKey(event: KeyboardEvent<HTMLAnchorElement>, index: number, node: WikiNode) {
    const { key, altKey } = event;
    if (!["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(key)) return;
    event.preventDefault();
    event.stopPropagation();
    const row = tree.rows[index];
    if (altKey) {
      if (node.editable && !busy && (key === "ArrowUp" || key === "ArrowDown")) {
        const position = stepPosition(nodes, node, key === "ArrowUp" ? -1 : 1);
        if (position) move(node, position);
      }
      return;
    }
    let target = index;
    if (key === "ArrowUp") target--;
    if (key === "ArrowDown") target++;
    if (key === "ArrowRight" && row.branch) {
      if (!row.open) return expand(row.id);
      target++;
    }
    if (key === "ArrowLeft") {
      if (row.branch && row.open && !query.trim()) return expand(row.id);
      target = tree.rows.findIndex((item) => item.id === row.parent);
    }
    nav.current?.querySelectorAll<HTMLAnchorElement>("[data-wiki-page]")[target]?.focus();
  }
  function stopDrag() {
    setDragged(undefined);
    setDrop(undefined);
  }
  function onDrag(event: DragEvent<HTMLDivElement>, node: WikiNode, commit: boolean) {
    if (!dragged || busy) return;
    const rect = event.currentTarget.getBoundingClientRect();
    const placement = dropPlacement((event.clientY - rect.top) / rect.height);
    const position = placeAt(nodes, node, placement, dragged.id);
    if (dragged.id === node.id || node.access !== dragged.access || !moveAllowed(nodes, dragged, position)) {
      setDrop(undefined);
      return;
    }
    event.preventDefault();
    if (commit) {
      stopDrag();
      move(dragged, position);
    } else {
      event.dataTransfer.dropEffect = "move";
      if (drop?.id !== node.id || drop.placement !== placement) setDrop({ id: node.id, placement });
    }
  }
  return (
    <>
      {mobile && !collapsed && (
        <button
          type="button"
          aria-label="关闭知识库目录"
          onClick={closeDrawer}
          className="absolute inset-0 z-30 bg-black/30"
        />
      )}
      <nav
        aria-label="知识库导航"
        ref={nav}
        className={cn(
          "h-full w-[clamp(244px,20vw,340px)] shrink-0 flex-col border-r border-subtle bg-surface-1 text-body-sm-regular text-primary",
          mobile && "shadow-xl absolute inset-y-0 left-0 z-40 w-[min(330px,89vw)]",
          collapsed ? "hidden" : "flex"
        )}
        onKeyDown={(event) => {
          if (event.target instanceof HTMLInputElement) return;
          if (event.key === "Escape" && mobile) closeDrawer();
          if (undo && (event.metaKey || event.ctrlKey) && !event.shiftKey && event.key.toLowerCase() === "z") {
            event.preventDefault();
            event.stopPropagation();
            revert();
          }
        }}
      >
        <div className="flex h-12 shrink-0 items-center justify-between gap-2 border-b border-subtle px-3">
          <Link
            to={"/" + workspaceSlug + "/projects"}
            className="flex min-w-0 items-center gap-1.5 rounded px-1 py-1 text-secondary hover:bg-layer-1 hover:text-primary"
          >
            <ArrowNarrowLeftOutline className="size-4" /> 返回项目
          </Link>
          <IconButton
            aria-label="收起知识库目录"
            size="md"
            variant="ghost"
            icon={<Icon icon={LeftSidePaneOutline} />}
            onClick={toggle}
          />
        </div>
        <div className="shrink-0 space-y-0.5 p-2">
          <p className="truncate px-2 py-2 text-body-md-semibold" title={title}>
            {title}
          </p>
          {destinations.map(([type, label, Symbol]) => (
            <Link
              key={type}
              to={type ? base + "?type=" + type : base}
              onClick={closeDrawer}
              aria-current={!current && active === type ? "page" : undefined}
              className="flex h-8 items-center gap-2 rounded-md px-2 text-secondary hover:bg-layer-1 aria-[current=page]:bg-accent-primary/10 aria-[current=page]:font-medium aria-[current=page]:text-accent-primary"
            >
              <Symbol className="size-4 shrink-0" />
              {label}
            </Link>
          ))}
        </div>
        <div className="mx-3 flex h-10 shrink-0 items-center justify-between border-t border-subtle pl-1 text-body-xs-medium text-secondary">
          文档目录
          {canCreate && (
            <IconButton
              aria-label="在根目录新建"
              variant="ghost"
              size="md"
              icon={<Icon icon={AddOutline} />}
              onClick={() => task({ kind: "create", access: EPageAccess.PUBLIC })}
              disabled={busy}
            />
          )}
        </div>
        <label className="mx-3 mb-2 flex h-8 shrink-0 items-center gap-1.5 rounded-md border border-subtle px-2 text-secondary focus-within:border-accent-strong">
          <SearchOutline className="size-4 shrink-0" />
          <input
            type="search"
            aria-label="筛选文档标题"
            placeholder="筛选文档标题"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            className="min-w-0 flex-1 bg-transparent outline-none"
          />
        </label>
        <div
          className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-2 pb-4 [scrollbar-width:thin]"
          aria-busy={busy}
        >
          {error ? (
            <div className="space-y-2 p-2 text-secondary" role="alert">
              <p>无法加载目录，请检查访问权限。</p>
              <Button variant="secondary" size="sm" stretch="auto" label="重新加载" onClick={refresh} />
            </div>
          ) : (
            !tree.rows.length && (
              <p className="p-2 text-secondary">{loading ? "正在加载目录…" : query ? "未找到匹配文档" : "尚无文档"}</p>
            )
          )}
          {tree.rows.map((row, index) => {
            const node = byId.get(row.id)!;
            const placement = drop?.id === node.id ? drop.placement : undefined;
            const canPlaceSibling = !node.parent || !!byId.get(node.parent)?.editable;
            const Symbol = node.folder || row.branch ? FolderOutline : PagesOutline;
            return (
              <div
                key={node.id}
                className={cn(
                  "group relative flex min-h-8 items-center gap-0.5 rounded-md pr-1 text-secondary hover:bg-layer-1",
                  current === node.id &&
                    "bg-accent-primary/10 font-medium text-accent-primary hover:bg-accent-primary/10",
                  dragged?.id === node.id && "opacity-50",
                  placement === "inside" &&
                    "bg-accent-primary/10 ring-2 ring-(--border-color-accent-strong) ring-inset",
                  placement === "before" &&
                    "before:absolute before:inset-x-1 before:top-0 before:h-0.5 before:bg-accent-primary",
                  placement === "after" &&
                    "after:absolute after:inset-x-1 after:bottom-0 after:h-0.5 after:bg-accent-primary"
                )}
                style={{ paddingInlineStart: Math.min(7, row.depth) * 13 + 1 }}
                draggable={node.editable && !busy}
                onDragStart={(event) => {
                  if (!node.editable || busy) return event.preventDefault();
                  event.dataTransfer.effectAllowed = "move";
                  event.dataTransfer.setData("application/x-plane-page", node.id);
                  setDragged(node);
                }}
                onDragOver={(event) => onDrag(event, node, false)}
                onDragLeave={(event) => {
                  if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDrop(undefined);
                }}
                onDrop={(event) => onDrag(event, node, true)}
                onDragEnd={stopDrag}
              >
                {row.branch ? (
                  <button
                    type="button"
                    aria-expanded={row.open}
                    disabled={!!query.trim()}
                    onClick={() => expand(node.id)}
                    aria-label={(row.open ? "折叠" : "展开") + node.name}
                    className="grid size-5 shrink-0 cursor-pointer place-items-center rounded hover:bg-accent-primary/10 disabled:cursor-default"
                  >
                    <ChevronRightOutline className={cn("size-3.5", row.open && "rotate-90")} />
                  </button>
                ) : (
                  <span className="size-5 shrink-0" />
                )}
                <Link
                  to={base + "/" + node.id}
                  data-wiki-page=""
                  draggable={false}
                  aria-current={node.id === current ? "page" : undefined}
                  aria-keyshortcuts={node.editable ? "Alt+ArrowUp Alt+ArrowDown" : undefined}
                  onClick={closeDrawer}
                  onKeyDown={(event) => onKey(event, index, node)}
                  className="flex min-w-0 flex-1 items-center gap-1.5 self-stretch rounded-sm py-1"
                  title={node.name + (node.access === EPageAccess.PRIVATE ? " · 仅本人可见" : "")}
                >
                  <Symbol className="size-4 shrink-0" />
                  <span className="truncate">{node.name}</span>
                  {node.access === EPageAccess.PRIVATE && (
                    <>
                      <LockedOutline className="size-3 shrink-0" />
                      <span className="sr-only">仅本人可见</span>
                    </>
                  )}
                </Link>
                {(node.editable || node.canArchive) && (
                  <RowActions
                    node={node}
                    nodes={nodes}
                    canPlaceSibling={canPlaceSibling}
                    task={task}
                    move={move}
                    busy={busy}
                  />
                )}
              </div>
            );
          })}
        </div>
        {dragged ? (
          <p className="shrink-0 border-t border-subtle p-3 text-body-xs-regular text-secondary">
            拖到行内放入下级，拖到行间调整顺序
          </p>
        ) : (
          undo && (
            <div className="flex shrink-0 items-center gap-1 border-t border-subtle p-2">
              <span className="min-w-0 flex-1 truncate text-secondary" role="status">
                已移动「{undo.name}」
              </span>
              <Button size="sm" stretch="auto" variant="secondary" label="撤销" disabled={busy} onClick={revert} />
              <IconButton
                variant="ghost"
                size="sm"
                icon={<Icon icon={CloseOutline} />}
                aria-label="关闭撤销提示"
                onClick={dismiss}
              />
            </div>
          )
        )}
      </nav>
    </>
  );
}
