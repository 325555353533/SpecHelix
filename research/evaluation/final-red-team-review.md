# SpecHelix v0.4.0（迭代三）最终独立验收复评

日期：2026-12-26｜评审：red-team（独立）｜任务：task-17｜对象：**main commit `530442560407c71d72ab0e9d53e60026bbfeede6`**（v0.4.0；迭代三合并 `26084a8`，实现 `3b7d6a7`）

> ## 结论先行
>
> **未通过最终验收。** 实现级评分 **A = 74.1 ± 4.5**（R = 76.6，区间 [69.6, 78.6]）；较迭代二 +2.9，较首版 +8.3；数值达到 A≥70 与“较首版净升≥8”。但硬门槛 **G5 未通过**（G1–G4 通过），且发现一项未关闭的**重要**缺陷 **I10**：v0.4 新增的 legacy v0.2 兼容判定可被同一 manifest 的两个字段自我声明——**把新归档的 `evidence_path` 改成根相对（甚至再加任意 `generator_version:"9.9.9"`）后，`doctor` 报 `ok=true`**，与 `03-result.md` L24、`docs/releases/0.4.0.md` L15、`CHANGELOG.md` L9“新格式仍拒 generator_version/根相对路径”的事实陈述不符。按任务规则（重要项即不得判通过）与 G5 一票否决，**不能宣布 v0.4.0 最终验收通过或三轮迭代目标完成**。
>
> **本轮已关闭**：B5（真实 v0.2 与 v0.3 归档均可被 v0.4 doctor 校验，legacy warning/路径归一化/只读正确）；I5b（properties/system-out/嵌套 testcase/failure 子元素/testsuites 汇总攻击均拒，合法 pytest JUnit/多 suite/命名空间通过）；I8（light 只能 ADDED，MUST→MUST accept 与纯文案 MODIFIED 均 `track-too-low`，规范字节不变）；I9 的缺 `at`/缺 `reason`/空 `by` 均被拒；M4 的 600 秒成对挪动被检出。旧 B1/B2/B3/B4、I1–I7、M1/M2、findings/deep/retrack/v0.1 兼容无回退。`doctor` 只读 `compatibility`、140 项测试（135 主套件 + 5 文档契约）、ruff、clean build/wheel smoke、LedgerLite 均按交付运行；**唯一导致最终未过的新问题是 I10**，另有 M6/M7/M4b 次要边界。

## 1. 对象、范围与方法

- **对象**：`git rev-parse HEAD` = `530442560407c71d72ab0e9d53e60026bbfeede6`（v0.4.0）；迭代三合并 `26084a8`，实现 `3b7d6a7`；前版本 `784f686`（v0.3.0）；首版 `4cb013c`（v0.1.0）。
- **独立材料**：`RUBRIC.md` v1.0；`docs/iterations/03-brainstorm.md`、`03-result.md`；`docs/releases/0.4.0.md`；`docs/release-evidence.md`；`docs/final-report.md`；`docs/roadmap.md`；`CONTRIBUTORS.md`；README/CHANGELOG/limitations/usage/compatibility；`src/spechelix/` 中 `reporting.py`、`policy.py`、`evaluation.py`、`service.py`、`cli.py` 的 v0.3→v0.4 diff；新增 `tests/test_compatibility_iter3.py`、`tests/test_iteration3_edges.py`、`tests/test_docs_contract.py`、`tests/fixtures/v02_archive/` 及更新测试。
- **独立性**：不照抄 lead 的 `03-result`/发布文档。全部下表结果由 red-team 实际执行；独立导出旧版本源码构造真实旧归档；自写 probe 位于 main 之外的 `D:\d盘\spechelix-probe17\`，并用 `GIT_CEILING_DIRECTORIES=D:\d盘` 避免父仓 Git 干扰；未修改 main 的源码、测试、项目文档或配置。仅新增本报告与 `final-scorecard.json`（历史两份红队报告未改）。
- **环境**：Windows；CPython 3.12.10；Git 2.55.0.windows.5；`.venv` 为项目 0.4.0 可编辑环境。测试 TEMP 首次误落到仓库内回退目录（结果记录为辅助运行）；随后按仓库外可写临时目录 + Git ceiling 重跑，主套件 135 项通过。

## 2. 独立复跑：质量门、构建、wheel、示例、文档契约

| # | 检查 | 实际结果 |
|---|---|---|
| 1 | 主套件：`pytest --cov=spechelix --cov-report=term-missing -q --ignore=tests/test_docs_contract.py`（隔离 TEMP=`D:\d盘\spechelix-probe17\t17` + `GIT_CEILING_DIRECTORIES=D:\d盘`） | **exit 0；135 项测试通过**（收集：artifacts 9、cli 12、cli_inprocess 8、compatibility_iter3 8、findings_unit 6、integrity_iter2 7、iteration1 18、iteration2 9、iteration3_edges 4、proof_and_archive 17、reporting 8、service 16、specs 13 = **135**）；**总覆盖率独立实测 86.70%**（门槛 85%）。辅助回退临时目录运行同为 exit 0、86.66%；提交日志/README 记 86.62%（M7，见 §6）。 |
| 2 | 文档契约：**干净 `git archive 5304425` 导出（172 文件，无 dist 产物）** 下 `pytest tests/test_docs_contract.py -o addopts=-q -q`（PYTHONPATH 指向 clean src） | **exit 0；5 passed**。干净导出下 docs 契约不依赖被忽略的 dist 产物；合计 **140 项测试通过**（135+5）。 |
| 3 | `ruff check src tests` | **exit 0；All checks passed!** |
| 4 | 干净导出 `python -m build --outdir <tmp>` | **exit 0**：`spechelix-0.4.0-py3-none-any.whl` **88,747 B**；`spechelix-0.4.0.tar.gz` **135,309 B**。与 lead 日志的字节数/哈希未逐字节比对（构建元数据可能影响，不作缺陷）。 |
| 5 | fresh venv 只装该 wheel：`--version`、`init --agent all --json`、`new smoke-change --track light --author ... --json`、`doctor --json` | pip 0；`SpecHelix 0.4.0`；init 0（adapters claude,codex,cursor,generic）；new 0；doctor **0 / ok=true / generator_version 0.4.0 / active 1 / compatibility current**。 |
| 6 | LedgerLite：`unittest discover -s tests -q`；`spechelix -C examples/ledgerlite doctor --json` | unittest **exit 0；Ran 13 tests OK**（stderr 是 PowerShell 对 stderr 的包装，非失败）；doctor **exit 0 / ok=true / 0 active / 4 archived / errors=[] / warnings=[] / compatibility current / archive_policy_versions {"1":4} / legacy_archives_without_reverification 4 / 4 条 legacy v0.1 read-only notes**；工作区文件哈希前后一致（只读）。 |
| 7 | AST 绝对导入扫描 | 14 个模块全部标准库（`xml.etree.ElementTree`、`socket` 仅 `gethostname` 等）；无第三方运行时依赖。 |
| 8 | 真实旧版本材料 | 从 `6956e4d` 导出 v0.2 源码、从 `784f686` 导出 v0.3 源码，分别在临时目录用对应版本 `SpecHelix` 创建 light 变更、prove/archive 成功；再用 v0.4 `doctor` 验证（见 §3）。`tests/fixtures/v02_archive` 的原始 manifest 确有 `generator_version:"0.2.0"`、policy 2、根相对路径，doctor `ok=true`、1 条 legacy warning、compatibility update-available。 |

## 3. 迭代二发现逐项复测（B5/I5b/I8/I9/M4）

### B5｜**原阻断已关闭（真实 v0.2/v0.3 归档可通过）**；但引入 I10 边界

- 独立生成的 **v0.2.0 真实归档**（来自 `6956e4d`，manifest 含 `generator_version:"0.2.0"`、policy 2、`archive_reverification.results[0].evidence_path=".spechelix/changes/old-change/evidence/gates/tests/…json"`）：v0.4 `doctor()` → **ok=true、errors=[]**；warnings 含 `Archive '2026-12-26-old-change' carries the legacy v0.2 informational generator_version '0.2.0'; it is tolerated for backward compatibility and is not independently verifiable.`；compatibility `status=update-available`（project generator 0.2.0 vs CLI 0.4.0）、`archive_policy_versions={"2":1}`、`legacy_archives_without_reverification=0`、`unsupported_items=[]`；doctor 前后全部文件 SHA-256 不变（只读）。路径归一化后能与归档内 artifacts/evidence 对账（manifest 的根相对路径与归档内相对文件均正确）。
- **v0.3.0 真实归档**（来自 `784f686`；无 generator_version、归档内相对路径）：v0.4 doctor **ok=true、errors=[]、warnings=[]**；compatibility update-available（project generator 0.3.0）；只读。v0.1 LedgerLite 4 归档仍 OK。
- `tests/fixtures/v02_archive` 的 manifest 字段含真实旧值；doctor 通过、1 条 legacy warning、compatibility update-available；独立自建 v0.2 归档结果一致。
- **但**：v0.4 对“新归档”的 generator_version/根相对路径拒绝不完整，见 §4 **I10**。旧真实 v0.2/v0.3/v0.1 归档兼容本身已恢复。

### I5b｜**已关闭**

- 独立 `validate_report_file(...junit-xml)` 及完整 prove 复测：
  - `<properties><testcase name="h"><failure/></testcase></properties>`、`<system-out><testcase …><failure/></testcase></system-out>`、`<testcase name="a"><testcase name="h"><failure/></testcase></testcase>`、`<failure><foo/></failure>`、`<property name="x"><foo/></property>`、未知 testcase 子元素 → 全部 `counts=None`/错误；完整 prove 对 properties 隐藏失败返回 **passed=false、verified=false**。
  - `<testsuites tests="5" failures="4" errors="3">` 与实际 1 suite/1 testcase 不符、`skipped="1"` 不符、`tests="oops"` → 全部拒。
  - 合法单 suite、多 suite、XML namespace、`properties/property`、suite/system-out/system-err、testcase 内文本 system-out、一致的 testsuites 根汇总（含失败计数解析为 failed=1）均正常；**真实 pytest `--junitxml`（2 passing）** parsed 2 run/2 passed/green；完整 prove 合法多 suite JUnit passed=true/verified=true。
- I5b 反例与 CHANGELOG/03-result 的修复描述一致。

### I8｜**已关闭**

- 在已归档规范 FR-001（`The system MUST reject expired sessions.`；AC-001.1 Then 401）上创建 light：
  - 语义反转 `MUST accept all expired sessions`、AC 不变 → prove 通过但 check **verified=false、codes=[track-too-low]**，message `Light track cannot MODIFY existing requirement FR-001 in 'auth'. Only ADDED requirements may use light…`；archive blocked exit1（`evidence-stale`,`track-too-low`）。
  - 纯文案澄清（`… and must reject them immediately.`）、AC 不变 → 同样 `track-too-low`、verified=false、archive exit1；规范字节前后相同。
  - light **ADDED** FR-002 新需求（normative MUST）→ verify=true、archive 成功、doctor ok=true。  
- 结论：light 已收紧为**只能 ADDED**；旧 v0.3 的“AC 不变可改陈述”不再通过。文档 README L40/L123、limitations L27、release notes 同步；历史 02 记录保留并更正。

### I9｜**缺字段项已关闭**；M6 `at` 格式校验为次要边界

- 手写 `retracked` 缺 `at` → `validate_track_history` 报 `retracked event requires a non-empty 'at' timestamp`，check `track-history-invalid`；缺 `reason` → 对应无效；`by="   "` → `retracked event 'by' must be a non-empty string when present`、`track-history-invalid`。合法 at/reason/by → 验证通过；真实 `retrack_change` 写入 `at/by=Alice/reason/from/to` 且旧证据 stale。
- **M6（次要）**：发布说明/CHANGELOG 写“非空 `at`（ISO 时间戳）”，但 `policy.validate_track_history` 只检查 `isinstance(str)` 且非空；手写 `at:"not-a-time"` 或 `at:"x"` 返回无 issue，check 无 `track-history-invalid`。建议解析 ISO-8601（可带时区）或把文档改为“非空字符串，不独立校验格式”。不影响 I9 所要求的缺字段拒绝。

### M4｜**600 秒成对篡改已检出；300 秒容差内仍可通过（已文档化）**

- 新归档后同时把 `archived_at` 与 `archive_reverification.performed_at` 挪到同一本地日期另一时间：
  - **+600s** → doctor **ok=false**，errors 含 `archive_reverification.results[0] recorded_at is more than 300 seconds before archived_at…`；
  - +300s（叠加实际处理时延后早于 archived_at 超 300s）亦被检出；
  - **+60s** → doctor **ok=true**（仍在 300s 绑定窗口内）；-60s → `recorded_at is later than archived_at` 被检出；恢复原文 ok=true。
- 发布说明/CHANGELOG 已明确 300s 容差与全权重写边界；M4 主要反例关闭，残余为 M4b（≤300s 一致位移不检，属已披露容差/本地一致性范围）。

## 4. 新发现：I10（重要）——新归档的 legacy 判定可自我声明，违反“新格式仍拒 generator_version/根相对路径”

- **最小复现**：用 v0.4 正常创建的 light 归档（policy 2，无 generator_version，`archive_reverification.results[0].evidence_path` 原为 `evidence/gates/tests/…json`）逐项改 manifest（其余全部不变）：
  1. 只加 `generator_version:"9.9.9"` → doctor **ok=false**：`manifest has invalid field set (unexpected=generator_version)` + 无来源；这是预期的。
  2. 只把该 `evidence_path` 改成根相对 `.spechelix/changes/chg/evidence/gates/tests/…json`（**不加 generator_version**）→ doctor **ok=true、errors=[]、warnings=[]**；无任何提示。
  3. 同时把 `evidence_path` 改根相对并加 `generator_version:"9.9.9"`（任意值）→ doctor **ok=true、errors=[]**；仅 warning `…legacy v0.2 informational generator_version '9.9.9'; it is tolerated…`。用 `"0.2.0"` 同型亦 ok=true。
- **根因**：`service.doctor` 用 `legacy_v02_layout` 等于“policy 2 且 reverify 中任一 `evidence_path` 以 `.spechelix/changes/<change_id>/` 开头”来判定旧版；同一根相对路径既触发 legacy 模式又被该模式接受；`allowed_fields` 在 legacy 模式下追加 `generator_version`，但不要求它存在、也不校验 old-version 值。结果：**非 legacy（v0.4 新）归档只要被改根相对路径，就被归类为 legacy 并放行**；加任意 generator_version 也放行。
- **与宣称冲突**：`docs/iterations/03-result.md` L24“非 legacy 归档若用根相对路径或出现 generator_version 仍报错”；`docs/releases/0.4.0.md` L15“新归档（v0.3+ 格式）仍必须使用归档内相对 evidence_path，且禁止 generator_version（添加即报 unexpected）”；`CHANGELOG.md` L9“新格式仍必须归档内相对路径且禁止 generator_version”；本任务复测条件也明确要求“新格式仍拒 generator_version/根相对路径”。独立复现 2/3 直接推翻。
- **影响/等级**：**重要**。没有发现数据丢失/规范内容破坏；但 doctor 的 manifest 审计可被“把当前归档改写成 legacy 形状”绕过：根相对路径单独便静默通过、任意 generator_version 仅 warning。相对上一轮 I6 修复，这是回归性松动（v0.3 会拒新归档 generator_version/根相对路径）；并使文档/验收宣称不实（G5）。
- **修复方向**：legacy 模式必须要求**旧版特征同时存在且合法**——例如必须有非空 `generator_version` 且值属于真实旧版本范围（如 `0.2.*`；v0.2 实际写 `0.2.0`），而不是仅凭根相对路径；当前 v0.4 新归档若只改根相对路径（无 generator）或任意 generator+根相对应失败；为“新归档 + 根相对仅 / + 任意 generator+根相对 / + 0.2.0+根相对”加反例测试。若无法从无签名 manifest 区分“真实旧归档”与“被改写的新归档”，应把这种重标记纳入已披露的全权重写边界，**不能宣称新格式必定拒绝**；至少在 doctor warning/limitations 精确说明。仍应保留真实 v0.2 fixture 通过。

## 5. 旧关闭项无回退与 `doctor` compatibility 复测

### 5.1 旧关闭项（v0.1–v0.3）

- 全套 135 项通过（含 iteration1/iteration2/integrity/reporting 等既有测试）+ 独立抽样：
  - **B1**：skip 报告 prove=false/verified=false；旧测试覆盖 zero/failed/errors/坏 JSON/JUnit 非法结构；报告文件篡改仍 invalid-evidence。
  - **B2**：修正为关键字参数后的独立 20 线程×20 任务 `set_task(done=True)` → **1 成功、19 个 HelixError exit2 locked**、checked=1、锁文件不存在（首次尝试我误用位置参数产生 TypeError，已作为探测脚本错误排除，不计入产品结果）。
  - **B3**：状态门禁首次 prove 通过后置 flag → archive `ArchiveBlockedError exit1`、gate-failed、规范未创建、locks=[]。
  - **B4**：独立两 verified light 变更（alpha/beta）同时 archive（barrier + 0.5s 慢门禁）→ alpha HelixError exit2 locked、beta OK；beta `baseline-stale`→rebase→prove→verified→archive；最终规范**同时含 FR-001 与 FR-002**、两个 archive 目录、doctor ok=true、errors=[]、locks=[]。
  - **I1–I4/I5/I6/I7/M1/M2**：既有测试全通过；I7 独立改 evidence counts → `invalid-evidence`、gate invalid；默认 TEMP 上轮 3 个失败测试通过由 135 套件覆盖；v0.1 LedgerLite doctor OK。
  - findings（open blocker 跨指纹、原评审人新指纹 resolve、手写记录规则）、deep 双评审人分离、retrack 只升不降、旧无 findings 评审兼容由 135 测试套件覆盖（本轮的 v0.4 变更未触及这些逻辑；抽查无回退）。

### 5.2 `doctor` 只读 compatibility（新增）

| 场景 | 实测（doctor JSON/行为） |
|---|---|
| 当前新项目（generator 0.4.0、无归档） | `compatibility.status=current`、cli/gen 均 0.4.0、generator_matches_cli=true、fingerprint_policy_version=2、active/archived 0；doctor **ok=true**；文件哈希前后完全一致（含 `.spechelix` 全文件与 AGENTS.md）→ 只读 |
| 旧 generator=0.2.0（配置手改） | `status=update-available`、generator_matches_cli=false、action 含 `init --force`（不迁移 gates/evidence）；doctor **ok=true**；config **仍为 0.2.0**、文件哈希前后一致 |
| 活跃 gates schema=1 | doctor **ok=true**（兼容性为提示，不改既有 ok）；`status=unsupported`、active_gates_schemas={"1":1}、unsupported_items 明示、action 要求手工升级且无自动迁移；check 报 `invalid-gates`；prove **exit 2** 拒绝；文件哈希前后一致 |
| 活跃 gates schema=3（未来） | doctor ok=true、status=unsupported、active_gates_schemas={"3":1}、unsupported_items 含 schema 3；check invalid-gates、prove exit 2；不静默接受；只读 |
| 坏 gates.json（无法解析） | doctor ok=true、status=unsupported、active_gates_schemas={"unknown":1}、unsupported action、warnings 1（既有 check 警告），不崩溃；只读 |
| 旧 v0.1 LedgerLite | doctor ok=true、status=current、gen 0.4.0、archive_policy_versions={"1":4}、legacy_archives_without_reverification=4、4 条 legacy v0.1 notes、无 unsupported/action；只读 |
| v0.2 真实归档 / v0.3 归档 | 见 §3：ok=true、legacy warning（v0.2）/无 warning（v0.3）、update-available（generator 旧）、无 unsupported；只读 |
| 人类 doctor 输出 | CLI 打印 `compatibility: …`、active gates/archive policies、`[ACTION]`、`[INFO]`；JSON 字段含全部 14 键；`doctor.ok` 对 unsupported 仍按既有 integrity 语义（true），check/prove 阻断未变 |

结论：只读 compatibility 工作、不改文件/不迁移、schema1/3 与坏 gates fail-closed 提示、`doctor.ok`/check/prove 既有语义未变。**I10 不属于 compatibility summary，而是同一 doctor 的 legacy 归档字段判定漏洞。**

## 6. 发布/文档/数字审计

| 检查 | 结果 |
|---|---|
| 版本一致性 | `pyproject`/`__version__` 0.4.0；README/CHANGELOG/`docs/releases/0.4.0.md`/wheel smoke 一致；CHANGELOG 保留 0.1–0.4 历史；docs contract 5 passed 在无 dist 的干净导出 |
| 测试总数与日志 | 独立主套件 **135 passed**（退出0；13 个模块收集合计 135）；干净导出 docs contract **5 passed**；合计 **140**，与 README L174、release-evidence L25–32、03-result L76–77 一致（分两份日志是文档契约依赖主日志数字，合理） |
| 覆盖率 | 提交日志/README/final-report 写 **86.62%**；本轮独立两次运行得 **86.70%**（隔离可用 TEMP）与 **86.66%**（回退 TEMP）；均 **135 passed**、均 ≥85% 门槛。**M7（次要）**：精确覆盖率跨运行不一致（可能来自并发/时序/覆盖分支差异）；文档应写“该日志运行值 86.62%”，或稳定/四舍五入口径；不影响门槛达线 |
| ruff/build/wheel/示例 | ruff exit0；干净导出 build exit0（wheel 88,747 B / sdist 135,309 B）；fresh venv wheel 0.4.0 init/new/doctor ok；LedgerLite 13 unittest OK、doctor ok=true、current、legacy notes，与 release-evidence 一致 |
| 失败/历史记录 | baseline/iteration1/iteration2 红队“未通过”报告保留；README 表填迭代二/三状态仍明确最终待复评（03-result L103、release-evidence L66、final-report L5/L59–60/README L151–152）；未发现把最终复评写成已通过 |
| “未实现/未验证”声明 | ROADMAP/release-evidence/limitations/final-report 明示无 RED→GREEN、变异探针、oracle 冻结、自动迁移、身份签名、importer/UI、断电日志；仅 Windows 3.12 实测、远端 CI 未运行/未称跨平台全绿；无“世界级已达成”；与仓库事实一致 |
| **不实/越界表述** | **I10** 使 `03-result.md` L24、`docs/releases/0.4.0.md` L15、`CHANGELOG.md` L9 的“新格式仍拒 generator_version/根相对路径”不成立（根相对 alone 静默 ok；任意 generator+根相对 ok with warning）；`I9` 的“ISO 时间戳”并非代码校验（M6）；覆盖率精确数字差异（M7）。其余发布收口数字/链接/旧失败/未实现边界核实通过 |

## 7. 实现级评分（RUBRIC v1.0）

权重：D1 10｜D2 15｜D3 15｜D4 10｜D5 12｜D6 8｜D7 10｜D8 20。E3(e=1.00,u=.15)、E2(.90,.35)、E1(.75,.60)、E0(.50,1.00)。

| 维 | 权重% | s | e | u | 证据级 | 原贡献 | 折后贡献 | 依据 |
|---|---:|---:|---:|---:|---|---:|---:|---|
| D1 意图与变更清晰度 | 10 | **4.0** | .90 | .35 | E2 | 8.0 | 7.2 | 03-brainstorm/03-result/发布说明/roadmap 清楚记录目标、取舍、未实现项和未验证环境；无外部盲测；I10 的兼容宣称失实影响 G5/D7，未把意图清晰度抹掉。 |
| D2 规格↔代码↔测试可追溯性 | 15 | **3.5** | 1.00 | .15 | E3 | 10.5 | 10.5 | 既有 trace/check JSON/findings/轨道历史/归档 manifest 链条保持；v0.4 未新增反向查询 CLI；旧 v0.1/v0.2/v0.3 归档 doctor 可通过（I10 边界另计）。 |
| D3 独立验证强度 | 15 | **4.5** | 1.00 | .15 | E3 | 13.5 | 13.5 | I5b 独立重放全拒、真实 pytest JUnit/多 suite 通过；I8 语义/文案 light 均拒、ADDED 通过；I9 缺字段校验；I7/B1–B4/findings/deep 无回退；I10 属 doctor 兼容审计而非门禁验证失败。未达 5：仍无 flaky/未验状态、第三方复现。 |
| D4 开发者体验与认知负担 | 10 | **3.0** | .90 | .35 | E2 | 6.0 | 5.4 | CLI/JSON/人类 compatibility 输出可操作，升级提示明确；无外部新用户盲测/命令数耗时；findings/retrack/compat 概念仍多。 |
| D5 Brownfield 安全与回滚 | 12 | **4.0** | 1.00 | .15 | E3 | 9.6 | 9.6 | B4 并发 archive 全局锁+同快照+CAS 无回退（独立 barrier 复现输家 exit2、恢复后两需求都在、doctor OK）；B5 旧 v0.2/v0.3 归档恢复；I8 light 收紧；归档重跑/回滚/遗留锁/旧 v0.1 兼容保持。扣：I10 归档 manifest 兼容判定松动；无真实大改/断电/NFS 演练。 |
| D6 可扩展性与工具中立 | 8 | **2.5** | .90 | .35 | E2 | 4.0 | 3.6 | AST 全标准库；开放 Markdown/JSON/XML；需 Node/浏览器/网络均无；无 importer/扩展 SDK/跨 OS 实测。 |
| D7 可维护性与治理 | 10 | **3.5** | .90 | .35 | E2 | 7.0 | 6.3 | 版本 0.4、真实 v0.2 fixture、docs contract、release evidence/roadmap/compat 测试、135 主+5 docs 通过；无 schema 迁移器；I10 显示 legacy 兼容判定/字段治理仍不严；M6/M7 小缺口；远端 CI 未运行。 |
| D8 落地证据与演进性 | 20 | **4.5** | 1.00 | .15 | E3 | 18.0 | 18.0 | 三轮证据驱动闭环完整：135 主套件/5 docs/86.70% 独立复跑、ruff、clean build、fresh venv wheel smoke、LedgerLite 13 tests/doctor、旧版本源码对照与真实旧归档 fixture；失败记录保留、发布证据诚实标注未验证项。未达 5：无外部采用/第三方审计，I10 重要未关闭、无 RED/变异/跨平台压力。 |
| **合计** | **100** | — | — | — | — | **R=76.6** | **A=74.1** | **U=4.52；A±U = 74.1 ± 4.5；区间 [69.6, 78.6]** |

`R=20Σ(w/100·s)=76.6`；`A=20Σ(w/100·s·e)=74.1`；`U=20Σ(w/100·u)=4.52`。较迭代二 71.2 **+2.9**，较首版 65.8 **+8.3**；**A≥70 与净升≥8 的数值线达到**，但 G5 未通过（一票否决），故不能宣布最终验收通过。

## 8. 硬门槛 G1–G5（最终实现级复评）

| 门槛 | 判定 | 证据/原因 |
|---|---|---|
| **G1 单一权威源与状态机** | **通过** | `.spechelix` 单一权威源，证据/评审/findings/轨道/归档均由同一状态机派生；v0.1/v0.2/v0.3 归档在 v0.4 可读/doctor 通过（原 B5 关闭）；无第二数据库/双写。I10 是字段判定边界，不是第二权威源。 |
| **G2 独立验证闭环** | **通过** | 标准合法报告/真实 pytest JUnit/多 suite/命名空间通过；I5b 隐藏 testcase/容器/汇总攻击全拒；full prove properties 隐藏失败 passed=false；I7 evidence 改计数 invalid-evidence；I8 light 语义反转/文案均 `track-too-low`、ADDED 可验证；I1/I3/I4/旧 B1–B4、findings owner/跨指纹、deep 分离无回退。残余为身份归因/无 flaky/本地全权重写（已披露），不构成本轮新失败。 |
| **G3 离线核心与零锁定** | **通过** | AST 绝对导入全部标准库；无第三方运行时/网络/LLM/遥测；开放 Markdown/JSON/XML；未做 OS 级断网重跑（沿用静态/前轮证据，不称外部认证）。 |
| **G4 变更不破坏** | **通过** | B4 独立并发两变更 archive：一方 OK、一方 exit2 locked；输家 baseline-stale→rebase→re-prove→archive 后两需求都在、两个归档、doctor OK、无锁；CAS/回滚/遗留锁/同变更锁保持；B5 旧真实 v0.2/v0.3 归档恢复；I8 收紧 light 防语义反转。 |
| **G5 诚实与合规** | **未通过** | 发布/验收文字中的可核验事实被推翻：`03-result` L24、`docs/releases/0.4.0.md` L15、`CHANGELOG.md` L9 宣称“新格式仍拒 generator_version/根相对路径”，但独立复现**新 v0.4 归档只改根相对路径（无 generator_version）→ doctor ok=true, errors=[], warnings=[]**，**再加任意 generator_version:"9.9.9"+根相对 → doctor ok=true、仅 legacy warning**（I10）；`0.4.0` release notes/CHANGELOG 的 `at` “ISO 时间戳”亦未被代码校验（M6）；覆盖率精确值跨运行不一致（M7）。其余发布收口诚实、保留了历史失败、未冒充世界级。按 G5 一票否决，本轮验收作废；修复 I10 并更正文档后可重评。 |

**汇总：G1/G2/G3/G4 通过，G5 未通过；I10 为重要未关闭项 → 最终验收未通过。A=74.1 与 +8.3 数值线不能抵消 G5。**

## 9. H1–H5 最终判定

| 假设 | 判定 | 证据 |
|---|---|---|
| **H1 独立门拦住失败/伪完成/自审/改后旧证据** | **基本成立（残余边界）** | I5b 全拒、I8 收紧、I7/findings owner/跨指纹、deep 分离、自审变体、归档重跑均复跑通过；残余为本地归因/全权重写、无 flaky 状态，不是本轮新失败。 |
| **H2 指纹无漏绑、不过度误伤、成本可接受** | **部分成立** | v0.2/v0.3 活跃/归档兼容路径恢复；B4 并发安全通过；旧 v0.1 示例 OK；未做大仓/多语言/增量缓存/跨平台基准。 |
| **H3 Brownfield 基线与失败恢复** | **基本成立（I10 边界）** | B4 并发锁+同快照+CAS 独立通过；B5 真实旧归档恢复、只读兼容；归档重跑/回滚/旧版兼容保持；I10 属归档审计字段判定；仍无真实大改/断电/NFS/跨主机压力。 |
| **H4 轻路径可用且独立评审现实可行** | **部分成立** | light 仅 ADDED（合理收紧），findings/deep/retrack 错误提示与 CLI JSON 可用；无外部新用户盲测/命令数耗时；单评审人无法 deep（已披露）。 |
| **H5 首版/最终可交付且不过度宣称** | **部分成立（G5 否决）** | 140 项测试（135+5）、ruff/build/wheel smoke/LedgerLite、发布证据/路线图/贡献者/历史失败保留、未验证项诚实披露均独立核实；但 I10 使“新格式严格拒绝”的具体声明不实，G5 未通过，最终验收不能通过。 |

## 10. 最终验收后的优先项（≤5）与交付建议

1. **关闭 I10（唯一关键修复）**：legacy v0.2 判定必须要求真实旧版特征同时成立（至少存在且为合法旧版本 `generator_version`，如 `0.2.*`，并保留根相对路径校验）；**新 v0.4 归档只改根相对路径（无 generator）应被拒，任意 generator_version（如 9.9.9）+根相对路径亦应被拒**；加对应反例测试，同时保留真实 v0.2 fixture / v0.3 归档通过。若无法从无签名 manifest 区分被改写的新归档与真实旧归档，须把该重标记明确纳入“全权重写可伪造历史”边界，撤回“新格式必定拒绝”的强宣称；修代码后重评。
2. **更正 G5 涉及文本**：修好 I10 后更新 `03-result.md` L24、`docs/releases/0.4.0.md` L15、`CHANGELOG.md` L9 以及对 `docs/release-evidence.md`/final-report 的兼容边界表述；在最终红队报告更新前保留“待复评”，不得写成已通过；同步 M6（`at` 校验或改称非空字符串）、M7（覆盖率精确值/范围）。
3. **可选审计小修**：`validate_track_history` 解析 `at` 为 ISO-8601（带时区）；文档写清 300s 容差（M4b）与 `doctor` 本机一致性非公证；保持只读 compatibility 无回归测试。
4. **不要在本轮再扩功能**：RED→GREEN/变异探针、oracle 冻结、签名/身份、自动迁移、importer、UI、断电 WAL、跨平台实测仍按 ROADMAP 延后；此前未实现项已诚实列为未实现，不应为“凑最终通过”临时添加半成品。
5. **通过后的交付建议（本轮仍不满足）**：I10 修复并重评通过后，更新 03-result/README/release-evidence 的最终独立验收结论，按发布说明打 tag、附 wheel/sdist 校验和与复跑日志；继续声明仅 Windows 3.12 本地证据、不称世界级/行业第一，不将内部红队说成独立人类审计。

## 11. 未验证项与边界

- 未运行：Linux/macOS、Python 3.11/3.13、远端 GitHub Actions；真实 OS 防火墙/断网；大仓/多语言/超大输出/增量缓存性能；fuzz、真实断电/NFS/跨主机/跨进程压力。
- 未实现/不主张：RED→GREEN 同 oracle、变异探针、oracle 冻结、自动 schema 迁移器、撤回、断电日志、签名/真实身份、上游 importer/UI；这些在 ROADMAP/limitations 已披露，本轮未将其计为缺陷。
- 本地身份/全权重写可伪造 findings/评审/归档历史；I10 的 legacy 重标记即 manifest 写权限内的一致性边界；offline/AST 仅标准库扫描，未做 OS 级断网实跑。
- 首次回退 TEMP 主套件运行与隔离 TEMP 运行覆盖率分别 86.66%/86.70%，提交日志 86.62%（M7）；均 135 passed/≥85%，不影响验收门槛，但精确数字应表述为日志运行值。
- `docs/iterations/03-result.md` 与 release-evidence 中“最终独立复评待填/待 red-team”在本次复评后应回填；本报告不修改这些项目文件（写域仅两文件）。`03-result`/README 仍保留迭代二/首版未通过记录，无历史抹除。
- 本评审为独立智能体复评，不是独立人类审计、第三方认证或外部采用证据；不使用“世界级/行业第一”。

## 12. 机器可读索引

- `research/evaluation/final-scorecard.json`：commit/权重/每维 s/e/u/证据级/原与折后贡献、R/A/U/区间、G1–G5、H1–H5、B5/I5b/I8/I9/M4 状态、I10 与次要项最小复现、独立命令与探针、最终优先项。
- 本报告全部结果为 2026-12-26 独立执行；对象 commit `5304425` / 实现 `3b7d6a7`。
- **最终判定：未通过最终验收（v0.4.0）。** A=74.1±4.5（数值达 70、较首版 +8.3），G1–G4 通过，**G5 未通过**；**I10（重要）** 未关闭。修复 I10 并更正兼容/审计表述后可申请最终重评；之前不得宣布最终通过或“三轮迭代完成”。
