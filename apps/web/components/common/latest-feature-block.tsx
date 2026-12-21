/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useTheme } from "next-themes";
// images
import latestFeatures from "@/app/assets/onboarding/onboarding-pages.webp?url";

export function LatestFeatureBlock() {
  const { resolvedTheme } = useTheme();

  return (
    <>
      <div
        className={`mx-auto mt-8 overflow-hidden rounded-md border border-subtle object-cover sm:h-52 sm:w-96 ${
          resolvedTheme === "dark" ? "bg-surface-1" : "bg-layer-2"
        }`}
      >
        <div className="h-[90%]">
          <img
            src={latestFeatures}
            alt="Ycx Work items"
            className={`-mt-2 ml-10 h-full rounded-md ${resolvedTheme === "dark" ? "bg-surface-1" : "bg-layer-2"}`}
          />
        </div>
      </div>
    </>
  );
}
