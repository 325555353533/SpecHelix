# 迭代三结果：修复复评阻断与发布收口（v0.4.0）

> 状态：**实现与主控自测完成；最终复评第一轮未通过（A=74.1，G5 未过：I10；M6/M7 次要）；I10/M6/M7 修复后，red-team 最终重评（对象 `05b767d`）判定通过最终验收（A=74.1±4.5，G1–G5 全过，I10 关闭）**。本文件记录改动、自测证据与反思；验收结论来自独立红队重评报告，不是主控自判，也不等于世界级或外部认证。  
> 起点：main `11dfae7`（含 v0.3.0 `784f686` 与迭代一/二红队报告）；实现于分支 `iter3` 工作树，合并提交见最终 `git log`。

## 1. 输入与取舍

- 迭代三头脑风暴：architect-a/b/c、scout-landscape 各 3 候选，共 12 条，见 `docs/iterations/03-brainstorm.md`。4 位一致建议**停止扩功能，做发布收口**；其中 a/b/c 建议加入 `doctor` 只读兼容体检，landscape 反对再加代码、主张纯发布一致性包。
- 在实现前，red-team 迭代二复评报告到达：**A=71.2±4.5，数值达到 70 但判定未通过，G5 未过**；B4/I5 原项/I6/I7/M2 关闭且旧关闭项无回退，但新发现 **B5 阻断**（v0.2 真实归档在 v0.3 doctor 失败）、**I5b 重要**（JUnit 隐藏 testcase 仍可绕过）、**I8 重要**（light 可反转规范语义而 AC 不变）、I9/M4 次要。
- 按既定原则“新阻断/重要项优先于新功能”，本轮范围确定为：
  1. 先关闭 B5、I5b、I8、I9、M4；
  2. 实现一个小的只读 `doctor.compatibility` 体检（不新增命令、不自动迁移、不改 check/prove/archive 语义）；
  3. 发布收口文档与确定性契约测试（release-evidence、ROADMAP、CONTRIBUTORS、最终报告、0.4.0 发布说明、历史结果更正）；
  4. 明确不做 RED→GREEN、变异探针、oracle 冻结、自动迁移器、签名、导入器、UI 等（见 `docs/roadmap.md`）。

## 2. 实现内容

### 2.1 B5（阻断）：v0.2 真实归档兼容恢复

- 复评证据：用 v0.2.0 源码生成的 archive manifest 带 `generator_version: "0.2.0"`，`archive_reverification.results[].evidence_path` 为根相对 `.spechelix/changes/<change_id>/evidence/...`；v0.3 doctor 报 `unexpected=generator_version` / `evidence_path missing` / 规范无来源。
- 修复（`service.py::doctor`）：
  - 识别 **legacy v0.2 布局**：policy_version=2 且 reverify 结果中存在以 `.spechelix/changes/<change_id>/` 开头的 evidence_path；
  - 仅此布局允许 `generator_version`（必须为非空字符串；发 warning：旧信息字段仅为兼容容忍、不独立验证）；
  - 仅此布局把根相对 evidence 路径归一化为归档内 `evidence/gates/...` 后与 archived artifacts 对账；归一化前校验前缀与 `..`；非 legacy 归档若用根相对路径或出现 `generator_version` 仍报错；
  - 当前 v0.3/v0.4 归档仍写归档内相对路径且不写 generator_version；已有测试“fresh archive 加 generator_version 被拒”保持通过。
  - **I10 后续修复（最终复评第一轮后）**：原 legacy 判定仅看任一根相对路径，导致当前归档只改根相对路径（或加任意 generator_version）即被当作 legacy 放行。现要求旧版特征**同时合法**：`generator_version` 必须匹配 `0.2.<digits>`，且全部 reverify 路径必须为 `.spechelix/changes/<change_id>/...` 根相对；否则按当前格式处理，只加字段/只改路径/任意非 0.2 generator+根相对/0.2.x 但路径仍归档内相对均被拒。反例见 `tests/test_iteration3_edges.py::test_current_archive_cannot_self_declare_itself_legacy_v02`。**残余边界**：无签名 manifest 无法与“全权重写并同时伪造 0.2.x generator 与全部根相对路径的完整旧版形状”区分；该重标记属已披露的本地完整性/全权伪造边界，不再宣称“新格式在任何改写下必定拒绝”。
- 回归 fixture：`tests/fixtures/v02_archive/` 由**真实 v0.2.0 CLI（commit 6956e4d）** 在临时项目生成后提交（含 manifest、gates、evidence、report、delta、change.json、constitution/skill/AGENTS/config），非手写假数据。测试断言原始 manifest 确有 generator_version=0.2.0 与根相对路径；v0.4 doctor `ok=true`、errors=[]、出现 legacy warning、compatibility archive_policy_versions={"2":1}、status update-available（generator 0.2.0≠CLI 0.4.0）。

### 2.2 I5b（重要）：JUnit 容器/隐藏 testcase 封堵

- `reporting.py::_load_junit_xml` 增补：
  - suite 直接子元素 `properties` 只能包含 `<property>`；`<property>` 不得有子元素（可含属性/文本）；
  - `system-out`/`system-err` 只允许文本，禁止任何子元素（拒绝藏在其中的 testcase）；
  - `<testcase>` 直接子元素白名单 `error|failure|skipped|system-out|system-err`，且必须只含文本（禁止嵌套 testcase/未知容器/在 failure 里嵌元素）；
  - `<testsuites>` 根若声明 `tests|failures|errors|skipped` 汇总属性，必须为非负整数且等于全部 suite 实际总计；`testsuites` 只能直接含 `testsuite`（原有）。
- 测试：`tests/test_reporting.py` 攻击列表新增 6 条（properties 藏 testcase、system-out 藏 testcase、嵌套 testcase、testsuites 汇总不一致、property 嵌子元素、failure 嵌子元素），合法多 suite/命名空间/properties/system-out 保持通过并新增根汇总一致检查。

### 2.3 I8（重要）：light 收紧为“只能 ADDED”

- 复评证据：既有 “MUST reject expired sessions” 改为 “MUST accept all expired sessions”，AC 逐字不变，v0.3 verified 并归档。
- 修复（`evaluation.py`）：light 下任何 `MODIFIED` 既有需求都报 `track-too-low`（不再比较 AC 是否相等）；任何 `REMOVED` 既有需求、命中 `sensitive_capabilities` 同样拒绝；light 只允许 `ADDED` 新需求。报错提示 `retrack --track standard --reason ...` 后重新证明/评审。
- 测试：`tests/test_iteration2.py` 将原“仅措辞/AC 不变可通过”测试改为 `test_light_cannot_modify_existing_requirement_even_with_identical_acceptance`，覆盖 MUST reject→MUST accept 语义反转 与 纯文案澄清（加解释）两例均 `track-too-low`、规范逐字不变、archive 拒绝；原有 light-mod-ac→retrack→standard→verified 路径保持通过。
- 文档/技能同步：README、usage、architecture、limitations、CHANGELOG 0.4、SKILL.md、agents-block、LedgerLite README 均更正 v0.3 的“AC 不变可 light”说法；`02-brainstorm.md`/`02-result.md` 作为历史保留并加事后更正说明。

### 2.4 I9（次要）：retrack 审计字段

- `policy.validate_track_history` 对每个 `retracked` 事件要求非空字符串 `at`、`reason`；若存在 `by` 必须非空字符串；**M6 后续修复**：`at` 必须能被 `datetime.fromisoformat` 解析为 ISO-8601 时间戳（`not-a-time`/`x` 被拒），文档与代码一致。`service.retrack_change` 新记录 `by = manifest.author`。缺失/非法 → `track-history-invalid` 并阻断 verified/archive。
- 测试：`tests/test_findings_unit.py` 合法历史补 at/by；新增缺 at、缺 reason、空白 by 三反例；`tests/test_iteration2.py` retrack 流程保持通过。

### 2.5 M4（次要）：归档时间绑定重验证据

- `service.py::doctor` 解析 `recorded_at`（必须带时区 ISO-8601），要求 `recorded_at <= archived_at <= recorded_at + 300s` 对每个重验结果成立；此前已校验 `performed_at == archived_at` 与归档本地日期。将 archived_at 与 performed_at 同时挪晚 600 秒的反例被检出。
- 边界：拥有全权重写并可一致重算所有字段/哈希者仍可伪造自洽历史；不宣称抗篡改，仅本地一致性与证据约束。

### 2.6 `doctor` 只读 `compatibility` 体检

- `service._compatibility_summary` + `doctor` JSON 新字段 + `cli._cmd_doctor` 人类摘要（`compatibility:`、`[ACTION]`、`[INFO]`）。
- 纯读取 config/gates/reviews/archive manifest；测试 `_snapshot` 校验 doctor 前后工作区文件哈希完全不变，且不自动修改 config/generator_version/gates/归档。
- 语义：
  - `status=current`：generator 与 CLI 一致、无推荐动作、无 unsupported；
  - `status=update-available`：仅 generator 版本不同（建议显式 `init --force` 刷新托管文件，不迁移 gates/evidence）；旧 legacy 归档仅在 `notes` 说明，不触发 update；
  - `status=unsupported`：任一活跃 gates schema ≠ 2（旧 1、未来 3+、缺失/不可读）或归档 policy_version 不在 {1, 当前策略版本}；写入 `unsupported_items` 并给手工升级/升级 CLI 动作；`check`/`prove` 仍拒绝对应变更；旧 v0.1/v0.2 归档不算 unsupported。
  - 活跃旧 review（无 findings/resolves 字段）只计数 `legacy_reviews_without_findings`，仍兼容。
- 测试：`tests/test_compatibility_iter3.py` 8 项（current、只读、old generator、schema1/3 unsupported+恢复、legacy review、v0.1 示例、人类输出、v0.2 真实 fixture、时间绑定）；另 `tests/test_iteration3_edges.py` 4 项补足 legacy v0.2 损坏字段/路径、当前归档字段与 reverify 边界、compatibility 面对坏 gates/review/manifest 的稳健性、JUnit testsuites 根汇总边界。

### 2.7 发布收口

- `docs/release-evidence.md`（主张→命令/日志/环境/未验证项）、`docs/releases/0.4.0.md`、`docs/roadmap.md`、`CONTRIBUTORS.md`、`docs/final-report.md`；
- `tests/test_docs_contract.py`（5 项确定性检查：版本/CHANGELOG/发布说明；原始日志数字/主套件 135 passed + 文档契约 5 passed（合计 140）/覆盖率/ruff/build/产物/示例；证据索引声明与测试引用；ROADMAP/贡献者；禁用无据宣称与本地链接存在）；
- 历史记录更正：`docs/iterations/01-result.md` 之前已补红队未通过；本轮 `02-brainstorm.md`/`02-result.md` 补 B5/I5b/I8 等事后更正与迭代二红队结论；README 迭代表填迭代二/三状态；usage/limitations/compatibility 清理 v0.2 旧规则（尤其 deep “同一评审人分两次”已改为不同评审人硬要求）。
- 版本 0.4.0：`pyproject.toml`/`__init__.py`；示例适配用 v0.4 `init --force` 刷新（旧归档保持 v0.1 字节不变）。

## 3. 质量证据（主控自测，非独立验收）

| 检查 | 结果 | 原始日志 |
|---|---|---|
| pytest 主套件 + 覆盖率（I10/M6 修复后重跑） | **136 passed；总覆盖率 86.64%**（门槛 85%；本次日志运行值，不同运行 86.6%–86.7% 小幅波动） | `research/evaluation/logs/iteration3-pytest.txt` |
| 文档契约测试（主日志生成后单独运行） | **5 passed**；共 **141 项测试通过** | `research/evaluation/logs/iteration3-docs.txt` |
| ruff | All checks passed! | `logs/iteration3-ruff.txt` |
| build | sdist `spechelix-0.4.0.tar.gz`、wheel `spechelix-0.4.0-py3-none-any.whl` 构建成功（字节数见 build 日志） | `logs/iteration3-build.txt` |
| clean venv wheel smoke | 新 venv 仅装 wheel；`SpecHelix 0.4.0`；init ok、doctor ok、new draft 成功 | `logs/iteration3-wheel-smoke.txt` |
| LedgerLite | doctor `ok:true`；0 active/4 archived/1 capability；compatibility current + legacy v0.1 notes；unittest 13 tests OK | `logs/iteration3-example.txt` |
| 历史回归 | v0.2 真实 fixture doctor ok；v0.1 示例 ok；fresh clone 空目录测试保留；旧红队关闭项由 v0.4 全量测试覆盖 | 见上日志与 `tests/test_compatibility_iter3.py` 等 |

新增/更新测试重点：

- B5：真实 v0.2 fixture 完整 doctor 通过（warning/字段/path 归一化）；当前格式只加 generator_version、只改根相对路径或任意非 0.2.x generator+根相对均拒；仅 `generator_version:0.2.<digits>` 且全部 reverify 路径根相对同时成立才进入 legacy（I10 反例测试）；无签名全权重标记完整旧版形状属已披露边界。
- I5b：新增 6 类容器/汇总攻击全拒；合法多 suite/root 汇总一致/properties 通过。
- I8：语义反转 + 纯文案澄清均 track-too-low、规范不变；light ADDED 仍通过（既有测试）。
- I9：缺 at/reason/空白 by → track-history-invalid；新 retrack 记录 by/at/reason。
- M4：同时偏移 archived_at 与 performed_at 600 秒被检出；恢复后通过。
- compatibility：只在内存/读取层；文件哈希前后一致；旧版本/未来 schema fail-closed 提示；不改变 doctor ok/check 语义。
- 文档契约：版本/日志/链接/禁用无据宣称；实测日志与 README/evidence 数字一致。

## 4. 自我反思

- **做得对**：在迭代二被否后没有“解释掉”问题，而是把三条根因写成可回归测试并反转了之前的错误取舍（light“AC 不变即可”被证明不安全）；为兼容修复使用真实旧版本生成物 fixture，而不是手写假 manifest；发布了“未实现清单/进入条件”与“未验证环境”，避免把三轨、findings、测试全绿包装成世界级。
- **代价**：v0.4 收紧 light 会让 v0.3 下可行的“改文案 light”流程变慢（必须 standard/deep），但这是防止规范语义被静默反转的必要摩擦；严格 JUnit 可能拒绝非标准但曾可用的 XML，出错信息明确指向容器/汇总问题，用户可修正生成器或用 `spechelix-json`；doctor 对 v0.2 归档的信息性 generator_version 只 warning、不独立验证，是兼容与可验证性的显式折中。
- **仍未解决**：测试有效性（RED/GREEN、变异探针、oracle 正确性）仍只靠独立/对抗评审与人工；身份仅本地归因；light 新增需求的初始风险分类仍靠人；没有自动迁移器/导入器/撤回/断电恢复；仅 Windows 3.12 本地实测。最终验收仍由红队报告决定。
- **过程反思**：迭代三范围克制（一个只读体检+修复+发布文档），没有再开新平台；红队再次证明“上一轮修复可能引入新回归”，因此兼容测试必须用真实旧版本产物，且“未验证”不能写成“兼容”。Windows 下测试临时目录位于父级 Git 仓库内导致 `git status` 极慢的摩擦记入 release-evidence 复跑提示，避免后续维护者误判为死锁。

## 5. 最终独立复评

### 5.1 第一轮（对象 `5304425`）：**未通过**

- red-team 最终复评判定：**未通过最终验收**。实现级 **A=74.1±4.5**（R=76.6，区间 [69.6,78.6]；较迭代二 +2.9、较首版 +8.3，数值达到 A≥70 与净升≥8），但 **G5 未通过**（G1–G4 通过）：新发现**重要 I10**——v0.4 的 legacy v0.2 判定可被同一 manifest 自我声明：新归档只改 `evidence_path` 为根相对即 `doctor ok=true`；再加任意 `generator_version:"9.9.9"` 也 ok（仅 legacy warning），与文档“新格式仍拒 generator_version/根相对路径”不符。另 M6（retrack `at` 未校验 ISO 格式）、M7（独立复跑覆盖率 86.66–86.70% 与文档/日志 86.62% 精确值差异）、M4b（+60s 成对位移仍在 300s 容差内，已披露）为次要。
- 报告：`research/evaluation/final-red-team-review.md`（SHA256 前缀 `5034ce56e9fe5e30`）、`final-scorecard.json`（前缀 `3972e9c8daf65a48`）。
- 本轮**已确认关闭/通过**：B5 原问题（真实 v0.2 与 v0.3、v0.1 归档均可通过，独立自建旧归档并通过，只读）；I5b 全拒且合法 pytest JUnit 通过；I8 light 只能 ADDED（语义反转与纯文案 MODIFIED 均 track-too-low、规范字节不变；ADDED 通过）；I9 缺 at/reason/空 by 被拒；M4 600 秒成对篡改检出；B1–B4、I1–I7、M1/M2、findings/deep/retrack/v0.1 兼容无回退；`doctor.compatibility` 只读且语义正确；135 主测试 + 5 文档契约通过（独立隔离 TEMP/干净导出），ruff/build/wheel smoke/LedgerLite 通过。

### 5.2 最终重评（对象 `05b767d`，父 `ce6ae6b`）：**通过最终验收**

- 已修：legacy v0.2 判定要求 `generator_version=0.2.<digits>` 且全部 reverify 路径根相对同时成立；新增 `test_current_archive_cannot_self_declare_itself_legacy_v02` 反例与真实 v0.2 fixture 正例；`retracked.at` 改为 ISO-8601 解析校验并补 `not-a-time`/`x` 反例；文档说明覆盖率运行值小幅波动与无签名全权重标记边界。
- red-team 重评结论：**通过最终验收**。实现级 **A=74.1±4.5**（R=76.6，区间 [69.6,78.6]）；较迭代二 +2.9、较首版 +8.3，达到 A≥70/净升≥8；**G1–G5 全部复跑通过**。I10 重放全部反例通过：只加 generator_version、只改根相对、任意非 0.2 generator+根相对、0.2.x 但路径不变均 doctor `ok=false`；真实 v0.2 fixture 与独立自建真实 v0.2、真实 v0.3、v0.1 LedgerLite 均通过；完整旧版形状（0.2.x + 全部根相对）仅在已披露的全权重写边界内通过。M6：`at="not-a-time"/"x"` 被拒，合法 ISO 通过；M7：独立隔离 TEMP 主套件 **136 passed / 86.68%**，提交日志 **136 passed / 86.64%**，文档明确 86.6%–86.7% 波动；clean `git archive 05b767d`（无 dist）docs contract **5 passed**，合计 **141**；ruff/clean build/fresh venv wheel smoke/LedgerLite 均通过；旧 B1–B5、I1–I9、findings/deep/light/retrack/v0.1 兼容无回退。
- 报告：`research/evaluation/final-red-team-rereview.md`（SHA256 前缀 `502ad52d8e0c8599`）、`final-rereview-scorecard.json`（前缀 `6f5c182e8e7d86cd`）。第一轮报告 `final-red-team-review.md`/`final-scorecard.json` 原样保留。
- **残余边界（不阻断验收，已披露）**：M4b 300s 时间绑定容差（+60s 成对位移仍通过；600s/-60s 检出）；无签名全权重标记（0.2.x generator + 全部根相对完整旧版形状）；本地归因身份；无 RED→GREEN/变异探针/oracle 冻结/flaky 未验/自动迁移/撤回/断电 WAL/签名/导入器/导出/UI/自动语义分类；仅 Windows 3.12 本地实测、远端 CI 未运行、OS 级/跨平台/跨主机/NFS/大仓未测；无外部采用、第三方或独立人类审计（红队是独立智能体，不是独立人类）。验收通过 ≠“世界级/行业第一”。
