/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

export function diagramSource(text: string, language?: string | null) {
  const fenced = text.trim().match(/^```mermaid[ \t]*\r?\n([\s\S]*?)\r?\n\s*```$/i);
  return fenced?.[1] ?? (language?.toLowerCase() === "mermaid" ? text.trim() : "");
}
