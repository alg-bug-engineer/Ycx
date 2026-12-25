/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */
import { observer } from "mobx-react";
import useSWR from "swr";
import { ProjectService } from "@/services/project/project.service";
import { useMember } from "@/hooks/store/use-member";
import { cardStyle, identityHue } from "@/helpers/card-style";
import type { CardAppearance } from "@/helpers/card-style";

const api = new ProjectService();
export function useCardAppearance(url: string | null) {
  return useSWR<Record<string, CardAppearance>>(
    url ? url + "?appearance=1" : null,
    async (key: string) => (await api.get(key)).data,
    { dedupingInterval: 30000, shouldRetryOnError: false }
  ).data;
}
export function cardEdge(accent: string) {
  return {
    backgroundImage: `linear-gradient(to right, ${accent} 3px, transparent 3px), linear-gradient(115deg, color-mix(in srgb, ${accent} 6%, transparent), transparent 65%)`,
  };
}
function chip(color: string) {
  return {
    backgroundColor: `color-mix(in srgb, ${color} 12%, transparent)`,
    color: `color-mix(in srgb, ${color} 40%, currentColor)`,
  };
}
export const CardMarkers = observer(function CardMarkers({
  style,
  owners,
  creator,
}: {
  style: ReturnType<typeof cardStyle>;
  creator?: string;
  owners?: string[];
}) {
  const { getUserDetails } = useMember();
  const creatorName = creator && (getUserDetails(creator)?.display_name || "成员 " + creator.slice(0, 4));
  const people = (owners ?? []).map((id) => ({
    id,
    name: getUserDetails(id)?.display_name || "成员 " + id.slice(0, 4),
  }));
  return (
    <span className="flex min-w-0 flex-wrap items-center gap-1 text-body-xs-medium">
      <span className="max-w-36 truncate rounded px-1.5 py-0.5" title={style.label} style={chip(style.accent)}>
        {style.label}
      </span>
      {owners && !owners.length && <span className="text-tertiary">未分配</span>}
      {people.slice(0, 2).map(({ id, name }) => {
        const color = "hsl(" + identityHue(id) + " 60% 46%)";
        return (
          <span
            key={id}
            title={name}
            style={chip(color)}
            className="inline-flex max-w-28 items-center gap-1 rounded-full px-1.5 py-0.5"
          >
            <span className="size-1.5 shrink-0 rounded-full" style={{ backgroundColor: color }} />
            <span className="truncate">{name}</span>
          </span>
        );
      })}
      {people.length > 2 && (
        <span
          title={people
            .slice(2)
            .map((p) => p.name)
            .join("、")}
        >
          +{people.length - 2}
        </span>
      )}
      {creatorName && (
        <span title={"创建人 · " + creatorName} className="max-w-32 truncate text-tertiary">
          创建人 · {creatorName}
        </span>
      )}
    </span>
  );
});
