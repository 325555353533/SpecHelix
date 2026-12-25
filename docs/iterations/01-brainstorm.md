# 迭代一：头脑风暴与取舍（归档可信 + 并发不丢更新）

> 触发：v0.1.0 首版完成并提交 `4cb013c`；75 项测试、86.71% 覆盖率、ruff/build/wheel smoke 通过；LedgerLite 真实 deep 变更中，**测试全绿但 independent 与 adversarial 评审都给出 changes-requested**，修复字段级错误与隐私告知后才在同一新指纹上通过并归档。  
> 参与者：architect-a、architect-b、architect-c、architect-e、scout-landscape（各自独立提出 6 项，共 30 个候选，至少 2 项反直觉）；主控汇总。red-team 的首版独立评审与本轮验收另见 `research/evaluation/`。

## 1. 收到的 30 个候选（按主题去重）

| 主题 | 提出者 | 核心想法 | 预期收益 | 成本 | 主要风险/必拦负例 |
|---|---|---|---|---|---|
| **归档当前树重跑** | a,b,c,e,landscape（5/5） | `archive` 不全信旧证据：持锁重算指纹、在当前代码树重跑全部 gates，任一失败/运行中变化则拒绝且规范字节不变 | D3/D8，H1 | M | 慢/flaky 门使归档变脆；**伪证 passed 但命令实退 1 → 拒归档** |
| **同一变更单写锁 / 双归档竞争** | a,c,e,landscape | `O_EXCL` 锁 + pid/host/time；archive 持锁到合并；doctor 报告陈旧锁；同一变更并发写/双归档只允许一个 | D5/D7，H3 | S/M | 崩溃残留锁阻断；**两进程同时 archive 同一变更只成功一次、规范只合并一次** |
| **rebase 重叠保护**（b 独特发现） | b（a/c 的 findings 间接相关） | 当前 rebase 只换 baseline；若 A 改了 FR-001、B 也 MODIFIED FR-001，B 可仅凭 rebase 后旧 delta 静默覆盖 A 的新条款。记录基线快照/条款哈希，重叠必须显式合并确认 | D5/D2，G4 | M | 误伤独立修改/增加摩擦；**A、B 同改 FR-001，A 归档后 B 仅 rebase → 必须拒绝或要求逐条接受并重证** |
| **结构化 review findings 闭环** | a,b,c,e,landscape（5/5） | `notes` 自由文本，新 pass 会清掉旧 changes-requested；引入 findings（id/severity/AC/位置/摘要）和 resolves；未关闭 blocker 阻断；仅原提出者/新指纹复核可关闭；deep 两模式最好不同评审人 | D2/D3/D7，H1 | M | 表单负担/形式化；**A 提 blocker，B 不逐条关闭就 pass → 仍拒** |
| **RED→GREEN 同 oracle / 撤实现反证** | b,c,e,landscape（a 建议后置） | `prove --stage red/green` 或 `--counterfactual` 在临时副本撤新实现，要求同 oracle 的测试先失败、实现后通过；防 `assert True` | D3/D8，测试有效性 | M–L | 补票/摆拍 RED、外部依赖天然红；**RED 与 GREEN 用不同测试，或撤实现后测试仍绿 → 拒** |
| **负向变异探针** | c,e | gate 声明已知坏样本/最小变异，测试必须失败才算有效 | D3 | M–L | 补丁脆弱、探针不相关；**变异后测试仍过或补丁不适用 → 不算 killed** |
| **轨道防降档 / 硬 floor** | c,e,landscape | 默认 standard；light 须理由；MODIFIED/REMOVED 既有需求、安全/支付/迁移路径强制升档；作者不得自改降档；deep 双评审最好不同人 | D1/D3/D5，D4 可能降 | S–M | 误升档/漏语义风险；**作者把 deep 改成 light 或支付变更报 light → 拒归档** |
| **light 减法：无 tasks / maintenance 路径** | a,e,landscape | light 免手写 tasks（由 AC 派生），或允许受控 `delta: none` 仅回归原有 AC 的纯文档/重构；scope 外夹带代码即拒 | D4/D5，H4 | S–M | 成绕过后门/过程审计变弱；**maintenance 改了 src/ 却无 delta → 拒** |
| **oracle 冻结 + 测试改动签核** | a | gate 声明测试选择器并记录哈希；测试变化须 reviewer 逐项签核；RED 仅自述不硬门 | D3 诚实上限 | M | 合法测试重构被卡；**删测试/加 skip 后命令仍 exit 0 但 oracle 变且无签核 → 不得 verified** |
| **上游一次性只读导入 → draft** | a（b/c/landscape 主张后置） | `import openspec\|speckit` 默认 dry-run，`--write` 只生成 draft；记录 source_sha；绝不导入勾选/证据/verified；未知语法明确报错 | D6（权重 8） | M | 映射失真被误当验证；**导入物含已勾任务或 verify pass 仍只能 draft** |
| **签名/外部身份** | b | SSH 签名评审、开放公钥目录、CI 白名单 | D3（需外部锚） | M | 公钥表若也在仓库内可被同权重改，易成仪式；应把强信任放保护分支/CI |
| **冻结“更聪明门”/不造平台** | c,landscape | 不追 LLM 裁判、自动风险评分、HTML/IDE、插件市场、双向同步；先关 H1/H2/H3 | 聚焦/可信度 | S（省） | 看似功能少；但避免用功能数掩盖证据缺口 |

## 2. 主控取舍（迭代一范围）

### 采用并本轮实现

1. **归档强重跑当前树 + 最终一致性校验（P0，全票）**  
   归档前重跑全部 gate，证据由本次运行产生；运行前后指纹必须一致，且校验评估→合并期间无变化。失败/运行中变化 → 拒绝，规范字节不变。这直接关闭 ADR-0001 记录的 v0.1 最大缺口与红队 H1。
2. **基线快照 + rebase 重叠保护 + rebase 后强制重新举证（P0，architect-b 发现）**  
   新变更保存目标规范的原始基线快照；rebase 时逐条比较 delta 中 MODIFIED/REMOVED 的基线条款与当前规范。若同一条款已被其他变更改动，rebase 默认拒绝并列出重叠 ID；作者必须把当前变化纳入 delta、显式 `--accept-overlap <ID>`（逐条，不提供 `all` 一键）并记录 reason。任一基线的改变都会进入输入指纹，rebase 后旧证据/评审自动 stale，不能带着旧证明归档。  
   *这修正了“rebase 只换哈希”的静默覆盖风险，比本轮直接上事件账本更小成本地补上 G4。*
3. **同一变更单写锁（P1，4 人提出）**  
   所有会改变单个变更状态的操作（`prove`、`review`、`task`、`rebase`、`archive`）先获取 `.spechelix/locks/<change-id>.lock`（`O_CREAT|O_EXCL`，内容含 pid/host/op/time/nonce）；冲突时明确报持有者，不覆盖；正常结束释放；`doctor` 提示遗留锁并给出人工移除指引（不自动抢锁）。测试覆盖冲突拒绝、释放后可重试、双 archive 只有一个成功、doctor 报告遗留锁。锁是本地协作友好型机制，**不宣称跨主机分布式锁**。

### 暂缓/不做（本轮）

| 候选 | 决定 | 理由 |
|---|---|---|
| findings 闭环 | 暂缓到迭代二优先候选 | 价值高但需要新评审数据模型/CLI/迁移；本轮先关 G2/G4 最大缺口。LedgerLite 的首轮 changes-requested 已证明现有非作者评审+stale 能拦错 |
| RED/GREEN、撤实现反证、变异探针 | 暂缓到迭代二评估 | 设计分歧（a 提醒“摆拍红”与重构成本；C/E 认为对测试有效性必要）。先用独立/对抗评审与真实拦错案例说明当前边界 |
| 轨道硬 floor/降档锁 | 暂缓到迭代二 | 有价值（尤其防止 light 被滥用），但需要细分类与对现有三轨测试/示例的迁移；不与归档重跑混在一轮避免回归面过大 |
| light 无 tasks / maintenance | 不做当前默认 | 与“任务↔需求可追溯、完成须逐切片”核心冲突；若未来提供，必须严格 scope 校验与强制回归，不能默认免任务 |
| 上游 importer | 暂缓到迭代三 | D6 权重仅 8；当前 D3/G2 缺口更影响“世界级”可信度。按 b/c/landscape 建议，将来也只做一次性 draft 导入，绝不同步/双写 |
| 本地签名评审 | 不做 | 仓库内公钥同样可被全权重写，容易制造“已验证身份”的假象；真实身份锚应在受保护 CI/组织权限或外部签名服务，继续在限制文档中声明 |
| 更多 UI/LLM 裁判/平台功能 | 拒绝 | 与零依赖、离线、反自证定位冲突；代码/测试/文档证据优先 |

## 3. 迭代一验收标准（先写后做）

- **A1 归档重跑**：注入“旧证据看似通过但当前门禁命令实际失败”，`archive` 必须退出 1、不写规范、活跃变更仍在；修复后才可归档。重跑通过时归档 manifest/输出记录本次重跑摘要。原“归档不重跑”测试/文档全部更新。
- **A2 重叠保护**：A 修改 FR-001 并归档；B 基于旧基线也 MODIFIED/REMOVED FR-001。B 仅 `rebase --reason` 必须失败并列出 FR-001；更新 delta 后带 `--accept-overlap FR-001` 仍须重新 prove、review；未重新举证 `archive` 拒绝。不相关新增/修改的 rebase 无需 overlap 标志。
- **A3 指纹**：基线快照与 manifest baseline 纳入输入指纹；rebase 后旧证据/stale、旧评审失效；任务勾选/证据文件仍不误伤。
- **A4 并发锁**：同变更锁冲突返回明确错误（exit 2/1），不改状态；正常路径释放；doctor 报遗留锁；双 archive 竞争只有一个成功。
- **A5 回归**：现有三轨生命周期、LedgerLite 归档完整性、回滚/doctor、CLI JSON/退出码继续通过；新增负例测试；覆盖率不低于 85%；ruff/build/wheel smoke 通过。
- **A6 文档/版本**：版本升至 0.2.0；CHANGELOG、README、usage、architecture、limitations、SKILL.md 同步；更新 ADR-0001 的实施状态；保留所有红队/首版证据；不夸大世界级。

## 4. 预期与风险

- 收益：H1（归档信任）从“只读已有证据”变为“当前树真实重跑”，H3 的并发覆盖风险降低；D3/D5/D8 证据有望提升。
- 代价：归档变慢；flaky 门会让归档更常失败（这是它应该做的）；同变更并发写会得到明确错误而非静默覆盖；rebase 流程多一步显式确认。文档会解释这是刻意的摩擦。
- 不做但已知：测试 oracle 仍可能写错（LedgerLite 案例已示），本轮不声称解决测试有效性；findings 仍未结构化；身份仍是本地归因。
