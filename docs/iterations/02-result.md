# 迭代二结果：让评审发现与轨道约束闭环（v0.3.0）

> 状态：**迭代二实现完成，但独立复评未通过验收**（对象 `784f686`，red-team 判定见 §5）；发现的新阻断/重要项由迭代三 v0.4.0 处理。本文件记录当时改动与自测证据，**不自判通过**。  
> 起点：main `6956e4d`（v0.2.0）；实现提交 `d5fda96`（分支 `iter2`），合并提交 `784f686`（`main`，v0.3.0）。  
> 输入：`docs/iterations/02-brainstorm.md`（4 位 teammate、20 条候选）＋ red-team 迭代一复评（B4/I5/I6/I7/M2）。

## 1. 本轮目标与取舍

原计划只做三件“高杠杆收口”：结构化 findings 闭环、light 契约地板 + 轨道只升不降、deep 双模式不同评审人。但迭代一复评报告在实现前到达并判定 **仍未通过（A=67.3，G4 未过）**，新增阻断 B4 与重要发现 I5/I6/I7、次要 M2；因此本轮把**关闭红队新阻断/重要项放在第一位**，再交付上述补强。没有启动 RED→GREEN 同 oracle、撤实现反证、变异探针、oracle 冻结签核、自动语义风险分类、身份签名、上游导入器/schema 迁移器/UI——这些仍明确列在限制与路线图中。

| 来源 | 发现/候选 | 本轮处理 |
|---|---|---|
| red-team 迭代一 | **B4 阻断**：不同变更并发 archive 同一能力丢需求且 doctor OK | 工作区级 archive 锁 + 同一规范快照合并/specs_before + 写前 CAS + 并发/锁/CAS 测试 |
| red-team 迭代一 | **I5 重要**：不一致/非法 JUnit 被接受 | JUnit 根/容器/直接 testcase/必需汇总属性一致性严格校验 + 攻击测试 |
| red-team 迭代一 | **I6 重要**：doctor 归档字段审计缺口 | 固定 manifest 字段集；校验 archived_at、acceptance_covered、evidence_digest、archive_reverification 与归档证据；删除不可验证的 generator_version；旧 v0.1 兼容 |
| red-team 迭代一 | **I7 重要**：只改 evidence 的 passed/result 即可 verified | check 重解析报告并与 evidence 记录计数比对；失败证据合法无效报告判 gate-failed，虚假绿色判 invalid-evidence |
| red-team 迭代一 | **M2 次要**：覆盖率数字 85.03 vs 85.00 | README/CHANGELOG/结果统一 85.00%，复评状态如实更新 |
| 4/4 teammate | 结构化 findings 闭环 | 已实现（详见 §2） |
| 4/4 teammate | light 契约地板 + 轨道审计 | 已实现（详见 §2） |
| 3/4 teammate（b 建议仅警告） | deep 独立与对抗不同评审人键 | 采纳为 check 硬错误；只要求存在一对不同，不认证身份 |
| b/c/landscape | RED→GREEN、撤实现反证、变异探针、oracle 冻结 | **延后**：设计分歧大、成本 M–L，避免半成品；本轮优先关闭已证实缺口 |
| 所有 teammate | 不做 importer/UI/签名/语义分类器 | 保持冻结 |

额外修复：`doctor` 不再要求 `specs/changes/archive` 空目录存在（Git 不跟踪空目录，新克隆应通过）；归档 manifest 的 `archive_reverification[].evidence_path` 改为归档内相对路径，便于 doctor 与归档 artifact 对账。

## 2. 实现内容

### 2.1 红队新阻断/重要项

1. **归档跨变更串行 + CAS（B4）**
   - `SpecHelix.archive` 在变更级锁之外获取工作区级 `.spechelix/locks/archive.lock`（`O_CREAT|O_EXCL`，payload 含 scope/change/operation/pid/host/acquired_at/nonce）；冲突立即报退出码 2，消息给出 holder，并要求等待后重新 `check`（基线可能 stale）。
   - `_archive_locked` 对全部规范主文件**只读一次**形成 `canonical_snapshots`，解析、`merge_delta`、`specs_before`、回滚原件与写前 CAS 均使用同一份字节；不再在合并后二次读取规范生成 `specs_before`。
   - 写前对每个目标规范重新读取并逐字节比较；不相等则抛 CAS 错误且**不写任何文件**；外部非协作写入窗口被缩小到 CAS→replace 的极小间隙（已在 limitations 披露）。
   - 失败后回滚仍按快照恢复原字节；锁在 finally 中按 nonce 释放。
2. **严格 JUnit（I5）**（`reporting.py`）
   - 根必须 `testsuite` 或 `testsuites`；`testsuites` 只能直接含 `testsuite` 且至少一个；`testsuite` 的直接子元素只允许 `testcase`/`properties`/`system-out`/`system-err`（拒绝嵌套 suite 与未知容器）。
   - 每个 suite 必须有 `tests`、`failures`、`errors` 汇总属性（`skipped` 出现时同样校验），均须为非负整数且等于直接 `<testcase>` 分类计数；只统计直接 testcase。
   - 多 suite 汇总；任何 failed/error/skipped 或 run=0 仍非绿。失败证明可记录无效报告（gate-failed）；只有声称 pass/green 结果而报告不支持才判 invalid-evidence。
3. **check 重解析报告（I7）**（`evaluation.py`）
   - 报告 hash 匹配后调用 `validate_report_file` 重解析，要求 evidence 的 `result` 与解析计数逐字段相等；只改 evidence 的 `passed`/`exit_code`/`result`/`result_ok` 会触发 `invalid-evidence`（gate state invalid）。
4. **doctor 归档全字段审计（I6）**（`service.py`）
   - archive manifest 固定字段集：缺字段/未知字段（包括 `generator_version`）报错；新归档不再写 `generator_version`，不再宣称验证该值。
   - 校验 `archived_at` 为带时区 ISO-8601 且换算本地日期与归档文件夹日期一致，并与 `archive_reverification.performed_at` 相等。
   - 校验 `acceptance_covered` 为排序唯一列表，且同时等于归档 delta 的活跃 AC 集合与重跑门禁 acceptance 映射并集。
   - 按 artifact 重算 `evidence_digest` 并比对。
   - policy_version 2 必须含 `archive_reverification`；校验 shape、指纹、逐 gate 的 archive-purpose evidence（change/gate/purpose/passed/exit_code/同一 fingerprint/recorded_at/绿色 result）以及门禁覆盖完整。
   - 旧 v0.1 归档（policy_version 1、无 archive_reverification，如 LedgerLite）仍兼容。

### 2.2 评审发现闭环

- 新模块 `src/spechelix/findings.py`：finding 解析/校验、review record shape 校验（与 evaluation 共用）、按记录顺序折叠账本。
- Review JSON 可选 `findings[{id,severity,summary}]` 与 `resolves[ID]`；旧记录缺失字段视为空。
- CLI：`review --finding ID:SEVERITY:SUMMARY`、`--resolve ID`（均可重复）；服务层 `record_review(findings=..., resolves=...)`。`check --json`/`status --json` 的 ChangeReport 增加 `findings[]`；`trace` 输出并展示 findings。
- 规则：ID `F<数字>` 且变更内唯一；severity `blocker|major|minor`；summary 单行非空 ≤1000；`pass` 不得新提 blocker/major；resolve 只能指向此前已存在、未关闭、由原评审人（trim+casefold）提出、且记录指纹不同于提出时指纹的 finding；同记录先处理 resolves 再加入新 findings，故不能自提自关；未知/重复/非原评审人 resolve 均拒绝。
- open blocker/major → `open-findings` error（跨指纹保留，其他评审人的 fresh pass 无法清除）；open minor → `open-minor-findings` warning（`--strict` 下失败，普通 archive 不阻断）。`next` 给出由原评审人 `--resolve` 的指引。

### 2.3 Light 契约地板、轨道只升不降、`retrack`

- `.spechelix/config.json` 新增可选 `sensitive_capabilities`（默认 `[]`，校验合法能力名并去重排序）；命中该列表的能力不得 light（即使只 ADDED）。
- light 地板（evaluation）：不得 REMOVE 既有需求；MODIFIED 既有需求必须保持 AC 的 id/title/正文逐字相同（object 相等）；违规逐项报 `track-too-low` 并附升档/重证/评审提示。light ADDED 仍允许；仅改需求标题/陈述且 AC 不变仍 verified/archive（测试覆盖）。
- `policy.validate_track_history(history)` 从 `created` + `retracked` 推导有效轨道；`retracked` 必须 from=当前有效轨道、to 严格更高；`created` 必须在首位且唯一。
- evaluation：坏历史报 `track-history-invalid`；有效轨道与 manifest.track 不一致（手改降档、升档无历史等）报 `track-history-mismatch` 并阻断。
- 新服务方法 `retrack_change(change_id, track, reason)` 与 CLI `retrack`：只允许严格升档（light→standard/deep 或 standard→deep），reason 必填 ≤500，写 `retracked` history、更新 manifest.track；轨道进入指纹，旧证据/评审自动 stale，按新轨道需补的文档由 check 要求。`spechelix retrack <id> --track ... --reason ... [--json]`。

### 2.4 Deep 双评审人分离

- evaluation 在模式校验后，对 deep 的 independent/adversarial 最新 fresh 非作者 pass 集合检查是否存在不同归一化 reviewer 键；不存在一对不同时报 `dual-mode-reviewer-separation` 并阻断 verified/archive。
- 只要求存在一对不同即可（例如 independent: Bob/Carol，adversarial: Carol → Bob↔Carol 成立）；同一名字大小写/空白变体不算不同。
- 现有 LedgerLite deep 归档的两个评审人本就不同（Independent/Adversarial 两个不同名），不受影响；测试 helper 改为 deep 默认生成两个不同评审人。归因约束，不认证身份。

## 3. 质量证据（主控自测，非独立验收）

| 检查 | 结果 | 原始日志 |
|---|---|---|
| pytest 全量 | **exit 0；123 项通过**（artifacts 9、cli 12、cli_inprocess 8、findings_unit 6、integrity_iter2 7、iteration1 18、iteration2 9、proof_and_archive 17、reporting 8、service 16、specs 13） | `research/evaluation/logs/iteration2-pytest.txt` |
| 覆盖率 | **85.48%**（门槛 85%；`--cov=spechelix --cov-report=term-missing`） | 同上 |
| ruff | `ruff check src tests`：All checks passed（无 fix 残留） | `logs/iteration2-ruff.txt` |
| build | sdist `spechelix-0.3.0.tar.gz` 124,676 B；wheel `spechelix-0.3.0-py3-none-any.whl` 85,217 B | `logs/iteration2-build.txt` |
| clean venv wheel smoke | 新 venv 仅装 wheel：`SpecHelix 0.3.0`；init `ok:true`；doctor `ok:true`；new light draft 成功 | `logs/iteration2-wheel-smoke.txt` |
| LedgerLite 示例 | `init --force` 刷新 v0.3 适配；`doctor --json` `ok:true`（0 active / 4 archived / 1 capability；旧 v0.1 归档兼容）；13 项 unittest 通过 | `logs/iteration2-example.txt` |

测试面新增重点负例/正例：

- findings：A 提 F1 blocker → B fresh pass 不清除、archive 拒；A 同指纹 resolve 拒；改动+重新 prove 后 A 新指纹 resolve → verified/archive；pass 新提 blocker/major 拒；未知/重复/非原评审人 resolve 拒；手写非法记录 → `invalid-finding` 且阻断后续记录；minor 只 warning 且可归档；旧记录无 findings 兼容。
- deep：Bob independent + `' bob '` adversarial → `dual-mode-reviewer-separation`，Carol adversarial 后通过并归档。
- light/轨道：改既有 AC、REMOVE、sensitive capability（即使 ADDED）→ `track-too-low`；仅改陈述且 AC 不变 → verified/archive；手改 light/deep → mismatch；retrack 降档/同档/空 reason 拒，升档成功但 stale，补文档+重证+新评审后 verified/archive。
- B4：两个 verified light 变更同时 archive 同一空 auth 能力 → **仅一方成功**，另一方得到仓库锁冲突或 baseline-stale；失败方 rebase/re-prove/archive 后规范同时含 FR-001、FR-002，doctor OK，归档 manifest 2 个，无残留锁。
- 锁/CAS：人工 archive.lock 阻断并提示 holder、doctor 列锁；merge 钩子注入规范外部修改 → CAS 拒绝、无规范写入/无归档目录/锁释放。
- JUnit：11 类非法输入（skip/failed/errors 汇总不符、错误根、testsuites 直接 testcase、未知容器、嵌套 suite、缺必需属性、非整数/负数、tests 数不符、空 testsuites 等）全部拒绝；prove exit0 + 不一致 JUnit → 失败证据且 check gate-failed。
- I7：skipped 证明后仅改 evidence → invalid-evidence 且 archive 拒。
- I6：逐项篡改 archived_at、acceptance_covered、evidence_digest、缺 archive_reverification、reverify passed/performed_at/evidence_path/fingerprint、添加 generator_version → doctor 均失败，恢复后通过；旧 LedgerLite v0.1 归档 doctor OK。

## 4. 自我反思

- **做对的事**：把“红队新阻断”置于新功能之前；findings 解决了 LedgerLite 实际发生的“测试绿但 AC 未满足/发现只在 notes 中”问题；light 地板避免了按 MODIFIED 标签一刀切误伤纯文案，同时阻止隐式删除/弱化 AC；归档串行锁是比复杂 CAS 重试更简单可靠的本地修复，CAS 作为外部编辑兜底。
- **代价/风险**：light 契约地板使旧 LedgerLite 中“light 改 AC 文案”的同型**新**变更必须升 standard（旧归档不重评）；单评审人团队无法完成 deep；findings 需要 reviewer 多输参数，可能被当作填表或换名绕过；archive 全局锁降低并发吞吐但归档频率低，可接受；JUnit 严格要求 `tests/failures/errors` 三个汇总属性与直接 testcase 结构，可能拒绝一些非标准但真实的 JUnit 产出（用户可用 `spechelix-json` 或修正生成器），这是为了关闭 I5 的明确取舍。
- **还没解决**：测试有效性（oracle 强度、RED/GREEN、变异探针）未自动证明；身份仅归因；light ADDED 初始误选仍靠人；无导入器/迁移器/撤回/断电恢复日志；远端 CI 未运行。
- **过程反思**：本轮再次因吸收红队发现而扩大范围（从 3 项新功能变成 5 项修复+4 项补强），这让改动量偏大；但这些都是已证实的阻断/重要项或 4/4 共识，属于必要收口。后续第三轮应克制，只做最高价值且不引入半成品平台的收尾（例如发布/维护者体验收口、文档与真实复跑、或经独立复评确认的残余阻断修复），不再堆功能。

## 5. 独立复评

### 5.1 复评结论（red-team，对象 `784f686`/`d5fda96`）

- **判定：未通过验收。** 实现级 **A=71.2±4.5**（R=73.6，区间 [66.7, 75.7]；较迭代一 67.3 **+3.9**、较首版 +5.4，数值达到 70），但 **G5 未通过**（G1/G2/G3/G4 通过），原因是 B5 兼容回归与 I5b/I8 事实/边界问题。报告：`research/evaluation/iteration2-red-team-review.md`、`iteration2-scorecard.json`。
- **关闭/无回退**：B4（跨变更并发 archive 独立复现：一胜一明确 exit2 locked，输家 rebase/re-prove/archive 后两需求均在、doctor OK；CAS 注入未写任何文件；锁清理）；I5 原发现（汇总/根/隐藏 testcase 等攻击被拒）；I6（逐项篡改归档字段检出、v0.1 归档 OK）；I7（仅改 evidence 判 invalid-evidence）；M2（123 通过/85.48%，与历史 85.00% 记录一致）；旧 B1/B2/B3/I1–I4/M1 无回退。findings 主路径、deep 分离、light 对 REMOVE/改 AC/sensitive 拒绝、retrack、手改轨道、fresh clone 空目录、CLI/JSON 均通过。
- **新发现（迭代三必须处理）**：
  - **B5（阻断 / G5）：v0.2 真实归档在 v0.3 doctor 失败。** v0.2 manifest 带 `generator_version: "0.2.0"` 且 `archive_reverification[].evidence_path` 为根相对 `.spechelix/changes/<id>/evidence/...`；v0.3 严格字段集与归档内相对路径校验拒绝，导致 `ok=false` 且误报无规范来源；违反迭代二 F4“v0.2 归档兼容”的承诺。修复：doctor 识别 legacy v0.2 布局，仅对此布局容忍信息性 `generator_version`（发出不可独立验证的 warning）并归一化根相对 evidence 路径后对账；新归档仍禁止 `generator_version`、必须是归档内相对路径；加入由真实 v0.2 CLI 生成并提交的固定 fixture 回归测试。
  - **I5b（重要）：隐藏 testcase 宣称不成立。** 将 `<testcase>` 藏进 `<properties>`、`<system-out>` 或嵌套 testcase 会被旧校验忽略而绿色；`<testsuites>` 根汇总不一致也被忽略。修复：`properties` 只许 `<property>`（且无子元素）；`system-out/system-err` 只许文本；testcase 子元素白名单且只许文本；testsuites 根汇总若声明必须与实际总计一致；补反例测试。
  - **I8（重要）：light 可语义反转规范陈述而 AC 不变。** 如既有 “MUST reject expired sessions” 改为 “MUST accept all expired sessions”，AC 逐字不变即被 v0.3 放行并归档。v0.4 收紧：**light 只能 ADDED 新需求，任何 MODIFY/REMOVE 既有需求一律 `track-too-low` 要求升档**；上文 §2.3/§3 中“仅改措辞且 AC 不变可 light”的历史描述已被此规则取代，README/usage/SKILL 同步更正。
  - **I9（次要）：手写 retracked 事件可缺 `at`/`reason`。** v0.4 要求非空 `at`、`reason`，可选 `by` 若非空；新 retrack 记录 `by=变更作者`；否则 `track-history-invalid`。
  - **M4（次要）：同时改 `archived_at` 与 `reverify.performed_at` 到同一日另一时间仍 OK。** v0.4 将两者绑定到重验证据 `recorded_at`（不得早于证据时间，不得晚于 300 秒以上）；仍明确：拥有全权重写并可一致重算所有字段者超出本地完整性威胁模型，不宣称“全字段抗篡改”。

### 5.2 迭代三（v0.4.0）修正

- 上述 B5/I5b/I8/I9/M4 已修复并补测试；另完成 doctor 只读 `compatibility` 体检、发布证据索引、ROADMAP、贡献者记录与最终报告。详见 `docs/iterations/03-brainstorm.md`、`03-result.md` 与 `research/evaluation/iteration3-red-team-review.md`（如由 red-team 另出）。
- 迭代二留下的 RED→GREEN 同 oracle、撤实现反证、变异探针、oracle 冻结、自动迁移器、身份签名、导入器/UI 等仍**未实现**，只进入 ROADMAP 的进入条件，不进入验证声明。
- v0.4.0 最终独立复评：第一轮未通过（A=74.1，G5 未过：I10）；I10/M6/M7 修复后，red-team 最终重评（对象 `05b767d`）判定**通过最终验收**（A=74.1±4.5，G1–G5 全过，I10 关闭）。报告：`research/evaluation/final-red-team-review.md`、`final-red-team-rereview.md`。迭代二本身的历史判定仍为“未通过”，不因后续修复改写。
