# SpecHelix 最终报告：把 OpenSpec、GitHub Spec Kit 与 Superpowers 合成一条可审计的交付链

> 版本：v0.4.0（首版 + 三轮迭代完成）。日期：2026-12-26（Asia/Shanghai）。  
> 一句话：**SpecHelix 是一套零运行时依赖、仓库原生、离线可用的 SDD 控制平面**：把“想清楚（Superpowers 式意图/备选/验收）—管规格与变更（OpenSpec 式 delta/归档）—管完整流程（Spec Kit 式宪章/规格/计划/任务）”统一到 `.spechelix/` 单一权威源，并用确定性的指纹、结构化门禁证据、独立评审/发现闭环与归档审计补上提示词框架缺失的执行层。  
> 准确边界：**这是可运行、可审计、经过多轮红队攻击并持续修复的工程基线，不是已认证的“世界级/行业第一”**。首版、迭代一、迭代二红队复评均判未通过；v0.4.0 最终复评第一轮仍判未通过（A=74.1，G5 未过：I10 新归档可被重标记为 legacy v0.2 形状；M6/M7 次要）。I10/M6/M7 修复后，**最终重评（对象 05b767d）判定通过最终验收**：A=74.1±4.5（R=76.6，较首版 +8.3），**G1–G5 全部通过**，I10 关闭、M6/M7 解决。验收通过是工程基线门槛结论，不等于“世界级”、外部采用或独立人类审计；外部采用与行业对照仍不存在。

## 1. 用户要什么，我们交付了什么

| 用户要求 | 交付 |
|---|---|
| 以 OpenSpec + GitHub Spec Kit + Superpowers 为基础，结合三张课程截图 | 上游仓库逐项核验（commit/版本/真实机制/纠偏），[截图分析](00-screenshot-analysis.md)、[上游综合](../research/SYNTHESIS.md)、[兼容与归属](compatibility.md)；课程营销数字未直接当作承诺 |
| 调用 10 个智能体 | 主控 + 10 名队友：4 研究、5 方案架构、1 独立红队；分工见 [CONTRIBUTORS.md](../CONTRIBUTORS.md) |
| 5 套不同 SDD 框架方案并选最优 | A–E 五案全文在 [research/options](../research/options/)，预注册量表与红队独立评分见 [SCORES.md](../research/evaluation/SCORES.md)；决策记录 [ADR-0001](decisions/0001-select-spec-contract-pipeline.md) |
| 在 GitHub 搜索更多 SDD 框架 | [landscape.md](../research/upstream/landscape.md)：BMAD、SpecAtlas、Specstride、Kiro、agent-os、cc-sdd 等；差异化聚焦“证据随输入过期、可执行的确定性内核、findings 闭环” |
| 可支撑世界级开发与代码维护 | 提供可安装 CLI、零第三方运行时依赖、单一状态源、严格门禁、并发/归档安全、真实 Brownfield 示例与三轮红队攻击修复；**不宣称已经达到“世界级”** |
| 做第一版后完成三次迭代，每次总结思考并头脑风暴 | v0.1 首版 → v0.2 迭代一 → v0.3 迭代二 → v0.4 迭代三；每轮均有 `brainstorm`/`result` 文档、反思、真实代码/测试/独立红队复评；失败记录完整保留 |

## 2. 三张截图与上游真相（为什么不能照抄）

课程截图把三者概括为“OpenSpec 最轻/管变更、Spec Kit 最完整/管流程、Superpowers 最自动/管质量”。团队按默认分支源码核验后的要点（采集日 2026-12-25，详见各上游报告）：

- **OpenSpec**（`Fission-AI/OpenSpec` main `4f1cfc7`，v2.4.2，MIT）：已转为技能驱动；`archive` 的确定性 delta 合并/归档是真实优势；课程所称 `/verify` 三维验证实际是**可选 LLM 提示技能**，不跑测试、不落证据、不阻断归档；无稳定需求 ID/测试反链；截图中的部分命令/star 已过时。
- **GitHub Spec Kit**（`github/spec-kit` main `571736d`，发布 v1.5.1，MIT）：确有宪章→规格→计划→任务→实现分层、模板/脚本/集成；已远超截图的“四步”，但质量门大量依赖提示词/Agent 自评自勾，没有归档证据闭环；41 个具名集成不等于 41 个等价行为。
- **Superpowers**（`obra/superpowers` main `522986d`，v7.1.0，MIT）：brainstorming、备选比较、计划、TDD Iron Law、独立评审、完成前现跑等工程纪律很有价值；但除 SessionStart 注入外绝大多数是提示词/报告约束，task-done 只查 exit code，没有 BDD/Gherkin 内置；“自动 TDD”不是机制强制执行。
- **生态**：BMAD、SpecAtlas、Specstride、Kiro、agent-os、cc-sdd 等各有侧重；我们的明确差异化是**“证据绑定输入指纹并自动过期 + 确定性的可执行门禁 + 归档/并发完整性 + 结构化 findings 闭环”**，而非再做一个更庞大的提示词/角色市场。

## 3. 五套方案、评分与选择

| 方案 | 核心思想 | 红队预注册量表设计评分（均值±U） |
|---|---|---|
| A《规格契约流水线》 | 单一状态机 + 稳定 ID/AC + delta 归档 + 确定性证据门 + 三轨 | **44.4±12.0**（最高，但仍低于 45 分入围线，仅二者之一条件性主线） |
| B《变更图/基线与审计》 | Brownfield 基线快照、rebase 重叠、审计链 | 43.7 |
| C《验证内核》 | 证据过期、结构化报告、反证/RED 方向 | 42.8 |
| D《协议/联邦》 | 工具中立、协议化适配 | 41.9 |
| E《风险自适应》 | 三轨/强度随风险自适应 | 42.0 |

- 预注册门槛 45；A 亦未达到，因此 ADR-0001 只把 A 作为**条件性主线**并记录偏差，吸收 B 的 baseline/rebase、C 的输入指纹/证据、E 的三轨、D 的工具中立；不以设计分数替代实现验收。
- 后续三轮实现均按独立红队**实现级**评分重新验收：v0.1 A=65.8（未通过，G2/G4）→ v0.2 A=67.3（未通过，G4；B4）→ v0.3 A=71.2（未通过，G5；B5/I5b/I8）。详细理由见各报告，不删失败。

## 4. SpecHelix 架构与能力（v0.4.0）

- **唯一权威源 `.spechelix/`**：`constitution.md`、`specs/<capability>/spec.md`、`changes/<id>/`（proposal/design、delta specs、tasks、gates、baseline、evidence/reviews）、`archive/`、配置与 Agent 技能。
- **稳定语法**：`### FR-001 title`、`#### AC-001.1 title` + Given/When/Then + MUST/SHALL；delta `ADDED/MODIFIED/REMOVED`；MODIFIED 全量替换、REMOVED 需理由；任务引用 `[FR-001]`；全局唯一 ID。
- **三轨**：light / standard / deep；v0.4 light **只能 ADDED 新需求**，任何既有需求 MODIFY/REMOVE 或命中 `sensitive_capabilities` 必须 `retrack` 升档；standard 需非作者独立 pass；deep 另需对抗 pass 且必须由不同评审人记录。
- **确定性内核（零 LLM/网络/第三方运行时依赖）**：`init/new/status/next/check/prove/review/task/trace/archive/rebase/retrack/doctor`。
- **验证与证据**：gates schema 2；严格 JUnit XML 或 `spechelix-json`；`prove` 删除旧报告后现跑，校验退出码、计数、报告哈希；`check` 重解析报告并核对 evidence；输入指纹（源码/规格/工件/gates/基线/轨道）变化使证据与评审 stale。
- **评审与 findings**：作者不能自评（trim/casefold）；`changes-requested` 阻断；结构化 findings（blocker/major/minor），open blocker/major 跨指纹保留，只有原评审人在改动后新指纹上 resolve；旧无 findings 记录兼容；minor 仅 warning。
- **Brownfield**：创建时保存规范基线快照；canonical 变动后 `baseline-stale`；`rebase` 检查 MODIFIED/REMOVED 重叠，逐 ID 显式 `--accept-overlap`，更新基线并使旧证据/评审 stale。
- **归档与并发**：变更级单写锁 + 工作区级 `archive.lock` 串行化不同变更归档；同一规范快照合并 + 写前 CAS；归档重跑全部门禁；受控失败回滚；manifest 记录前后哈希、artifact、evidence digest 与重跑记录；`doctor` 校验全字段/证据链/规范漂移（v0.1/v0.2 兼容、v0.2 legacy warning、在 v0.4 验证）。
- **Agent 技能层**：`.spechelix/skills/spechelix/SKILL.md` 与 `AGENTS.md` 托管块，薄适配 claude/codex/cursor/generic；只是提示层，真正门禁在 CLI/CI。
- **只读兼容体检**：`doctor --json` → `compatibility`（CLI/项目 generator、指纹策略、活跃 gates schema、旧 review 数、归档 policy 分布、legacy 数、unsupported items、推荐动作、notes）；不写文件、不迁移。

## 5. 三次迭代：做了什么、学到什么

| 轮次/版本 | 头脑风暴与取舍 | 实现/改动 | 独立复评结果与反思 |
|---|---|---|---|
| **首版 v0.1.0** | 五案评分→A 条件性主线；首版纵切 | 零依赖内核、三轨、delta、指纹、非作者评审、并发基线、归档回滚、75 测试 | 红队：**未通过**（A=65.8；G2 全 skip/零测试仍过、G4 同变更并发写丢更新；另有 I1–I4 等）。反思：自测全绿≠验收 |
| **迭代一 v0.2.0** `docs/iterations/01-*` | 30 候选→gates schema 2 报告、归档重跑、基线/rebase、锁、timeout 进程树、doctor、自审归一化；吸收首版红队 | 99 测试、85.00% 覆盖；证据/锁/归档重跑/审计落地 | 红队：**未通过**（A=67.3，+1.5；数值>60 但 G4 未过；旧 B1/B2/B3/I1–I4 关闭；新 B4 跨变更并发 archive 丢需求、I5 JUnit、I6/I7 审计、M2）。反思：只防同变更并发不够，跨变更共享规范需要工作区锁+CAS |
| **迭代二 v0.3.0** `docs/iterations/02-*` | 4 位队友 20 候选；findings 闭环、light 地板、轨道只升不降、deep 双评审人；红队报告到达后优先修 B4/I5/I6/I7/M2 | 123 测试、85.48%；归档全局锁+CAS、严格 JUnit、evidence 重解析、doctor 全字段、findings、retrack、deep 分离、fresh clone 修复 | 红队：**未通过**（A=71.2，+3.9、+5.4，数值达 70；**G5 未过**；B4/I5 原项/I6/I7/M2 关闭；新 B5 v0.2 归档兼容回归、I5b 隐藏 JUnit testcase、I8 light 语义反转、I9/M4）。反思：兼容与边界攻击不足；AC 不变不能保证语义不变；JUnit 白名单需递归结构；不要过早宣称“旧归档兼容” |
| **迭代三 v0.4.0** `docs/iterations/03-*` | 4 位队友 12 候选一致主张“只做发布收口+只读兼容体检”，不扩平台；红队报告到达后先修 B5/I5b/I8/I9/M4 | 修复 + `doctor.compatibility` + 发布证据/路线图/贡献者/最终报告/契约测试；本轮最终测试数与覆盖率见 §6 | **最终复评第一轮：未通过**（A=74.1，+2.9；G1–G4 通过，G5 未过：I10 legacy v0.2 判定可自我声明；M6 `at` 格式/M7 覆盖率精确值次要）。随后修复 I10（legacy 必须同时具备 `0.2.x` generator 且全部路径根相对；反例测试）、M6（at 须为 ISO-8601）、M7（说明覆盖率运行波动）。**最终重评：通过最终验收**（A=74.1±4.5，G1–G5 全过；I10 关闭；M6/M7 解决；残余边界见 §8） |

更细的每轮取舍、被拒方案、实现细节与自测日志分别见 `docs/iterations/01-brainstorm.md`、`01-result.md`、`02-brainstorm.md`、`02-result.md`、`03-brainstorm.md`、`03-result.md`；所有红队报告在 `research/evaluation/`。

## 6. 当前验证与证据

- 自测（主控，本地 Windows 3.12.10）：**141 项测试通过（主套件 136 + 文档契约 5，分两份原始日志）；总覆盖率 86.64%**（门槛 85%；本次日志运行值，不同运行在 86.6%–86.7% 间小幅波动，独立复评第一轮实测 86.66%–86.70%）；`ruff check src tests` 通过；`python -m build` 成功；clean venv wheel smoke `SpecHelix 0.4.0` + init/doctor/new；LedgerLite 13 项 unittest OK、doctor `ok:true`（0 active / 4 archived / 1 capability，v0.1 旧归档兼容，v0.2 真正旧归档 fixture 兼容）。
- 原始日志：[`iteration3-pytest.txt`](../research/evaluation/logs/iteration3-pytest.txt)、[`iteration3-docs.txt`](../research/evaluation/logs/iteration3-docs.txt)、`iteration3-ruff.txt`、`iteration3-build.txt`、`iteration3-wheel-smoke.txt`、`iteration3-example.txt`；历史日志 `iteration1-*`、`iteration2-*`、`baseline-*` 保留。
- 详细“主张→命令/日志/环境”映射见 [release-evidence.md](release-evidence.md)。
- **独立复评**：首版、迭代一、迭代二报告与最终复评第一轮（`final-red-team-review.md`）均判未通过，失败记录完整保留。I10/M6/M7 修复后，red-team **最终重评（对象 `05b767d`）判定通过最终验收**：A=74.1±4.5（R=76.6），较首版 +8.3，达到 A≥70/净升≥8，**G1–G5 全部复跑通过**；I10 关闭，M6/M7 解决。报告：`research/evaluation/final-red-team-rereview.md`（SHA256 前缀 `502ad52d8e0c8599`）、`final-rereview-scorecard.json`（前缀 `6f5c182e8e7d86cd`）。重评独立实测主套件 136 passed、86.68% 覆盖率；文档/提交日志为 136 passed/86.64% 并披露 86.6%–86.7% 运行波动。**主控自测不是独立验收；验收通过不等于世界级或外部认证。**

## 7. 团队与协作方式

- lead + 10 名智能体：4 研究（3 上游 + 1 生态）、5 方案架构（A–E）、1 红队；协作记录见 `team/BRIEF.md`、`CONTRIBUTORS.md`。
- 红队与实现分离，只写评审报告/评分卡，不修改生产代码；用真实脚本攻击并独立复跑。三轮红队共发现并推动关闭多类阻断/重要项：全 skip 门禁、并发写丢更新、归档不重跑、自审绕过、超时未杀进程树、嵌套指纹、跨变更并发归档丢需求、宽松 JUnit、evidence/报告不一致、doctor 归档审计缺口、v0.2 归档兼容回归、light 语义反转等。
- 过程反思：红队报告多次在迭代中到达，主控选择优先关闭已证实阻断而扩展当轮范围，这是正确的风险取舍，但也导致迭代二改动偏大；迭代三克制为发布收口，不引入半成品平台。也曾出现 Windows 下临时目录位于父级 Git 仓库导致测试极慢的工程摩擦，已记录于 release-evidence 复跑提示。

## 8. 诚实边界与路线图（未实现，不在验证声明内）

- **测试有效性未自动证明**：无 RED→GREEN 同 oracle、撤实现反证、变异探针、oracle 冻结签核；独立评审与 findings 只能补偿，不替代。
- **身份/抗篡改**：评审人/finding owner/deep 双评审人是本地归因字符串；换名可绕过；拥有全仓写权限者可一致重写全部本地哈希；强身份/抗篡改需受保护分支、CI 重跑、外部签名。
- **平台/迁移**：仅 Windows 3.12 本地实测；Linux/macOS/其他 Python 版本与远端 CI 未验证；无自动 schema 迁移器、无断电 WAL、无 `withdraw`、无上游 importer、无 UI、无语义风险分类器；light ADDED 初始误选仍靠作者/组织流程。
- 进入条件、必拦负例与代价见 [roadmap.md](roadmap.md)。

## 9. 快速开始

```powershell
python -m pip install -e .
spechelix init --project "My Project" --agent generic
spechelix new add-feature --title "Add feature" --track standard --capability core
# 填 proposal/design/delta/tasks/gates（schema 2 + 结构化报告）
spechelix prove add-feature --all
spechelix review add-feature --reviewer "Reviewer Name" --mode independent --verdict pass --notes "..."
spechelix check add-feature
spechelix archive add-feature
spechelix doctor --json
```

完整用法见 [usage.md](usage.md)；示例项目见 [examples/ledgerlite](../examples/ledgerlite/)；架构见 [architecture.md](architecture.md)；限制见 [limitations.md](limitations.md)。

## 10. 结论

SpecHelix 交付了一套**可运行、可复跑、可审计且诚实的 SDD 工程基线**：它把三家上游最有价值的思想落到确定性内核与证据闭环上，并通过三轮“头脑风暴→实现→红队攻击→修复→反思”持续发现并关闭真实漏洞。**最终重评（对象 05b767d）判定通过本任务最终验收**：A=74.1±4.5、G1–G5 全部通过、I10 关闭；首版/迭代一/迭代二/最终第一轮的“未通过”记录全部保留。它仍不是经外部认证的“世界级”产品：RED→GREEN、变异探针、oracle 冻结、自动迁移、真实身份签名、导入器/UI/断电恢复/跨平台验证等未实现或未验证（见 [roadmap.md](roadmap.md)）；验收通过只表示达到了预注册的工程基线门槛，不等于外部采用、独立人类审计或行业第一。
