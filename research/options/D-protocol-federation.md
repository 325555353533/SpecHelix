# 方案 D：协议与适配器联邦（Protocol & Adapter Federation）

> 作者 architect-d｜task-9｜2026-12-25｜**纸面设计，未实现**：除引用 SYNTHESIS 的上游事实外，本文机制均属设计主张（E1）。依据 `team/BRIEF.md`、`research/SYNTHESIS.md`、`research/evaluation/RUBRIC.md`；未读其他 `research/options/*.md`，§13 对他案的比较只按任务给出的名称与定位，需主控对照正文复核。

## 1. 定位、目标与非目标

**一句话**：SpecHelix-D 是一套极薄的开放协议加一个无 LLM 的确定性协调器——只规定“变更信封、验收绑定、证据收据、门禁与归档事件”，规格如何想、写、拆、测全部留给被适配的既有工具或人。

**目标**：① 不重写生命周期引擎，OpenSpec 的变更/归档、Spec Kit 的规格/计划/任务、Superpowers 的技能/评审纪律仍由其原生工具负责，可单独或组合接入；② 任意后端下，状态、验收、证据、归档只有一套可离线复算的语义；③ 一个后端都没有时（`manual`）仍能完整闭环。**非目标**：不做任务调度器、看板、LLM 生成器、验证 DSL、影响图、风险评分、规格合并器；不捆绑安装上游、不复制其内容、不冒充官方插件。

## 2. 用户画像与场景

- 已用 OpenSpec 的 brownfield 团队：保留其变更目录与归档，补上验收绑定与独立证据。
- Greenfield 用 Spec Kit：保留 constitution→specify→plan→tasks，补上归档与门禁——上游 v1.5.1 没有 archive。
- 只用 Agent 技能的小团队：借 Superpowers 的头脑风暴/TDD/评审，但不信其口头“完成”。
- 审计、断网、平台团队：需要离线、单仓库、无 SaaS。

典型场景：一行文案轻改；跨模块高风险重构；中途改需求；离线无模型；从 Spec Kit 迁到 OpenSpec。

## 3. 权威源、对象与状态

**权威源 = 一个 git 仓库，分两层真相，不设第二副本**：内容真相是原生产物的唯一路径（OpenSpec 变更目录、Spec Kit `specs/` 或 `manual` 的 `.helix/.../*.md`）；状态、证据、评审真相是 `.helix` 下的事件与记录。合同不存正文，只存“路径 + 摘要”；负责人、Agent、CI 都读同一份。

| 对象 | 内容 |
|---|---|
| Change `CHG-014` | 变更身份、`supersedes` 链、所属 spec/discipline 后端 |
| Contract `contract.toml` | 验收项 `AC-*`、规范锚点（文件+标题）、`check` argv、评审要求；**AC 编号由本协议拥有、稳定不变**，上游改名只断锚点，`check` 报 `ANCHOR_MISSING` 并要求重新钉版 |
| Event | `.helix/changes/<id>/events/<hash>.json`：`{id, parents[], type, actor, at, payload}`；每事件一文件，按变更组成 DAG。合并分支只是并集，不产生 `ledger.jsonl` 的追加行冲突 |
| Evidence | 运行记录：`argv`、退出码、起止时间、`tree_digest`、规范摘要、工具版本、runner、stdout/stderr 的 sha256，另存 `plan` 时基线树（§14）；状态仅 `PASS/FAIL/SKIPPED/ERROR`，只有真实退出码 0 为 PASS |
| Review | 评审人、角色、裁定、所审 `tree_digest`/规范摘要 |

**单一状态机**：`OPEN → PLANNED → VERIFIED → ARCHIVED`，终止态 `ABANDONED`。只有 `plan/verify/archive/abandon` 能写状态事件；`prove` 只写证据，永不改状态；LLM、上游勾选框、Agent 自述都不是状态输入。有效状态（effective）= 重放事件后按 `DRIFTED`（规范被绕过钉版改动）、`STALE`（证据指纹≠当前树）、`BLOCKED`、`CONFLICT` 降级；`status` 同时显示 `recorded` 与 `effective`。`VERIFIED` 后任何被覆盖文件变化都会使证据过期、有效状态回落，必须重新 `prove` 与 `verify`。

**多真相回答**：① 同一规范只有一处物理副本，合同/账本只有指针与哈希，不双写；② 规范文档在 `plan` 时钉版，上游工具（如 OpenSpec CLI）直接改文件是允许的，但下次 `check` 发现摘要不符即 `DRIFTED`，证据作废，需 `plan --revise` 显式重新钉版；③ 上游 `tasks.md` 勾选、Superpowers 的评审结论只算声明，不能推进状态；④ 一个规范路径只允许一个 spec 后端，`doctor` 拦截重叠归属，迁移走显式 `switch-backend` 事件，不并存两套权威；⑤ 并发下同变更的不可交换状态事件（两份不同 `contract.pinned` 或 `archive.succeeded`）同时为头即 `CONFLICT`，须写一个以双方为 `parents` 的解决事件，绝不 last-writer-wins。

## 4. 架构分层与模块

- **L0 协议**：事件类型、合同模式、证据字段、退出码、适配器描述符规范，`protocol=1`。冻结的是信封，不是工序。
- **L1 协调器 `helix`**：Python 3.11+ 仅标准库（TOML 用 `tomllib`、事件/证据用 JSON、人类文本用 Markdown，**不引入 PyYAML**）。模块：清单与摘要、事件 DAG 归并、合同/锚点校验、证据执行器、门禁重算、归档事务、trace。无数据库、无守护进程、无网络调用、不解析 Markdown 语义、不导入插件代码。
- **L2 声明式适配器**：只是仓库内 TOML 描述符，字段 `id/roles/owns/detect/validate/archive/env`。`roles=spec|discipline`；命令为 argv 数组、不经 shell、带超时与环境白名单。适配器负责“观察原生格式、调用上游确定性校验、调用上游归档”，不拥有状态。`manual` 内建。
- **L3 人/Agent**：用上游命令与 Superpowers 技能写规格、实现、测试；产物落盘后经 `plan/prove/review` 进入账本。Agent 不能自判通过。
- **L4 信任锚（仓库外）**：受保护分支的 CI 用主干 `policy.toml` 干净检出后复跑门禁，发布收据（可选 OIDC 签名）。本地 `verify` 只是本地事实；合并以 CI 复跑为准。

## 5. 目录布局与协议示例

```text
repo/
├─ openspec/changes/<id>/…   # 或 specs/001-…/；或 .helix/changes/<id>/design.md（manual）
├─ .agents/skills/…          # Superpowers 自行安装，本方案不复制
└─ .helix/
   ├─ config.toml  policy.toml  adapters.lock
   ├─ changes/CHG-014/contract.toml  events/*.json
   ├─ evidence/CHG-014/<evid>.json  + .out/.err
   ├─ reviews/CHG-014-<n>.json  cache/  lock
```

```toml
schema = 1
id = "CHG-014"
title = "导出接口支持游标分页"
spec_backend = "openspec"
docs = ["openspec/changes/add-export-cursor/proposal.md",
        "openspec/changes/add-export-cursor/specs/export/spec.md"]
[[acceptance]]
id = "AC-1"
anchor = "openspec/changes/add-export-cursor/specs/export/spec.md#cursor"
check = ["python", "-m", "pytest", "tests/export/test_cursor.py", "-q"]
[[acceptance]]
id = "AC-2"
check = ["python", "-m", "pytest", "tests/export", "-q"]
[review]
required = 1
same_author = false
```

`tree_digest` 覆盖除 `.git`、事件/证据/cache、以及适配器标注的纯勾选跟踪文件（如 `tasks.md`）外的全部工作树文件，解析后的清单写入每份证据；`docs_digest` 单独覆盖规范文档。`policy.toml` 声明受保护路径所需的最低评审数、是否要求 CI 证据与是否严格校验适配器版本。

## 6. CLI 主路径与 JSON 自动化

```text
helix init --spec openspec --discipline superpowers
helix new "导出接口支持游标分页" --id CHG-014     # OPEN
# 人/Agent 用 OpenSpec 写 proposal/specs/tasks；或用 manual 写 design.md
helix plan CHG-014        # 校验合同与锚点，钉规范、树、适配器版本 → PLANNED
helix next CHG-014 --json # 确定性派生待办：缺锚点/缺证据/过期/待评审
helix prove CHG-014 --all # 只执行合同声明的 argv，逐 AC 写证据
helix review CHG-014 --by <id> --verdict approve
helix verify CHG-014      # 记录门结论；通过才 VERIFIED
helix trace CHG-014 --json
helix archive CHG-014     # 预检→调上游归档（若有）→记录前后摘要 → ARCHIVED
helix doctor              # 适配器、版本、账本完整性
```

另有 `check`（只读诊断）、`abandon`、`resolve`（冲突解决）、`migrate --dry-run`、`switch-backend`。全部命令支持 `--json`：stdout 仅一个 JSON，含 `schema/ok/state/flags/findings[]`，finding 带稳定码（`DRIFTED`、`EVIDENCE_STALE`、`ANCHOR_MISSING`、`ADAPTER_UNTESTED`、`CONFLICT` 等）；退出码 `0` 通过、`1` 门禁未过、`2` 用法/配置错、`3` 漂移或冲突、`4` 适配器不可用。CI 只看码与 `ok`，不解析人话。

## 7. 端到端工作流

- **轻（文档错字）**：`new --spec manual` → 写 design.md → `plan`（1 个 AC，`check` 为链接检查）→ `prove` → `verify` → `archive`；不要求独立评审，全部状态与证据语义不变。
- **重（跨模块改造）**：`new` 后按 OpenSpec 写 proposal、delta 规格、tasks；`plan` 绑定 AC-1..n 到规范标题锚点、测试命令与评审要求；实现中 `prove` 失败则保持 PLANNED，修复后重跑；通过后只要再改代码，`tree_digest` 变化即 `STALE`，旧证据不删除但与当前树解绑，`verify` 拒绝；独立评审记录后 `verify`；`archive` 先预检，成功后记录合并前后规范摘要与证据 ID。
- **上游缺失降级**：`manual` 后端可用任意路径的 Markdown 作规范，核心命令全离线无 LLM；`docs` 指向 Spec Kit 目录时，无 archive 能力则只记联邦封存事件与 `git tag`，不搬文件；OpenSpec 可执行文件缺失则保持 `VERIFIED` 并报 `archive pending`，绝不自写合并器代归档。

## 8. 三家上游真实机制映射（据 SYNTHESIS）

| 上游实测机制 | 归属 | D 的补位 |
|---|---|---|
| OpenSpec v2.4.2：变更文件夹、四类 delta、确定性 validate 与原子/可回滚 archive；`verify` 是 LLM 启发式且不阻断 | **spec 后端**：负责提案、delta、合并归档 | 调用其 validate/archive，但不把 `verify` 当证据；补 AC 稳定编号、证据指纹、归档前门禁与评审记录 |
| Spec Kit v1.5.1：constitution、specify→plan→tasks→implement 等 9 命令、41 集成；确定性部分主要是脚手架与前置检查，门多靠 Agent 自勾，无 archive | **spec 后端**：规格/计划/任务正文由其生成 | 勾选框不算证据；`docs` 钉住 spec/plan；归档 = 账本封存 + tag；不重写模板，不宣称执行宪章 |
| Superpowers v7.1.0：15 个 Markdown 技能，会话启动注入是唯一自动机制，TDD/评审门是提示词，测试在仓库外跑 | **discipline 后端**：技能发现与评审角色映射 | 只识别已安装技能并把评审结论落为带指纹的记录；TDD 报告只是声明，测试必须经 `prove` 重跑 |

**必须自建**：协议模式与校验、事件 DAG、摘要与新鲜度、合同与锚点解析、证据执行与记录、门禁重算、归档事务/恢复、trace、适配器一致性夹具。**不建**：规格与任务生成、TDD/评审提示词、验证 DSL、规格合并、风险推理、UI/调度。

## 9. 失败模式与防线

- **多真相**：见 §3；另外若检测到两个后端都声明拥有同一规范路径 → 启动即拒 `OWNER_OVERLAP`。
- **适配器版本漂移**：描述符声明已测版本范围；`plan` 钉当前版本，证据记录实际版本与二进制摘要；超出范围 → `ADAPTER_UNTESTED`，默认阻断 `verify`；未知原生文件按 fail-closed 处理；每个适配器带金样夹具。`--allow-untested` 可留警告放行，但主干 policy 可拒绝。
- **半成功**：每个 AC 证据单独原子写（临时文件+重命名），崩溃只留下“未跑”而非“通过”；归档先写 `archive.requested` 意图事件，再调上游，成功才写 `archive.succeeded`；上游已移动而事件未写成时，`doctor` 依据归档目录识别 `ARCHIVE_PENDING` 并可幂等补记；失败保持 VERIFIED。
- **证据不可信**：退出码由 `prove` 捕获而非作者填写；日志原文留存并哈希；代码、测试、规范、合同任一变化都改 `tree_digest` 使证据过期；改事件文件会断 `id/parents` 校验。**边界**：本地作者能重算全部哈希，故本地门禁只防误操作与普通虚报，不防恶意伪造；真正的信任锚是受保护分支 + CI 用主干 policy 复跑。弱测试、`true` 命令、自评式评审无法被协议证明，只能靠 `trace` 暴露 argv、policy 强制评审与红队抽检——这是明确未解边界。
- **离线/无 LLM**：协调器无网络调用；无后端走 `manual`；无模型由人写 Markdown；上游工具离线失败时宁可不归档也不降级门禁。`prove` 执行项目代码本身即任意代码执行，本地需显式确认、CI 用 `--yes`，超时与环境白名单；工具输出只当数据。
- **并发/恢复**：事件按文件并集，状态性冲突显式解决；内容冲突仍交 git 合并，冲突标记存在即摘要变化、门禁阻断；`.helix/lock` 只防同机误并发，不冒充分布式锁。
- **安全/供应链**：适配器是声明式 TOML，核心不导入第三方 Python、不自动安装/下载/升级、无遥测；调用上游时由适配器设置其文档化的遥测退出选项（具体变量以适配器夹具实测为准）；不复制上游或 Superpowers 第三方文档，仅吸收机制与公开格式，自写代码 MIT，保留 NOTICE。

## 10. 治理、版本与扩展 SDK

`protocol=1`、合同 `schema=1` 为整数版本；CLI 用 SemVer；适配器 `api=1`。只允许增可忽略字段，未知必填字段 fail-closed；读支持 N-1，`migrate --dry-run` 先出差异并备份。决策写 ADR，弃用至少提前一个小版本。扩展 SDK = 一个 TOML 描述符 + `tests/adapters/<id>/` 金样夹具；`helix adapter test <descriptor>` 在临时目录验证 detect/validate/archive（dry-run）与版本边界；新适配器不改核心，提交需评审并登记 `adapters.lock`。第三方适配器只是被允许列表中的本地程序，核心不提供沙箱。

## 11. 首版最小纵切与迭代

- **v0.1（首版，约 2–3 人周）**：只做 `manual` 闭环 + 协议所有命令（`init/new/plan/prove/verify/review/archive/status/next/check/trace/doctor`），逐项验收：失败命令阻断；证明后改代码自动过期；改证据/事件被 `doctor` 检出；两个并发 `contract.pinned` 被判 CONFLICT；模拟归档中断可由 `doctor` 识别 `ARCHIVE_PENDING`；断网无模型走通；手工篡改合同需重新钉版。这些是负例测试的验收基线，当前**尚无实现证据**。
- **v0.2**：OpenSpec 适配器——仅观察目录 + 调 validate/archive，用钉定版本夹具做金样测试；无 Node 时明确 SKIPPED，不算通过。
- **v0.3**：Spec Kit 只读适配 + Superpowers 评审角色映射 + `adapter test` 一致性套件 + CI 复跑收据 + `switch-backend`。
- 之后：第三个 spec 适配器（如自行声明的新工具）、归档幂等恢复压力测试、跨 OS 与多语言项目试点。

## 12. 成本、风险与最大弱点

估算（E1，非实测）：首版纵切 2–3 人周、约 2–3 千行纯标准库代码加相当测试；含三适配器与迁移完整版约 8–12 人周。主要成本在摘要/事件与失败注入测试，不在功能。风险：适配层可能比预想更“浅”——大部分只是观察与钉版，用户仍要学两套工具；事件 DAG 与归档恢复的边界情形多；上游命令/格式变化带来持续夹具维护。**最大结构性弱点**：协议只能公证“作者声明的检查”，无法证明验收完整、测试不弱、命令不是 `true`；过度使用会让轻改变重仪式。若只保留一个差异化能力：**绑定规范与代码指纹、任何改动即自动过期且可重算的证据收据**，且不占有任何规格内容。

## 13. 对照红队 8 维的诚实自评

全部仅有设计文本，证据等级统一 **E1**（无实现、无独立复跑）。

| 维 | s（0–5） | 依据 | E |
|---|---:|---|---|
| D1 意图与变更清晰度 | 3 | 目标/非目标、边界与状态失败条件明确；无真实端到端样例 | E1 |
| D2 追溯性 | 3 | 稳定 AC + 锚点 + 显式绑定，`trace` 正反向可查，规定锚点断裂与过期；未实跑 | E1 |
| D3 独立验证 | 3 | 无 LLM 门禁、退出码与负例具体，证据绑指纹；测试充分性仍是缺口，未注入实测 | E1 |
| D4 体验与负担 | 3 | 一条路径、轻/重同语义；但上游工具步骤与协议命令叠加，创新度带来学习成本 | E1 |
| D5 Brownfield 安全 | 2.5 | 有预改快照、漂移/冲突/归档语义并默认不删未知；无行为测试基线，依赖上游 delta 与 git | E1 |
| D6 可扩展与中立 | 3 | 标准库离线、开放格式、声明式适配器与明确不兼容边界；未有两种执行者实跑 | E1 |
| D7 治理 | 3 | 单状态机、schema 版本、迁移、事件并发与 doctor 成文；未经升级/损坏演练 | E1 |
| D8 落地与演进 | 3 | 纵切范围、验收基线、负例与退出标准具体；尚无任何可复跑工件，故止于设计档 | E1 |

作者自算（仅供参考，不计分）：R=58.8；全维 E1 折后 A≈44.1、U≈12，低于 45 入围线——纸面设计不构成入围理由，须靠首版工件与复跑证据抬升；红队应独立定级。

**与他案的本质差别**（按名称定位，未读正文）：**规格契约流水线**若以阶段/契约为工序，D 不定义任何工序，只定义信封与门，流程由外部工具决定；**变更图谱**若以语义图驱动影响分析，D 只有最小显式绑定，不做图查询与影响推断；**验证内核**若自建验证语言与执行内核，D 只执行并公证项目已声明的普通命令，重活交给上游与 CI；**风险自适应双轨**若内建风险分级与双轨编排，D 只有单轨同一语义，强度由合同字段与主干 policy 显式声明，不做风险推断。

## 14. 与相邻生态的差异（据 landscape 更新）

`research/upstream/landscape.md` 显示“确定性内核”已非空白：BMAD 7.3 的 `tickets.py` 只静态查覆盖、不执行测试；SpecAtlas 的 `verify --record` 会执行并哈希输出，但证据未绑规范摘要与 git baseline；Specstride 有独立 critic、nonce 与批准重验，代价是重运行时。D 不重复这些功能，只押一个楔子：**可复现、可移植、随输入自动过期的证据协议**。具体化为 `EvidenceReceipt v1`：`acceptance_id + command_digest + spec_digest(before/after) + baseline_tree + head_tree + exit_code + stdout/stderr sha256 + tool_version + runner`；`baseline_tree` 取 `plan` 时、`head_tree` 取 `prove` 时，任一输入变即 `stale`。不做平台：首版仅 `manual` 与 OpenSpec 适配器，Spec Kit 只读随后，不建社区 registry；EARS/Gherkin 只作规范正文可选写法，GWT 必须绑定 step definitions 与 `check` 才进入证据，协议只认稳定 AC ID 与 argv。竞品事实均来自该报告的静态核验（E2），本方案未复跑其代码；这项差异只让楔子更清楚，不改变 §13 的 E1 自评，仍需首版负例实跑证明。

<!-- end -->
