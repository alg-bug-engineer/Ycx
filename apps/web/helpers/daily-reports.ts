/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

export type ReportSettings = {
  summary_enabled: boolean;
  summary_time: string;
  recipients: string[];
  personal_enabled: boolean;
  personal_time: string;
};
export type ReportMember = { id: string; name: string; email: string };

export function eligibleRecipients(ids: string[], members: ReportMember[]) {
  const allowed = new Set(members.map((member) => member.id));
  return Array.from(new Set(ids)).filter((id) => allowed.has(id));
}
