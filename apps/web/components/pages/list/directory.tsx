/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { AddOutline, ChevronRightOutline, PagesOutline, SearchOutline } from "@makeplane/propel/icons";
import { directory } from "./tree";
import type { Entry } from "./tree";

import { createContext } from "react";
export const MoveDocument = createContext<((id: string) => void) | null>(null);
type Props = {
  actions?: (id: string) => React.ReactNode;
  entries: Entry[];
  current?: string;
  base: string;
  indexHref: string;
  create?: (parent?: string) => Promise<void>;
  move: (id: string, parent: string | null) => Promise<void>;
  listRow?: (id: string) => React.ReactNode;
  children?: React.ReactNode;
};

export function DocumentDirectory({
  entries,
  current,
  base,
  indexHref,
  create,
  move,
  listRow,
  children,
  actions,
}: Props) {
  const [query, setQuery] = useState("");
  const [closed, setClosed] = useState(new Set<string>());
  const [hidden, setHidden] = useState(false);
  const [mobile, setMobile] = useState(false);
  const [moving, setMoving] = useState<Entry>();
  const [filter, setFilter] = useState("");
  const [dragged, setDragged] = useState<string>();
  const [over, setOver] = useState<string>();
  const [busy, setBusy] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const nav = useRef<HTMLElement>(null);
  const tree = directory(entries, query, closed);
  const path = current ? tree.ancestors(current) : [];
  const pathKey = JSON.stringify(path.map((p) => p.id));
  useEffect(() => {
    setMobile(false);
    setQuery("");
    const ids: string[] = JSON.parse(pathKey);
    setClosed((prev) => new Set([...prev].filter((id) => !ids.includes(id))));
  }, [current, pathKey]);
  useEffect(() => {
    nav.current?.querySelector('[aria-current="page"]')?.scrollIntoView({ block: "nearest" });
  }, [current, pathKey, hidden, mobile, entries.length]);
  useEffect(() => {
    if (moving) {
      dialog.current?.showModal();
      dialog.current?.querySelector("input")?.focus();
    }
  }, [moving]);
  const run = async (task: () => Promise<void>) => {
    if (busy) return;
    setBusy(true);
    try {
      await task();
      dialog.current?.close();
    } finally {
      setBusy(false);
    }
  };
  function toggle(id: string) {
    const next = new Set(closed);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setClosed(next);
  }
  const targets = moving
    ? tree
        .targets(moving.id)
        .map((e) => ({ id: e.id, label: [...tree.ancestors(e.id), e].map((i) => i.name).join(" / ") }))
        .filter((t) => t.label.toLowerCase().includes(filter.trim().toLowerCase()))
    : [];
  const allowed = new Set(dragged ? tree.targets(dragged).map((e) => e.id) : []);
  function relocate(id: string, parent: string | null) {
    if (parent) setClosed((prev) => new Set([...prev].filter((key) => key !== parent)));
    return run(() => move(id, parent));
  }
  const startMove = useCallback(
    (id: string) => {
      setFilter("");
      setMoving(entries.find((e) => e.id === id));
    },
    [entries]
  );
  const rows = tree.rows.map((row) => (
    <MoveDocument.Provider key={row.id} value={startMove}>
      <div
        key={row.id}
        className="wiki-row"
        draggable={row.editable && !busy}
        onDragStart={(event) => {
          if (!row.editable || busy) {
            event.preventDefault();
            return;
          }
          event.dataTransfer.effectAllowed = "move";
          event.dataTransfer.setData("application/x-plane-page", row.id);
          setDragged(row.id);
        }}
        onDragOver={(event) => {
          if (!allowed.has(row.id)) return;
          event.preventDefault();
          event.dataTransfer.dropEffect = "move";
          setOver(row.id);
        }}
        onDragLeave={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOver(undefined);
        }}
        onDragEnd={() => {
          setDragged(undefined);
          setOver(undefined);
        }}
        onDrop={(event) => {
          if (!dragged || !allowed.has(row.id)) return;
          event.preventDefault();
          setOver(undefined);
          setDragged(undefined);
          void relocate(dragged, row.id);
        }}
        data-over={over === row.id}
        data-selected={current === row.id}
        style={{ paddingInlineStart: Math.min(7, row.depth) * 15 + 4 }}
      >
        {row.branch ? (
          <button
            type="button"
            disabled={!!query.trim()}
            aria-expanded={row.open}
            title={row.open ? "折叠子页" : "展开子页"}
            onClick={() => toggle(row.id)}
          >
            <ChevronRightOutline className={row.open ? "size-3.5 rotate-90" : "size-3.5"} />
          </button>
        ) : (
          <span style={{ width: 24, flexShrink: 0 }} />
        )}
        {listRow ? (
          <div className="min-w-0 flex-1">{listRow(row.id)}</div>
        ) : (
          <Link
            draggable={false}
            title={row.name}
            aria-current={current === row.id ? "page" : undefined}
            to={base + "/" + row.id}
            onClick={() => setMobile(false)}
          >
            <PagesOutline className="size-4 shrink-0" />
            <span className="truncate">{row.name}</span>
          </Link>
        )}
        {row.editable && (
          <div className="wiki-tools">
            {create && (
              <button
                type="button"
                disabled={busy}
                title={`在「${row.name}」下新建子页`}
                onClick={() => void run(() => create(row.id))}
              >
                <AddOutline className="size-4" />
              </button>
            )}
            {!listRow && actions?.(row.id)}
          </div>
        )}
      </div>
    </MoveDocument.Provider>
  ));
  const picker = (
    <dialog className="wiki-picker" ref={dialog} onClose={() => setMoving(undefined)}>
      <header>
        <strong className="truncate">移动「{moving?.name}」到</strong>
        <button type="button" aria-label="关闭" onClick={() => dialog.current?.close()}>
          ×
        </button>
      </header>
      <input placeholder="搜索目标文档" value={filter} onChange={(e) => setFilter(e.target.value)} />
      {moving && (
        <div className="wiki-options">
          {moving.parent && !filter && (
            <button type="button" disabled={busy} onClick={() => void relocate(moving.id, null)}>
              移到顶层
            </button>
          )}
          {targets.map((t) => (
            <button key={t.id} type="button" disabled={busy} onClick={() => void relocate(moving.id, t.id)}>
              {t.label}
            </button>
          ))}
          {!targets.length && (!moving.parent || filter) && <p>没有可移动到的文档</p>}
        </div>
      )}
    </dialog>
  );
  if (listRow)
    return (
      <div className="wiki-index">
        {rows}
        {picker}
      </div>
    );
  return (
    <div
      role="group"
      aria-label="文档阅读区"
      className="wiki-frame"
      data-hidden={hidden}
      data-mobile={mobile}
      onKeyDown={(e) => {
        if (e.key === "Escape") setMobile(false);
      }}
    >
      {mobile && <button type="button" className="wiki-shade" aria-label="关闭目录" onClick={() => setMobile(false)} />}
      <nav className="wiki-nav" ref={nav} aria-label="文档目录">
        <header>
          <Link to={indexHref}>文档目录</Link>
          {create && (
            <button type="button" title="新建顶层文档" disabled={busy} onClick={() => void run(() => create())}>
              <AddOutline className="size-4" />
            </button>
          )}
        </header>
        <label>
          <SearchOutline className="size-4 shrink-0" />
          <input type="search" placeholder="搜索文档" value={query} onChange={(e) => setQuery(e.target.value)} />
        </label>
        <div className="wiki-scroll">
          {rows}
          {!rows.length && <p>{query ? "未找到匹配的文档" : "暂无文档"}</p>}
        </div>
      </nav>
      <div className="wiki-reader">
        <div className="wiki-trail">
          <button
            type="button"
            onClick={() => (window.matchMedia("(max-width: 900px)").matches ? setMobile(!mobile) : setHidden(!hidden))}
          >
            <PagesOutline className="size-4" />
            目录
          </button>
          {path.map((e) => (
            <Link key={e.id} to={base + "/" + e.id} title={e.name}>
              {e.name}
            </Link>
          ))}
          <span className="truncate">{entries.find((e) => e.id === current)?.name}</span>
        </div>
        <div className="relative min-h-0 flex-1 overflow-hidden">{children}</div>
      </div>
      {picker}
    </div>
  );
}
