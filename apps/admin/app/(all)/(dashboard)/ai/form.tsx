/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { useForm } from "react-hook-form";

import { Button } from "@makeplane/propel/components/button";
import { setToast } from "@plane/blocks/toast";
import { InstanceService } from "@plane/services";
import type { IFormattedInstanceConfiguration, TInstanceAIConfigurationKeys } from "@plane/types";
import type { TControllerInputFormField } from "@/components/common/controller-input";
import { ControllerInput } from "@/components/common/controller-input";
import { useInstance } from "@/hooks/store";

const instanceService = new InstanceService();

type AIFormValues = Record<Exclude<TInstanceAIConfigurationKeys, "LLM_PROVIDER">, string>;

function showSaveError(error: unknown) {
  const message =
    error && typeof error === "object" && "error" in error && typeof error.error === "string"
      ? error.error
      : "请检查接口地址、模型与密钥后重试。";
  setToast({ type: "error", title: "AI 设置保存失败", message });
}

export function InstanceAIForm({ config }: { config: IFormattedInstanceConfiguration }) {
  const { updateInstanceConfigurations } = useInstance();
  const [clearing, setClearing] = useState(false);
  const [testing, setTesting] = useState(false);
  const [models, setModels] = useState<string[]>([]);
  const [diagnostic, setDiagnostic] = useState("");
  const hasKey = Boolean(config.LLM_API_KEY);
  const {
    handleSubmit,
    control,
    watch,
    reset,
    setValue,
    formState: { errors, isSubmitting, isDirty },
  } = useForm<AIFormValues>({
    defaultValues: {
      LLM_BASE_URL: config.LLM_BASE_URL || "https://api.openai.com/v1",
      LLM_MODEL: config.LLM_MODEL || "gpt-4o-mini",
      LLM_API_KEY: "",
    },
  });

  const aiFormFields: TControllerInputFormField<AIFormValues>[] = [
    {
      key: "LLM_BASE_URL",
      type: "text",
      label: "接口根地址（Base URL）",
      description: "DeepSeek 使用 https://api.deepseek.com。系统会自动追加 /chat/completions。默认仅允许公网 HTTPS。",
      placeholder: "https://api.deepseek.com",
      error: Boolean(errors.LLM_BASE_URL),
      required: true,
    },
    {
      key: "LLM_MODEL",
      type: "text",
      label: "模型名称",
      description: "填写服务商提供的模型标识，支持自定义模型。",
      placeholder: "gpt-4o-mini",
      error: Boolean(errors.LLM_MODEL),
      required: true,
    },
    {
      key: "LLM_API_KEY",
      type: "password",
      label: "接口密钥（API Key）",
      description: hasKey ? "留空保留现有密钥。更换地址时须重新输入密钥。" : "保存后密钥会加密存储，无法回显。",
      placeholder: hasKey ? "已设置密钥" : "请输入密钥",
      error: Boolean(errors.LLM_API_KEY),
      required: false,
    },
  ];

  const onSubmit = async (values: AIFormValues) => {
    const baseUrl = values.LLM_BASE_URL.trim().replace(/\/+$/, "");
    const model = values.LLM_MODEL.trim();
    const apiKey = values.LLM_API_KEY.trim();
    if (!model || !baseUrl) {
      setToast({ type: "error", title: "请填写接口根地址和模型名称" });
      return;
    }
    try {
      await updateInstanceConfigurations({
        LLM_BASE_URL: baseUrl,
        LLM_MODEL: model,
        LLM_PROVIDER: "openai",
        ...(apiKey ? { LLM_API_KEY: apiKey } : {}),
      });
      setModels([]);
      setDiagnostic("");
      reset({ LLM_BASE_URL: baseUrl, LLM_MODEL: model, LLM_API_KEY: "" });
      setToast({ type: "success", title: "AI 设置已保存" });
    } catch (error) {
      showSaveError(error);
    }
  };

  const urlChanged = watch("LLM_BASE_URL") !== (config.LLM_BASE_URL || "https://api.openai.com/v1");
  const testConnection = async (listing = false) => {
    setTesting(true);
    setDiagnostic("");
    try {
      const response = await instanceService.post("/api/instances/ai-credentials-check/", { list_models: listing });
      if (listing) setModels(response.data.models);
      setToast({ type: "success", title: listing ? "已获取模型，请选择后保存" : "接口测试成功，已收到模型回复" });
    } catch (error) {
      const e = error as { response?: { data?: { error?: string } }; error?: string };
      const message = e?.response?.data?.error ?? e?.error ?? "请求失败，请检查服务器网络和接口地址";
      setDiagnostic(message);
      setToast({ type: "error", title: listing ? "无法获取模型" : "接口测试失败", message });
    } finally {
      setTesting(false);
    }
  };

  const clearKey = async () => {
    if (!window.confirm("清除已保存的密钥？若服务器仍配置了对应的环境变量，接口将继续使用该密钥。")) return;
    setClearing(true);
    try {
      await updateInstanceConfigurations({ LLM_API_KEY: "" });
      setValue("LLM_API_KEY", "", { shouldDirty: true });
      setModels([]);
      setDiagnostic("");
      setToast({ type: "success", title: "接口密钥已清除" });
    } catch (error) {
      showSaveError(error);
    } finally {
      setClearing(false);
    }
  };

  return (
    <form autoComplete="off" onSubmit={handleSubmit(onSubmit)}>
      <fieldset className="min-w-0 space-y-6" disabled={isSubmitting || clearing || testing}>
        <div className="space-y-2">
          <h2 className="text-h6-medium text-primary">DeepSeek 与兼容接口</h2>
          <p className="text-body-sm-regular text-secondary">
            {hasKey ? "已配置密钥。" : "未保存密钥，可使用服务端对应的环境变量。"}
            启用 AI 日报后，员工的相关卡片内容会发送到此接口，请选用受信任的服务。
          </p>
        </div>
        <div className="grid w-full grid-cols-1 items-start gap-x-8 gap-y-6 lg:grid-cols-3">
          {aiFormFields.map((field) => (
            <ControllerInput
              key={field.key}
              control={control}
              type={field.type}
              name={field.key}
              label={field.label}
              description={field.description}
              placeholder={field.placeholder}
              error={field.error}
              required={field.required}
            />
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Button
            type="button"
            stretch="auto"
            label="使用 DeepSeek"
            variant="secondary"
            size="md"
            onClick={() => {
              setValue("LLM_BASE_URL", "https://api.deepseek.com", { shouldDirty: true });
              setValue("LLM_MODEL", "deepseek-flash", { shouldDirty: true });
              setValue("LLM_API_KEY", "", { shouldDirty: true });
              setModels([]);
              setDiagnostic("请填写 DeepSeek 专用密钥，保存后测试。原密钥不会转发。");
            }}
          />
          <select
            aria-label="选择模型"
            className="max-w-full rounded-md border border-subtle bg-surface-1 p-2"
            value=""
            onChange={(e) => setValue("LLM_MODEL", e.target.value, { shouldDirty: true })}
          >
            <option disabled value="">
              {models.length ? "选择接口返回的模型" : "常用模型（可手填）"}
            </option>
            {(models.length && !urlChanged
              ? models
              : watch("LLM_BASE_URL").includes("api.deepseek.com")
                ? ["deepseek-flash", "deepseek-v4-pro"]
                : ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "gpt-4.1"]
            ).map((id) => (
              <option key={id} value={id}>
                {id}
              </option>
            ))}
          </select>
          <Button
            variant="secondary"
            size="md"
            stretch="auto"
            label="获取已保存接口的模型"
            disabled={urlChanged || !!watch("LLM_API_KEY") || testing}
            onClick={() => void testConnection(true)}
            type="button"
          />
          {diagnostic && (
            <p role="alert" className="text-danger-primary">
              {diagnostic}
            </p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Button
            variant="primary"
            size="md"
            stretch="auto"
            type="submit"
            disabled={!isDirty || clearing || testing}
            loading={isSubmitting}
            label={isSubmitting ? "保存中…" : "保存更改"}
          />
          <Button
            variant="secondary"
            type="button"
            size="md"
            stretch="auto"
            loading={testing}
            disabled={isDirty || isSubmitting || clearing}
            onClick={() => void testConnection()}
            label={testing ? "测试中…" : "测试已保存的接口"}
          />
          {hasKey && (
            <Button
              variant="secondary"
              size="md"
              stretch="auto"
              type="button"
              loading={clearing}
              disabled={isSubmitting || testing}
              onClick={() => void clearKey()}
              label="清除密钥"
            />
          )}
        </div>
        <p className="text-body-xs-regular text-secondary">
          保存后可测试接口。每次测试会发送一条固定短消息，可能产生少量费用，不发送卡片内容。
        </p>
      </fieldset>
    </form>
  );
}
