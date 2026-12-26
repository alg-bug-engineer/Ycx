/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
import { Outlet, useMatch } from "react-router";
import { hasWikiNavigation, wikiName } from "@/components/pages/list/tree";
import { WikiShell } from "@/components/pages/list/wiki-shell";
import { useProject } from "@/hooks/store/use-project";
import { useUser } from "@/hooks/store/user";
import { ProjectsAppPowerKProvider } from "@/components/power-k/projects-app-provider";
// plane web components
import { ProjectAppSidebar } from "./_sidebar";
import { ExtendedProjectSidebar } from "./extended-project-sidebar";

function WorkspaceLayout() {
  const route = useMatch("/:workspaceSlug/projects/:projectId/pages/:pageId?")?.params;
  const { getProjectById } = useProject();
  const { data: user } = useUser();
  const project = route?.projectId ? getProjectById(route.projectId) : undefined;
  const main = (
    <main className="relative flex h-full w-full min-w-0 flex-col overflow-hidden bg-surface-1">
      <Outlet />
    </main>
  );
  return (
    <>
      <ProjectsAppPowerKProvider />
      <div className="relative flex h-full w-full flex-col overflow-hidden rounded-lg border border-subtle">
        <div id="full-screen-portal" className="absolute inset-0 w-full" />
        <div className="relative flex size-full overflow-hidden">
          {route?.workspaceSlug && route.projectId && hasWikiNavigation(project) ? (
            <WikiShell
              key={route.projectId + ":" + (user?.id ?? "")}
              title={wikiName(project?.logo_props)}
              workspaceSlug={route.workspaceSlug}
              projectId={route.projectId}
              pageId={route.pageId}
            >
              {main}
            </WikiShell>
          ) : (
            <>
              <ProjectAppSidebar />
              <ExtendedProjectSidebar />
              {main}
            </>
          )}
        </div>
      </div>
    </>
  );
}

export default observer(WorkspaceLayout);
