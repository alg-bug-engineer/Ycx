# 卡片负责人邮件

专用通道从 Celery worker 直接连接企业邮箱 SMTP。项目管理员可在项目名旁的「… → 邮件通知」或「项目设置 → 邮件通知」管理当前项目的开关、主题和正文。未自定义的项目沿用 /god-mode/email 中的系统默认值。选择「恢复系统默认」后，当前项目将重新跟随系统设置。通用 SMTP 的测试按钮用于通用邮件服务，不会测试专用通道。

## 配置

更新 API、worker 和管理后台。API 启动时通过 configure_instance 创建模板配置，已有配置保持不变。所有 worker 使用相同的 WEB_URL 和以下设置，重建容器使环境变量生效。

```dotenv
CARD_SMTP_HOST=smtp.exmail.qq.com
CARD_SMTP_PORT=465
CARD_SMTP_SECURITY=ssl
CARD_SMTP_USER=sender@example.com
CARD_EMAIL_FROM=sender@example.com
CARD_SMTP_PASSWORD_FILE=/run/ycx-mail/password
```

使用获准 SMTP 登录的实际发件邮箱。通过 SSH 在服务器安全录入客户端专用密码，把密码文件所在目录只读挂载到 worker 的 /run/ycx-mail，限制宿主目录和文件权限为 0700 和 0600。请勿把密码写入仓库、命令行、日志或非 HTTPS 页面。更换密码文件后，新任务会重新读取。密码文件缺失时跳过通知，不补发之前的卡片。空 CARD_SMTP_HOST 恢复 Plane 既有邮件逻辑。

## 行为与验证

- 建卡时按保存后的负责人逐个发送，包含项目默认负责人和自分配。改派只发给新增负责人。移除、重复保存、评论和普通字段修改不触发专用通道。每个收件人单独一封，发信前复核负责人和有效项目成员资格。
- 主题限 200 字，正文限 5000 字。支持 {负责人}、{项目}、{编号}、{标题}、{截止日期} 和 {链接}。只替换已知变量，不解释 HTML 或模板代码。
- 专用通道启用时，卡片邮件仅发送分配通知。站内提醒保持原有逻辑。worker 立即投递，Beat 每五分钟检查待处理记录。SMTP 或网络错误可重试三次。检查 email_notification_logs 中 entity 为 assignment 的记录，sent_at 表示 SMTP 接受时间，最终入箱仍需收件端确认。
- 上线验证可使用获准的测试账号新建自分配卡片，再改派给另一个测试账号，核对两次收件人。不要使用真实员工账号做未授权的邮件测试。
