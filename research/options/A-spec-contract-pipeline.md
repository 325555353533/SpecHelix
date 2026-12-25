# 方案 A：规格契约流水线（Spec Contract Pipeline）

> 作者：architect-a｜task-6｜2026-12-25｜状态：设计稿，全部为纸面设计（E1），未实现或独立复跑。
> 依据：team/BRIEF.md、research/SYNTHESIS.md、research/evaluation/RUBRIC.md、research/upstream/{spec-kit,openspec,superpowers,landscape}.md。未读其他 options 文件。

## 1. 定位、目标与非目标

**一句话定位**：以“经批准的规格契约”为唯一权威，把每次行为变更做成可审计的契约修订；变更是修订案，任务、测试与评审只是履约证据。主骨架是 Spec Kit 式“宪章—契约”，增量归档与质量纪律是支撑。

**目标**：每次归档能回答改了哪条契约、为什么、谁批准、哪条验收由什么证据覆盖、证据对应哪棵树；行为变更必须修订条款；确定性门离线、无 LLM、Python 3.11+ 标准库可跑；Brownfield 先基线后增量；小改不写长文，高风险不靠自评通过。

**非目标**：不内置 LLM 评判，不把提示词/HARD-GATE/`/verify` 叫确定性验证；不做通用工作流引擎、变更图谱数据库或插件市场；v0.1 不承诺上游运行时兼容、不自动调度多 Agent，也不判断“契约本身是否选对”；不复制 41 个集成矩阵，只交一份技能与薄安装说明。

## 2. 用户画像与典型场景

**主用户**：长期 Brownfield 仓库里用编码 Agent 的开发者/技术负责人——有测试但规格漂移，需要人机共守、CI 可核验的契约层。**次用户**是审计与维护者。

- 缺陷修复：改 1 条 `R`、2 个任务并补回归，走同一主路径的短内容版。
- 新能力（如 OAuth）：新增能力契约、2–3 个真备选、多任务、独立评审。
- 中途改需求：批准前直接改；批准后改会使 `proposal_hash` 变、批准失效，须重批。
- 纯重构：`delta: NONE` 并声明“不改契约”，仍须对受影响能力全部 active AC 回归并留非作者复核。
- 纯文档/文案勘误：若路径被 charter 列为 `nonnormative`，可 `delta: NONE` 只留声明与归档。紧急修复不设绕过通道。

## 3. 权威源、领域对象与状态机

**唯一权威存储是仓库文件**。规范真相是已批准的 `spec/charter.md` 与 `spec/contracts/<CAP>/contract.md`；历史是 `spec/archive/**/manifest.json`；执行事实是 `.spechelix/runs/*.json`，事件/批准/评审在 `.spechelix/ledger.jsonl`（追加哈希链）。`spec/changes/<id>/` 只是待审提案，合入前不参与 `trace`。不设数据库、服务端或落盘索引；`status/next/trace` 只读派生。`.spechelix/manifest.json` 是基线哈希锁，只由 `archive` 原子更新；手改契约触发 `E-BASELINE-DRIFT`。导入只生成 draft，不能双写。

**对象**（ID 永久稳定、不复用）：`C-###` 宪章规则（MUST/SHOULD + `enforcement: check|review|agent`）；`Contract`（capability、SemVer、`sensitivity`、条款集）；`R-<CAP>-###` 条款（`rev`、优先级、规范性陈述、验收列表）；`AC-<CAP>-###x` 验收（`Verify: <check-id>` 或 `Review: <role>`）；`chg-NNNN-<slug>` 修订案（`author`、`why`、`delta`、影响与回滚、批准）；`T-###` 任务（关联 AC、`Touch` 白名单、可选 RED，**无复选框**）；`Run` 运行证据；`Review` 非作者验收；`Archive manifest` 归档清单。

**唯一状态机**：修订案 `draft → approved → archived`，另有终态 `withdrawn`；`implementing/ready` 不落盘，由 `next/status` 按证据派生。`approve` 把 `proposal_hash=H(amend.md[, design.md])`、契约基线哈希与批准时 `base_tree_manifest` 写入账本。契约条款在现行文件中只有 `active`，删除只在归档合并时发生并留历史；`rev` 仅在语义变化时 +1。任务完成=关联 AC 全部满足当前门，Agent 不能勾选。

## 4. 架构分层与关键模块

**确定性内核**（stdlib，不联网、不 import Agent SDK）：① `parser/model`：受限 Markdown（标题+`键: 值` 行）、TOML 配置、JSON 证据；不引入 YAML 解析器，报错带行列。② `checker`：ID/引用/冲突/覆盖/内建宪章规则/证据新鲜度；纯读、可 `--json`。③ `prover`：按 `[checks.<id>]` 的 argv 数组执行（no shell、cwd 限定、超时、环境白名单、输出截断脱敏），计算 `proposal_hash` 与 `tree_sha256`，写 Run。④ `archiver`：锁、预检、事务日志、快照、原子替换；失败回滚，半事务由 `doctor --repair` 恢复。⑤ `ledger/manifest/doctor`：哈希链、基线哈希、漂移与损坏检测。⑥ `query`：`trace/status/next` 只读；`next` 只给一条建议与理由。

**Agent 技能层**：唯一源 `skills/spechelix/SKILL.md`，覆盖澄清到停手五步；Agent 可写草案、运行 CLI、改代码，但签发不了 `proven`，也不能 `review` 自己参与的 AC。高敏感评审人只拿“修订案+diff+证据清单”的独立 brief，不继承实现者会话；这是过程纪律，不算机制强制。v0.1 不写多 Agent 编排器。

## 5. 目录布局与核心工件语法

```text
repo/
  spec/
    charter.md
    contracts/auth/contract.md
    changes/chg-0007-session-expiry/{amend.md,design.md?}
    archive/chg-0007-session-expiry/{amend.md,design.md?,manifest.json,contract.before.md,contract.after.md}
  .spechelix/{manifest.json,ledger.jsonl,config.toml,runs/<run-id>.json,locks/}
  skills/spechelix/SKILL.md
```

```toml
# .spechelix/config.toml
schema = 1
product = ["src/**", "tests/**", "pyproject.toml"]   # tree_sha256 的输入
nonnormative = ["docs/**"]
[checks.auth]
argv = ["python", "-m", "pytest", "tests/auth", "-q"]
timeout = 120
```

```markdown
<!-- spec/contracts/auth/contract.md（节选） -->
## R-AUTH-003 · rev 2 · P1
空闲超过 30 分钟的会话 MUST 被拒绝。
- AC-AUTH-003a：空闲 31 分钟的请求返回 401。Verify: auth
- AC-AUTH-003c：错误页不泄露会话 ID。Review: security
```

```markdown
<!-- spec/changes/chg-0007-session-expiry/amend.md -->
# chg-0007 · 会话过期修复
author: alice · base: auth@1.3.0 · why: INC-42 · delta: [MODIFIED R-AUTH-003]
## Delta
MODIFIED R-AUTH-003 → rev 3（写全量替换条款与全部 AC，不写补丁片段）
## Tasks
- T-001 · [R-AUTH-003] · AC: AC-AUTH-003a · Touch: src/auth/session.py, tests/auth/test_expiry.py
- T-002 · [R-AUTH-003] · AC: AC-AUTH-003c · Touch: src/web/errors.py
## Risk & Rollback
...
```

`tree_sha256` 是对 `product` 匹配的文件按路径排序后 `(相对路径, 内容 SHA-256)` 的摘要；证据同时绑定 `proposal_hash` 与 `tree_sha256`。归档清单（`manifest.json`）记 `change`、`proposal_sha256`、合同前后哈希与版本、受影响 `R@rev`、重跑 Run id、Review 的 AC/评审人/结论、`prev`（上一归档）与时间；并附合并前/后契约快照，供回滚与新修订案引用。

## 6. CLI 主路径与 JSON 自动化

```bash
spechelix init
spechelix new "会话过期修复" --cap auth            # 分配 chg-0007，生成 amend.md
# 人/Agent 填写 Delta、Tasks、Risk；高敏感变更补 design.md
spechelix check chg-0007 --for approve
spechelix approve chg-0007 --by owner               # 锁 proposal_hash 与基线
spechelix prove chg-0007 --all                      # 写 Run，不改变状态
spechelix review chg-0007 AC-AUTH-003c --by sec-reviewer --verdict pass --note "…"
spechelix check chg-0007 --gate
spechelix archive chg-0007 --yes                    # 归档时重跑并合并
```

- `init` 幂等建目录、装技能；`init --adopt` 记录 Brownfield 基线，不臆造事实。`new` 扫描 changes+archive 取下一序号。`check` 纯静态检查，`--gate` 另算证据与门；findings（`E-*` 阻断、`W-*` 警告）各含 code/path/line/message/fix。`status` 汇总、`next` 给一条下一步；`doctor` 查哈希/半事务/孤儿 run/漂移；`trace <R|AC|T|Run>` 正反向查询；`rebase` 处理基线漂移；`withdraw` 终止未归档案。
- `prove` 记录：`run_id`、`check`、`argv`、cwd、起止与耗时、`exit_code`、stdout/stderr 的 SHA-256 与被截断脱敏片段、`proposal_hash`、`tree_sha256`、`actor`、工具版本；有 Git 时附 base/head 仅作定位。超时=error，未运行=缺记录，非零=failed，只有 exit 0 才 pass。`review` 记录当前 `tree_sha256` 与 `proposal_hash`，`--by` 等于作者或相关 Run 的 actor 时拒收（`E-REVIEW-SELF`）。
- `archive` 默认在**当前树**上重跑全部 `Verify` 类 AC，不信任已有 Run；任一步非零、超时、树哈希运行中变化即中止且不合并；`Review` 类 AC 必须是非作者、绑定当前树的 pass。它验证批准哈希、`base_contract_sha` 等于当前契约（CAS，否则 `E-CONFLICT-BASE`）、改动被任务 `Touch` 覆盖（否则 `E-SCOPE-001`）、AC 均有有效 Run/Review、宪章 `check` 通过。`archive` 合并契约、写快照与清单、移目录到 `spec/archive/`、追加事件；中途崩溃可由 `doctor --repair` 完成或回滚。
- `--json` 时 stdout 只有 JSON：`{schema:1, command, ok, exit_code, data, findings, next?}`；诊断走 stderr，不交互；非 TTY 归档必须 `--yes`。退出码：0 通过；1 校验/门/测试失败或冲突；2 用法、配置、IO 错误。`next --json` 返回 `{action, argv, why}`，供 Agent/CI 编排。

## 7. 端到端工作流（轻/重）

**Brownfield 起步**：`init --adopt` 记录当前树清单；首个修订案 `chg-0000-baseline` 把既有规格/测试转成契约，仅把实际通过的检查写成 test AC，其余缺口显式保留；基线归档后才做增量。

**轻量（修会话过期）**：`new` → 填 `MODIFIED R-AUTH-003`、两个任务 → `approve` → 实现并 `prove`（`auth`）→ `review` 错误页 AC → `archive` 重跑 `auth`。测试失败则归档拒绝、契约字节不变；证明后改源码使 `tree_sha` 变、Run 过期，须重新通过；纯文案按 §2 的 `delta: NONE`，不伪造契约变更。

**重度（新 OAuth 能力）**：新能力 `sensitivity: high`；修订案 `ADDED R-OAUTH-001..004`；`design.md` 必须写 2–3 个真备选、取舍与被否原因，`check --for approve` 才放行；owner 批准；任务按 `Touch` 互不重叠并行（同文件单一写者）；全部实施后跑 `auth` 与 `security`，安全验收由独立 reviewer 对当前树 `review`；最终 `check --gate` → `archive` 重跑。评审人须是非作者，只记录归因。

**归档后**：归档不可改，变更须新开修订案。回滚不是改历史：从清单的 `contract.before.md` 生成新修订案（v0.2 的 `revert <archive-id>` 自动生成草案），代码回退交给 Git 或任务。旧快照使回滚后可重新举证、审批。

## 8. 与另外四案的本质差别

- 对**以变更图谱为中心**：不把跨变更图/依赖图作权威或查询中心；变更只是临时修订案，合入即终止，历史是按能力的线性归档链，v0.1 不做图推理。
- 对**以验证内核为中心**：先有批准的契约条款，验证只证明它声明的 AC，不能自行定义“做对”的标准；证据服务契约，不取代契约成为中心。
- 对**薄协议适配器联邦**：只有一个规范对象模型与一套状态机；v0.1 不做多协议并存运行时，上游导入只能落到 draft，无双读/双写。
- 对**风险自适应双轨**：只有一条流水线、一套门；规模只影响是否必须写 `design.md`/独立评审，不因“轻”降低证据与归档门。

**与相邻生态的差异**（landscape 快照）：BMAD 7.3 的 `tickets.py` 只做静态覆盖，不执行测试；SpecAtlas `verify --record` 已执行并哈希输出，但证据未绑规格摘要/代码基线；Specstride 有独立 critic、nonce 与批准重验但过重；GWT/Gherkin 依赖 step definitions，不能替代可执行门。因此不把“有内核/记哈希/有评审”当卖点。楔子是绑定 `proposal_hash`（条款+任务）、`tree_sha256`（有 Git 时附 base/head 定位）、命令定义、退出码与输出哈希；`check` 自动判 `unproven/failed/stale/proven`，任一输入变化即过期，归档只认当前树重跑。验收以稳定 `AC` ID 为锚，GWT 仅可选，不造 Gherkin 引擎、critic 运行时或大市场。

## 9. 上游真实机制映射（截至 SYNTHESIS 的 2026-12-25 快照）

- **Spec Kit**（`571736d`，v1.5.1；pyproject 1.5.2.dev0）：9 个 Agent 命令、41 个具名集成；确定性只在脚手架/前置检查，质量门多为提示词自评，无 archive。吸收宪章版本化/治理、US/FR/SC 编号、spec→plan→tasks 分层与 converge append-only；落成 `C-###`/`R`/`AC` 与 `Touch` 任务。不复制体量/依赖；仅 `check` 类宪章规则可机检，其余不冒称强制执行。
- **OpenSpec**（`4f1cfc7`，v2.4.2）：change 目录、四类 delta、MODIFIED 全量替换、REMOVED 需 Reason/Migration、删空能力显式授权、archive 原子移动/回滚/并发哈希都真实；但**没有** `openspec verify` 命令，verify 只是扩展档的 LLM 启发式，不跑测试、不落证据、不阻断归档。吸收 change/delta 与归档安全，升级为稳定 ID（`RENAMED` 只改标题、ID 不变；改身份用 REMOVE+ADD）及归档硬门/前后哈希/证据清单；三维 verify 只作评审清单，不称证据。
- **Superpowers**（`522986d`，v7.1.0）：仅会话启动注入是自动的，TDD Iron Law 与评审门均为提示词；无 BDD/Gherkin 内置，评审员不重跑测试；所谓双裁定是同一评审员对 Spec Compliance 与 Task Quality 的两项判断。吸收 2–3 备选、精确任务与 RED/GREEN、独立上下文评审、完成前现跑（落实为 `prove`/`archive` 重跑），fix-loop/Ruling 仅记评审字段（v0.2）。不称自动 TDD/BDD，不复制长文。
- **原创补缺**：稳定条款 ID + AC 级证据 + 树哈希新鲜度 + 归档重跑 + 契约 CAS，三家皆无。均 MIT（据上游报告）；只学机制，不复制代码/长文、CC BY-SA 或来源不明文档，不冒充官方插件；结论限静态快照。

## 10. 失败模式与防线

| 失败模式 | 检测/阻断 | 诚实边界 |
|---|---|---|
| Agent 声称完成或自勾任务 | 任务无复选框；`check --gate` 只认 Run/Review；`archive` 重跑，exit 0 才算 | 只证命令通过，不证语义正确 |
| 伪造 Run、账本/清单 | `archive` 忽略旧 Run 并重跑；`doctor` 校验哈希链与 manifest | 本地全可写时哈希链可重算；抗恶意伪造靠 CI/签名，v0.1 不提供 |
| 证明后改代码/测试 | `tree_sha256` 覆盖 `product`；任何变更使 Run/Review 过期；运行中树变即中止 | 未跑实现不算完成；`product` 越大重跑越多 |
| 虚测试、弱测试、漏验收 | 每个 AC 声明 Verify/Review；check id 须在配置；越界改动或弱化测试由范围检查/评审拦 | 测试有效性不可自动证明；靠非作者评审、v0.2 的 RED 反证补偿 |
| 过期/自评 | `proposal_hash` 变则批准失效；`review` 非作者；`agent` 规则不计 proven | 本地 `--by` 只归因不认证；单人团队无法通过 review AC 是设计后果 |
| 并发修订同一契约 | 归档以 `base_contract_sha` CAS，后到者 `E-CONFLICT-BASE`；`rebase` 重放，冲突回 draft 重批；他人代码前进时更新基线并令旧证据失效 | 锁只减竞争，CAS 裁判；跨机共享目录不在保证内 |
| 归档中断/误删/直接改契约 | 预检+暂存+前后快照+事务日志；失败回滚或 `doctor --repair`；`archive` 须 `--yes`；手改基线报漂移；`--dry-run` 先看 diff | 多文件非强原子；崩溃可恢复而非分布式事务；回滚是新修订案 |
| 迁移与上游演化 | schema 入 manifest；未知字段拒绝；迁移先 dry-run、备份、原子执行；导入只生成 draft | v0.1 只检测拒绝；导入器/迁移演练在 v0.2+ |

## 11. 安全、许可、治理与版本

**安全**：离线、默认零遥测、不自动升级；`verify` 只执行项目配置的 argv 数组（不经 shell），cwd 限制在仓库，`..`/符号链接逃逸拒绝，超时终止，环境仅白名单；ID/slug 只允许 `[a-z0-9-]`。项目配置属受信代码，不可信 PR 应在外层沙箱/CI 跑。证据只存摘要与截断脱敏片段，不落完整日志。Agent 读到的仓库文本只是数据，改不了哈希与退出码的计算结果。

**许可与命名**：只吸收机制；模板与技能原创，NOTICE 记所受启发与 MIT 许可；不复制上游代码/长文、Superpowers 的 CC BY-SA 行为准则或来源不明文档。自称“受 GitHub Spec Kit / OpenSpec / Superpowers 启发”，不称插件、不称兼容。

**治理与版本**：charter 由 owner 维护并按 SemVer 修订，宪章改动也走修订案与 owner 批准；契约变更按兼容性升 Major/Minor/Patch；高风险变更须有 `docs/adr/NNNN-*.md` 决策记录。工件带 `spec_schema`；未知字段/未知 schema 拒绝归档；弃用先警告至少一个 minor 再移除。`--json` 顶层字段只增不删，破坏性变化升 schema。CI 以 `spechelix check --gate --json` 为门，归档只在受保护分支/人审后运行，覆盖 Linux/Windows。

## 12. 首版最小纵切与迭代路线

**v0.1（一个迭代内，能验收才叫完成）**：包 `spechelix`，命令 `init/new/status/next/check/approve/prove/review/trace/archive/doctor/rebase`（`withdraw` 为最小子集）；三类模板（charter、contract、amend）+ 可选 design + 一份 SKILL；四类 delta（含删空授权的 REMOVED）；`prove`、归档重跑、CAS、scope 检查、过期判定、事务恢复与 JSON。**验收（全部可复跑）**：① 干净样例 `init→new→…→archive` 退出 0、合并文本与 trace 正反查符合；② 注入失败测试→`archive` 退出 1 且基线字节不变；改源码后旧 Run 过期；批准后改 amend 则批准过期；两个同基线 change 后者冲突；`doctor` 修复模拟中断；自审被拒；③ 断网、无 API key、Linux/Windows 复跑同一纵切，负例进自动测试；验收命令 `python -m unittest discover -s tests -v` 与 `spechelix check --gate --json`。**先不做**：导入器、RED 反证、迁移执行、Git 范围校验、多能力修订案、签名身份、多 Agent 调度、市场/预设。

**路线**：v0.2 加 `prove --red`（记“先失败”为反证，评审人确认因由）、评审 brief 与 fix-loop/Ruling 记录、`revert` 生成草案、Git `--diff` 范围校验、`doctor --migrate`、上游**导入为草案**（OpenSpec delta、Spec Kit spec 金样对照）；v0.3 加 CI/OIDC/提交签名锚定证据与评审身份、依赖范围哈希（须显式风险确认）、并发/断电压测、schema 迁移演练、多能力修订案；更后才做安装适配。每轮以失败注入与复跑证据决定保留或回退。

## 13. 实施成本、风险与最大弱点

粗估（`[INFERENCE]`，非承诺）：v0.1 约 10–15 人日——内核/CLI 6–9、测试与样例 3–4、模板文档 2；后续每轮 3–5 人日，另需外部评审。主要风险：受限 Markdown 解析边角、Windows 多文件事务与崩溃恢复、归档全量重跑成本、scope 检查在多人并行时的基线漂移摩擦。

**最大结构性弱点**：整套体系只能保证“按批准文本、由声明的证据证明”，不能保证条款写得对、验收测到了真正意图；若测试被削弱或契约长期不修，门会高精度地放行错误行为。缓解靠真备选、非作者评审、范围检查、RED 反证与新鲜度，均不能自动证明语义。唯一保留的差异能力：**条款级、与当前树哈希绑定的修订—举证—原子归档闭环**（稳定 ID、硬门、可回滚历史）。

## 14. 红队 8 维自评（纯纸面，全部证据等级 E1；自评不计分）

| 维度 | 分 | 依据与扣分理由 |
|---|---:|---|
| D1 意图与变更清晰度 | 3 | 目标/边界/场景/取舍明确；无实跑样例，仅纸面 |
| D2 规格↔代码↔测试可追溯 | 3 | R/AC/T/check/Run/Review 关系与双向 `trace` 明确；未实现 |
| D3 独立验证强度 | 2.5 | 门/重跑/CAS/过期具体，“证据随输入自动过期”正是生态空档；`--by` 仅归因，测试有效性仍靠评审，RED 延后 |
| D4 开发者体验与认知负担 | 2.5 | 主路径一屏、错误带修复；命令概念偏多，全量重跑有摩擦，无可用性实测 |
| D5 Brownfield 安全与回滚 | 3 | 基线、delta、CAS、快照、恢复、回滚已定义；无真实崩溃/并发演练 |
| D6 可扩展性与工具中立 | 3 | 标准库离线、开放文本、单一模型、技能边界清楚；导入未实现，v0.1 明确不做 |
| D7 可维护性与治理 | 2.5 | schema/迁移/ADR/doctor/版本规则成文；迁移与 ADR 多属约定，未演练 |
| D8 落地证据与演进性 | 3 | 纵切、负例、验收命令与证据字段具体；可实现物为零，待红队复跑 |

按权重原始分 `R=20×Σ(w/100·s)=56.5`；八维均 E1（e=0.75，u=0.60），`A≈42.4±12.0`，**低于 45 的提案入围线**。生态空档不上调自评：空档只说明值得做，不提供实现证据。请红队独立评分，并把 v0.1 的负例验收当作入围后第一道证据门。
