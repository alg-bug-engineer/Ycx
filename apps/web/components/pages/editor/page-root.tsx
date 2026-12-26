/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { observer } from "mobx-react";
// plane imports
import type { CollaborationState, EditorRefApi } from "@plane/editor";
import { useTranslation } from "@plane/i18n";
import type { TDocumentPayload, TPage, TPageVersion, TWebhookConnectionQueryParams } from "@plane/types";
// hooks
import { usePageFallback } from "@/hooks/use-page-fallback";
import type { PageUpdateHandler, TCustomEventHandlers } from "@/hooks/use-realtime-page-events";
import { usePagesPaneExtensions, useExtendedEditorProps } from "@/hooks/pages";
import type { EPageStoreType } from "@/hooks/store";
// store
import type { TPageInstance } from "@/store/pages/base-page";
// ui
import { API_BASE_URL } from "@plane/constants";
import { WikiFiles } from "../wiki-files";
import { WikiReader } from "../wiki-reader";
import { PendingEdits } from "../wiki-reader/edit-protection";
import type { WikiEditSession } from "../wiki-reader/edit-session";
import { usePageStore } from "@/hooks/store";
import { Banner } from "@makeplane/propel/components/banner";
// local imports
import { PageNavigationPaneRoot } from "../navigation-pane";
import { PageVersionsOverlay } from "../version";
import { PagesVersionEditor } from "../version/editor";
import { PageEditorBody } from "./editor-body";
import type { TEditorBodyConfig, TEditorBodyHandlers } from "./editor-body";
import { PageEditorToolbarRoot } from "./toolbar";

export type TPageRootHandlers = {
  create: (payload: Partial<TPage>) => Promise<Partial<TPage> | undefined>;
  fetchAllVersions: (pageId: string) => Promise<TPageVersion[] | undefined>;
  fetchDescriptionBinary: () => Promise<ArrayBuffer>;
  fetchVersionDetails: (pageId: string, versionId: string) => Promise<TPageVersion | undefined>;
  restoreVersion: (pageId: string, versionId: string, expected: string) => Promise<void>;
  updateDescription: (document: TDocumentPayload) => Promise<void>;
} & TEditorBodyHandlers;

export type TPageRootConfig = TEditorBodyConfig;

type TPageRootProps = {
  wiki?: boolean;
  session?: WikiEditSession;
  config: TPageRootConfig;
  handlers: TPageRootHandlers;
  page: TPageInstance;
  storeType: EPageStoreType;
  webhookConnectionParams: TWebhookConnectionQueryParams;
  projectId?: string;
  workspaceSlug: string;
  customRealtimeEventHandlers?: TCustomEventHandlers;
};

export const PageRoot = observer(function PageRoot(props: TPageRootProps) {
  const {
    wiki = false,
    session,
    config,
    handlers,
    page,
    projectId,
    storeType,
    webhookConnectionParams,
    workspaceSlug,
    customRealtimeEventHandlers,
  } = props;
  // states
  const [editorReady, setEditorReady] = useState(false);
  const [collaborationState, setCollaborationState] = useState<CollaborationState | null>(null);
  const [showContentTooLargeBanner, setShowContentTooLargeBanner] = useState(false);
  // translation
  const { t } = useTranslation();
  // refs
  const editorRef = useRef<EditorRefApi>(null);
  // derived values
  const {
    editor: { setEditorRef },
  } = page;
  const store = usePageStore(storeType);
  const revision = page.live_revision ?? "";
  const conflict = session?.changed(revision);
  const protectedEdits = !!session && session.pendingRevision !== null;
  const isContentEditable = page.isContentEditable && (!wiki || store.canCurrentUserCreatePage);
  const surface = useRef<HTMLDivElement>(null);
  const [editing, setEditing] = useState(
    () => wiki && !conflict && new URLSearchParams(window.location.search).get("edit") === "1"
  );
  const disconnected = collaborationState?.stage.kind === "disconnected";
  const readSession = wiki && (!editing || !isContentEditable || !!conflict);
  const readOnly = readSession || (wiki && disconnected);
  const showSnapshot =
    readSession &&
    collaborationState?.stage.kind === "disconnected" &&
    ["max-retries", "network-error"].includes(collaborationState.stage.error.type);
  const accessLost =
    wiki &&
    collaborationState?.stage.kind === "disconnected" &&
    ["forced-close", "auth-failed"].includes(collaborationState.stage.error.type);
  useEffect(() => {
    if (!isContentEditable || conflict) setEditing(false);
  }, [isContentEditable, conflict]);
  const handleCollaboration = useCallback(
    (state: CollaborationState) => {
      if (!readSession) session?.update(revision, state);
      setCollaborationState(state);
    },
    [readSession, revision, session]
  );
  // A Wiki reader must never send its snapshot back to the server on disconnect.
  // The live client replays pending edits on reconnection using the same Y.Doc.
  // page fallback
  const { isFetchingFallbackBinary } = usePageFallback({
    editorRef,
    fetchPageDescription: handlers.fetchDescriptionBinary,
    page,
    collaborationState: wiki ? null : collaborationState,
    updatePageDescription: handlers.updateDescription,
  });

  const handleEditorReady = useCallback(
    (status: boolean) => {
      setEditorReady(status);
      if (editorRef.current && !page.editor.editorRef) {
        setEditorRef(editorRef.current);
      }
    },
    [page.editor.editorRef, setEditorRef]
  );

  useEffect(() => {
    const timer = setTimeout(() => setEditorRef(editorRef.current), 0);
    return () => clearTimeout(timer);
  }, [isContentEditable, readOnly, editorReady, setEditorRef]);

  // Get extensions and navigation logic from hook
  const {
    editorExtensionHandlers,
    navigationPaneExtensions,
    handleOpenNavigationPane,
    handleCloseNavigationPane,
    isNavigationPaneOpen,
  } = usePagesPaneExtensions({
    page,
    editorRef,
  });

  // Type-safe error handler for content too large errors
  const errorHandler: PageUpdateHandler<"error"> = (params) => {
    const { data } = params;

    // Check if it's content too large error
    if (data.error_code === "content_too_large") {
      setShowContentTooLargeBanner(true);
    }

    // Call original error handler if exists
    customRealtimeEventHandlers?.error?.(params);
  };

  const mergedCustomEventHandlers: TCustomEventHandlers = {
    ...customRealtimeEventHandlers,
    error: errorHandler,
  };

  // Get extended editor extensions configuration
  const extendedEditorProps = useExtendedEditorProps({
    workspaceSlug,
    page,
    storeType,
    fetchEntity: handlers.fetchEntity,
    getRedirectionLink: handlers.getRedirectionLink,
    extensionHandlers: editorExtensionHandlers,
    projectId,
  });

  const handleRestoreVersion = useCallback(
    async (versionId: string, expected: string) => {
      if (!page.id || !expected || protectedEdits || collaborationState?.pendingChanges) throw Error("文档仍在同步");
      await handlers.restoreVersion(page.id, versionId, expected);
      setEditing(false);
    },
    [page.id, handlers, protectedEdits, collaborationState?.pendingChanges]
  );

  // reset editor ref on unmount
  useEffect(
    () => () => {
      setEditorRef(null);
    },
    [setEditorRef]
  );

  if (accessLost)
    return (
      <div role="alert" className="m-auto p-8 text-body-sm-regular">
        <p>协作会话已结束，请重新核对权限和文档版本。</p>
        {protectedEdits && <p>有修改未同步。已停止写入并隐藏内容，请保留本机站点数据，恢复权限后再打开原文档。</p>}
        <button type="button" className="mt-3 text-accent-primary" onClick={() => window.location.reload()}>
          重新加载文档
        </button>
      </div>
    );
  return (
    <div className="relative flex size-full overflow-hidden transition-all duration-300 ease-in-out">
      <div className="flex size-full flex-col overflow-hidden">
        <PageVersionsOverlay
          editorComponent={PagesVersionEditor}
          fetchVersionDetails={handlers.fetchVersionDetails}
          handleRestore={handleRestoreVersion}
          pageId={page.id ?? ""}
          currentHTML={page.description_html ?? ""}
          currentUpdatedAt={page.updated_at ? String(page.updated_at) : ""}
          restoreEnabled={
            isContentEditable && !protectedEdits && !collaborationState?.pendingChanges && (!wiki || !editing)
          }
          storeType={storeType}
        />
        {showContentTooLargeBanner && (
          <Banner placement="page" variant="warning" title={t("page_content_limit_banner.message")} />
        )}
        {session &&
          protectedEdits &&
          (readOnly || (collaborationState?.isServerSynced && !collaborationState.pendingChanges)) && (
            <PendingEdits
              session={session}
              revision={revision}
              locked={!!page.is_locked}
              archived={!!page.archived_at}
              editable={isContentEditable}
              disconnected={disconnected}
              verifying={!readOnly}
            />
          )}
        {wiki && page.id && (
          <WikiReader
            workspaceSlug={workspaceSlug}
            pageId={page.id}
            surface={surface}
            editable={isContentEditable && !conflict}
            resume={protectedEdits && !conflict}
            reading={readOnly}
            setEditing={setEditing}
            state={collaborationState}
            paneOpen={isNavigationPaneOpen}
            onPane={isNavigationPaneOpen ? handleCloseNavigationPane : handleOpenNavigationPane}
            ready={editorReady || showSnapshot}
          />
        )}
        {projectId && page.id && (
          <WikiFiles
            key={page.id}
            locked={readOnly || !isContentEditable}
            base={
              API_BASE_URL + `/api/v1/workspaces/${workspaceSlug}/projects/${projectId}/pages/${page.id}/wiki-files/`
            }
          />
        )}
        {/* positioning context for the floating navigation pane button when the toolbar is hidden */}
        <div ref={surface} className="relative flex min-h-0 w-full flex-1 flex-col overflow-hidden">
          {!readOnly && (
            <PageEditorToolbarRoot
              handleOpenNavigationPane={handleOpenNavigationPane}
              isNavigationPaneOpen={isNavigationPaneOpen}
              page={page}
            />
          )}
          <PageEditorBody
            key={JSON.stringify([page.id, page.live_revision, readSession])}
            session={session}
            wiki={wiki}
            reading={readOnly}
            readSession={readSession}
            showSnapshot={showSnapshot}
            config={config}
            customRealtimeEventHandlers={mergedCustomEventHandlers}
            editorReady={editorReady}
            editorForwardRef={editorRef}
            handleEditorReady={handleEditorReady}
            handleOpenNavigationPane={handleOpenNavigationPane}
            handlers={handlers}
            isNavigationPaneOpen={isNavigationPaneOpen}
            page={page}
            projectId={projectId}
            storeType={storeType}
            webhookConnectionParams={webhookConnectionParams}
            workspaceSlug={workspaceSlug}
            extendedEditorProps={extendedEditorProps}
            isFetchingFallbackBinary={isFetchingFallbackBinary}
            onCollaborationStateChange={handleCollaboration}
          />
        </div>
      </div>
      <PageNavigationPaneRoot
        storeType={storeType}
        handleClose={handleCloseNavigationPane}
        isNavigationPaneOpen={isNavigationPaneOpen}
        page={page}
        versionHistory={{
          fetchAllVersions: handlers.fetchAllVersions,
          fetchVersionDetails: handlers.fetchVersionDetails,
        }}
        extensions={navigationPaneExtensions}
      />
    </div>
  );
});
