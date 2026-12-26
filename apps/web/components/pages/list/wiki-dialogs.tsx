/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { Button } from "@makeplane/propel/components/button";
import { Checkbox } from "@makeplane/propel/components/checkbox";
import {
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogHeading,
  DialogMain,
  DialogTitle,
} from "@makeplane/propel/components/dialog";
import { InputField } from "@makeplane/propel/components/input-field";
import { EPageAccess } from "@plane/constants";
import type { TPage } from "@plane/types";
import { directory } from "./tree";
import { moveAllowed, placeAt } from "./wiki-position";
import type { WikiNode, Position, Placement } from "./wiki-position";
import type { TreeTask } from "./wiki-shell-context";

type Props = {
  task: TreeTask;
  nodes: WikiNode[];
  busy: boolean;
  canCreate: boolean;
  onClose: () => void;
  create: (payload: Partial<TPage> & { before_id: string | null }) => void;
  move: (source: WikiNode, position: Position) => void;
  archive: (id: string) => void;
  rename: (id: string, name: string) => void;
};

const placements = [
  ["before", "上方"],
  ["inside", "下级"],
  ["after", "下方"],
] as const;

export function WikiTaskDialog({ task, nodes, busy, canCreate, onClose, create, move, archive, rename }: Props) {
  const [folder, setFolder] = useState(false);
  const [personal, setPersonal] = useState(
    (task.kind === "create" ? task.access : task.anchor.access) === EPageAccess.PRIVATE
  );
  const [name, setName] = useState(task.kind === "rename" ? task.anchor.name : "");
  const [query, setQuery] = useState("");
  const [target, setTarget] = useState<string>();
  const [placement, setPlacement] = useState<Placement>("inside");
  const access = personal ? EPageAccess.PRIVATE : EPageAccess.PUBLIC;
  const byId = new Map(nodes.map((node) => [node.id, node]));
  const source = task.anchor && byId.get(task.anchor.id);
  const tree = directory(nodes);
  const selected = target && byId.get(target);
  const position =
    task.kind === "move" && selected
      ? placeAt(nodes, selected, placement, task.anchor.id)
      : task.kind === "create" && source
        ? placeAt(nodes, source, task.placement ?? "inside")
        : { parent: null, before_id: null };
  const parent = position.parent && byId.get(position.parent);
  const parentName = parent ? [...tree.ancestors(parent.id), parent].map((item) => item.name).join(" / ") : "根目录";
  const title =
    task.kind === "create"
      ? folder
        ? "新建文件夹"
        : "新建文档"
      : task.kind === "rename"
        ? "重命名"
        : task.kind === "archive"
          ? "移入回收站"
          : "移动文档";
  const duplicate =
    task.kind === "create" &&
    folder &&
    nodes.some((node) => node.parent === position.parent && node.access === access && node.name === name.trim());
  const stale =
    !!task.anchor &&
    (!source ||
      source.access !== access ||
      source.parent !== task.anchor.parent ||
      source.sort_order !== task.anchor.sort_order);
  const permitted =
    canCreate && !stale && (task.kind === "archive" ? !!source?.canArchive : !source || source.editable);
  const allowed =
    permitted &&
    !duplicate &&
    (task.kind === "move"
      ? ((target === "" && placement === "inside") || !!selected) && moveAllowed(nodes, task.anchor, position)
      : task.kind === "archive" ||
        (!!name.trim() && (task.kind === "rename" || !position.parent || (!!parent && parent.editable))));
  function submit() {
    if (!allowed || busy) return;
    if (task.kind === "archive") archive(task.anchor.id);
    if (task.kind === "rename") rename(task.anchor.id, name.trim());
    if (task.kind === "move") move(task.anchor, position);
    if (task.kind === "create")
      create({
        name: name.trim(),
        access,
        ...position,
        ...(folder ? { logo_props: { in_use: "emoji", emoji: { value: "128193" } } as const } : {}),
      });
  }

  const choices =
    task.kind === "move"
      ? tree.rows.flatMap((row) => {
          const node = byId.get(row.id)!;
          if (node.access !== access || node.id === task.anchor.id) return [];
          const path = tree.ancestors(row.id);
          if (path.some((item) => item.id === task.anchor.id)) return [];
          if (placement === "inside" ? !node.editable : node.parent && !byId.get(node.parent)?.editable) return [];
          const label = [...path, node].map((item) => item.name).join(" / ");
          return label.toLowerCase().includes(query.trim().toLowerCase()) ? [{ id: node.id, label }] : [];
        })
      : [];
  if (task.kind === "move" && placement === "inside" && "根目录".includes(query.trim()))
    choices.unshift({ id: "", label: "根目录" });
  return (
    <Dialog
      open
      disablePointerDismissal
      onOpenChange={(open) => {
        if (!open && !busy) onClose();
      }}
    >
      <DialogContent size="xs">
        <DialogMain>
          <DialogHeader>
            <DialogHeading>
              <DialogTitle>{title}</DialogTitle>
              <DialogDescription>
                {task.kind === "create" ? (
                  <span className="break-all">
                    {parentName}
                    {source && task.placement === "after" ? " · 在「" + source.name + "」下方" : ""}
                  </span>
                ) : (
                  <span className="break-all">
                    「{task.anchor.name}」 · {personal ? "仅本人可见" : "团队可见"}
                  </span>
                )}
              </DialogDescription>
            </DialogHeading>
          </DialogHeader>
          <DialogBody tabIndex={0}>
            <div className="space-y-4 text-body-sm-regular text-secondary">
              {!permitted ? (
                <p role="alert">目录或权限已变化，请关闭后重试。</p>
              ) : task.kind === "archive" ? (
                <p>此文档与下级文档将移入「归档与回收站」，可随时恢复。</p>
              ) : task.kind === "move" ? (
                <>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="mr-1">移动到所选位置的</span>
                    {placements.map(([value, label]) => (
                      <Button
                        key={value}
                        variant={placement === value ? "secondary" : "ghost"}
                        size="sm"
                        stretch="auto"
                        label={label}
                        aria-pressed={value === placement}
                        onClick={() => {
                          setPlacement(value);
                          setTarget(undefined);
                        }}
                        disabled={busy}
                      />
                    ))}
                  </div>
                  <InputField
                    label="查找目标文档或文件夹"
                    size="xl"
                    orientation="vertical"
                    value={query}
                    onChange={(event) => {
                      setQuery(event.target.value);
                      setTarget(undefined);
                    }}
                    disabled={busy}
                  />
                  <div className="max-h-[34vh] space-y-0.5 overflow-y-auto">
                    {!choices.length && <p className="px-2 py-3">没有匹配的可用位置</p>}
                    {choices.map(({ id, label }) => (
                      <button
                        type="button"
                        key={id}
                        aria-pressed={target === id}
                        disabled={busy}
                        className="block w-full cursor-pointer rounded-md px-2.5 py-2 text-left break-all hover:bg-layer-1 aria-pressed:bg-accent-primary/10 aria-pressed:text-accent-primary"
                        onClick={() => setTarget(id)}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                  {target !== undefined && !allowed && <p role="status">已经位于此处或位置已改变，请另选位置。</p>}
                </>
              ) : (
                <>
                  <form
                    onSubmit={(event) => {
                      event.preventDefault();
                      submit();
                    }}
                  >
                    <InputField
                      label={folder ? "文件夹名称" : "名称"}
                      size="xl"
                      orientation="vertical"
                      value={name}
                      maxLength={255}
                      required
                      disabled={busy}
                      onChange={(event) => setName(event.target.value)}
                    />
                  </form>
                  {duplicate && <p role="alert">当前位置已有同名文件夹。</p>}
                  {task.kind === "create" && (
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <Checkbox label="设为文件夹" checked={folder} onCheckedChange={setFolder} disabled={busy} />
                      {source ? (
                        <span>{personal ? "仅本人可见" : "团队可见"} · 随上级目录</span>
                      ) : (
                        <Checkbox
                          label={personal ? "仅本人可见" : "仅本人可见（默认团队可见）"}
                          checked={personal}
                          onCheckedChange={setPersonal}
                          disabled={busy}
                        />
                      )}
                    </div>
                  )}
                </>
              )}
            </div>
          </DialogBody>
        </DialogMain>
        <DialogActions>
          <Button variant="secondary" size="md" stretch="auto" label="取消" onClick={onClose} disabled={busy} />
          <Button
            variant={task.kind === "archive" ? "danger" : "primary"}
            size="md"
            stretch="auto"
            label={
              task.kind === "create"
                ? "新建"
                : task.kind === "move"
                  ? "移动"
                  : task.kind === "rename"
                    ? "保存"
                    : "移入回收站"
            }
            disabled={!allowed || busy}
            loading={busy}
            onClick={submit}
          />
        </DialogActions>
      </DialogContent>
    </Dialog>
  );
}
