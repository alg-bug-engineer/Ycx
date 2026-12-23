/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { initPromise } from "./instance";
import { FALLBACK_LANGUAGE } from "../constants/language";
import type { TLanguage } from "../types";

export async function setLanguage(_lng: TLanguage): Promise<void> {
  await initPromise;
  if (typeof document !== "undefined") document.documentElement.lang = FALLBACK_LANGUAGE;
}
