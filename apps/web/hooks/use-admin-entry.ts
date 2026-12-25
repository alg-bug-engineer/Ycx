/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import useSWR from "swr";
import { GOD_MODE_URL } from "@plane/constants";
import { useUser } from "@/hooks/store/user";
import { adminEntry } from "@/helpers/admin-entry";
import userService from "@/services/user.service";

export function useAdminEntry() {
  const { data: user } = useUser();
  const { data, error } = useSWR(
    user?.id ? ["instance-admin", user.id] : null,
    () => userService.currentUserInstanceAdminStatus(),
    { shouldRetryOnError: false, keepPreviousData: false }
  );
  return user?.id && !error ? adminEntry(data?.is_instance_admin, GOD_MODE_URL) : null;
}
