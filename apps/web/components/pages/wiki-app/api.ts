/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { API_BASE_URL } from "@plane/constants";

export type WikiApp = {
  id: string;
  project_id: string;
  version: string;
  title: string;
  entry: string;
  term_count: number;
  path_count: number;
  warnings: string[];
  is_private: boolean;
  can_edit: boolean;
  updated_at: string;
};

export type WikiContent = WikiApp & { html: string; anchor: string; preview_origin: string };
export type WikiCitation = {
  app_id: string;
  project_id: string;
  page_id: string;
  version: string;
  kind: "app" | "page" | "issue" | "report";
  anchor: string;
  block_id?: string;
  source_label?: string;
  source_type?: string;
  source_time?: string;
  source_id?: string;
  issue_key?: string;
  term_id: string;
  term_title: string;
  title: string;
  path: string;
  excerpt: string;
};

export type WikiScope = "all" | "wiki" | "project";
export type WikiAnswer = {
  status: "answered" | "search" | "ambiguous" | "empty" | "unavailable";
  answer: string;
  citations: WikiCitation[];
};

export async function wikiRequest<T>(
  slug: string,
  path: string,
  body?: FormData | Record<string, unknown>,
  signal?: AbortSignal
): Promise<T> {
  const headers = new Headers({ Accept: "application/json" });
  const init: RequestInit = { credentials: "include", cache: "no-store", headers, signal };
  if (body) {
    const csrf = await fetch(API_BASE_URL + "/auth/get-csrf-token/", init);
    if (!csrf.ok) throw new Error("请刷新登录状态后重试。");
    const token = await csrf.json();
    headers.set("X-CSRFToken", token.csrf_token);
    init.method = "POST";
    if (body instanceof FormData) init.body = body;
    else {
      headers.set("Content-Type", "application/json");
      init.body = JSON.stringify(body);
    }
  }
  const result = await fetch(
    API_BASE_URL + "/api/v1/workspaces/" + encodeURIComponent(slug) + "/wiki-apps/" + path,
    init
  );
  if (!result.ok) {
    const payload = await result.json().catch(() => null);
    const message = payload?.error;
    const errors: Record<number, string> = {
      400: "请检查文件和输入内容。",
      401: "登录状态已失效，请重新登录。",
      403: "当前账号没有访问权限。",
      404: "资料不存在、预览已过期或你没有访问权限。",
      409: "内容或权限已更新，请刷新后再试。",
      413: "上传超出服务器限制，请联系管理员检查 Wiki 导入配置。",
      429: "请求过于频繁，请稍后再试。",
    };
    throw new Error(
      typeof message === "string" && (result.status < 500 || result.status === 503)
        ? message
        : (errors[result.status] ?? "知识库服务暂不可用，请稍后重试。")
    );
  }
  return result.json();
}

export const wikiApi = {
  list: (slug: string) => wikiRequest<WikiApp[]>(slug, ""),
  preview: (slug: string, file: File, appId?: string) => {
    const form = new FormData();
    form.set("file", file);
    if (appId) form.set("app_id", appId);
    return wikiRequest<WikiApp>(slug, "preview/", form);
  },
  publish: (slug: string, version: string, title: string, isPrivate: boolean) =>
    wikiRequest<WikiApp>(slug, "publish/", { version, title, is_private: isPrivate }),
  content: (slug: string, appId: string, preview: boolean, termId: string | undefined, signal: AbortSignal) => {
    if (!/^[a-f0-9-]{36}$/i.test(appId)) throw new Error("无效的应用链接。");
    const term = termId ? "?" + new URLSearchParams({ term: termId }) : "";
    return wikiRequest<WikiContent>(slug, (preview ? "drafts/" : "") + appId + "/" + term, undefined, signal);
  },
  ask: (
    slug: string,
    question: string,
    generate: boolean,
    issueId: string | undefined,
    signal: AbortSignal,
    scope: WikiScope = "all",
    projectId?: string
  ) =>
    wikiRequest<WikiAnswer>(
      slug,
      "ask/",
      { question, generate, issue_id: issueId, scope, project_id: projectId },
      signal
    ),
};
