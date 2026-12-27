# 上游机制映射、兼容边界与归属

> 采集日期：2026-12-25（Asia/Shanghai）。事实仅对下列提交/版本与采集时点负责；未运行上游安装、构建或 LLM 行为测试。完整证据与行号见 `research/upstream/` 与 `research/SYNTHESIS.md`。

## 1. 我们实际核验到的上游

| 项目 | 核验快照 | 许可证 | 真实机制（与本项目相关） | 截图/课程主张纠偏 |
|---|---|---|---|---|
| **OpenSpec**（Fission-AI） | `main` @ `4f1cfc7`（2026-12-25），`@fission-ai/openspec` **2.4.2**，Node ≥22.20 | MIT | v2 技能制（12 工作流技能 + 路由）；`validate/archive` 为确定性 TypeScript；archive 合并四类 delta（ADDED/MODIFIED/REMOVED/RENAMED）、原子移动与回滚；verify 是扩展档 LLM 提示技能，不跑测试、不落证据、不阻断归档；49 个工具配置；无稳定需求 ID/测试反链 | `/verify` 三维检查是 LLM 启发式且非默认；核心流程非固定三步；star 在采集日 **77,828**，约为截图的 2 倍；YC 归属未在仓库证实 |
| **GitHub Spec Kit** | `main` @ `571736d`（2026-12-22），发布 v1.5.1 / pyproject 1.5.2.dev0，Python ≥3.11 | MIT | 9 个 Agent 命令（constitution/specify/clarify/plan/checklist/tasks/analyze/implement/converge）；41 个具名集成 + generic/none；模板、脚手架与前置检查脚本；扩展/工作流引擎；质量门大量依赖 Agent 自评/自勾；无 archive | “四步”已过时；Constitution/规则是提示词层约束为主，脚本不解析 FR/SC/T；star 采集日 **156,911**，约截图 1.84 倍；41 集成≠已验证等价 |
| **Superpowers**（obra） | `main` @ `522986d`（2026-12-11），**v7.1.0** | MIT（部分第三方文档另有许可） | 15 个技能；brainstorming（2–3 备选、设计门）、writing-plans、TDD Iron Law、requesting-code-review、verification-before-completion、SDD（每任务新实现者 + 单评审员双裁定 + 最终全支评审，fix-loop 上限/Ruling）；唯一自动注入是 SessionStart hooks；task-done 只检查 exit code | “最自动/自动 TDD”实际为提示词 + 报告；无 BDD/Gherkin 内置；“6 个 Agent”过时（15 个产品/11 套原生适配）；运行时含 Node/Bash/JS/TS/Python |

这些事实与截图差异说明：**课程提供的是职责分层的直觉，不是可照抄的现状清单**。SpecHelix 因此不把任何上游命令/数字写成自己的保证，只吸收机制并补上确定性验证缺口。

## 2. 三家机制 → SpecHelix 落点

| 上游机制 | 我们吸收什么 | 落点 | 我们不做什么 |
|---|---|---|---|
| Superpowers：先澄清、比较 2–3 个真备选、精确计划、TDD 红绿、独立评审、完成前现跑 | 备选章节按轨道强制；AC 必须 Given/When/Then；任务切成可验证纵切；`prove` 必须现跑；standard/deep 强制非作者评审；deep 强制独立与对抗性 pass 由不同评审人记录 | `policy.py`、`evaluation.py`、`service.prove/review`、`SKILL.md` | 不声称“自动 TDD”；当前版本（v0.4）不强制记录 RED 阶段或同 oracle 哈希；不复制 Superpowers 长文/CoC/来源不明文档 |
| Spec Kit：宪章→规格→计划→任务→实现；稳定编号；clarify/analyze/converge 的意图 | 宪章文件与持续约束；提案/设计/任务/实现分层；需求/AC/任务编号引用与覆盖校验；错误提示与 `next`；单一模板源 | `templates`、`specs.py`、`evaluation.py`、`GLOSSARY.md` | 不复制 7.5 万行实现、11 个运行时依赖、41 集成矩阵或 Agent 自评质量门；不声称官方兼容 |
| OpenSpec：变更提案、delta ADDED/MODIFIED/REMOVED、全量替换、归档审计/并发保护 | change 目录 + delta 语义；MODIFIED 全量替换；REMOVED 需正文理由；归档写合并前后哈希与审计清单；基线冲突检测/rebase；归档工作区锁+CAS+原子写与回滚 | `specs.py`、`service.archive/rebase`、`fingerprint.py` | 不打包/调用其 CLI；当前版本（v0.4）不导入 RENAMED（用 REMOVE+ADD 新 ID 保持稳定身份）；不照搬 opt-out 遥测/自升级 |
| 生态（BMAD、SpecAtlas、Specstride、Kiro、cc-sdd 等） | 稳定验收 ID；证据必须绑定规格/输入树且自动过期；本地离线；不做大而全市场/自调参/遥测 | 指纹与证据、零依赖内核 | 不复制它们的代码或结构；详见 `research/upstream/landscape.md` |

## 3. 格式兼容矩阵（v0.4 实况）

| 上游格式/能力 | 现状 | 说明 |
|---|---|---|
| OpenSpec 风格 delta 章节（`## ADDED Requirements` 等） | **语法兼容（可选 `Requirements` 后缀、可选 `Requirement:`/`Scenario:` 前缀）** | 但本项目要求稳定需求 ID 与 AC ID；原始 OpenSpec 的“标题作身份”不会自动导入。RENAMED 未实现；请用 REMOVED + ADDED 新 ID。 |
| Spec Kit 风格宪章/规格/计划/任务 Markdown | **思想兼容，非格式兼容** | 可手工把 `FR-###`、Given/When/Then、任务引用映射到本框架语法；当前版本（v0.4）无自动导入器；模板和字段不同。 |
| Superpowers 技能/评审习惯 | **工作流兼容（概念层）** | `SKILL.md` 融入其澄清/备选/TDD/独立评审纪律；不安装 Superpowers、不调用其 hooks/子代理工具。 |
| OpenSpec / Spec Kit / Superpowers CLI 调用 | **不调用** | 不存在对上游命令的运行时依赖，也不会修改上游安装。 |
| 自动导入/导出适配器 | **当前 v0.4 未实现** | 路线图候选；任何未来导入只生成 draft，不形成双写。 |
| 跨 Agent 深度互操作认证 | **未测试** | 仅生成通用 AGENTS 托管块、SKILL.md 与薄复制适配；宿主版本差异可能导致加载行为不同。 |

**不冒充官方**：SpecHelix 是独立项目，不隶属于 GitHub、Fission-AI、obra 或任何上游；不使用其标识暗示背书。上游名称与链接仅用于事实引用与归属。

## 4. 为什么不直接安装三套上游工具

1. **真相源冲突**：OpenSpec 的 `openspec/specs`、Spec Kit 的 `specs/<feature>` 与本框架 `.spechelix/specs` 若同时可写，就没有唯一当前规范。
2. **门禁语义不同**：上游的 verify/自评/任务勾选不构成可执行证据；混用会让 Agent 选择最宽松路径（“择弱绕过”）。
3. **维护面爆炸**：41+ 集成、Node 22 + Python 3.11 双运行时、上游高频演进；把 OpenSpec/Spec Kit/Superpowers 作为外部插件编排，会把不兼容与供应链风险带入每次发布。
4. **用户认知负担**：三套命令与模板教会 Agent 三套“完成”定义；没有单一下一步与退出条件。

因此 SpecHelix 选择 **吸收职责、统一工件、独立实现确定性内核**；代价是当前 v0.4 不直接复用上游生态的 40+ Agent 适配（仅生成常见宿主的薄复制适配与通用 AGENTS 托管块），后续可用单向适配缩小距离。

## 5. 来源与许可

- 我们未复制 OpenSpec、Spec Kit、Superpowers 的源代码或长文本；只引用事实、机制思想与公开概念（SDD、Given/When/Then、Constitution、delta 等通用术语）。
- 本仓库原创代码与文档自本版本起采用 SpecHelix No-Claude Non-Commercial License 1.0（禁止商用，排除 Anthropic / Claude；见 `LICENSE` 与 `NO-CLAUDE.md`）；截至 commit `206deb8`（2026-12-27）的历史副本仍为 MIT（见 `LICENSE-MIT`）。这是 source-available 许可，不是 OSI 开源许可。
- 各上游名称、文档、代码权利归各自所有者；详见 `THIRD_PARTY_NOTICES.md`。
- 上游核验局限：浅克隆静态阅读，未运行上游测试/安装；具体提交与行号以 `research/upstream/` 报告为准。上游日后变化不影响已归档快照的事实，但兼容性声明应重新评估。
