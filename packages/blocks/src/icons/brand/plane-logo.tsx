/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import * as React from "react";

export type PlaneLogoProps = React.ComponentPropsWithoutRef<"svg">;

export function PlaneLogo({ width = "52", height = "52", className }: PlaneLogoProps) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 64 64"
      width={width}
      height={height}
      className={className}
      role="img"
      aria-label="Ycx"
    >
      <rect width="64" height="64" rx="15" fill="#2339B8" />
      <path d="M12 15H25L37 32V51H26V35Z" fill="#FFF" />
      <path d="M41 15H54L39 35V32L34 25Z" fill="#52EBD2" />
    </svg>
  );
}
