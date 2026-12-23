/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// plane imports
import {
  AiStarFourOutline,
  ImageOutline,
  LockOutline,
  MailOutline,
  SettingsOutline,
  WorkspaceOutline,
} from "@makeplane/propel/icons";
// types
import type { TSidebarMenuItem } from "./types";

export type TCoreSidebarMenuKey = "general" | "email" | "workspace" | "authentication" | "ai" | "image";

export const coreSidebarMenuLinks: Record<TCoreSidebarMenuKey, TSidebarMenuItem> = {
  general: {
    Icon: SettingsOutline,
    name: "常规",
    description: "查看实例基本信息。",
    href: `/general/`,
  },
  email: {
    Icon: MailOutline,
    name: "邮件通知",
    description: "配置邮件服务。",
    href: `/email/`,
  },
  workspace: {
    Icon: WorkspaceOutline,
    name: "工作区",
    description: "管理全部工作区。",
    href: `/workspace/`,
  },
  authentication: {
    Icon: LockOutline,
    name: "身份验证",
    description: "管理登录方式。",
    href: `/authentication/`,
  },
  ai: {
    Icon: AiStarFourOutline,
    name: "人工智能",
    description: "配置智能助手凭据。",
    href: `/ai/`,
  },
  image: {
    Icon: ImageOutline,
    name: "第三方图库",
    description: "设置第三方图库。",
    href: `/image/`,
  },
};
