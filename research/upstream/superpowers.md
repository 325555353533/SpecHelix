# Superpowers 上游深度核验报告

> 采集：2026-12-25 22:41 +08:00；仓库：`D:\d盘\spechelix\research\_repos\superpowers`。仅静态阅读+git 元数据，**未运行上游安装脚本或测试**。相对路径均从该仓库根起算。标记：[VERIFIED] 仓库/命令直证；[SCREENSHOT CLAIM] 截图主张；[INFERENCE] 推断；[RECOMMENDATION] 建议。

## 0. 版本基线 [VERIFIED]

| 项 | 实测 | 证据 |
|---|---|---|
| 远端/默认分支 | `origin` = `https://github.com/obra/superpowers.git`；默认 `main` | `git remote -v`；`git symbolic-ref refs/remotes/origin/HEAD` |
| HEAD/提交 | `522986dabe61efd8bee711a6ffe30df679cf6195`；`2026-12-11T16:00:15-08:00`（北京 12-12 08:00）；`Release v7.1.0…` | `git rev-parse HEAD`；`git show -s --format=%cI%n%s HEAD` |
| 版本/tag | `v7.1.0`（annotated，tag 对象 `c14dfd8a…`，peeled=HEAD）；`package.json` 等 12 处为 7.1.0 | `git ls-remote https://github.com/obra/superpowers.git refs/tags/v7.1.0^{}`；`git tag --list` |
| License | MIT，Copyright (c) 2025 Jesse Vincent | `LICENSE:1-3`；`.claude-plugin/plugin.json` 的 `license: MIT` |
| 规模 | `--depth 1`，is-shallow=true；239 个非 `.git` 文件；15 个含 `SKILL.md` 的技能；`tests/` 20 个目录 | `git rev-parse --is-shallow-repository`；目录计数 |
| AtomGit 镜像 | `HEAD`、`refs/heads/main`、`refs/tags/v7.1.0^{}` 三值同 GitHub（`522986d…`） | `git ls-remote https://atomgit.com/GitHub_Trending/su/superpowers.git HEAD refs/heads/main 'refs/tags/v7.1.0^{}'` |

克隆命令：`git -c core.longpaths=true clone --depth 1 https://github.com/obra/superpowers.git D:\d盘\spechelix\research\_repos\superpowers`。

## 1. 工作流与约束强度

[VERIFIED] `README.md:308-324` 主链：`brainstorming → writing-plans → using-git-worktrees → subagent-driven-development 或 executing-plans → test-driven-development → requesting-code-review → finishing-a-development-branch`；324 行称“Mandatory workflows, not suggestions”。38-46 行卖点是先追问意图并分块确认，再出“给没品味的热情初级工程师也能执行”的计划，随后子代理逐任务实现+审查，可连续自主数小时。约束分三层：

- **机制层仅注入**：`hooks/hooks.json` 只有 `SessionStart`（`startup|clear|compact`），`hooks/hooks-cursor.json` 只有 `sessionStart`；`hooks/session-start` 只读 `using-superpowers/SKILL.md` 并输出 `additionalContext`。`.codex-plugin/plugin.json` 的 `"hooks": {}` 是刻意留空，`docs/porting-to-a-new-harness.md:239-242` 说明 Codex 原生展示技能、无 session-start hook。全仓无 PreToolUse/PostToolUse、写文件或提交拦截。
- **指令层是主体**：`brainstorming:306-321` 的 `<HARD-GATE>` 只是 XML 标签；TDD 的 `NO PRODUCTION CODE WITHOUT A FAILING TEST FIRST`（31-45）、systematic-debugging 的 `NO FIXES WITHOUT ROOT CAUSE INVESTIGATION FIRST`（14-20）、executing-plans 的 Never on main（24-26）、requesting-code-review 的强制评审（12-23）全是提示词，另有 Red Flags 与反合理化表。
- **人的决定点**：批准设计（brainstorming 306-321）；审计划并选执行方式（writing-plans 179-204）；worktree 同意（using-git-worktrees 45-49）；merge/PR/保留/丢弃（finishing 92-121、176-201，丢弃须键入 `discard`）。

[VERIFIED] **brainstorming**：先列 2-3 个真备选再设计（30-36、190-201）；规模分档（248-253）——整项改动一条消息可展示完则无设计文档/计划，小改写短设计，项目写完整设计并派新子代理 builder check（287-304）；设计存 `docs/superpowers/specs/YYYY-MM-DD-<topic>-design.md` 且按路径提交（280-285）；spike 与用户明确弃问是例外，spike 转正式须重回闸门（314-317）。
**writing-plans**：存 `docs/superpowers/plans/YYYY-MM-DD-<feature>.md`（16）；头含 Spec 路径、Global Constraints、Review Focus（54-90）；每任务列精确 Files/Interfaces 及“写失败测试→跑→最小实现→跑→提交”步骤与 Expected（92-138）；自查覆盖/粒度/类型/比例（163-177）；必须人工审计划（179-198）后才选 SDD 或 inline。
**执行/收尾**：worktree 先检测是否已隔离（using-git-worktrees 16-49），优先宿主原生工具（55-77），回退 git 须确认目录被 ignore（98-110）、基线测试干净（143-154）。finishing 必须重跑全量测试（29-41），不删未提交文件（14-27）。systematic-debugging 四阶段，三次修复失败后停手质疑架构（191-212）。
**少数确定性脚本**：`executing-plans/scripts/task-done:43-60` 跑调用者给的测试命令，仅 `rc==0` 才把完成行写 ledger；`subagent-driven-development/scripts/review-package:44-47` 检查基线祖先/空区间（exit 3）。它们不能证明测试有效或先红后绿。

## 2. TDD、评审、验证

[VERIFIED] **TDD**（`test-driven-development/SKILL.md`）：RED→Verify RED→GREEN→Verify GREEN→REFACTOR（47-206）。RED 必须因功能缺失失败，报错或直接通过不算（113-128）；先实现后测试须删掉重来（37-45）；GREEN 最小实现；收尾跑项目全量测试（185-193）；bug 先写复现失败测试（317-321）。实现者报告必须写 TDD Evidence：RED 命令/失败输出/原因 + GREEN 命令/输出（`implementer-prompt.md:130-155`）；计划步也要求 `Expected: FAIL/PASS`（writing-plans 108-137）。

[VERIFIED] **评审**：`requesting-code-review/SKILL.md:12-23` 要重大功能与合并前必审；评审员拿人工构造的上下文而非主会话历史，只读且不得再派子代理（`code-reviewer.md:50-61`）；问题分 Critical/Important/Minor，Critical 立修、Important 修完再前进（39-47）。**v7.1.0 不是两个独立任务评审员**：`README.md:361` 写 `single-pass task review (spec compliance + code quality)`；`task-reviewer-prompt.md:15-19,94-188` 由同一评审员一次读 diff，分别给 Spec Compliance（✅/❌/⚠️）与 Task Quality（Approved/Needs fixes）两裁定。第二道是全部任务后的 whole-branch review（`subagent-driven-development/SKILL.md:326-330`；`references/final-review.md:15-34`）。评审员不信任报告（task-reviewer 64-72）但不重跑测试套件（73-92）——它审代码与别人报告的测试证据，RED 非独立复验。

[VERIFIED] **验证**：`verification-before-completion/SKILL.md:14-36` 要求本次新跑完整命令、读全输出/退出码才可称完成；40-48、100-103 明言代理成功报告≠证据、须查 VCS diff；回归测试须“写测试通过→回退修复则失败→恢复再通过”（82-86）。边界：`task-done` 只验 exit 0；测试有效性、先红后绿仍靠自律+报告+diff 评审，不是反作弊证明。

## 3. 多 Agent 委派、隔离与“两阶段评审”

[VERIFIED] 两模式：`subagent-driven-development`（每任务新实现者+每任务评审+最终全支评审；最彻底也最贵）与 `executing-plans`（同会话 inline 实现，仅最终一次全支评审；最省）。`writing-plans:187-198` 让用户选并说明代价；`executing-plans:59-68` 承认长计划后段受上下文压缩影响。

- **隔离**：SDD SKILL 8-12：子代理绝不继承会话历史，只收精确构造的任务。`scripts/task-brief` 写独立 brief，实现者只读自己任务、不读全 plan（207-229）；详细报告落盘，主控只收 ≤15 行状态（`implementer-prompt.md:130-155`）；评审者读 brief+报告+diff 包（commit 列表、stat、`git diff -U10`），不把大 diff 灌进主控上下文（258-298；`scripts/review-package`）。
- **角色/并发**：实现者不得再派子代理或评审者（implementer-prompt:52-62）；评审者不得派代理、不得改 worktree/index/HEAD（task-reviewer-prompt:52-62）；**绝不同时派多个实现者**（SDD:240）；仅无共享状态的独立故障域可并行（`dispatching-parallel-agents/SKILL.md:36-45,129-134`），回来主控查冲突并跑全量测试（161-167）。OpenCode 结构化识别子会话并跳过 bootstrap（`.opencode/plugins/superpowers.js:149-160,259-266,366-372`）；Hermes 跳过 `platform=="subagent"`（`.hermes-plugin/__init__.py:108-125`），防 worker 重启 brainstorming。
- **模型/修复**：按难度选模型，最终全支评审用最强；派单须显式指定（SDD:144-179）。每任务最多 5 轮“修复+范围重审”；1-3 轮恢复原实现者，4-5 轮换新并升档；重审只判原 finding 是否 ADDRESSED 与 fix diff 新破坏（`references/fix-loop.md:20-51`）；满 5 轮主控逐项裁决写 ledger，禁静默丢弃（59-77）。最终评审最多一波修复+一次范围重审（`references/final-review.md:27-40`）。所以“两阶段”实为任务级双裁定→全支最终评审，不是两名独立任务评审。

## 4. 平台、hooks 边界与安全

[VERIFIED] `README.md:56-306` 有 16 个安装小节（Codex App/CLI 分列；Claude Code、Antigravity、Cursor、Devin CLI、Factory Droid、Gemini CLI、GitHub Copilot CLI、Grok Build CLI、Kimi Code、OpenCode、Pi、Qwen Code、Hermes Agent、Muse 共 15 个产品）。自带 11 套原生适配：`.claude-plugin`、`.codex-plugin`、`.cursor-plugin`、`.devin-plugin`、`.kimi-plugin`、`.antigravity-plugin`、`.muse-plugin`、`.hermes-plugin`、`.opencode`、`.pi`、`gemini-extension.json`；Droid/Qwen 等复用 Claude 兼容清单（`porting:124-130`）。三形态（porting 86-106、228-272）：A 会话启动 hook 注入（Claude/Cursor/Copilot）；B 进程内插件改消息数组（OpenCode/Pi）；C 扩展自带 `GEMINI.md` 指令（Gemini）。硬要求仅“每会话自动注入 bootstrap”，其余可降级（110-118）。

**hooks 边界**：只注入上下文，不拦截权限、写入、测试或提交。Windows 下 `hooks/run-hook.cmd` 找不到 Git Bash 就 `exit /b 0` 静默跳过；OpenCode/Pi/Hermes 走 JS/TS/Python 生命周期，不依赖 shell hook。`porting:244-250` 提醒有 hooks.json 不等于有可注入的 SessionStart 事件。

**安全**：可视化伴侣可选。`skills/brainstorming/scripts/server.cjs:100-150,339-351` 默认绑 `127.0.0.1`，每会话密钥；HTTP/WS 都要 key 或 cookie 且常量时间比较。`visual-companion.md:48-58` 要求提供完整 `?key=` URL；`--host 0.0.0.0` 可跨机但仍需 key；状态/启动文件可能含密钥。默认 logo 从 primeradiant.com 加载并带版本号，不含项目/prompt 内容，可用 `SUPERPOWERS_DISABLE_TELEMETRY` 等关闭（README 398-400）。OpenCode 建议 pin tag（`.opencode/INSTALL.md:77-86`）。

## 5. 工程、测试、发布、许可

[VERIFIED] 15 个技能正文为 Markdown；`package.json` 零 npm 依赖、`type: module`，但自带 Node 零依赖 `server.cjs`、Bash SDD 脚本、JS/TS/Python 平台适配——技能“语言无关”只指正文，并非无运行时代码（`skills/**/scripts`、`.opencode`、`.pi`、`.hermes-plugin`）。

**测试**（`docs/testing.md:3-6`）：`tests/` 是插件非 LLM 代码（Bash/Node/Python，20 个目录）；`evals/` 是真实 LLM 会话行为评估，位于外部 `prime-radiant-inc/superpowers-evals`，**仓库未跟踪任何 `evals/` 文件**（`git ls-files | Select-String '^evals/'` 无输出），需另 clone 并装 bun；文档称 live eval 3-30+ 分钟、以宽松权限跑真实 Agent，仅静态检查适合公共 CI（27-37）。

**发布**（`docs/releasing.md`）：semver + annotated `vX.Y.Z`；先 dev、再 dev→main 两 PR，随后 tag、GitHub Release、更新外部 marketplace、构建 Codex 包（7-11、74-119）；`.version-bump.json` 管 12 个版本字段，bump 脚本需 jq/yq（53）。`README.md:378` 一般拒收新技能贡献；`AGENTS.md` 要技能改动附 eval 证据、真人写 PR 摘要、披露模型/harness，并自述 94% 拒绝率（未独立核验）。

**许可**：根 LICENSE 为 MIT（©2025 Jesse Vincent）。并非单一许可：`CODE_OF_CONDUCT.md:124-130` 改编自 Contributor Covenant 3.0（CC BY-SA 4.0）；`skills/writing-skills/references/anthropic-best-practices.md` 据 `writing-skills/SKILL.md:20` 是 Anthropic 官方指引，未检到单独许可/版权声明，再分发条件不能从仓库确认（[INFERENCE]，非法律意见）；`RELEASE-NOTES.md` Credits 称受 Amplifier patterns 启发并致谢贡献者。复用须保留 MIT 文本并列 NOTICE；CC BY-SA 与来源不明文档不要整段复制。

## 6. 截图主张逐条核验 [SCREENSHOT CLAIM]

| 主张 | 结论 | 证据 |
|---|---|---|
| 定位：技术设计→归档/交付；重思考、设计图纸+BDD 验收标准 | **部分不成立**：有设计→计划→实现→评审→合并/PR；无独立归档/增量规格；“BDD 验收标准”无对应物 | README 308-324；finishing 全文；`git grep -n -i -w -E 'BDD\|Gherkin\|Cucumber'` 无命中（exit 1）；计划用可执行测试代码，非 Given/When/Then |
| “最自动”、Skills 自动化流程 | **相对/夸大**：自动的是每会话注入 bootstrap 与按 description 触发；纪律靠模型遵守，hook 不拦截 | hooks.json；porting 86-106、239-250 |
| “自动 TDD 纪律执行” | **非自动强制**：规则硬，但靠自律+报告；task-done 只查 exit code | TDD 31-45、113-206；task-done 43-60；implementer-prompt 135-138 |
| “BDD 内置” | **不成立**：零 BDD/Gherkin/Cucumber/behavior-driven；只有设计文档、任务计划、TDD、人工验收清单 | 同上 grep；TDD/verification 全文 |
| “6 个主流 AI Agent” | **过时**：README 16 安装小节、15 产品；11 套原生适配 | README 56-306；目录 |
| “Markdown Skills（语言无关）” | **部分成立**：15 技能正文是 Markdown；另有 Node/Bash/JS/TS/Python 运行时，SDD 强依赖 Bash | `skills/**/scripts/*`；`.opencode`；`.pi`；`.hermes-plugin` |
| “像老师傅带徒弟约束 Agent 行为” | **成立为设计意图**：HARD-GATE/Iron Law/Red Flags/反合理化表密集；非硬执行 | brainstorming 306-335；TDD 222-254；verification 50-73 |

## 7. 对 SpecHelix 的 5 条可执行融合建议 [RECOMMENDATION]

1. **`prove` 做真证据门**：每条证据记 `{spec_hash, base_sha, head_sha, task, command, exit_code, log_sha256, run_at, actor}`；重跑并核 SHA，缺项或失败不可记 passed；补“回退修复→测试失败→恢复→通过”的 RED 反证；Critical/Important 未关即 `check` 失败。纯标准库、无 LLM。
2. **吸收 SDD 产物协议为 CLI**：`spechelix next --brief <task>` 生成只含该任务+全局约束+Interfaces 的 brief；`review build --base --head` 生成 commit list+stat+`diff -U10` 文件；`review record` 收 `spec_compliance`、`quality` 两裁定及 finding 级别/状态；缺任一裁定由 `check` 拒收。任务评审双裁定，全部完成后再做最终全支评审。
3. **规模自适应+显式批准状态**：规格元数据记 `tier: tiny|small|full`、`approved_by/at/hash`；tiny 展示整段 diff 即批准且免计划，small 用短设计，full 用设计+builder check+计划审阅；缺批准 hash 时 `next`/`prove` 拒入实现；spike 标 `throwaway`，不得进发布证据。
4. **多 Agent 角色契约**：controller 只协调+写账本；implementer 单任务单写者、只拿 brief；reviewer 只读且不再派；最终评审最强模型独立上下文；实现串行，仅独立调查/不相交写域并行。模板与 `check` 强制 fix-loop 上限 5、4-5 轮升档、写 `Ruling` 并在最终验收/PR 全列；规格层变更仍必须人/owner 批准。
5. **单一技能源+薄适配+可执行自检**：`skills/*/SKILL.md` 为唯一文本，工具映射 `references/<agent>-tools.md`，适配器只注入 bootstrap；`spechelix doctor --agent <name>` 验证注入与输出字段符合宿主格式、缺 bash/子代理能力时明确降级。兼容 Superpowers 仅做计划/技能格式显式适配，不冒充官方插件。

## 8. 不应照搬的 3 点 [INFERENCE+RECOMMENDATION]

1. **把“铁律/HARD-GATE/Red Flags”当确定性门禁**：它们只是提示词；上游 OpenCode 代码自注 `<SUBAGENT-STOP>` 依赖模型遵守“not reliable”（`.opencode/plugins/superpowers.js:149-160`）。只堆“必须”却无 CLI/证据校验，会重演“自动 TDD”的落差。
2. **默认全套重流程与控制器越权自治**：每任务新实现者+评审+最终评审昂贵，上游自己有 inline 与 tiny 快路。SDD 19-31 允许控制器运行中自行裁决计划冲突并继续；实现歧义可授权，但规格/验收标准变更必须显式回审批与版本化，不能由实现者改判。
3. **把 11 套适配、Node 可视化、外部 eval 与第三方文本整包吞入核心**：SpecHelix 要求 Python 3.11+ 零第三方运行时依赖；Node/Bash 工具链扩大维护面；CC BY-SA 的 CoC 与来源不明的 Anthropic 文档不宜复制。只借协议/模板/思想，保留自己的许可与归属。

## 9. 未核实与限制

- 只做静态核验与引用比对；未运行安装、hooks、SDD 脚本或 LLM 测试，故 `RELEASE-NOTES.md` 中行为数据（如“15/35→6/35”）只是上游自述，未独立复现。
- AtomGit 仅核对 `HEAD`/`main`/`v7.1.0^{}` 与 GitHub 相同，未逐文件 diff；浅克隆不能核对完整历史或旧版差异，本研究只对 `522986d` 负责。
- 未收集 star/下载量；`AGENTS.md` 的 94% 拒绝率未核验；`anthropic-best-practices.md` 许可归属存疑，需上游/法务确认（非法律意见）。
