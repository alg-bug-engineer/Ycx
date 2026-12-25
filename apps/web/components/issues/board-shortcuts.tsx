/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */
import { observer } from "mobx-react";
import type { IWorkItemFilterInstance } from "@plane/shared-state";
import { LOGICAL_OPERATOR } from "@plane/types";
import { getOperatorForPayload } from "@plane/utils";
import { Button } from "@makeplane/propel/elements/button";
import { AddFilterButton } from "@/components/rich-filters/add-filters/button";
import { boardShortcuts } from "@/helpers/board-shortcuts";

export const BoardShortcuts = observer(function BoardShortcuts({ filter }: { filter: IWorkItemFilterInstance }) {
  const conditions = filter.allConditionsForDisplay;
  const options = boardShortcuts(
    filter.configManager.allAvailableConfigs.map((c) => c.id),
    conditions.map((c) => c.property)
  );
  return (
    <div
      role="group"
      aria-label="个人筛选"
      className="flex shrink-0 flex-wrap items-center gap-2 border-b border-subtle px-4 py-2"
    >
      <span className="text-body-xs-medium text-tertiary">筛选仅对自己生效</span>
      {options.map(([property, label]) => (
        <Button
          key={property}
          stretch="auto"
          size="sm"
          variant="secondary"
          onClick={() => {
            const config = filter.configManager.getConfigByProperty(property);
            if (!config?.firstOperator) return;
            const { operator, isNegation } = getOperatorForPayload(config.firstOperator);
            filter.toggleVisibility(true);
            filter.addCondition(LOGICAL_OPERATOR.AND, { property, operator, value: undefined }, isNegation);
          }}
        >
          {label}
        </Button>
      ))}
      <AddFilterButton
        filter={filter}
        buttonConfig={{ label: "更多筛选" }}
        onFilterSelect={() => filter.toggleVisibility(true)}
      />
      {conditions.length > 0 && !filter.isVisible && (
        <Button stretch="auto" size="sm" variant="secondary" onClick={() => filter.toggleVisibility(true)}>
          已选 {conditions.length} 项
        </Button>
      )}
    </div>
  );
});
