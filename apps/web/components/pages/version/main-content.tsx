/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
import useSWR, { useSWRConfig } from "swr";
import { useParams } from "react-router";
import { useUser } from "@/hooks/store/user";
import { versionKey, versionPolicy } from "./cache";
import { ShowOutline } from "@makeplane/propel/icons";
// plane imports
import { Badge } from "@makeplane/propel/components/badge";
import { VersionChanges } from "../wiki-reader/version-changes";
import { Button } from "@makeplane/propel/components/button";
import { Icon } from "@makeplane/propel/components/icon";
import { EmptyStateCompact } from "@plane/blocks/empty-state";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import type { TPageVersion } from "@plane/types";
import { renderFormattedDate, renderFormattedTime } from "@plane/utils";
// helpers
import type { EPageStoreType } from "@/hooks/store";
// local imports
import type { TVersionEditorProps } from "./editor";

type Props = {
  activeVersion: string | null;
  editorComponent: React.FC<TVersionEditorProps>;
  fetchVersionDetails: (pageId: string, versionId: string) => Promise<TPageVersion | undefined>;
  handleClose: () => void;
  currentHTML: string;
  currentUpdatedAt: string;
  handleRestore: (versionId: string, expected: string) => Promise<void>;
  pageId: string;
  restoreEnabled: boolean;
  storeType: EPageStoreType;
};

export const PageVersionsMainContent = observer(function PageVersionsMainContent(props: Props) {
  const {
    activeVersion,
    editorComponent,
    fetchVersionDetails,
    handleClose,
    handleRestore,
    pageId,
    restoreEnabled,
    storeType,
  } = props;
  // states
  const [isRestoring, setIsRestoring] = useState(false);
  // translation
  const { t } = useTranslation();
  const [isRetrying, setIsRetrying] = useState(false);
  const { data: user } = useUser();
  const { workspaceSlug, projectId } = useParams();
  const { mutate } = useSWRConfig();

  const {
    data: details,
    isValidating,
    error: versionDetailsError,
    mutate: mutateVersionDetails,
  } = useSWR(
    activeVersion ? versionKey(workspaceSlug, projectId, user?.id, pageId, activeVersion) : null,
    pageId && activeVersion ? () => fetchVersionDetails(pageId, activeVersion) : null,
    versionPolicy
  );
  const versionDetails = versionDetailsError || isValidating ? undefined : details;

  const [baseline, setBaseline] = useState(() => ({ html: props.currentHTML, updatedAt: props.currentUpdatedAt }));
  const changed = baseline.updatedAt !== props.currentUpdatedAt;
  const handleRestoreVersion = async () => {
    if (!restoreEnabled || !versionDetails || !activeVersion || changed) return;
    setIsRestoring(true);
    try {
      await handleRestore(activeVersion, baseline.updatedAt);
      const listKey = versionKey(workspaceSlug, projectId, user?.id, pageId);
      if (listKey) void mutate(listKey);
      setToast({ type: "success", title: t("page_navigation_pane.tabs.version_history.restore_success") });
      handleClose();
    } catch (cause) {
      const detail = cause && typeof cause === "object" && "error" in cause ? cause.error : undefined;
      setToast({
        type: "error",
        title: typeof detail === "string" ? detail : t("page_navigation_pane.tabs.version_history.restore_failed"),
      });
    } finally {
      setIsRestoring(false);
    }
  };

  const handleRetry = async () => {
    setIsRetrying(true);
    try {
      await mutateVersionDetails();
    } finally {
      setIsRetrying(false);
    }
  };

  const VersionEditor = editorComponent;

  return (
    <div className="flex flex-grow flex-col overflow-hidden">
      <button
        type="button"
        className="self-start px-5 py-2 text-body-sm-medium text-accent-primary md:hidden"
        onClick={handleClose}
      >
        返回版本列表
      </button>
      {versionDetailsError ? (
        <EmptyStateCompact
          assetKey="unknown"
          rootClassName="grow"
          title={t("common.something_went_wrong")}
          description={t("page_navigation_pane.tabs.version_history.load_error_description")}
          actions={[
            {
              label: t("page_navigation_pane.tabs.version_history.try_again"),
              variant: "secondary",
              onClick: () => void handleRetry(),
              loading: isRetrying,
            },
          ]}
        />
      ) : (
        <>
          <div className="flex min-h-14 flex-wrap items-center justify-between gap-2 border-y border-subtle px-5 py-3">
            <div className="flex items-center gap-4">
              <h6 className="text-body-sm-medium text-primary">
                {versionDetails
                  ? `${renderFormattedDate(versionDetails.last_saved_at)} ${renderFormattedTime(versionDetails.last_saved_at)}`
                  : t("page_navigation_pane.tabs.version_history.loading_details")}
              </h6>
              <Badge
                variant="brand"
                size="sm"
                startIcon={<Icon icon={ShowOutline} />}
                label={t("page_navigation_pane.tabs.version_history.view_only")}
              />
            </div>
            {restoreEnabled && (
              <Button
                variant="primary"
                size="sm"
                stretch="auto"
                label={
                  isRestoring ? t("page_navigation_pane.tabs.version_history.restoring") : t("common.actions.restore")
                }
                onClick={() => void handleRestoreVersion()}
                disabled={!versionDetails || changed || !baseline.updatedAt}
                loading={isRestoring}
              />
            )}
          </div>
          <div className="vertical-scrollbar scrollbar-sm h-full overflow-y-scroll pt-8">
            {changed && (
              <p role="alert" className="px-5 pb-4 text-body-sm-medium text-danger-primary">
                当前文档已更新，请核对改动。
                <button
                  type="button"
                  className="ml-3 text-accent-primary"
                  onClick={() => setBaseline({ html: props.currentHTML, updatedAt: props.currentUpdatedAt })}
                >
                  重新比对
                </button>
              </p>
            )}
            {activeVersion && versionDetails && (
              <VersionChanges before={baseline.html} after={versionDetails.description_html ?? ""} />
            )}
            <VersionEditor activeVersion={activeVersion} storeType={storeType} versionDetails={versionDetails} />
          </div>
        </>
      )}
    </div>
  );
});
