# ADR-0001：以“规格契约流水线”为条件性主线，吸收变更保护与指纹证据

- 状态：Accepted（条件性方向选择，不是“方案已通过验收”）
- 日期：2026-12-25
- 决策者：lead（主控），依据 red-team 独立评分与五份方案全文
- 关联：`research/options/A..E`、`research/evaluation/SCORES.md`、`team/red-team-options.md`、`team/BRIEF.md`

## 1. 背景

用户要求从 OpenSpec、Spec Kit、Superpowers 的职责差异出发，给出五套不同的融合方案并择优，然后做出一版并完成三轮迭代。五名架构师各自独立撰稿后，red-team 在**未修改预注册 RUBRIC** 的前提下独立评分（设计级，全部为 E1 纸面证据）：

| 排名 | 方案 | 原始 R | 折后 A ± U | 距 45 入围线 |
|---:|---|---:|---:|---:|
| 1 | A 规格契约流水线 | 59.2 | **44.4 ± 12.0** | −0.60 |
| 2 | B 变更图谱 | 58.2 | 43.7 ± 12.0 | −1.35 |
| 3 | C 验证内核 | 57.0 | 42.8 ± 12.0 | −2.25 |
| 4 | E 风险自适应双轨 | 56.0 | 42.0 ± 12.0 | −3.00 |
| 5 | D 协议与适配器联邦 | 55.8 | 41.9 ± 12.0 | −3.15 |

五案 G1–G5 均为**设计级**通过，但全部低于 45 分预注册提案入围线；A 与 B 的差距 0.75 远小于不确定度阈值 16.97，**没有统计/证据意义上的显著领先，也没有正式入围者或“通过”者**。按 RUBRIC，低于线只能作改进参考，规则允许的最大肯定为“相对最优／条件性候选”。用户又明确要求选出一套并实现，因此主控做出**有条件的工程选择**，而不是伪装成规则意义上的“获胜”。

## 2. 决策

**以 A《规格契约流水线》为 v0.1 的条件性主线**，并只吸收经主控判断能直接降低 A 最大风险的其他案机制：

1. **A 主骨架**：一个变更 = 一份带 Why/备选/风险/回滚的修订案；规格带稳定编号；任务引用需求；验证门以退出码、输出摘要和输入指纹形成证据；非作者评审；原子归档并记录前后规格哈希与证据清单。
2. **B 的 Brownfield 保护**：每个变更保存 capability 基线哈希；规范在并发期间变化则 `check`/`archive` 拒绝（stale baseline），必须显式 `rebase --reason` 并重新检查。归档写不可变审计清单（合并前后哈希、artifact 哈希）。v0.1 **不**采用事件账本、逐 REQ 三方合并、图数据库或自动 revert。
3. **C 的证据新鲜度**：证据绑定由规格、提案、设计、门禁定义和整棵源码树计算的指纹；任何相关输入变化，旧证据与评审自动失效；门运行期间工作区改变则该次证明失败。v0.1 **不**实现 RED/GREEN 同 oracle 哈希、变异探针或封存契约（列入迭代评估）。
4. **E 的风险分级**：用三条可解释轨道（light/standard/deep）缩放设计文档、备选说明与评审强度；所有轨道共享同一状态机、证据语义和归档安全。v0.1 **不**实现自动风险路由器、聚合棘轮或人工降档检测器；轨道是写入 manifest 的显式责任。
5. **D 的工具中立与技能单一源**：核心只依赖 Python 3.11+ 标准库；产物是开放的 Markdown + JSON；提供一份技能正文与薄适配（Claude/Codex/Cursor/通用 AGENTS.md），不绑定 LLM，不复制 49 个集成矩阵，不实现多后端协议。

### 2.1 为什么不是 B / C / D / E

- **B**：变更图谱/事件账本对并发、重放很强，但认知负担与实现量更高；A 的 D4 更高、v0.1 更收敛。B 的基线/CAS 与不可变审计已吸收，足以覆盖 v0.1 的主要并发风险。
- **C**：RED/GREEN 同 oracle 与变异探针是验证设计的最高峰，但没有解决“轻路径、归档恢复、首版范围”三件事；把输入指纹和新鲜度吸收后，探测与变异留作迭代候选。
- **D**：最开放，但 v0.1 只有 manual 后端，联邦价值后置，无法满足首版端到端可复跑；其工具中立精神已由 A 标准库/开放格式实现。
- **E**：轻量体验最好，但 v0.1 三轨 13 命令与聚合棘轮超出交付预算，且合并/回滚弱；只采纳低成本的三轨政策。

## 3. 与方案 A 原始文本的偏差（诚实记录）

方案 A 的提案使用 `spec/`、`.spechelix/` 双路径、TOML、`approve` 哈希锁、归档重跑所有 Verify、`Touch` 范围与 `doctor --repair` 等更重机制。v0.1 的实现是 A 的**精简纵切**，为控制首版交付风险做了以下偏差：

- 统一存储到 `.spechelix/`（单一权威源），使用 Markdown + JSON，不混用 `spec/` 与 `.spechelix/`。
- 持久工件为 proposal/design/delta/tasks/gates/evidence/review/archive manifest；需求 ID 形如 `FR-001`、验收 `AC-001.1`，而非 A 草案的 `R-<CAP>-###`。
- 用 `check` 的派生阶段（draft→specified→planned→in_progress→implemented→verified）替代单独 `approve` 命令；v0.1 没有批准哈希锁或撤回命令。
- v0.1 的 `archive` 先通过当前证据门再合并，**尚未**重新执行所有 Verify 类命令；代码/规格变化会使证据 stale，但本地静止旧证据仍可能在归档时被接受。**这是迭代一必须关闭的高风险缺口。**
- `gates.json` 使用 shell 命令字符串以兼容跨平台项目脚本；未实现 argv-only/no-shell/环境白名单。边界写入安全文档，并在迭代一评估收紧。
- 无 `Touch` 范围白名单、无自动修复事务日志、无撤销/自动 revert、无上游导入器；回滚依赖 `archive` 对受控失败的内存回滚与 Git。
- 因此本 ADR 只确认**方向与 v0.1 范围**；RUBRIC 的方案 A 分数不自动继承到实现，必须按首版验收重新评审。

## 4. 首版必须验证的五个高风险假设（来自 red-team）

| # | 假设 | 首版/迭代验证方式 |
|---|---|---|
| H1 | 独立门真能拦住失败、伪完成、自审与改后旧证据 | 负例注入：失败门、作者自审、证明后改源码、并发冲突、归档拒绝；独立复跑退出码与状态 |
| H2 | 输入指纹无漏绑、不过度误伤、成本可接受 | 源码/提案/设计/delta/gates/规范变化使证据 stale；任务勾选/证据文件/忽略产物不误伤；记录耗时 |
| H3 | Brownfield 基线与失败恢复成立 | 双变更并发→stale→rebase/冲突；模拟归档中途失败验证回滚；`doctor` 检出篡改 |
| H4 | 轻路径可用且独立评审现实可行 | 三条轨道端到端示例，记录命令数、手改数；CLI 错误信息给出下一步 |
| H5 | 首版在承诺范围内可交付并抵御过度宣称 | 可复跑测试/构建/示例日志；每次迭代红队复核；最终报告明确未达“世界级”证据标准的部分 |

## 5. 后果

- **正面**：范围清晰、可快速得到 E2/E3 证据；变更/证据/归档安全形成真正的闭环，轻/标准/重三种场景有明确路径。
- **负面**：v0.1 不是完整 A，尤其归档不重跑是已知缺口；D6（上游导入/扩展契约）仍弱；测试有效性、多成员身份真实性与全仓指纹性能尚未被证明。
- **复审触发**：任一 H1–H5 被证伪，或迭代后仍低于首版 A≥60/三轮 A≥70 里程碑，则不得宣称框架验收通过；应下调评分、公开缺口并调整下一步。

## 6. 证据指针

- 五案原文：`research/options/A-spec-contract-pipeline.md` 等
- 独立评分：`research/evaluation/SCORES.md`、`research/evaluation/scorecard.json`
- 红队建议：`team/red-team-options.md`
- 预注册量表：`research/evaluation/RUBRIC.md` v1.0
- 首版实测与迭代：`docs/iterations/`、`research/evaluation/`（后续红队复评）

## 7. 迭代一后的实施更新（2026-12-26）

首版 red-team 独立评审（commit `4cb013c`）判定 **未通过**：A=65.8±4.5 达到数值线，但 G2（全 skip 门禁仍通过）、G4（同变更并发写丢更新）未过，另有 doctor 元数据/漂移检测不足、自审大小写变体、超时未及时杀子进程树等发现。迭代一按 `docs/iterations/01-brainstorm.md` 的取舍实现 v0.2.0：

- **已关闭** ADR 中记录的“archive 不重跑”缺口：归档持锁在当前树重跑全部 gates，并重验结构化报告；失败则规范不变。
- **已关闭** 同变更并发写缺口：本地 `O_EXCL` 单写锁 + 冲突显式报错 + doctor 遗留锁提示；40 线程测试无静默丢更新。
- **已补齐** B 的 Brownfield 发现：基线快照、rebase 重叠检测与逐条显式接受、rebase 后旧证据/评审 stale；取代 v0.1 “只换 baseline 哈希”的做法。
- **已修复** 全 skip/零测试通过问题：gates schema 2 强制结构化报告；纯退出码不再被接受。v0.1 活跃变更需按 docs/usage.md 升级 gates 并重证；历史归档仍可读。
- **已修复** 自审 trim/casefold 绕过、归档元数据/规范漂移审计、timeout 进程树回收、嵌套工作区指纹与 README 过度表述。

本 ADR 的“条件性主线”性质不变：是否达到首版/本轮验收门槛，以 red-team 基于 v0.2 证据的独立复评为准；本文不自行宣布通过。

## 8. 迭代二后的实施更新（2026-12-26）

迭代一 red-team 独立复评（对象 commit `6956e4d`）判定 **仍未通过**：A=67.3±4.5（较首版 +1.5、数值高于 60），但硬门槛 G4 未过。B1/B2/B3/I1–I4 关闭，M1 基本关闭；新增阻断 **B4**（不同变更并发 archive 同一能力可丢需求且 doctor 报 OK）及重要发现 **I5**（宽松 JUnit 可被不一致汇总/错误根名/隐藏 testcase 骗过）、**I6**（doctor 未校验 archived_at/acceptance_covered/evidence_digest/generator_version/archive_reverification）、**I7**（只改 evidence 的 passed/result 不改报告即可通过 check）与次要 **M2**（覆盖率数字 85.03 vs 85.00）。

迭代二按 `docs/iterations/02-brainstorm.md` 取舍实现 v0.3.0：

- **B4 已修复**：archive 增加工作区级 `.spechelix/locks/archive.lock` 串行化不同变更；合并、`specs_before` 与写前 CAS 使用同一规范快照；失败方得到明确冲突错误并须重新 check/rebase；`specs_before` 不再取自合并后的第二次读取。
- **I5 已修复**：JUnit XML 根/容器/直接 testcase/汇总属性严格校验；**I7 已修复**：check 重解析报告并与 evidence 记录计数比对；**I6 已修复**：doctor 固定 manifest 字段集并校验 archived_at、acceptance_covered、evidence_digest、archive_reverification 与归档证据（不再写 generator_version，旧 v0.1 归档兼容）；**M2 已修复**：统一 85.00%。
- **架构性补强（一致同意，非阻断）**：结构化 review findings 跨指纹闭环（仅原评审人在新指纹 resolve；open blocker/major 阻断）；light 契约地板（不得 REMOVE 需求/改既有 AC；仅文案且 AC 逐字不变仍可 light；可选 `sensitive_capabilities` 硬 floor）；轨道只升不降 + `retrack` 审计；deep 独立/对抗 pass 必须来自不同归一化评审人键。
- **明确延后**：RED→GREEN 同 oracle、撤实现反证、变异探针、oracle/测试冻结签核、身份签名、上游导入器/schema 迁移器/UI；不扩平台。

条件性主线与最终门槛仍以 red-team 对 v0.3 证据的独立复评为准；本文不自行宣布通过。
