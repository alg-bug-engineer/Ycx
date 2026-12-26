/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { observer } from "mobx-react";
import type { SWRResponse } from "swr";
import { Button } from "@makeplane/propel/components/button";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { AddOutline, CodeOutline, LinkOutline, LockedOutline, UploadOutline } from "@makeplane/propel/icons";
import { setToast } from "@plane/blocks/toast";
import { copyTextToClipboard } from "@plane/utils";
import { WikiViewer } from "@/components/pages/wiki-app";
import type { WikiApp } from "@/components/pages/wiki-app";
import { EPageStoreType, usePageStore } from "@/hooks/store";
import { appParams, calendarDate } from "./hub";
import { ImportApp } from "./import-app";

type Props = { workspaceSlug: string; base: string; source: SWRResponse<WikiApp[]>; onPublish: () => void };

export const WikiApplications = observer(function WikiApplications({ workspaceSlug, base, source, onPublish }: Props) {
  const { canCurrentUserCreatePage } = usePageStore(EPageStoreType.PROJECT);
  const [params, setParams] = useSearchParams();
  const appId = params.get("app");
  const [editing, setEditing] = useState<{ current?: WikiApp }>();
  const { data: apps, error, isLoading, mutate } = source;
  const closeViewer = useCallback(() => {
    setParams(appParams(params), { replace: true, preventScrollReset: true });
  }, [params, setParams]);

  async function copyLink(app: WikiApp) {
    try {
      const link = new URL(base, window.location.origin);
      link.searchParams.set("app", app.id);
      await copyTextToClipboard(link.href);
      setToast({ type: "success", title: app.is_private ? "链接已复制，仅本人可访问" : "应用链接已复制" });
    } catch {
      setToast({ type: "error", title: "复制失败，请打开应用后复制地址栏链接。" });
    }
  }

  return (
    <section aria-label="知识应用" className="min-w-0">
      <div className="flex min-h-10 items-center justify-between gap-3 border-b border-subtle pb-2">
        <h2 className="text-body-sm-semibold">知识应用</h2>
        {canCurrentUserCreatePage && !error && (
          <Button
            variant="secondary"
            size="sm"
            stretch="auto"
            label="导入应用"
            icon={<Icon icon={AddOutline} />}
            onClick={() => setEditing({})}
          />
        )}
      </div>
      {error ? (
        <div className="flex items-center gap-2 py-5 text-body-sm-regular text-secondary">
          <span role="alert">{error instanceof Error ? error.message : "应用加载失败"}</span>
          <Button label="重试" variant="secondary" size="sm" stretch="auto" onClick={() => void mutate()} />
        </div>
      ) : isLoading ? (
        <p role="status" className="py-5 text-body-sm-regular text-secondary">
          正在加载应用…
        </p>
      ) : !apps?.length ? (
        <div className="mt-4 flex items-start gap-3 rounded-xl bg-layer-1 p-4 text-body-sm-regular text-secondary">
          <CodeOutline className="mt-0.5 size-5 shrink-0 text-accent-primary" />
          <p>
            {canCurrentUserCreatePage
              ? "导入 HTML 文件或 ZIP 网页包，直接在知识库中使用交互式文档。"
              : "暂无可查看的应用。"}
          </p>
        </div>
      ) : (
        <ul className="mt-3">
          {apps.map((app) => (
            <li key={app.id} className="-mx-2 flex items-center gap-1 rounded-lg px-2 hover:bg-layer-1">
              <Link
                className="flex min-w-0 flex-1 items-center gap-3 rounded py-2.5"
                to={{ search: appParams(params, app.id).toString() }}
                preventScrollReset
              >
                <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-accent-primary/10 text-accent-primary">
                  <CodeOutline className="size-5" />
                </span>
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5">
                    <span className="truncate text-body-sm-medium" title={app.title}>
                      {app.title}
                    </span>
                    {app.is_private && (
                      <LockedOutline aria-label="仅本人可见" className="size-3.5 shrink-0 text-tertiary" />
                    )}
                  </div>
                  <p className="mt-0.5 truncate text-caption-md-regular text-tertiary">
                    {app.term_count} 个词条 · {calendarDate(app.updated_at)}更新
                  </p>
                </div>
              </Link>
              <IconButton
                aria-label="复制应用链接"
                variant="ghost"
                size="md"
                icon={<Icon icon={LinkOutline} />}
                onClick={() => void copyLink(app)}
              />
              {app.can_edit && (
                <IconButton
                  aria-label="更新应用"
                  variant="ghost"
                  size="md"
                  icon={<Icon icon={UploadOutline} />}
                  onClick={() => setEditing({ current: app })}
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {appId ? (
        <WikiViewer
          key={appId}
          workspaceSlug={workspaceSlug}
          appId={appId}
          termId={params.get("term") || undefined}
          onClose={closeViewer}
        />
      ) : editing ? (
        <ImportApp
          workspaceSlug={workspaceSlug}
          current={editing.current}
          onClose={() => setEditing(undefined)}
          onPublish={(app) => {
            void mutate((current) => [app, ...(current ?? []).filter((item) => item.id !== app.id)]);
            onPublish();
            setToast({ type: "success", title: editing.current ? "应用已更新" : "应用已发布" });
            setEditing(undefined);
          }}
        />
      ) : null}
    </section>
  );
});
