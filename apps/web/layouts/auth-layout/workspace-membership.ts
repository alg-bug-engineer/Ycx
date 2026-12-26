/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

type Membership = { id: string; member: string; workspace: string; is_active?: boolean };

export function matchesMembership(record: Membership | undefined, userId?: string, workspaceId?: string) {
  return (
    !!record?.id &&
    !!userId &&
    !!workspaceId &&
    record.member === userId &&
    record.workspace === workspaceId &&
    record.is_active !== false
  );
}

// A denial must replace SWR's last successful value. Transport errors should
// leave the last verified membership intact while the same session reconnects.
export async function verifyMembership(
  load: () => Promise<Membership | undefined>,
  userId: string,
  workspaceId: string
) {
  try {
    return matchesMembership(await load(), userId, workspaceId);
  } catch (error) {
    if (error && typeof error === "object" && "status" in error && [401, 403, 404].includes(Number(error.status)))
      return false;
    throw error ?? new Error("工作区成员信息暂时不可用");
  }
}
