/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// assets
import { PlaneLogo } from "@plane/blocks/icons";

type TPoweredBy = {
  disabled?: boolean;
};

export function PoweredBy(props: TPoweredBy) {
  // props
  const { disabled = false } = props;

  if (disabled) return null;

  return (
    <div className="fixed right-5 bottom-2.5 flex items-center gap-1">
      <PlaneLogo className="h-3 w-auto text-primary" />
      <span>Ycx</span>
    </div>
  );
}
