/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useState } from "react";
import { useSWRConfig } from "swr";
import { API_TOKENS_LIST } from "@plane/constants";
import { APITokenService } from "@plane/services";
import { Button } from "@makeplane/propel/components/button";
import { copyPrompt } from "@/components/issues/issue-detail/ai-task";

export function AiConnect() {
  const { mutate } = useSWRConfig();
  const [accepted, setAccepted] = useState(false);
  const [digest, setDigest] = useState("");
  const [pending, setPending] = useState(false);
  const [client, setClient] = useState<"Cursor" | "Codex">("Cursor");
  const [status, setStatus] = useState<"checking" | "ready" | "offline" | "insecure">("checking");
  const [feedback, setFeedback] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [endpoint, setEndpoint] = useState("");
  useEffect(() => {
    const { origin, hostname, protocol } = window.location;
    if (
      protocol !== "https:" &&
      origin !== "http://192.168.106.21:10003" &&
      !["localhost", "127.0.0.1"].includes(hostname)
    ) {
      setStatus("insecure");
      return;
    }
    setEndpoint(origin + "/mcp");
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 5000);
    let mounted = true;
    setStatus("checking");
    void fetch("/mcp/health", { signal: controller.signal, credentials: "omit", redirect: "error", cache: "no-store" })
      .then(async (response) => (response.ok ? (await response.json()).service === "plane" : false))
      .then((ok) => {
        if (mounted) setStatus(ok ? "ready" : "offline");
        return ok;
      })
      .catch(() => {
        if (mounted) setStatus("offline");
      });
    return () => {
      mounted = false;
      clearTimeout(timeout);
      controller.abort();
    };
  }, [refresh]);
  const cursor = client === "Cursor";
  const config = cursor
    ? JSON.stringify(
        { mcpServers: { plane: { url: endpoint, headers: { "X-API-Key": "${env:YCX_PLANE_TOKEN}" } } } },
        null,
        2
      )
    : `[mcp_servers.plane]
url = "${endpoint}"
env_http_headers = { "X-API-Key" = "YCX_PLANE_TOKEN" }`;
  const instruction = `请在本机为 ${client} 配置个人级远程 MCP plane，地址 ${endpoint}。仅用本机已有工具，不下载、不用代理，不改项目文件。先备份个人配置并限制备份仅本人可读写。将本系统的旧 ycx-dev 和 ycx-remote 注册项合并为唯一的 plane，删除旧注册项，保留其他服务。已有同地址的 plane 时复用原凭据并验证，若已授权则无需重新配对。若 plane 指向其他系统，先询问。保留其他设置与注释。
用系统安全随机数生成 32 字节，转为小写十六进制，加前缀 ycx_device_ 作为密钥。用本地脚本在同一进程内生成和写入，严禁输出密钥、已有配置或把密钥放进命令行参数、聊天或日志。限制文件仅本人可读写，无法安全写入就停止。
${cursor ? '在用户主目录 .cursor/mcp.json 的 mcpServers 下合并 "plane"，使用 url 和 headers 对象，headers 的 X-API-Key 填入密钥。' : '在 CODEX_HOME（默认用户主目录 .codex）下的 config.toml 合并 [mcp_servers.plane]，设置 url 和 http_headers = { "X-API-Key" = "此处由脚本写入密钥" }。'}
对完整密钥字符串（含前缀，UTF-8，无换行）计算 SHA-256，只显示 64 位小写十六进制摘要作为配对码。提示我回到项目左侧的「AI 接入」粘贴配对码并授权，重启客户端后用 plane 查询我的任务验证。不要替我授权。`;
  async function approve() {
    if (pending || !/^[0-9a-f]{64}$/.test(digest)) return;
    setPending(true);
    setFeedback("");
    try {
      const device = await new APITokenService().pairDevice(client, digest);
      setDigest("");
      setFeedback(`已授权 ${device.label}。重启 ${client} 后，发送“用 plane 查询我的任务”验证连接。`);
      void mutate(API_TOKENS_LIST);
    } catch {
      setFeedback("授权失败。请检查登录状态和服务版本，已使用的配对码不能再次授权。");
    } finally {
      setPending(false);
    }
  }
  const message = {
    ready: "服务可达 · 连接需在客户端验证",
    checking: "正在检查服务…",
    offline: "未连接到 MCP 服务，请检查网络连接或联系管理员。",
    insecure: "请使用 HTTPS 地址访问。",
  };
  return (
    <section className="text-sm rounded-lg border border-subtle bg-surface-1 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-semibold">Plane MCP · 一键配置</h2>
        <div className="text-xs flex items-center gap-3 text-secondary">
          <span role="status">{message[status]}</span>
          <button
            type="button"
            className="text-accent-primary"
            onClick={() => {
              setFeedback("");
              setRefresh((x) => x + 1);
            }}
          >
            重新检测
          </button>
        </div>
      </div>
      <p className="mt-2 text-secondary">
        {endpoint.startsWith("http://192.168.106.21:") && "仅限可信内网，HTTP 会明文传输个人令牌。"} Windows 和 macOS
        共用配置，无需安装额外客户端。
      </p>
      <div className="my-3 flex gap-2">
        {(["Cursor", "Codex"] as const).map((c) => (
          <button
            key={c}
            type="button"
            disabled={pending}
            aria-pressed={client === c}
            className="rounded px-3 py-1.5 text-secondary aria-pressed:bg-layer-3 aria-pressed:font-semibold aria-pressed:text-primary"
            onClick={() => {
              setDigest("");
              setClient(c);
              setFeedback("");
            }}
          >
            {c}
          </button>
        ))}
      </div>
      {endpoint.startsWith("http://8.149.232.39:") && (
        <label className="my-3 flex items-start gap-2 text-danger-primary">
          <input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} />
          我了解公网 HTTP 会明文传输个人读写令牌，可能被截获。建议使用安全网络或 HTTPS。
        </label>
      )}
      {status === "ready" && (!endpoint.startsWith("http://8.149.232.39:") || accepted) && (
        <>
          <p className="mb-2">1. 将指令粘贴到本机 {client}，允许它修改个人配置。密钥保存在本机配置文件中。</p>
          <Button
            type="button"
            variant="primary"
            size="sm"
            stretch="auto"
            label="复制 AI 自动配置指令"
            onClick={() =>
              void copyPrompt(instruction)
                .then(() => setFeedback("已复制，请粘贴到 " + client + "。"))
                .catch(() => setFeedback("请展开指令手动复制。"))
            }
          />
          <details className="my-2">
            <summary className="cursor-pointer text-secondary">查看指令</summary>
            <pre className="text-xs p-2 break-words whitespace-pre-wrap">{instruction}</pre>
          </details>
          <label className="block">
            2. 粘贴本机生成的配对码
            <input
              className="font-mono my-2 block w-full rounded border border-subtle bg-surface-1 p-2"
              placeholder="64 位小写十六进制配对码"
              autoComplete="off"
              disabled={pending}
              value={digest}
              onChange={(e) => {
                setDigest(e.target.value.trim());
                setFeedback("");
              }}
            />
          </label>
          {digest && !/^[0-9a-f]{64}$/.test(digest) && <p role="alert">格式不正确，请勿粘贴密钥。</p>}
          <p className="mb-2 text-secondary">
            仅授权自己生成的配对码。此设备将获得你的个人 API 读写权限，有效期 30 天。删除下方对应令牌即可撤销。
          </p>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            stretch="auto"
            disabled={pending || !/^[0-9a-f]{64}$/.test(digest)}
            label={pending ? "授权中…" : "授权 " + client}
            onClick={() => void approve()}
          />
          <p role="status" className="my-2">
            {feedback}
          </p>
          <details className="mt-3 border-t border-subtle pt-3">
            <summary className="cursor-pointer">手动配置（已有 API 令牌）</summary>
            <p>
              将个人令牌设为用户环境变量 <code>YCX_PLANE_TOKEN</code>。
            </p>
            <p className="text-secondary">
              {cursor
                ? "合并到个人 .cursor/mcp.json 的 mcpServers 中，保留其他服务。"
                : "追加到个人 .codex/config.toml，已有同名配置时更新原条目。"}
            </p>
            <pre className="text-xs my-2 overflow-auto rounded bg-layer-2 p-3">
              <code>{config}</code>
            </pre>
            <div className="flex flex-wrap items-center gap-3">
              <Button
                type="button"
                variant="secondary"
                stretch="auto"
                size="sm"
                label={`复制 ${client} 配置`}
                onClick={() =>
                  void copyPrompt(config)
                    .then(() => setFeedback("已复制配置，不包含令牌值。"))
                    .catch(() => setFeedback("请选中上方配置手动复制。"))
                }
              />
            </div>
            <p className="mt-3 text-secondary">
              重启 {client}，试着说“用 plane 读取 YCX-3，只告诉我标题”。不要把令牌发到聊天中。
            </p>
          </details>
        </>
      )}
    </section>
  );
}
