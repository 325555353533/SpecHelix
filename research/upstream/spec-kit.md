# GitHub Spec Kit 上游深度核验

**任务**：task-2 · scout-speckit · 采集日 **2026-12-25**（Asia/Shanghai，22:42 起）  
**证据约定**：`[VERIFIED]` 仓库文件/命令直证；`[SCREENSHOT CLAIM]` 课程截图主张；`[INFERENCE]` 推断；`[RECOMMENDATION]` 给 SpecHelix 的建议。以下相对路径均相对于 `D:\d盘\spechelix\research\_repos\spec-kit\`。

**结论先行** `[VERIFIED]`

- Spec Kit 早已不止“四步”：当前核心 SDD 为 **9 个 Agent 命令**（constitution 一次 + specify/clarify/plan/checklist/tasks/analyze/implement/converge），另有独立的 bugfix（3 步）与 idea assessment（5 步）流程。
- 真正确定性的只有：脚手架、目录/模板/前置文件检查、workflow 引擎的 `shell` 执行与人工 `gate`。**规格质量、覆盖率、一致性、收敛判定全部写在 Markdown 提示词里，由编码 Agent 自评**；核心没有确定性的需求追踪、证据或通过/失败校验器。
- 工程成熟但很重：308 个源码文件约 7.5 万行、406 个测试文件约 18.4 万行、43 个集成条目；运行时 11 个第三方依赖，与 SpecHelix“标准库内核”的方向不能照搬。

## 1. 采集事实

| 项 | 核验结果 |
|---|---|
| 远端 / 默认分支 | `https://github.com/github/spec-kit.git` / `main`（`git remote -v`、`git branch --show-current`）`[VERIFIED]` |
| HEAD | `571736d35db0f0611f2faf90bc0703f2eb632670`；提交时间 `2026-12-22T10:48:51-05:00`；标题 `fix(presets): preserve CR after an unterminated section heading (#5827)` `[VERIFIED]` |
| 克隆方式 | `git clone --depth 1`；`git rev-parse --is-shallow-repository` = `true` `[VERIFIED]` |
| 版本 | `pyproject.toml:3` 为 `1.5.2.dev0`（开发版）；GitHub 最新 Release / PyPI 最新均为 `v1.5.1`（2026-12-15）；PyPI 有 94 个版本键，CHANGELOG 有 256 个 `## [` 版本段 `[VERIFIED]` |
| Python / 依赖 | `requires-python = ">=3.11"`；`typer>=0.24.0`、`click`、`rich`、`readchar`、`pyyaml`、`packaging`、`pathspec`、`json5`、`mcp>=2.2,<3`、`pydantic`、`lark` 共 11 个运行时依赖（`pyproject.toml:3-19`）`[VERIFIED]` |
| License | MIT，`Copyright GitHub, Inc.`（`LICENSE:1-3`）`[VERIFIED]` |
| 收录日指标 | 2026-12-25 22:42:18 +08:00 GitHub API：**156,911 stars / 14,055 forks / 237 open issues**；这些数值会变 `[VERIFIED]` |
| AtomGit 镜像 | `https://atomgit.com/GitHub_Trending/sp/spec-kit` 抓取 HTTP 200，页面正文与当前 README（SDD、bugfix、assess、converge）一致；未比对镜像 commit SHA `[VERIFIED/部分]` |

## 2. 真实工作流、命令与阶段

`[VERIFIED]` `README.md:107-127` 的最小流程是在 Agent 聊天中依次执行 `/speckit-constitution`、`-specify`、`-plan`、`-tasks`、`-implement`、`-converge`，并“重复 implement 与 converge 直到 Converged”。`docs/reference/agentic-sdd.md:14-35` 给出完整命令：constitution、specify、clarify、plan、checklist、tasks、analyze、implement、converge；并明确“只有 specify 是 plan 之前严格必需，clarify/checklist/analyze 是可选质量门”。`docs/quickstart.md:35-56` 同时列出短路径（specify→plan→tasks→implement→converge）与完整路径（再加 clarify、checklist、analyze），constitution 每项目一次。

`[VERIFIED]` 三条独立入口（`README.md:25-36`）：SDD 在核心；bugfix 与 assess 是通过 `specify extension add bug|assess` 安装的捆绑扩展。bugfix = `assess→fix→test`（README:132-159，产物 `.specify/bugs/<slug>/`，最终 `verified|partial|failed`）；assessment = `intake→research→define→shape→decide`（README:164-198，产物 `.specify/assessments/<slug>/`，结论 `go|needs-clarification|kill`）。`docs/overview/history.md:15-21,132-139,155-160` 记载：最初核心序列是 Specify→Plan→Tasks→Implement；converge 于 2026-06 加入，v1.0.0 于 2026-08-21 发布，之后继续扩展成“可组合 harness”。因此“四步”是旧版简化，不是采集日全貌。

`[VERIFIED]` `specify init my-project --integration copilot` 只提供终端侧项目脚手架（`README.md:81-85`）；命令与阶段由 Agent 读模板执行，**不是终端 CLI 子命令**。`specify check` 只检查已安装的 Agent CLI/工具（`src/specify_cli/command_check.py:44-104`），`specify self check` 检查 CLI 版本；均**不是**规格质量检查器（`:109-111`）。Git 初始化与分支是可选 `git` 扩展，默认不装；当前特性由 `.specify/feature.json` 的 `feature_directory` 定位，不依赖 Git 分支（`docs/overview/core.md:25`、`docs/quickstart.md:28`）。

`[VERIFIED]` 还有确定性工作流引擎：`specify workflow add speckit && specify workflow run speckit --input spec="..."`，可暂停后 `status/resume`（`docs/workflows/overview.md:27-34`）。捆绑的 `workflows/speckit/workflow.yml:43-80` 实际链为 `specify → gate(review-spec) → plan → gate(review-plan) → tasks → implement`；**不含 analyze/checklist/converge**。内置步骤类型 14 种，含 `command`、`prompt`、`shell`、`github`、`init`、`slot`、`gate`、`if/switch/while/do-while`、`fan-out/fan-in`、`workflow`（`docs/workflow-steps/types.md:5-22`）。

## 3. 模板、产物格式、编号与脚本

- **Constitution** `[VERIFIED]`：`templates/constitution-template.md:4-49` 为 5 条核心原则 + 自定章节 + Governance + `Version | Ratified | Last Amended`。`templates/commands/constitution.md:77-146` 要求从解析出的模板写 `.specify/memory/constitution.md`、按 MAJOR/MINOR/PATCH 递增、做 Sync Impact Report、检查无残留占位符。它被 plan/tasks/analyze/converge/implement 读取（如 `plan.md:64`、`tasks.md:68`、`analyze.md:108-110`、`converge.md:129-131`、`implement.md:96`）；**约束力来自提示词，不是解析器**。
- **Spec** `[VERIFIED]`：`templates/spec-template.md:26-131` 规定按优先级 P1… 的用户故事（含 Independent Test）、验收场景 Given/When/Then、`FR-001…` 功能需求、`SC-001…` 可度量成功标准、Key Entities、Assumptions；`templates/commands/specify.md:126-138` 限制 `[NEEDS CLARIFICATION]` 最多 3 个。
- **Plan** `[VERIFIED]`：`templates/plan-template.md:1-55,104-111` 含 Branch/Date/Spec 链接、Technical Context（未知标 NEEDS CLARIFICATION）、**Constitution Check（Phase 0 前与 Phase 1 后各一次 GATE）**、Constitution 违规的 Complexity Tracking 表；`plan.md:71-72,112-159` 产出 `research.md`、`data-model.md`、`contracts/`、`quickstart.md`。
- **Tasks** `[VERIFIED]`：`templates/tasks-template.md:16-21` 与 `templates/commands/tasks.md:150-170` 规定严格格式 `- [ ] T001 [P] [US1] 描述 + 精确文件路径`；按 Setup → Foundational → 每个 US 一个 Phase（P1 MVP）→ Polish 分组；测试可选；`tasks.md:197-204` 要求 data-model 的受约束字段以 `data-model.md` 的精确 `Entity.field` 引用。编号与标签由 Agent 生成，不是脚本分配。
- **Clarify / Analyze / Checklist / Converge** `[VERIFIED]`：clarify 每次最多 5 问并把答案回写 spec（`templates/commands/clarify.md:56-135,175-222`）；analyze 为**严格只读**报告，跨 spec/plan/tasks/data-model 找重复、歧义、覆盖缺口、宪法冲突，任务↔需求映射明说是“关键词/显式 ID 模式的推断”（`analyze.md:56-60,116-164`）；checklist 是“需求的单元测试”，只生成/追加、不得自打勾，`[x]` 属 reviewer（`checklist.md:9-37`）；converge 是 **append-only**，只允许在 tasks.md 末尾追加 `## Phase N: Convergence`（`converge.md:59-88,202-232`），缺口类型 `missing|partial|contradicts|unrequested`，严重级 CRITICAL/HIGH/MEDIUM/LOW，新任务如 `- [ ] T042 … per FR-003 (missing)`，不改旧任务、不改代码、不做 diff/git 比较（`converge.md:68-69,154-166,208-224`）。
- **脚本做的 check/trace** `[VERIFIED]`：`scripts/bash/create-new-feature.sh:372-383` 扫描 `specs/` 分配 `NNN` 前缀并写 `.specify/feature.json`（`:469-473`）；`setup-plan.sh:38-61` / `setup-tasks.sh` 只解析并复制模板、填日期；`check-prerequisites.sh:139-188` 只校验特性目录存在、`plan.md` 存在且非空、按 `--require-spec/--require-tasks` 额外校验，并输出 `AVAILABLE_DOCS`。三套语言（bash/powershell/python）都有副本，另有大量 parity 测试。**`scripts/` 不解析 FR/SC/T、不算覆盖率、不运行产品测试、不生成证据**。在 `src/specify_cli` 搜索 `trace`/`verify` 仅命中安装校验、路径校验、版本自检等，未发现确定性的需求追踪/验收器 `[VERIFIED/搜索边界]`。

## 4. Agent、扩展机制与发布方式

`[VERIFIED]` `integrations/catalog.json` 共 **43** 个条目，去掉 `none`（仅共享脚手架）与 `generic`（自带 Agent）后为 **41 个具名 Agent 集成**（目录内 42 个子目录，含 dsh=DeepSeek Harness、claude、copilot、codex、gemini、cursor-agent、opencode、qwen 等）。接入方式有命令文件/技能/TOML/YAML 等；同一命令的调用语法随集成变化，如 Copilot 默认 `/speckit-specify`，Codex `$speckit-specify`，Kimi `/skill:speckit-specify`（`docs/integrations/cli.md:24-34`）。

`[VERIFIED]` 组合原语（`README.md:38-66`、`docs/overview/history.md:90-96`）：

- **内置 catalog**：扩展 5（agent-context、assess、bug、git、github），预设 2（lean、constitution-sync），工作流 3（speckit、bugfix、assess），bundle 2（bugfix、assess）。
- **社区 catalog（HEAD 快照）**：扩展 219、预设 45、工作流 5、bundle 6（`extensions/catalog.community.json` 等；JSON 键计数）。README 明确目录收录不等于审计/背书，社区条目需自行审查后安装。
- **Extension**：manifest（`extension.yml`）+ Markdown 命令 + 可选脚本、配置、hooks、runtime events。hooks 是在核心命令前后“提示 Agent 去调用扩展命令”（如 `extensions/git/extension.yml` 的 `before_specify` 等）；`optional:false` 也只由提示词要求 Agent 调用（`docs/extensions/api.md:708-744`；`templates/commands/*.md` 的 EXECUTE_COMMAND 段）。运行时事件才会**直接执行**命令模板的 `scripts` 并刷新到 Agent 原生事件配置（`api.md:793-835`）。
- **Preset**：对模板/命令/脚本分层覆盖，优先级 项目本地 `.specify/templates/overrides/` > 启用的 presets > extensions > 核心（`docs/presets/overview.md:48-56`）；策略 `replace/prepend/append/wrap`。**Workflow/Step/Bundle**：可恢复的多步自动化、可插拔步骤、按角色打包安装（`docs/bundles/overview.md:3-5`）。`specify artifact list/info` 可查看某个命令/模板由哪层提供。
- **发布**：PyPI 包 `specify-cli`（`uv tool install specify-cli`），也支持 GitHub 源码按 tag 固定版、pipx/uvx；wheel 把 templates/commands/scripts/extensions 等打进 `core_pack` 支持离线（`pyproject.toml:25-66`、`docs/installation.md:7-40`）。发布流水线校验 tag 与 pyproject 版本后构建并发布 PyPI（`.github/workflows/publish-pypi.yml:21-81`）。

## 5. 质量门真相：确定性 vs Agent 自觉

| 层面 | 真实实现 | 判定 |
|---|---|---|
| 脚手架/定位/前置文件 | `init`、`create-new-feature.sh`、`check-prerequisites.sh`、`setup-plan/tasks.sh`；目录、模板、JSON、文件存在与非空校验 | **确定性**，但与需求语义无关 `[VERIFIED]` |
| `specify check` | 仅检测 Agent CLI/工具是否可执行（`command_check.py:44-104`） | 确定性但**不是质量门** `[VERIFIED]` |
| 内置 spec 质量清单 | `specify.md:148-238`：Agent 自建 `checklists/requirements.md`，自评对错、自改 spec、自更新勾选，最多 3 轮 | **提示词 + Agent 自评** `[VERIFIED]` |
| 自定义 checklist | `checklist.md:30-37` 归 reviewer；但“是否遵守”仍靠 Agent/人；无解析器强制 | **约定** `[VERIFIED]` |
| implement 门 | `implement.md:56-88` 扫描 `checklists/*.md` 统计勾选，未勾完则“STOP and ask”用户；用户说 yes 继续；随后 Agent 自己把 task 改 `[X]`（`:169`） | **软门，可被用户覆盖、靠提示词** `[VERIFIED]` |
| analyze / converge | `analyze.md:54-60` 只读报告；`converge.md:145-151` 称“完成声明不是证据”，要求检查当前代码，但仍是 Agent 生成 finding/严重级/Converged 结论 | **Agent 语义评估，自报** `[VERIFIED]` |
| hooks | `optional:false` 仅要求 Agent 输出 `EXECUTE_COMMAND` 并实际调用；`auto_execute_hooks` 被保留但不生效（`api.md:743-744`） | **提示词派发** `[VERIFIED]` |
| workflow 引擎 | `shell` 步骤跑命令并取退出码；`gate` 等人工 approve/reject；运行状态可恢复（`docs/workflow-steps/types.md:9-22,469-480`）；内置 speckit 只在 spec、plan 后设人工 gate | **确定性执行 + 人工审批**，但只限工作流作者声明的步骤 `[VERIFIED]` |
| 仓库脚本测试 | `tests/test_tasks_template_constraints.py:1-5` 自述“These checks inspect the shipped prompts, not LLM behavior” | 只证明模板文字存在，不证明 Agent 会遵守 `[VERIFIED]` |

`[INFERENCE]` 因此 Spec Kit 的质量门大体是“流程脚手架 + 强提示词 + 可选人工 review”：没有不可绕过的机器验收。价值在**让好流程更便宜**，不在**证明实现正确**。

## 6. 工程、测试与维护注意点

`[VERIFIED]`（静态计数）`src/` 308 个 `.py`、约 75,115 行；`tests/` 406 个 `.py`、约 183,892 行、8,682 个 `def test_`（tests/specify_cli 233、integrations 60、extensions 15、workflows 14、contract 10 等）。`.github/workflows/test.yml` 在 ubuntu/windows/macos 上测 Python 3.11/3.14/3.15，定时任务加 3.12/3.13，执行 `uv sync --extra test` + `uv run pytest -n auto`；GitHub Actions 固定到提交 SHA。PowerShell 7+ 为必需，5.1 已弃用（README:73-76、CHANGELOG `1.5.1`）。`pyproject.toml` 还配置 ruff 的 subprocess `shell=True` 防回归规则。

`[INFERENCE]` 维护风险：换版非常快（2025-08 首发至采集日已 256 个 CHANGELOG 版本段，最新发布后立刻进入 `1.5.2.dev0`）；同时维护 41 个 Agent 适配 × 3 套脚本 × 多级扩展/预设/工作流/步骤/bundle 生态，回归面巨大。文档相当坦诚：workflow `shell` 步骤无沙箱、`requires` 只是提示而非运行时门（`docs/workflow-steps/types.md:320`）；捕获的 Agent 输出写入 `state.json`、明文不脱敏（`types.md:151-157`）；`SPECIFY_FEATURE_DIRECTORY` 相对路径可指向项目根之外且不做 containment 校验（`docs/overview/core.md:85`）。

## 7. 截图主张逐条核验

| 截图主张 | 采集日事实与证据等级 |
|---|---|
| 85.2k stars | `[SCREENSHOT CLAIM]` 已过时；采集日 API 为 **156,911 stars**（22:42:18 +08:00）`[VERIFIED]`，约 1.84 倍。截图具体采集时间未知。 |
| “四步流程最完整” | `[SCREENSHOT CLAIM]` 四步是 2025 初始序列/旧版简化；现状是 9 个核心命令 + 可选 3 质量门 + converge 闭环 + bugfix/assess 独立流程。“最完整”是课程评价，不可客观测量 `[VERIFIED/部分]`。 |
| GitHub 官方 | `[VERIFIED]` 仓库属 `github/spec-kit`、LICENSE 版权 GitHub；但 `docs/overview/history.md:44-61` 记载 2026-01-22 起由社区维护者 Manfred Riem 领导。宜表述为 GitHub 组织下的 MIT 开源项目。 |
| Python（typer/rich） | `[VERIFIED]` 是 Python ≥3.11，CLI 用 typer/click/rich 构建；不止二者，共 11 个运行时依赖（`pyproject.toml:3-19`）。 |
| 28+ Agents | `[SCREENSHOT CLAIM]` 作为下界仍真但过时；实际 catalog 43 条 = 41 个具名集成 + none/generic（`integrations/catalog.json`）`[VERIFIED]`。 |
| “Constitution 深度约束、项目级规则强制执行” | `[SCREENSHOT CLAIM→部分]` 宪法确被各阶段读取、plan 有 Constitutional GATE，analyze/converge 对 MUST 违规给 CRITICAL；但无解析器/校验器真正拦截，属 Agent 自觉 `[VERIFIED]`。 |
| “需求→代码全流程 / 全生命周期” | `[VERIFIED/有边界]` 文本层面覆盖 constitution→specify→plan→tasks→implement→converge 与可选分析门；**没有 archive 命令**，交付后 `spec/plan/tasks` 的保留与演化明确留给团队自选（`docs/how-to/persisting-specs.md:1-7,41-73,146`）；也没有确定性 verify/trace。 |
| “适合 Greenfield 大型项目” | `[SCREENSHOT CLAIM]` 课程定位；文档同时把 Greenfield、创意探索、Brownfield 列为 SDD 适用路径（`history.md:6-13`），但无对照实验能支持适合大型项目的结论。 |

## 8. 对 SpecHelix 的 5 条可执行融合建议 `[RECOMMENDATION]`

1. **把编号升级为可机检契约，让 `spechelix check` 真正“检查”**：保留 Spec Kit 已被用户熟悉的 `US#/FR-###/SC-###/T###/[P]/[US#]`、`Entity.field`、source-ref 语法，但用标准库解析 Markdown，确定性输出 JSON 报告与非零退出码：重复 ID、无任务覆盖的 FR/SC、悬空任务引用、无文件路径任务、残留 `[NEEDS CLARIFICATION]`/TODO、`constitution.md` 空模板、证据缺失等。Spec Kit 把覆盖映射留给 LLM 推断（`analyze.md:118`）。
2. **吸收 converge 的 append-only 循环，但用 `spechelix prove` 证据替代自评**：采用“只追加 `## Phase N: Convergence`、保留旧任务、`source-ref` + gap-type”的稳定语义；机械缺口由 `check` 生成，Agent 只补充语义缺口（contradicts/unrequested）。任何任务 `[x]` 或“已实现”必须关联证据记录：命令 argv、cwd、开始/结束时间、exit code、stdout/stderr 摘要或哈希、Git HEAD/受控文件 SHA-256。无证据或过期证据→状态只能是 `claimed/unverified`，不写 `pass`。
3. **把 Constitution 做成“可读散文 + 可执行规则”**：保留语义化版本、修订报告、治理条款；每条 MUST 追加稳定 `C-###`、严重级与执行方式 `check`（可机检，如必须存在 ADR、路径禁令、禁止依赖）、`review`（需实名人工签署+时间）、`agent`（仅提示，不得计入 proven）。`plan` 的 Constitution Check 自动列出规则 ID 与检查结果；`check` 对 `check` 类硬失败。
4. **单一模板源 + 分层覆盖 + 来源清单，避免多 Agent 漂移**：以仓库为唯一模板源，参考 Spec Kit 的 `项目 override > preset > extension > 核心` 优先级并只实现项目 override（v1 不做市场）；`init/new` 记录已安装模板/规则名、版本、SHA-256 与渲染后文件哈希到 manifest，生成的 Agent 技能里带版本戳；`doctor` 检测被手改/过期/缺少的托管文件，`status` 展示覆盖层来源。Spec Kit 的 `artifact info`、受管文件哈希保留用户修改的思路可直接借鉴但大幅缩减。
5. **用最小 `prove` 执行器 + 风险路由，而不是重造工作流平台**：`prove` 读取项目声明的检查（推荐 argv 数组而非 shell 字符串，支持 timeout、cwd、env 白名单、输出脱敏），逐条 `subprocess` 执行并落不可变运行记录；`next` 根据改动风险（是否触碰公共接口/数据/权限/迁移）在短路径（specify→plan→tasks→implement→converge 或更轻）与完整路径（clarify/analyze/review/prove 门）间给出建议并解释理由；人工审批作为显式、可追溯记录。可借鉴 Spec Kit 的可恢复 run 状态、`gate` 与 `shell exit_code`，但只做 SpecHelix 需要的三种原语，不引入 14 种节点类型。

## 9. 不应照搬的 3 点 `[RECOMMENDATION]`

1. **不要把 Markdown 提示词与 Agent 自评当强制质量门。** 证据：`specify.md:148-238` 自建并自勾 requirements.md；`implement.md:56-88` 遇未勾选只询问用户，`:169` 由 Agent 自标 `[X]`；converge 的 “Converged” 是同一 Agent 的报告；hooks 的 mandatory 也只是提示词。SpecHelix 若使用“proven/pass”字样，必须只能由 CLI 执行的检查结果签发，否则改名为 `claimed`。
2. **不要复制它的体量、依赖与生态运营。** 75k LOC Python + 8.7k 测试函数、11 个运行时依赖（含 mcp/pydantic/lark）、41 个集成、5 种可组合原语、两套社区目录（219 个扩展等）与多语言脚本三份实现，与 SpecHelix 的零第三方运行时依赖、可交付、可维护目标直接冲突。只借模板语法、分层覆盖、append-only 收敛、来源清单等最小概念；插件市场、MCP 服务、预设 DSL、完整工作流引擎都应推迟。
3. **不要把变更治理、归档与安全边界留给外部约定。** Spec Kit 的 Git 分支是可选扩展，状态靠 `feature.json`；converge 明确不是 diff/不跟踪变更；交付后归档/保留无自动实现，全交给团队自选（`persisting-specs.md:1-7,146`）；workflow shell 无沙箱、捕获 Agent 输出明文持久化、特性路径可越出项目根（`types.md:151-157,320`；`core.md:85`）。SpecHelix 既然承诺 `archive`、`trace/prove` 与 Brownfield 安全，就必须自己实现显式变更/归档/证据脱敏和路径 containment，不能以“用户自己约定”补全“全生命周期”。

## 10. 未核实项与边界

- 仅 `--depth 1` 静态阅读；历史/维护者更替依据 `history.md`、CHANGELOG 与在线 API。未运行上游安装脚本、未初始化项目、未驱动 Agent 执行命令，Agent 遵守度未实测；未跑 pytest，测试为静态计数。
- “无确定性追踪器”来自 `src/specify_cli` 的 `trace/verify` 搜索与命令行结构，不能排除第三方扩展自行实现。41 个集成只验证 catalog 条目，未测功能等价/维护同步；社区 catalog 未审计；AtomGit 仅验证页面可达，未校验 SHA。
