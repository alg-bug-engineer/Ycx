/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { createHash } from "node:crypto";
import { once } from "node:events";
import type { AddressInfo } from "node:net";
import { HocuspocusProvider } from "@hocuspocus/provider";
import { Hocuspocus } from "@hocuspocus/server";
import { WebSocketServer } from "ws";
import * as Y from "yjs";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Database } from "@/extensions/database";
import { PageAccess } from "@/extensions/page-access";
import { TitleSyncExtension } from "@/extensions/title-sync";
import { onAuthenticate } from "@/lib/auth";
import { drainCollaborationServer } from "@/lib/drain-server";
import { AppError } from "@/lib/errors";
import type { HocusPocusServerContext } from "@/types";

const id = "11111111-1111-4111-8111-111111111111";
const api = vi.hoisted(() => ({
  binary: Buffer.alloc(0) as Buffer,
  html: "",
  title: "原题",
  status: 200,
  wiki: true,
  attempts: 0,
  authors: [] as string[],
}));
vi.mock("@/redis", () => ({ redisManager: {} }));
vi.mock("@/services/user.service", () => ({
  UserService: class {
    currentUser = (cookie: string) => Promise.resolve({ id: cookie, display_name: cookie });
    getPageAccess = () => Promise.resolve({ project_id: "project", read_only: false, wiki: api.wiki });
  },
}));
vi.mock("@/services/page/handler", () => ({
  getPageService: (_type: string, ctx: HocusPocusServerContext) => {
    const headers = new Map<string, string>();
    return {
      setHeader: (key: string, value: string) => headers.set(key, value),
      fetchDescriptionBinary: async () => api.binary,
      fetchDetails: async () => ({ name: api.title, description_html: "<p>正文</p>" }),
      updateDescriptionBinary: async (
        _page: string,
        payload: { description_html: string; description_binary: string; name?: string }
      ) => {
        api.attempts++;
        await new Promise((resolve) => setTimeout(resolve, 15));
        if (api.status !== 200) throw new AppError("Not saved", { statusCode: api.status });
        if (api.wiki && headers.get("X-Plane-Live-Base") !== createHash("sha256").update(api.binary).digest("hex")) {
          throw new AppError("Concurrent writer", { statusCode: 412 });
        }
        api.binary = Buffer.from(payload.description_binary, "base64");
        api.html = payload.description_html;
        api.title = payload.name ?? api.title;
        api.authors.push(ctx.userId);
      },
    };
  },
}));

const content = (doc: Y.Doc, field = "default") =>
  (doc.getXmlFragment(field).get(0) as Y.XmlElement).get(0) as Y.XmlText;
describe("Wiki writes are durable when the client reports synced", () => {
  let server: Hocuspocus;
  let socket: WebSocketServer;
  const providers: HocuspocusProvider[] = [];
  const connect = async (user: string, document = new Y.Doc()) => {
    const provider = new HocuspocusProvider({
      url: `ws://127.0.0.1:${(socket.address() as AddressInfo).port}/?workspaceSlug=team&documentType=project_page`,
      name: id,
      document,
      token: JSON.stringify({ id: user, cookie: user }),
    });
    providers.push(provider);
    await vi.waitFor(() => expect(provider.isSynced).toBe(true));
    return provider;
  };
  beforeEach(async () => {
    Object.assign(api, {
      binary: Buffer.alloc(0),
      html: "",
      title: "原题",
      status: 200,
      wiki: true,
      attempts: 0,
      authors: [],
    });
    server = new Hocuspocus({
      quiet: true,
      onAuthenticate,
      extensions: [new PageAccess(), new Database(), new TitleSyncExtension()],
      debounce: 10000,
    });
    socket = new WebSocketServer({ host: "127.0.0.1", port: 0 });
    socket.on("connection", (ws, request) => server.handleConnection(ws, request));
    await once(socket, "listening");
  });
  afterEach(async () => {
    for (const provider of providers.splice(0)) {
      provider.destroy();
      provider.document.destroy();
    }
    for (const client of socket.clients) client.terminate();
    await new Promise<void>((resolve) => socket.close(() => resolve()));
    await drainCollaborationServer(server, 3000);
  });
  it("batches a typing burst and persists two writers' ordered changes with their own credentials", async () => {
    const one = await connect("first");
    const two = await connect("second");
    expect(api.attempts).toBe(0);
    const text = content(one.document);
    const start = performance.now();
    for (const letter of "连续输入一段普通的中文内容") text.insert(text.length, letter);
    content(one.document, "title").insert(2, "变更");
    content(two.document).insert(0, "其他人");
    await vi.waitFor(() => expect(!one.hasUnsyncedChanges && !two.hasUnsyncedChanges).toBe(true), { timeout: 2000 });
    expect(api.html).toContain("其他人正文连续输入一段普通的中文内容");
    expect(api.title).toBe("原题变更");
    expect(api.authors).toEqual(["first", "second"]);
    expect(performance.now() - start).toBeLessThan(1500);
    await vi.waitFor(() => expect(content(one.document).toString()).toBe(content(two.document).toString()));
  });
  it("persists during sustained typing without a full write for every key", async () => {
    const writer = await connect("writer");
    const text = content(writer.document);
    const input = "abcdefghijklmno0123456789";
    const start = performance.now();
    for (const letter of input) {
      text.insert(text.length, letter);
      // oxlint-disable-next-line no-await-in-loop -- simulate ordered keystrokes at 50 updates per second
      await new Promise((resolve) => setTimeout(resolve, 20));
    }
    expect(api.attempts).toBeGreaterThan(1);
    await vi.waitFor(() => expect(writer.hasUnsyncedChanges).toBe(false), { interval: 10, timeout: 1200 });
    expect(api.html).toContain("正文" + input);
    expect(api.attempts).toBeLessThan(input.length);
    if (process.env.WIKI_TEST_TIMINGS)
      console.info({ frames: input.length, writes: api.attempts, elapsed: performance.now() - start });
  });
  it.each([400, 403, 409, 503])(
    "does not acknowledge or broadcast a blocked save (%s), and reconnect can recover local edits",
    async (status) => {
      const writer = await connect("writer");
      const observer = await connect("observer");
      api.status = status;
      content(writer.document).insert(0, "未保存");
      await vi.waitFor(() => expect(server.documents.get(id)?.getConnectionsCount()).toBe(1), { timeout: 1800 });
      expect(writer.hasUnsyncedChanges).toBe(true);
      expect(content(observer.document).toString()).toBe("正文");
      expect(api.html).toBe("");
      writer.disconnect();
      api.status = 200;
      const recovered = await connect("writer", writer.document);
      await vi.waitFor(() => expect(api.html).toContain("未保存正文"));
      await vi.waitFor(() => expect(recovered.hasUnsyncedChanges).toBe(false));
    }
  );
  it("finishes an accepted write during the last writer's disconnect", async () => {
    const writer = await connect("writer");
    content(writer.document).insert(0, "最后一笔");
    await vi.waitFor(() => expect(api.attempts).toBe(1), { interval: 2 });
    writer.disconnect();
    await vi.waitFor(() => expect(server.documents.has(id)).toBe(false));
    expect(api.html).toContain("最后一笔正文");
    expect(api.attempts).toBe(1);
  });
  it("reconciles a competing replica before confirming the next write", async () => {
    const writer = await connect("writer");
    const remote = new Y.Doc();
    Y.applyUpdate(remote, Y.encodeStateAsUpdate(writer.document));
    content(remote).insert(0, "并发");
    api.binary = Buffer.from(Y.encodeStateAsUpdate(remote));
    remote.destroy();
    content(writer.document).insert(2, "本地");
    await vi.waitFor(() => expect(api.html).toContain("并发正文本地"), { timeout: 1800 });
    expect(api.attempts).toBe(2);
    expect(content(writer.document).toString()).toBe("并发正文本地");
  });
  it("retains delayed persistence for ordinary project pages", async () => {
    api.wiki = false;
    const writer = await connect("writer");
    content(writer.document).insert(0, "项目");
    await vi.waitFor(() => expect(writer.hasUnsyncedChanges).toBe(false));
    expect(api.attempts).toBe(0);
    writer.disconnect();
    await vi.waitFor(() => expect(api.html).toContain("项目正文"));
  });
});
