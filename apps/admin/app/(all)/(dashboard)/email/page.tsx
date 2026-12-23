/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useState } from "react";
import { observer } from "mobx-react";
import useSWR from "swr";
import { Button } from "@makeplane/propel/components/button";
import { Switch } from "@makeplane/propel/components/switch";
// components
import { PageWrapper } from "@/components/common/page-wrapper";
import { Skeleton } from "@plane/blocks/skeleton";
import { setToast } from "@plane/blocks/toast";
// hooks
import { useInstance } from "@/hooks/store";
// types
import type { IFormattedInstanceConfiguration } from "@plane/types";
import type { Route } from "./+types/page";
// local
import { InstanceEmailForm } from "./email-config-form";

function AssignmentMailForm({ config }: { config: IFormattedInstanceConfiguration }) {
  const { updateInstanceConfigurations } = useInstance();
  const [enabled, setEnabled] = useState(config.CARD_MAIL_ENABLED === "1");
  const [subject, setSubject] = useState(config.CARD_MAIL_SUBJECT);
  const [body, setBody] = useState(config.CARD_MAIL_BODY);
  const [saving, setSaving] = useState(false);
  const inputClass = "w-full rounded-md border border-subtle bg-surface-1 px-3 py-2 text-body-sm-regular";

  return (
    <form
      className="mb-8 space-y-4 border-b border-subtle pb-6"
      onSubmit={async (event) => {
        event.preventDefault();
        setSaving(true);
        try {
          await updateInstanceConfigurations({
            CARD_MAIL_ENABLED: enabled ? "1" : "0",
            CARD_MAIL_SUBJECT: subject.trim(),
            CARD_MAIL_BODY: body.trim(),
          });
          setToast({ title: "负责人通知设置已保存", type: "success" });
        } catch {
          setToast({ title: "保存失败，请重试", type: "error" });
        } finally {
          setSaving(false);
        }
      }}
    >
      <div className="flex items-center justify-between">
        <h2 className="text-body-lg-medium">卡片负责人通知默认设置</h2>
        <Switch aria-label="启用负责人通知" checked={enabled} onCheckedChange={setEnabled} size="sm" />
      </div>
      <p className="text-body-sm-regular text-secondary">
        未单独配置的项目使用此模板。项目管理员可在「项目设置 → 邮件通知」中自定义。发件邮箱由服务器单独配置。
      </p>
      <label className="block space-y-1">
        <span>邮件主题</span>
        <input
          className={inputClass}
          required
          maxLength={200}
          value={subject}
          onChange={(event) => setSubject(event.target.value)}
        />
      </label>
      <label className="block space-y-1">
        <span>邮件正文</span>
        <textarea
          className={inputClass}
          required
          rows={8}
          maxLength={5000}
          value={body}
          onChange={(event) => setBody(event.target.value)}
        />
      </label>
      <p className="text-body-xs-regular text-secondary">
        {"可用变量：{负责人}、{项目}、{编号}、{标题}、{截止日期}、{链接}"}
      </p>
      <Button
        type="submit"
        variant="primary"
        size="md"
        stretch="auto"
        loading={saving}
        disabled={saving || !subject.trim() || !body.trim()}
        label="保存负责人通知"
      />
    </form>
  );
}

const InstanceEmailPage = observer(function InstanceEmailPage(_props: Route.ComponentProps) {
  // store
  const { fetchInstanceConfigurations, formattedConfig, disableEmail } = useInstance();

  const { isLoading } = useSWR("INSTANCE_CONFIGURATIONS", () => fetchInstanceConfigurations());

  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isSMTPEnabled, setIsSMTPEnabled] = useState(false);

  const handleToggle = async () => {
    if (isSMTPEnabled) {
      setIsSubmitting(true);
      try {
        await disableEmail();
        setIsSMTPEnabled(false);
        setToast({
          title: "邮件已停用",
          message: "邮件功能已停用",
          type: "success",
        });
      } catch (_error) {
        setToast({
          title: "停用邮件失败",
          message: "停用邮件失败，请重试。",
          type: "error",
        });
      } finally {
        setIsSubmitting(false);
      }
      return;
    }
    setIsSMTPEnabled(true);
  };
  useEffect(() => {
    if (formattedConfig) {
      setIsSMTPEnabled(formattedConfig.ENABLE_SMTP === "1");
    }
  }, [formattedConfig]);

  return (
    <PageWrapper
      header={{
        title: "通用 SMTP 与卡片通知",
        description: (
          <>
            右侧开关控制通用 SMTP，用于邀请和验证码。卡片负责人通知在下方单独设置。
            <div className="text-body-xs-regular text-tertiary">
              使用 Resend 时，主机填 smtp.resend.com，端口填 465，选择 SSL。用户名填 resend，密码填 API
              Key，发件人使用已验证域名。
            </div>
          </>
        ),
        actions: isLoading ? (
          <Skeleton>
            <Skeleton.Item width="24px" height="16px" className="rounded-full" />
          </Skeleton>
        ) : (
          <Switch
            aria-label="启用邮件服务"
            checked={isSMTPEnabled}
            onCheckedChange={handleToggle}
            size="sm"
            disabled={isSubmitting}
          />
        ),
      }}
    >
      {!isLoading && formattedConfig?.CARD_MAIL_SUBJECT && <AssignmentMailForm config={formattedConfig} />}
      {isSMTPEnabled && !isLoading && (
        <>
          {formattedConfig ? (
            <InstanceEmailForm config={formattedConfig} />
          ) : (
            <Skeleton className="space-y-10">
              <Skeleton.Item height="50px" width="75%" />
              <Skeleton.Item height="50px" width="75%" />
              <Skeleton.Item height="50px" width="40%" />
              <Skeleton.Item height="50px" width="40%" />
              <Skeleton.Item height="50px" width="20%" />
            </Skeleton>
          )}
        </>
      )}
    </PageWrapper>
  );
});

export const meta: Route.MetaFunction = () => [{ title: "邮件设置" }];

export default InstanceEmailPage;
