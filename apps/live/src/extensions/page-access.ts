/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { IncomingMessage, MessageType } from "@hocuspocus/server";
import type {
  Connection,
  Extension,
  beforeHandleMessagePayload,
  beforeUnloadDocumentPayload,
  connectedPayload,
  onDisconnectPayload,
} from "@hocuspocus/server";
import { messageYjsSyncStep2, messageYjsUpdate } from "y-protocols/sync";
import * as Y from "yjs";
import { authorizePage } from "@/lib/auth";
import type { HocusPocusServerContext } from "@/types";
import { CloseCode } from "@/types/admin-commands";
import { wikiCommits } from "./wiki-commits";

/** Recheck the actual socket user's access, including on a warm, shared Y.Doc. */
export class PageAccess implements Extension {
  private readonly pending = new WeakMap<Connection, Promise<void>>();

  private check(connection: Connection): Promise<void> {
    const existing = this.pending.get(connection);
    if (existing) return existing;

    const context = connection.context as HocusPocusServerContext;
    const check = authorizePage(context, connection.document.name)
      .then((access) => {
        if (access.project_id !== context.projectId || (access.read_only && !connection.readOnly)) {
          throw new Error("Page access changed. Please reopen the page.");
        }
        return undefined;
      })
      .finally(() => this.pending.delete(connection));
    this.pending.set(connection, check);
    return check;
  }

  async connected({ connection }: connectedPayload) {
    // A passive reader may never send an update. Stop their subscription as
    // well when a membership, visibility, lock or revision changes.
    const timer = setInterval(() => {
      void this.check(connection).catch(() => {
        connection.close({ code: CloseCode.POLICY_VIOLATION, reason: "Page access changed" });
      });
    }, 10_000);
    timer.unref();
    connection.onClose(() => clearInterval(timer));
  }

  async beforeUnloadDocument({ document }: beforeUnloadDocumentPayload) {
    await wikiCommits.get(document)?.settled;
  }

  async onDisconnect({ document, clientsCount }: onDisconnectPayload) {
    // Let the final in-flight edit finish before Hocuspocus checks whether
    // to flush the room or discard its document.
    if (!clientsCount) await wikiCommits.get(document)?.settled;
  }

  async beforeHandleMessage({ connection, update }: beforeHandleMessagePayload) {
    const message = new IncomingMessage(update);
    message.readVarString();
    const type = message.readVarUint();
    if (type === MessageType.BroadcastStateless) {
      throw new Error("Broadcasts are reserved for the server");
    }
    const context = connection.context as HocusPocusServerContext;
    if (context.wiki && !connection.readOnly && (type === MessageType.Sync || type === MessageType.SyncReply)) {
      const kind = message.readVarUint();
      if (kind === messageYjsSyncStep2 || kind === messageYjsUpdate) {
        const change = message.readVarUint8Array();
        if (!Y.snapshotContainsUpdate(Y.snapshot(connection.document), change)) {
          // The atomic Django PATCH checks the actual writer, project, page
          // and revision under lock. Rejecting the hook keeps edits pending.
          const commits = wikiCommits.get(connection.document);
          if (!commits) throw new Error("Wiki room is not ready");
          return commits.enqueue(connection, change);
        }
      }
    }
    if (type === MessageType.Sync || type === MessageType.SyncReply || type === MessageType.Stateless) {
      // Hocuspocus waits for this hook before applying the update. Unlike the
      // database check, it prevents stale edits from reaching other clients.
      await this.check(connection);
    }
  }
}
