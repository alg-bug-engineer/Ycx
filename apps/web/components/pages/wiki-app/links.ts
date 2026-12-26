/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

export function wikiLink(slug: string, project: string, app: string, term?: string) {
  const params = new URLSearchParams({ app });
  if (term) params.set("term", term);
  return "/" + encodeURIComponent(slug) + "/projects/" + project + "/pages?" + params;
}

// Only a trusted, deployment-controlled static host may receive the document.
export function runnerUrl(configured: string, site: string, nonce: string) {
  const url = new URL(configured || site);
  if (
    url.origin !== site &&
    url.protocol !== "https:" &&
    !(url.protocol === "http:" && ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname))
  ) {
    throw new Error("请检查应用预览域名的 HTTPS 配置。");
  }
  if (url.pathname !== "/" || url.username || url.password || url.search || url.hash)
    throw new Error("请配置正确的应用预览域名。");
  return url.origin + "/wiki-runner.html#" + nonce;
}

export function issueCitation(slug: string, project: string, issue: string, type?: string, source?: string) {
  const comment = (type === "comment" || type === "delivery") && source ? "#comment-" + encodeURIComponent(source) : "";
  return "/" + encodeURIComponent(slug) + "/projects/" + project + "/issues/" + issue + comment;
}
