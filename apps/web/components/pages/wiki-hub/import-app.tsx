/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useRef, useState } from "react";
import { Button } from "@makeplane/propel/components/button";
import { Checkbox } from "@makeplane/propel/components/checkbox";
import {
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogHeading,
  DialogMain,
  DialogTitle,
} from "@makeplane/propel/components/dialog";
import { Icon } from "@makeplane/propel/components/icon";
import { InputField } from "@makeplane/propel/components/input-field";
import { CodeOutline, LockedOutline, UploadOutline, WarningCircleOutline } from "@makeplane/propel/icons";
import { WikiViewer, wikiApi } from "@/components/pages/wiki-app";
import type { WikiApp } from "@/components/pages/wiki-app";
import { applicationFormats, fileProblem, maxTitleLength } from "./hub";

type Props = {
  workspaceSlug: string;
  current?: WikiApp;
  onClose: () => void;
  onPublish: (app: WikiApp) => void;
};

export function ImportApp({ workspaceSlug, current, onClose, onPublish }: Props) {
  const picker = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState<"upload" | "publish">();
  const [error, setError] = useState("");
  const [previewing, setPreviewing] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [draft, setDraft] = useState<WikiApp>();
  const [title, setTitle] = useState(current?.title ?? "");
  const [isPrivate, setPrivate] = useState(current?.is_private ?? false);

  async function selectFile(files: FileList) {
    if (busy || !files.length) return;
    setDraft(undefined);
    const file = files[0];
    const problem = files.length > 1 ? "请一次选择一个文件。" : fileProblem(file);
    if (problem) {
      setError(problem);
      return;
    }
    setError("");
    setBusy("upload");
    try {
      const result = await wikiApi.preview(workspaceSlug, file, current?.id);
      setDraft(result);
      setTitle(result.title);
    } catch (err) {
      setError(err instanceof Error ? err.message : "导入失败，请检查文件后重试。");
    } finally {
      setBusy(undefined);
    }
  }

  async function publish() {
    if (!draft || busy || !title.trim()) return;
    setError("");
    setBusy("publish");
    try {
      const app = await wikiApi.publish(workspaceSlug, draft.version, title.trim(), current?.is_private ?? isPrivate);
      onPublish(app);
    } catch (err) {
      setError(err instanceof Error ? err.message : "发布失败，请检查网络后重试。");
    } finally {
      setBusy(undefined);
    }
  }

  if (draft && previewing) {
    return (
      <WikiViewer workspaceSlug={workspaceSlug} appId={draft.version} preview onClose={() => setPreviewing(false)} />
    );
  }
  const publishing = busy === "publish";
  return (
    <Dialog
      open
      disablePointerDismissal
      onOpenChange={(open) => {
        if (!open && !publishing) onClose();
      }}
    >
      <DialogContent size="xs">
        <DialogMain>
          <DialogHeader>
            <DialogHeading>
              <DialogTitle>{current ? "更新知识应用" : "导入知识应用"}</DialogTitle>
              <DialogDescription>
                {current
                  ? `发布后将替换「${current.title}」的当前版本，保留原链接和可见范围。`
                  : "选择离线网页。预览仅自己可见，发布后可在知识库打开。"}
              </DialogDescription>
            </DialogHeading>
          </DialogHeader>
          <DialogBody tabIndex={0}>
            <div className="space-y-4 text-body-sm-regular text-secondary">
              <input
                ref={picker}
                type="file"
                accept={applicationFormats}
                hidden
                onChange={(event) => {
                  if (event.target.files) void selectFile(event.target.files);
                  event.target.value = "";
                }}
              />
              {draft ? (
                <>
                  <div className="flex items-center gap-3 rounded-lg bg-layer-1 p-3">
                    <CodeOutline className="size-5 shrink-0 text-accent-primary" />
                    <div className="min-w-0 flex-1">
                      <p className="font-mono truncate text-primary" title={draft.entry}>
                        {draft.entry}
                      </p>
                      <p className="mt-1 text-caption-md-regular">
                        {draft.term_count} 个词条 · {draft.path_count} 条路径
                      </p>
                    </div>
                    <Button
                      label="重新选择"
                      variant="ghost"
                      size="sm"
                      stretch="auto"
                      onClick={() => picker.current?.click()}
                      disabled={publishing}
                    />
                  </div>
                  <InputField
                    label="应用名称"
                    value={title}
                    onChange={(event) => setTitle(event.target.value)}
                    size="xl"
                    orientation="vertical"
                    maxLength={maxTitleLength}
                    required
                    disabled={publishing}
                  />
                  {current ? (
                    <p>{current.is_private ? "仅本人可见" : "团队可见"}</p>
                  ) : (
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <Checkbox
                        label="仅本人可见"
                        icon={<Icon icon={LockedOutline} />}
                        checked={isPrivate}
                        onCheckedChange={setPrivate}
                        disabled={publishing}
                      />
                      {!isPrivate && <span className="text-caption-md-regular">发布后团队成员可以访问</span>}
                    </div>
                  )}
                  {draft.warnings.length > 0 && (
                    <div className="flex items-start gap-2 rounded-md border border-subtle p-3">
                      <WarningCircleOutline className="size-4 shrink-0" />
                      <ul className="space-y-1 text-body-xs-regular">
                        {draft.warnings.map((warning) => (
                          <li key={warning}>{warning}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                  <p className="text-caption-md-regular">
                    预览 30 分钟内有效。网页脚本会在预览时运行，请仅打开可信文件。
                  </p>
                </>
              ) : (
                <button
                  type="button"
                  aria-label={busy ? "正在上传并检查文件" : "选择 HTML 或 ZIP 文件"}
                  disabled={!!busy}
                  onClick={() => picker.current?.click()}
                  onDragOver={(event) => {
                    event.preventDefault();
                    setDragging(true);
                  }}
                  onDragLeave={() => setDragging(false)}
                  onDrop={(event) => {
                    event.preventDefault();
                    setDragging(false);
                    void selectFile(event.dataTransfer.files);
                  }}
                  data-dragging={dragging}
                  className="flex w-full flex-col items-center gap-2 rounded-xl border border-dashed border-strong px-4 py-7 hover:bg-layer-1 focus-visible:ring-2 focus-visible:ring-accent-strong data-[dragging=true]:bg-accent-subtle"
                >
                  <UploadOutline className="pointer-events-none size-6 text-accent-primary" />
                  <span role="status" className="pointer-events-none text-body-sm-medium text-primary">
                    {busy ? "正在上传并检查文件…" : "点击选择文件或拖放到这里"}
                  </span>
                  <span className="pointer-events-none text-caption-md-regular">
                    单个 HTML，或包含 index.html 及资源的 ZIP，最大 16 MiB
                  </span>
                </button>
              )}
              {error && (
                <p role="alert" className="wrap-anywhere text-danger-primary">
                  {error}
                </p>
              )}
            </div>
          </DialogBody>
        </DialogMain>
        <DialogActions>
          <Button label="取消" variant="secondary" size="md" stretch="auto" disabled={publishing} onClick={onClose} />
          {draft && (
            <>
              <Button
                variant="secondary"
                size="md"
                stretch="auto"
                label="预览"
                disabled={publishing}
                onClick={() => setPreviewing(true)}
              />
              <Button
                variant="primary"
                size="md"
                stretch="auto"
                label={current ? "发布更新" : "发布"}
                loading={publishing}
                disabled={!title.trim()}
                onClick={() => void publish()}
              />
            </>
          )}
        </DialogActions>
      </DialogContent>
    </Dialog>
  );
}
