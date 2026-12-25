/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */
const shortcuts = [
  ["created_by_id", "创建人"],
  ["assignee_id", "负责人"],
  ["priority", "优先级"],
] as const;

export function boardShortcuts(available: readonly string[], applied: readonly string[]) {
  return shortcuts.filter(([id]) => available.includes(id) && !applied.includes(id));
}
