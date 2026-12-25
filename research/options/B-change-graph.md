# 方案 B：变更图谱（Change Graph）

> architect-b · task-7 · 2026-12-25｜**状态：纯设计（E1），无实现或复跑证据。** 上游事实引自 `research/upstream/*.md` 与 `landscape.md` 的 2026-12-25 静态核验；未读其他候选方案正文。

## 0. 定位、目标、非目标

**一句话**：像 Git 管代码一样管规格变更——每次规格改动是一次可重放的"变更提交"，当前规格是只增账本的折叠，需求、不变量、任务与证据构成可查询、会过期、可回退的图。

**目标**：对任一变更无 LLM 地回答：为什么做；相对哪个基线与规格根改了什么；影响哪些需求与不变量；哪条验收由当前树上哪次重跑证明；并发与回退如何恢复。成功判据（待实测）：`check/trace/status --json` 能答全部问题且负例全被拦截。

**非目标**：通用工作流/插件市场、远程服务、UI、多仓库；语义级代码图或自动测试生成；把 LLM 评审当证据；兼容三家命令（只做单向导入导出）；"世界级"宣称。

## 1. 用户画像与典型场景

- **Brownfield 维护者**：在稀疏测试的旧代码上改鉴权、支付，要留基线并知道哪些不变量被碰。
- **编码 Agent**：按 `next --json`/`trace` 做事；只写草案、实现、提议映射，不能签发通过。
- **接手者/审计者**：半年后查一条需求为何如此、哪次归档接受它、谁基于什么证据改过它。

场景：加"刷新令牌单次使用"（重）、改文档错字（轻）、两 Agent 同改 `auth`（并发）、撤回某次归档（revert）。Greenfield 从空账本起步，首批以 ADD 为主。

## 2. 权威源、领域对象与状态机

### 2.1 唯一权威与派生视图

- **唯一权威**：`.spechelix/ledger/events.ndjson`（只增哈希链，存生命周期与规格根）＋事件引用的变更包＋`runs/EV-*.json`。
- **派生只读**：`specs/`、`graph.json`、`cache/` 由账本重建；手改 `specs/` 会被 `check` 报 `E_VIEW_DRIFT` 并覆盖。
- **基线**：`init`（或 `--adopt`）的 genesis 记初始 `tree_hash` 与既有检查结果（失败也如实记）；变更的 `base_seq + spec_root` 即基线；`archive` 记 `before_root → after_root` 与终检树哈希。
- **版本图**：归档事件按 `seq` 串成只增主链；在途变更从某 `seq` 分叉，归档时逐 REQ 三方合并回主线；`--at <seq>` 重建历史规格，不改写归档。

### 2.2 领域对象

| 对象 | 关键字段与语义 |
|---|---|
| `CHG` | `base_seq`、`rev_hash=H(base_root, 内容哈希, 生效检查定义哈希)`、`verify/checks/exempt/inverse_of?`；归档后不可变。 |
| `REQ` | 稳定 ID；标题/正文可改，能力迁移须显式 `move`；`active` 或 `retired` 墓碑。 |
| `AC` | GWT 示例 + `verify`（检查 ID 或 `review`）；机器态 missing / fail / pass / stale / unproven，与 `reviewed` 人审分栏。 |
| `INV` | `scope` glob、`severity`、`check` 或 `review`、`owner`；只能经变更增删改。 |
| `TASK` | `<CHG>/T01`：`covers→REQ/AC`、`paths`、`depends_on`、`checks`、`interfaces?`；**无状态字段**。 |
| `EV` | argv、cwd、起止时间、退出码、超时/跳过、`tree_hash/spec_root/rev_hash/checks_def_hash`、工具版本、输出哈希与截断尾、actor。 |

改动路径命中 `INV.scope` 时，该检查自动纳入归档门禁，漏声明也不漏跑。`approve/review/waive` 均追加事件并绑定当前 `rev_hash`；waiver 记具名 owner、理由与到期。

### 2.3 状态机

生命周期只由事件驱动：`draft --approve--> approved --archive--> archived`；未归档可 `withdraw`；后两者终态。`ready` 是 approved 且门禁全过的派生值。编辑或 rebase 改变 `rev_hash` 后审批立即失效（`E_STALE_APPROVAL`），须重批。`needs-rebase`、`stale-evidence` 为正交标记。除 approve/withdraw/archive、review/waive 外无命令写生命周期；init 只写 genesis。

## 3. 架构分层与关键模块（纯 Python 3.11+ 标准库）

1. **解析与模型**：`tomllib` 读 TOML，逐行 Markdown 解析 delta，规范化 JSON 决定哈希。
2. **确定性内核**（离线、无 LLM、无第三方依赖）：`merge/` 规格根、逐 REQ 三方合并、revert、路径 containment；`gate/` ID 唯一、悬空边、AC 覆盖、不变量触达、审批/评审有效期、base 检查；`evidence/` 整树内容哈希（忽略 runs 与 ignore）、argv 数组执行、超时、环境白名单、无 shell；`ledger/` 锁、尾哈希、单行追加＋fsync、replay、快照、修复半行；`graph/` 派生节点与边，供 `trace/impact`。
3. **CLI**：唯一写入口，统一 `--json`、退出码、错误码与补救。
4. **Agent 技能**：`skills/spechelix/SKILL.md`＋`AGENTS.md` 指针；澄清、列 2–3 备选、起草 delta/AC/tasks、实现、调 `prove`、解释 findings。**技能只是提示；pass 结论必须由内核在当前输入执行或重跑。** 不绑定模型或 IDE。

## 4. 目录布局与核心工件语法

```
specs/auth.md                          # 只读投影（root/seq）
.spechelix/
  config.toml                          # format_version、ignore、checks
  constitution.md                      # 叙事；可执行条款落成 INV
  ledger/events.ndjson                 # 唯一权威日志
  changes/CHG-2026-12-25-refresh-rotation/
    change.toml  proposal.md  delta.md  tasks.toml  [design.md]
  runs/EV-<hash>.json                  # 证据；长日志另存
  cache/graph.json cache/snapshots/    # 派生可删
```

`proposal.md` 四节：为什么/不改什么/备选与取舍（非 exempt 至少 2 个）/成功与失败判定。`design.md` 可选，写接口、迁移、回退与风险。`exempt` 变更仍须审批与至少一项检查，由 `check` 强制。

`change.toml`（节选）：

```toml
id = "CHG-2026-12-25-refresh-rotation"
base = 42                                   # new 自动填
# exempt = "docs-only"                      # 仅无行为变化；仍须审批
[verify]                                    # AC→检查；缺则 E_AC_UNVERIFIED
"AC-auth-003-01" = ["auth.unit"]
"AC-auth-003-03" = ["auth.replay"]
[checks]
auth.unit   = { argv = ["python", "-m", "pytest", "-q", "tests/auth"], timeout = 120 }
auth.replay = { argv = ["python", "-m", "pytest", "-q", "tests/auth/test_replay.py"], timeout = 60 }
```

`tasks.toml` 每个 `[[task]]` 有 `id/covers/paths/depends_on/checks`（可加 `interfaces`）。例：`id="T01"`、`covers=["REQ-auth-003","AC-auth-003-03"]`、`paths=["src/auth/refresh.py","tests/auth/test_replay.py"]`、`checks=["auth.replay"]`。**不写 `[x]`；任务状态由覆盖它的检查在当树上是否新鲜通过派生。**

`delta.md`（节选）：

```md
## MODIFIED REQ-auth-003 — 刷新令牌单次使用
理由：重放可换新令牌。
退役：AC-auth-003-02（旧设备结束；迁移：重新登录）
#### 场景 AC-auth-003-01（保持）
#### 场景 AC-auth-003-03（新增）
GIVEN 已用令牌 WHEN 重放 THEN 返回 401 且不签发
```

支持 `ADDED/MODIFIED/REMOVED REQ-…` 与 `INVARIANT ADD/MODIFY/REMOVE INV-…`。`MODIFIED` 给完整新正文；基线有但未"保持"也未"退役"的 AC 报 `E_SILENT_AC_DROP`；退役须理由与迁移；`REMOVED` 须 `superseded_by` 或迁移；删空能力须 `retire = ["<cap>"]`。标题变更即 MODIFIED，不设 RENAMED，ID 不变。AC 以稳定 ID 为锚；GWT 只是可选人读示例，不冒充可执行 BDD（需 step definitions）。

## 5. CLI 主路径与 JSON 自动化

```
spechelix init [--adopt]                 # 初始化；--adopt 记基线
spechelix new refresh-rotation           # 生成草案；填 base
spechelix check [CHG]                    # 只读；错误码＋fix
spechelix approve CHG --by alice         # 记审批，绑定 rev_hash
spechelix prove CHG [--task T01|--check ID]   # 执行 checks，落 EV
spechelix archive CHG [--yes]            # 重跑门禁、dry-run 合并、追加归档事件
spechelix status [CHG] | next [CHG]      # 状态/阻塞/下一步
spechelix trace REQ-… [--at N] [--files 'src/auth/**']
spechelix rebase CHG [--continue|--abort] | revert CHG | graph --format mermaid|json
spechelix review CHG --kind spec|quality --by bob --verdict pass|fail
spechelix doctor [--repair]              # 链/锁/缺失 EV/漂移/孤儿
```

统一契约：全命令支持 `--json`，stdout 只有一个 JSON 文档，诊断走 stderr；退出码 `0` 成功、`1` 校验/门禁失败、`2` 用法/IO/内部错误。例：

```json
{"schema":"spechelix.result.v1","command":"check","ok":false,"exit":1,
 "data":{"state":"approved","blockers":["needs-rebase"],
 "findings":[{"code":"E_BASE_MOVED","detail":"base 42 != head 43","fix":"spechelix rebase CHG-…"}]}}
```

`next --json` 返回 `{next, commands:[…], blockers:[…]}`，Agent 不必猜流程。v0.1 压到 9 个必需命令＋`approve`；`rebase/revert/graph/review` 按 §10 递进。

## 6. 端到端工作流

**轻场景（改错字）**：`new fix-typo --exempt docs-only` → 改文件 → `prove --check docs.links` → `approve --by owner` → `archive`。无设计无任务 DAG，但豁免理由、审批与当树检查照记。

**重场景（Brownfield 改鉴权）**：`init --adopt` 留基线与既有测试现状 → `new` 写 proposal/delta（MODIFIED 旧 REQ、新增 AC、触及 `INV-002`）与 tasks → `check` 零阻断 → `approve` → 逐任务 `prove` → 需要时 `review --kind spec|quality`（绑 rev）→ `archive`：内核在当前树重跑 `auth.unit/auth.replay` 与 `INV-002`，通过才追加事件、推进 root → `trace REQ-auth-003` 显示变更/审批/证据/新鲜度。

**中途变更**：归档前漏 AC：改 delta/tasks → `rev_hash` 变 → 旧审批失效，重跑 `check` 并重批。归档后不可改原归档，只能新变更 MODIFIED/REMOVED 或 `revert`。

**并发与 rebase**：A、B 同从 `base=42` 出发。A 先归档为 `seq=43, root=R43`；B 的 `archive` 报 `E_BASE_MOVED` 拒绝。`rebase CHG-B` 以 base 42 快照为共同祖先逐 REQ/AC 比较：改不同 REQ/AC → 自动把 B 的 base 改为 43、重算 `rev_hash` 并标 `stale-approval`；同一 REQ/AC 双方都改 → 写 `changes/CHG-B/rebase/REQ-….conflict.md`（base/A/B 三栏）并非零退出，**不做需求正文的文本自动合并**。解决后改 delta，`rebase --continue` 并重批；`--abort` 恢复。Git 只接受账本尾是 main 祖先的分支；双方各写一条再合并即成叉，`doctor` 报 `E_LEDGER_FORK`，绝不手解 `events.ndjson`。写账本用 `O_EXCL` 锁，锁内读尾哈希、追加一行并 fsync，再解锁。

**归档与回退**：提交点是"archive 事件追加成功"；此前完成的检查只是孤儿 EV，无效果，故崩溃不会半归档。`revert CHG` 用归档历史的 `before_root` 生成逆向 delta 新草案（REMOVED→ADDED，MODIFIED 还旧正文），仍走 check→approve→archive，主链不改写。重复归档报错；视图更新失败只需重建。

## 7. 三家上游真实机制映射

| 上游实证机制（据 2026-12-25 静态核验） | 本方案落点 |
|---|---|
| **OpenSpec 2.4.2**：change 目录＋四类 delta，MODIFIED 整块替换；`archive` 校验→合并→整目录移动，带回滚/并发校验，删空能力需 `retire_capabilities: true`；`verify` 是扩展档 LLM 启发式检查、不阻断归档；任务靠 Agent 自勾。 | 采纳变更包与逐需求 delta；`RENAMED` 改为稳定 ID 下的 MODIFIED，并加显式 AC 退役；归档原子性由"追加事件即提交点"实现，不移动目录；保留 `retire` 字段。LLM `verify` 只作建议；自勾框改派生状态。 |
| **Spec Kit 1.5.1**：constitution、`US/FR/SC/T` 编号；plan 的 Constitution Check 与 analyze/converge 靠提示词里 Agent 自评；converge append-only；确定性部分只是脚手架与文件存在检查。 | 编号思想落为稳定 `REQ/AC/TASK/INV`；宪章可机检条款须落成 `INV.check`，其余写 `review` 并标"人审非 verified"；`check` 取代自评；缺口在归档前=新修订，归档后=新变更，历史只增。 |
| **Superpowers 7.1.0**：brainstorming 要 2–3 真备选并分档；计划列 Files/Interfaces 与 Expected；TDD RED→GREEN 和"完成前现跑全量命令"是提示词纪律；hook 只注入上下文，不拦截写入或测试。 | 备选与"不改什么"写进 proposal 由人审；`paths/interfaces` 成为机器可读影响域；`prove` 记退出码/哈希并支持 `--expect fail` 留 RED 反证，归档必须现跑。评审是绑定 rev 的事件，供人裁量；fix-loop 只留技能文字，不宣称"自动强制 TDD"。 |

## 8. 失败模式与防线

| 失败 | 防线 | 诚实边界 |
|---|---|---|
| 虚报完成 | 任务/AC 无人工状态；`archive` 重跑门禁并只采信本次 EV；LLM 报告不能写 pass。 | `--by` 是自述身份，有写权限者可改文件；高保证靠保护分支 CI 重跑＋独立 runner 锚定账本尾；v1 无签名身份。 |
| 证据过期 | EV 绑定整树哈希、规格根、`rev_hash`、检查定义哈希与工具版本，任一输入变化即 stale；`archive` 不信旧 EV。 | 构建产物需 ignore；flaky 重跑记新 EV 并保留失败史；不证明测试无 bug。 |
| 测试过但验收未覆盖/测试写错 | AC 的 `[verify]` 必须映射检查或 review，缺失即 `E_AC_UNVERIFIED`；门禁跑全部映射检查；有效性交 spec/quality 评审。 | "测试是否真测 AC"是语义判断，内核不证明；变异测试只列路线。 |
| 并发/合并冲突 | `base_seq/root`＋逐 REQ/AC 三方合并；同 REQ 冲突不自动处理；rebase 后审批失效；分叉由 `doctor` 拒收。 | 冲突仍需判断；不同 REQ 的语义矛盾靠不变量与评审。 |
| 归档/崩溃 | 事件是唯一提交点；半行由 `doctor --repair` 截断；孤儿 EV 无效；重复归档报错；恢复用逆向新变更。 | 本地目录/账本被删非内核能阻止；依赖 Git 与备份。 |
| 图谱腐烂 | ID 稳定、墓碑保留；边尽量派生（delta、covers、verify、scope）；`check` 报 `E_DANGLING`、`E_ORPHAN_TASK`、`E_STALE_PATH`；无符号级图。 | 手写 `covers/verify` 可能错；图只保证声明链路完整，不证明语义充分。 |
| 性能 | 账本 replay＋周期快照；图缓存随 head hash 失效；EV 只存摘要与截断尾；树哈希带清单缓存。 | 大仓全树哈希与归档重跑成本高（§11）；未实测，不报毫秒数。 |

## 9. 安全、许可、治理与版本

- **执行安全**：`prove/archive` 以用户权限执行项目检查，**不是沙箱**，仅适合可信仓库；argv 无 shell、cwd 限仓库、超时、环境白名单；EV 不存秘密，日志截断脱敏；导入内容只当不可信数据、绝不执行。
- **路径与写入**：slug 限 `[a-z0-9-]`；路径做 realpath containment 与符号链接检查；账本只由内核锁内追加；`specs/` 漂移先报错再覆盖。
- **许可**：三家均 MIT；只取机制与思想，不复制代码/长文/模板，不借标识；NOTICE 写明受三家启发、非官方插件或衍生发行；不取 Superpowers 的 CC BY-SA CoC 与来源不明 Anthropic 指引；项目建议 MIT，由 lead 定。
- **治理与版本**：带 `format_version` 与事件 `schema`；旧事件不重写，只用 upcaster 读；字段弃用先告警一 minor；`migrate --dry-run` 演练破坏性升级；ADR 记格式决策；模板/技能/文档由单一注册表生成并写 CLI 版本；零遥测、不自动升级；CI 目标三 OS × Python 3.11–3.13 跑全部测试与负例（未建）。**保护分支上 CI 重跑门禁，是唯一的组织性锚点。**

## 10. 首版最小纵切与迭代路线

**v0.1（估算 3–4 人周、4–6k 行含测试，未实测）**：含既有测试的 Brownfield 样例。交付 `init/new/check/approve/prove/archive/status/next/doctor` 与只读 `trace`；对象 CHG/REQ/AC/TASK/INV/EV；ADD/MODIFIED/REMOVED；整树哈希＋归档重跑；`base` 过期拒归档（无自动 rebase）；锁与哈希链；`--json` 契约。正例：刷新令牌从 adopt 到 archive，`trace` 可回溯每条 AC 的当次 EV。负例须非零退出：①测试失败仍 archive；②改坏代码后旧 EV 过期且 archive 重跑失败；③手写 `done` 无效；④伪造 `state=archived` 无效；⑤同一 base 后到者被拒；⑥事件前杀进程，账本与 root 不变；⑦删 EV 后 doctor 报缺、归档仍在。复现：`python -m unittest`＋E2E 脚本，断网无 key、三 OS；每条负例对应稳定错误码与 JSON 断言。

**迭代**：v0.2 加三方 rebase/冲突、revert、review 事件与 manual AC、waiver；v0.3 加不变量触达/影响查询、孤儿与路径 lint、OpenSpec/Spec Kit 单向导入导出、快照与 10k 事件性能目标（未实测）。每轮只接受"发现→改动→复测→保留或回退"，失败即回退并记 ADR。

## 11. 实施成本、风险与最大弱点

成本：三方合并与冲突（易错，需金样）、证据执行器与整树哈希（边界多）、崩溃与负例测试（常被低估）、技能文档。风险：要学 delta 与 `tasks.toml` 两套语法；AC→检查映射与不变量靠纪律，写歪只剩形式追溯；账本放 Git 若合并错会分叉；易膨胀到图可视化与多适配。

**最大结构性弱点**：可信度靠"整树哈希＋归档重跑"，大 monorepo/慢测试上代价高；若为快只信旧证据或只哈希变更文件，过期检测即漏，G2 承诺瓦解。缓解：门证据绝不跳过，缓存只加速非门查询；大仓可用更窄但覆盖 AC 的检查集并显式审批，代价是验证广度，须写进而非默许。

**若只留一个差异化**：可重放、可逐 REQ 合并的审计链（归档事件＋修订绑定的当树重跑证据），不是图可视化；正落在生态空档"证据随输入变化自动过期"（§13）。

## 12. 红队八维自评（供校准，不计分；全部 E1 设计证据）

| 维度 | 自评 s（0–5） | 依据与不足 |
|---|---:|---|
| D1 意图与变更清晰度 | 3.0 | 定位/非目标/场景/失败判定明确；无真实样例。 |
| D2 规格↔代码↔测试追溯 | 3.0 | 稳定 ID、六类节点、显式边、正反向 trace、孤儿/过期规则；未实跑抽样。 |
| D3 独立验证强度 | 3.0 | 归档重跑、整树/根哈希、无人工状态、负例列明；未实测、身份未认证。 |
| D4 开发者体验与认知负担 | 2.5 | 主路径可一屏经 `next` 走完、错误带补救；但命令面偏大、两套新语法未盲测，介于 2/3 档。 |
| D5 Brownfield 安全与回滚 | 3.0 | 基线、delta、三方合并、事件提交点、逆向 revert；无真实演练。 |
| D6 可扩展性与工具中立 | 3.0 | stdlib、离线、TOML/MD/JSON、单向上游适配边界；未验证多执行者。 |
| D7 可维护性与治理 | 3.0 | 单日志/单状态机、只增不改、版本字段、快照、doctor；迁移未演练。 |
| D8 落地证据与演进性 | 3.0 | 纵切、验收、负例、证据字段与复现命令具体；尚无代码与独立复跑。 |

加权得 R=**59.0**；全 E1（e=0.75）折后 **A≈44.3、U≈12.0**，**低于 45 入围线**。本稿未经复跑，不能自称"通过/入围"；过线需红队把 D4 认到 3 档。证据指针：本稿机制条款；待补=§10 的 v0.1 纵切与七条负例输出。

## 13. 与相邻生态的差异（据 landscape 2026-12-25 扫描）

生态扫描表明"确定性内核"已不空白。BMAD 7.3 的 `tickets.py` 有 trace/status/mark，但只静态查覆盖、不执行测试，结果由 Agent 写回执；SpecAtlas 的 `verify --record` 已执行命令并哈希输出，却未把证据绑定规格哈希与 git 基线；Specstride 有独立 critic、nonce 绑定裁决与批准重验，但过重。Gherkin 没有 step definitions 不会自动执行，故本方案以稳定 AC ID 为锚，GWT 只作可选人读示例（§4）。楔子收窄为**证据新鲜度协议**：`prove` 只针对已登记的 AC/检查，EV 绑定 `acceptance_id + spec_root + rev_hash + tree_hash + checks_def_hash + 工具版本`；`check` 只报 missing / fail / pass / stale / unproven（超时、跳过不得折成 pass）；输入一变旧证据即 stale，归档只认当前树上内核自己重跑的 EV。较 SpecAtlas 补"规格+基线指纹与自动过期"，较 BMAD 非手写回执，较 Specstride 不做自治运行时、nonce 循环或自学习。

## 14. 与另外四案的本质差别

- **规格契约流水线**：以阶段/契约为轴；本方案以变更为第一公民，规格只是账本的折叠。归档事件、审批与规格根让每次接受可重放、可 revert、可回看。
- **验证内核**：以通用证明/证据引擎为中心；本方案内核只做合并、覆盖、不变量与归档门，无通用证明语言或评分。验证只是归档条件，资产是变更图与审计链。
- **薄协议适配器联邦**：以协议/适配器连多工具；本方案单一权威存储、一种状态机，工具中立靠纯文本与单份技能，不为互操作引入第二真相或插件协议。上游格式只单向导入导出。
- **风险自适应双轨**：按风险路由到轻/重两套制度；本方案同一账本、同一门、同一完成定义，无第二轨道。轻来自 delta 小、AC/检查少；重来自显式不变量、更多映射与评审，全部留痕审计。

**总结**：四案在流水线、验证、协议、风险路由上做深；B 的不可替代处是"规格变更的不可变、可重放、可三方合并的审计图谱"。不需要回答谁在何根上改了什么、证据何时过期时，大部分复杂度就不值得。
