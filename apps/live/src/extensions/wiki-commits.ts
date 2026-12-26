/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { createHash } from "node:crypto";
import type { Connection, Document } from "@hocuspocus/server";
import * as Y from "yjs";
import { getAllDocumentFormatsFromDocumentEditorBinaryData } from "@plane/editor/server";
import { AppError } from "@/lib/errors";
import { REDIS_TRANSACTION_ORIGIN } from "@/lib/yjs/redis-origin";
import type { getPageService } from "@/services/page/handler";
import type { HocusPocusServerContext } from "@/types";
import { CloseCode, ForceCloseReason } from "@/types/admin-commands";

type Batch = { connection: Connection; updates: Uint8Array[]; committed: Promise<void> };

/**
 * Hocuspocus normally confirms an update before its debounced database save.
 * A Wiki restore, review or permission change could then discard an edit the
 * writer already saw as synced. Commit a candidate in isolation first. The
 * server still owns all acknowledgements, broadcasts and connection handling.
 */
export class WikiCommits {
  private collecting?: Batch;
  private readonly failed = new WeakSet<Connection>();
  settled: Promise<void> = Promise.resolve();

  constructor(
    private base: Uint8Array,
    private readonly serviceFor: typeof getPageService
  ) {}

  enqueue(connection: Connection, update: Uint8Array): Promise<void> {
    // Preserve arrival order and the actual writer's credentials. The window
    // starts with the first edit, so continuous typing cannot delay a flush.
    if (this.collecting?.connection === connection) {
      this.collecting.updates.push(update);
      return this.collecting.committed;
    }
    const updates = [update];
    const ready = new Promise<void>((resolve) => setTimeout(resolve, 60));
    const committed = this.settled.then(async () => {
      await ready;
      if (this.collecting?.updates === updates) this.collecting = undefined;
      if (this.failed.has(connection)) throw new Error("Editor must reconnect");
      return this.save(connection, updates);
    });
    this.collecting = { connection, updates, committed };
    this.settled = committed.catch((error: unknown) => {
      this.failed.add(connection);
      const status = new AppError(error).statusCode;
      if (status && [400, 401, 403, 404, 409, 413].includes(status)) {
        connection.sendStateless(
          JSON.stringify({
            type: "force_close",
            code: status === 413 ? CloseCode.DOCUMENT_TOO_LARGE : CloseCode.FORCE_CLOSE,
            reason: status === 413 ? ForceCloseReason.DOCUMENT_TOO_LARGE : ForceCloseReason.CRITICAL_ERROR,
            message: "本地修改未保存，请检查文档状态与编辑权限。",
          })
        );
      }
    });
    return committed;
  }

  private async save(connection: Connection, updates: Uint8Array[]) {
    const context = connection.context as HocusPocusServerContext;
    const service = this.serviceFor(context.documentType, context);
    const id = context.pageId;
    if (!id) throw new Error("Missing authorized page ID");
    const update = Y.mergeUpdates(updates);
    let base = this.base;
    for (let attempt = 0; ; attempt++) {
      const candidate = new Y.Doc();
      try {
        // The in-memory room can have just received a Redis update, or the
        // previous commit can still be waiting for the socket hook to resume.
        Y.applyUpdate(candidate, Y.encodeStateAsUpdate(connection.document));
        if (base.length) Y.applyUpdate(candidate, base);
        const title = candidate.getXmlFragment("title");
        const previous = title.toJSON();
        Y.applyUpdate(candidate, update);
        if (!Y.snapshotContainsUpdate(Y.snapshot(candidate), update)) throw new Error("Missing Yjs dependencies");
        const binary = Y.encodeStateAsUpdate(candidate);
        const changedTitle = previous !== title.toJSON();
        const formats = getAllDocumentFormatsFromDocumentEditorBinaryData(binary, changedTitle);
        service.setHeader("X-Plane-Live-Base", createHash("sha256").update(base).digest("hex"));
        // oxlint-disable-next-line no-await-in-loop -- retry only a rejected version after reading its successor
        await service.updateDescriptionBinary(id, {
          description_binary: formats.contentBinaryEncoded,
          description_html: formats.contentHTML,
          description_json: formats.contentJSON,
          ...(changedTitle ? { name: formats.titleHTML } : {}),
        });
        if (base !== this.base && base.length) Y.applyUpdate(connection.document, base, REDIS_TRANSACTION_ORIGIN);
        this.base = binary;
        return;
      } catch (error) {
        // Only a compare-and-set miss is mergeable. Never replay across a
        // revision change, locked page or revoked permission.
        if (new AppError(error).statusCode !== 412 || attempt >= 2) throw error;
        // oxlint-disable-next-line no-await-in-loop -- a retry requires the latest committed Yjs state
        base = await service.fetchDescriptionBinary(id);
      } finally {
        candidate.destroy();
      }
    }
  }
}

export const wikiCommits = new WeakMap<Document, WikiCommits>();
