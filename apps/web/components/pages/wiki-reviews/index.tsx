/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */
import { useEffect, useRef, useState } from "react";
import useSWR from "swr";
import { observer } from "mobx-react";
import { Button } from "@makeplane/propel/components/button";
import { CloseOutline } from "@makeplane/propel/icons";
import { cn } from "@plane/utils";
import { usePageStore, EPageStoreType } from "@/hooks/store";
import { wikiRequest } from "../wiki-app/api";
import { wikiLink } from "../wiki-app/links";
import { useWikiShell } from "../list/wiki-shell-context";
import { directory } from "../list/tree";
import {
  closed,
  statuses,
  kinds,
  indexLabels,
  decision,
  historyLabels,
  hasChanges,
  reviewState,
  retainChanges,
} from "./review";
import type { Action, Review, Queue, LocalDraft, Destination } from "./review";
import { RetryDestination } from "./retry-destination";

type Props = { workspaceSlug: string; projectId: string; onPublished: () => void };
const muted = "text-caption-md-regular text-secondary";
const actionClass = "rounded-md px-2.5 py-1.5 text-body-xs-medium text-secondary hover:bg-layer-1 disabled:opacity-50";
const input =
  "w-full rounded-lg border border-subtle bg-surface-1 px-3 py-2 text-body-sm-regular outline-none focus:border-accent-strong";

export const WikiReviews = observer(function WikiReviews(props: Props) {
  const { canCurrentUserCreatePage } = usePageStore(EPageStoreType.PROJECT);
  const [open, setOpen] = useState(false);
  if (!canCurrentUserCreatePage) return null;
  return (
    <>
      <button type="button" className={actionClass} onClick={() => setOpen(true)}>
        知识审核
      </button>
      {open && <QueueDialog {...props} close={() => setOpen(false)} />}
    </>
  );
});

function QueueDialog({ workspaceSlug, projectId, onPublished, close }: Props & { close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const wiki = useWikiShell();
  const [selected, select] = useState("");
  const [drafts, setDrafts] = useState<Record<string, LocalDraft | undefined>>({});
  const [confirmClose, setConfirmClose] = useState(false);
  const [done, setDone] = useState(false);
  const [working, setWorking] = useState(false);
  const [notice, setNotice] = useState("");
  const [alert, setAlert] = useState("");
  const {
    data: queue,
    error,
    isLoading,
    mutate,
  } = useSWR(["wiki-review", workspaceSlug, projectId], () => wikiRequest<Queue>(workspaceSlug, "reviews/"));
  useEffect(() => {
    const node = dialog.current;
    node?.showModal();
    return () => node?.close();
  }, []);
  const rows = !error && queue ? queue.results.filter((row) => closed(row.status) === done) : [];
  const current = rows.find((r) => r.id === selected) ?? rows[0];
  function requestClose() {
    if (working) return;
    if (Object.values(drafts).some(hasChanges)) setConfirmClose(true);
    else close();
  }
  function changeDraft(id: string, draft?: LocalDraft) {
    select(id);
    setDrafts((previous) => ({ ...previous, [id]: draft }));
  }
  async function run(path: string, body: Record<string, unknown>) {
    if (working) return;
    setWorking(true);
    setNotice("");
    setAlert("");
    try {
      const result = await wikiRequest<Review | { processed: number }>(workspaceSlug, path, body);
      if ("processed" in result) setNotice("已检查 " + result.processed + " 项交付");
      else {
        select(result.id);
        setDone(closed(result.status));
        const previous = drafts[result.id];
        // Retrying replaces the generated proposal, never an unsaved human edit.
        if (body.action === "retry" && previous && hasChanges(previous)) {
          changeDraft(result.id, {
            version: previous.version,
            status: previous.status,
            proposal: previous.proposal,
            note: previous.note,
          });
        } else changeDraft(result.id);
        if (result.status === "published") {
          wiki?.refresh();
          onPublished();
        }
        setNotice(statuses[result.status] + " · " + result.identifier);
      }
      await mutate();
    } catch (e) {
      setAlert(e instanceof Error ? e.message : "请求失败");
      const fresh = await mutate().catch(() => undefined);
      const updated = fresh?.results.find((item) => item.id === current?.id);
      if (updated && hasChanges(drafts[updated.id])) {
        select(updated.id);
        setDone(closed(updated.status));
      }
    } finally {
      setWorking(false);
    }
  }
  const showDetail = !!selected && selected === current?.id;
  return (
    <dialog
      ref={dialog}
      aria-label="知识审核"
      onCancel={(e) => {
        e.preventDefault();
        requestClose();
      }}
      className="shadow-xl m-auto h-[94dvh] max-h-[96dvh] w-[940px] max-w-[96vw] overflow-hidden rounded-xl border border-subtle bg-surface-1 p-0 text-primary backdrop:bg-black/40 md:h-[82dvh]"
    >
      <div className="flex h-full flex-col">
        <header
          inert={confirmClose}
          className="flex flex-wrap items-center gap-1 border-b border-subtle px-3 py-3 md:gap-2 md:px-5"
        >
          {showDetail && (
            <button type="button" className={actionClass + " md:hidden"} disabled={working} onClick={() => select("")}>
              ← 返回列表
            </button>
          )}
          <h2 className="mr-auto text-body-md-semibold">知识审核</h2>
          {queue?.can_scan && queue.enabled && (
            <button
              type="button"
              disabled={working}
              className={cn(actionClass, showDetail && "hidden md:block")}
              onClick={() => void run("reviews/scan/", {})}
            >
              检查已完成交付
            </button>
          )}
          <button type="button" disabled={working} aria-label="关闭审核" className={actionClass} onClick={requestClose}>
            <CloseOutline className="size-4" />
          </button>
        </header>
        {confirmClose && (
          <div role="alert" className="flex flex-wrap items-center gap-2 bg-layer-1 px-4 py-2 text-body-sm-regular">
            <span className="mr-auto">有未提交的编辑，关闭后将丢失。</span>
            <button type="button" className={actionClass} onClick={() => setConfirmClose(false)}>
              继续编辑
            </button>
            <button type="button" className={actionClass + " text-danger-primary"} onClick={close}>
              放弃并关闭
            </button>
          </div>
        )}
        {queue && !queue.enabled && (
          <p className="bg-layer-1 px-5 py-2 text-body-sm-regular">自动维护已暂停，保留此前的审核记录。</p>
        )}
        {notice && (
          <p role="status" className="px-5 py-2 text-body-sm-medium text-accent-primary">
            {notice}
          </p>
        )}
        {(alert || error) && (
          <p role="alert" className="px-5 py-2 text-body-sm-medium text-danger-primary">
            {alert || "审核队列暂时不可用"}{" "}
            <button
              type="button"
              disabled={working || confirmClose}
              onClick={() => {
                setAlert("");
                void mutate();
              }}
            >
              刷新
            </button>
          </p>
        )}
        <div className="flex min-h-0 flex-1 flex-col md:flex-row" inert={confirmClose}>
          <aside
            className={
              "min-h-0 overflow-y-auto border-subtle bg-canvas p-3 md:block md:w-64 md:shrink-0 md:border-r " +
              (showDetail ? "hidden" : "block")
            }
          >
            <div className="mb-2 flex gap-2">
              {["待处理", "已处理"].map((label, i) => (
                <button
                  key={label}
                  type="button"
                  disabled={working}
                  aria-pressed={done === !!i}
                  className={actionClass + " aria-pressed:bg-accent-primary/10 aria-pressed:text-accent-primary"}
                  onClick={() => {
                    select("");
                    setDone(!!i);
                    setNotice("");
                    setAlert("");
                  }}
                >
                  {label}
                </button>
              ))}
            </div>
            {rows.map((r) => (
              <button
                key={r.id}
                type="button"
                disabled={working}
                aria-pressed={r.id === current?.id}
                className="block w-full rounded-lg px-3 py-2.5 text-left hover:bg-layer-1 aria-pressed:bg-accent-primary/10"
                onClick={() => {
                  select(r.id);
                  setAlert("");
                  setNotice("");
                }}
              >
                <span className={muted}>
                  {r.identifier} · {statuses[r.status]}
                  {hasChanges(drafts[r.id]) ? " · 未提交" : ""}
                </span>
                <span className="mt-1 block truncate text-body-sm-medium">{r.target_title || r.issue_title}</span>
              </button>
            ))}
          </aside>
          {current ? (
            <ReviewPane
              key={current.id}
              showDetail={showDetail}
              row={current}
              workspaceSlug={workspaceSlug}
              projectId={projectId}
              working={working}
              draft={drafts[current.id]}
              changeDraft={(draft) => changeDraft(current.id, draft)}
              submit={(body) => void run("reviews/" + current.id + "/", body)}
            />
          ) : (
            <p className="m-auto p-6 text-body-sm-regular text-secondary">
              {isLoading ? "正在加载…" : error ? "无法读取建议" : done ? "暂无处理记录" : "暂无待处理的知识建议"}
            </p>
          )}
        </div>
      </div>
    </dialog>
  );
}

type PaneProps = Pick<Props, "workspaceSlug" | "projectId"> & {
  row: Review;
  working: boolean;
  showDetail: boolean;
  draft?: LocalDraft;
  changeDraft: (draft?: LocalDraft) => void;
  submit: (body: Record<string, unknown>) => void;
};

function ReviewPane({ row, workspaceSlug, projectId, working, submit, draft, changeDraft, showDetail }: PaneProps) {
  const wiki = useWikiShell();
  const parent =
    row.kind === "draft" && !row.published_page_id ? wiki?.nodes.find((node) => node.id === row.target_id) : undefined;
  const { proposal, note, consent, conflict, mode, address } = reviewState(row, draft);
  function patch(update: Partial<LocalDraft>) {
    const baseState =
      conflict && draft ? draft : { version: row.updated_at, status: row.status, audience: row.audience };
    changeDraft({ ...baseState, proposal: draft?.proposal, note, consent, mode, address, ...update });
  }
  const enabled = row.can_review && !closed(row.status);
  const pending = enabled && row.status === "pending";
  const html = row.kind === "html";
  const page = row.published_page_id ?? (row.kind === "update" ? row.target_id : null);
  const base = "/" + encodeURIComponent(workspaceSlug) + "/projects/";
  const target =
    html && row.target_id
      ? wikiLink(workspaceSlug, projectId, row.target_id, row.term_id)
      : page
        ? base + projectId + "/pages/" + page
        : "";
  const source =
    base +
    row.source_project_id +
    "/issues/" +
    row.issue_id +
    (row.source_comment_id ? "#" + row.source_comment_id : "");
  const send = (action: Action, destination?: Destination) => {
    if (conflict && action !== "retry") return;
    const body = decision(row, action, proposal, note, consent, destination);
    if (body) submit(body);
  };
  return (
    <div
      className={
        "min-h-0 min-w-0 flex-1 space-y-4 overflow-y-auto p-4 text-body-sm-regular [overflow-wrap:anywhere] md:block md:p-7 " +
        (showDetail ? "block" : "hidden")
      }
    >
      <div>
        <p className={muted}>
          {kinds[row.kind]} · {statuses[row.status]} · {indexLabels[row.index_status]}
        </p>
        <h3 className="mt-1 text-h5-semibold">
          {target ? (
            <a href={target} className="text-accent-primary" target="_blank" rel="noreferrer">
              {row.target_title} ↗
            </a>
          ) : (
            row.target_title
          )}
        </h3>
        {row.kind === "draft" && !row.published_page_id && (
          <p className={muted}>
            新建位置　
            {parent && wiki ? (
              <a
                className="text-accent-primary"
                target="_blank"
                rel="noreferrer"
                href={base + projectId + "/pages/" + parent.id}
              >
                {[...directory(wiki.nodes).ancestors(parent.id), parent].map((node) => node.name).join(" / ")} ↗
              </a>
            ) : row.target_id ? (
              "暂时无法读取上级目录"
            ) : (
              "根目录"
            )}
          </p>
        )}
        <p className={muted}>审核人　{row.owner_name || "待分配"}</p>
      </div>
      <div className="rounded-lg bg-layer-1 p-3">
        <a href={source} target="_blank" rel="noreferrer" className="text-body-sm-medium text-accent-primary">
          {row.identifier}　{row.issue_title} ↗
        </a>
        <p className="mt-2 break-words whitespace-pre-wrap">{row.source_text || "缺少可核对的交付依据"}</p>
      </div>
      {row.before && (
        <div>
          <h4 className={muted}>原文</h4>
          <p className="mt-1 break-words whitespace-pre-wrap">{row.before}</p>
        </div>
      )}
      {conflict && (
        <div className="space-y-2 rounded-lg border border-accent-strong/40 p-3">
          <p role="alert" className="text-body-sm-medium">
            建议已更新，你的编辑仍保留在本窗口。请比对最新内容。
          </p>
          {draft?.proposal !== undefined && (
            <label className="block">
              <span className={muted}>我的未提交修订</span>
              <textarea className={input} readOnly rows={4} value={proposal} />
            </label>
          )}
          {note && <p className="whitespace-pre-wrap">未提交的意见　{note}</p>}
          <div className="flex flex-wrap gap-2">
            {pending && !html && (
              <button
                type="button"
                className={actionClass + " text-accent-primary"}
                disabled={working}
                onClick={() => changeDraft(retainChanges(row, draft))}
              >
                沿用我的编辑并重新核对
              </button>
            )}
            <button type="button" className={actionClass} disabled={working} onClick={() => changeDraft()}>
              舍弃本地编辑
            </button>
          </div>
        </div>
      )}
      <label className="block space-y-1">
        <span className={muted}>
          {conflict ? "最新建议" : html ? "维护提示" : row.kind === "draft" ? "文档草稿" : "建议修订"}
        </span>
        <textarea
          className={input}
          readOnly={!pending || html || working || conflict}
          rows={5}
          maxLength={8000}
          value={conflict ? row.proposal : proposal}
          onChange={(e) =>
            patch({ proposal: e.target.value === row.proposal ? undefined : e.target.value, consent: false })
          }
        />
      </label>
      {row.note && <p className="text-secondary">{row.note}</p>}
      {enabled && !conflict && (
        <>
          <input
            aria-label="审核意见"
            className={input}
            disabled={working}
            value={note}
            onChange={(e) => patch({ note: e.target.value })}
            placeholder="审核意见（可选）"
            maxLength={2000}
          />
          {pending && mode !== "current" && <p className={muted}>已选择新目标，请先重新生成并核对建议。</p>}
          {pending && mode === "current" && (
            <label className="flex items-start gap-2 text-body-sm-medium">
              <input
                type="checkbox"
                className="mt-1"
                checked={consent}
                disabled={!row.audience_allowed || working}
                onChange={(e) => patch({ consent: e.target.checked })}
              />
              {row.audience_allowed ? "已核对交付依据和读者范围。" : "可见范围冲突，暂不能发布。"}
              {row.audience}
            </label>
          )}
          <div className="flex flex-wrap items-center justify-end gap-2">
            <button
              type="button"
              className={actionClass + " mr-auto text-danger-primary"}
              disabled={working}
              onClick={() => send("reject")}
            >
              驳回
            </button>
            {pending && !html && mode === "current" && (
              <button
                type="button"
                className={actionClass}
                disabled={working || !proposal.trim()}
                onClick={() => send("edit")}
              >
                保存修订
              </button>
            )}
            {pending && mode === "current" && (
              <Button
                variant="primary"
                size="sm"
                stretch="auto"
                label={html ? "确认提醒" : "采纳并发布"}
                disabled={working || !decision(row, "approve", proposal, note, consent)}
                onClick={() => send("approve")}
              />
            )}
          </div>
        </>
      )}
      {enabled && (
        <RetryDestination
          row={row}
          workspaceSlug={workspaceSlug}
          projectId={projectId}
          mode={mode}
          address={address}
          setTarget={(next, value) => patch({ mode: next, address: value, consent: false })}
          working={working}
          retry={(destination) => send("retry", destination)}
        />
      )}
      <details className="border-t border-subtle pt-3">
        <summary className="cursor-pointer text-body-sm-medium">处理记录 · {row.history.length}</summary>
        {row.history.map((entry) => (
          <div key={entry.at + entry.action} className="mt-2 text-caption-md-regular text-secondary">
            <time>{new Date(entry.at).toLocaleString()}</time>　{entry.actor} ·{" "}
            {historyLabels[entry.action] ?? entry.action} {entry.note} {entry.version}
          </div>
        ))}
      </details>
    </div>
  );
}
