# OpenSpec 上游深度核验报告

> scout-openspec｜采集日 2026-12-25（Asia/Shanghai）｜`https://github.com/Fission-AI/OpenSpec`
> 下文相对路径均相对浅克隆根 `D:\d盘\spechelix\research\_repos\openspec`。**静态阅读**：未运行上游安装脚本、构建或测试。

## 0. 采集事实 [VERIFIED]

| 项 | 值 | 证据 |
|---|---|---|
| 远端/默认分支 | `https://github.com/Fission-AI/OpenSpec`；`origin/HEAD -> origin/main` | `git remote -v`、`git branch -a` |
| HEAD | `4f1cfc7be541eb04ecb11f4356d2642bdf6c9d17`；`2026-12-25T04:31:13Z`；Chris Paliqaw；`feat(skills): shorten Propose … (#2484)` | `git rev-parse HEAD`；`git log -1 --date=iso-strict` |
| 包/版本 | `@fission-ai/openspec` **2.4.2**，ESM，Node `>=22.20.0`，pnpm 10.34.5 | `package.json:2-3,18-20,59-61`；npm registry latest 亦 2.4.2 |
| License | **MIT**，`Copyright (c) 2025 FISSION AI INC` | `LICENSE:1-3`；`package.json:17` |
| 社区快照 | stars **77,828**，forks 5,316，open issues 278，`archived=false`（22:42 CST） | `https://api.github.com/repos/Fission-AI/OpenSpec` |
| AtomGit 镜像 | `https://atomgit.com/GitHub_Trending/op/OpenSpec` HTTP 200；前端渲染页，未比对 HEAD | `Invoke-WebRequest` |

## 1. 工作流：v2 改为技能制，verify 不在默认档

**[VERIFIED]** CLI 实际注册（`src/cli/index.ts`）：`init/update/list/show/validate/archive/new change/status/instructions/templates/schemas/schema/config/store/workset/preset/doctor/context/lifecycle/completion/feedback/version/view` 等；旧 `change …` 已 deprecated（566、589 行）。**无 `openspec verify/apply/propose` 子命令**。

**[VERIFIED]** 2.0 起**只安装 skills**，不再生成 `/opsx:*` 命令文件（`CHANGELOG.md:180-190`）；技能共 12 工作流 + 路由 `openspec`（`src/core/config.ts:6-20`），如 `openspec-propose / apply-change / verify-change`。**默认 `core` 档**：`propose/explore/apply/update/sync/archive`；**扩展档**再加 `new/continue/ff/verify/bulk-archive/onboard`（`src/core/profiles.ts:13-29`）——`verify` 默认不装，需 `openspec config profile` + `openspec update`。

**[VERIFIED]** 默认 schema `spec-driven`：`proposal → {specs, design} → tasks → apply`（`schemas/spec-driven/schema.yaml:4-48,199-273`）；依赖是使能而非关卡，`design` 可跳（`docs/concepts.md:458`）。`propose` 一次生成工件；`apply` 由 Agent 逐项实现并**自勾 `- [ ]`→`- [x]`**（`skills/openspec-apply-change/SKILL.md:113-121`）。README 演示实为 `explore(可选)→propose→apply→archive` 四步（`README.md:44-72`），不是固定三步。

**[VERIFIED]** `archive` 是确定性 CLI：校验（除 `--no-validate`）→确认（非交互/JSON 必须 `--yes`）→delta 合并入 `openspec/specs/`→整目录移到 `openspec/changes/archive/YYYY-MM-DD-<name>/`（本地日期，`src/utils/date.ts`；`src/core/archive.ts:1672`；`docs/cli.md:743-756`）。**未完成任务仅警告**，`--yes` 下继续（`archive.ts:1630-1658`）；`validate --archived` 另查归档任务勾选（`docs/cli.md:601-608`）。

**[VERIFIED] verify 真实语义**：仅扩展档技能 `skills/openspec-verify-change/SKILL.md` 的提示词工作流，非 CLI、不阻断归档。三维真实：**Completeness / Correctness / Coherence**（SKILL 69-74；`docs/reviewing-changes.md:100-119`）。判定靠「search codebase for keywords」「likely exists」「reasonable inference, don't require perfect certainty」（SKILL 101-146,211-217），明确 advisory；不跑测试、无退出码门、不落证据文件，缺证时标 `Not verified/Not applicable`。而 `openspec-sync-specs` 是 Agent 直改主规格的另一条路（该 SKILL:14）。

## 2. 目录、delta、归档与可追溯性

**[VERIFIED]** 结构（`docs/cli.md:148-159`；`docs/concepts.md:58-68,188-197`）：`openspec/specs/<capability>/spec.md`；`openspec/changes/<change>/{proposal.md,design.md?,tasks.md,.openspec.yaml?,specs/<capability>/spec.md}`；`changes/archive/YYYY-MM-DD-<change>/`；`config.yaml`；可选 `openspec/schemas/<name>/`。自举：48 个主 spec + 在途 change。

**[VERIFIED]** 主规格：`## Purpose` + `## Requirements` + `### Requirement:` + `#### Scenario:`，要求含 `SHALL/MUST` 且每需求至少一个场景（`docs/concepts.md:80-111`；`src/core/validation/constants.ts:29-43`）。Delta 四类：`## ADDED/MODIFIED/REMOVED/RENAMED Requirements`（schema.yaml 96-100）。归档：ADDED 追加；MODIFIED **整块替换**（须带全量场景）；REMOVED 删；RENAMED 只改标题。RENAMED 的写法定为 `- FROM:` 行写 `### Requirement: Old`、紧随的 `- TO:` 行写 `### Requirement: New`，不成对则拒（`src/core/specs-apply.ts:229-243`；`test/core/parsers/renamed-pair-integrity.test.ts:33-40`；`skills/openspec-sync-specs/SKILL.md:231-234`）。删空能力须显式 `retire_capabilities: true`（`docs/writing-specs.md:59`、`docs/cli.md:707-748`）。**文档滞后**：`docs/concepts.md:391-398`、`docs/writing-specs.md:53-59` 只列前三类、漏 RENAMED；以 schema 与代码为准。

**[VERIFIED]** 任务：`## N.` 分组 + `- [ ] X.Y …`，仅 `x` 算完成（schema.yaml 210-214）；CLI 只统计文本复选框，**不绑定代码、测试或 commit**。

**[VERIFIED+INFERENCE] 可追溯性边界**：归档保留整套 proposal/design/tasks/delta，提供**变更级**的「为什么」；但主 `spec.md` 可变、需求仅标题名，无稳定 ID/版本图；归档**不写**「主规格条目←change/commit/测试」反向记录。`archive.ts` 的 SHA-256 只用于并发检测与回滚（401-465、907），不是持久溯源清单。所谓「像 Git 管规范」实为 Git 托管 Markdown + 目录归档，非内建 VCS；「审核」只是人工确认 + 结构校验。

## 3. Agent/工具适配：数量远超 24+，但非零耦合

**[VERIFIED]** `src/core/config.ts` 的 `existingTools` 有 **49** 项（含 `DeepSeek Harness`→`.dsh`、通用 `agents`），`AI_TOOLS` 还并入 npm `skills` 包动态 agent（160-170 行），故 **≥49**。README 称「30+」（153、176 行）；`docs/cli.md:117` 仅列 43 个旧 ID。**「24+」已低估**。

**[VERIFIED]** 默认 `delivery: 'skills'`（`src/core/global-config.ts:48-54`），且 delivery 已 retired（268-272）；`docs/cli.md:85` 的「delivery both」过时。`init/update` 把生成物写入共享 `.agents/skills/openspec-*/SKILL.md`，按工具建链接或复制（`src/core/shared/skill-paths.ts:33-51`）；`skills/` 是模板生成物并有 parity 测试（`skills/README.md`）。`allowed-tools: Bash(openspec:*)` 只预放行 openspec、**不限制**其他 Bash/Read/Write（`src/core/shared/allowed-tools.ts:1-8`），技能自认只是 prompt 契约、非可执行检查（`docs/cli.md:931`；apply SKILL:89）。结论：**无厂商/IDE 锁定**（MIT、Markdown、通用技能目录），但依赖 openspec CLI（Node≥22.20）与 Agent 遵从性，称「零锁定」不严谨。

## 4. LLM 依赖：确定性内核只到结构/增量，正确性靠 LLM

**[VERIFIED]** `validate/archive/new change/status/instructions` 纯 TypeScript、无 LLM。`validate` 查必填段、SHALL/MUST、场景、ADDED 重复、MODIFIED 命中主规格且不丢场景、RENAMED 成对、跨节冲突、skip_specs（`src/core/validation/validator.ts:157-170` 及 175-360）；`archive` 另有占位、原子移动、回滚、路径限制等保护（`src/core/archive.ts`、`src/utils/spec-path-containment.ts`）。`--json` 有逐字段契约（`docs/agent-contract.md`）。

**[VERIFIED]** 不覆盖：代码是否实现需求、场景是否有测试、design 是否遵守、任务是否真做完——只由 verify 的 LLM 猜测（§1）或 Agent 自改复选框。**没有** verify 报告 JSON/证据文件/退出码，**没有**测试执行或需求-测试映射。故确定性门 ≠ 交付正确性门。

## 5. 工程、测试、发布治理与安全

**[VERIFIED]** TS/ESM + Commander；`src/` 252 文件；运行时依赖 13 个包（commander、zod、yaml、diff、chalk、ora、cross-spawn、tinyglobby、@inquirer、skills 等，`package.json:75-89`），非零依赖。Vitest：`test/` 305 文件，其中 251 个 `*.test.ts|spec.ts`，粗计约 4,178 处 `it/test`（静态计数，未执行）。CI：ubuntu/macos/windows 分片，Node 22.20/22/24，build+test+lint（`.github/workflows/ci.yml`）；CodeQL、Dependabot、依赖审查、secret scanning、`pnpm audit`、Actions 固定 SHA（`SECURITY.md`）；Changesets + npm OIDC 发布（`release-prepare.yml:1-60`）。治理：**PR 仅限维护者与被邀请者**（`CONTRIBUTING.md:5-10`），`MAINTAINERS.md` 仅 2 名核心维护者（巴士系数风险）。

**[VERIFIED] 安全**：本地 CLI、无服务端；telemetry 默认 **opt-out**（命令名+版本+UUID，`OPENSPEC_TELEMETRY=0`/`DO_NOT_TRACK=1` 可关）；`openspec update` 可交互确认后全局 npm 自升级；无 postinstall；发布包仅 `dist/ bin/ schemas/`。**风险 [INFERENCE]**：`--tools all` 改写多工具目录需审 diff；技能放行 openspec 但 Agent 仍可改代码，审计靠 Git/最小权限；第三方依赖有供应链面。

## 6. 截图主张逐条

| 主张 | 判定 | 依据 |
|---|---|---|
| Spec 版本管理；像 Git 管代码 | **部分成立/表述不准** | Git 托管 Markdown + 目录归档；无内建版本图/稳定 ID/反向溯源（§2） |
| TypeScript / Node.js | **成立** | package.json；Node≥22.20.0 |
| 20+ Agents | **过时低估** | `existingTools` 49 项 + 动态 agent，≥49；README 30+ |
| 只覆盖「规范文档→任务拆解」 | **不准确（低估）** | 还含 apply、archive、可选 verify 及 stores/presets 等 |
| 「三步工作流」 | **营销化简化** | core 已 6 个 workflow、工件 4 件、扩展 12 个；README 演示 4 步 |
| 杀手特性 `/verify` 三维验证 | **名实均需更正** | 实为扩展档技能 `openspec-verify-change`；三维检查真实，但 LLM 启发式、非默认、不阻断归档、无落盘证据 |
| Delta Spec 增量更新 | **成立** | 四类 delta 均支持；但 concepts/writing-specs 漏写 RENAMED |
| 24+ 工具「零锁定」 | **数量过时；零锁定存疑** | 数量≥49；工件开放 MIT，但依赖 CLI/Node/生成技能 |
| Fission-AI（YC） | **仓库无佐证** | README/package 仅写 FISSION AI INC，无 YC 字样；外部未核 |
| star 数 | **以采集日为准** | 材料未给截图具体星数；22:42 CST API=77,828，引用须带日期 |
| 「最轻量」 | **主观 [INFERENCE]** | core 路径轻，但 v2.4.2 已有 stores/worksets/presets、49 工具、13 技能 |

## 7. 对 SpecHelix 的 5 条可执行融合建议 [RECOMMENDATION]

1. **change 目录 + 四类 delta，schema 为唯一规范源。** 一个 `<change>/` 放 proposal、delta、可选 design、tasks、元数据；支持 ADDED/MODIFIED/REMOVED/RENAMED（FROM/TO 成对），MODIFIED 带全量场景，REMOVED 须 Reason/Migration，删空能力须显式授权。`check` 做结构校验，测试锁住文档与解析器一致。
2. **确定性内核 + 技能外壳，验证转可机判证据。** 状态、校验、合并、JSON 契约无 LLM；`prove` 记录命令、退出码、时间、输入/产物 SHA-256，绑定 requirement ID/任务号；缺证据只能 `not verified`。verify 仅作 advisory 清单。
3. **补双向可追溯。** 归档清单记 change id、日期、HEAD commit、spec 哈希、受影响 requirement ID、关联测试；主规格保留稳定 requirement ID；`trace <req-id>` 能列出变更、任务、测试、证据。否则「审计」只剩文件夹。
4. **学归档安全与「可选而非关卡」体验。** 归档占位、原子移动、失败回滚、删能力显式授权、非交互确认、并发/符号链接防护，转成 `archive` 测试蓝本；design 可选、纯文档/工具改动用 `skip_specs` 豁免、依赖只提示不硬门；默认少命令，高级编排走 profile。
5. **一份规范技能 + 生成器 + 版本指纹，CLI 支持 `--json`。** 以 `.agents/skills`/`.dsh` 为通用目标，映射链接或副本；生成物写 CLI 版本，`update --dry-run --json` 暴露漂移。SpecHelix 内核用 Python 3.11+ 零第三方依赖，适配只做安装/文档生成，不手写 49 条路径。

## 8. 三个不应照搬的点

1. **不要把 LLM 三维 verify 当验收证据。** 它是关键词 + 推断（SKILL:211-217），不跑测试、不落证据、不阻断归档且默认不装；可借检查维度，不可借「verified」语义。
2. **不要照搬命令/文档演进与无限扩张。** 1.x `/opsx:*`→2.0 skills 后，`docs/concepts.md`、`docs/writing-specs.md`、`docs/reviewing-changes.md`、`docs/cli.md` 等仍混用旧名/旧默认；stores/worksets/presets/49 工具增加 beta 维护面。SpecHelix 应以单一注册表生成文档、技能与测试，并克制首版表面。
3. **不要照搬默认 opt-out 遥测、自升级与封闭 PR。** 默认匿名遥测、交互触发全局 npm 自升级、PR 仅受邀（`CONTRIBUTING.md:5`）分别与证据优先/可控供应链/开放贡献冲突；SpecHelix 应默认零遥测、不做隐式全局改写、贡献走可重跑测试门。

## 9. 未核实项与局限

- 未运行上游命令/测试/构建；结论来自源码+文档+CHANGELOG 静态证据，未复现。4,178 为 `it/test` 文本匹配粗计，非通过用例数；未验证上游 CI 状态。
- 未核实：截图具体星数、Fission-AI 的 YC 归属（仓库无 YC 字样）、AtomGit 镜像 HEAD/版本一致性（仅 HTTP 200）。
- 仅限采集时点 `4f1cfc7` 的 main 快照；上游迭代快，引用须带 commit/日期。
