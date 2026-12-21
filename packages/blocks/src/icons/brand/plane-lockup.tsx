/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import * as React from "react";
import { PlaneLogo } from "./plane-logo";

export type PlaneLockupProps = React.ComponentPropsWithoutRef<"svg">;

export function PlaneLockup({ width = "170", height = "53", className, color = "currentColor" }: PlaneLockupProps) {
  return (
    <svg width={width} height={height} viewBox="0 0 170 53" className={className} role="img" aria-label="Ycx">
      <PlaneLogo width={53} height={53} />
      <text x="64" y="41" fontFamily="Inter, sans-serif" fontSize="48" fontWeight="750" letterSpacing="-2" fill={color}>
        Ycx
      </text>
    </svg>
  );
}
