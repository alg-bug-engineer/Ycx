/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useRef, useState } from "react";
import { observer } from "mobx-react";
import { usePathname } from "next/navigation";
import { Button } from "@makeplane/propel/components/button";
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
import type { TIssueAttachment } from "@plane/types";
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
import { useFileSize } from "@/hooks/use-file-size";
import { makeIssueResult, resultLimit } from "@/store/issue/issue-result.store";
import type { ResultPrompt } from "@/store/issue/issue-result.store";

export const IssueResultDialog = observer(function IssueResultDialog() {
  const { result } = useIssueDetail();
  const path = usePathname();
  useEffect(() => () => result.prompt?.cancel(), [result, path]);
  return result.prompt ? <ResultForm prompt={result.prompt} /> : null;
});

function ResultForm({ prompt }: { prompt: ResultPrompt }) {
  const { card, stateName, title, submit, cancel } = prompt;
  const { attachment } = useIssueDetail();
  const { maxFileSize } = useFileSize();
  const fileInput = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File>();
  const [text, setText] = useState("");
  const [attachmentId, setAttachmentId] = useState("");
  const [attachments, setAttachments] = useState<TIssueAttachment[]>();
  const [failedToLoad, setFailedToLoad] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const tooLarge = !!file && file.size > maxFileSize;
  const canSave = !saving && !tooLarge && !!(file || makeIssueResult(text, attachmentId));

  useEffect(() => {
    if (!card) return;
    let active = true;
    attachment
      .fetchAttachments(card.workspaceSlug, card.projectId, card.issueId)
      .then(
        (files) =>
          active &&
          setAttachments((existing) =>
            existing ? [...files, ...existing.filter((item) => !files.some((loaded) => loaded.id === item.id))] : files
          )
      )
      .catch(() => active && setFailedToLoad(true));
    return () => {
      active = false;
    };
  }, [attachment, card]);

  const save = async () => {
    if (!canSave) return;
    setSaving(true);
    setError("");
    let selectedId = attachmentId;
    // Picking a file is local until confirmation. Reuse the upload if the subsequent PATCH fails.
    if (card && file) {
      try {
        const uploaded = await attachment.createAttachment(card.workspaceSlug, card.projectId, card.issueId, file);
        if (!uploaded?.id) throw new Error("Attachment upload failed");
        selectedId = uploaded.id;
        setAttachments((existing) => [...(existing ?? []), uploaded]);
        setAttachmentId(selectedId);
        setFile(undefined);
      } catch {
        setError("上传失败，请重新选择附件或改用结果说明。");
        setSaving(false);
        return;
      }
    }
    const result = makeIssueResult(text, selectedId);
    if (!result) {
      setSaving(false);
      return;
    }
    try {
      await submit(result);
    } catch {
      setError(
        file ? "附件已上传到卡片，关闭失败。请重试，无需重复上传。" : "提交失败，请检查网络、卡片权限及所选附件后重试。"
      );
      setSaving(false);
    }
  };

  return (
    <Dialog
      open
      disablePointerDismissal
      onOpenChange={(open) => {
        if (!open && !saving) cancel();
      }}
    >
      <DialogContent size="xs">
        <form
          className="flex min-h-0 flex-1 flex-col"
          onSubmit={(e) => {
            e.preventDefault();
            void save();
          }}
        >
          <DialogMain>
            <DialogHeader>
              <DialogHeading>
                <DialogTitle>记录卡片结果</DialogTitle>
                <DialogDescription>
                  {card ? "请填写说明或提供附件，至少一项。" : "直接创建已关闭的卡片时，请填写结果说明。"}
                  结果将保存在卡片评论中。
                </DialogDescription>
              </DialogHeading>
            </DialogHeader>
            <DialogBody tabIndex={0}>
              <div className="flex flex-col gap-4 text-body-sm-regular text-primary">
                <div className="rounded-md bg-layer-1 px-3 py-2">
                  <p className="line-clamp-2 font-medium wrap-anywhere">{title}</p>
                  <p className="mt-1 text-body-xs-regular text-secondary">目标状态「{stateName}」</p>
                </div>
                <label className="block space-y-2">
                  <span className="flex justify-between">
                    结果说明
                    <span className="text-secondary" aria-hidden="true">
                      {text.length}/{resultLimit}
                    </span>
                  </span>
                  <textarea
                    rows={4}
                    maxLength={resultLimit}
                    disabled={saving}
                    value={text}
                    onChange={(e) => setText(e.target.value)}
                    placeholder="说明交付内容、验证结果或取消原因"
                    className="w-full rounded-md border border-subtle bg-surface-1 px-3 py-2 focus:border-accent-strong"
                  />
                </label>
                {card && (
                  <fieldset disabled={saving} className="min-w-0 space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <span>结果附件</span>
                      <input
                        ref={fileInput}
                        type="file"
                        hidden
                        aria-label="选择新附件"
                        onChange={(event) => {
                          const selected = event.target.files?.[0];
                          if (!selected) return;
                          setAttachmentId("");
                          setFile(selected);
                          setError("");
                          event.target.value = "";
                        }}
                      />
                      <button type="button" className="text-accent-primary" onClick={() => fileInput.current?.click()}>
                        {file ? "更换文件" : "上传新附件"}
                      </button>
                    </div>
                    {file ? (
                      <div className="flex items-center gap-3 rounded-md border border-subtle px-3 py-2">
                        <span className="grow truncate">{file.name}</span>
                        <button className="shrink-0 text-secondary" type="button" onClick={() => setFile(undefined)}>
                          移除
                        </button>
                      </div>
                    ) : attachments?.length ? (
                      <select
                        aria-label="结果附件"
                        className="w-full truncate rounded-md border border-subtle bg-surface-1 px-3 py-2"
                        value={attachmentId}
                        onChange={(e) => setAttachmentId(e.target.value)}
                      >
                        <option value="">选择已上传的附件</option>
                        {attachments.map((item) => (
                          <option key={item.id} value={item.id}>
                            {item.attributes?.name || item.id}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <p className="text-body-xs-regular text-secondary">
                        {failedToLoad
                          ? "未能读取已有附件，可上传新文件或填写说明。"
                          : attachments
                            ? "暂无已上传的附件"
                            : "正在读取卡片附件…"}
                      </p>
                    )}
                    {file && !tooLarge && (
                      <p className="text-body-xs-regular text-secondary">
                        确认后文件将上传到本卡片。即使关闭失败，已上传的附件也会保留。
                      </p>
                    )}
                    {tooLarge && (
                      <p role="alert" className="text-danger-primary">
                        附件不能超过 {maxFileSize / 1024 / 1024} MB。
                      </p>
                    )}
                  </fieldset>
                )}
                {error && (
                  <p role="alert" className="text-danger-primary">
                    {error}
                  </p>
                )}
              </div>
            </DialogBody>
          </DialogMain>
          <DialogActions>
            <Button
              type="button"
              variant="secondary"
              size="md"
              stretch="auto"
              label="返回"
              disabled={saving}
              onClick={cancel}
            />
            <Button
              type="submit"
              variant="primary"
              size="md"
              stretch="auto"
              label={file ? "上传并关闭" : card ? "确认关闭" : "确认创建"}
              loading={saving}
              disabled={!canSave}
            />
          </DialogActions>
        </form>
      </DialogContent>
    </Dialog>
  );
}
