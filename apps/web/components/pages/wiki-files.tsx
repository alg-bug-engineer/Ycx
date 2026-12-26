/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { API_BASE_URL } from "@plane/constants";
import { useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";

type Attachment = { id: string; name: string; type: string; size: number };

function Preview({ file, url }: { file: Attachment; url: string }) {
  const [text, setText] = useState("");
  const [pdf, setPdf] = useState("");
  const [error, setError] = useState(false);
  useEffect(() => {
    if (file.type !== "text/plain" && file.type !== "application/pdf") return;
    const controller = new AbortController();
    let objectUrl = "";
    async function load() {
      try {
        const res = await fetch(url, { credentials: "include", signal: controller.signal });
        if (!res.ok) throw Error();
        if (file.type === "application/pdf") {
          const data = await res.blob();
          if (!controller.signal.aborted) {
            objectUrl = URL.createObjectURL(new Blob([data], { type: "application/pdf" }));
            setPdf(objectUrl);
          }
        } else setText(await res.text());
      } catch {
        if (!controller.signal.aborted) setError(true);
      }
    }
    void load();
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [file.type, url]);
  if (error) return <p>预览失败，请下载后查看。</p>;
  if (file.type.startsWith("video/"))
    // oxlint-disable-next-line jsx-a11y/media-has-caption -- Uploaded clips do not provide a caption track.
    return <video className="max-h-[68vh] w-full" controls preload="metadata" src={url} />;
  if (file.type.startsWith("image/"))
    return <img alt={file.name} className="mx-auto max-h-[68vh] max-w-full object-contain" src={url} />;
  if (file.type === "application/pdf")
    // oxlint-disable-next-line react/iframe-missing-sandbox -- Native PDF viewers require an unsandboxed PDF-only blob.
    return pdf ? <iframe title={file.name} className="h-[68vh] w-full" src={pdf} /> : <p>正在加载文档…</p>;
  if (/\.html?$/i.test(file.name))
    return (
      <iframe
        title={file.name}
        className="h-[68vh] w-full bg-white"
        sandbox=""
        referrerPolicy="no-referrer"
        srcDoc={`<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'">${text}`}
      />
    );
  return (
    <article className="max-w-none break-words text-primary prose">
      <Markdown
        components={{
          img: ({ alt }) => <span>{alt || "图片"}</span>,
          a: ({ href, children }) => (
            <a target="_blank" rel="noopener noreferrer" href={href}>
              {children}
            </a>
          ),
        }}
      >
        {text}
      </Markdown>
    </article>
  );
}

export function WikiFiles({ base, locked }: { base: string; locked: boolean }) {
  const [files, setFiles] = useState<Attachment[]>([]);
  const [selected, select] = useState<Attachment>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const controller = new AbortController();
    async function list() {
      try {
        const res = await fetch(base, { credentials: "include", signal: controller.signal });
        if (!res.ok) throw Error();
        setFiles(await res.json());
      } catch {
        if (!controller.signal.aborted) setError("附件加载失败，请刷新重试。");
      }
    }
    void list();
    return () => controller.abort();
  }, [base]);
  async function upload(file: File) {
    setError("");
    if (file.size > 100 * 1024 * 1024 || (/\.(md|markdown|html?)$/i.test(file.name) && file.size > 2000000)) {
      setError("文本附件最大 2 MB，其他附件最大 100 MB。");
      return;
    }
    setBusy(true);
    try {
      const csrf = await fetch(API_BASE_URL + "/auth/get-csrf-token/", { credentials: "include" });
      if (!csrf.ok) throw Error();
      const { csrf_token } = await csrf.json();
      const body = new FormData();
      body.append("file", file);
      const res = await fetch(base, {
        method: "POST",
        credentials: "include",
        body,
        headers: { "X-CSRFToken": csrf_token },
      });
      if (!res.ok) throw Error();
      const added: Attachment = await res.json();
      setFiles((old) => [added, ...old]);
    } catch {
      setError("上传失败，请检查文件格式、文档权限和网络。");
    } finally {
      setBusy(false);
    }
  }
  if (locked && !files.length && !error) return null;
  return (
    <section
      aria-label="文档附件"
      className="flex shrink-0 items-center gap-3 overflow-x-auto border-b border-subtle px-5 py-2 text-caption-sm-regular whitespace-nowrap text-secondary"
    >
      {!locked && (
        <>
          <input
            hidden
            ref={input}
            type="file"
            accept=".png,.jpg,.jpeg,.webp,.gif,.mp4,.webm,.mov,.pdf,.md,.markdown,.htm,.html"
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (file) void upload(file);
            }}
          />
          <button className="font-medium text-accent-primary" disabled={busy} onClick={() => input.current?.click()}>
            {busy ? "正在上传…" : "＋ 添加附件"}
          </button>
        </>
      )}
      {error ? (
        <span role="alert" className="text-danger-primary">
          {error}
        </span>
      ) : (
        files.length === 0 && <span>支持图片、视频、PDF、Markdown 和 HTML，网页链接可直接粘贴到正文</span>
      )}
      {files.map((file) => (
        <button
          key={file.id}
          className="max-w-60 shrink-0 truncate rounded-md border border-subtle px-2 py-1 hover:bg-layer-1"
          title={file.name}
          onClick={() => {
            select(file);
            dialog.current?.showModal();
          }}
        >
          {file.name}
        </button>
      ))}
      <dialog
        ref={dialog}
        aria-label="附件预览"
        onClose={() => select(undefined)}
        className="shadow-lg m-auto max-h-[90vh] w-[90vw] max-w-5xl rounded-xl bg-canvas p-5 whitespace-normal text-primary backdrop:bg-black/50"
      >
        {selected && (
          <>
            <div className="mb-4 flex items-center gap-4">
              <strong className="flex-1 truncate">{selected.name}</strong>
              <a className="text-accent-primary" download={selected.name} href={base + selected.id + "/?download=1"}>
                下载原文件
              </a>
              <button onClick={() => dialog.current?.close()}>关闭</button>
            </div>
            <Preview key={selected.id} file={selected} url={base + selected.id + "/"} />
          </>
        )}
      </dialog>
    </section>
  );
}
