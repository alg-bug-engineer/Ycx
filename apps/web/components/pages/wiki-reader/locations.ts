/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

export type Position = { anchor: string; block_id?: string };
export type ReadBlock = Position & {
  text: string;
  heading: string;
  element: HTMLElement;
  isRow: boolean;
  columns: string[];
};

const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const locationPattern = /^wiki-block-(\d+)-([a-f0-9]{8})$/;

// Same whitespace normalization and 32-bit FNV-1a as the server's document index.
export function blockHash(value: string) {
  let hash = 2166136261;
  for (const byte of new TextEncoder().encode(value.replace(/\s+/gu, ""))) hash = Math.imul(hash ^ byte, 16777619);
  return (hash >>> 0).toString(16).padStart(8, "0");
}

export function readBlocks(root: HTMLElement): ReadBlock[] {
  const nodes = Array.from(root.querySelectorAll<HTMLElement>("h1,h2,h3,h4,h5,h6,p,li,pre,tr")).filter(
    (el) => (el.tagName === "TR" || !el.closest("tr")) && !(el.tagName === "LI" && el.querySelector("p,li"))
  );
  const ids = new Set<string>();
  const duplicates = new Set<string>();
  for (const el of nodes) {
    const id = el.dataset.id;
    if (id && ids.has(id)) duplicates.add(id);
    if (id) ids.add(id);
  }
  let heading = "";
  return nodes.map((element, index) => {
    const raw = element.textContent ?? "";
    if (/^H[1-6]$/.test(element.tagName)) heading = raw.trim();
    const id = element.dataset.id;
    const isRow = element.tagName === "TR";
    const columns = isRow
      ? Array.from((element as HTMLTableRowElement).cells, (cell) => cell.textContent?.trim() ?? "")
      : [];
    return {
      element,
      heading,
      text: isRow ? columns.join(" · ") : raw.trim(),
      columns,
      isRow,
      anchor: "wiki-block-" + index + "-" + blockHash(raw),
      block_id: id && uuid.test(id) && !duplicates.has(id) ? id : undefined,
    };
  });
}

export function resolveBlock<T extends Position>(blocks: T[], position: Position): T | undefined {
  const match = locationPattern.exec(position.anchor);
  if (!match) return;
  const same = (block: T) => block.anchor.endsWith("-" + match[2]);
  if (position.block_id) return blocks.find((block) => block.block_id === position.block_id && same(block));
  const atIndex = blocks[Number(match[1])];
  if (atIndex && same(atIndex)) return atIndex;
  const matches = blocks.filter(same);
  if (matches.length === 1) return matches[0];
}

export function blockFragment(position?: Position) {
  if (!position || !locationPattern.test(position.anchor)) return "";
  return "#" + position.anchor + (position.block_id && uuid.test(position.block_id) ? "." + position.block_id : "");
}

export function parseFragment(fragment: string): Position | undefined {
  const [anchor, block_id] = fragment.replace(/^#/, "").split(".");
  if (locationPattern.test(anchor) && (!block_id || uuid.test(block_id))) return { anchor, block_id };
}

// Compare complete lines, not rendered markup. Cap the matrix for large manuals.
export function changesBetween(before: string[], after: string[]) {
  let start = 0;
  while (start < before.length && start < after.length && before[start] === after[start]) start++;
  let end = 0;
  while (
    end < before.length - start &&
    end < after.length - start &&
    before[before.length - 1 - end] === after[after.length - 1 - end]
  )
    end++;
  const left = before.slice(start, before.length - end);
  const right = after.slice(start, after.length - end);
  const result: { text: string; removed: boolean; line: number }[] = [];
  if (left.length * right.length > 250000 || Math.max(left.length, right.length) > 4000) {
    left.forEach((text, i) => result.push({ text, line: start + i + 1, removed: true }));
    right.forEach((text, i) => result.push({ text, line: start + i + 1, removed: false }));
    return result;
  }
  const lengths = Array.from({ length: left.length + 1 }, () => new Uint16Array(right.length + 1));
  for (let i = left.length - 1; i >= 0; i--) {
    for (let j = right.length - 1; j >= 0; j--) {
      lengths[i][j] = left[i] === right[j] ? 1 + lengths[i + 1][j + 1] : Math.max(lengths[i + 1][j], lengths[i][j + 1]);
    }
  }
  let i = 0,
    j = 0;
  while (i < left.length || j < right.length) {
    if (i < left.length && j < right.length && left[i] === right[j]) {
      i++;
      j++;
    } else if (j === right.length || (i < left.length && lengths[i + 1][j] >= lengths[i][j + 1])) {
      result.push({ text: left[i], removed: true, line: start + i + 1 });
      i++;
    } else {
      result.push({ text: right[j], removed: false, line: start + j + 1 });
      j++;
    }
  }
  return result;
}
