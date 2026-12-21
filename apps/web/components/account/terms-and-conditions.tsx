/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { EAuthModes } from "@plane/constants";

interface TermsAndConditionsProps {
  authType?: EAuthModes;
}

export function TermsAndConditions(_props: TermsAndConditionsProps) {
  return <span className="text-body-xs-medium text-secondary">Ycx · 团队内部使用</span>;
}
