/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TIssueActivity } from "@plane/types";

export const getRelationActivityContent = (activity: TIssueActivity | undefined): string | undefined => {
  if (!activity) return;

  switch (activity.field) {
    case "blocking":
      return activity.old_value === "" ? `标记此项阻塞了 ` : `移除了阻塞项 `;
    case "blocked_by":
      return activity.old_value === "" ? `标记此项被以下工作项阻塞 ` : `移除了此项的阻塞关系 `;
    case "duplicate":
      return activity.old_value === "" ? `将此项标为重复，原工作项为 ` : `移除了重复关联 `;
    case "relates_to":
      return activity.old_value === "" ? `关联了工作项 ` : `取消关联工作项 `;
  }

  return;
};
