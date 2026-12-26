# 团队 Wiki 检索复测

文中的业务名称、问题和规则示例已替换为模拟数据。

本次在隔离的 PostgreSQL 和 Redis 上运行了 91 项测试，全部通过。下表按 21 个业务场景归纳命中结果。使用了本地原版 `dispatch-wiki.zip`，工作项和人员均来自测试夹具。模型由测试替身返回选句编号，未向外部模型发送资料。结果能验证访问范围、排名、引用和回答约束，不能代表真实模型的答题准确率或大规模工作区的响应时间。

## 复测脚本

在已经准备好独立测试数据库和 Redis 的仓库根目录运行。脚本沿用本地 uv 环境和项目测试配置。原始包只在本地读取，不写入仓库。未提供原始包时，依赖原包的用例会跳过。可在 pytest 命令中追加 `-k '表中复测关键字'` 单独复测。

```bash
set -eu
cd apps/api
: "${DATABASE_URL:?请为测试专用 PostgreSQL 设置 DATABASE_URL}"
: "${REDIS_URL:?请为测试专用 Redis 设置 REDIS_URL}"
export DJANGO_SETTINGS_MODULE=plane.settings.test
export EMAIL_HOST=test-smtp.invalid
# 如需核验原始样本，先将 WIKI_TEST_DISPATCH_ZIP 设为 ZIP 的绝对路径
if [ -n "${WIKI_TEST_DISPATCH_ZIP:-}" ]; then
    test -r "$WIKI_TEST_DISPATCH_ZIP"
    export WIKI_TEST_DISPATCH_ZIP
fi
uv run --no-sync pytest --reuse-db -q --tb=short \
    plane/tests/unit/test_wiki_answers.py \
    plane/tests/unit/test_wiki_apps.py \
    plane/tests/unit/test_wiki_documents.py \
    plane/tests/unit/test_wiki_package.py
```

## 命中和误差记录

| #   | 查询或操作                                                                 | 实测命中与依据                                                                  | 已核对的误差或边界                                                                   | 复测关键字                                                     |
| --- | -------------------------------------------------------------------------- | ------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ | -------------------------------------------------------------- |
| 1   | 导入调度百科，问「即将超温是什么级别」                                     | 564 个词条、1,358 条路径。返回 `l-ptwo`、`l-imminent`、`l-bn-soon`              | 三个同名结果均保留，未让模型代选                                                     | `dispatch_release_fixture`                                     |
| 2   | 补充「探头上报」                                                           | 命中 `l-ptwo` 的 P2 原文及 `view=link&id=l-ptwo`                                | 没有跳转到另外两个词条                                                               | `dispatch_release_fixture`                                     |
| 3   | 比较首末跨度 8.5 秒和 8.4 秒                                               | 同一通道的规则和反例、4.5 秒间隔及前提                                          | 合成问答覆盖阈值和前提，真实包在模型失联时仍返回 8.4 秒反例                          | `natural_question_matches_body or dispatch_release_fixture`    |
| 4   | 查询别名 P2                                                                | 机房研判与异常事件分别命中对应业务路径                                          | 未带业务路径时提示歧义，没有混用优先级和告警等级                                     | `same_alias_needs_context`                                     |
| 5   | 定位多级标题下的段落                                                       | 文本去空白后按 UTF-8 算 FNV-1a，含空段在内的序号与前端一致                      | 固定样本得到 `wiki-block-3-ba9d5e0b`。重复的编辑器 ID 不用于定位                     | `anchor_matches_js or block_ids_are_stable`                    |
| 6   | 检索表格中的回放时间                                                       | 单行携带本表表头、列值及所在标题                                                | 表格内段落没有二次索引，后一张表不沿用上一张表的列名                                 | `table_rows_keep`                                              |
| 7   | 问「DEM-28 人工视频核验和自动轨迹复核分别要多久」                          | 工作项原文给出前后各 5 分钟，Wiki 表格第 3 个块给出最近 30 秒                   | 两项分别引证，互不替代。加入 8 条无关评论后也能找回表格或正文                        | `business_sources_preserve or many_irrelevant_changes`         |
| 8   | 只查 Wiki，仍传入工作项上下文                                              | 只返回普通文档，提示无法据此确认工作项要求                                      | 没有返回卡片中的 5 分钟，也没有调用模型猜测                                          | `business_sources_preserve`                                    |
| 9   | 只查项目或限定其他项目                                                     | 只查演示项目时命中人工核验原文，指出没有自动核验时长                            | 指向其他项目没有命中，单问自动复核不会回答人工核验的 5 分钟                          | `business_sources_preserve or many_irrelevant_changes`         |
| 10  | 同名工作项、当前卡片和近似卡号                                             | 同名先列出两张卡，传入当前卡片后引用该卡评论                                    | DEM-28 不误选 DEM-280，另一张同名卡的内容没有发往模型                                | `duplicate_titles_need or exact_issue_number`                  |
| 11  | 新增评论，模型作答期间删除评论                                             | 新评论立即可检索，删除后返回 409，重查无命中                                    | 旧回答没有返回已删除内容，访客看不到其他人创建的受限工作项                           | `business_only_respects_context`                               |
| 12  | 查询已完成卡片的交付结果                                                   | 当前状态和这次关单说明各有独立引用                                              | 「计划下周上线」没有作为上线证据                                                     | `progress_closures_reopening`                                  |
| 13  | 已完成卡片重开再取消                                                       | 重开引用当前进度和状态变更，取消引用取消说明                                    | 重开时不沿用过去交付包，取消时明确说明不能用作交付证明                               | `progress_closures_reopening`                                  |
| 14  | 查询上线和回滚                                                             | 显示提交者记录的生产部署说明并提示核实，新增回滚评论后优先展示回滚              | 不将评论提升为独立发布凭证，该查询未接入实际部署平台                                 | `reported_release_do_not_escape`                               |
| 15  | 查询截止日期的改动                                                         | 变更记录从 2026-11-01 改至 2026-11-03，返回对应活动 ID                          | 卡片归档、转草稿或项目归档后无命中                                                   | `card_state_activity`                                          |
| 16  | 查询工时及本人日报                                                         | 读取已登记的 135 分钟。只有发信记录时提示缺少正文，带原文的测试记录命中本人日报 | 实际邮件任务没有留存正文，不能重建历史日报。其他收件人和降级访客均无权获取           | `worklog_and_report`                                           |
| 17  | 页面转私有或项目成员被移除                                                 | 模型前与返回前都按当前权限核验，失权拒绝响应                                    | 预发送校验失败时不调用模型，响应不含原资料                                           | `visibility or live_access_revocation or validation_exception` |
| 18  | 草稿过期、成员降级、更新删除旧词条                                         | 预览限未过期的上传者，已发布应用按稳定 ID 打开最新版本                          | 失权后不能再预览或发布，删除的旧词条返回 404，不静默跳到其他位置                     | `expired_preview or workspace_downgrade or failed_update`      |
| 19  | 查看分配给我、最近阅读与知识更新                                           | 首页按用户列出工作项和已访问内容，发布时间与阅读时间各自排序                    | 预览不会留痕，其他用户的访问不混入，失权后不再展示，每组最多 6 条                    | `test_home_`                                                   |
| 20  | 提供无效模型响应，或把指令嵌入资料正文                                     | 仅信任可验证的原文句子编号，异常时保留来源并提示核对                            | 无效编号、伪造链接、额外输出字段都没有进入答案，审计日志省略问题和私密内容           | `untrusted_text or token_audit_retains`                        |
| 21  | 把原版百科、视频复核手册和演示项目卡片放在同一项目环境，比较人工和自动复核 | 联合检索返回前后各 5 分钟和最近 30 秒。仅 Wiki 返回自动时长                     | 修正了标题相似的词条挤掉复核时长的问题。手册归档后不会把 55 秒的告警阈值当作复核时长 | `release_with_project_and_manual or duration_ranking`          |

## 读取范围和限制

- 只有明确提交查询才检索。默认 `scope=all`，`wiki` 限团队 Wiki，`project` 限有权访问的项目数据。可选 `project_id` 再限定项目。传入 `issue_id` 指明「这张卡」的上下文。纯检索使用 `generate=false`。
- 引用携带原始记录 ID、来源类型、时间及版本。普通文档优先复核唯一的 `data-id` 和文本校验值。锚点校验值仅用于阅读定位，访问权限由服务端实时判断。
- 默认按当前可见记录读取，不使用历史检索快照。精确卡号可先限制数据库选择范围，广义主题仍会遍历可读正文。没有对大规模项目做性能压测。
- 只引用可读内容中的文本，未下载附件，未抓取部署平台或邮件。工作项的关单说明、取消说明、状态变更、工时和普通评论分别标注。日报测试中的 `report_text` 为合成正文，现有邮件发送与留存行为未更改。
