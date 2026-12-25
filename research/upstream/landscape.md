# SDD / 规格工程生态扫描（landscape）

> 采集：2026-12-25 22:40–23:10（Asia/Shanghai），scout-landscape。方法：GitHub REST API 取 stars/license/pushed_at 时间点快照；`git clone --depth 1` 实读默认分支；官方文档抓取。星数仅作热度参考；未执行任何上游脚本。标记：**[VERIFIED]** 文件或官方文档可复核；**[CLAIM]** 上游自述、未独立验证；**[INFERENCE]** 推断；**[RECOMMENDATION]** 给 SpecHelix 的建议。克隆在 `research/_repos/landscape-*`，SHA 见来源。

## 0. 结论先行

1. **[VERIFIED] “确定性内核 + Agent 技能层”已非空白。** BMAD 7.3 自带 `tickets.py`（trace/status/mark）；SpecAtlas 已有执行并哈希证据的 `verify --record`、签名批准与 CI gate；Specstride 已有独立 critic、nonce 绑定裁决、批准记录与每阶段一提交。SpecHelix 不能把“有确定性校验”本身当差异化，只能在**证据的可重跑、防陈旧、可移植**上做得更硬。[INFERENCE]
2. **[VERIFIED] 热度与工程厚度不相关。** Spec Kit、Superpowers、OpenSpec、BMAD 占绝对注意力；SpecAtlas（0★）与 Specstride（core 1★）功能很多却几乎无人关注；agent-os 主动收缩。**[INFERENCE] 分发阻力、安装依赖与认知负担比“功能清单更长”更重要。**
3. **[VERIFIED] 证据链仍有空档。** BMAD 的 `tickets.py` 不执行测试，测试结果由 agent 写进回执正文；SpecAtlas 的 `Evidence` 结构有 command/result/outputHash/by/date，却无 spec 摘要或 git baseline。**[RECOMMENDATION] 把“验收项 ID + 规格哈希 + 代码基线 SHA + 可重跑命令 + 退出码/输出哈希”绑成一条记录，并在输入变化后自动判 stale，是 SpecHelix 最清楚的楔子。**
4. **[VERIFIED] EARS 与 Given-When-Then/BDD 互补而非互斥。** Kiro 的 requirements.md 用 EARS，BMAD 用 EARS 原子需求 ID；BDD 把示例变成可执行规格，但依赖 step definitions。**[RECOMMENDATION] 以稳定验收 ID 为锚，Gherkin 作为可选的示例/测试适配，不强制全员写 Gherkin。**
5. **[VERIFIED] 扩展生态必须设信任边界。** Spec Kit 社区目录 219 个扩展，但目录只是 discovery-only、维护者只核对元数据、样例全部 `verified: false`、read/write 标签由作者自报。**[RECOMMENDATION] SpecHelix 首版不建市场，只做少量内置、可审计的适配器。**

## 1. 对比表（快照：2026-12-25）

| 项目 / 标准 | 时间点快照 | 核心机制（证据） | 对 SpecHelix 的启示 |
|---|---|---|---|
| [BMAD-METHOD](https://github.com/bmad-code-org/BMAD-METHOD) | 57,365★；HEAD 2026-12-22；v7.3.0；LICENSE 为 MIT+商标，API 识别 NOASSERTION | 工单即规格：Program/Initiative/Epic/Story 分层，单层唯一权威源；工单文件不可改，`*-result.md` 独立回执含 `baseline_revision`、逐 AC 验证表；`tickets.py trace` 确定性查覆盖/悬挂 ID/context 路径；Fast Lane / Full Depth 风险自适应；review 分 low/medium/high/none；需 uv+Node | 学：工单分层、不可变输入+独立回执、trace、人工 done 权。避：1300+ 文件、角色与模块过多、7.3 仍在废技能与命令 |
| [agent-os](https://github.com/buildermethods/agent-os) | 5,708★；HEAD 2026-10-07；v3.0；MIT | 只保留 5 个命令：discover/inject/index-standards、shape-spec、plan-product；`index.yml` 索引 + 按场景注入 standards；v3 把写规格交还宿主 Plan mode，**退休实现/编排阶段** | 学：标准是可复用资产、按需注入、敢于收缩。避：把关键能力外包给某个宿主的 Plan mode，难跨工具、难留证据 |
| [AWS Kiro](https://kiro.dev/docs/specs/)（闭源产品） | 无开源仓库/star 不适用；Specs 文档 2026-12-15、Steering 2026-12-21 更新 | 每 feature 三件套 `.kiro/specs/<name>/`：requirements.md（EARS）、design.md、tasks.md；Requirements-First / Design-First / Quick Spec（免审批门）；Bugfix Spec；按任务依赖图分波并行；steering 在 `.kiro/steering/`，inclusion 有 always/fileMatch/manual/auto，workspace 覆盖 global，兼容 AGENTS.md | 学：requirements 用 EARS、任务依赖波、上下文分级注入与体量警告。避：官方文档未见确定性验收门；规格/任务状态绑定其 IDE/CLI 宿主 |
| [SpecAtlas](https://github.com/AlonsoAM/specatlas) | 0★；HEAD 2026-09-21；CLI 0.1.40（npm 可见）；MIT；Node≥20/pnpm≥9 | 最接近本课题：确定性 core（parser/lint/trace/waves/lifecycle/archive）+ CLI；`.sdd/` 下增量 spec/change、approve 哈希签名、`verify --record` 执行命令并记 result+sha256(stdout/stderr)+by+date、lanes fix/standard/full、gates off/advisory/blocking、amend 审计、pause/resume、anchors+drift、7 个 agent 适配器、只读 MCP、SARIF。README 称 281 tests（[CLAIM]），实际数到 47 个测试文件 | 学：approve/amend/pause、lane、drift、拒绝替人签字。避：6 包 monorepo+Node 工具链；功能全但 9 月后停更、热度近零，说明“功能对照表”不是护城河 |
| [Specstride legacy](https://github.com/mairp/specstride) / [core](https://github.com/mairp/specstride-core) | legacy 4★、HEAD 2026-10-14、Python 3.13；core 1★、HEAD 2026-12-23、Apache-2.0、TypeScript、v0.1.0；plugin 3★ | legacy 消费 Spec Kit tasks.md，逐阶段由 LLM critic 批证据，另有 diagnose/accelerate 与可回滚的自调参；core 重写为治理引擎：先跑冻结 check manifest、独立 critic、nonce 绑定 `VERDICT`、批准记录持久化并在 resume 再验、批准即独立 commit；534 个 .ts | 学：实现/评审隔离、先确定性检查再评审、裁决防伪造、批准绑定提交、学习可回滚可选。避：多循环自主运行时、多适配器、遥测与自学习全套照搬，复杂度远超首版需要 |
| [Spec Kit extensions](https://github.com/github/spec-kit/tree/main/extensions) | 仓库 156,911★、HEAD 2026-12-22、CLI 1.5.1（pyproject 1.5.2.dev0）、MIT | 扩展治理成熟：extensions/presets/bundles/integrations 四类目录各带社区版；社区扩展 219、presets 45、bundles 6；社区目录 `install_allowed:false`，只提供发现；`extension add --from` 需显式指向已审查归档；元数据含 sha256 与版本约束 | 学：发现源/安装源分离、固定版本与哈希、按需审查。避：多类扩展对象与社区噪声；不要首版就做 registry |
| [AGENTS.md](https://agents.md/)（[仓库](https://github.com/agentsmd/agents.md)） | 26,222★；HEAD 2026-09-10；MIT；官网称 60k+ 开源项目采用（[CLAIM]）；Linux Foundation 下 Agentic AI Foundation 托管 | README for agents：普通 Markdown、**无必填字段**、嵌套文件“最近者优先”、用户当轮指令覆盖；Kiro 等原生支持；只提供上下文，不承载状态、版本或校验 | 学：作为唯一 agent 指令互操作面，只放导航与短规则。避：把会变的状态、规格或“完成证据”写进它 |
| [Superpowers](https://github.com/obra/superpowers)（相邻替代） | 343,563★；HEAD 2026-12-11；v7.1.0；MIT | 15 个可组合 skill；强制工作流：brainstorming→writing-plans（每任务含精确文件路径与验证步骤）→git worktrees→subagent-driven/executing-plans→TDD→code review→finish；多宿主插件 | 学：任务含验证步骤、先失败测试再实现、评审独立。避：把“必须走完整 brainstorming”做成硬编码，小改动也重 |
| [OpenSpec](https://github.com/Fission-AI/OpenSpec)（相邻替代） | 77,828★；HEAD 2026-12-25；2.4.2；MIT | 默认 explore→propose→apply-change→archive-change；changes 下 proposal/specs(delta)/design/tasks，归档折入 specs；纯 Markdown 用 SHALL + WHEN/THEN 场景；扩展 profile 含 verify-change | 学：delta 规格、归档折叠、可读的 Markdown。避：把“写完文档”当成“已验证”（verify-change 是扩展 profile 的 agent 工作流模板，不是确定性门） |

**其他信号。** [cc-sdd](https://github.com/gotalab/cc-sdd)（3,819★，HEAD 2026-09-23，MIT，v3.0）：Kiro-inspired，17 skills × 8 个 agent，任务带 `_Boundary:_`/`_Depends:_`，每任务独立 implementer(TDD)+reviewer 并查边界越界——可学“边界先行”，但 17 个 skill 是认知负担样本。[GSD Core](https://github.com/open-gsd/gsd-core)（12,592★，README 未固定版本）：以全新上下文的子代理执行 Discuss→Plan→Execute→Verify→Ship，治“context rot”；说明趋势是把仓库当记忆、主会话保持精简。

**验收语言。** [EARS](https://alistairmavin.com/ears/)（Alistair Mavin，2009，Rolls-Royce 起源）是文本约束：While/When/Where/If-Then 模式加通用式，"the system shall"；[VERIFIED] 它是写法规则，不可执行、不校验覆盖。Kiro 的 requirements.md 与 BMAD 的原子需求均采用 EARS。BDD（[Cucumber 官方](https://cucumber.io/docs/bdd/)）是 Discovery→Formulation→Automation 的协作实践，[Gherkin](https://cucumber.io/docs/gherkin/reference/) 的 Given-When-Then 是可执行示例语言，支持 70+ 语言，但必须写 step definition 才有自动化价值。[INFERENCE] 二者组合成“EARS 陈述 + GWT 示例”比二选一更完整。

## 2. 值得借鉴的 10 个机制

1. **分层单一权威源 + 独立回执。** BMAD 的 initiative/epic/story 文件就是该层规格且不修改，构建结果写独立 `*-result.md`；OpenSpec 用 change 增量、archive 折入 living specs。→ SpecHelix 固定 spec/change/task/evidence 四类对象，批准后只可追加修订/amendment，不改写原文。
2. **稳定 ID 的机器可查覆盖链。** BMAD 保留 `REQ-NN`/`INV-N`/`CAP-N` 并让 `tickets.py trace` 查 dangling `covers`、context 路径与回执覆盖；SpecAtlas 强制 REQ→scenario→task→evidence。→ `trace` 遇悬挂引用必须非零退出，而不是提示。
3. **先确定性检查，再让 LLM 评审。** Specstride 每阶段先跑冻结的 check manifest（固定参数、无 shell），失败不送 critic。[VERIFIED] README 主张“测试失败不进评审”，代码里有 check-runner 与 verdict 解析。→ `prove` 先执行；LLM 只能补充解释，不能改变退出码。
4. **证据要带执行事实与指纹。** SpecAtlas 的 `verify --record` 用无 shell 元字符的命令、`runProcess` 超时、退出码推导 result 并哈希 stdout/stderr；Specstride 用前后指纹与受保护路径防篡改。→ 再加 baseline SHA、spec 内容哈希、命令定义哈希与工具版本，输入变了即 `stale`。
5. **实现者与审查者隔离、批准不可伪造。** Specstride 的 critic 是独立会话，`VERDICT <nonce>: APPROVED/REJECTED` 绑定每次尝试的 nonce，批准记录在 resume 时重验（`verifyApprovalRecord`、`verifyApprovals`）；SpecAtlas 的 approve 是哈希签名。→ 任何“通过”都记录主体、方式、内容指纹与是否人工。
6. **人类保留最终 done 权。** BMAD 只有用户/编排器能 `mark done`，skill 最多到 `built`；SpecAtlas `next --run` 明确拒绝自动执行 approve/archive/amend/pause。→ SpecHelix 自动门只能阻断，`accept` 必须是显式人工动作并留署名；agent 不得自签。
7. **风险自适应，不搞全局重流程。** BMAD 小改动直达 `bmad-agent-dev`，高风险才拉高规划；SpecAtlas 有 fix/standard/full 三车道与 gates 三档；Kiro 有 Quick Spec。→ 用少量可解释的升级触发条件（跨模块、数据/安全、公共接口、规格变更）选车道，并允许人工升降档并留痕。
8. **活规格锚定代码并检测漂移。** SpecAtlas archive 时由“需求→场景→任务→文件”自动生成 `anchors.yaml`（含符号锚点），`drift`/`impact` 可查；cc-sdd 在 design 写 File Structure Plan、任务带边界。→ v1 只做最小“任务声明 files→需求”回填与 `trace --drift`（默认建议、strict 可选），不急于 AST/LSP。
9. **上下文按需注入。** Kiro 的 always/fileMatch/manual/auto + “单文件 40k、合计 100k 字符”警告，Agent OS 的 index.yml 注入，Superpowers 的 progressive disclosure，AGENTS.md 的就近覆盖：共同说明上下文是稀缺资源。→ 状态只走 CLI/JSON；AGENTS.md 只放 20 行以内的路由，skills 按需加载。
10. **变更生命周期可审计。** SpecAtlas 的 amend 记录理由/作者/旧新哈希，pause/resume 保存原因；BMAD resume 保留 baseline；OpenSpec archive 保留历史。→ 变更必须有 reason、批准者、前后版本指纹；暂停后 `next` 重新推导状态，而不是回放旧进度。

## 3. 不应照搬的 5 个反模式

1. **把 agent 回执当测试证据。** BMAD 的 `tickets.py` 静态审计声明覆盖，测试结果由 `bmad-agent-dev` 写进回执正文；[VERIFIED] 该脚本无 subprocess，不执行测试。Specstride 也直说“自评的 agent 会在没做完时说完成”。[RECOMMENDATION] `prove` 自己执行或由门校验输出哈希；拒绝仅凭模型文字的 "pass"。
2. **角色、技能、扩展堆叠。** BMAD 有 1300+ 文件、Founder/Creative/Game 等模块，7.3 弃用 Build/Build-Auto 并退休 skill；cc-sdd 17 skills；Spec Kit 四类扩展目录各有社区版。**[INFERENCE]** 高频破坏性变化与庞大表面会赶走 brownfield 团队。SpecHelix 首版应维持 9 个左右命令、一个状态机、零“人格扮演”。
3. **过早建插件市场。** Spec Kit 219 个社区扩展中样例 `verified:false`、effect 只是作者自述，维护者明确不审代码；目录中可见 SpecOps、Vurnix、verify-tasks、workflow-gates 等“验证门”扩展，赛道已拥挤。**[RECOMMENDATION]** 先做内置、可测试的 importer/exporter；第三方扩展等核心稳定后，以显式 allowlist + 哈希固定引入。
4. **用文本标准冒充验证。** AGENTS.md 无必填字段、无 schema；EARS 仅约束措辞；Gherkin 不写 step definition 不会执行。**[INFERENCE]** 把它们直接等同于“可验证规格”是营销滑坡。它们应作为验收 ID 的来源与人类可读层，证据仍由可执行门产生。
5. **重演自主多代理编排与自学习。** Specstride core 有五种 loop 层、分离运行时、遥测、自调参，534 个 TS 文件，热度仍 1★；agent-os v3 更因宿主原生 Plan mode 已够好而退休编排。**[INFERENCE]** SpecHelix 首版不做无人值守循环、遥测或自我调参；把力量集中在可解释、可 diff、可重跑的内核。

## 4. SpecHelix 的差异化机会

1. **可复现的证据协议（最强楔子）。** `prove` 只接受已登记的验收项与命令模板，记录 cwd、命令、退出码、耗时、stdout/stderr 哈希、执行时间与主体，并绑定 `acceptance_id + spec_hash + baseline_sha + head_sha`；`check` 输出 `missing / fail / pass / stale / unproven` 五态并给稳定退出码。与 SpecAtlas 相比补上 baseline/规格指纹和“输入变动即过期”；与 BMAD 相比不是 agent 手写表格。**[INFERENCE] 调查样本中未见一个最小内核同时覆盖这五点。**
2. **零依赖、工具中立的互操作层。** 仅 Python 3.11+ 标准库与仓库文件：可读 OpenSpec 的 changes/delta、Spec Kit 的 specs、Superpowers 的 plans（只读导入/导出），并生成 AGENTS.md 路由；不要求对手的 Node/uv/npm 运行时。对手普遍带 Node≥20/pnpm、uv 或 npx；SpecHelix 的单包、可离线、企业 CI 友好是真实分发优势。[RECOMMENDATION] `doctor` 应能验证“装上即可用、无隐藏网络”。
3. **一个状态机装下三股力量，而非三套命令。** 用 BMAD 式工单层级 + OpenSpec 式 delta/archive + SpecAtlas 式 lanes，统一由 `status/next` 推导；升级规则公开且可人工覆盖。**融合的难点是所有权与状态，不是目录拼接。**
4. **变更完整性。** `amend` 留理由与前后哈希，`archive` 折叠增量并生成最小 anchors，`trace` 查“需求→场景→任务→命令→证据→git 版本”。先把这条链做对，再考虑图形界面、LSP、多仓库。
5. **可被第三方复核的信任资产。** 自带故意造假的夹具（agent 伪造 pass、证据陈旧、篡改回执、悬挂 ID、跳过的测试）并在测试中断言必须拦下；输出可重复运行的演示。把“世界级”作为验收方向而非自我宣称。

**局限。** 星数与仓库状态是 2026-12-25 22:45 CST 前后快照；未执行上游代码，README 中的测试数、扩展条目质量、采用规模均标为 [CLAIM]；Kiro 为闭源产品，只能核验官方文档；SpecAtlas/Specstride 热度低不能反推其质量，也不能保证长期维护。竞品会变化，SpecHelix 应只依赖自己可重跑的验收证据。

## 5. 来源

均于 2026-12-25 采集；克隆在 `research/_repos/landscape-*`，SHA 可用 `git rev-parse HEAD` 复核，正文路径均随全 SHA 可定位。

- **SHA**：BMAD `2047f07bc848a1f92fa28790237092cf3d260427`；agent-os `e892e61d322759165e7d9173e92c1010406c9f4d`；SpecAtlas `98b63f6435db23fadbcf93150a4d3a15b8181c36`；Specstride legacy `07f123017d58285058abe70e1bd906e5174ee2ad`、core `06c6ccfe5672498cda26fa9875f74c6d4f315abf`；Spec Kit `571736d35db0f0611f2faf90bc0703f2eb632670`；AGENTS.md `d001185d792eb6402a58e4cbef1c228b309ec25d`；Superpowers `522986dabe61efd8bee711a6ffe30df679cf6195`；OpenSpec `4f1cfc7be541eb04ecb11f4356d2642bdf6c9d17`；cc-sdd `e2a0c671aef37a482404905b409ab5c27092b25b`。
- **主要证据文件**：BMAD 的 `docs/start/how-bmad-works.md`、`tools/ticket-tree-rules.md`、`tickets.py`、`bmod.toml`、`CHANGELOG.md`、`LICENSE`；agent-os 的 `CHANGELOG.md` 与 `commands/agent-os/`；SpecAtlas 的 `README.md`、`packages/core/src/{evidence,model,gate}.ts`、`packages/cli/package.json`、`.sdd/config.yaml`；Specstride core 的 `README.md`、`packages/cli/src/{run-control/verify-approvals.ts,engine/run-feature.ts}`；Spec Kit 的 `docs/extensions/{catalogs,cli}.md`、`docs/community/extensions.md` 与各 `catalog*.json`；Superpowers 的 `README.md`、`.claude-plugin/plugin.json`；OpenSpec 的 `README.md`、`package.json`。
- **官方网页与登记处**：Kiro [Specs](https://kiro.dev/docs/specs/)、[Feature Specs/EARS](https://kiro.dev/docs/specs/feature-specs/)、[Steering](https://kiro.dev/docs/steering/)；[AGENTS.md](https://agents.md/)（无必填字段、最近优先、Linux Foundation 托管）；[EARS](https://alistairmavin.com/ears/)；Cucumber 的 [BDD](https://cucumber.io/docs/bdd/) 与 [Gherkin](https://cucumber.io/docs/gherkin/reference/)；[GSD Core README](https://raw.githubusercontent.com/open-gsd/gsd-core/main/README.md)；npm registry `specatlas@0.1.40`。
- **API 快照**：GitHub REST API 的 `/repos/<owner>/<repo>` 与 `/search/repositories`（2026-12-25）。
