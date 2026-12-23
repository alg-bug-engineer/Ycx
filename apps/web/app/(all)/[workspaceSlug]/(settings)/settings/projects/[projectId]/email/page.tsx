/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */
import { useState } from "react";
import { observer } from "mobx-react";
import useSWR from "swr";
import { Button } from "@makeplane/propel/components/button";
import { Switch } from "@makeplane/propel/components/switch";
import { MailOutline } from "@makeplane/propel/icons";
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { setToast } from "@plane/blocks/toast";
import { NotAuthorizedView } from "@/components/auth-screens/not-authorized-view";
import { PageHead } from "@/components/core/page-title";
import { SettingsContentWrapper } from "@/components/settings/content-wrapper";
import { SettingsHeading } from "@/components/settings/heading";
import { SettingsPageHeader } from "@/components/settings/page-header";
import { useProject } from "@/hooks/store/use-project";
import { useUserPermissions } from "@/hooks/store/user";
import { ProjectService } from "@/services/project/project.service";
import type { Route } from "./+types/page";

type MailConfig = { enabled: boolean; subject: string; body: string; inherited: boolean };
const service = new ProjectService();

function MailEditor({ url, name }: { url: string; name: string }) {
  const { data, error, mutate } = useSWR<MailConfig>(url, async (key: string) => (await service.get(key)).data);
  const [draft, setDraft] = useState<MailConfig | null>(null);
  const [saving, setSaving] = useState(false);
  if (error) return <p role="alert">无法加载邮件设置，请检查项目管理权限后刷新。</p>;
  if (!data) return <p>正在加载邮件设置…</p>;
  const form = draft ?? data;
  const input =
    "w-full rounded-md border border-subtle bg-surface-1 px-3 py-2 text-body-sm-regular text-primary focus:border-accent-strong";
  async function save(reset: boolean) {
    setSaving(true);
    try {
      const response = reset
        ? await service.delete(url)
        : await service.put(url, { enabled: form.enabled, subject: form.subject.trim(), body: form.body.trim() });
      await mutate(response.data, { revalidate: false });
      setDraft(null);
      setToast({ type: "success", title: reset ? "已恢复系统默认设置" : "项目邮件设置已保存" });
    } catch {
      setToast({ type: "error", title: "保存失败，请检查权限和模板内容" });
    } finally {
      setSaving(false);
    }
  }
  const values: Record<string, string> = {
    负责人: "张三",
    项目: name,
    编号: "YCX-123",
    标题: "核对项目进度",
    截止日期: "周五",
    链接: "卡片链接",
  };
  const preview = (text: string) =>
    text.replace(/\{([^{}]+)\}/g, (raw, key: string) => (Object.hasOwn(values, key) ? values[key] : raw));
  return (
    <div className="space-y-6">
      <SettingsHeading
        title="卡片负责人通知"
        description={<>仅在「{name}」创建卡片或变更负责人时通知新增负责人。取消分配不发邮件。</>}
        control={
          <Switch
            size="sm"
            aria-label="启用负责人邮件通知"
            checked={form.enabled}
            disabled={saving}
            onCheckedChange={(enabled) => setDraft({ ...form, enabled })}
          />
        }
      />
      <p className="text-body-sm-regular text-secondary">
        {data.inherited ? "当前沿用系统默认设置。保存后仅对本项目生效。" : "当前使用本项目的独立设置。"}
        发件邮箱由系统管理员统一维护。
      </p>
      <fieldset disabled={saving} className="space-y-4">
        <label className="block space-y-2">
          <span>邮件主题</span>
          <input
            value={form.subject}
            maxLength={200}
            className={input}
            onChange={(e) => setDraft({ ...form, subject: e.target.value })}
          />
        </label>
        <label className="block space-y-2">
          <span>邮件正文</span>
          <textarea
            rows={8}
            value={form.body}
            maxLength={5000}
            className={input}
            onChange={(e) => setDraft({ ...form, body: e.target.value })}
          />
        </label>
        <p className="text-body-sm-regular text-secondary">
          {"可用变量：{负责人}、{项目}、{编号}、{标题}、{截止日期}、{链接}"}
        </p>
        <details className="rounded-lg border border-subtle p-4 text-body-sm-regular">
          <summary className="cursor-pointer">预览邮件（示例数据）</summary>
          <p className="mt-4 font-medium wrap-anywhere">{preview(form.subject)}</p>
          <p className="mt-2 wrap-anywhere whitespace-pre-wrap">{preview(form.body)}</p>
        </details>
      </fieldset>
      <div className="flex flex-wrap gap-3">
        <Button
          stretch="auto"
          variant="primary"
          size="md"
          label="保存设置"
          disabled={!draft || !form.subject.trim() || !form.body.trim() || saving}
          loading={saving}
          onClick={() => void save(false)}
        />
        {!data.inherited && (
          <Button
            stretch="auto"
            variant="secondary"
            size="md"
            label="恢复系统默认"
            disabled={saving}
            onClick={() => {
              if (window.confirm("恢复后将移除本项目的自定义模板和开关设置，继续吗？")) void save(true);
            }}
          />
        )}
      </div>
    </div>
  );
}

function ProjectEmailPage({ params }: Route.ComponentProps) {
  const { workspaceSlug, projectId } = params;
  const { allowPermissions } = useUserPermissions();
  const { getProjectById } = useProject();
  const project = getProjectById(projectId);
  if (!allowPermissions([EUserPermissions.ADMIN], EUserPermissionsLevel.PROJECT, workspaceSlug, projectId))
    return <NotAuthorizedView section="settings" isProjectView className="h-auto" />;
  const url = `/api/workspaces/${workspaceSlug}/projects/${projectId}/assignment-email/`;
  return (
    <SettingsContentWrapper
      header={
        <SettingsPageHeader
          leftItem={
            <div className="flex items-center gap-2">
              <MailOutline className="size-4" />
              邮件通知
            </div>
          }
        />
      }
    >
      <PageHead title={`${project?.name ?? "项目"} - 邮件通知`} />
      <MailEditor key={url} url={url} name={project?.name ?? "当前项目"} />
    </SettingsContentWrapper>
  );
}
export default observer(ProjectEmailPage);
