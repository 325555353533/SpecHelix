# 方案 C：验证内核（Verification Kernel）

> architect-c · task-8 · 2026-12-25 · **设计稿，未实现**。按指令未读其余 `research/options/*.md`；上游事实引自 `research/upstream/*.md`（采集 2026-12-25）与 `research/SYNTHESIS.md`。文中机制主张为设计级 [E1]，不是已验证能力。

## 1. 定位、目标、非目标

**一句话**：先立约、后立规、再施工——用不可变的验收契约锁定可证伪验收与反例，由离线证据内核而非作者自述签发“完成”。

**目标**：(1) “完成”是 `.helix` 账本与当前代码指纹的纯函数，可重算；(2) 每条新行为先有 RED 见证，再用同一测试转 GREEN，并由变异探针证明测试能失败；(3) 契约封存后，规格、设计、任务只是派生输入/视图，不能自行改判；(4) 一切门禁无 LLM、离线、标准库可跑。

**非目标**：不替代 pytest 等测试框架；不证明需求被完整捕获；不做语义验证或 LLM 评审；不做任务编排、托管服务、插件市场、Git 替代；v1 不兼容 Cucumber 全语法，不自动合并/发布。

## 2. 用户与场景

画像：变更负责人/平台工程师（定契约、审修订）；QA/SDET（写反例与检查）；编码 Agent（实现，不改契约与测试）；独立评审 Agent 或 CI（干净环境复跑）；安全/合规审计（读收据）。

典型场景：① **遗留缺陷**：优惠券叠加使退款为负；先在父提交写复现测试得 RED，再修复、GREEN、探针。② **高风险新功能**：会员折扣含边界与禁止行为；独立评审与 CI 复跑。③ **中途改约**：业务把折扣下限 80 改为 70；`amend` 后相关证据立即过期，放宽须独立批准并重证。④ **无规格旧仓**：先录回归基线，只对新变更立约。⑤ **轻改**：文档链接检查，1 条低风险义务，免 RED 但记录理由，共用同一状态机。

## 3. 权威源、领域对象与状态机

**唯一权威**是 `.helix/` 里的 **封存契约版本 + 追加式证据账本 + 内容寻址对象**。规格/变更提案是 `seal` 的上游输入并记哈希；`spec.md`、`design.md`、`tasks.md` 是封存后回填的派生视图；任务里的 `[x]` 与 Agent 的“已完成”不参与判定。`status` 由 reducer 从账本+契约+当前代码/测试摘要重算，不存第二份真相。

| 对象 | 关键字段 |
|---|---|
| Contract `AC-0042@v1` | `contract_hash`、`inputs[]`、`risk`、`obligations[]`、`sealed_by/at` |
| Obligation `O-0042-04` | 稳定 ID、`req[]`、`priority`、`critical`、`given/when/then`、`oracle_paths[]`、`check`、`waiver?` |
| Evidence `EV-…` | `kind` (red/green/probe/review/baseline)、`contract_hash`、`oracle_digest`、`code_digest`、`exit`、`status`、`actor`、`prev/hash` |
| Amendment `AM-…` | 前后版本、变更类型 `add/tighten/clarify/weaken/remove`、理由、批准人 |
| Receipt | 归档时的 `contract_hash`、`ledger_root`、`code_digest`、`HEAD`、覆盖/豁免/修订摘要 |

变更状态由账本投影：`DRAFT→SEALED→RED_SEEN→GREEN_FRESH→PROBED→REVIEWED→READY→ARCHIVED`；失败/过期/基线移动分别置 `FAILED/STALE/BASE_MOVED`。义务级另有 `UNBOUND/WAIVED/ALREADY_SATISFIED`。`PROBED/REVIEWED` 只在策略把义务定为 critical 时必达，轻路径可跳过，不是第二条状态机；没有手写状态字段。

## 4. 分层、模块与评审隔离

- **L0 存储**：内容寻址对象（`sha256`）、分段 JSONL 账本、排他锁、临时文件+rename 事务。
- **L1 纯内核（不执行进程）**：`schema`（TOML 读取、ID/必填校验）、`contract`（封存、义务哈希、修订 diff）、`fingerprint`（代码/oracle/环境摘要）、`evaluator`（门禁纯函数）、`trace`（正反向查询）、`archive`。
- **L2 执行器**：`runner` 以 argv 数组、`shell=False`、超时、环境白名单运行检查；`probe` 在临时副本施加补丁；输出限长/脱敏后存对象。
- **L3 CLI**。**L4 Agent 技能**：`contract-draft`（澄清、反例清单）、`spec-derive`、`red`、`implement`、`archive-explain`，只是模板+调用 CLI，不含判定逻辑。
- **L5 独立评审/CI**：`review brief` 只给契约、diff、检查定义、证据哈希与原始输出摘要，不给实现者叙述；评审者新上下文、只读，在干净检出自己跑 `prove --as reviewer:*`；`review record` 写结论与 finding。

本地 `--as` 是自报标签，不是强身份；同用户恶意者可改文件伪造。强隔离必须靠 CI 独立身份、受保护分支或经 `HELIX_WITNESS_KEY` 的 HMAC 见证。本内核的威胁模型是自欺、误操作与流程绕过，不是 root 级对手，不夸大。

## 5. 目录与核心语法

```
.helix/
  project.toml                 # 门禁策略、环境档、命令白名单
  changes/CHG-0042/{intent.md,draft.toml,spec.md,design.md,tasks.md}
  contracts/CHG-0042/AC-0042-v001.json    # 封存只读对象
  ledger/000001.jsonl          # 追加式；事件带 prev/hash 链
  objects/sha256/…             # 输出、封存契约、收据
  specs/pricing/spec.md        # 归档合并的现行规格
  archive/2026-12-25-CHG-0042/{receipt.json,manifest.json}
```

契约草稿用 `tomllib` 可读的 TOML（标准库），封存为不可变 JSON：

```toml
schema = "helix.ac/v1"
change = "CHG-0042"
risk = "high"
inputs = ["intent.md", ".helix/specs/pricing/spec.md"]

[[obligations]]
id = "O-0042-03"
req = ["REQ-PRICE-007"]
priority = "must"
critical = true
given = "会员、单价 100 元、数量 3、无优惠码"
when = "结算"
then = "实付 270 元"
oracle_paths = ["tests/acceptance/test_discount.py"]
check = { id = "CK-03", argv = ["python","-m","pytest","tests/acceptance/test_discount.py::test_member3","-q"], expect_exit = 0, timeout_s = 60 }
red_regex = "AssertionError|FAILED|ERROR"
pass_regex = "1 passed"
forbid_regex = "FAILED|ERROR|skipped"

[[obligations]]
id = "O-0042-04"
req = ["REQ-PRICE-007"]
priority = "must"
critical = true
given = "会员、单价 30 元、数量 3（9 折 81 元）或负数量"
when = "结算"
then = "前者实付 80 元；后者以 E_INVALID_QTY 拒绝，不得出现负金额"
oracle_paths = ["tests/acceptance/test_discount.py"]
check = { id = "CK-04", argv = ["python","-m","pytest","tests/acceptance/test_discount.py::test_floor","-q"], expect_exit = 0, timeout_s = 60 }
red_regex = "AssertionError|FAILED|ERROR"
pass_regex = "1 passed"
forbid_regex = "FAILED|ERROR|skipped"

[[probes]]
id = "PB-04"
obligation = "O-0042-04"
patch = "probes/remove_floor.patch"
expect_exit = 1
```

`spec.md` 用 `REQ-PRICE-007 [AC: O-0042-03, O-0042-04]` 绑定；`tasks.md` 的任务必须写 `[AC: …]` 与精确文件路径。证据事件示例：

```json
{"seq":41,"event":"evidence","kind":"green","change":"CHG-0042","contract_hash":"sha256:9c1f…","obligation":"O-0042-04","check_id":"CK-04","oracle_digest":"sha256:ab…","code_digest":"sha256:71…","env_profile":"ci-linux-py311","expect_exit":0,"exit":0,"status":"pass","stdout_sha256":"sha256:0e…","run_at":"2026-12-25T14:03:11Z","actor":"runner:ci-17","prev":"sha256:…","hash":"sha256:…"}
```

**绑定规则**：`oracle_digest = H(check 与 red/pass/forbid/skip 判定字段 + oracle_paths 下测试内容)`；`code_digest` 为除 `.helix/` 外全部受控文件摘要，门禁证据一律绑全仓，避免窄路径漏绑，且账本写入不会使证据自我过期。`prove` 在输出上限内按 `pass_regex`/`forbid_regex`/`skip_regex` 扫描：exit 0 但未命中通过条件、命中禁止项或 skip，都不得记 pass（SKIP 单列）。GREEN 必须与同一封存契约版本下的 RED 共享 `oracle_digest`，否则 `ORACLE_CHANGED`：改弱测试后转绿无效；`probe` 复用该义务的 `red_regex`，仅非零退出不算杀死。指纹 = `H(contract_hash, obligation_hash, oracle_digest, code_digest, env_profile)`；任一变化即 `STALE`。证据须来自 `env_profile`（如 `ci-linux-py311`），本地档只作提示。

## 6. CLI 主路径与 JSON

`init / new / seal / prove / probe / review / check / trace / amend / archive / status / next / doctor`。`seal` 校验：ID 唯一、引用存在、每条 `must` 有可执行检查与反例；行为新增却无 `oracle_paths` 则拒绝。`check` 只计算、不执行进程；`next --json` 按当前投影返回唯一推荐命令与原因。

重路径（CHG-0042）：

```
spechelix new "会员满件折扣" --change CHG-0042
spechelix seal CHG-0042 --as contractor:alice
spechelix prove CHG-0042 --stage red --as runner:ci-17 --json   # 写入 RED
spechelix prove CHG-0042 --as runner:ci-17 --json               # 实现后 GREEN
spechelix probe CHG-0042 --json                                 # 变异须被杀
spechelix review record CHG-0042 --as reviewer:bo --decision approve --json
spechelix check --change CHG-0042 --json
spechelix archive CHG-0042 --yes --json
```

轻路径：`new --light →（写测试）prove --stage red → 实现 → prove → archive`。`--light` 限 ≤3 条非 critical 义务；非行为改动可省 RED，但契约必须写 `red_exempt_reason`。`archive` 内联调用 `check`，不通过不归档。

退出码：`0` 通过/已记录；`1` 门禁失败、测试未按预期、变体存活；`2` 用法错误；`3` 证据缺失/过期/未完成，需 `prove`；`4` 锁或基线移动冲突；`5` 账本/对象完整性破坏。`--json` 时 stdout 只有 `{schema:"helix.result/v1",ok,exit_code,data,errors:[{code,message,hint}],next_actions}`；所有命令支持 `--json` 与 `--non-interactive`，写命令接受 `--as`。`prove --stage red` 要求非零退出且输出命中 `red_regex`，记 RED 并返回 0；若测试直接通过则返回 1 并记 `RED_REJECTED`。

## 7. 端到端工作流与 RED→GREEN 反证

重路径：① 读 intent 与旧规格，写 `draft.toml`；含糊断言改写成 `given/when/then` 或明确列为非目标。② `seal`，随后由技能回填 `spec/design/tasks`。③ 仅写测试：O-03 断言 270，O-04 断言 80 与负数量拒单；`prove --stage red`。基线代码返回 0 或缺少函数，测试失败（非零退出且输出命中 `red_regex`）即记 RED。④ 实现后 `prove`：GREEN 必须复用同一 `oracle_digest`，且 exit 0 并命中 `pass_regex`、不命中 `forbid_regex`；实现者不得改测试与契约，否则摘要不匹配或触发 `AMEND_REQUIRED`。⑤ `probe`：删去 `max(80, …)` 的补丁应使 CK-04 失败；若仍通过，记 `WEAK_ORACLE` 并阻断。⑥ 独立评审在干净检出复跑全量门禁并审 RED 失败原因，写 review。⑦ `check` 聚合：每条 `must` 有新鲜 GREEN；`critical` 加已杀探针、独立复跑、无未关 Critical finding。⑧ `archive`：校验基线未移动、生成收据、追加事件、原子移动目录。

旧行为由 `baseline` 证据（变更前在原基线跑既有回归套件）保护；归档前须有同一策略档的新鲜回归 GREEN。**修 bug** 的 RED 必须在父提交上复现失败；**新功能** 的 RED 可以是断言失败或功能缺失错误；错误类型不匹配 `red_regex` 不算 RED。**中途改约**：`amend` 生成新版契约并分类 diff，变更义务全部重置。新增/收紧须重新 RED；放宽/删除须非实现者批准，且重跑 GREEN 与探针；若基线已满足变更后的检查，记 `ALREADY_SATISFIED`，同样需独立评审。`check` 的 `amendment_report` 必须显示豁免数、放宽数与被重置证据数。

## 8. 三家上游机制映射（只取机制，不抄文本）

| 上游实测（2026-12-25 快照） | 本方案落点 | 不假装的部分 |
|---|---|---|
| **Superpowers** v7.1.0：RED→GREEN→REFACTOR、完成前现跑、独立上下文评审、fix-loop；Iron Law 只是提示词，无内建 BDD/Gherkin | RED/GREEN 由 `prove` 执行并落账；`oracle_digest` 锁测试；`review brief` 只传工件；未关 finding 阻断 | 不声称上游“自动强制 TDD”；TOML 验收绑定是本方案原创，不是导入其语法 |
| **Spec Kit** v1.5.1：constitution、FR/SC 编号、任务含 `[US]` 与路径、analyze/converge append-only 缺口；质量门主要靠 Agent 自评，41 个集成 | 项目规则分 `check/review/agent` 三类，`agent` 永不计通过；REQ 稳定 ID；`check --json` 的缺口追加为收敛任务；不复制 41 适配矩阵 | 不把宪章文字或 converge 自报当强制门；不复制约 7.5 万行实现 |
| **OpenSpec** v2.4.2：proposal+四类 delta、MODIFIED 全量替换、archive 校验/原子移动/回滚/并发检测；`verify` 是扩展档 LLM 启发式，不阻断归档 | 变更以 delta 表达；归档前升级为证据门；receipt 写合并前后哈希；学习其占位/回滚/路径防护 | 不把 LLM verify 叫证据；不复制其命令面与遥测 |

原创增量：封存验收契约与义务级证据强度、反例/探针、RED=GREEN 的 `oracle_digest`、契约修订分类与放宽审批、收据与账本哈希链。

## 9. 失败模式与防线

| 失败模式 | 发现/阻断 | 残余边界 |
|---|---|---|
| 测试写错、空断言、事后改测试转绿 | `seal` 强制可执行检查；RED/GREEN 同 `oracle_digest`；critical 需反例与已杀变异探针；评审看 RED 原因 | 探针是抽样；语义写错仍可能通过；评审者能力有限 |
| 自证偏差、Agent 虚报完成 | 判定不看自述/`[x]`；`critical` 要不同 actor 在干净档复跑并录 review；`review brief` 隔离叙述 | 本地 `--as` 可伪造；强隔离依赖 CI 身份、受保护分支或见证密钥 |
| 证据过期/代码已改 | `code_digest+oracle_digest+contract_hash+env_profile` 实时比对，任一不符即 STALE；账本不进入摘要 | 外部非确定性、网络依赖与 flaky 需重跑识别；内容寻址缓存复用须谨慎 |
| 覆盖假象 | 只报“义务级证据覆盖”：`must` 已验数/总数；UNBOUND、SKIP、WAIVED 单列；行覆盖率永不作门禁 | 契约漏掉的义务无解，只能靠评审与现场逃逸反例回补 |
| 变更吞噬（改验收凑通过） | 封存不可变；`amend` 分类 diff；放宽/删除需独立批准；证据全重置并显示在收据 | 合谋批准或错误放宽无法被内核证伪，只能靠审计留痕 |
| 归档损坏、并发、半写 | 基线与现行规格哈希比对、排他锁、临时文件+rename、事务日志；`doctor` 验链/回滚；`E_BASE_MOVED` 需显式 `amend --rebase` | 同用户恶意可整链重写；跨机并发靠 Git/CI，非分布式锁 |
| 不可测/含糊需求 | `seal` 拒收无检查义务；不能测的写为 `unverifiable` 非目标或带 owner/到期的豁免，绝不计 PASS | 豁免过多会稀释信号；收据与 `status` 必须醒目展示豁免数 |

## 10. 安全、许可、治理与版本

运行时 Python 3.11+ 标准库（`tomllib/json/hashlib/subprocess` 等），零第三方依赖、默认无网络、无 LLM、无遥测、无自动升级；工件均为开放文本（TOML/JSON/JSONL/Markdown）可导出。`check/status/trace` 绝不执行项目命令；`prove/probe` 运行项目声明的任意命令，argv 不经过 shell，带超时、输出上限、环境变量白名单与日志脱敏；命令本身是受信代码，应在低权限容器/CI 运行，不宣称沙箱。核心不解析 YAML，避免为格式引入依赖。许可：代码自选 MIT；只借鉴 MIT 上游机制并写 NOTICE，不复制 Superpowers 的 CC BY-SA 或来源不明文本，不冒充官方。版本：对象带 `schema_version`，`doctor` 校验并提供带备份与预演的迁移；ADR 记内核决策；semver；证据记录内核版本与 `env_profile`。治理：角色为 requester/contractor/implementer/reviewer/archivist；关键义务不可由作者批准、默认不可豁免；其余豁免需 owner、到期、批准并进收据；CI 复跑 `check` 与测试。

## 11. 首版最小纵切与迭代路线

**M0 纵切（1 名工程师约 2 周，2.5–3.5k 行内核 + 等量测试）**：`init/new/seal/prove(red|green)/check/trace/archive/status/next/doctor`、TOML 封存、`oracle_digest`/`code_digest`、哈希链账本、原子归档、全命令 `--json`；样例仓含 270/80/负数量三义务。**验收基线**：注入 6 个负例必须全部被拦——无 RED 直接 GREEN、改测试后 GREEN、GREEN 后改代码、封存后改契约、pytest skip 或断言失败被包装成 exit 0 的伪通过、缺证据归档；并实跑一次真实 RED→GREEN→archive。**M0 明确不做** `probe/amend/review/holdout`，因此不得宣称已具反变异能力。

路线（均为计划，非结果）：迭代 1 加 `probe` 与弱断言注入，指标=变异杀死率/漏拦数；迭代 2 加 `amend` 分类审批、`review brief/record`、干净 CI 档与见证密钥，红队尝试绕过并据结果收紧；迭代 3 加 Brownfield 基线/并发回滚/旧规格导入与轻路径耗时实测，目标把常见小改压到 ≤5 条命令。每轮只由红队复跑暴露的缺陷驱动，不靠加术语。

## 12. 成本、风险与最大弱点

成本：M0 约 2 人周；达到本方案全部承诺估 4–6 人周（不含 3 轮迭代），最大工程面在指纹/归档事务、探针补丁与 JSON 契约测试。使用成本：中等变更起草契约约 20–60 分钟、高风险 2–4 小时；轻路径单义务目标 5 分钟内。风险：团队写不出好反例会把它当额外文书；全仓 `code_digest` 让任何提交使门禁证据过期，归档前需批量重证（以内容寻址缓存缓解）；变异补丁对语言/重构脆弱；契约审阅成为瓶颈。**最大弱点**：内核只能证明“预先写下的检查在指定环境通过”，证明不了契约完整、正确或正是用户想要的；**漏掉的反例会被封存进高置信度门禁**，产生比口头自评更危险的安全感。唯一必保能力：**把 RED=GREEN 的同一 oracle、全仓代码摘要与封存契约绑成一票否决的 `check`**；失去它，本方案退化为普通测试记录器。

## 13. 红队 8 维诚实自评

全部仅有设计级 [E1] 证据（e=0.75，u=0.60；无代码、无独立复跑），按“删半测试”只计可落地机制：

| 维 | 权 | 自评 s | 依据与诚实扣分 |
|---|---:|---:|---|
| D1 | 10 | 3 | 定位、非目标与六类失败模式明确；尚无真实用户复述验证 |
| D2 | 15 | 3 | 稳定 ID + `AC:`/REQ/task/check 正反向 `trace`；归档后多版本未实跑 |
| D3 | 15 | 3 | 无 LLM 门、RED=GREEN 摘要、探针、独立 actor；全为纸面，未注入实跑，不能给 4 |
| D4 | 10 | 2.5 | 重路径 8 条、轻路径 5 条且 `next` 给补救；契约先行比“先写码”更重，无可用性实测 |
| D5 | 12 | 2.5 | 有基线、锁、delta、回滚与收据设计；隐式不变量、真实并发/崩溃恢复未验证 |
| D6 | 8 | 3 | 标准库/离线/开放格式/不绑定 Agent；跨平台与全仓摘要细节未实证 |
| D7 | 10 | 3 | 单一状态投影、schema 版本、ADR、迁移、`doctor`；尚无多版本长期演练 |
| D8 | 20 | 3 | 有 2 周 M0、负例验收基线、证据字段与复现命令；按规则设计最高 3，未复跑不得称已验证 |

折合原始 R=57.8；E1 折后 **A≈43.4±12.0**，低于 45 入围线——这是设计稿应得的保守自评，入围须靠 M0 实跑与红队独立复跑上修。D4/D5 主动压到 2.5；D3 虽为最厚设计，没有执行证据就不给 4。

## 14. 与其余四案的位置差别（仅据任务标签，未读其文）

- **vs 规格契约流水线**：它的权威在规格契约并驱动阶段流水；我把规格降为封存输入与派生视图，判定规范是可执行验收契约，完成由证据账本而非流水线阶段决定。
- **vs 变更图谱**：它用变更/影响图组织知识；我的 `trace` 图只是账本投影，查询方便但从不作证据；阻断来自门禁重算，不来自图是否完整。
- **vs 薄协议适配器联邦**：它靠协议连接多个工具权威；我坚持单内核单权威，适配仅在 `import/export` 边界，不搞联邦与多写者。
- **vs 风险自适应双轨**：它按风险切换流程轨；我只有一套状态机与门禁，风险只提高同一条义务的证据强度（GREEN→探针→独立复跑+评审），轻重差在义务数量与强度，不换轨道。

## 15. 与相邻生态的差异（据 `landscape.md` 2026-12-25 快照）

“确定性内核 + Agent 技能层”已非空白：BMAD 7.3 的 `tickets.py` 只静态查 `trace`/覆盖，不执行测试；SpecAtlas 的 `verify --record` 已执行命令并哈希输出，但证据未绑规格摘要与 git baseline；Specstride 有独立 critic/nonce 与批准重验，但多循环与 534 个 TS 文件对首版过重。故本方案不拼功能表，楔子只押一条：**证据随输入自动过期**——`oracle_digest` 绑测试与检查、`code_digest` 绑全仓、`contract_hash` 绑封存契约，任一变动即 `STALE`，且缺失/失败/跳过/未验/过期分列。GWT 只作 `given/when/then` 的可选人类层，权威是稳定验收 ID 与命令绑定；首版不做 41 适配器、插件市场、遥测或自主运行。自评不因对手空档而上调：空档只是机会，M0 实跑前 D3/D8 仍是 E1。
