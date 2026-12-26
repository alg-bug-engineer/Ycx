/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import useSWR from "swr";
import { WorkspaceService } from "@/services/workspace.service";
import { InputField } from "@makeplane/propel/components/input-field";
import { observer } from "mobx-react";
// types
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { ExpandableSearch } from "@makeplane/propel/components/expandable-search";
import { setToast } from "@plane/blocks/toast";
import type { IWorkspaceBulkInviteFormData } from "@plane/types";
import { cn } from "@plane/utils";
// components
import { NotAuthorizedView } from "@/components/auth-screens/not-authorized-view";
import { CountChip } from "@/components/common/count-chip";
import { PageHead } from "@/components/core/page-title";
import { MemberListFiltersDropdown } from "@/components/project/dropdowns/filters/member-list";
import { WorkspaceMembersList } from "@/components/workspace/settings/members-list";
import { SettingsContentWrapper } from "@/components/settings/content-wrapper";
import { SettingsHeading } from "@/components/settings/heading";
import { SendWorkspaceInvitationModal } from "@/components/workspace/members";
// hooks
import { useMember } from "@/hooks/store/use-member";
import { useWorkspace } from "@/hooks/store/use-workspace";
import { useUser, useUserPermissions } from "@/hooks/store/user";
// local imports
import type { Route } from "./+types/page";
import { MembersWorkspaceSettingsHeader } from "./header";

const WorkspaceMembersSettingsPage = observer(function WorkspaceMembersSettingsPage({ params }: Route.ComponentProps) {
  // states
  const [showEmployee, setShowEmployee] = useState(false);
  const [savingEmployee, setSavingEmployee] = useState(false);
  const [inviteModal, setInviteModal] = useState(false);
  const [searchQuery, setSearchQuery] = useState<string>("");
  // router
  const { workspaceSlug } = params;
  // store hooks
  const { data: user } = useUser();
  const { workspaceUserInfo, allowPermissions, fetchUserWorkspaceInfo } = useUserPermissions();
  // A member may have been promoted in another session while this workspace stayed open.
  useSWR(
    user?.id ? ["workspace-member-settings-role", workspaceSlug, user.id] : null,
    () => fetchUserWorkspaceInfo(workspaceSlug),
    { revalidateOnMount: true, revalidateOnFocus: true, refreshInterval: 15000 }
  );
  const {
    workspace: { workspaceMemberIds, fetchWorkspaceMembers, inviteMembersToWorkspace, filtersStore },
  } = useMember();
  const { currentWorkspace } = useWorkspace();
  const { t } = useTranslation();

  // derived values
  const canPerformWorkspaceAdminActions = allowPermissions(
    [EUserPermissions.ADMIN],
    EUserPermissionsLevel.WORKSPACE,
    workspaceSlug
  );
  const canPerformWorkspaceMemberActions = allowPermissions(
    [EUserPermissions.ADMIN, EUserPermissions.MEMBER],
    EUserPermissionsLevel.WORKSPACE,
    workspaceSlug
  );

  const handleWorkspaceInvite = async (data: IWorkspaceBulkInviteFormData) => {
    try {
      await inviteMembersToWorkspace(workspaceSlug, data);

      setInviteModal(false);

      setToast({
        type: "success",
        title: "成功！",
        message: t("workspace_settings.settings.members.invitations_sent_successfully"),
      });
    } catch (error: unknown) {
      let message = undefined;
      if (error instanceof Error) {
        const err = error as Error & { error?: string };
        message = err.error;
      }
      setToast({
        type: "error",
        title: "错误！",
        message: `${message ?? t("something_went_wrong_please_try_again")}`,
      });

      throw error;
    }
  };

  // Handler for role filter updates
  const handleRoleFilterUpdate = (role: string) => {
    const currentFilters = filtersStore.filters;
    const currentRoles = currentFilters?.roles || [];
    const updatedRoles = currentRoles.includes(role) ? currentRoles.filter((r) => r !== role) : [...currentRoles, role];

    filtersStore.updateFilters({
      roles: updatedRoles.length > 0 ? updatedRoles : undefined,
    });
  };

  // derived values
  const pageTitle = currentWorkspace?.name ? `${currentWorkspace.name} - Members` : undefined;
  const appliedRoleFilters = filtersStore.filters?.roles || [];

  // if user is not authorized to view this page
  if (workspaceUserInfo && !canPerformWorkspaceMemberActions) {
    return <NotAuthorizedView section="settings" className="h-auto" />;
  }

  return (
    <SettingsContentWrapper header={<MembersWorkspaceSettingsHeader />} hugging>
      <PageHead title={pageTitle} />
      <SendWorkspaceInvitationModal
        isOpen={inviteModal}
        onClose={() => setInviteModal(false)}
        onSubmit={handleWorkspaceInvite}
      />
      <section
        className={cn("size-full", {
          "opacity-60": !canPerformWorkspaceMemberActions,
        })}
      >
        <SettingsHeading
          className="pb-4"
          title={
            <span className="flex items-center gap-2.5">
              {t("workspace_settings.settings.members.title")}
              {workspaceMemberIds && workspaceMemberIds.length > 0 && (
                <CountChip count={workspaceMemberIds.length} className="m-auto h-5" />
              )}
            </span>
          }
          description={t("workspace_settings.settings.members.description")}
          control={
            <div className="flex flex-wrap items-center gap-3">
              <ExpandableSearch
                size="md"
                aria-label={t("common.search.label")}
                clearLabel={t("common.clear")}
                placeholder={`${t("search")}...`}
                value={searchQuery}
                onValueChange={(value) => setSearchQuery(value)}
              />
              <MemberListFiltersDropdown
                appliedFilters={appliedRoleFilters}
                handleUpdate={handleRoleFilterUpdate}
                memberType="workspace"
              />
              {canPerformWorkspaceAdminActions && (
                <Button
                  variant="secondary"
                  size="md"
                  stretch="auto"
                  label="创建员工账号"
                  onClick={() => setShowEmployee(true)}
                />
              )}
              {canPerformWorkspaceAdminActions && (
                <Button
                  variant="primary"
                  size="md"
                  stretch="auto"
                  label={t("workspace_settings.settings.members.add_member")}
                  onClick={() => setInviteModal(true)}
                />
              )}
            </div>
          }
        />
        {showEmployee && canPerformWorkspaceAdminActions && (
          <form
            noValidate
            className="mb-5 flex flex-col gap-3 rounded-lg border border-subtle p-4"
            onSubmit={async (event) => {
              event.preventDefault();
              if (savingEmployee) return;
              const fields = new FormData(event.currentTarget);
              const email = String(fields.get("email") ?? "").trim();
              const displayName = String(fields.get("display_name") ?? "").trim();
              const password = String(fields.get("password") ?? "");
              if (
                !email ||
                event.currentTarget.querySelector<HTMLInputElement>('input[name="email"]')?.validity.typeMismatch
              ) {
                setToast({ type: "error", title: "请填写有效的企业邮箱。" });
                return;
              }
              if (Array.from(password).length < 8 || Array.from(password).length > 128) {
                setToast({ type: "error", title: "初始密码长度应为 8 至 128 个字符。" });
                return;
              }
              setSavingEmployee(true);
              try {
                await new WorkspaceService().provisionEmployee(workspaceSlug, email, password, displayName);
                setShowEmployee(false);
                setToast({
                  type: "success",
                  title: "员工已加入工作区及全部未归档项目",
                  message: "请单独告知初始密码，并提醒员工登录后修改。",
                });
                void fetchWorkspaceMembers(workspaceSlug).catch(() =>
                  setToast({ type: "error", title: "成员列表刷新失败，请刷新页面。" })
                );
              } catch (error: unknown) {
                setToast({
                  type: "error",
                  title: "未创建账号",
                  message: error instanceof Error ? error.message : "创建失败",
                });
              } finally {
                setSavingEmployee(false);
              }
            }}
          >
            <p className="text-body-sm-regular text-secondary">
              新账号会以普通成员身份加入当前工作区及其所有未归档项目，包括私有项目。无需确认邀请，系统不会通过邮件发送密码。
            </p>
            <InputField
              size="lg"
              orientation="vertical"
              name="display_name"
              label="显示名称（选填）"
              placeholder="如张三，留空时使用邮箱前缀"
              maxLength={50}
              autoComplete="off"
            />
            <InputField
              size="lg"
              orientation="vertical"
              name="email"
              aria-label="企业邮箱"
              placeholder="员工企业邮箱"
              type="email"
              required
              autoComplete="off"
            />
            <InputField
              size="lg"
              orientation="vertical"
              name="password"
              aria-label="初始密码"
              placeholder="初始密码，至少 8 位"
              type="password"
              required
              minLength={8}
              maxLength={128}
              autoComplete="new-password"
            />
            <div className="flex gap-2">
              <Button
                size="md"
                stretch="auto"
                type="submit"
                variant="primary"
                label="创建并加入"
                loading={savingEmployee}
                disabled={savingEmployee}
              />
              <Button
                size="md"
                stretch="auto"
                type="button"
                variant="secondary"
                label="取消"
                disabled={savingEmployee}
                onClick={() => setShowEmployee(false)}
              />
            </div>
          </form>
        )}
        <WorkspaceMembersList searchQuery={searchQuery} isAdmin={canPerformWorkspaceAdminActions} />
      </section>
    </SettingsContentWrapper>
  );
});

export default WorkspaceMembersSettingsPage;
