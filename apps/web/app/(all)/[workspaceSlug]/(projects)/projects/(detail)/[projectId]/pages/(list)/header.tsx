/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
import { useParams, useRouter, useSearchParams } from "next/navigation";
// constants
import { EPageAccess } from "@plane/constants";
// plane types
import { Button } from "@makeplane/propel/components/button";
import { PagesOutline } from "@makeplane/propel/icons";
import { setToast } from "@plane/blocks/toast";
import type { TPage } from "@plane/types";
// plane ui
import { Breadcrumbs } from "@plane/blocks/breadcrumb";
import { Header } from "@plane/blocks/layout";
// helpers
import { EUserProjectRoles } from "@plane/types";
// hooks
import { wikiName } from "@/components/pages/list/tree";
import { useWikiShell } from "@/components/pages/list/wiki-shell-context";
import { useProject } from "@/hooks/store/use-project";
// plane web imports
import { CommonProjectBreadcrumbs } from "@/components/breadcrumbs/common";
import { useProjectCrumbProps } from "@/components/breadcrumbs/use-project-crumb-props";
import { EPageStoreType, usePageStore } from "@/hooks/store";

export const PagesListHeader = observer(function PagesListHeader() {
  // states
  const [isCreatingPage, setIsCreatingPage] = useState(false);
  // router
  const router = useRouter();
  const { workspaceSlug, projectId } = useParams();
  const projectCrumb = useProjectCrumbProps(workspaceSlug?.toString(), projectId?.toString());
  const searchParams = useSearchParams();
  const pageType = searchParams.get("type");
  // store hooks
  const { currentProjectDetails, loader, updateProject } = useProject();
  const name = wikiName(currentProjectDetails?.logo_props);
  const wiki = useWikiShell();
  const [draft, setDraft] = useState<string | null>(null);
  const canRename = currentProjectDetails?.member_role === EUserProjectRoles.ADMIN;
  async function save() {
    const title = draft?.trim();
    if (!currentProjectDetails || !workspaceSlug || !title || title.length > 60) return;
    setDraft(null);
    if (title === name) return;
    const logo_props = { ...currentProjectDetails.logo_props, wiki_title: title };
    try {
      await updateProject(String(workspaceSlug), currentProjectDetails.id, { logo_props });
    } catch {
      setToast({ type: "error", title: "知识库名称保存失败，请检查项目管理权限" });
    }
  }
  const { canCurrentUserCreatePage, createPage } = usePageStore(EPageStoreType.PROJECT);
  // handle page create
  const handleCreatePage = async () => {
    if (wiki) {
      wiki.create(pageType === "private");
      return;
    }
    setIsCreatingPage(true);

    const payload: Partial<TPage> = {
      access: pageType === "private" ? EPageAccess.PRIVATE : EPageAccess.PUBLIC,
    };

    await createPage(payload)
      // oxlint-disable-next-line promise/always-return
      .then((res) => {
        const pageId = `/${workspaceSlug}/projects/${currentProjectDetails?.id}/pages/${res?.id}`;
        router.push(pageId);
      })
      .catch((err) => {
        setToast({
          type: "error",
          title: "错误！",
          message: err?.data?.error || "Page could not be created. Please try again.",
        });
      })
      .finally(() => setIsCreatingPage(false));
  };

  return (
    <Header>
      <Header.LeftItem>
        <Breadcrumbs isLoading={loader === "init-loader"}>
          {!wiki && (
            <CommonProjectBreadcrumbs
              workspaceSlug={workspaceSlug?.toString()}
              projectId={projectId?.toString()}
              {...projectCrumb}
            />
          )}
          <Breadcrumbs.Item
            component={
              <div className="flex items-center gap-2">
                <PagesOutline className="size-4 text-tertiary" />
                {draft === null ? (
                  <button
                    type="button"
                    className="max-w-64 truncate font-medium"
                    title={canRename ? "修改知识库名称" : name}
                    disabled={!canRename}
                    onClick={() => setDraft(name)}
                  >
                    {name}
                    {canRename && <span className="ml-2 text-tertiary">✎</span>}
                  </button>
                ) : (
                  <form
                    className="flex gap-2"
                    onSubmit={(e) => {
                      e.preventDefault();
                      void save();
                    }}
                  >
                    <input
                      ref={(element) => {
                        if (element && document.activeElement !== element) element.focus();
                      }}
                      className="rounded border border-strong px-2"
                      aria-label="知识库名称"
                      maxLength={60}
                      value={draft}
                      onChange={(e) => setDraft(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Escape") setDraft(null);
                      }}
                    />
                    <button type="submit" disabled={!draft.trim()}>
                      保存
                    </button>
                    <button type="button" onClick={() => setDraft(null)}>
                      取消
                    </button>
                  </form>
                )}
              </div>
            }
            isLast
          />
        </Breadcrumbs>
      </Header.LeftItem>
      {(wiki ? wiki.canCreate : canCurrentUserCreatePage) && (
        <Header.RightItem>
          <Button
            variant="primary"
            size="md"
            stretch="auto"
            label={isCreatingPage ? "添加中" : "新建文档"}
            onClick={handleCreatePage}
            loading={isCreatingPage}
          />
        </Header.RightItem>
      )}
    </Header>
  );
});
