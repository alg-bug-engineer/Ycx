/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

export function versionKey(
  workspaceSlug: string | undefined,
  projectId: string | undefined,
  userId: string | undefined,
  pageId: string | undefined,
  versionId?: string
) {
  if (!workspaceSlug || !userId || !pageId) return null;
  const scope = [workspaceSlug, projectId ?? "", userId, pageId];
  return versionId ? ["page-version", ...scope, versionId] : ["page-versions", ...scope];
}

// Access to a historical version may be revoked while the current page remains visible.
export const versionPolicy = {
  revalidateOnMount: true,
  revalidateOnFocus: true,
  revalidateOnReconnect: true,
  keepPreviousData: false,
  dedupingInterval: 0,
};
