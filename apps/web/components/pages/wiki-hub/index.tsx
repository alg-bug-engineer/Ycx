/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useRef } from "react";
import { Link, useSearchParams } from "react-router";
import { observer } from "mobx-react";
import useSWR, { SWRConfig } from "swr";
import { ArrowNarrowRightOutline } from "@makeplane/propel/icons";
import { WikiAsk, wikiApi } from "@/components/pages/wiki-app";
import { wikiRequest } from "../wiki-app/api";
import { WikiReviews } from "../wiki-reviews";
import { useUser } from "@/hooks/store/user";
import type { WikiHome } from "./hub";
import { WikiApplications } from "./applications";
import { WikiDocuments } from "./documents";

type Props = {
  title: string;
  workspaceSlug: string;
  projectId: string;
};

// Dispose of personal reading history and assignment titles on account or workspace changes.
const homeCache = { provider: () => new Map() };
export const WikiHub = observer(function WikiHub(props: Props) {
  const { data: user } = useUser();
  if (!user?.id) return null;
  return (
    <SWRConfig key={[props.workspaceSlug, props.projectId, user.id].join(":")} value={homeCache}>
      <HomeContent {...props} userId={user.id} />
    </SWRConfig>
  );
});

function HomeContent({ title, workspaceSlug, projectId, userId }: Props & { userId: string }) {
  const base = `/${workspaceSlug}/projects/${projectId}/pages`;
  const home = useSWR(["wiki-home", workspaceSlug, projectId, userId], () =>
    wikiRequest<WikiHome>(workspaceSlug, "home/")
  );
  const apps = useSWR(["wiki-apps", workspaceSlug, userId], () => wikiApi.list(workspaceSlug));
  const [params] = useSearchParams();
  const app = params.get("app");
  const lastApp = useRef(app);
  const { mutate: refreshHome } = home;
  useEffect(() => {
    if (lastApp.current && !app) void refreshHome();
    lastApp.current = app;
  }, [app, refreshHome]);
  return (
    <div className="@container mx-auto w-full max-w-5xl px-5 py-8 text-primary md:px-10 md:py-12">
      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <h1 className="mr-auto flex min-w-0 items-center gap-3 text-h3-semibold">
          <svg
            aria-hidden="true"
            viewBox="0 0 36 32"
            className="size-8 shrink-0 text-accent-primary"
            fill="currentColor"
          >
            <rect x="1" y="5" width="7" height="24" rx="1.5" />
            <rect x="10" y="2" width="6" height="27" rx="1.5" fillOpacity=".55" />
            <path d="M18 8 25 5 34 26 27 29Z" stroke="currentColor" strokeLinejoin="round" strokeWidth="1.5" />
            <path d="M3 10h3m-3 3h3M26 22l4-1.7" stroke="white" strokeWidth="1.6" />
          </svg>
          <span className="truncate" title={title}>
            {title}
          </span>
        </h1>
        <WikiReviews workspaceSlug={workspaceSlug} projectId={projectId} onPublished={() => void refreshHome()} />
        <Link
          className="flex shrink-0 items-center gap-1 rounded px-1.5 py-1 text-body-sm-medium text-secondary hover:bg-layer-1 hover:text-primary"
          to={base + "?type=public"}
        >
          全部文档 <ArrowNarrowRightOutline className="size-4" />
        </Link>
      </div>
      <WikiAsk workspaceSlug={workspaceSlug} />
      <div className="mt-8 grid gap-8 @3xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)] @3xl:gap-10">
        <WikiDocuments workspaceSlug={workspaceSlug} projectId={projectId} home={home} apps={apps} />
        <WikiApplications
          workspaceSlug={workspaceSlug}
          base={base}
          source={apps}
          onPublish={() => void refreshHome()}
        />
      </div>
    </div>
  );
}
