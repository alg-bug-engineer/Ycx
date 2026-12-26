/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useRef, useState } from "react";
import { ArrowNarrowLeftOutline, LinkOutline } from "@makeplane/propel/icons";
import { Button } from "@makeplane/propel/components/button";
import { setToast } from "@plane/blocks/toast";
import type { WikiContent } from "./api";
import { wikiApi } from "./api";
import { runnerUrl, wikiLink } from "./links";

type ViewerProps = {
  workspaceSlug: string;
  appId: string;
  termId?: string;
  preview?: boolean;
  onClose: () => void;
};

export function WikiViewer(props: ViewerProps) {
  return (
    <ViewerDialog key={JSON.stringify([props.workspaceSlug, props.appId, props.termId, props.preview])} {...props} />
  );
}

// Keep the underlying editor (including the issue peek) mounted while reading a citation.
function ViewerDialog({ workspaceSlug, appId, termId, preview = false, onClose }: ViewerProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const frame = useRef<HTMLIFrameElement>(null);
  const [app, setApp] = useState<WikiContent>();
  const [message, setMessage] = useState("");
  const [ready, setReady] = useState(false);
  const [term, setTerm] = useState(termId);
  const [share, setShare] = useState(false);
  const [copied, setCopied] = useState(false);
  const [reset, setReset] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const node = dialog.current;
    node?.showModal();
    return () => node?.close();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setMessage("");
    setReady(false);
    setShare(false);
    setApp(undefined);
    const load = async () => {
      try {
        const result = await wikiApi.content(
          workspaceSlug,
          appId,
          preview,
          reset ? undefined : termId,
          controller.signal
        );
        if (!controller.signal.aborted) setApp(result);
      } catch (error) {
        if (!controller.signal.aborted) setMessage(error instanceof Error ? error.message : "无法打开知识应用。");
      }
    };
    void load();
    return () => controller.abort();
  }, [workspaceSlug, appId, preview, termId, reset, attempt]);

  useEffect(() => {
    const node = frame.current;
    if (!app || !node) return;
    const nonce = Array.from(crypto.getRandomValues(new Uint8Array(16)), (n) => n.toString(16).padStart(2, "0")).join(
      ""
    );
    let url: string;
    try {
      url = runnerUrl(app.preview_origin, window.location.origin, nonce);
    } catch {
      setMessage("应用预览域名配置无效，请联系管理员。");
      return;
    }
    let port: MessagePort | undefined;
    const timeout = window.setTimeout(() => setMessage("无法连接应用预览服务，请确认预览地址可访问。"), 15000);
    const receive = (event: MessageEvent) => {
      if (
        port ||
        event.origin !== "null" ||
        event.source !== node.contentWindow ||
        event.data?.type !== "wiki:ready" ||
        event.data.nonce !== nonce ||
        !event.ports[0]
      )
        return;
      port = event.ports[0];
      port.addEventListener("message", ({ data }) => {
        if (data?.type === "failed") {
          window.clearTimeout(timeout);
          setMessage("应用启动失败，请检查上传包。");
        }
        if (data?.type === "location" && typeof data.term === "string" && data.term.length <= 255) {
          window.clearTimeout(timeout);
          setTerm(data.term || undefined);
          setReady(true);
        }
        if (data?.type === "share" && !preview) {
          setShare(true);
          setCopied(false);
        }
        if (data?.type === "blocked") {
          setToast({ type: "info", title: "离线应用不支持跳转到其他网页。" });
        }
        if (data?.type === "close") close.current();
      });
      port.start();
      // Never send user data to a frame by wildcard postMessage.
      port.postMessage({ html: app.html, anchor: app.anchor });
    };
    window.addEventListener("message", receive);
    node.src = url;
    return () => {
      window.clearTimeout(timeout);
      window.removeEventListener("message", receive);
      port?.close();
    };
  }, [app, preview]);

  const shareUrl = app
    ? new URL(wikiLink(workspaceSlug, app.project_id, app.id, term), window.location.origin).href
    : "";
  return (
    <dialog
      ref={dialog}
      aria-label={app?.title || "知识应用"}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onKeyDown={(event) => event.stopPropagation()}
      className="shadow-xl m-auto h-[96dvh] max-h-full w-[98vw] max-w-full overflow-hidden rounded-xl border border-subtle bg-canvas p-0 text-primary backdrop:bg-black/40"
    >
      <div className="flex h-full min-w-0 flex-col">
        <header className="flex min-h-13 items-center gap-3 border-b border-subtle px-3 py-2">
          <button
            type="button"
            onClick={onClose}
            className="inline-flex shrink-0 items-center gap-1 rounded-md px-2 py-1.5 text-body-sm-medium text-secondary hover:bg-layer-1"
          >
            <ArrowNarrowLeftOutline className="size-4" />
            返回
          </button>
          <strong className="min-w-0 flex-1 truncate text-body-sm-semibold">{app?.title || "知识应用"}</strong>
          <span className="hidden text-caption-md-regular text-tertiary md:inline">应用内收藏仅本次打开有效</span>
          {preview ? (
            <span className="text-caption-md-regular text-secondary">仅预览 · 尚未发布</span>
          ) : (
            ready && (
              <button
                type="button"
                aria-expanded={share}
                onClick={() => {
                  setShare(!share);
                  setCopied(false);
                }}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-md px-2 py-1.5 text-body-sm-medium text-secondary hover:bg-layer-1"
              >
                <LinkOutline className="size-4" />
                {term ? "分享词条" : "分享应用"}
              </button>
            )
          )}
        </header>
        {share && !preview && (
          <div className="flex items-center gap-3 border-b border-subtle px-4 py-2">
            <input
              aria-label="最新版链接"
              className="min-w-0 flex-1 rounded bg-layer-1 px-2 py-1 text-caption-md-regular"
              value={shareUrl}
              readOnly
              onFocus={(e) => e.target.select()}
            />
            <Button
              stretch="auto"
              type="button"
              variant="secondary"
              size="sm"
              label={copied ? "已复制" : "复制链接"}
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(shareUrl);
                  setCopied(true);
                } catch {
                  dialog.current?.querySelector("input")?.select();
                }
              }}
            />
          </div>
        )}
        {message ? (
          <div role="alert" className="m-auto flex flex-col items-center gap-4 p-6 text-body-sm-regular">
            {message}
            <Button
              stretch="auto"
              size="sm"
              variant="secondary"
              label={termId && !reset ? "打开应用首页" : "重新加载"}
              onClick={() => {
                setReset(true);
                setAttempt((a) => a + 1);
              }}
            />
          </div>
        ) : (
          <>
            {!ready && (
              <p role="status" className="m-auto p-6 text-body-sm-regular text-secondary">
                正在打开知识应用…
              </p>
            )}
            {app && (
              <iframe
                ref={frame}
                sandbox="allow-scripts"
                referrerPolicy="no-referrer"
                title={app.title}
                className={ready ? "min-h-0 w-full flex-1 border-0" : "invisible absolute size-px"}
              />
            )}
          </>
        )}
      </div>
    </dialog>
  );
}
