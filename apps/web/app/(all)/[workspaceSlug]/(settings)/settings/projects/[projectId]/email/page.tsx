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
import { Tab, Tabs, TabsList, TabsPanel } from "@makeplane/propel/components/tabs";
import { MailOutline } from "@makeplane/propel/icons";
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { setToast } from "@plane/blocks/toast";
import { NotAuthorizedView } from "@/components/auth-screens/not-authorized-view";
import { PageHead } from "@/components/core/page-title";
import { SettingsContentWrapper } from "@/components/settings/content-wrapper";
import { SettingsHeading } from "@/components/settings/heading";
import { SettingsPageHeader } from "@/components/settings/page-header";
import { DailyReports } from "@/components/settings/project/daily-reports";
import { useProject } from "@/hooks/store/use-project";
import { useUserPermissions } from "@/hooks/store/user";
import { ProjectService } from "@/services/project/project.service";
import type { Route } from "./+types/page";

type MailConfig = { enabled: boolean; subject: string; body: string; inherited: boolean };
const service = new ProjectService();

type MailRow = {
  id: string;
  card: string;
  title: string;
  recipient: string;
  email: string;
  created_at: string;
  sent_at: string | null;
  status: "sent" | "pending" | "unsent";
};
const dateTime = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});
function MailHistory({ url }: { url: string }) {
  const [page, setPage] = useState(1);
  const { data, error, isValidating, mutate } = useSWR<{ results: MailRow[]; more: boolean }>(
    url + "?history=" + page,
    async (key: string) => (await service.get(key)).data,
    { refreshInterval: 30000 }
  );
  return (
    <section className="space-y-3 border-t border-subtle pt-5">
      <div className="flex items-center justify-between">
        <h2 className="text-h5-semibold text-primary">邮件发送历史</h2>
        <button type="button" className="text-accent-primary" disabled={isValidating} onClick={() => void mutate()}>
          {isValidating ? "刷新中…" : "刷新"}
        </button>
      </div>
      <p className="text-body-xs-regular text-secondary">
        仅显示本项目已生成的负责人通知。已发送表示邮件服务器已接收，无法确认是否进入收件箱。时间为北京时间。
      </p>
      {error ? (
        <p role="alert">历史记录加载失败，请刷新重试。</p>
      ) : !data ? (
        <p>正在加载…</p>
      ) : !data.results.length ? (
        <p>暂无发送记录</p>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-subtle">
          <table className="w-full text-left text-body-xs-regular">
            <thead className="bg-layer-2 text-secondary">
              <tr>
                {["卡片", "收件人", "触发时间 / 发送时间", "状态"].map((t) => (
                  <th key={t} className="p-3 whitespace-nowrap">
                    {t}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.results.map((row) => (
                <tr key={row.id} className="border-t border-subtle">
                  <td className="p-3">
                    <strong>{row.card}</strong>
                    <div className="max-w-52 truncate text-secondary" title={row.title}>
                      {row.title}
                    </div>
                  </td>
                  <td className="p-3">
                    {row.recipient}
                    <div className="text-secondary">{row.email}</div>
                  </td>
                  <td className="p-3 whitespace-nowrap">
                    {dateTime.format(new Date(row.created_at))}
                    <div className="text-secondary">{row.sent_at ? dateTime.format(new Date(row.sent_at)) : "—"}</div>
                  </td>
                  <td className="p-3 whitespace-nowrap">
                    {row.status === "sent" ? (
                      <span className="text-green-600">已发送</span>
                    ) : row.status === "pending" ? (
                      "处理中"
                    ) : (
                      <span className="text-danger-primary">未发送</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(page > 1 || data?.more) && (
        <div className="flex justify-end gap-4">
          <button disabled={page === 1} onClick={() => setPage(page - 1)}>
            上一页
          </button>
          第 {page} 页
          <button disabled={!data?.more} onClick={() => setPage(page + 1)}>
            下一页
          </button>
        </div>
      )}
    </section>
  );
}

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
      <MailHistory url={url} />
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
  const url = `/api/workspaces/${workspaceSlug}/projects/${projectId}/`;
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
      <Tabs key={url} variant="underline" defaultValue="notifications">
        <TabsList aria-label="邮件通知设置">
          <Tab value="notifications" label="负责人通知" />
          <Tab value="reports" label="开发日报" />
        </TabsList>
        <TabsPanel value="notifications" keepMounted>
          <div className="pt-6">
            <MailEditor url={url + "assignment-email/"} name={project?.name ?? "当前项目"} />
          </div>
        </TabsPanel>
        <TabsPanel value="reports" keepMounted>
          <DailyReports url={url + "daily-reports/"} />
        </TabsPanel>
      </Tabs>
    </SettingsContentWrapper>
  );
}
export default observer(ProjectEmailPage);
