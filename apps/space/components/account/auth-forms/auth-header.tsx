/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// helpers
import { EAuthModes } from "@/types/auth";

type TAuthHeader = {
  authMode: EAuthModes;
};

type TAuthHeaderContent = {
  header: string;
  subHeader: string;
};

type TAuthHeaderDetails = {
  [mode in EAuthModes]: TAuthHeaderContent;
};

const Titles: TAuthHeaderDetails = {
  [EAuthModes.SIGN_IN]: {
    header: "登录后即可投票或评论",
    subHeader: "为你希望优先开发的功能投票。",
  },
  [EAuthModes.SIGN_UP]: {
    header: "查看工作项并参与讨论",
    subHeader: "登录后即可在 Ycx 中处理工作项和协作页面。",
  },
};

export function AuthHeader(props: TAuthHeader) {
  const { authMode } = props;

  const getHeaderSubHeader = (mode: EAuthModes | null): TAuthHeaderContent => {
    if (mode) {
      return Titles[mode];
    }

    return {
      header: "评论工作项或添加表情回应",
      subHeader: "欢迎对功能提出建议。",
    };
  };

  const { header, subHeader } = getHeaderSubHeader(authMode);

  return (
    <>
      <div className="flex flex-col gap-1">
        <span className="text-h4-semibold text-primary">{header}</span>
        <span className="text-h4-semibold text-placeholder">{subHeader}</span>
      </div>
    </>
  );
}
