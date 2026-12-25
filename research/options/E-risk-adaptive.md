# 方案 E：风险自适应双轨

> architect-e｜2026-12-25｜提案 v1，纯设计未运行（E1）。上游事实据 `research/upstream/{openspec,spec-kit,superpowers,landscape}.md` 2026-12-25 静态核验；未读其他候选正文。

## 0. 定位、目标、非目标

**一句话**：确定性风险路由器把变更送入 L（轻改）/S（标准）/D（深改）中最轻而足够的交付轨；“保障轨”对三轨保持同一规格底座、状态机、证据协议与只升不降规则。

**双轨**＝交付强度自适应＋保障语义不降档。三档是同一系统的阈值配置，不是三套流程。市面已有风险分道（BMAD 7.3 的 Fast Lane/Full Depth、SpecAtlas 的 fix/standard/full），故 E 不以“分轨”本身为杀手能力；楔子是**风险路由与可复现、会随输入自动过期的证据协议联动**。

**目标**：小改六步内闭环；高风险无法靠自称或拆小逃过审批/独立评审；完成只由 CLI 依哈希证据投影；stdlib 离线、Agent 中立。**非目标**：LLM 自动判风险、调用图/影响图、多工具双写或联邦、测试正确性/形式化证明、Web/云/市场；不把提示词当强制。

## 1. 用户画像与典型场景

- **Brownfield 维护者/Agent**：修按钮文案、补测试、改文档，不写 proposal、不等审批，但可追溯。
- **特性负责人**：已有仓库加可见行为（导出加列），要短设计＋owner 批准，防顺手改坏旧行为。
- **高风险负责人/评审者**：Greenfield 支付、认证、迁移，要备选/威胁/回滚、独立评审、RED→GREEN 与双人批准。
- **审计者**：不读聊天就能用 `trace` 回答为何改、改了哪条 REQ、哪条证据、谁在何哈希上批准。

## 2. 权威源、对象、状态机与轨道策略

### 2.1 唯一权威与对象

唯一权威是仓库内 `.helix/`，只经 CLI 写入：现行规范 `specs/<cap>/spec.md`，在途变更 `changes/<CHG>/change.json`，历史 `archive/`；`index.json` 可重建，Markdown 勾选、聊天“完成”、Agent 报告都不是状态。证据在 `evidence/EV-*.json`，审计事件追加到 `events.jsonl`；每变更 `revision` 做 CAS，不产生双真相。

对象：`Capability`、`Requirement REQ-<CAP>-<NNN>`（ID 永不复用）、`Acceptance AC-...`、`Change CHG-YYYYMMDD-NNN`、`Task T###`、`Evidence EV-####`、`Approval/Review`、`RiskRecord`、`ArchiveManifest`。关系显式：delta 改 REQ；tasks 写 `T### [AC-...] files: ...`；`prove --ac` 把 EV 绑到 AC；archive 记前后 spec 哈希与受影响 REQ。`trace REQ|CHG|--path` 正反向可查，悬挂引用非零退出。

### 2.2 单一状态机

`draft → routed → locked → proven → archived`，三轨共用。`draft` 写意图与范围；`route` 写定级；`routed` 编辑 delta/design/tasks 并过 `check`；`lock` 校验审批并冻结 `(revision, track, policy_hash, spec_hash, risk_hash)`；`proven` 仅由当前 revision 的完整有效证据推出；`archive` 只收 `proven` 且复检通过的快照。`proven` 后受控输入任何变化自动退回 `locked`，旧证据标 `stale`；升档、改规格、改审批须 `revision+1` 重入 `routed`；范围越界、spec 冲突、审批撤销入 `blocked`。归档不可变，重开只能新建 `CHG` 引用旧 ID。

### 2.3 三条交付轨

| | L 轻改（policy 自动签） | S 标准（owner 签） | D 深改（双人＋独立评审） |
|---|---|---|---|
| 典型 | 文案、文档、测试补充、既有回归覆盖的小缺陷；不改接口/数据/控制流/权限 | 新增或修改可见行为、跨模块、新增开发依赖、无既有覆盖的修复 | 认证/支付/权限/PII/密钥、schema 或数据迁移/删除、对外或破坏性契约、新存储、运行时依赖/发布配置、policy/角色变更、新架构边界 |
| 最小工件 | `intent.md`＋delta（纯非规范改动可 `spec:none` 加理由，仍须一条变更级检查）＋受影响 AC 的检查 | L 全部＋短 `design.md`（备选/回滚）＋`tasks.md`；无独立评审 | S 全部＋完整 design（2–3 真备选、威胁/权限/数据流、回滚/迁移）＋AC 全映射＋RED 反证＋最终评审两裁定 |
| 批准/证据 | policy 自动签；受影响 AC 的 CLI 通过证据 | 非作者 owner；受影响 AC＋相关既有回归 pass | design 阶段 owner＋reviewer 批；最终 reviewer 对 diff+tests 判 spec 合规/质量；全 AC＋项目回归＋RED→GREEN；缺一不 `proven` |

### 2.4 定级与防降档

输入全确定性：`base_manifest` 与当前清单的 diff（路径、增删行、类型）、`unknowns[]`、capability、policy 版本。`route` 起草时算，每次 `check`/`archive` 以实际 diff 重算，`lock` 冻结。

**硬规则**：D 信号＝受保护路径被改（`policy.risk.paths` 默认含 `auth/`、`security/`、`payments/`、`migrations/`、`release/`、`policy.json`）；数据模型/存储/权限变更；删改数据或退役 REQ；新增或破坏对外 API/事件/格式；新增运行时依赖或发布配置；行为/契约/数据/安全有未决假设。S 信号＝功能行为或契约语义变化（纯文案/注释/格式修正不算）、跨 capability、>3 文件或 >60 行、无既有测试覆盖、新增开发依赖。L 必须同时：单 capability、≤3 文件、≤60 行、路径在 `light_allowed`、无 S/D 信号、无未决假设、未触预算。不满足或无法判断一律至少 S。Greenfield 不自动 D：脚手架→S；支付/认证/新库→按信号 D。`risk.json` 缺 `unknowns` 或 `blast_radius`（涉及的 capability/路径）拒收；影响行为→S，影响契约/数据/安全→D。`lock` 前误升可回退，`lock` 后只升。

**防套利**：①无人工降档；低于 floor 的 `--track` 退出 4 并记审计，任何 actor 可升级。②scope guard：`lock` 记声明路径，实际 diff 越界或触发更高信号即升档、审批与证据失效。③累计棘轮：同 capability 14 天内已有 >3 个 L 或 L 累计 >120 行，新变更至少 S；30 天内 >3 个 S 或 S 累计 >400 行，下一变更至少 D（`policy.risk.budget`）。④无紧急/拆分后门；`spike` 仅 `throwaway`，永不进证据/归档。⑤改 policy 本身走 D；误报只能拆小提交或正式改规则，不设作者豁免。

### 2.5 切换、审批与哈希锁定

在途只许升档：新未知项、评审提级、diff 触界均可由任一 actor 触发；`revision+1` 后旧 approval 与 pass 证据全 `stale`，补齐 D 新增评审/证据。`routed` 未 `lock` 时可重算降档；`locked` 后只能升档或新建。`spec_hash` 是受审包（基线引用＋delta＋design＋tasks）的哈希。`approve` 记 `{actor,role,stage,decision,change_rev,spec_hash,risk_hash,policy_hash}`；`lock` 只在必需角色齐全且哈希仍匹配时成功。受审包、风险记录、轨道或 policy 任一变化即令审批失效；`review --stage final` 另绑 `diff_hash`、测试文件哈希与证据结果摘要（不含时间戳），代码、测试或结果变化即失效。

## 3. 架构分层与模块

①`model`：对象、迁移表、ID 规则（纯函数）；②`store`：临时文件＋fsync＋`os.replace` 原子写、CAS/revision、变更锁与归档全局锁、路径 containment、pre-image 回滚；③`risk`：manifest diff、信号、预算棘轮、scope 重算、解释；④`spec`：解析稳定 ID、delta 校验、原子合并、冲突检测；⑤`evidence`：argv 直接 `subprocess`（无 shell）、超时、cwd 限制、env 白名单、输出截断哈希、退出码、AC 覆盖与失效判定；⑥`projection`：status/next/trace；⑦`adapters`：只读导入；⑧`templates+skills`：一份 `AGENTS.md`、一份主技能（L/S/D 分支用 `next`）。Agent 只澄清、设计、实现、解释；LLM 不写状态。运行时仅标准库。

## 4. 目录布局与各轨最小工件

```
.helix/
  policy.json  constitution.md      # 阈值 + 可读 C-### 原则
  specs/<cap>/spec.md              # 现行规范
  changes/CHG-20261225-001/
    change.json events.jsonl intent.md risk.json
    delta/<cap>.md                 # 三轨共用
    design.md tasks.md             # S 简版；D 完整；L 无
    approvals.json evidence/EV-*.json
  archive/2026-12-25-CHG-.../manifest.json
```

L 的 delta：`## MODIFIED REQ-CHECKOUT-07`／`结算按钮 MUST 显示“去结算”。`／`AC-CHECKOUT-07-01 WHEN…THEN 文案为“去结算”。`；GWT/EARS 是可选可读写法，**稳定 AC ID 才是锚**，无需 step definitions。L 还要 `intent.md`（为什么/改什么/不改什么三句）及证据，如 `{"id":"EV-0001","change":"CHG-…","rev":3,"track":"L","ac":["AC-CHECKOUT-07-01"],"phase":"green","argv":["python","-m","unittest","tests.test_cart_copy"],"exit_code":0,"spec_hash":"…","baseline_sha":"…","head_sha":"…","command_sha256":"…","tool":"Python 3.12.8","input_manifest":{"web/cart.html":"sha256:…","tests/test_cart_copy.py":"sha256:…"},"stdout_sha256":"…","actor":"agent:a1","started_at":"…"}`；无 Git 时 `baseline_sha/head_sha` 取清单哈希。S 加一页 design（选项/选择/回滚）与 tasks；D 的设计含 2–3 备选及落选理由、权限/数据/回滚/迁移、RED 命令。`archive/manifest.json` 记前后 spec 哈希、delta、REQ/AC、证据/审批 ID、最终 track/risk/policy 哈希。

## 5. CLI 与 JSON 自动化

13 命令：`init new route check approve lock prove review archive status next trace doctor`。`status` 显示状态、轨道、floor 原因、缺件、过期证据；`next` 只给下一合法动作及理由；`trace` 正反向；`doctor` 查 schema/策略/孤儿/手改托管文件/过期证据并重建索引。统一 `--json`：`{schema_version,command,ok,exit_code,change,state,track,codes:[{code,message}],next,data}`。退出码 0 通过；1 门失败；2 用法/IO；3 revision 或 spec 冲突；4 策略拒绝（降档、越界、审批人不合格）。证据五态：`missing/fail/pass/stale/unproven`，`check` 原样输出。Agent 只读 `codes/next`。

## 6. 端到端走查（设计演练，未运行）

**L｜Brownfield 文案。** `shop` 把购物车按钮“保存”改“去结算”，同步测试断言（2 文件 2 行）：`spechelix new "修正结算按钮文案" --capability checkout` → 改 delta 与 `web/cart.html`、测试 → `route CHG-…` 得 `files=2,lines=2,path=light_allowed,unknowns=0 → L` → `check --explain` → `lock`（policy 自动签）→ `prove CHG-… --ac AC-CHECKOUT-07-01 -- python -m unittest tests.test_cart_copy`（exit 0 入 EV）→ `archive CHG-… --yes`。六条命令，无 design/tasks/人工批准；多碰一个支付文件即改判 D。

**S｜Brownfield 可见行为。** 订单导出加“下单日期”列（`export/model.py`、`export/csv.py`，新增 AC）：`route→S`；delta 写 `MODIFIED REQ-EXPORT-03`；一页 design 比较“扩行元组/改 CSV 适配器”选前者；三条 tasks 映射 AC 与文件；非作者 `approve --role owner --as alice`（作者 `agent:a1`）→ `lock` → `prove` 受影响 AC 与既有导出回归 → `archive`。若发现需数据库迁移，重算触 `migrations/**`→升 D，审批与证据 `stale`，补设计评审、回滚、reviewer 终审。

**D｜Greenfield 高风险。** 新仓 `billing` 的首个切片“webhook 验签与幂等入账”：`new … --capability payments`→`route→D`；`risk.json` 记 `protected:auth/crypto`、`public:webhook`、`data_write:ledger`、`unknowns:[replay window]`；design 列三备选（直接入账／验签＋inbox 去重／队列＋幂等键）、威胁、回滚、迁移；tasks 全 AC 映射；`approve --as alice --role owner` 与 `approve --as bob --role reviewer --stage design`（bob 非作者）→`lock`；先 `prove --phase red --expect fail --ac AC-PAY-01 -- python -m unittest tests.test_webhook_inbox`（记期望失败与哈希）→实现→`prove --phase green …`＋全量回归→`review --as bob --stage final --spec pass --quality pass`（绑 diff、测试与证据结果摘要哈希）→`check --archive`→`archive`。缺审批、RED、终审或改测试未复跑，`archive` 退出 1。

## 7. 上游与相邻生态：吸收与拒绝

据 `research/upstream/` 静态核验：

| 机制 | E 吸收 | 改造/拒绝 |
|---|---|---|
| OpenSpec v2.4.2：change＋proposal/delta/tasks；archive 原子移动、回滚、并发检测；默认 archive 对未完成任务只告警，verify 是 LLM 启发式 | change 目录、ADDED/MODIFIED/REMOVED/RENAMED delta、归档镜像哈希与回滚 | 不把 LLM verify 当门，未完成任务不得归档；补稳定 REQ、证据覆盖、审批哈希；不做 stores/worksets |
| Spec Kit v1.5.1：constitution、需求/验收/任务分离、converge append-only；门多为提示词自评 | 原则、编号分离、返工只追加 `## Rework N` | 机检规则进 policy，自评不写状态；不复制 9 命令、41 集成、11 依赖 |
| Superpowers v7.1.0：2–3 备选、规模分档、精确计划、RED→GREEN、独立评审、fix-loop 5 轮裁决；hook 只注入 | 备选/分档思想、任务写文件接口、RED 反证、D 两裁定、5 轮未清 Critical 强停裁决 | 分档改确定性路由；HARD-GATE 不冒充强制；评审结构化并绑哈希 |

**相邻生态差异**（landscape 2026-12-25）：BMAD 7.3 有 Fast Lane/Full Depth 与 `tickets.py trace`，但只静态查声明覆盖、不执行测试；SpecAtlas 有 fix/standard/full 与 `verify --record`（命令、结果、输出哈希），但证据未绑 spec/基线；Specstride 有独立 critic、nonce 与批准重验，但 534 个 TS 文件、治理运行时过重；GWT 无 step definitions 不能执行。因此 E **不把“有校验/有分轨”当新意**，专攻：稳定 AC ID＋spec 哈希＋基线/头 SHA＋命令定义/工具版本＋输入 manifest 的证据记录，输入一变即 `stale`；只在 L/S/D 决定“要几张批文、多深评审”。首版不造扩展市场、多代理编排、图分析或遥测。设计上的自创组合（未做全生态查新）：风险 floor＋预算棘轮＋scope 重算联动，审批与轨道/风险/规格哈希绑定，升档自动失效，三轨共用会过期的证据协议。

## 8. 失败模式与防线

| 失败模式 | 防线 | 残余边界 |
|---|---|---|
| 分类过轻 | 实际 diff 重算；路径/类型硬信号；未决项强制；scope guard；任一 actor 可升级；事故后以 D 改 policy 补信号 | 语义风险取决于声明，故意隐瞒或未知的未知会漏报 |
| 降档套利 | 无人工降档；低轨只省工件与批准；聚合棘轮；越界升档并废审批/证据；spike 不可交付 | 等窗口期或跨 capability 拆可避统计规则，靠抽审 |
| 虚报完成 | 聊天与 Markdown 勾选不入状态；`proven` 由 CLI 投影；缺 AC、失败、未映射、终审缺位全阻断 | 只证命令跑过且绿，不证测试写对或验收完整；D 审测试 diff，S 仅 owner 与覆盖门 |
| 测试/证据篡改 | 自己执行并哈希命令、输入清单、输出；改测试即 stale；D 审测试 diff 与 RED | 恶意作者可先写弱断言；本地防不了共谋 |
| 过期证据 | 绑 spec/risk/revision/track＋baseline/head SHA＋输入 manifest＋命令/工具指纹；archive 复检；时间不代替哈希 | 外部服务、环境与随机性未全固化；flaky 需重跑并记失败 |
| 并发/丢更新 | CAS 失败退出 3；归档全局锁、校验 spec 基线、冲突拒绝、pre-image 回滚；events 追加 | 不管源代码合并；多人写需 Git/worktree/单写者 |
| 流程膨胀 | 仅三轨 13 命令；L 六步；D 才独立评审；无工作流 DSL；本地 events 统计升级率/耗时；加轨按 D 改 policy＋ADR | 13 命令仍偏多；阈值不校准会误升或排队 |

## 9. 安全、许可、治理与版本

本地优先：零遥测、不联网、不自动升级、不绑模型。`prove` 执行仓库声明命令，等同仓库代码：argv 直调、超时、cwd 防越界、env 白名单、输出限长哈希可脱敏；v1 非沙箱。`actor` 仅作审计归因：校验≠作者且角色在 policy；真实身份与分支保护交 Git 签名/CODEOWNERS/CI。自写 MIT，不复制上游源码长文；NOTICE 注明 OpenSpec/Spec Kit/Superpowers（MIT）启发；Superpowers 的 CC BY-SA/许可不明第三方文档不复制，不冒充官方插件。

`policy.json` 带 `schema_version/policy_version`；改阈值/信号/角色与机检规则本身按 D（首次 `init` 冻结）；归档记 `policy_hash` 可复算旧决定。schema 大版本不兼容即拒，升 minor 先备份；JSON 契约入测试。REQ/AC 永不复用，退役留 tombstone，`trace` 不丢旧链。ADR 记规则变化；CI 跑单测、CLI 集成、负例；`doctor` 可重建索引。

## 10. 首版最小纵切与路线

**v0.1（一个迭代）**：实现 13 命令最小面；三轨贯通；path/size/unknown 定级、scope 重算；L 自动签、S owner、D owner+reviewer+终审；delta 解析合并；argv 证据＋哈希失效＋AC 覆盖；CAS、原子归档、回滚；`--json`。**验收基线**：固定样例 `shop` 跑通 L/S/D；注入后断言：①改测试不复跑，`check --archive` 退出 1 且 `E_STALE_EVIDENCE`；②S 锁后碰 `migrations/**` 升 D 并废旧批；③同一基线并发 archive 一成一败（退出 3）无半合并；④D 冒充 L 退出 4；⑤缺 reviewer 或 RED 不能 proven；⑥断网无 key 全链通。目标 L ≤6 命令。**暂不做**：聚合棘轮、完整 RED 登记、schema 迁移、上游导入器、文档站。

**三轮迭代**：①红队注入降档/拆分/过期/并发/篡改，修 floor 与锁；②真实 Brownfield 跑 L、S、升级并加一个 Greenfield D，调阈值，记录命令数、升级率、误升、审批等待；③回滚/迁移演练＋只读导入一个 OpenSpec change 做金样对照，冻结 policy v1.0。每轮以复跑或负例驱动保留/回退并记 ADR。

## 11. 成本、风险、最大弱点与四案差异

**成本 [INFERENCE，未实测]**：v0.1 约 2.5–3.5k 行 Python 含测试，一名熟练工程师约 3 周；可发布 v1 再加 3–5 周。持续成本在阈值校准与 reviewer 工时，不在运行时。**风险**：硬信号过保守 → D 多、审批堵；过松 → 漏；改 policy 按 D 使校准慢；绕过 CLI 改文件只能靠 doctor 发现漂移，真阻断在 CI/分支保护。

**最大弱点**：分类器只见 diff 与声明，“未知的未知”和语义风险不可确定；本地 CLI 不能证明审批者真独立。E 交付的是可审计约束、保守默认与追责链，不是正确性证明。**只留一个差异化能力**：确定性最低轨＋无人工降档＋实际 diff 触发单调升档，且三轨共用会随输入自动过期的证据协议。

**与四案差别**（仅据案名与分工，不评正文）：规格契约流水线以固定阶段/契约为组织中心，E 以风险路由为第一抽象，流程随轨投影而非常量长链；变更图谱用跨变更/依赖关系推影响面，E 不建图、不做调用图，只用清单 diff、路径/类型与 capability 聚合，更粗但可解释；验证内核对证明本身做深，E 不重造证明技术，只决定各轨需要何种证据与独立性，CLI 证据是底线；薄协议适配器联邦以多协议互操作/适配器为中心，E 只有单一权威 `.helix/` 与一份主技能，上游单向导入、不双写不联邦。E 可作这四者的轨道策略层，而非替代其图谱或验证实现。

## 12. 红队八维自评（提案阶段，纯设计，自评不计分）

landscape 的竞品事实不构成本方案的可复核工件，未据此上调任何自评分。

| 维 | 分 | 依据与证据等级 |
|---|---:|---|
| D1 意图与变更清晰度 | 3.0 | [E1] 目标/非目标、画像、三轨例子与失败判定齐；无实跑，不给 4 |
| D2 可追溯性 | 3.0 | [E1] 稳定 REQ/AC、任务—文件—证据—归档显式链与正反向 trace；无实跑查询 |
| D3 独立验证强度 | 3.0 | [E1] floor、argv、退出码、哈希、stale 与负例成文；未注入实测 |
| D4 开发者体验 | 2.5 | [E1] L 六步免 design/tasks/批准；但 13 命令、阈值与多角色未经试用，处 2–3 |
| D5 Brownfield 安全与回滚 | 3.0 | [E1] 基线清单、delta、CAS、归档锁/回滚/冲突设计；无隐式不变量仓库实测 |
| D6 可扩展与工具中立 | 3.0 | [E1] 标准库/离线/单一权威/只读适配边界成文；无两种执行者实跑 |
| D7 可维护性与治理 | 3.0 | [E1] 单状态机、schema/policy 版本、哈希、ADR、CI/doctor 方案齐；未实现 |
| D8 落地证据与演进性 | 3.0 | [E1] v0.1 纵切、验收基线、失败判定、证据字段与命令具体；无 E2/E3、无独立复跑 |

自算（RUBRIC v1.0；最弱关键主张均 E1，e=0.75、u=0.60）：R=20Σp·s=**59.0**，A=**44.3**，U=**12.0**（约 32.3–56.3）。A 低于提案线 45 约 0.7；这是纯设计自评，不作为门槛结论，红队独立冻结 s 后才有效。提升只能靠把 v0.1 做成、让负例与纵切成为 E2/E3，或在实现后由红队重评，不靠本稿抬分。
