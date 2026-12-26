# 团队 Wiki 清点、重建与回退

文中的业务名称、问题和规则示例已替换为模拟数据。

在 `apps/api` 使用 Django 命令 `wiki_operations`。默认只访问当前配置的数据库，按工作区 slug 找到唯一的 `WIKI` 项目。只有在 `check` 时显式指定 `--verify-storage` 才会读取附件对象。操作前核对目标环境、工作区及备份。下文使用的环境变量均由操作者填写，示例不包含生产连接信息。

## 先核对清单

```bash
cd apps/api
uv run --no-sync python manage.py wiki_operations inventory --workspace "$WORKSPACE"
uv run --no-sync python manage.py wiki_operations check --workspace "$WORKSPACE"
uv run --no-sync python manage.py wiki_operations versions --workspace "$WORKSPACE" --app "$APP"
```

- `inventory` 统计工作区项目数、工作区内关联项目的文档总数及团队 Wiki 的详细存量。详细清单包括文档、私有与归档数量、锁定状态、文档版本、附件、评论、审核状态、成员角色、应用、历史发布与草稿。
- `problems` 列出目录环、无效父级、失效附件与评论关联、孤立审核来源或目标、工作区和项目角色冲突、缺失当前发布、历史版本关联异常及所有者或可见性冲突。清点只检查数据库，不下载附件，也不验证对象存储中是否仍有对应文件。
- `check` 在清点后，从原包静态解析当前发布，逐项比较入口、解压后的 HTML、词条内容、词条数、路径数及导入告警。不会执行网页脚本。若有问题，命令返回非零退出码。传入 `--app` 只缩小原包检查范围，权限和引用关系仍核对整个 Wiki。
- `versions` 按稳定的 `app_id` 和发布时间列出发布记录。省略 `--app` 可查询该工作区的全部发布。输出的 `id` 是具体发布版本，`based_on` 是上一次发布版本。草稿不能用作回退目标。

清单、版本及执行记录按行输出 JSON。日志中不包含原包、私有标题、正文、评论、审核建议、邮件地址或对象存储路径。清单不能代替数据备份。

## 可选的只读附件核验

仅在需要核对文件实际内容时使用 `check --verify-storage`。命令按项目、所属工作区和有效页面关联筛选已上传且未归档、未删除的 `WIKI_FILE` 与 `PAGE_DESCRIPTION`，再核对对象路径范围。遇到不合规的路径或关联会跳过读取并报告错误。该选项不能与 `--app`、重建或回退同时使用。

核验只调用 S3 的 `GetObject`，每次读取 256 KiB，计算实际字节数及 SHA-256。无需列出整个桶或授予写入权限。核验会读取所有符合条件的对象，请预估流量和耗时。普通 Wiki 附件按上传时登记的精确大小核对。编辑器图片优先按保存的 `ContentLength` 核对，缺少此字段时仅检查声明的上传上限。

首次核验可记录当前可读性和大小。若需检测等长替换，请在内容已确认可信时保留成功核验的完整 JSONL，再在后续核验中传入这份基线。首次读取本身无法证明当前字节与最早上传内容相同。

```bash
umask 077
BASELINE="$(mktemp)"
uv run --no-sync python manage.py wiki_operations check --workspace "$WORKSPACE" \
  --verify-storage > "$BASELINE" && printf '核验成功，基线文件为 %s\n' "$BASELINE"
```

确认退出码为零后，将基线放入受控的备份位置。文件包含工作区、项目、页面和附件标识、字节数及摘要，请按内部资料保护。不要用后续核验的输出覆盖原有可信基线。

```bash
uv run --no-sync python manage.py wiki_operations check --workspace "$WORKSPACE" \
  --verify-storage --storage-baseline "$BASELINE"
```

逐条结果的事件名为 `attachment`，汇总为 `storage_summary`。附件差异或读取失败都会使命令以非零退出码结束。若存量清单或原包核验同时报错，即使附件匹配也需要处理其他问题。

| 状态                                                 | 处理建议                                                                                                         |
| ---------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| `readable`、`matched`                                | 前者表示能完整读取且大小检查通过，后者还通过了可信基线比对                                                       |
| `missing`、`unreadable`                              | 前者表示对象不存在，后者包括权限不足、服务不可用或读取失败。先核对读取权限与存储服务，避免将拒绝访问当成文件丢失 |
| `size_mismatch`、`content_mismatch`                  | 字节数异常或 SHA-256 与基线不符，按附件标识核对可信备份                                                          |
| `invalid_reference`、`invalid_metadata`              | 检查页面关联、对象路径和元数据。命令不会尝试读取越界路径                                                         |
| `new_reference`、`removed_reference`、`page_changed` | 相对基线发现新增、移除或改绑的附件，先对照变更记录再决定是否建立新基线                                           |

## 断点重建

重建只处理已发布应用。普通文档和项目资料在查询时读取当前授权内容，没有独立的持久化检索索引需要重建。

先预演第一批，确认 `drift` 的 `fields`。原包由当前版本的静态解析器处理。若解析规则已有变化，先在隔离环境核对网页交互和引用效果。

```bash
uv run --no-sync python manage.py wiki_operations rebuild --workspace "$WORKSPACE" --limit 10
```

写入时必须同时传入 `--apply` 和 `--actor`。操作人必须是应用所有者并在工作区和项目都有写权限，或同时担任工作区及 Wiki 管理员。命令在每次写入前锁定成员记录并重新核对当前版本。管理命令仅供已授权的主机运维人员使用，`--actor` 是显式填入的审计身份，不能替代主机访问控制。

```bash
uv run --no-sync python manage.py wiki_operations rebuild --workspace "$WORKSPACE" \
  --limit 10 --apply --actor "$ACTOR"
```

每个应用单独提交事务。记录已成功写入的 `rebuilt` 或无需修改的 `unchanged` 事件中的最后一个 `cursor`。发生中断时，将这个稳定应用 ID 填入 `CURSOR`。没有成功事件就从第一批重试。预演输出的游标不能用于跳过未执行的写入。

```bash
uv run --no-sync python manage.py wiki_operations rebuild --workspace "$WORKSPACE" \
  --after "$CURSOR" --limit 10 --apply --actor "$ACTOR"
uv run --no-sync python manage.py wiki_operations check --workspace "$WORKSPACE"
```

`--after` 按应用 UUID 升序排除游标本身。重复执行直至 `summary.processed` 为 0。最后全量核验一次，覆盖批次期间较小 UUID 的新增应用。只修复单个应用可改用 `--app "$APP"`，不要同时传入 `--limit` 或 `--after`。

原包损坏时重建会停止，已提交的应用保留成功结果，出错的应用及后续应用不变。应从可信备份核对原包或另行重新导入，再从上一成功游标继续。核验发现关联或权限问题时，命令不会自动删除记录、修改成员或调整页面可见性。

## 回退指定发布

从 `versions` 输出选择 `current=true` 的版本 ID 填入 `EXPECTED`，选择同一应用较早的一次发布 ID 填入 `TARGET`。先预演，再按同一预期版本执行。

```bash
uv run --no-sync python manage.py wiki_operations rollback --workspace "$WORKSPACE" \
  --app "$APP" --expected "$EXPECTED" --target "$TARGET"
uv run --no-sync python manage.py wiki_operations rollback --workspace "$WORKSPACE" \
  --app "$APP" --expected "$EXPECTED" --target "$TARGET" --apply --actor "$ACTOR"
uv run --no-sync python manage.py wiki_operations versions --workspace "$WORKSPACE" --app "$APP"
uv run --no-sync python manage.py wiki_operations check --workspace "$WORKSPACE" --app "$APP"
```

若目标不属于同一应用、所有者或可见范围不同，或当前解析结果和历史发布不一致，回退会拒绝执行。若期间有新版本发布，旧的 `--expected` 会失效。重新核对版本列表后再决定如何处理。

回退把原包、标题、历史 HTML 和匹配的索引作为一次新发布写入。原有应用 ID、所有者、可见性和历史发布保持不变。旧的当前发布与新版本在同一事务中切换。新版本的创建人和更新人记录实际指定的操作人，`based_on` 指向回退前的发布。保留 `rolled_back` 事件及运维日志，以便将新发布与恢复目标对应。应用引用仍指向最新发布，缺失的词条返回 404。

交互式导入时，仅在同一应用、当前基线、原包字节、标题及可见性均相同时复用已有发布。重复草稿会被移除。只改标题仍会创建新发布，重新打包导致 ZIP 字节变化也会作为新内容处理。

## 隔离演练与结果

在测试专用 PostgreSQL、Redis 和测试设置中运行以下脚本。可选 `WIKI_TEST_DISPATCH_ZIP` 指向本地原始调度百科，用于相邻的发布回归测试。

```bash
export DJANGO_SETTINGS_MODULE=plane.settings.test
export EMAIL_HOST=test-smtp.invalid
uv run --no-sync pytest --reuse-db -q --tb=short \
  plane/tests/unit/test_wiki_operations.py plane/tests/unit/test_wiki_apps.py
```

含下方原包联合演练的回归共通过 10 项运维测试和 23 项相邻应用测试，合计 33 项。已使用本地原版 ZIP 进行回归。未对线上数据执行任何命令。

| 演练                             | 观测结果                                                                               |
| -------------------------------- | -------------------------------------------------------------------------------------- |
| 清点文档、附件、评论、审核和权限 | 解除文档关联后，三个失效引用被发现。目录环、版本环、角色冲突及缺失的关单评论也能被发现 |
| 两个应用逐批重建                 | 预演无写入。每批修复一个应用，再次全量重建新增版本数为 0                               |
| 第二个应用原包损坏               | 第一个应用成功提交，第二个及第三个保持原样。测试中恢复原包后，从第一个游标续跑完成两项 |
| 回退及过时重试                   | 新版本恢复旧 HTML、标题和索引，保留前两次发布。再次使用旧预期版本被拒绝                |
| 跨应用、可见性不符或历史索引损坏 | 均被拒绝，当前发布保持不变                                                             |
| 未授权操作及模拟写入中断         | 非所有者普通成员和无有效身份的操作人均被拒绝。模拟新版本写入失败后旧版本仍为当前版本   |
| 管理员代为修复                   | 保留原所有者及私有范围，新发布的审计字段记录操作人                                     |
| 连续重复导入及仅改标题           | 同一原包同一标题复用发布。仅改标题产生新版本，其他应用仍可使用相同原包                 |

## 三个服务开关的停用与恢复

开关在服务进程载入 Django 设置时读取。`WIKI_PREVIEW_ENABLED` 和 `WIKI_ANSWERS_ENABLED` 默认开启，`WIKI_MAINTENANCE_ENABLED` 默认关闭。环境变量使用 `1` 开启、`0` 关闭。操作前记录原值，恢复时按项目原配置逐项恢复。部署环境修改后须让 API 和相关任务进程重新加载配置，避免请求端和任务端的维护设置不一致。

| 开关                       | 关闭后核验                                                                                        | 恢复后核验                                                                         |
| -------------------------- | ------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------- |
| `WIKI_PREVIEW_ENABLED`     | 读取应用正文和上传草稿均返回 503，不传 HTML，不记入最近阅读。已发布应用仍可检索                   | 同一版本的原锚点可以打开，仍在有效期内的草稿仅允许上传者预览                       |
| `WIKI_ANSWERS_ENABLED`     | 提问返回 `unavailable`、暂停提示及有权访问的检索结果。纯搜索返回 `search`，两者均不为问答调用模型 | 同一问题再次返回原文选句和引用。自动维护是否使用模型由独立开关控制                 |
| `WIKI_MAINTENANCE_ENABLED` | 暂停扫描和审核写入，读取已有审核历史仍可用。暂停期间的交付不触发新任务，已排队任务不生成建议      | 对暂停期间的交付重新扫描，待处理项按工作项去重。审核人可重试，仍需人工确认后才发布 |

预览开关控制 HTML 读取，不会删除原包、索引或关闭导入和发布接口。需要停止模型调用时，同时关闭问答与维护。关停不能撤回已发送给模型的请求，也不能让浏览器忘记已经收到的页面。

### 回归结果

本轮在 `plane_business` 对应的隔离测试库运行。模型响应、异步投递和审计任务的入队调用由测试替身接管，维护任务入口在测试进程内直接执行。通过 Django 测试设置逐项切换，没有重启服务或改动线上配置。表中的模型调用数只统计每组恢复前的一次纯搜索、一次主动提问和一次交付维护任务。

| 预览 | 问答 | 维护 | 已发布正文与草稿 HTTP 状态 | 问答状态    | 新增待审核数 | 模型调用数 |
| ---- | ---- | ---- | -------------------------- | ----------- | ------------ | ---------- |
| 关   | 关   | 关   | 503                        | unavailable | 0            | 0          |
| 关   | 关   | 开   | 503                        | unavailable | 1            | 1          |
| 关   | 开   | 关   | 503                        | answered    | 0            | 1          |
| 关   | 开   | 开   | 503                        | answered    | 1            | 2          |
| 开   | 关   | 关   | 200                        | unavailable | 0            | 0          |
| 开   | 关   | 开   | 200                        | unavailable | 1            | 1          |
| 开   | 开   | 关   | 200                        | answered    | 0            | 1          |
| 开   | 开   | 开   | 200                        | answered    | 1            | 2          |

八种组合分别恢复为全开后，原应用版本和锚点不变，原有草稿仍可由所有者打开，问答恢复。再次处理同一交付后只保留一条待审记录，没有自动发布普通文档。

额外三项验证均通过。

- **全关时人工协作可用**。网页会话可以修改普通文档并保存编辑前快照、添加评论、查看审核历史。锁定后正文修改和评论写入均被拒绝。恢复后正文、作者、评论和审核历史保留。对 Wiki 应用接口的令牌审计入队记录保留 201、503、200 和 403 状态，不含请求正文、响应正文或查询参数。
- **访问控制独立生效**。其他成员不能从检索、首页、应用、私有文档评论或审核列表读到受限资料。成员被移除后，关闭和恢复均不授予访问权。
- **执行中的维护任务**。测试在模型返回前关闭维护，审核历史只记录排队。恢复后由审核人重试，原审核记录追加重试及生成事件，没有重复建单或自动发布。该项模拟同一进程内开关值改变，未验证跨进程配置传播。

从 `apps/api` 运行以下命令可复测。沿用上文隔离库和原始 ZIP 配置。追加原包联合演练后重跑，共 65 项通过，含 11 项开关、10 项运维、21 项审核、23 项应用测试。56 条警告均来自测试环境缺少已收集的静态文件目录。

```bash
uv run --no-sync pytest --reuse-db -q --tb=short \
  plane/tests/unit/test_wiki_switches.py plane/tests/unit/test_wiki_operations.py \
  plane/tests/unit/test_wiki_reviews.py plane/tests/unit/test_wiki_apps.py
```

## 原版调度百科与存量 Wiki 联合演练

单独复测时，从 `apps/api` 使用隔离测试环境，设置 `WIKI_TEST_DISPATCH_ZIP` 为本机原版 ZIP 的绝对路径。未提供文件时 pytest 会跳过本项。不要将压缩包放进仓库。

```bash
test -r "$WIKI_TEST_DISPATCH_ZIP"
export WIKI_TEST_DISPATCH_ZIP
: "${WIKI_TEST_AMBIGUOUS_QUERY:?请设置样本的同名问题}"
export WIKI_TEST_AMBIGUOUS_QUERY
uv run --no-sync pytest --reuse-db -q --tb=short \
  plane/tests/unit/test_wiki_operations.py::test_dispatch_zip_operations_on_existing_private_wiki
```

本次原包大小为 8,047,171 字节，入口为 `dispatch-wiki/index.html`。在 `plane_business` 对应的 pytest 隔离测试事务内，预置两份父子文档，其中一份私有并锁定，另有一条历史快照、一个附件记录、一条文档评论、一条关单说明、一条待审记录和两名管理员。应用归其中一人私有，另一人负责运行修复与回退命令。使用 Django 测试客户端读取 HTML 和锚点，未执行包内脚本、调用外部模型或读写对象存储。

| 步骤                       | 观测结果                                                                                                                             |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------ |
| 首次导入并重复提交相同文件 | 首次发布 V1。再次提交相同应用、标题和 ZIP 后仍为 V1，只有一条发布记录，草稿数为 0                                                    |
| 模拟派生数据损坏           | 只在临时表中清空索引并换入占位 HTML。核验报告 `terms`、`term_count`、`path_count`、`html_gzip` 四项差异，原包字节保持不变            |
| 重建并重跑                 | 第一次生成 V2，检索恢复。第二次写入变更数为 0。V2 的审计操作人是代为修复的管理员，所有者和私有范围保持不变                           |
| 发布临时替换内容           | V3 只有一个合成词条，旧链接 `l-ptwo` 返回 404                                                                                        |
| 指定当前 V3 回退至 V2      | 预演后执行生成 V4，恢复 V2 的压缩 HTML 和完整索引。再次以 V3 作为预期版本时拒绝执行                                                  |
| 末次核对                   | 4 条发布记录，1 条当前发布。当前发布与原包的差异为 0，权限及引用异常为 0。原有文档、权限、附件、评论、关单及审核记录逐字段比对无变化 |

V1 损坏前、V2 和 V4 均命中 564 个词条、1,358 条路径，未出现导入告警。三个阶段分别校验了全部词条、原包和解压 HTML 内容一致。查询「即将超温是什么级别」时均返回三个独立选择，分别为 `l-ptwo`、`l-imminent`、`l-bn-soon`。每个阶段逐一用同一应用 ID 请求这三个词条，共验证 9 次原文定位，均返回对应的 `view=link&id=<词条 ID>` 与当时的当前版本。代为修复的管理员在三个阶段均无法从应用列表、详情或问答中读取该私有应用。

该用例首次单独运行耗时 4.13 秒，包含测试准备和全部步骤，仅作为本地演练记录。

## 实际 S3 兼容服务的合成附件演练

本轮单独使用 PostgreSQL 16、Redis 7 和官方 rclone 1.70.3 的 `serve s3` 服务。三个临时容器分别绑定在本机回环地址的 51840、51841 和 51842 端口，数据目录使用临时内存文件系统。拉取镜像后核对 Docker 仓库摘要，并以相同摘要启动服务。未挂载主机的 S3 配置、凭据或业务目录。测试后临时桶计数为 0，三个容器及本轮临时目录均已清理。

| 场景                                     | 实测结果                                                                                                                        |
| ---------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| 通过 Wiki 附件接口写入一个合成二进制文件 | 上传 201。完整读取返回 200，1,048,584 字节逐字节一致。读取 `bytes=4-7` 返回 206 及预期 4 字节。另一名成员无法读取私有文档的附件 |
| 增加一个编辑器内联资源                   | 第一次核验两个文件均为 `readable`，摘要与合成输入一致。以首次输出建立基线后两项均为 `matched`                                   |
| 测试夹具替换一个字节，文件长度不变       | 一项 `content_mismatch`，另一项 `matched`，核验返回非零                                                                         |
| 测试夹具将同一文件截短至 16 字节         | 一项 `size_mismatch`。该检查未传入基线                                                                                          |
| 测试夹具删除一个对象                     | 一项 `missing`，另一项 `matched`                                                                                                |
| 测试夹具恢复原始字节                     | 两项重新匹配，核验前后数据库记录逐字段一致                                                                                      |

测试中的对象创建、替换、删除和清理由测试夹具完成，核验命令只读。另用单元测试验证了默认不初始化 S3、越界路径不发请求、缺失或跨工作区的基线不能使用，以及权限拒绝归入 `unreadable`。本轮没有上传 ZIP 或其他业务数据。合成数据的联合回归共通过 47 项，跳过 3 项依赖原始 ZIP 的可选测试。警告来自测试环境的静态文件目录和 botocore 已弃用的时间调用。

### 在隔离环境复测

以下命令从 `apps/api` 运行。先准备测试专用的 PostgreSQL 和 Redis，设置对应的 `DATABASE_URL` 与 `REDIS_URL`。测试固定使用 `http://127.0.0.1:51842` 和示例中的临时认证对，每次创建独立随机桶并在结束时删除。先确认回环端口空闲，使用以下脚本单独启动一次临时 S3 服务。

```bash
set -eu
: "${DATABASE_URL:?请先设置独立测试数据库}"
: "${REDIS_URL:?请先设置独立测试 Redis}"
IMAGE='rclone/rclone@sha256:34c729127386abec1c610b2aa024e39b4498dc2b4a72a0798ae21fbdc1b0493b'
STORE="$(docker run --rm -d --tmpfs /objects:rw -p 127.0.0.1:51842:9000 "$IMAGE" \
  --config /dev/null serve s3 /objects --addr :9000 \
  --auth-key wiki-local-s3,wiki-local-s3-temporary-key)"
trap 'docker stop --timeout 3 "$STORE" >/dev/null' EXIT
export DJANGO_SETTINGS_MODULE=plane.settings.test EMAIL_HOST=test-smtp.invalid
export CELERY_BROKER_URL=memory:// AMQP_URL=memory:// AWS_EC2_METADATA_DISABLED=true
export AWS_CONFIG_FILE=/dev/null AWS_SHARED_CREDENTIALS_FILE=/dev/null
export WIKI_TEST_LOOPBACK_S3=1
unset WIKI_TEST_DISPATCH_ZIP DATABASE_READ_REPLICA_URL
uv run --no-sync pytest --reuse-db -q --tb=short -rs \
  plane/tests/unit/test_wiki_operations.py plane/tests/unit/test_wiki_switches.py \
  plane/tests/unit/test_wiki.py plane/tests/unit/test_wiki_apps.py
```

该演练覆盖真实 S3 协议的上传、流式读取、范围读取及错误响应。生产桶的对象、存储策略、跨区域复制和灾备恢复仍需在对应环境另行核对。
