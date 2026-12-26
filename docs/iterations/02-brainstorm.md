# 迭代二：头脑风暴与取舍（让评审发现与轨道约束闭环）

> 起点：v0.2.0（main `6956e4d`）已修复首版阻断 B1–B3 与 I1–I4，99 项测试通过、覆盖率 85.00%。  
> 参与者：architect-a、architect-b、architect-c、scout-landscape（4 人，各 5 候选，共 20 条，含多条反直觉/减法建议）；主控汇总；red-team 迭代一复评结论另行纳入。  
> 注意：本轮坚持“小步高杠杆”，不扩平台、不增加导入器/UI/签名/自动风险评分；最大改动限于 review 记录可选字段与既有规则收口。
>
> **事后更正（v0.4.0，见 `03-brainstorm.md` 与 `03-result.md`）**：本文件记录迭代二当时的取舍，不重写历史。独立复评发现并已在迭代三修正三点：(1) F4 声称的 v0.2 归档兼容未在 v0.3 实现（B5），v0.4 已恢复 true legacy v0.2 归档兼容；(2) “light 仅改陈述且 AC 不变可 verified”被语义反转反例击穿（I8），v0.4 收紧为 light 只能 ADDED，任何 MODIFIED/REMOVED 既有需求必须升档；(3) JUnit 隐藏 testcase 仍可经 properties/system-out/嵌套 testcase 绕过（I5b），v0.4 已收紧容器结构校验与 testsuites 汇总核对。

## 1. 候选汇总

| 主题 | 提出者 | 核心机制 | 价值/门槛 | 成本 | 主要风险/必拦负例 |
|---|---|---|---|---|---|
| **Review findings 闭环** | a,b,c,landscape（4/4） | review 增加可选 `findings[{id,severity,summary}]` 与 `resolves[]`；open blocker/major 跨指纹保留；仅原评审人可在新指纹记录 resolve；未关 blocker 阻断 check/archive，任何其他人的 fresh pass 不能清掉 | D2/D3/D7，H1 | M | 表单化/走过场；**A 提 F1 blocker → B 给 fresh pass 未 resolve → 仍拒归档；A 在旧指纹 resolve 无效** |
| **Light 契约面地板（不按 MODIFIED 标签一刀切）** | b,landscape（a/c 提窄护栏） | light 不得 REMOVE 既有需求、不得增删改既有 AC；仅改标题/陈述而 AC 逐字不变才可 light；任何契约面变化需先升 standard；项目可配置 `sensitive_capabilities` 硬 floor；不按路径/语义自动分类 | D1/D3/D5，H4 | S–M | 误伤文案类 light；**light 删需求/改 AC 被拒；只改陈述且 AC 不变仍可 light**（LedgerLite 旧 light 改过 AC 文案，v0.3 同型新变更将要求 standard，需说明） |
| **轨道只升不降 + retrack 审计** | a,b,c,landscape | manifest 历史推导有效轨道；手改降档/不一致报 `track-history-mismatch`；`retrack` 仅允许 light→standard→deep 升档并记录 reason；升档改变指纹、旧证据/评审 stale | D3/D5/D7 | S | 单轨误选/摩擦；**手改 deep→light 持旧证据 → 拒；降档/同档 retrack → 拒** |
| **Deep 双模式须不同评审人键** | a,c,landscape（b 建议只警告） | 当前独立+对抗可由同一非作者两条记录满足；要求 deep 两种有效 fresh pass 的归一化 reviewer 键不同（仅归因约束，不认证身份）；缺第二人则该变更不可 verified | D3/H1 | S | 小团队摩擦/化名绕过；**Alice 的 independent 与 ` alice ` 的 adversarial 均 pass → 仍缺第二评审人** |
| **RED→GREEN 同 oracle** | b,c（a 建议只做 oracle 冻结；landscape 主张先手工 spike） | prove 增加 red/green 阶段、oracle 摘要、按 deep 要求配对的失败→通过证据 | D3/D8 | M | 补红摆拍、外部依赖天然红、测试重构失效；**换测试/命令后旧 RED 配新 GREEN → 拒**；设计分歧大，本轮不做 |
| **撤实现反证 / 变异探针** | c,landscape | 撤新实现或注入变异后测试须失败（killed） | D3 | M–L | 补丁脆弱/不相关，工具链复杂；本轮不做（仅未来 spike） |
| **Oracle/测试冻结与签核** | a | 新变更保存旧测试快照，测试修改需评审逐项签核 | D3 | M | 合法重构被卡；本轮不实现，列为路线图 |
| **敏感能力/路径硬 floor** | a | 项目显式声明敏感 capabilities，命中时 light 被 check 拒 | D3/D5 | S | 漏标/错标；作为 light 地板的一部分实现（可选 config） |
| **身份/签名/nonce** | b,c | SSH 签名或局域签发 | D3 | M | 同仓库可被改/化名仍可绕过；仍不造身份，依赖 CI/组织权限 |
| **上游 importer / 迁移器 / UI** | a,c,landscape | 只做 draft 导入、schema migrate、HTML | D6/D4 | M–L | 平台扩张稀释核心；本轮冻结 |
| **减法/聚焦** | a,b,c,landscape | 不做平台扩张，余量做真实复跑/负例/发布收口 | D8/聚焦 | S | 被评功能少；本轮接受 |

## 2. 主控取舍（迭代二范围）

### 本轮实现

1. **结构化 review findings 闭环（P0）**
   - 兼容旧评审记录：`findings`、`resolves` 为可选字段，旧记录视为无 findings；不重写历史归档。
   - `review` CLI 新增 `--finding ID:SEVERITY:SUMMARY`（可重复；severity=`blocker|major|minor`）与 `--resolve ID`（可重复）。
   - 规则：
     - finding ID 在变更内唯一（`F1`、`F2`…）；severity 限三类；summary 非空单行；
     - `verdict=pass` 不得新提 blocker/major（只能提 minor 或零 finding）；`changes-requested` 可提任意；
     - 只有提出该 finding 的评审人（trim+casefold）可在**后续记录**中 resolve；resolve 必须针对已存在、未解决的 finding，且其记录指纹必须与提出时不同（证明在改动后复核；不允许同一指纹上自说自话关闭）；
     - 未关闭的 blocker/major → 全局 error `open-findings`，阻断 `verified` 与 archive，任何其他评审人的 fresh pass 不能清除；open minor → warning，不阻断；
     - trace/JSON 输出 findings 状态（open/resolved、谁提出/解决、指纹、对应记录）；`next` 给出由原评审人 resolve 的提示。
   - 选择理由：LedgerLite 真实评审事件已经证明“测试全绿但 AC 未满足”只有靠评审发现；把发现变成跨指纹不丢失的账本是当前最高杠杆的评审完整性补强。限制：仍是本地归因字符串；不认证真实身份，不强制 disallowed finding 必须填 summary 之外的字段。
2. **Light 契约面地板 + 轨道只升不降（P0）**
   - `light` 只允许：ADDED 新需求，或 MODIFIED 既有需求但**验收标准（AC 的 ID/标题/正文）逐字不变**（只改需求标题/陈述等非验收契约措辞）。
   - `light` 不允许 REMOVE 既有需求、不允许改/增/删既有 AC；`check` 报 `track-too-low` 并提示 `retrack` 升 standard 后重新评审。`sensitive_capabilities`（可选 config 列表）命中的能力不得 light。
   - 有效轨道由 history 推导；手改 manifest 降档/不一致报 `track-history-mismatch`；新增 `spechelix retrack <change> --track standard|deep --reason "..."` 只升不降，写 history，指纹变化令旧证据/评审 stale。
   - 选择理由：避免作者用 `light` 隐式删除/弱化既有 AC 或手改降档；保留真正的文案级轻改（只动陈述、AC 不变）——不采用“一刀切 MODIFIED 就升档”。LedgerLite 旧 light 变更改过 AC 文案，v0.3 同型**新**变更需 standard，这是更严格契约面的代价，将写入文档。
3. **Deep 独立与对抗须不同评审人键（P0，收紧）**
   - deep 的 independent pass 与 adversarial pass 必须来自不同归一化 reviewer 名；只要求存在一对不同即可（若 independent 有 Bob、Carol，adversarial 有 Carol，Bob↔Carol 成立）；同一人两条记录/大小写变体不算。`check` 报 `dual-mode-reviewer-separation`，`next` 给出需第二评审人的提示。
   - 不认证身份：改名仍可绕；是流程隔离约束，不是安全身份证明。文档明确单评审人团队不能完成 deep，需第二人或改小范围/升档论证。
4. **回归与证据**：保留 v0.2 全部 99 项行为并更新受新地板影响的测试（light MODIFIED 改 AC 的测试改为 standard + 评审）；新增负例测试；版本升至 0.3.0；CHANGELOG/README/usage/architecture/limitations/SKILL 同步；本工作树质量门、wheel smoke、LedgerLite doctor 复跑；请 red-team 独立复评。

### 明确不做（本轮）

| 候选 | 决定 | 理由 |
|---|---|---|
| RED→GREEN 同 oracle / 撤实现反证 / 变异探针 | 延后到迭代三或路线图 | 设计分歧大（a 建议冻结 oracle、b/c 不同方案），涉及新证据模式与测试重构；本轮先关评审与轨道漏洞，避免半成品 |
| Oracle 测试冻结/签核 | 延后 | 与 RED 方案耦合，影响测试重构体验；列为路线图 |
| 自动语义风险分类/路径扫描 | 不做 | 误报高、易绕过；只保留项目显式声明的 sensitive_capabilities 与确定性 AC 规则 |
| 上游 importer / schema 迁移器 / UI / 签名 | 保持冻结 | 平台扩张、权重低；保留在限制与路线图 |
| 同一变更 findings 同时支持文件输入/AC 关联字段 | 不做 | CLI 字符串足够本轮；避免表单过重。finding summary 可写 AC 编号，trace 不自动解析关联 |

## 3. 验收标准（先写后做）

- **F1 Findings 闭环**：A 提出 F1:blocker；B fresh pass 未 resolve → check 仍有 open-findings 且 archive 被拒；A 在原指纹 resolve → 拒绝；修改代码重新 prove 后 A 在新指纹 pass 并 `--resolve F1` → finding resolved、check verified、archive 成功。minor finding 可 warning 不阻断；pass 不得新提 blocker/major；未知/重复/非原评审人 resolve 被拒；旧评审无 findings 字段仍兼容。
- **F2 Light 地板与轨道历史**：light REMOVE 既有需求 → `track-too-low`；light MODIFIED 改 AC → `track-too-low`；light MODIFIED 仅改陈述/标题、AC 不变 → 可 verified/archive；light 命中 sensitive_capabilities → `track-too-low`；手改 manifest track → `track-history-mismatch`；`retrack` 升档成功且旧证据/评审 stale、降档/同档报错。
- **F3 Deep 双评审人**：同一归因名（含大小写/空白变体）录 independent+adversarial → `dual-mode-reviewer-separation`，不得 archive；不同评审人各一个 pass → verified；作者仍被拒。
- **F4 回归**：原 99 项中受新地板影响的测试已按新规则改写（非删除覆盖）；新增测试；pytest 覆盖率 ≥85%；ruff/build/wheel smoke 通过；LedgerLite 旧归档 doctor 仍 OK；v0.2 归档/评审记录兼容。
- **F5 文档诚实**：版本 0.3.0；CHANGELOG/README/usage/architecture/limitations/SKILL 同步；保留首版失败与未关闭项（RED/GREEN、importer 等）；不宣称“世界级/已通过”。

## 4. 预期与已知代价

- 收益：评审发现不再随指纹/新 pass 消失（LedgerLite 类问题可逐项闭环）；light 不再能隐式改弱既有 AC 或删需求；deep 双视角至少有程序性分离。
- 代价：finding 需 reviewer 多输参数；单评审人无法独立完成 deep；ledgerLite 旧 light 改 AC 的模式在新变更中需 standard；不解决测试 oracle 正确性与 RED 证明，这两项仍是限制。
