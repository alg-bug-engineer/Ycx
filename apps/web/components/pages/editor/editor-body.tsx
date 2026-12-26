/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef } from "react";
import type { WikiEditSession } from "../wiki-reader/edit-session";
import { observer } from "mobx-react";
// plane imports
import { LIVE_BASE_PATH, LIVE_BASE_URL } from "@plane/constants";
import { CollaborativeDocumentEditorWithRef } from "@plane/editor";
import type {
  CollaborationState,
  EditorRefApi,
  EditorTitleRefApi,
  TAIMenuProps,
  TDisplayConfig,
  TFileHandler,
  TRealtimeConfig,
  TServerHandler,
} from "@plane/editor";
import { useTranslation } from "@plane/i18n";
import type { TSearchEntityRequestPayload, TSearchResponse, TWebhookConnectionQueryParams } from "@plane/types";
import { ERowVariant, Row } from "@plane/blocks/layout";
import { cn, generateRandomColor, hslToHex } from "@plane/utils";
// components
import { EditorMentionsRoot } from "@/components/editor/embeds/mentions";
// hooks
import { useEditorMention } from "@/hooks/editor";
import { useMember } from "@/hooks/store/use-member";
import { useWorkspace } from "@/hooks/store/use-workspace";
import { useUser } from "@/hooks/store/user";
import { usePageFilters } from "@/hooks/use-page-filters";
import { useParseEditorContent } from "@/hooks/use-parse-editor-content";
// plane web imports
import type { TCustomEventHandlers } from "@/hooks/use-realtime-page-events";
import { DocumentEditor } from "@/components/editor/document/editor";
import { useRealtimePageEvents } from "@/hooks/use-realtime-page-events";
import type { TExtendedEditorExtensionsConfig } from "@/hooks/pages";
import type { EPageStoreType } from "@/hooks/store";
import { useEditorFlagging } from "@/hooks/use-editor-flagging";
// store
import type { TPageInstance } from "@/store/pages/base-page";
// local imports
import { PageContentLoader } from "../loaders/page-content-loader";
import { PageEditorHeaderRoot } from "./header";
import { PageContentBrowser } from "./summary";
import { EditorAIMenu } from "./ai/menu";

export type TEditorBodyConfig = {
  fileHandler: TFileHandler;
};

export type TEditorBodyHandlers = {
  fetchEntity: (payload: TSearchEntityRequestPayload) => Promise<TSearchResponse>;
  getRedirectionLink: (pageId?: string) => string;
};

type Props = {
  wiki?: boolean;
  session?: WikiEditSession;
  reading?: boolean;
  readSession?: boolean;
  showSnapshot?: boolean;
  config: TEditorBodyConfig;
  editorReady: boolean;
  editorForwardRef: React.RefObject<EditorRefApi | null>;
  handleEditorReady: (status: boolean) => void;
  handleOpenNavigationPane: () => void;
  handlers: TEditorBodyHandlers;
  isNavigationPaneOpen: boolean;
  page: TPageInstance;
  webhookConnectionParams: TWebhookConnectionQueryParams;
  projectId?: string;
  workspaceSlug: string;
  storeType: EPageStoreType;
  customRealtimeEventHandlers?: TCustomEventHandlers;
  extendedEditorProps: TExtendedEditorExtensionsConfig;
  isFetchingFallbackBinary?: boolean;
  onCollaborationStateChange?: (state: CollaborationState) => void;
};

/**
 * Builds the collaboration WebSocket config from `window.location`. Web is a client-only app
 * (`ssr: false` in react-router.config.ts), so this never runs without a window, and the first
 * render already gets the config instead of switching to it after mount.
 */
function buildRealtimeConfig(webhookConnectionParams: TWebhookConnectionQueryParams): TRealtimeConfig | undefined {
  // Construct the WebSocket Collaboration URL
  try {
    const LIVE_SERVER_BASE_URL = LIVE_BASE_URL?.trim() || window.location.origin;
    const WS_LIVE_URL = new URL(LIVE_SERVER_BASE_URL);
    const isSecureEnvironment = window.location.protocol === "https:";
    WS_LIVE_URL.protocol = isSecureEnvironment ? "wss" : "ws";
    WS_LIVE_URL.pathname = `${LIVE_BASE_PATH}/collaboration`;

    // Append query parameters to the URL
    Object.entries(webhookConnectionParams)
      .filter(([_, value]) => value !== undefined && value !== null)
      .forEach(([key, value]) => {
        WS_LIVE_URL.searchParams.set(key, String(value));
      });

    // Construct realtime config
    return {
      url: WS_LIVE_URL.toString(),
    };
  } catch (error) {
    console.error("Error creating realtime config", error);
    return undefined;
  }
}

export const PageEditorBody = observer(function PageEditorBody(props: Props) {
  const {
    wiki,
    reading,
    config,
    editorForwardRef,
    handleEditorReady,
    handleOpenNavigationPane,
    handlers,
    isNavigationPaneOpen,
    page,
    storeType,
    webhookConnectionParams,
    projectId,
    workspaceSlug,
    extendedEditorProps,
    isFetchingFallbackBinary,
    onCollaborationStateChange,
  } = props;
  // refs
  const titleEditorRef = useRef<EditorTitleRefApi>(null);
  // store hooks
  const { data: currentUser } = useUser();
  const { getWorkspaceBySlug } = useWorkspace();
  const { getUserDetails } = useMember();
  // derived values
  const {
    id: pageId,
    isContentEditable,
    editor: { editorRef, updateAssetsList },
    setSyncingStatus,
  } = page;
  const workspaceId = getWorkspaceBySlug(workspaceSlug)?.id ?? "";
  // use editor mention
  const { fetchMentions } = useEditorMention({
    enableAdvancedMentions: true,
    searchEntity: handlers.fetchEntity,
  });
  // editor flaggings
  const { document: documentEditorExtensions } = useEditorFlagging({
    workspaceSlug,
    projectId,
    storeType,
  });
  // parse content
  const { getEditorMetaData } = useParseEditorContent({
    projectId,
    workspaceSlug,
  });
  // page filters
  const { fontSize, fontStyle, isFullWidth } = usePageFilters();
  // translation
  const { t } = useTranslation();
  // derived values
  const displayConfig: TDisplayConfig = useMemo(
    () => ({
      fontSize,
      fontStyle,
      wideLayout: isFullWidth,
    }),
    [fontSize, fontStyle, isFullWidth]
  );

  // Use the new hook to handle page events
  const { updatePageProperties } = useRealtimePageEvents({
    storeType,
    page,
    getUserDetails,
    handlers,
  });

  // Set syncing status when page changes and reset collaboration state
  useEffect(() => {
    setSyncingStatus("syncing");
    onCollaborationStateChange?.({
      stage: { kind: "connecting" },
      isServerSynced: false,
      isServerDisconnected: false,
    });
  }, [pageId, setSyncingStatus, onCollaborationStateChange]);

  const getAIMenu = useCallback(
    ({ isOpen, onClose }: TAIMenuProps) => (
      <EditorAIMenu
        editorRef={editorRef}
        isOpen={isOpen}
        onClose={onClose}
        workspaceId={workspaceId}
        workspaceSlug={workspaceSlug}
      />
    ),
    [editorRef, workspaceId, workspaceSlug]
  );

  const readSession = props.readSession;
  const revision = page.live_revision ?? "";
  useLayoutEffect(() => {
    if (readSession || !props.session) return;
    // Capture only when the editing room is detached, before the child refs are reset.
    // Do not serialize the document on each keystroke.
    return props.session.bind(revision, () => {
      const body = editorForwardRef.current?.getMarkDown() ?? "";
      const heading = titleEditorRef.current?.getMarkDown() ?? "";
      return [heading, body].filter(Boolean).join("\n\n");
    });
  }, [editorForwardRef, props.session, readSession, revision]);
  const serverHandler: TServerHandler = useMemo(
    () => ({
      onStateChange: (state) => {
        // The provider counts local schema initialisation even when this connection
        // cannot write. Only an editing session can have unacknowledged user edits.
        const pendingChanges = !readSession && state.pendingChanges;
        onCollaborationStateChange?.({ ...state, pendingChanges });

        // Map collaboration stage to UI syncing status
        // Stage → UI mapping: disconnected → error | synced → synced | all others → syncing
        if (state.stage.kind === "disconnected") {
          setSyncingStatus("error");
        } else if (state.stage.kind === "synced" && !pendingChanges) {
          setSyncingStatus("synced");
        } else {
          // initial, connecting, awaiting-sync, reconnecting → show as syncing
          setSyncingStatus("syncing");
        }
      },
    }),
    [setSyncingStatus, onCollaborationStateChange, readSession]
  );

  const realtimeConfig = useMemo(() => {
    const connection = buildRealtimeConfig(webhookConnectionParams);
    if (!connection || !pageId) return;
    const room = page.live_revision ? pageId + ":" + page.live_revision : pageId;
    const url = new URL(connection.url);
    if (readSession) url.searchParams.set("readOnly", "true");
    return {
      ...connection,
      url: url.toString(),
      room,
      cacheKey: readSession ? null : wiki ? room + ":" + currentUser?.id : room,
    };
  }, [webhookConnectionParams, pageId, page.live_revision, currentUser?.id, wiki, readSession]);

  const userConfig = useMemo(
    () => ({
      id: currentUser?.id ?? "",
      name: currentUser?.display_name ?? "",
      color: hslToHex(generateRandomColor(currentUser?.id ?? "")),
    }),
    [currentUser?.display_name, currentUser?.id]
  );

  const blockWidthClassName = cn(
    "mx-auto block w-full max-w-[720px] bg-transparent transition-all duration-200 ease-in-out",
    {
      "max-w-[1152px]": isFullWidth,
    }
  );

  const isPageLoading = pageId === undefined || !realtimeConfig;

  if (isPageLoading) return <PageContentLoader className={blockWidthClassName} />;

  return (
    <Row
      className="vertical-scrollbar relative scrollbar-md flex size-full flex-col overflow-x-hidden overflow-y-auto duration-200"
      variant={ERowVariant.HUGGING}
    >
      <div
        id="page-content-container"
        className={cn(
          "relative w-full flex-shrink-0",
          reading && "pt-6 max-md:[&_.table-wrapper_td]:min-w-28! max-md:[&_.table-wrapper_th]:min-w-28!"
        )}
      >
        {/* table of content */}
        {!wiki && !isNavigationPaneOpen && (
          <div className="page-summary-container pointer-events-none absolute top-[64px] right-0 z-[5] h-full">
            <div className="pointer-events-auto sticky top-[72px]">
              <div className="group/page-toc relative px-page-x">
                {/* oxlint-disable-next-line jsx_a11y/click-events-have-key-events */}
                <div
                  className="max-h-[50vh] !cursor-pointer overflow-hidden"
                  // oxlint-disable-next-line jsx_a11y/prefer-tag-over-role
                  role="button"
                  aria-label={t("page_navigation_pane.outline_floating_button")}
                  onClick={handleOpenNavigationPane}
                >
                  <PageContentBrowser className="overflow-y-auto" editorRef={editorRef} showOutline />
                </div>
                <div className="vertical-scrollbar pointer-events-none absolute top-0 right-0 scrollbar-sm max-h-[70vh] w-52 translate-x-1/2 overflow-y-scroll rounded-sm bg-surface-2 p-4 whitespace-nowrap opacity-0 transition-all duration-300 group-hover/page-toc:pointer-events-auto group-hover/page-toc:-translate-x-1/4 group-hover/page-toc:opacity-100">
                  <PageContentBrowser className="overflow-y-auto" editorRef={editorRef} />
                </div>
              </div>
            </div>
          </div>
        )}
        <div>
          <div className="page-header-container group/page-header">
            <div className={blockWidthClassName}>
              {!reading && <PageEditorHeaderRoot page={page} projectId={projectId} />}
            </div>
          </div>
          {props.showSnapshot && (
            <article data-wiki-snapshot className={blockWidthClassName}>
              <p role="status" className="mb-3 text-body-xs-medium text-secondary">
                协作连接中断，当前显示最近获取的只读快照。
              </p>
              <h1 className="mb-5 text-h3-semibold">{page.name}</h1>
              <DocumentEditor
                editable={false}
                id={pageId + "-snapshot"}
                value={page.description_html || "<p></p>"}
                displayConfig={displayConfig}
                containerClassName="p-0 pb-64 border-none"
                projectId={projectId}
                workspaceSlug={workspaceSlug}
                workspaceId={workspaceId}
              />
            </article>
          )}
          <div className={props.showSnapshot ? "hidden" : "contents"}>
            <CollaborativeDocumentEditorWithRef
              editable={!reading && isContentEditable}
              id={pageId}
              fileHandler={config.fileHandler}
              handleEditorReady={handleEditorReady}
              ref={editorForwardRef}
              titleRef={titleEditorRef}
              containerClassName="h-full p-0 pb-64"
              displayConfig={displayConfig}
              getEditorMetaData={getEditorMetaData}
              mentionHandler={{
                searchCallback: async (query) => {
                  const res = await fetchMentions(query);
                  if (!res) throw new Error("Failed in fetching mentions");
                  return res;
                },
                // oxlint-disable-next-line no-shadow
                renderComponent: (props) => <EditorMentionsRoot {...props} />,
                getMentionedEntityDetails: (id: string) => ({ display_name: getUserDetails(id)?.display_name ?? "" }),
              }}
              updatePageProperties={(...args) => {
                // Live persists collaborative titles. Remote transactions must not trigger a second PATCH.
                if (wiki && args[1] === "property_updated") return;
                updatePageProperties(...args);
              }}
              realtimeConfig={realtimeConfig}
              serverHandler={serverHandler}
              user={userConfig}
              disabledExtensions={documentEditorExtensions.disabled}
              flaggedExtensions={documentEditorExtensions.flagged}
              aiHandler={{
                menu: getAIMenu,
              }}
              onAssetChange={updateAssetsList}
              extendedEditorProps={extendedEditorProps}
              isFetchingFallbackBinary={isFetchingFallbackBinary}
            />
          </div>
        </div>
      </div>
    </Row>
  );
});
