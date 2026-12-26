/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it, vi } from "vitest";
import * as Y from "yjs";
import { Database } from "@/extensions/database";
import type { FetchPayloadWithContext } from "@/types";

const page = vi.hoisted(() => ({
  fetchDescriptionBinary: vi.fn().mockResolvedValue(new Uint8Array()),
  fetchDetails: vi.fn().mockResolvedValue({
    name: "巡检",
    description_html: '<ul data-type="taskList"><li data-type="taskItem" data-checked="true"><p>已验收</p></li></ul>',
  }),
  updateDescriptionBinary: vi.fn().mockResolvedValue({}),
}));
vi.mock("@/services/page/handler", () => ({ getPageService: () => page }));
vi.mock("@/redis", () => ({ redisManager: {} }));

describe("HTML-only collaboration rooms", () => {
  it("loads without writing and preserves the first editor's changes after reconnect", async () => {
    const { fetch, store } = new Database().configuration;
    const open = (readOnly: boolean) =>
      ({
        documentName: "page:revision",
        context: { documentType: "project_page", readOnly, pageId: "page", liveRevision: "revision" },
      }) as FetchPayloadWithContext;
    const first = await fetch(open(true));
    const second = await fetch(open(false));
    expect(first).toEqual(second);
    expect(page.fetchDetails).toHaveBeenCalledWith("page");
    expect(page.updateDescriptionBinary).not.toHaveBeenCalled();

    const document = new Y.Doc();
    try {
      Y.applyUpdate(document, first!);
      Y.applyUpdate(document, second!);
      const body = document.getXmlFragment("default");
      expect(body.length).toBe(1);
      expect(document.getXmlFragment("title").length).toBe(1);
      const paragraph = new Y.XmlElement("paragraph");
      paragraph.insert(0, [new Y.XmlText("首次编辑")]);
      body.push([paragraph]);
      const save = (readOnly: boolean) =>
        store({ ...open(readOnly), clientsCount: 1, state: Buffer.from(Y.encodeStateAsUpdate(document)) });
      await save(true);
      expect(page.updateDescriptionBinary).not.toHaveBeenCalled();
      await save(false);
      expect(page.updateDescriptionBinary).toHaveBeenCalledOnce();
      expect(page.updateDescriptionBinary).toHaveBeenCalledWith(
        "page",
        expect.objectContaining({
          description_html: expect.stringMatching(/data-checked="true".*已验收.*首次编辑/),
        })
      );
    } finally {
      document.destroy();
    }
  });
});
