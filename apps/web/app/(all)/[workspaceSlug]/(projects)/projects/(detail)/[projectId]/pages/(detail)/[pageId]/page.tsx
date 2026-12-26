/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback, useEffect, useMemo, useRef } from "react";
import { observer } from "mobx-react";
import Link from "next/link";
import useSWR from "swr";
// plane types
import { Button } from "@makeplane/propel/elements/button";
import type { TSearchEntityRequestPayload, TWebhookConnectionQueryParams } from "@plane/types";
import { EFileAssetType } from "@plane/types";
// plane ui
// plane utils
// components
import { LogoSpinner } from "@/components/common/logo-spinner";
import { PageHead } from "@/components/core/page-title";
import { IssuePeekOverview } from "@/components/issues/peek-overview";
import type { TPageRootConfig, TPageRootHandlers } from "@/components/pages/editor/page-root";
import { PageRoot } from "@/components/pages/editor/page-root";
import { WikiNavigationGuard } from "@/components/pages/wiki-reader/edit-protection";
import { createSession, sessionKey } from "@/components/pages/wiki-reader/edit-session";
// hooks
import { useEditorConfig } from "@/hooks/editor";
import { useEditorAsset } from "@/hooks/store/use-editor-asset";
import { useUser } from "@/hooks/store/user";
import { useWorkspace } from "@/hooks/store/use-workspace";
import { useAppRouter } from "@/hooks/use-app-router";
// plane web hooks
import { EPageStoreType, usePage, usePageStore } from "@/hooks/store";
// plane web services
import { WorkspaceService } from "@/services/workspace.service";
// services
import { ProjectPageService, ProjectPageVersionService } from "@/services/page";
import { hasWikiNavigation } from "@/components/pages/list/tree";
import { useProject } from "@/hooks/store/use-project";
import type { Route } from "./+types/page";
const workspaceService = new WorkspaceService();
const projectPageService = new ProjectPageService();
const projectPageVersionService = new ProjectPageVersionService();

const storeType = EPageStoreType.PROJECT;

function PageDetailsPage({ params }: Route.ComponentProps) {
  // router
  const router = useAppRouter();
  const { workspaceSlug, projectId, pageId } = params;
  // store hooks
  const { getProjectById } = useProject();
  const project = getProjectById(projectId);
  const wiki = hasWikiNavigation(project);
  const { data: user } = useUser();
  const session = useMemo(
    () => (wiki && user?.id ? createSession(sessionKey(workspaceSlug, projectId, pageId, user.id)) : undefined),
    [wiki, user?.id, workspaceSlug, projectId, pageId]
  );
  const guard = session && <WikiNavigationGuard session={session} />;
  const visited = useRef("");
  const { createPage, fetchPageDetails } = usePageStore(storeType);
  const page = usePage({
    pageId,
    storeType,
  });
  const { getWorkspaceBySlug } = useWorkspace();
  const { uploadEditorAsset, duplicateEditorAsset } = useEditorAsset();
  // derived values
  const workspaceId = workspaceSlug ? (getWorkspaceBySlug(workspaceSlug)?.id ?? "") : "";
  const { canCurrentUserAccessPage, id, name, updateDescription } = page ?? {};
  // entity search handler
  const fetchEntityCallback = useCallback(
    async (payload: TSearchEntityRequestPayload) =>
      await workspaceService.searchEntity(workspaceSlug, {
        ...payload,
        project_id: projectId,
      }),
    [projectId, workspaceSlug]
  );
  // editor config
  const { getEditorFileHandlers } = useEditorConfig();
  // fetch page details
  const { data: details, error: pageDetailsError } = useSWR(
    wiki ? (user?.id ? ["wiki-document", workspaceSlug, projectId, pageId, user.id] : null) : `PAGE_DETAILS_${pageId}`,
    async () => {
      const result = await fetchPageDetails(workspaceSlug, projectId, pageId, {
        trackVisit: visited.current !== pageId,
      });
      visited.current = pageId;
      return result;
    },
    {
      refreshInterval: wiki ? 15000 : 0,
      revalidateIfStale: true,
      revalidateOnFocus: true,
      revalidateOnReconnect: true,
    }
  );
  // page root handlers
  const pageRootHandlers: TPageRootHandlers = useMemo(
    () => ({
      create: createPage,
      fetchAllVersions: async (targetId) =>
        await projectPageVersionService.fetchAllVersions(workspaceSlug, projectId, targetId),
      fetchDescriptionBinary: async () => {
        if (!id) return;
        return await projectPageService.fetchDescriptionBinary(workspaceSlug, projectId, id);
      },
      fetchEntity: fetchEntityCallback,
      fetchVersionDetails: async (targetId, versionId) =>
        await projectPageVersionService.fetchVersionById(workspaceSlug, projectId, targetId, versionId),
      restoreVersion: async (target, versionId, expected) => {
        try {
          await projectPageVersionService.restoreVersion(workspaceSlug, projectId, target, versionId, expected);
        } catch (cause) {
          await fetchPageDetails(workspaceSlug, projectId, target, { trackVisit: false }).catch(() => undefined);
          throw cause;
        }
        await fetchPageDetails(workspaceSlug, projectId, target, { trackVisit: false });
      },
      getRedirectionLink: (targetId) => {
        if (targetId) {
          return `/${workspaceSlug}/projects/${projectId}/pages/${targetId}`;
        } else {
          return `/${workspaceSlug}/projects/${projectId}/pages`;
        }
      },
      updateDescription: updateDescription ?? (async () => {}),
    }),
    [createPage, fetchPageDetails, fetchEntityCallback, id, updateDescription, workspaceSlug, projectId]
  );
  // page root config
  const pageRootConfig: TPageRootConfig = useMemo(
    () => ({
      fileHandler: getEditorFileHandlers({
        projectId,
        uploadFile: async (blockId, file) => {
          const { asset_id } = await uploadEditorAsset({
            blockId,
            data: {
              entity_identifier: id ?? "",
              entity_type: EFileAssetType.PAGE_DESCRIPTION,
            },
            file,
            projectId,
            workspaceSlug,
          });
          return asset_id;
        },
        duplicateFile: async (assetId: string) => {
          const { asset_id } = await duplicateEditorAsset({
            assetId,
            entityId: id,
            entityType: EFileAssetType.PAGE_DESCRIPTION,
            projectId,
            workspaceSlug,
          });
          return asset_id;
        },
        workspaceId,
        workspaceSlug,
      }),
    }),
    [getEditorFileHandlers, projectId, workspaceId, workspaceSlug, uploadEditorAsset, id, duplicateEditorAsset]
  );

  const webhookConnectionParams: TWebhookConnectionQueryParams = useMemo(
    () => ({
      documentType: "project_page",
      projectId,
      workspaceSlug,
    }),
    [projectId, workspaceSlug]
  );

  useEffect(() => {
    if (page?.deleted_at && page?.id) {
      router.push(pageRootHandlers.getRedirectionLink());
    }
  }, [page?.deleted_at, page?.id, router, pageRootHandlers]);

  if ((!page || !id || !project || !details) && !pageDetailsError)
    return (
      <div className="grid size-full place-items-center">
        <LogoSpinner />
      </div>
    );

  // Preserve the in-memory editing session on a transport failure only.
  // Once the server has denied access, never fall back to a cached document.
  const transient = wiki && details && (!pageDetailsError?.status || pageDetailsError.status >= 500);
  if ((pageDetailsError && !transient) || !canCurrentUserAccessPage)
    return (
      <>
        {guard}
        <div className="flex h-full w-full flex-col items-center justify-center">
          <h3 className="text-center text-body-md-semibold">找不到文档</h3>
          <p className="mt-3 text-center text-body-xs-regular text-secondary">该文档不存在或你没有查看权限。</p>
          {session && session.pendingRevision !== null && (
            <p role="alert" className="mt-3 max-w-md px-4 text-center text-body-sm-medium text-secondary">
              此账号有未同步的修改。已停止写入并隐藏内容，请保留浏览器站点数据，恢复权限后再打开原文档。
            </p>
          )}
          <Button
            variant="secondary"
            size="sm"
            stretch="auto"
            render={<Link href={`/${workspaceSlug}/projects/${projectId}/pages`} className="mt-5" />}
          >
            查看其他文档
          </Button>
        </div>
      </>
    );

  if (!page) return null;

  return (
    <>
      {guard}
      <PageHead title={name} />
      <div className="flex h-full flex-col justify-between">
        <div className="relative flex h-full w-full flex-shrink-0 flex-col overflow-hidden">
          <PageRoot
            key={JSON.stringify([pageId, page.live_revision, wiki ? user?.id : null])}
            session={session}
            wiki={wiki}
            config={pageRootConfig}
            handlers={pageRootHandlers}
            storeType={storeType}
            page={page}
            webhookConnectionParams={webhookConnectionParams}
            workspaceSlug={workspaceSlug}
            projectId={projectId}
          />
          <IssuePeekOverview />
        </div>
      </div>
    </>
  );
}

export default observer(PageDetailsPage);
