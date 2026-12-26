/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
import { useEffect, useRef, useState } from "react";
import {
  ArrowNarrowRightOutline,
  BookClosedOutline,
  CloseOutline,
  LinkOutline,
  SearchOutline,
} from "@makeplane/propel/icons";
import { Button } from "@makeplane/propel/components/button";
import { setToast } from "@plane/blocks/toast";
import { useProject } from "@/hooks/store/use-project";
import { blockFragment } from "../wiki-reader/locations";
import type { WikiAnswer, WikiCitation, WikiScope } from "./api";
import { wikiApi } from "./api";
import { wikiLink, issueCitation } from "./links";
import { WikiViewer } from "./viewer";

type Props = { workspaceSlug: string; issueId?: string };

function citationUrl(slug: string, source: WikiCitation) {
  if (source.kind === "app") return wikiLink(slug, source.project_id, source.app_id, source.term_id);
  if (source.kind === "report") return;
  if (source.kind === "issue")
    return issueCitation(slug, source.project_id, source.page_id, source.source_type, source.source_id);
  return (
    "/" +
    encodeURIComponent(slug) +
    "/projects/" +
    source.project_id +
    "/pages/" +
    source.page_id +
    "/" +
    blockFragment(source)
  );
}

function Source({
  slug,
  source,
  number,
  onOpen,
}: {
  slug: string;
  source: WikiCitation;
  number: number;
  onOpen: () => void;
}) {
  const url = citationUrl(slug, source);
  const title = source.kind === "issue" || source.kind === "page" ? source.title : source.term_title || source.title;
  const detail = [
    source.kind !== "issue" && source.title !== title && source.title,
    source.path,
    source.kind === "page" && source.path !== source.term_title && source.term_title,
    source.source_label && !source.path?.endsWith(source.source_label) && source.source_label,
    source.source_time && new Date(source.source_time).toLocaleDateString("zh-CN"),
  ]
    .filter(Boolean)
    .join(" · ");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(url ? new URL(url, window.location.origin).href : source.excerpt);
      setToast({ type: "success", title: url ? "已复制原文链接" : "已复制日报摘录" });
    } catch {
      setToast({ type: "error", title: "复制失败，请手动选择内容复制。" });
    }
  };
  return (
    <li className="group flex min-w-0 gap-3 py-3">
      <span className="font-mono mt-0.5 flex size-5 shrink-0 items-center justify-center rounded bg-layer-2 text-caption-md-medium text-secondary">
        {number}
      </span>
      <div className="min-w-0 flex-1">
        {url ? (
          <a
            className="inline-flex max-w-full items-center gap-1.5 rounded text-body-sm-medium text-accent-primary hover:underline"
            href={url}
            target="_blank"
            rel="noopener noreferrer"
            onClick={(e) => {
              if (source.kind === "app" && !e.ctrlKey && !e.shiftKey && !e.metaKey && !e.altKey) {
                e.preventDefault();
                onOpen();
              }
            }}
          >
            <span className="truncate">{title}</span>
            <ArrowNarrowRightOutline aria-hidden className="size-4 shrink-0" />
          </a>
        ) : (
          <strong className="text-body-sm-medium">{title}</strong>
        )}
        {detail && <p className="mt-0.5 text-caption-md-regular break-words text-tertiary">{detail}</p>}
        <p className="mt-1 text-body-sm-regular leading-6 break-words whitespace-pre-line text-secondary">
          {source.excerpt}
        </p>
      </div>
      <button
        type="button"
        onClick={() => void copy()}
        aria-label={"复制引用 " + number}
        title={url ? "复制引用" : "复制日报摘录"}
        className="self-start rounded-md p-1.5 text-tertiary hover:bg-layer-1 hover:text-primary"
      >
        <LinkOutline className="size-4" />
      </button>
    </li>
  );
}

export function WikiAsk(props: Props) {
  return <QuestionBox key={JSON.stringify([props.workspaceSlug, props.issueId])} {...props} />;
}

const QuestionBox = observer(function QuestionBox({ workspaceSlug, issueId }: Props) {
  const { joinedProjectIds, getPartialProjectById } = useProject();
  const [scope, setScope] = useState<WikiScope>("all");
  const [project, setProject] = useState("");
  const activeProject = scope === "project" && !issueId && joinedProjectIds.includes(project) ? project : undefined;
  const [open, setOpen] = useState(!issueId);
  const [question, setQuestion] = useState("");
  const [generate, setGenerate] = useState(true);
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState<WikiAnswer>();
  const [error, setError] = useState("");
  const [source, select] = useState<WikiCitation>();
  const pending = useRef<AbortController | null>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  useEffect(() => () => pending.current?.abort(), []);
  const clear = () => {
    pending.current?.abort();
    setAnswer(undefined);
    setError("");
    setBusy(false);
  };
  const ask = async () => {
    const text = question.trim();
    if (!text || busy) return;
    clear();
    const controller = new AbortController();
    pending.current = controller;
    setBusy(true);
    try {
      const result = await wikiApi.ask(workspaceSlug, text, generate, issueId, controller.signal, scope, activeProject);
      if (!controller.signal.aborted) setAnswer(result);
    } catch (cause) {
      if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : "查询失败，请稍后再试。");
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  };
  const toggle = () => {
    if (open) clear();
    else requestAnimationFrame(() => field.current?.focus());
    setOpen(!open);
  };
  return (
    <section className={issueId ? "my-2 ml-3" : "w-full"} aria-label="知识库查询">
      {issueId && (
        <button
          type="button"
          className="inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-body-xs-medium text-secondary hover:bg-layer-1 hover:text-primary"
          onClick={toggle}
          aria-expanded={open}
        >
          <BookClosedOutline className="size-4" aria-hidden />问 Wiki
          {open && <CloseOutline className="size-3.5" aria-hidden />}
        </button>
      )}
      {open && (
        <div
          className={
            "shadow-sm rounded-xl border border-strong bg-canvas transition-colors focus-within:border-accent-strong " +
            (issueId ? "mt-1 p-3" : "p-4 md:p-5")
          }
        >
          <textarea
            ref={field}
            value={question}
            rows={issueId ? 1 : 2}
            aria-label="输入问题或关键词"
            maxLength={500}
            className="block field-sizing-content max-h-36 w-full resize-none bg-transparent text-body-md-regular leading-6 text-primary outline-none placeholder:text-tertiary"
            style={{ minHeight: issueId ? 24 : 48 }}
            placeholder={
              generate
                ? issueId && scope !== "wiki"
                  ? "结合这张卡片，向知识库提问…"
                  : "向团队知识库提问，或查找一条业务规则…"
                : "输入文档、词条、卡片编号或关键词…"
            }
            onChange={(e) => {
              if (busy || answer || error) clear();
              setQuestion(e.target.value);
            }}
            onKeyDown={(e) => {
              if (e.nativeEvent.isComposing) return;
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                e.stopPropagation();
                void ask();
              }
              if (e.key === "Escape" && issueId) {
                e.preventDefault();
                e.stopPropagation();
                toggle();
              }
            }}
          />
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
            <div className="inline-flex gap-0.5 rounded-lg bg-layer-1 p-0.5" role="group" aria-label="查询方式">
              {[true, false].map((ai) => (
                <button
                  key={String(ai)}
                  type="button"
                  aria-pressed={generate === ai}
                  className="aria-pressed:shadow-sm flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-caption-md-medium text-secondary hover:text-primary aria-pressed:bg-canvas aria-pressed:text-primary"
                  onClick={() => {
                    if (generate !== ai) {
                      clear();
                      setGenerate(ai);
                    }
                    field.current?.focus();
                  }}
                >
                  {ai ? (
                    <BookClosedOutline className="size-3.5" aria-hidden />
                  ) : (
                    <SearchOutline className="size-3.5" aria-hidden />
                  )}
                  {ai ? "AI 问答" : "全文搜索"}
                </button>
              ))}
            </div>
            <div className="mr-auto flex min-w-0 flex-wrap items-center gap-1">
              <select
                aria-label="检索范围"
                className="cursor-pointer rounded-md bg-transparent px-1 py-1.5 text-caption-md-medium text-secondary hover:bg-layer-1"
                value={scope}
                onChange={(e) => {
                  clear();
                  setScope(e.target.value as WikiScope);
                  setProject("");
                }}
              >
                <option value="all">全部资料</option>
                <option value="wiki">仅 Wiki</option>
                <option value="project">仅项目数据</option>
              </select>
              {!issueId && scope === "project" && (
                <select
                  aria-label="筛选项目"
                  className="max-w-40 cursor-pointer rounded-md bg-transparent px-1 py-1.5 text-caption-md-medium text-secondary hover:bg-layer-1"
                  value={activeProject ?? ""}
                  onChange={(e) => {
                    clear();
                    setProject(e.target.value);
                  }}
                >
                  <option value="">所有项目</option>
                  {joinedProjectIds.map((id) => {
                    const item = getPartialProjectById(id);
                    return item ? (
                      <option key={id} value={id}>
                        {item.name}
                      </option>
                    ) : null;
                  })}
                </select>
              )}
            </div>
            <Button
              type="button"
              variant="primary"
              size="sm"
              stretch="auto"
              label={busy ? "取消" : generate ? "提问" : "搜索"}
              disabled={!busy && !question.trim()}
              onClick={() => (busy ? clear() : void ask())}
            />
          </div>
          {busy && (
            <p role="status" className="mt-4 text-body-sm-regular text-secondary">
              正在核对可访问的资料…
            </p>
          )}
          {error && (
            <p role="alert" className="mt-4 text-body-sm-regular text-danger-primary">
              {error}
            </p>
          )}
          {answer && (
            <div className="mt-4 border-t border-subtle pt-4" aria-live="polite">
              {answer.answer && (
                <p className="text-body-sm-regular leading-6 break-words whitespace-pre-line text-primary">
                  {answer.answer}
                </p>
              )}
              {answer.citations.length > 0 && (
                <>
                  <h3 className={"text-caption-md-medium text-secondary " + (answer.answer ? "mt-4" : "")}>
                    {answer.status === "answered" ? "回答依据" : "相关资料"} · {answer.citations.length}
                  </h3>
                  <ol className="divide-y divide-subtle">
                    {answer.citations.map((item, i) => (
                      <Source
                        key={JSON.stringify([
                          item.kind,
                          item.app_id,
                          item.page_id,
                          item.term_id,
                          item.source_id,
                          item.anchor,
                        ])}
                        source={item}
                        slug={workspaceSlug}
                        number={i + 1}
                        onOpen={() => select(item)}
                      />
                    ))}
                  </ol>
                </>
              )}
            </div>
          )}
        </div>
      )}
      {source && (
        <WikiViewer
          workspaceSlug={workspaceSlug}
          appId={source.app_id}
          termId={source.term_id}
          onClose={() => select(undefined)}
        />
      )}
    </section>
  );
});
