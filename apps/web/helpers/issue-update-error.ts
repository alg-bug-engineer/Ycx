/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { setToast } from "@plane/blocks/toast";
import { IssueResultCancelled } from "@/store/issue/issue-result.store";

export function handleIssueUpdateError(error: unknown) {
  if (error instanceof IssueResultCancelled) return;
  setToast({ type: "error", title: "更新卡片失败，请刷新后重试。" });
}
