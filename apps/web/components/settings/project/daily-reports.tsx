/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import useSWR from "swr";
import { Button } from "@makeplane/propel/components/button";
import { Switch } from "@makeplane/propel/components/switch";
import { setToast } from "@plane/blocks/toast";
import { SettingsHeading } from "@/components/settings/heading";
import { ProjectService } from "@/services/project/project.service";
import { eligibleRecipients, type ReportMember, type ReportSettings } from "@/helpers/daily-reports";

type ReportData = {
  settings: ReportSettings;
  members: ReportMember[];
  ai_ready: boolean;
  mail_ready: boolean;
};

const deliveryLabels = {
  sent: "已发送",
  pending: "处理中",
  failed: "发送失败",
  skipped: "已跳过",
  fallback: "已发送明细，未生成 AI 总结",
};
type ReportDelivery = {
  id: string;
  day: string;
  kind: "summary" | "personal";
  name: string;
  email: string;
  status: keyof typeof deliveryLabels;
  sent_at: string | null;
};

const service = new ProjectService();
const fetcher = async (key: string) => (await service.get(key)).data;
const inputClass = "rounded-md border border-subtle bg-surface-1 px-3 py-2 text-body-sm-regular text-primary";
const clock = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

function ReportHistory({ url }: { url: string }) {
  const [page, setPage] = useState(1);
  const { data, error, mutate, isValidating } = useSWR<{ results: ReportDelivery[]; more: boolean }>(
    url + "?history=" + page,
    fetcher,
    { refreshInterval: 30000 }
  );
  return (
    <section className="space-y-3 border-t border-subtle pt-5">
      <SettingsHeading
        title="日报发送记录"
        variant="h5"
        description="时间为北京时间。已发送表示邮件服务器已接收。"
        control={
          <Button
            label="刷新"
            size="sm"
            variant="secondary"
            stretch="auto"
            disabled={isValidating}
            onClick={() => void mutate()}
          />
        }
      />
      {error ? (
        <p role="alert">无法读取记录，请稍后刷新。</p>
      ) : !data ? (
        <p>正在加载…</p>
      ) : !data.results.length ? (
        <p className="text-secondary">暂无日报发送记录</p>
      ) : (
        <div className="overflow-x-auto rounded-md border border-subtle">
          <table className="w-full text-left text-body-xs-regular">
            <thead className="bg-layer-2 text-secondary">
              <tr>
                {["日期", "日报", "收件人", "发送时间", "状态"].map((label) => (
                  <th className="p-3 whitespace-nowrap" key={label}>
                    {label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.results.map((row) => (
                <tr key={row.id} className="border-t border-subtle">
                  <td className="p-3 whitespace-nowrap">{row.day}</td>
                  <td className="p-3 whitespace-nowrap">{row.kind === "summary" ? "项目" : "个人"}</td>
                  <td className="p-3">
                    {row.name}
                    <div className="text-secondary">{row.email}</div>
                  </td>
                  <td className="p-3">{row.sent_at ? clock.format(new Date(row.sent_at)) : "—"}</td>
                  <td className={row.status === "failed" ? "p-3 text-danger-primary" : "p-3"}>
                    {deliveryLabels[row.status]}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(page > 1 || data?.more) && (
        <div className="flex justify-end gap-4">
          <button type="button" disabled={page === 1} onClick={() => setPage(page - 1)}>
            上一页
          </button>
          第 {page} 页
          <button type="button" disabled={!data?.more} onClick={() => setPage(page + 1)}>
            下一页
          </button>
        </div>
      )}
    </section>
  );
}

function ReportPreview({ url }: { url: string }) {
  const { data, error } = useSWR<{ text: string }>(url + "?preview=1", fetcher);
  if (error) return <p role="alert">预览加载失败，请稍后重试。</p>;
  return (
    <div className="max-h-80 overflow-auto rounded-md border border-subtle bg-layer-1 p-4 text-body-sm-regular wrap-anywhere whitespace-pre-wrap">
      {data?.text ?? "正在汇总今日卡片…"}
    </div>
  );
}

export function DailyReports({ url }: { url: string }) {
  const { data, error, mutate } = useSWR<ReportData>(url, fetcher);
  const [draft, setDraft] = useState<ReportSettings | null>(null);
  const [saving, setSaving] = useState(false);
  const [search, setSearch] = useState("");
  const [preview, setPreview] = useState(false);
  if (error) return <p role="alert">无法加载日报设置，请检查项目管理权限并刷新。</p>;
  if (!data) return <p>正在加载日报设置…</p>;

  const { members, settings } = data;
  const form = draft ?? settings;
  const recipients = eligibleRecipients(form.recipients, members);
  const change = (patch: Partial<ReportSettings>) => setDraft({ ...form, ...patch });
  const visible = members.filter((member) =>
    (member.name + " " + member.email).toLowerCase().includes(search.trim().toLowerCase())
  );
  const missingRecipient = form.summary_enabled && !recipients.length;
  const removed = form.recipients.length - recipients.length;
  async function save() {
    if (!data) return;
    setSaving(true);
    try {
      const response = await service.put(url, { ...form, recipients });
      await mutate({ ...data, settings: response.data }, { revalidate: false });
      setDraft(null);
      setToast({ type: "success", title: "日报设置已保存" });
    } catch {
      setToast({ type: "error", title: "保存失败，请检查发送时间和收件人后重试" });
      void mutate();
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-6 pt-6 text-body-sm-regular text-primary">
      {!data.mail_ready && (
        <p role="status" className="rounded-md bg-layer-2 p-3">
          尚未配置发件邮箱。可以先保存设置，发送前请联系系统管理员配置邮件服务。
        </p>
      )}
      <fieldset className="min-w-0 space-y-5" disabled={saving}>
        <SettingsHeading
          title="项目进度日报"
          description="每天汇总本项目的卡片状态、今日完成、逾期天数、截止日顺延和登记工时，逐人发送。"
          control={
            <Switch
              size="sm"
              aria-label="启用项目进度日报"
              checked={form.summary_enabled}
              onCheckedChange={(summary_enabled) => change({ summary_enabled })}
            />
          }
        />
        {form.summary_enabled && (
          <>
            <label className="flex flex-wrap items-center gap-3">
              发送时间（北京时间）
              <input
                aria-label="项目日报发送时间"
                type="time"
                className={inputClass}
                value={form.summary_time}
                onChange={(e) => change({ summary_time: e.target.value })}
              />
            </label>
            <div className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span>项目收件人 · 已选 {recipients.length} 人</span>
                <input
                  type="search"
                  aria-label="搜索项目收件人"
                  className={inputClass}
                  value={search}
                  placeholder="搜索姓名或邮箱"
                  onChange={(e) => setSearch(e.target.value)}
                />
              </div>
              <div className="max-h-52 divide-y divide-subtle overflow-y-auto rounded-md border border-subtle">
                {visible.map((member) => (
                  <label key={member.id} className="flex cursor-pointer items-center gap-3 px-3 py-2 hover:bg-layer-1">
                    <input
                      type="checkbox"
                      checked={recipients.includes(member.id)}
                      onChange={(e) =>
                        change({
                          recipients: e.target.checked
                            ? [...recipients, member.id]
                            : recipients.filter((id) => id !== member.id),
                        })
                      }
                    />
                    <span className="truncate">{member.name}</span>
                    <span className="ml-auto truncate text-body-xs-regular text-secondary">{member.email}</span>
                  </label>
                ))}
                {!visible.length && <p className="p-3 text-secondary">没有匹配的项目成员</p>}
              </div>
              {missingRecipient && <p className="text-body-xs-regular text-danger-primary">请至少选择一名项目成员。</p>}
            </div>
          </>
        )}
        {removed > 0 && <p role="status">有 {removed} 名原收件人已失去项目收信资格，保存时将移除。</p>}
        <button
          type="button"
          className="text-accent-primary"
          aria-expanded={preview}
          onClick={() => setPreview(!preview)}
        >
          {preview ? "收起预览" : "预览今日项目进度邮件"}
        </button>
        {preview && <ReportPreview url={url} />}
        <SettingsHeading
          className="border-t border-subtle pt-5"
          title="个人 AI 日报"
          description="仅发送给今天有卡片的负责人。每人只收到本人负责的卡片，包含当前待办、进行中和今天有更新或完成的卡片。"
          control={
            <Switch
              size="sm"
              aria-label="启用个人 AI 日报"
              checked={form.personal_enabled}
              onCheckedChange={(personal_enabled) => change({ personal_enabled })}
            />
          }
        />
        {form.personal_enabled && (
          <label className="flex flex-wrap items-center gap-3">
            发送时间（北京时间）
            <input
              aria-label="个人日报发送时间"
              type="time"
              className={inputClass}
              value={form.personal_time}
              onChange={(e) => change({ personal_time: e.target.value })}
            />
          </label>
        )}
        <div className="space-y-1 rounded-md bg-layer-1 p-3 text-body-xs-regular text-secondary">
          <p className="font-medium text-primary">
            {data.ai_ready ? "已配置 AI 接口" : "尚未配置 AI 接口，将发送卡片明细"}
          </p>
          <p>
            启用后，系统会将卡片标题、描述摘要、状态、日期、本人当日评论与工时、关单结果交给实例管理员配置的模型总结。不会上传附件内容。
          </p>
          <p>如需配置，请联系实例管理员前往「人工智能」。接口调用失败时仍会发送卡片明细。</p>
        </div>
        <div className="flex flex-wrap items-center gap-4">
          <Button
            type="button"
            variant="primary"
            size="md"
            stretch="auto"
            label="保存日报设置"
            loading={saving}
            disabled={saving || (!draft && !removed) || missingRecipient || !form.summary_time || !form.personal_time}
            onClick={() => void save()}
          />
          <p className="text-body-xs-regular text-secondary">按北京时间统计。每类日报每天在本项目内每人最多一封。</p>
        </div>
      </fieldset>
      <ReportHistory url={url} />
    </div>
  );
}
