/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { runInAction } from "mobx";
import { Button } from "@makeplane/propel/components/button";
import {
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogHeader,
  DialogHeading,
  DialogMain,
  DialogTitle,
} from "@makeplane/propel/components/dialog";
import { InputField } from "@makeplane/propel/components/input-field";
import { WorkspaceService } from "@/services/workspace.service";
import { observer } from "mobx-react";
import Link from "next/link";
import { Controller, useForm } from "react-hook-form";
// plane imports
import { ROLE, EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import { DeactivatedUserOutline, DeleteOutline, EditOutline, MoreHorizontalOutline } from "@makeplane/propel/icons";
import { Avatar } from "@makeplane/propel/components/avatar";
import { Badge } from "@makeplane/propel/components/badge";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "@makeplane/propel/components/menu";
import { setToast } from "@plane/blocks/toast";
import type { IUser, IWorkspaceMember } from "@plane/types";
// plane ui
import { Select } from "@plane/blocks/select";
// helpers
import { getFileURL } from "@plane/utils";
// hooks
import { useMember } from "@/hooks/store/use-member";
import { useUser, useUserPermissions } from "@/hooks/store/user";

export interface RowData {
  member: IWorkspaceMember;
  role: EUserPermissions;
  is_active: boolean;
}

type NameProps = {
  rowData: RowData;
  workspaceSlug: string;
  isAdmin: boolean;
  currentUser: IUser | undefined;
  setRemoveMemberModal: (rowData: RowData) => void;
};

type TRoleOption = { key: EUserPermissions; label: string };

const ROLE_OPTIONS: TRoleOption[] = Object.entries(ROLE).map(([key, label]) => ({
  key: Number(key) as EUserPermissions,
  label,
}));

type AccountTypeProps = {
  rowData: RowData;
  workspaceSlug: string;
};

export function NameColumn(props: NameProps) {
  const { rowData, workspaceSlug, isAdmin, currentUser, setRemoveMemberModal } = props;
  // plane hooks
  const { t } = useTranslation();
  // derived values
  const { avatar_url, display_name, email, first_name, id, last_name } = rowData.member;
  const isSuspended = rowData.is_active === false;

  return (
    <div className="group relative">
      <div className="flex w-72 items-center justify-between gap-x-4 gap-y-2">
        <div className="flex min-w-0 flex-1 items-center gap-x-2 gap-y-2 overflow-hidden">
          {isSuspended ? (
            <span className="flex shrink-0 rounded-full bg-layer-1">
              <DeactivatedUserOutline className="size-6 text-placeholder" />
            </span>
          ) : (
            <Link href={`/${workspaceSlug}/profile/${id}`} className="flex shrink-0">
              <Avatar size="sm" src={getFileURL(avatar_url ?? "")} alt={display_name || email} />
            </Link>
          )}
          <span className="truncate">
            {first_name} {last_name}
          </span>
        </div>

        {!isSuspended && (isAdmin || id === currentUser?.id) && (
          <div className="opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100 has-[[data-popup-open]]:opacity-100">
            <Menu>
              <MenuTrigger
                render={
                  <IconButton
                    variant="ghost"
                    size="sm"
                    aria-label={t("aria_labels.common.more_actions")}
                    icon={<Icon icon={MoreHorizontalOutline} />}
                  />
                }
              />
              <MenuContent side="bottom" align="end">
                <MenuItem
                  icon={<Icon icon={DeleteOutline} />}
                  label={id === currentUser?.id ? t("leave") : t("remove")}
                  onClick={() => setRemoveMemberModal(rowData)}
                />
              </MenuContent>
            </Menu>
          </div>
        )}
      </div>
    </div>
  );
}

export const AccountTypeColumn = observer(function AccountTypeColumn(props: AccountTypeProps) {
  const { rowData, workspaceSlug } = props;
  // form info
  const { control } = useForm();
  // store hooks
  const { allowPermissions } = useUserPermissions();

  const {
    workspace: { updateMember },
  } = useMember();
  const { data: currentUser } = useUser();

  // derived values
  const isCurrentUser = currentUser?.id === rowData.member.id;
  const isAdminRole = allowPermissions([EUserPermissions.ADMIN], EUserPermissionsLevel.WORKSPACE);
  const isRoleNonEditable = isCurrentUser || !isAdminRole;
  const isSuspended = rowData.is_active === false;

  return (
    <>
      {isSuspended ? (
        <div className="flex w-32">
          <Badge variant="neutral" size="sm" label="已停用" />
        </div>
      ) : isRoleNonEditable ? (
        <div className="flex w-32">
          <span>{ROLE[rowData.role]}</span>
        </div>
      ) : (
        <Controller
          name="role"
          control={control}
          rules={{ required: "Role is required." }}
          render={() => (
            <div className="w-32">
              <Select<TRoleOption>
                value={ROLE_OPTIONS.find((role) => role.key === rowData.role) ?? null}
                onChange={(val) => {
                  if (!workspaceSlug) return;
                  updateMember(workspaceSlug.toString(), rowData.member.id, {
                    role: Number(val) as EUserPermissions,
                  }).catch((err: unknown) => {
                    const error = err as { error?: string | string[] };
                    const errorString = Array.isArray(error?.error) ? error.error[0] : error?.error;

                    setToast({
                      type: "error",
                      title: "错误！",
                      message: errorString ?? "An error occurred while updating member role. Please try again.",
                    });
                  });
                }}
                getValues={() => ROLE_OPTIONS}
                getOptionValue={(role) => String(role.key)}
                getOptionLabel={(role) => role.label}
                showSearch={false}
                pinSelected={false}
              >
                <Select.Trigger<TRoleOption> variant="select-ghost-md">
                  <span className="min-w-0 flex-1 truncate text-left">{ROLE[rowData.role]}</span>
                </Select.Trigger>
              </Select>
            </div>
          )}
        />
      )}
    </>
  );
});

export const DisplayNameColumn = observer(function DisplayNameColumn({
  rowData,
  workspaceSlug,
  editable,
}: {
  rowData: RowData;
  workspaceSlug: string;
  editable: boolean;
}) {
  const { member } = rowData;
  const { memberMap } = useMember();
  const { data: currentUser } = useUser();
  const name = memberMap[member.id]?.display_name ?? member.display_name ?? "";
  const [draft, setDraft] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  async function save() {
    if (saving || !draft?.trim() || draft.trim() === name) return;
    setSaving(true);
    setError("");
    try {
      const updated = await new WorkspaceService().renameEmployee(workspaceSlug, member.id, draft.trim());
      runInAction(() => {
        const user = memberMap[member.id];
        if (user) user.display_name = updated;
        if (currentUser?.id === member.id) currentUser.display_name = updated;
      });
      setDraft(null);
      setToast({ type: "success", title: "显示名称已更新" });
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请重试。");
    } finally {
      setSaving(false);
    }
  }
  return (
    <div className="flex w-40 items-center gap-1">
      <span className="truncate" title={name}>
        {name}
      </span>
      {editable && (
        <>
          <IconButton
            variant="ghost"
            size="sm"
            aria-label={`修改 ${name} 的显示名称`}
            icon={<Icon icon={EditOutline} />}
            onClick={() => {
              setError("");
              setDraft(name);
            }}
          />
          <Dialog
            open={draft !== null}
            onOpenChange={(open) => {
              if (!open && !saving) setDraft(null);
            }}
          >
            <DialogContent size="md">
              <DialogMain>
                <DialogHeader>
                  <DialogHeading>
                    <DialogTitle>修改显示名称</DialogTitle>
                  </DialogHeading>
                </DialogHeader>
                <DialogBody>
                  <div className="space-y-3">
                    <p className="text-body-sm-regular text-secondary">
                      {member.email} · 此名称将用于卡片负责人和成员搜索，不会更改登录邮箱。
                    </p>
                    <InputField
                      label="显示名称"
                      size="lg"
                      orientation="vertical"
                      value={draft ?? ""}
                      onChange={(event) => setDraft(event.target.value)}
                      maxLength={50}
                      onKeyDown={(event) => {
                        if (event.key === "Enter" && !event.nativeEvent.isComposing) {
                          event.preventDefault();
                          void save();
                        }
                      }}
                    />
                    {error && (
                      <p role="alert" className="text-danger-primary">
                        {error}
                      </p>
                    )}
                  </div>
                </DialogBody>
              </DialogMain>
              <DialogActions>
                <Button
                  size="md"
                  stretch="auto"
                  variant="secondary"
                  label="取消"
                  disabled={saving}
                  onClick={() => setDraft(null)}
                />
                <Button
                  size="md"
                  stretch="auto"
                  variant="primary"
                  label="保存"
                  loading={saving}
                  disabled={saving || !draft?.trim() || draft.trim() === name}
                  onClick={() => void save()}
                />
              </DialogActions>
            </DialogContent>
          </Dialog>
        </>
      )}
    </div>
  );
});
