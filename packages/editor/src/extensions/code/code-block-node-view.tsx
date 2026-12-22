/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { Node as ProseMirrorNode } from "@tiptap/pm/model";
import { NodeViewWrapper, NodeViewContent } from "@tiptap/react";
import ts from "highlight.js/lib/languages/typescript";
import { common, createLowlight } from "lowlight";
import { CopyOutline, TickOutline } from "@makeplane/propel/icons";
import { diagramSource } from "./diagram";
import { useEffect, useState } from "react";
// ui
import { IconButton } from "@makeplane/propel/components/icon-button";
// types
import type { TCodeBlockAttributes } from "./types";
import { ECodeBlockAttributeNames } from "./types";

// we just have ts support for now
const lowlight = createLowlight(common);
lowlight.register("ts", ts);

type Props = {
  node: ProseMirrorNode;
};

export function CodeBlockComponent({ node }: Props) {
  const [copied, setCopied] = useState(false);
  // derived values
  const attrs = node.attrs as TCodeBlockAttributes;

  const source = diagramSource(node.textContent, attrs.language);
  const [editing, setEditing] = useState(false);
  const [preview, setPreview] = useState("");
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let active = true;
    setPreview("");
    setFailed(false);
    if (!source || editing) return;
    const timer = setTimeout(async () => {
      try {
        const { default: mermaid } = await import("mermaid");
        if (!active) return;
        mermaid.initialize({ startOnLoad: false, securityLevel: "sandbox", suppressErrorRendering: true });
        const { svg } = await mermaid.render("planeDiagram" + Math.random().toString(36).slice(2), source);
        if (active) setPreview(svg);
      } catch {
        if (active) setFailed(true);
      }
    }, 250);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [source, editing]);

  const copyToClipboard = async (e: React.MouseEvent<HTMLButtonElement, MouseEvent>) => {
    try {
      await navigator.clipboard.writeText(node.textContent);
      setCopied(true);
      setTimeout(() => setCopied(false), 1000);
    } catch {
      setCopied(false);
    }
    e.preventDefault();
    e.stopPropagation();
  };

  return (
    <NodeViewWrapper key={attrs[ECodeBlockAttributeNames.ID]} className="code-block group/code relative">
      <div className="pointer-events-none absolute top-2 right-2 z-10 opacity-0 transition-opacity group-focus-within/code:pointer-events-auto group-focus-within/code:opacity-100 group-hover/code:pointer-events-auto group-hover/code:opacity-100">
        <IconButton
          aria-label={copied ? "Copied code" : "Copy code"}
          variant="secondary"
          size="lg"
          icon={copied ? <TickOutline className="text-success-primary" /> : <CopyOutline />}
          onClick={(e) => void copyToClipboard(e)}
        />
      </div>

      {source && (
        <div contentEditable={false} className="my-2 rounded-lg border border-subtle p-3">
          <button
            type="button"
            className="text-sm text-secondary hover:text-primary"
            onClick={() => setEditing(!editing)}
          >
            {editing ? "预览图表" : "编辑源码"}
          </button>
          {failed && <p role="alert">无法渲染 Mermaid，请检查下方源码。</p>}
          {preview && !editing && <div className="overflow-auto" dangerouslySetInnerHTML={{ __html: preview }} />}
        </div>
      )}
      <pre hidden={Boolean(source && preview && !editing)} className="my-2 rounded-lg bg-layer-3 p-4 text-primary">
        <NodeViewContent<"code"> as="code" className="whitespace-pre-wrap" />
      </pre>
    </NodeViewWrapper>
  );
}
