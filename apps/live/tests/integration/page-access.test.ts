/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { once } from "node:events";
import type { AddressInfo } from "node:net";
import { HocuspocusProvider } from "@hocuspocus/provider";
import { Hocuspocus } from "@hocuspocus/server";
import { WebSocketServer } from "ws";
import * as Y from "yjs";
import { describe, expect, it, vi } from "vitest";
import { PageAccess } from "@/extensions/page-access";
import { onAuthenticate } from "@/lib/auth";
import { drainCollaborationServer } from "@/lib/drain-server";

const PAGE_ID = "11111111-1111-4111-8111-111111111111";
const { access } = vi.hoisted(() => ({ access: vi.fn() }));
vi.mock("@/services/user.service", () => ({
  UserService: class {
    currentUser = (cookie: string) => Promise.resolve({ id: cookie, display_name: cookie });
    getPageAccess = access;
  },
}));

describe("live page access", () => {
  it.each(["viewer", "reader-mode"])(
    "delivers edits to %s, rejects their writes and syncs an editor after reconnect",
    async (reader) => {
      access.mockImplementation((cookie: string) =>
        Promise.resolve({ project_id: "project", read_only: cookie === "viewer" })
      );
      const server = new Hocuspocus({ quiet: true, onAuthenticate, extensions: [new PageAccess()], debounce: 20 });
      const socket = new WebSocketServer({ host: "127.0.0.1", port: 0 });
      socket.on("connection", (ws, request) => server.handleConnection(ws, request));
      await once(socket, "listening");
      const url = `ws://127.0.0.1:${(socket.address() as AddressInfo).port}/?workspaceSlug=team&documentType=project_page`;
      const providers: HocuspocusProvider[] = [];
      const connect = (id: string) => {
        const provider = new HocuspocusProvider({
          url: id === "reader-mode" ? url + "&readOnly=true" : url,
          name: PAGE_ID,
          document: new Y.Doc(),
          token: JSON.stringify({ id, cookie: id }),
        });
        providers.push(provider);
        return provider;
      };
      try {
        const viewer = connect(reader);
        const writer = connect("writer");
        await vi.waitFor(() => expect(viewer.isSynced && writer.isSynced).toBe(true));
        const visible = viewer.document.getMap("body");
        const editable = writer.document.getMap("body");
        editable.set("one", "first edit");
        await vi.waitFor(() => expect(visible.get("one")).toBe("first edit"));
        visible.set("forbidden", "viewer cannot save");
        await vi.waitFor(() => expect(viewer.hasUnsyncedChanges).toBe(true));
        writer.disconnect();
        await vi.waitFor(() => expect(server.documents.get(PAGE_ID)?.getConnectionsCount()).toBe(1));
        editable.set("two", "offline edit");
        await writer.connect();
        await vi.waitFor(() => expect(visible.get("two")).toBe("offline edit"));
        expect(editable.has("forbidden")).toBe(false);
        expect(server.documents.get(PAGE_ID)?.getMap("body").has("forbidden")).toBe(false);

        // A restore creates a new room. A still-connected editor must not
        // broadcast a stale update, even before the next heartbeat.
        access.mockResolvedValue({ project_id: "project", read_only: false, live_revision: "restored" });
        editable.set("stale", "late edit");
        await vi.waitFor(() => expect(server.documents.get(PAGE_ID)?.getConnectionsCount()).toBe(1));
        expect(visible.has("stale")).toBe(false);
        expect(server.documents.get(PAGE_ID)?.getMap("body").has("stale")).toBe(false);
      } finally {
        for (const provider of providers) {
          provider.destroy();
          provider.document.destroy();
        }
        for (const client of socket.clients) client.terminate();
        await new Promise<void>((resolve) => socket.close(() => resolve()));
        await drainCollaborationServer(server, 3000);
      }
    }
  );
});
