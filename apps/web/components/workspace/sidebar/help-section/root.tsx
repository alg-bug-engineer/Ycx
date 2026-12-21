/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
import { HelpOutline } from "@makeplane/propel/icons";
import { useTranslation } from "@plane/i18n";
// ui
import { Tooltip } from "@makeplane/propel/components/tooltip";
import { IconButton } from "@makeplane/propel/elements/icon-button";
// hooks
import { usePowerK } from "@/hooks/store/use-power-k";

export const HelpMenuRoot = observer(function HelpMenuRoot() {
  // store hooks
  const { t } = useTranslation();
  const { toggleShortcutsListModal } = usePowerK();

  return (
    <Tooltip label={t("keyboard_shortcuts")} side="bottom">
      <IconButton
        variant="ghost"
        size="md"
        aria-label={t("keyboard_shortcuts")}
        onClick={() => toggleShortcutsListModal(true)}
      >
        <HelpOutline className="size-4.5" />
      </IconButton>
    </Tooltip>
  );
});
