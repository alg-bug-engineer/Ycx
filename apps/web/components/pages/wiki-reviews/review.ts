/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */
export const statuses = {
  pending: "待审核",
  unassigned: "待分配",
  failed: "生成失败",
  recheck: "需复核",
  published: "已发布",
  rejected: "已驳回",
  acknowledged: "已确认",
};
export const kinds = { update: "修订文档", draft: "新建文档", html: "应用更新提醒" };
export const indexLabels = {
  ready: "已可检索",
  superseded: "正文已更新",
  pending: "未发布",
  unchanged: "应用内容未变",
  failed: "检索验证失败，未发布",
};
export const historyLabels: Record<string, string> = {
  queued: "进入审核队列",
  generated: "生成建议",
  edited: "编辑建议",
  retry: "重新生成",
  index_failed: indexLabels.failed,
  ...statuses,
};
export type Review = {
  id: string;
  kind: keyof typeof kinds;
  status: keyof typeof statuses;
  issue_id: string;
  issue_title: string;
  identifier: string;
  source_project_id: string;
  source_text: string;
  source_comment_id?: string;
  target_id?: string;
  target_title: string;
  term_id?: string;
  owner_name: string;
  can_review: boolean;
  audience: string;
  audience_allowed: boolean;
  before: string;
  proposal: string;
  note: string;
  updated_at: string;
  published_page_id?: string;
  published_version?: string;
  index_status: keyof typeof indexLabels;
  history: { action: string; actor: string; at: string; note: string; version?: string }[];
};
export type Queue = { enabled: boolean; can_scan: boolean; results: Review[] };
export type Action = "edit" | "retry" | "approve" | "reject";
export const targets = {
  current: "沿用原目标",
  update: "修订已有文档",
  draft: "在目录下新建草稿",
  html: "提醒更新应用词条",
};
export type RetryMode = keyof typeof targets;
export type Destination = { page_id: string } | { parent_id: string } | { app_id: string; term_id: string };
export type LocalDraft = {
  version: string;
  status: Review["status"];
  audience?: string;
  proposal?: string;
  note?: string;
  consent?: boolean;
  mode?: RetryMode;
  address?: string;
};

const idPattern = /^[a-f\d]{8}-(?:[a-f\d]{4}-){3}[a-f\d]{12}$/i;

export function retryTarget(
  mode: RetryMode,
  address: string,
  origin: string,
  workspaceSlug: string,
  projectId: string
): Destination | undefined {
  if (mode === "current" || !address.trim()) return;
  let link: URL;
  try {
    link = new URL(address.trim(), origin);
  } catch {
    return;
  }
  if (link.origin !== origin || link.username || link.password) return;
  const base = "/" + encodeURIComponent(workspaceSlug) + "/projects/" + projectId + "/pages";
  const path = link.pathname.replace(/\/$/, "");
  const apps = link.searchParams.getAll("app");
  const terms = link.searchParams.getAll("term");
  if (mode === "html") {
    if (path !== base || apps.length !== 1 || terms.length !== 1 || !idPattern.test(apps[0])) return;
    const term = terms[0].trim();
    if (term && term.length <= 128) return { app_id: apps[0], term_id: term };
    return;
  }
  if (!path.startsWith(base + "/") || apps.length || terms.length) return;
  const id = path.slice(base.length + 1);
  if (!idPattern.test(id)) return;
  return mode === "update" ? { page_id: id } : { parent_id: id };
}

export function hasChanges(draft?: LocalDraft) {
  return !!draft && (draft.proposal !== undefined || !!draft.note?.trim());
}

// Bind local edits to the exact revision. A reopened issue can change the projected
// review status even if its stored updated_at has not changed yet.
export function reviewState(row: Review, draft?: LocalDraft) {
  const stale = !!draft && (draft.version !== row.updated_at || draft.status !== row.status);
  return {
    conflict: stale && hasChanges(draft),
    proposal: draft?.proposal ?? row.proposal,
    note: draft?.note ?? "",
    consent: !stale && !!draft?.consent && draft.audience === row.audience && row.audience_allowed,
    mode: row.published_version || row.published_page_id ? ("current" as const) : (draft?.mode ?? "current"),
    address: draft?.address ?? "",
  };
}

export function retainChanges(row: Review, draft?: LocalDraft): LocalDraft | undefined {
  if (!hasChanges(draft)) return;
  return { version: row.updated_at, status: row.status, proposal: draft?.proposal, note: draft?.note };
}

export const closed = (status: Review["status"]) => ["published", "rejected", "acknowledged"].includes(status);
export function decision(
  row: Review,
  action: Action,
  proposal: string,
  note: string,
  consent: boolean,
  target?: Destination
) {
  if (!row.can_review || closed(row.status)) return;
  if (target && (action !== "retry" || row.published_version || row.published_page_id)) return;
  const editing = action === "edit" || action === "approve";
  if (editing && (row.status !== "pending" || !proposal.trim())) return;
  if (action === "approve" && (!row.audience_allowed || !consent)) return;
  return {
    ...target,
    action,
    expected_updated_at: row.updated_at,
    proposal: editing ? proposal.trim() : undefined,
    note: note.trim(),
    confirm_audience: action === "approve" && consent,
    use_ai: action === "retry",
  };
}
