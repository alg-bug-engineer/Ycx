/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { ISSUE_PRIORITIES } from "@plane/constants";
const stateNames = new Map(
  Object.entries({
    backlog: "待办",
    unstarted: "未开始",
    todo: "待办",
    "to do": "待办",
    "in progress": "进行中",
    started: "进行中",
    completed: "已完成",
    done: "已完成",
    canceled: "已取消",
    cancelled: "已取消",
  })
);
export function activityState(value?: string | null) {
  return stateNames.get(value?.toLowerCase() ?? "") ?? value;
}
export function activityPriority(value?: string | null) {
  return ISSUE_PRIORITIES.find((item) => item.key === value?.toLowerCase())?.title ?? (value || "无");
}
