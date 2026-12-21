/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import logoSrc from "@/app/assets/favicon/ycx.svg?url";

export function LogoSpinner() {
  return (
    <div className="flex items-center justify-center">
      <img src={logoSrc} alt="Ycx" className="h-6 w-auto object-contain motion-safe:animate-pulse sm:h-11" />
    </div>
  );
}
