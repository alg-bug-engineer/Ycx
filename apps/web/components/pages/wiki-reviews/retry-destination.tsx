/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Button } from "@makeplane/propel/components/button";
import { directory } from "../list/tree";
import { useWikiShell } from "../list/wiki-shell-context";
import { retryTarget, targets } from "./review";
import type { Review, RetryMode, Destination } from "./review";

type Props = {
  row: Review;
  workspaceSlug: string;
  projectId: string;
  mode: RetryMode;
  address: string;
  setTarget: (mode: RetryMode, address: string) => void;
  working: boolean;
  retry: (destination?: Destination) => void;
};

const field =
  "mt-1 block w-full min-w-0 max-w-full truncate rounded-md border border-subtle bg-surface-1 px-2.5 py-2 text-body-sm-regular text-primary focus:border-accent-strong";
const modes = Object.keys(targets) as RetryMode[];

export function RetryDestination({ row, workspaceSlug, projectId, working, mode, address, setTarget, retry }: Props) {
  const wiki = useWikiShell();
  const canChange = !row.published_version && !row.published_page_id;
  const active = canChange ? mode : "current";
  const html = active === "html";
  const destination = retryTarget(active, address, window.location.origin, workspaceSlug, projectId);
  const base = "/" + encodeURIComponent(workspaceSlug) + "/projects/" + projectId + "/pages/";
  const path = directory(wiki?.nodes ?? []);
  const options =
    active === "update" || active === "draft"
      ? (wiki?.nodes ?? [])
          .filter((node) => node.editable)
          .map((node) => ({
            id: node.id,
            name:
              [...path.ancestors(node.id), node].map((parent) => parent.name).join(" / ") +
              (node.access === 1 ? " · 私有" : ""),
          }))
      : [];
  const picked =
    destination &&
    ("page_id" in destination ? destination.page_id : "parent_id" in destination ? destination.parent_id : undefined);
  const error = address.trim() && !destination;
  const contents = (
    <fieldset disabled={working} className="min-w-0 space-y-3 pt-3">
      {canChange ? (
        <label className="block min-w-0">
          重新生成的目标
          <select className={field} value={active} onChange={(e) => setTarget(e.target.value as RetryMode, "")}>
            {modes.map((key) => (
              <option key={key} value={key}>
                {targets[key]}
              </option>
            ))}
          </select>
        </label>
      ) : (
        <p>已有发布记录，只能沿用原目标。</p>
      )}
      {active !== "current" && (
        <>
          {options.length > 0 && (
            <label className="block min-w-0">
              {active === "draft" ? "选择上级目录" : "选择目标文档"}
              <select
                className={field}
                value={picked ?? ""}
                onChange={(e) => setTarget(active, e.target.value ? base + e.target.value : "")}
              >
                <option value="">从当前知识库选择</option>
                {options.map((option) => (
                  <option key={option.id} value={option.id}>
                    {option.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label className="block min-w-0">
            {html ? "粘贴词条链接" : options.length ? "或粘贴同一知识库的链接" : "粘贴同一知识库的链接"}
            <input
              className={field}
              spellCheck={false}
              autoComplete="off"
              inputMode="url"
              value={address}
              aria-invalid={!!error}
              onChange={(e) => setTarget(active, e.target.value)}
              placeholder={html ? "从应用内「分享词条」复制" : "复制文档或目录的地址"}
            />
          </label>
          {error ? (
            <p role="alert" className="text-body-xs-regular text-danger-primary">
              {html ? "请使用本知识库的完整词条链接，须包含应用和词条。" : "请使用本知识库的文档或目录链接。"}
            </p>
          ) : (
            <p className="text-body-xs-regular text-secondary">
              {html
                ? "仅生成提醒，不直接改写应用。"
                : active === "draft"
                  ? "采纳后会在所选目录下创建文档。"
                  : "采纳后会修订所选文档。"}
              需由有权审核该目标的成员重新核对。
            </p>
          )}
        </>
      )}
      <Button
        variant="secondary"
        size="sm"
        stretch="auto"
        label="核对并重新生成"
        disabled={working || (active !== "current" && !destination)}
        onClick={() => retry(destination)}
      />
    </fieldset>
  );
  return row.status === "pending" ? (
    <details className="min-w-0 border-t border-subtle pt-3">
      <summary className="cursor-pointer text-body-sm-medium">{canChange ? "更换目标或重新生成" : "重新生成"}</summary>
      {contents}
    </details>
  ) : (
    contents
  );
}
