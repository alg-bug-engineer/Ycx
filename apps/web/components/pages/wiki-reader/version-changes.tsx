/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */
import { useMemo } from "react";
import { changesBetween, readBlocks } from "./locations";

function lines(html: string) {
  // Parse into inert template content to avoid fetching assets while computing a text diff.
  const template = document.createElement("template");
  template.innerHTML = html;
  const root = document.createElement("article");
  root.append(template.content);
  return readBlocks(root)
    .map((item) => item.text)
    .filter(Boolean);
}

export function VersionChanges({ before, after }: { before: string; after: string }) {
  const diff = useMemo(() => changesBetween(lines(before), lines(after)), [before, after]);
  return (
    <details open className="mx-5 mb-4 rounded-lg border border-subtle p-3 text-body-sm-regular">
      <summary className="cursor-pointer text-body-sm-medium">恢复后的正文变化 · {diff.length} 处</summary>
      <p className="my-2 text-caption-md-regular text-secondary">
        只比较文字，格式与媒体见下方预览。恢复会保留当前权限和目录位置。
      </p>
      <div className="max-h-64 overflow-auto">
        {diff.map((row) => (
          <p
            key={String(row.removed) + row.line}
            className={row.removed ? "bg-red-500/10 p-1.5 line-through" : "bg-green-500/10 p-1.5"}
          >
            {row.removed ? "−" : "+"} {row.line}　{row.text}
          </p>
        ))}
      </div>
    </details>
  );
}
