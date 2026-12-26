/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useRef, useState } from "react";
import { observer } from "mobx-react";
import { useBlocker } from "react-router";
import { Button } from "@makeplane/propel/components/button";
import { copyTextToClipboard } from "@plane/utils";
import { setToast } from "@plane/blocks/toast";
import { documentChanged } from "./edit-session";
import type { WikiEditSession } from "./edit-session";

export const WikiNavigationGuard = observer(function WikiNavigationGuard({ session }: { session: WikiEditSession }) {
  const pending = session.pendingRevision !== null;
  const dialog = useRef<HTMLDialogElement>(null);
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      session.pendingRevision !== null && documentChanged(currentLocation.pathname, nextLocation.pathname)
  );
  useEffect(() => {
    if (!pending) return;
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = true;
    }
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [pending]);
  useEffect(() => {
    if (blocker.state !== "blocked") return;
    if (!pending) {
      blocker.proceed();
      return;
    }
    const node = dialog.current;
    node?.showModal();
    return () => node?.close();
  }, [blocker, pending]);
  if (blocker.state !== "blocked") return null;
  return (
    <dialog
      ref={dialog}
      aria-label="离开未同步的文档"
      onCancel={(event) => {
        event.preventDefault();
        blocker.reset();
      }}
      className="shadow-xl m-auto max-w-[min(92vw,440px)] space-y-4 rounded-xl border border-subtle bg-surface-1 p-5 text-primary backdrop:bg-black/40"
    >
      <h2 className="text-body-md-semibold">文档还有未同步的修改</h2>
      <p className="text-body-sm-regular text-secondary">
        建议等同步完成后再离开。离开会中断本次同步，若文档版本或权限已变，修改可能无法恢复。
      </p>
      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="primary" size="md" stretch="auto" label="留在文档" onClick={() => blocker.reset()} />
        <Button variant="secondary" size="md" stretch="auto" label="仍然离开" onClick={() => blocker.proceed()} />
      </div>
    </dialog>
  );
});

type Props = {
  session: WikiEditSession;
  revision: string;
  locked: boolean;
  archived: boolean;
  editable: boolean;
  disconnected: boolean;
  verifying: boolean;
};
export const PendingEdits = observer(function PendingEdits({
  session,
  revision,
  locked,
  archived,
  editable,
  disconnected,
  verifying,
}: Props) {
  const [confirm, setConfirm] = useState(false);
  const [manual, setManual] = useState("");
  if (session.pendingRevision === null) return null;
  const changed = session.changed(revision);
  const message = changed
    ? "文档版本已改变，之前的修改不会写入新版本。"
    : archived
      ? "文档已归档，恢复后可继续同步。"
      : locked
        ? "文档已锁定，请在解锁后继续同步。"
        : !editable
          ? "编辑权限已变化，请联系文档负责人。"
          : disconnected
            ? "连接中断，请恢复网络后重试。"
            : verifying
              ? "已重新连接，请核对上次的修改是否完整。"
              : "请进入编辑模式，使用原账号和浏览器继续同步。";
  async function copy() {
    const text = session.text();
    if (!text) {
      setToast({ type: "error", title: "当前窗口没有可复制的文本，请保留原浏览器的站点数据。" });
      return;
    }
    try {
      await copyTextToClipboard(text);
      setToast({ type: "success", title: "已复制本地文本，请对照最新版本手动合并。" });
    } catch {
      setManual(text);
    }
  }
  return (
    <div
      role="alert"
      className="max-h-[35dvh] shrink-0 space-y-2 overflow-y-auto border-b border-subtle bg-layer-1 px-4 py-2 text-body-xs-regular text-secondary"
    >
      <p>
        <strong className="font-medium text-primary">有修改未确认同步。</strong>
        {message}请勿清除本机站点数据。
      </p>
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" className="font-medium text-accent-primary" onClick={() => void copy()}>
          复制本地文本
        </button>
        {(changed || verifying) &&
          (confirm ? (
            <>
              <span>关闭后本窗口不再提供旧文本。</span>
              <button type="button" onClick={() => setConfirm(false)}>
                取消
              </button>
              <button type="button" className="text-danger-primary" onClick={() => session.clear()}>
                确认已处理
              </button>
            </>
          ) : (
            <button type="button" onClick={() => setConfirm(true)}>
              已自行处理
            </button>
          ))}
      </div>
      {manual && (
        <textarea
          className="block w-full rounded border border-subtle bg-surface-1 p-2"
          aria-label="请手动复制本地文本"
          rows={4}
          value={manual}
          onFocus={(event) => event.currentTarget.select()}
          readOnly
        />
      )}
    </div>
  );
});
