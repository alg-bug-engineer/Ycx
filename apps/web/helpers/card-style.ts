/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

export type CardAppearance = { category: string; frequency: string; run: boolean };
const categories: Record<string, number> = { 数据: 211, 系统: 268, 日常: 165 };
export function identityHue(id: string) {
  let hash = 0;
  for (const ch of id) hash = (Math.imul(hash, 31) + ch.charCodeAt(0)) >>> 0;
  // Spread similar IDs across the hue wheel.
  return (Math.imul(hash ^ (hash >>> 16), 0x9e3779b1) >>> 0) % 360;
}
export function cardStyle(meta?: CardAppearance, child = false) {
  const category = meta?.category?.trim() || "";
  const kind = meta?.run ? "周期子卡" : meta?.frequency ? "周期父卡" : child ? "子任务" : "普通任务";
  const hue = category
    ? Object.hasOwn(categories, category)
      ? categories[category]
      : identityHue(category)
    : meta?.run
      ? 165
      : meta?.frequency
        ? 285
        : child
          ? 195
          : 218;
  const accent = category || kind !== "普通任务" ? "hsl(" + hue + " 62% 48%)" : "#8993a3";
  return {
    accent,
    category,
    kind,
    label: [category, kind === "普通任务" && category ? "" : kind].filter(Boolean).join(" · "),
  };
}
