/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { RefObject } from "react";
import { useLocation, useNavigate } from "react-router";
import useSWR from "swr";
import { LinkOutline, SearchOutline, RightSidePaneOutline, CloseOutline } from "@makeplane/propel/icons";
import { Button } from "@makeplane/propel/components/button";
import { setToast } from "@plane/blocks/toast";
import type { CollaborationState } from "@plane/editor";
import { useUser } from "@/hooks/store/user";
import { PAGE_NAVIGATION_PANE_TABS_QUERY_PARAM, PAGE_NAVIGATION_PANE_VERSION_QUERY_PARAM } from "../navigation-pane";
import { wikiRequest } from "../wiki-app/api";
import { blockFragment, parseFragment, readBlocks, resolveBlock } from "./locations";
import type { Position, ReadBlock } from "./locations";

type Props = {
  workspaceSlug: string;
  pageId: string;
  surface: RefObject<HTMLDivElement | null>;
  editable: boolean;
  reading: boolean;
  resume?: boolean;
  setEditing: (flag: boolean) => void;
  state: CollaborationState | null;
  paneOpen: boolean;
  onPane: () => void;
  ready: boolean;
};
type Note = Position & { id: string; body: string; author: string; created_at: string };
const button =
  "inline-flex items-center gap-1 shrink-0 px-2 py-1.5 text-body-xs-medium text-secondary hover:text-primary rounded-md hover:bg-layer-1 aria-pressed:bg-layer-2 disabled:opacity-50";
const smallField =
  "min-w-0 flex-1 rounded-md border border-subtle bg-surface-1 px-3 py-1.5 text-body-sm-regular text-primary outline-none focus:border-accent-strong";

function locate(block: ReadBlock) {
  block.element.scrollIntoView({ block: "center", inline: "nearest" });
  block.element.animate([{ backgroundColor: "rgba(246,191,53,.42)" }, { backgroundColor: "transparent" }], {
    duration: 2700,
  });
}

function WideTable({ block, onClose }: { block: ReadBlock; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const current = useRef<HTMLTableRowElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    current.current?.scrollIntoView({ block: "center" });
    return () => dialog?.close();
  }, []);
  const rows = Array.from(block.element.closest("table")?.rows ?? []);
  const hasHeader = rows[0]?.cells[0]?.tagName === "TH";
  return (
    <dialog
      ref={ref}
      aria-label="展开表格"
      onCancel={onClose}
      className="m-auto max-h-[95dvh] w-[96vw] max-w-full overflow-hidden rounded-xl bg-surface-1 p-0 text-primary backdrop:bg-black/40"
    >
      <div className="flex items-center justify-between gap-3 border-b border-subtle px-4 py-3">
        <h3 className="truncate text-body-md-semibold">
          {block.heading || "表格"} · {hasHeader ? rows.length - 1 : rows.length} 行数据
        </h3>
        <button type="button" className={button} onClick={onClose}>
          返回正文 <CloseOutline className="size-4" />
        </button>
      </div>
      {block.columns.length > 0 && (
        <dl className="grid max-h-[32dvh] grid-cols-[minmax(0,1fr)_minmax(0,2fr)] gap-x-3 gap-y-1 overflow-auto border-b border-subtle bg-accent-subtle px-4 py-3 text-body-sm-regular sm:hidden">
          {Array.from((block.element as HTMLTableRowElement).cells, (cell) => (
            <div key={cell.cellIndex} className="contents">
              <dt className="break-words text-secondary">
                {rows[0]?.cells[cell.cellIndex]?.tagName === "TH"
                  ? rows[0].cells[cell.cellIndex].textContent
                  : "第 " + (cell.cellIndex + 1) + " 列"}
              </dt>
              <dd className="break-words text-primary">{cell.textContent || "—"}</dd>
            </div>
          ))}
        </dl>
      )}
      <div className="max-h-[calc(55dvh-56px)] overflow-auto sm:max-h-[80dvh]">
        <table className="w-full border-separate border-spacing-0 text-left text-body-sm-regular">
          <tbody>
            {rows.map((row) => (
              <tr
                key={row.rowIndex}
                ref={row === block.element ? current : undefined}
                className={row === block.element ? "bg-accent-subtle" : "hover:bg-layer-1"}
              >
                {Array.from(row.cells).map((cell) => {
                  const Cell = cell.tagName === "TH" ? "th" : "td";
                  return (
                    <Cell
                      key={cell.cellIndex}
                      rowSpan={cell.rowSpan}
                      colSpan={cell.colSpan}
                      className="max-w-sm min-w-40 border-r border-b border-subtle p-3 align-top break-words [&:is(th)]:sticky [&:is(th)]:top-0 [&:is(th)]:bg-layer-1"
                    >
                      {cell.textContent}
                    </Cell>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </dialog>
  );
}

export function WikiReader({
  surface,
  pageId,
  workspaceSlug,
  ready,
  reading,
  resume,
  editable,
  setEditing,
  state,
  paneOpen,
  onPane,
}: Props) {
  const latestBlocks = useRef<ReadBlock[]>([]);
  const [blocks, setBlocks] = useState<ReadBlock[]>([]);
  const [active, setActive] = useState<Position>();
  const [panel, setPanel] = useState<"find" | "comments">();
  const [query, setQuery] = useState("");
  const [draft, setDraft] = useState("");
  const [postError, setPostError] = useState("");
  const [posting, setPosting] = useState(false);
  const [expanded, expand] = useState(false);
  const [missing, setMissing] = useState(false);
  const { data: user } = useUser();
  const { hash, pathname, search } = useLocation();
  const navigate = useNavigate();
  const initial = useRef("");
  const field = useRef<HTMLInputElement>(null);
  const current = active ? resolveBlock(blocks, active) : undefined;
  const section = current ?? (!active ? blocks.find((block) => block.text) : undefined);
  const matches = useMemo(
    () =>
      query.trim() ? blocks.filter((b) => b.text.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase())) : [],
    [query, blocks]
  );
  const index = matches.findIndex((item) => item === section);
  const endpoint = "pages/" + pageId + "/comments/";
  const {
    data: comments,
    error,
    mutate,
    isLoading,
  } = useSWR(
    panel === "comments" && user?.id ? ["wiki-comments", workspaceSlug, user.id, pageId] : null,
    () => wikiRequest<Note[]>(workspaceSlug, endpoint),
    { refreshInterval: 15000 }
  );

  const go = useCallback(
    (pos: Position) => {
      const block = resolveBlock(blocks, pos);
      setMissing(!block);
      if (block) {
        setActive(block);
        locate(block);
      }
    },
    [blocks]
  );

  useEffect(() => {
    if (!ready || !surface.current) return;
    const host = surface.current;
    let timer = 0;
    const update = () => {
      const editor =
        host.querySelector<HTMLElement>("[data-wiki-snapshot] .ProseMirror") ??
        host.querySelector<HTMLElement>(".document-editor .ProseMirror, .document-editor.ProseMirror");
      if (editor) {
        latestBlocks.current = readBlocks(editor);
        setBlocks(latestBlocks.current);
      }
    };
    const observer = new MutationObserver(() => {
      window.clearTimeout(timer);
      timer = window.setTimeout(update, 100);
    });
    observer.observe(host, { subtree: true, childList: true, characterData: true });
    update();
    const choose = (event: Event) => {
      if (!(event.target instanceof Element)) return;
      const target = event.target;
      const hit = latestBlocks.current.find((b) => b.element.contains(target));
      if (hit) {
        setActive(hit);
        setMissing(false);
      }
    };
    host.addEventListener("pointerup", choose);
    return () => {
      observer.disconnect();
      window.clearTimeout(timer);
      host.removeEventListener("pointerup", choose);
    };
  }, [surface, ready, reading]);

  useEffect(() => {
    const position = parseFragment(hash);
    if (!position) {
      initial.current = "";
      return;
    }
    if (!blocks.length || initial.current === hash) return;
    if (resolveBlock(blocks, position) || state?.isServerSynced) {
      go(position);
      initial.current = hash;
    }
  }, [blocks, go, hash, state?.isServerSynced]);

  const step = (direction: number) => {
    if (!matches.length) return;
    const next =
      index < 0 ? (direction > 0 ? 0 : matches.length - 1) : (index + direction + matches.length) % matches.length;
    go(matches[next]);
  };

  const copy = async () => {
    if (!section) return;
    try {
      await navigator.clipboard.writeText(window.location.origin + pathname + blockFragment(section));
      setToast({ type: "success", title: section.isRow ? "已复制表格行链接" : "已复制段落链接" });
    } catch {
      setToast({ type: "error", title: "复制失败，请检查浏览器剪贴板权限。" });
    }
  };
  const post = async () => {
    if (!draft.trim() || !section || posting) return;
    setPosting(true);
    setPostError("");
    try {
      const entry = await wikiRequest<Note>(workspaceSlug, endpoint, {
        body: draft.trim(),
        anchor: section.anchor,
        block_id: section.block_id,
      });
      setDraft("");
      await mutate((list) => [...(list ?? []), entry]);
    } catch (e) {
      setPostError(e instanceof Error ? e.message : "评论未发送，请重试。");
    } finally {
      setPosting(false);
    }
  };
  const [offline, setOffline] = useState(() => !navigator.onLine);
  useEffect(() => {
    const update = () => setOffline(!navigator.onLine);
    window.addEventListener("offline", update);
    window.addEventListener("online", update);
    return () => {
      window.removeEventListener("offline", update);
      window.removeEventListener("online", update);
    };
  }, []);
  const disconnect = state?.stage.kind === "disconnected";
  const pending = state?.pendingChanges;
  const status = offline
    ? pending
      ? "已离线 · 修改待同步"
      : "已离线"
    : disconnect
      ? pending
        ? "已断线 · 有修改尚未同步"
        : "已断线 · 只读"
      : state?.stage.kind === "reconnecting"
        ? pending
          ? "正在重连，修改待同步"
          : "正在重连…"
        : pending
          ? "正在同步…"
          : state?.isServerSynced
            ? reading
              ? "阅读"
              : resume
                ? "编辑中 · 本地修改待核对"
                : "编辑中 · 已同步"
            : "正在连接…";
  const openHistory = () => {
    const params = new URLSearchParams(search);
    params.set(PAGE_NAVIGATION_PANE_TABS_QUERY_PARAM, "version_history");
    params.delete(PAGE_NAVIGATION_PANE_VERSION_QUERY_PARAM);
    void navigate({ pathname, search: params.toString(), hash }, { preventScrollReset: true });
  };
  const toggleMode = () => {
    if (!reading && pending) return;
    setEditing(reading);
    const params = new URLSearchParams(search);
    if (params.has("edit")) {
      params.delete("edit");
      void navigate({ pathname, search: params.toString(), hash }, { replace: true, preventScrollReset: true });
    }
  };
  return (
    <>
      <div className="shrink-0 border-b border-subtle bg-surface-1">
        <div className="flex flex-wrap items-center gap-1 px-2 py-2 whitespace-nowrap sm:px-3">
          <span role="status" className="mr-auto shrink-0 px-2 text-caption-md-regular text-secondary">
            {status}
          </span>
          {disconnect && !pending && (
            <button type="button" className={button} onClick={() => window.location.reload()}>
              重新连接
            </button>
          )}
          <button
            type="button"
            className={button}
            aria-pressed={panel === "find"}
            onClick={() => {
              setPanel(panel === "find" ? undefined : "find");
              requestAnimationFrame(() => field.current?.focus());
            }}
          >
            <SearchOutline className="size-4" />
            查找
          </button>
          {section?.isRow && (
            <button type="button" className={button} onClick={() => expand(true)}>
              展开表格
            </button>
          )}
          <button
            type="button"
            title="在正文中点选段落或表格行后复制"
            className={button}
            onClick={() => void copy()}
            disabled={!section}
          >
            <LinkOutline className="size-4" />
            {section?.isRow ? "复制行链接" : "复制段落链接"}
          </button>
          <button
            type="button"
            aria-pressed={panel === "comments"}
            className={button}
            onClick={() => setPanel(panel === "comments" ? undefined : "comments")}
          >
            评论
          </button>
          <button type="button" className={button} aria-pressed={paneOpen} onClick={onPane}>
            <RightSidePaneOutline className="size-4" />
            {paneOpen ? "收起侧栏" : "大纲"}
          </button>
          <button type="button" className={button} onClick={openHistory}>
            版本历史
          </button>
          {editable && (
            <Button
              stretch="auto"
              size="sm"
              variant={reading ? "primary" : "secondary"}
              label={reading ? (resume ? "恢复编辑" : "编辑") : "完成"}
              disabled={offline || disconnect || !state?.isServerSynced || !!pending}
              onClick={toggleMode}
            />
          )}
        </div>
        {missing && (
          <div role="alert" className="flex items-center justify-between bg-layer-1 px-4 py-2 text-body-xs-regular">
            原段落已变更或删除，请重新查找。
            <button type="button" onClick={() => setMissing(false)}>
              关闭
            </button>
          </div>
        )}
        {panel === "find" && (
          <div className="flex items-center gap-1 px-4 pb-2">
            <input
              ref={field}
              value={query}
              placeholder="在本文中查找"
              aria-label="在本文中查找"
              className={smallField}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  step(e.shiftKey ? -1 : 1);
                }
                if (e.key === "Escape") setPanel(undefined);
              }}
            />
            <span className="text-caption-md-regular text-secondary">
              {index + 1} / {matches.length}
            </span>
            <button type="button" className={button} disabled={!matches.length} onClick={() => step(-1)}>
              上一处
            </button>
            <button type="button" className={button} disabled={!matches.length} onClick={() => step(1)}>
              下一处
            </button>
          </div>
        )}
        {panel === "comments" && (
          <section
            aria-label="文档评论"
            className="max-h-[40dvh] overflow-auto border-t border-subtle px-5 py-3 text-body-sm-regular"
          >
            {editable && (
              <>
                <p className="mb-2 truncate text-caption-md-medium text-secondary">
                  {section?.text || "在正文中点选需要评论的段落或表格行"}
                </p>
                <div className="flex items-center gap-2">
                  <input
                    className={smallField}
                    value={draft}
                    maxLength={4000}
                    placeholder="添加评论…"
                    aria-label="段落评论"
                    onChange={(e) => setDraft(e.target.value)}
                  />
                  <Button
                    label={posting ? "发送中" : "发送"}
                    size="sm"
                    stretch="auto"
                    variant="primary"
                    onClick={() => void post()}
                    disabled={!section || posting || !draft.trim()}
                  />
                </div>
              </>
            )}
            {postError && <p role="alert">{postError}</p>}
            {error ? (
              <p role="alert">
                评论暂时无法查看。
                <button type="button" onClick={() => void mutate()}>
                  重试
                </button>
              </p>
            ) : isLoading ? (
              <p>加载中…</p>
            ) : !comments?.length ? (
              <p className="my-2 text-secondary">暂无评论</p>
            ) : (
              comments.map((comment) => (
                <div key={comment.id} className="mt-3 border-t border-subtle pt-2">
                  <div className="flex items-center gap-3 text-caption-md-regular text-secondary">
                    <strong>{comment.author}</strong>
                    <time>{new Date(comment.created_at).toLocaleString()}</time>
                    <button type="button" onClick={() => go(comment)} className="ml-auto text-accent-primary">
                      定位原文
                    </button>
                  </div>
                  <p className="mt-1 break-words">{comment.body}</p>
                </div>
              ))
            )}
          </section>
        )}
      </div>
      {expanded && section?.isRow && <WideTable block={section} onClose={() => expand(false)} />}
    </>
  );
}
