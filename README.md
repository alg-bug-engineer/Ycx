# Ycx

![Ycx 图标](apps/web/app/assets/favicon/ycx.svg)

Ycx 是基于 Plane v1.5.2 的团队项目管理平台，用于日常研发协作。新账号默认使用简体中文，已有账号保留个人语言设置。

## 本地开发

使用仓库指定的 Node.js、pnpm 和 uv 版本。首次运行前请先检查已有的本地配置，避免覆盖环境变量。

- 使用 `pnpm install` 安装工作区依赖。
- 按 [开发指南](./CONTRIBUTING.md) 配置本地环境和 Docker 服务。
- 使用 `pnpm dev` 启动开发服务。主站、管理后台、发布页分别使用 3000、3001、3002 端口。
- 使用 `pnpm check` 运行项目检查。后端测试说明见 [RUNNING_TESTS.md](./apps/api/tests/RUNNING_TESTS.md)。

## 数据与部署

Ycx 已停用上游实例遥测和启动时的 GitHub 版本查询。邮件、第三方登录、Webhook 等功能仍会连接管理员配置的服务。请勿将部署密钥、内部地址或团队业务数据提交到公开仓库。

## 来源和许可

本项目基于 [Plane](https://github.com/makeplane/plane) 修改，保留原作者版权声明，遵循 [GNU AGPL v3.0](./LICENSE.txt)。

## 员工入职和任务邮件

- 在实例管理后台启用邮箱密码登录。实例管理员同时担任工作区管理员时，可在「工作区设置 → 成员 → 创建员工账号」填写企业邮箱和初始密码。通过独立渠道交付密码，提醒员工首次登录后修改。已有账号请用普通邀请。
- 员工加入工作区后，按需加入具体项目并赋予成员权限。分配任务给其他项目成员时，系统会生成站内通知。员工可在个人通知设置的「属性变更」中开启或关闭相应邮件。
- 在管理后台的邮件设置中启用 SMTP。使用 [Resend](https://resend.com/docs/send-with-smtp) 时填写 smtp.resend.com、465、SSL、用户名 resend、密码为 API Key，并设置已验证域名下的发件地址。保存后可发送测试邮件。请勿把密钥提交到仓库。
- 运行 Celery worker 和 beat，配置员工可访问的 WEB_URL。任务邮件每 5 分钟按员工和任务汇总一次。第三方 SMTP 服务商将处理收件人和邮件内容，请按团队数据要求选择服务商。
