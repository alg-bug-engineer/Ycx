# Plane MCP

打开个人设置 → API 令牌 → AI 开发工具，选择 Cursor 或 Codex，复制自动配置指令并交给本机客户端执行。回到网页授权本机生成的配对码，完全退出并重启客户端，再新建对话验证“用 plane 查询我的任务”。不要把令牌或配置文件发到聊天中。

客户端只注册一个名为 `plane` 的远程服务，地址为站点同源的 `/mcp`。原有远程连接可继续使用原地址。重新执行自动配置会合并旧注册项，其他电脑上的本地配置需各自迁移。每台设备使用自己的个人凭据，离职或设备丢失时在 API 令牌页面撤销。

## 服务端

安装 requirements.txt 后启动 `python -B remote.py`。入口代理转发 `/mcp` 和 `/mcp/health`，保留 X-API-Key，清除 Cookie 和 Authorization。对外使用 HTTPS。服务默认监听 127.0.0.1:8765，容器内可设置 YCX_BIND=0.0.0.0，仅在内部网络暴露。PLANE_BASE_URL 设置为可信的 Plane API 地址，PLANE_WORKSPACE_SLUG 默认为 ycx。不要配置共享密钥或额外的 PLANE_INTERNAL_BASE_URL。

服务使用 Plane MCP 的 header 模式，按请求验证个人凭据并固定工作区。标准工具和团队的 get_my_tasks、get_task_context、save_progress、get_delivery、set_card_time、set_card_state 共用一个连接。实际可用操作受账号权限、项目范围和当前 Plane API 版本限制。

在本目录运行 `python -B -m unittest`。部署后确认 GET /mcp/health 返回 service 为 plane，未认证 POST /mcp 返回 401，并用个人账号只读检查 tools/list、member.me、project.list 和 get_my_tasks。

## 变更卡片状态

标准工具 `workitem` 的 `update` 操作接受 `state` UUID。完成、取消或切换到另一个结束状态时，服务端还会校验本次提交的结果。此时使用团队工具 `set_card_state`，它通过同一用户身份把状态和结果一起提交。

1. 用 `get_task_context` 查看卡片和项目状态，使用准确的状态名称或 UUID。
2. 预览时调用 `set_card_state(identifier="YCX-3", state="Done", result_text="已修复重复提交，回归测试通过")`。附件方式可用 `workitem_attachment` 的 `list` 获取当前卡片已上传文件的 UUID，传入 `result_attachment_id`。
3. 用户确认后再加上 `publish=true`。结果保存在卡片评论里。只写交接评论不会改变状态。写入超时先回读，状态已相同时工具不会重复提交。
