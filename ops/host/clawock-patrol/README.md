# clawock-patrol 文档地图

这些文件的版本化源在仓库 `ops/host/clawock-patrol/`，用 `ops/host/install_patrol_assets.sh` 装到
`/root/tools/clawock-patrol/`（`--check` / `--rollback`）；supervisor `patrol.sh` 的源是 `ops/host/patrol.sh`，
单独安装。只在本机、不入库的：`steer.md`（kcn 的长期要求，`patrol.sh steer` 写）以及
`/root/logs/clawock-patrol/` 下的全部状态（ledger、drafts、rounds、快照）。

谁在什么时候读哪份：

| 文件 | 读者 | 时机 |
|---|---|---|
| `round-prompt.md` | 每轮模型 | 每轮注入（`patrol.sh render` 替换 `{{ROUND}}` `{{AXIS_TITLE}}` `{{AXIS_BODY}}` `{{HEAD}}` `{{STEER}}`） |
| `closed-lessons.md` | 每轮模型 | 开工必读的十类核对清单；编号被 `gate_issue.py` 的拒绝信息引用，改编号要同步 |
| `hunting-patterns.md` | 每轮模型 | 开工必读：修掉的 issue 反复出在哪八类地方、每类的探针；recent 轮的修复兄弟项核查 |
| `closed-lessons-examples.md` | 模型 | 按需：写「对照已关」或拿不准时 |
| `investigation-guide.md` | 模型 | 按需：调查卡住、判断值不值得提 |
| `issue-format.md` | 模型 | 准备提报时：草稿格式、闸规则、拒绝后怎么办 |
| `axes.tsv` / `rotation` / `surfaces.json` | supervisor / 闸 | 每轮读取，改了不用重启 |
| `gate_issue.py` / `file_issue.sh` | 模型经 `file_issue.sh` 调用 | 提报时；唯一的开 issue 路径 |
| `triage.py` | 闸 | 提报时：分级、标签、去向（单独 issue / 补充到同根因 issue / 汇总） |
| `filing.py` | 闸；supervisor 每轮结束后 `flush-digest` | 打标签、合成汇总 issue、Telegram 一行；`ensure-labels` / `backfill` 手动用 |
| `patrol_intel.py` | supervisor | 每轮派发前 `brief` 生成 prompt 的「反馈与提报」并写 `feedback.json`；轮次结束 `round-yield` 写进 `rounds.tsv` |
| `peers.json` | peers 轮的模型 | 开源同类对标的候选清单（手维护，闸另核来源仓库仍活跃） |
| `issue-context.py` / `codemap.sh` / `build_codemap.py` | 模型 | 开工时查 open issue、代码地图 |
| `clawock-patrol.service` | systemd | 改了要 `systemctl daemon-reload`，安装脚本不替你做 |

让路与安装：仓库 `ops/host/README.md` § Patrol supervisor。

## 分级与路由（2026-10-01）

闸保证一条发现**是真的**；`triage.py` 标明严重度和领域，并与已有同根因 issue 去重。
提报数量不限：不按每轮、24 小时、每周或 issue 总数压制发现，P3 也正常提报（kcn 2026-10-11：「还是可以开，
只不过说要提高有价值 issues 的比例」）。P3 多一条证据要求：`代价:` 一行说清不修会怎样；没有这行的闸回 `CANDIDATE`，
退回 ledger 候选（`rounds.tsv` 记 `+N candidate`），补上再交就开。

- **分级**：草稿写 `## 分级`（严重度 / 领域 / 类型 / 关联），缺了按标题推断。闸只降不拒：P0/P1 必须拿今天的真实产物
  作证，文档与纯样式压到 P3，基础设施面最高 P2；14 天内被关成误报的不少于修掉的类别（至少 3 条），其 P2 压到 P3，
  P0/P1 不受反馈回路影响。规则表在 `issue-format.md`。
- **去向**：P0–P3 都单独开 issue（P3 须带 `代价:`，否则退回候选）；`关联:` 指向 open issue 或与 14 天内 open 的巡检 issue
  同一「文件 + 函数 + 领域」时，作为补充评论挂过去（Sentry 式指纹）。取消数量限制前留下的
  `/root/logs/clawock-patrol/digest/pending.jsonl` 下次收尾立即提报，不等条数或年龄。
- **标签**：`patrol`、`severity:P0–P3`、`area:*`、`kind:*`、`lens:<axis>`、`patrol:digest`，以及给关闭者用的
  `patrol:noise`。`filing.py ensure-labels` 建全套，`filing.py backfill` 给存量补标签。
- **反馈回路**：`patrol_intel.py brief` 每轮统计各范围 14 天内的修复/误报，列最近被判误报的 issue，
  把被关成 not planned / `patrol:noise` 不少于修掉的「领域/类型」写进 `feedback.json`，闸据此降权；recent 轮另附
  「回归观察」：窗口内非运行时、非 tests/ 编辑碰过的、已修 issue 引用的文件，连同那条 issue 当时的判据（`regress/<N>.sh`）。
  判据首选草稿里的 `GREEN-CHECK`（修复后的正向守卫，必须 exit 0）；没有时才用 `RED-CHECK`，并把它当「当时的复现」，
  红不等于新回归。`RED-CHECK` 若断言的是已发布历史（如 `memory/2026-10-21-pre-open.md`），修完仍会红，不能当守卫。
  `regress/state.json` 是主机本地的裁定账本：`tracked` = 已有 open 的回归 issue，暂不重复提；`suppressed` = 已有 issue
  按 not planned/误报关闭，同一判据不再提；`fixed` 清掉裁定（修复后应恢复正向守卫）；`reset` 清裁定并把观察起点推到当下
  （防止旧 issue 立刻又把判据压回去）。手工入口：`patrol_intel.py regress-verdict <源 issue> suppressed --issue <回归 issue>
  --reason ...`、`regress-status`、`regress-refresh <N>`（从草稿重写脚本）。脚本头带源草稿、digest、生成时刻与裁定命令；
  `gate_issue.py` 会拒绝把已 `suppressed` 的 RED-CHECK 再提一次。`#3134`/`#3490` 是这套账本的第一个案例：
  2026-10-21 已发布简报按仓库立场不改写，`cb5ef45f9` 的前向守卫在 `tests/test_trim_dominance.py`，原始 RED-CHECK 永远红。
- **peers 轮**：每天一轮读 `peers.json` 里的开源同类项目，只能提 `类型: feature` 的提案（最高 P2，数量不限），
  闸核来源仓库仍活跃、痛点 #N 真实存在、不越产品边界。
- **关闭巡检 issue 的人**：不成立或不值得修，请以 not planned 关闭或加 `patrol:noise`，这是反馈回路唯一的输入。

旧 `priority:P1–P3` 是竞品提案的实现优先级，不能按同号直接转换为缺陷严重度。现行 issue 使用
`severity:`；退役旧标签时先保留标签描述及关联 issue 的归档，再移除旧标签，已有严重度保持原值。

提报到 GitHub 的第三方引用由 `github_text.py` 强制清理并验证，覆盖标题、正文、评论及旧汇总。
项目名用纯文本，借鉴机制用自己的话说明；外部链接只留在仓库文档/peers.json，来源活跃核验仍在私下进行。

## 产出质量怎么量（2026-10-11）

目标是提高真金（钱/仓位/决策数字错、成品没发、闸假绿/假红）在提报里的比例，不是减少 issue。三个读数都从
`gh issue list --label patrol` 和 `rounds.tsv` 算，基线是 10-01..10-11：

| 读数 | 怎么算 | 基线 | 目标 |
|---|---|---|---|
| **P0+P1 每完成轮（硬闸）** | `severity:P0,P1` 条数 / `rounds.tsv` 里 ok、unverified 的轮数 | 0.16（38/235） | **不低于 0.16** |
| 新 issue 里 P3 占比 | 按创建日，`severity:P3` / 全部 | 30%（119/400） | 低于 10% |
| P0–P2 被关成误报 | 已关的 P0–P2 里 not planned 或 `patrol:noise` 的占比 | 10-01..06 9%，10-07..11 24% | 不高于 10% |

第一行是硬闸：任何对 prompt、闸、轮换表或模型池的改动，如果让它掉到 0.16 以下，就算 P3 占比达标也算失败，撤回。
P3 占比要靠分子变大（更多 P0/P1）和 P3 自己带上代价来降，不能靠不提。

分母的口径：「完成轮」是 supervisor 记成 ok/unverified 的轮次，不管是哪个模型收尾、它接手时前面失败过几次。
所以空壳轮（排在池尾的模型接手一个已经卡死多次的会话，报 DONE 而一条没提）会把这个数往下拉：10-10..10-11 的 31 个
完成轮里 14 轮是当时排第 6 的模型收尾的、12 轮空手，那两天的读数 0.10（3/31）里去掉这 14 轮是 0.12（2/17）。
读数变差时先按 `result.env` 的 `MODEL_USED` 和 `ATTEMPTS` 拆开看，再怀疑 prompt。模型池的顺序与依据在
`ops/host/agent-dispatch/opencode-fallback-models`。

## 免费模型自动选择（2026-10-16）

kcn 已允许未有 patrol 战绩/未通过工具探针的免费候选入选，并要求自动发现和选择。
`opencode-fallback-models` 现在是 reviewed 种子优先级；实际每轮由
`agent-dispatch/audit-free-pool.py` 的新鲜价格/在册证据和 `select-free-models.py` 产生，
每轮任务目录保存 `free-pool-selection.json` 解释次序。选择器按最近 7 天 `run.log` 的
`ok`/`rate_limited` 次数调整种子顺序（至少 3 次才移动，平局回种子顺序），只反映可用性，
不按输出质量换模型。新候选可自动占一个轮换探索位，不改 immutable 种子、不让机器人代开/合并 PR。
巡检自动模式还可保留一名近 7 天实际应答过的合规候选，替换末尾一名至少 3 次限流且无成功的备用种子。
首选、轮换位、池大小及显式选模不变。工具探测成功不计入应答。
下架、正价格或过期证据会阻止下一次推理；
五项硬退役名单不因 refresh_live 或候选恢复而解锁。详见 `ops/host/README.md` 的自动选择规则。

上述质量指标继续按实际完成模型记录，不是新候选准入前置条件；探针成功也不是质量战绩。
运行时仍不按输出质量换模型。诊断探针只在白天、空闲的 OpenCode slot 中有界执行，
限流/timeout 会降低探测频率，不永久封禁。审计/选择/探针不消费区域轮转槽。

保存回归脚本前先核 bash 语法和静态 `python3 -c` payload（按 shell 引号还原）；
无法解析的判据记为 `broken`，同 digest 不重复发出。heredoc/动态展开由执行时闸检查；
Python 的 SyntaxError/IndentationError/TabError 即使没有 Traceback 也拒收；解释器前缀诊断（缺模块、缺文件、非法选项等）同样拒收。静态语法核验识别版本化解释器及 `-c` 前的选项，不把脚本参数里的 `-c` 当成代码。
`regress-verdict <N> broken --reason ...` 可隔离已存的坏判据；修正文案后 digest 改变才重启检查。

## GitHub 发布身份

通过闸的提报、同根因补充评论和历史汇总由主机的 gh 向 master 派发
[Clawock patrol](../../../.github/workflows/patrol-publish.yml)。派发者仍是仓库所有者。
工作流只向本仓库申请 issues 写权限，不检出代码，使用 GitHub 临时签发的
token 以共享的 `github-actions[bot]` 发布，正文附运行链接。只传可公开的已清洗内容。
轮次仍只能走 file_issue.sh，不提交代码、评审或合并 PR。标签维护和历史回填是
管理员单独执行的操作。Actions token 写入通常不会再次触发 issue 事件工作流。

权限边界说明：`issues: write` 最小权限仅作用于 GitHub Actions 工作流端；主机侧派发
`workflow_dispatch` 与读取快照仍复用当前宿主的 `gh` 所有者凭据，巡检的只读边界目前由
prompt、提报闸与 `mandate.json`（拒绝 `live.refresh` / `gateway.restart`）共同约束，
并非操作系统或独立细粒度 PAT 隔离。

主机按作者和随机回执核对 URL（建单与评论均按派发前 `since` 分页查询，避免漏掉第二页以后的回执），
并在派发前写入 `/root/logs/clawock-patrol/filed/pending/<hash>.json` 防重锁：若上次
Actions 排队超时，重试会先核对旧回执是否已落帖，未确认前拒绝重复派发。失败时先查 Actions
和目标讨论，确认没有落帖后再清理对应 pending 文件重试。Actions 停用或输入超 60KB UTF-8
字节时，管理员可单次用 `PATROL_PUBLISHER=personal ./file_issue.sh <draft.md>` 以当前 gh
账号经原闸发布（自动补齐缺失标签并在标签异常时降级裸建）。不要在轮次中自动降级。管理员可向
工作流传入固定值 `smoke` 测试开单、评论和关闭。历史汇总遇到不确定结果会保留
`digest/pending.publishing`。管理员核对运行结果并处理待发队列后再移除此标记。

## 历史待核区间（recent-backlog）

`recent-since` 缺失且 `rounds.tsv` 中上次完整 `recent` 早于默认窗口起点时，
`patrol_intel.py` 会把待核区间持久化到 `/root/logs/clawock-patrol/recent-backlog.tsv`，
不因后续 `recent` 轮写入 `recent-since` 而自动消失。若收尾保存失败，主管进程会记录告警，保留原轮次和游标，退避后重试，成功前不登记本轮完成。仅在实际审完一段后才推进或清空：
`patrol_intel.py recent-backlog status|advance|clear`。


积压期间主管把 44 槽中的第 7、11、30 槽临时转给 recent（10 → 13），保留重试轴，
区间清空后恢复。自定义 PATROL_ROTATION 不参与。
每个 recent 轮先分配最早区间内按 first-parent 正序的 5 个提交（末批可少于 5）。
若整批增删合计不超过 1500 行且无二进制差异，可扩至 8 个。回执无效后退回 5 个，
直到一批完整通过。回滚前先让已派出的扩展批次收尾，旧版只识别固定批次。
recent-plan-轮号.json 固定本轮 HEAD 和批次。recent-review-*.json 保存整段 SHA 序列、
逐项路径和核查结论、轮次与连续停滞数。只有未被打断的 ok/DONE 且每项都能匹配
git 改动路径才整批推进。重复接管按任务 ID 去重。原 TSV 到最后一批才移除对应区间。
用 patrol.sh status 看进度和下个 SHA，连续两轮停滞检查回执格式和阻塞原因。
advance/clear 只供维护者核对证据后的手工修复。路径校验无法替代对结论的抽查。

### 从已修问题更新复查方法

每次 brief 从最近 400 条巡检 issue 中取 2026-12-31 UTC 起关闭、有 created.tsv 记录的
非噪声、非汇总修复。pending-lessons.json 保留未归纳的编号，翻出查询窗口也保留。
维护者处理修复 PR 时核对关闭原因、合并 diff 和回归测试，按根因合并，在
closed-lessons.md 写入 #编号、反例与验证动作，走 PR 和安装校验。下次 brief 按编号
销账，重开或改判噪声的条目从待办移除。巡检只读，不能自行写规则或提交代码。

规划历史批次时核对 HEAD 的第一父链是否走到真实根提交。共享仓库中其他分支的浅边界不影响该链。
若该链本身被截断，保留区间和槽位，禁止用不完整历史生成清单。派发前连续两次规划失败会告警，
`patrol.sh status` 显示 recent plan failures，下一次规划成功后清零。此计数与派发后的停滞轮数分开。
