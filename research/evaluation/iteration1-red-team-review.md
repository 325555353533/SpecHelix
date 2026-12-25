# SpecHelix v0.2.0（迭代一）独立复评

日期：2026-12-26｜评审：red-team（独立）｜任务：task-15｜对象：**main commit `6956e4d53edc709c4a756eb63f783edbf6664dcd`**（实现提交 `2185a4b`，合并 `6a2db7b`）

> ## 结论先行
>
> **未通过迭代一验收（首版验收门槛仍未跨过）。** 实现级评分 **A = 67.3 ± 4.5**（R = 69.7，区间 [62.8, 71.8]），较首版 A=65.8 净升约 **+1.5**，数值上高于 A≥60；但硬门槛 **G4 变更不破坏仍未通过**（G1、G2、G3、G5 通过）。因此按 `RUBRIC.md` §5.4 仍判 **未通过**，且距离最终迭代目标（A≥70 或较首版净升≥8、门槛不回退）尚有差距。
>
> **首轮阻断项的修复状态**：B1（全 skip/零测试通过）对**标准合法报告**已关闭；B2（同变更并发丢更新）已关闭；B3（archive 不重跑）已关闭；I1/I3/I4/M1 已关闭；I2 的核心审计项已关闭但仍有未校验的 manifest 元数据字段。**新发现阻断 B4**：不同变更并发 archive 同一能力时，两个 archive 可同时成功并让后写者覆盖前者需求，**规范丢失 FR-001 而 `doctor` 仍报 OK**；`docs/limitations.md` L14 的相关保证不成立。另有 I5（无效/不一致 JUnit 被接受为绿）、I6（若干 manifest 字段篡改仍不检）、I7（evidence 记录计数与报告内容不一致不检）。

## 1. 对象、范围与方法

- **对象**：commit `6956e4d`（`git diff HEAD` 为空）；读取 `docs/iterations/01-brainstorm.md`、`01-result.md`、上一轮 `research/evaluation/baseline-red-team-review.md`、`RUBRIC.md`、更新后的 `README.md`/`docs/limitations.md`/`docs/usage.md`/`docs/architecture.md`/`CHANGELOG.md`、`src/spechelix/*.py`（尤其新增 `reporting.py` 与 `service.py` 的锁/重跑/doctor 改写）、`tests/test_iteration1.py`、`tests/test_reporting.py`、`tests/conftest.py` 及更新后的既有测试。
- **独立性**：不照抄 `01-result.md` 自测；所有下列结果均由 red-team 在本轮实际执行。探针工作区与临时构建位于仓库外 `D:\d盘\rt-tmp15\`，使用自己构造的 change/门禁/报告，未修改 `src/`、`tests/`、`docs/`、`examples/` 或配置。仅写本报告与 `iteration1-scorecard.json`；临时目录评审后清理。
- **环境**：Windows；Python 3.12.10；Git 2.55.0.windows.5；`.venv` 内可编辑 Spechelix 0.2.0；`spechelix` 不在 PATH，使用 `.venv\Scripts\spechelix.exe` / `python -m spechelix`。

## 2. 独立复跑：回归、构建与示例

| # | 检查 | 实际结果 |
|---|---|---|
| 1 | `python -m pytest --cov=spechelix --cov-report=term-missing -q`（仓库根；TEMP/TMP 指向仓库外可写目录） | **exit 0；99 项通过**（收集计数 9+12+8+18+17+6+16+13）；总覆盖率 **85.00%**（门槛 85%，刚好达线）。注：README.md L169/CHANGELOG 写 85.03%，`01-result.md` 与本轮实测为 85.00%（M2）。 |
| 2 | 默认环境（本机 TEMP 不可写、临时目录回退到被父 `.gitignore` 忽略的仓库内）重跑上一轮失败的 3 项：`test_fingerprint_changes_...`、`test_proof_becomes_stale_...`、`test_proof_fails_when_gate_mutates_...` | **exit 0，3 passed**。I4 修复有效（嵌套工作区改用文件系统遍历）；全套 99 项未在默认环境重跑（隔离 TEMP 下已全过）。 |
| 3 | `ruff check src tests` | **exit 0**：`All checks passed!` |
| 4 | `git archive 6956e4d` 到 clean 目录 → `python -m build --outdir <tmp>` | **exit 0**：`spechelix-0.2.0-py3-none-any.whl` 71,892 B（SHA256 前缀 `C5840BF07697CB92…`）、`spechelix-0.2.0.tar.gz` 100,344 B（`6FEFB9B7F3309C59…`）。与 `01-result` 记录的 sdist 100,602 B 不同（具体原因未深究，可能为归档时间元数据/构建环境差异；wheel 大小一致）。 |
| 5 | 新建 clean venv → `pip install --no-deps` wheel → `--version` / `init --agent all --json` / `new smoke-change --track light --json` / `doctor --json` | pip exit 0；version `SpecHelix 0.2.0`；init exit 0（adapters `[claude,codex,cursor,generic]`）；new exit 0；doctor **exit 0 / ok=true / generator_version=0.2.0 / active_changes=1**。 |
| 6 | `examples/ledgerlite`：`python -m unittest discover -s tests -q`；`spechelix doctor --json`；`spechelix status` | unittest **exit 0，13 tests OK**；doctor **ok=true**（generator 0.2.0、0 active、4 archived、errors=[]、warnings=[]）；status 1 capability、0 active、4 archived。LedgerLite 旧归档在新 doctor 下仍通过。 |
| 7 | AST 导入扫描 | 14 个源码模块的绝对导入全部为标准库（新增 `reporting.py` 使用 `xml.etree.ElementTree`；`service.py` 导入 `socket` 仅用于锁的 `gethostname()`）。无第三方运行时依赖。 |

## 3. 首轮发现 → 本轮状态（旧→新）

| 首轮发现 | 本轮独立验证 | 状态 |
|---|---|---|
| **B1 / G2**：全 skip/零测试仍通过 | 独立构造：`spechelix-json` 的 skipped=1、run=0、failed=1、errors=1、计数不一致、额外字段、非法 JSON、缺报告；JUnit skipped 子节点、failure 子节点、0 testcase、非法 XML——全部 `prove.passed=false`、`check.verified=false`、`gate-failed`。全 skip 的合法 `spechelix-json`/JUnit skip 仍 exit 0，但不再通过。`gates schema_version:1` 被 `prove` 以 HelixError exit 2 拒绝，check 报 `invalid-gates`/`acceptance-not-mapped`，archive 被拒。 | **关闭（标准合法报告）**；残余 I5/I7 |
| **B2 / G4**：同变更并发写丢更新 | 40 线程 × 60 任务：**1 成功、59 个 HelixError exit 2 且消息含 locked**；tasks 勾选数=成功数=1；显式重试后 60/60；锁文件最终不存在。20 个独立进程 × 20 任务：**1 成功、19 个 exit 2 locked**；勾选数=1；重试后 20/20。手工遗留锁：prove/task/review 均 exit 2 并含持有者；doctor `ok=true` 且 warnings 含 `Lock file present` 与 holder；人工删锁后正常通过。 | **关闭（同变更）**；**新发现 B4 跨变更 archive 竞态** |
| **B3 / H1**：archive 不重跑门禁 | 状态门禁：首次 prove 通过/verified=true → 在 `.spechelix` 写 rerun.flag（不进入指纹）→ check 仍 verified → archive **ArchiveBlockedError exit 1**，canonical 未创建、active change 保留、锁已释放、最新 evidence `purpose=archive, passed=false, exit_code=1` 且 stdout 含 flag=True；清 flag 后需重新 prove 才 verified；成功 archive 返回 `reverified=true`，manifest `archive_reverification` 含 fingerprint/results(gate passed/exit0/recorded_at/evidence_path)。archive 重跑中写源码文件：因 `fingerprint_changed` 被拒（gate stale/evidence-stale），规范未写。已有规范时修改型变更：重跑失败后 `canonical.read_bytes()` 与归档前**逐字节相同**、锁已释放、doctor ok。 | **关闭** |
| **I1**：手写评审大小写变体绕过自审 | 独立构造标准变更（已 prove），手写 reviewer 为 `" Alice "`、`"alice"`、`"ALICE"` 的当前指纹 review JSON → check 报 `self-review-not-allowed`+`review-required`、verified=false；CLI `record_review` 对三者均 exit 2 拒绝。 | **关闭** |
| **I2**：doctor 只查 artifacts、元数据/规范漂移不检 | 独立 archive 后逐项篡改：title、specs_after、operations、policy_version 均被 doctor 检出；archive 后对规范追加合法 requirement 被检 `Canonical ... drift`；两归档链：第二归档 `specs_before` 改错→`breaks canonical chain`、第一归档 `specs_after` 改错→第二归档链断、第二归档 operations 改错→被检；全恢复后 doctor ok=true。**未校验字段见 I6**。 | **核心关闭；部分残余 I6** |
| **I3**：timeout=1 对 sleep(8) 约 11.2s | `prove(timeout=1)` 简单 `time.sleep(8)`：**elapsed=1.68s**，timed_out=true、exit=null、passed=false、gate failed、锁已释放；门禁再派生一个 Python 子进程 sleep(8)：**elapsed=1.55s**，同样 timed_out/failed。 | **关闭** |
| **I4**：嵌套/被忽略工作区指纹漏源码 | 父目录 `git init` + `.gitignore` 含 `nested/`；嵌套 SpecHelix 工作区 file_count=3，改现有源码 digest 变化，新增未跟踪源码 digest 变化（file_count=4），prove/verified/archive/doctor 正常。对照：Git 顶层仓库中忽略的 `ignored.log` 改动不改 digest，新未跟踪 `new_untracked.py` 会改 digest。上一轮失败的 3 个测试在默认环境也通过。 | **关闭**（嵌套回退会纳入被忽略的普通文件——残余边界见 §10） |
| **M1**：README/limitations 提前写“三轮迭代”与占位 | README v0.2 改为“首版+迭代一/待复评”，不再声称三轮完成；但新增了下列 M2/并发表述问题。 | **基本关闭**；新 M2/B4 文档问题 |

## 4. 新发现与剩余缺陷（按严重度）

### 阻断（Blocking）

**B4｜G4：不同变更并发 archive 同一能力可丢需求，且 doctor 报 OK**

- **代码依据**：`service.archive` L862–864 只获取**本 change** 的锁（`_change_lock` 按 change_id 分文件）；随后 `_archive_locked` L866 起：`project_specs` 读取/合并（L878–903）与 `specs_before` 的读取（L926–938）、规范写回（L994–1001）之间没有项目/能力级锁，也没有“写回前重新比对当前规范哈希”的 CAS。两个不同 change 各持自己的锁，可以同时通过第二次 evaluate、同时进入合并与写回。
- **复现（red-team 独立；仅调度插桩，不改业务逻辑）**：同一空 `auth` 规范上创建两个 light 变更 alpha（ADD FR-001）与 beta（ADD FR-002），全部文件（含各自 gate 脚本）先创建完再分别 prove/review，均 verified=true。在 `spechelix.service.merge_delta` 外包裹 `threading.Barrier(2)` 让两者都到达合并点，并让 beta 在合并返回后延迟 0.8s（模拟被调度挂起；此时 beta 的 `project_specs` 已在 barrier 前读为旧快照）。两线程分别 `SpecHelix.load(root).archive('alpha')` / `archive('beta')`：
  - 结果：**两个 archive 都返回 OK**；规范仅含 `### FR-002 ...`，**FR-001 从规范中消失**；archive 目录同时有 `2026-12-26-alpha` 与 `2026-12-26-beta`。
  - 两个 manifest：alpha `specs_before.auth=None` → `specs_after=37af…`；beta `specs_before.auth=37af…` → `specs_after=7322…`（beta 的 specs_before 是 alpha 写完后读到的，但它合并所用的 project_specs 是 alpha 写入前的空快照）。因此哈希链表面连续，**`doctor()` 返回 ok=true, errors=[]**。
  - 另一个不带延迟、仅 barrier 的变体：两者都进入 merge；Windows 上 alpha 在 `os.replace` 报 `[WinError 5]` → “Archive failed and was rolled back”，beta 成功（最终只含 FR-002，doctor OK）。即 Windows 下靠文件占用异常偶然只让一个成功，POSIX 上原子 rename 会让两者都成功；两种平台都没有正确的并发串行化保证。
- **影响**：跨变更并发归档会**静默丢失已归档需求**并产生“看似自洽”的归档链，doctor 无法发现；`docs/limitations.md` L14“不同变更对同一能力的并发由基线 stale/重叠保护处理”不成立（基线 stale 只对顺序/先写后检有效）。这违反 G4“并发写/冲突不静默覆盖且可恢复”。
- **修复方向**：archive 的 merge→write 段必须有项目/能力级互斥（如 `.spechelix/locks/project.lock` 或按 capability 排序取锁）或提交前 CAS：合并后、写回前重新读取当前规范哈希，与合并输入基准不同则拒绝并重做；`specs_before` 必须捕获**用于 merge 的同一份原始字节**，不能在 merge 之后另读；相应的多变更并发 archive 测试（当前测试只覆盖同变更 set_task 与顺序 stale）。同时修正 limitations L14/README 并发表述。

### 重要（Important）

**I5｜无效/不一致 JUnit 仍可按绿通过（G2 结构校验残余）**

- 代码：`reporting._load_junit_xml` L102–137 对 XML 只做 `ET.parse`，然后 `root.iter()` 找任意位置的 `testcase`；不检查根元素必须是 `testsuite`/`testsuites`，也不校验 `testsuite` 的 `tests`/`failures`/`errors`/`skipped` 汇总属性与 testcase 子节点是否一致。
- 独立复现（均 exit 0、实际 `prove(...).passed=true`、`check.verified=true`、`errors=[]`）：
  - `<testsuites><testsuite tests="1" skipped="1"><testcase name="a"/></testsuite></testsuites>`（声明 skip 但无 `<skipped/>` 子节点）→ 被解析为 `tests_run=1, passed=1, skipped=0`，绿。
  - `<testsuites><testsuite tests="1" failures="1"><testcase name="a"/></testsuite></testsuites>`、`errors="1"` 同型 → 绿。
  - `<report><testcase name="a"/></report>`（根不是 JUnit）→ 绿；`tests="3" failures="2" errors="1"` 但仅一个 testcase 也绿。
- 影响：B1 对“合法标准报告”关闭，但“无效 JUnit”没有完全被拦：不一致/伪造汇总属性的 XML 可掩盖 skip/failure 声明并 verified；与 `01-result.md` L12“检查报告存在/合法/哈希…计数一致”的表述不完全一致。
- 修复：要求根 local-name ∈ {testsuite, testsuites}；若声明了汇总属性，必须与逐 testcase 汇总一致（tests=len(cases)、failures/errors/skipped 对应计数）；不认识的根/结构/负值拒绝；为上述 3 个反例加测试。文档若只以 testcase 子节点为准，也应明说“仅以子节点计票、忽略汇总属性”，并把“无效 JUnit 被拒”精确限定。

**I6｜doctor 仍未校验部分 manifest 元数据（I2 残余）**

- 已验证会检出：title、specs_after、operations、policy_version、canonical 漂移、两归档能力链断、第一归档 specs_after 篡改。**但**独立篡改以下字段后 `doctor().ok` 仍为 true、errors=[]：`archived_at="2000-01-01T00:00:00Z"`、`acceptance_covered=[]`、`evidence_digest="0"*64`、`generator_version="9.9.9"`、`archive_reverification={"performed_at":"fake","fingerprint":"0"*64,"results":[]}`。
- 代码：doctor L1189–1190 只检查 archived_at 是非空字符串；`acceptance_covered`、`evidence_digest`、`archive_reverification`、`generator_version` 在 doctor 中从未读取/重算；`evidence_digest` 可从 artifacts 的 `evidence/` 子集重算，`acceptance_covered` 可从归档 delta/evidence 重算，`archive_reverification` 可与归档中 `purpose=archive` 证据对账。
- 影响：核心规范链/操作/策略/artifacts 的完整性已加强，但审计清单中“覆盖了哪些 AC”“证据摘要”“重跑记录”仍可被任意改写而不被发现；`01-result` L16 的“新增归档变更元数据对账”只覆盖部分字段。应至少让这些可推导字段可校验，或在 limitations 明确列出不保证的字段并缩窄“归档审计”的表述。

**I7｜evidence 的 result/passed 与报告内容不一致时不检（“报告与证据不一致”宣称不成立）**

- 代码：`evaluation._evaluate_gate_evidence` L767–794 验证 `report.sha256` 与报告文件哈希一致，再对 `data.get("result")` 调 `result_is_green`；**不重新解析报告文件**来核对 recorded counts 是否等于报告内容。`_prove_one` 写入 evidence 时已从报告推导 counts，但之后只靠 evidence JSON 与报告哈希。
- 独立复现：门禁写 `tests_skipped=1` 的报告（exit 0）→ prove 正确 passed=false；只把 evidence JSON 的 `passed/result/result_ok/result_error` 改成绿色 counts，**不改报告、不改哈希** → `check.verified=true, errors=[]`；报告文件仍是 `tests_skipped=1`。改证据文件属于本地全权写边界（已在 limitations 声明不可抗恶意公证），但 `docs/limitations.md` 与 `01-result` 宣称可检测“报告与证据不一致/报告篡改”。若 check 直接重解析报告并比对 counts，至少可让“只改 evidence 计数”这种不一致被发现（仍不能防同时改两者）。
- 修复：check 时重新 `validate_report_file` 并将 derived counts 与 `data["result"]` 全字段相等比较，不一致标 `invalid-evidence`；同时记录/复算 `result_ok`；文档精确说明仅检测文件哈希，不认证报告/证据的真实性。

### 次要（Minor）

**M2｜覆盖率数字文档不一致**：README.md L169 与 CHANGELOG 写 **85.03%**，`docs/iterations/01-result.md` L34 与本轮独立实测为 **85.00%**（均称门槛 85%）。请以可复跑记录统一（或解释差异来源：不同运行/平台？）；同时 README L145 的“待填红队复评”在复评后应更新为本次结论（未通过迭代一验收）。

**已关闭/符合预期的补充**：首轮阻断 B1/B2/B3 的原复现均已关闭；I1/I3/I4 关闭；M1 原“三轮迭代已完成”表述已改为进行中/待复评（未发现自封“世界级/行业第一”）。

## 5. 实现级评分（RUBRIC v1.0）

权重：D1 10｜D2 15｜D3 15｜D4 10｜D5 12｜D6 8｜D7 10｜D8 20。证据级：E3=独立复跑(e=1.00,u=.15)、E2=可核验工件(e=.90,u=.35)、E1=自述(.75/.60)、E0=无据(.50/1.00)。

| 维 | 权重% | s | e | u | 证据级 | 原贡献 | 折后贡献 | 依据 |
|---|---:|---:|---:|---:|---|---:|---:|---|
| D1 意图与变更清晰度 | 10 | **4.0** | .90 | .35 | E2 | 8.0 | 7.2 | 迭代文档（brainstorm/result）、ADR、README/usage/limitations 与实际修复对应，变更意图/边界清楚；无外部用户理解测试。 |
| D2 规格↔代码↔测试可追溯性 | 15 | **3.5** | 1.00 | .15 | E3 | 10.5 | 10.5 | 既有 trace 正向链 + 新基线快照/重叠记录/history/archive manifest；独立 trace 探针通过。仍无按 AC/证据反向查询的 CLI，归档后只读文件。 |
| D3 独立验证强度 | 15 | **4.0** | 1.00 | .15 | E3 | 12.0 | 12.0 | 独立复跑：skip/zero/failed/errors/非法 JSON/缺报告/报告文件篡改/归档重跑/失败规范不变/工作区变化/自审变体/超时进程树均如预期；schema1 拒收。扣：无效 JUnit 残余 I5、evidence 计数与报告不一致不检 I7、本地证据可全权重写（已知边界）。 |
| D4 开发者体验与认知负担 | 10 | **3.0** | .90 | .35 | E2 | 6.0 | 5.4 | 统一 CLI、错误 hint、三轨；新 wheel/CLI 实跑；但 schema 2 报告配置、锁/超时等概念增加负担，仍无新用户盲测/命令数耗时数据。 |
| D5 Brownfield 安全与回滚 | 12 | **3.0** | 1.00 | .15 | E3 | 7.2 | 7.2 | 同变更锁/归档重跑/受控回滚/基线快照/rebase 重叠守卫（测试套件）通过；但 **B4 跨变更并发归档丢需求且 doctor 报绿**，G4 未过；崩溃遗留锁需人工、无 WAL/断电恢复。 |
| D6 可扩展性与工具中立 | 8 | **2.5** | .90 | .35 | E2 | 4.0 | 3.6 | 全部标准库（AST 扫描零第三方）；开放格式；仍无上游 importer、无正式扩展 SDK/插件边界；跨执行者/跨 OS 未实测。 |
| D7 可维护性与治理 | 10 | **3.0** | .90 | .35 | E2 | 6.0 | 5.4 | 99 测试/85.00%/ruff/build/wheel 实测；新增 lock/归档溯源/doctor 链；但无 schema 迁移器（gates schema 1→2 手工迁移）、无崩溃恢复日志、测试覆盖率刚过线且数字文档不一致（M2）。 |
| D8 落地证据与演进性 | 20 | **4.0** | 1.00 | .15 | E3 | 16.0 | 16.0 | 99 测试、clean build、fresh venv wheel smoke、LedgerLite 旧归档可读、独立复现 12 类负例、真实修复→验证闭环。扣：仅迭代一，尚无三轮；外部采用/第三方对照无；B4 仍阻断验收。 |
| **合计** | **100** | — | — | — | — | **R=69.7** | **A=67.3** | **U=4.52；A±U = 67.3 ± 4.5；区间 [62.8, 71.8]** |

`R=20Σ(w/100·s)=69.7`；`A=20Σ(w/100·s·e)=67.3`；`U=20Σ(w/100·u)=4.52`。A 较首版 65.8 提升 +1.5，但门槛 G4 仍失败，**不是通过**。

## 6. 硬门槛 G1–G5（实现级复评）

| 门槛 | 判定 | 证据/原因 |
|---|---|---|
| **G1 单一权威源与状态机** | **通过** | `.spechelix/` 单一工作区；状态由工件/证据/评审派生；锁与归档均走该权威；没有第二数据库/双写。并发下的权威一致性缺陷记在 G4/B4。 |
| **G2 独立验证闭环** | **通过（附重要残余）** | 标准合法报告路径已实现并通过：结构报告缺失/非法/不一致、全 skip、零 run、failed/errors、报告文件篡改、schema 1、自审大小写变体、失败/过期证据均被独立复现拦截；`archive` 重跑门禁。残余：无效 JUnit 结构汇总不校验（I5）、evidence 计数与报告不一致不检（I7）；本地全权写可伪造仍是文档声明的威胁模型边界。 |
| **G3 离线核心与零锁定** | **通过** | 运行时依赖为空；AST 导入全为标准库；产物为开放 Markdown/JSON/XML；无模型/API key；本轮未做 OS 防火墙断网（沿用静态与上轮 socket 阻断冒烟证据，不称外部认证）。 |
| **G4 变更不破坏** | **未通过** | 同变更并发锁已关闭 B2（40 线程/20 进程独立复现通过）；归档重跑/回滚通过。**但 B4：不同变更并发 archive 同一能力时无项目/能力级锁或提交前 CAS：两个 archive 可同时成功，后写者基于旧快照覆盖前者规范，FR-001 丢失，manifest 链表面连续且 doctor ok=true**。这正违反“并发写/冲突不静默覆盖且可恢复”。 |
| **G5 诚实与合规** | **通过（需文档更正）** | 无伪造测试/证据、无自封世界级/行业第一；limitations 主动列出结构化报告/本地信任/锁等边界；M1 已改。需更正：`limitations.md` L14 对跨变更并发的保证不成立（B4）；覆盖率 85.03 vs 85.00（M2）；`01-result` 对“无效 JUnit/报告与证据不一致”的表述需精确。 |

**汇总：G1/G2/G3/G5 通过，G4 未通过 → 迭代一未通过验收；A=67.3≥60 不能抵消 G4。**

## 7. H1–H5 判定

| 假设 | 判定 | 证据 |
|---|---|---|
| **H1 独立门拦住失败/伪完成/自审/改后旧证据** | **基本成立（有残余）** | 独立复跑：全 skip/零 run/失败计数/非法报告/报告文件篡改均被拒；失败门/改源码旧证据/运行中变化/自审大小写变体均阻止 verified/archive；archive 重跑当前树；真实 LedgerLite 历史拦截保留。残余 I5（无效 JUnit）、I7（evidence 计数与报告不一致不检）、本地全权重写（已知威胁模型外）。 |
| **H2 指纹无漏绑、不过度误伤、成本可接受** | **部分成立** | 嵌套/被父忽略工作区改用文件系统遍历（独立复现文件数 3→4、digest 变化），Git 顶层仍忽略 ignored 文件/纳入未跟踪；基线/快照纳入指纹；P8 类确定性。未做大型/多语言/二进制/增量缓存基准；嵌套回退会纳入被忽略的普通文件（可能误伤，设计后果需文档化）。 |
| **H3 Brownfield 基线与失败恢复** | **部分成立** | 基线快照/重叠 rebase/归档重跑/失败规范逐字节不变/受控回滚/重试/医生链已复现；但 **B4 跨变更并发归档丢需求且 doctor OK**；崩溃遗留锁需人工；无 WAL/断电恢复；I6 部分元数据不检；未做真实多进程/NFS/断电。 |
| **H4 轻路径可用且独立评审现实可行** | **部分成立** | 三轨测试、LedgerLite 4 变更、真实独立+对抗评审先例；错误 hint 可操作；新 gates schema 2 配置/报告要求增加仪式，无外部新用户盲测/命令数耗时数据。 |
| **H5 首版/迭代一可交付且不过度宣称** | **部分成立** | 99 测试/85.00%、ruff、clean build、wheel smoke、示例 doctor、旧归档兼容均独立复现；M1 已改、无世界级自封；但 B4 说明并发保护表述超前，README/CHANGELOG 覆盖率 85.03 与实测 85.00 不一致，且尚未达验收门槛。 |

## 8. 对宣称/文档的审查

| 宣称/来源 | 核验 | 判定 |
|---|---|---|
| “B1 关闭：exit 0 + 全 skip 或零测试不再通过；无效 JUnit、报告缺失/篡改不通过” — CHANGELOG/01-result | 合法 `spechelix-json`/JUnit skip、failure、zero、坏 XML/JSON 被拒；报告文件改动被检。但无效 JUnit 根/汇总属性不一致被接受（I5），evidence 计数与报告不一致不检（I7） | **标准路径真；边界表述过宽** |
| “B2 关闭：同一变更并发写不再静默丢更新；40 线程测试验证完成后 40/40” — CHANGELOG/README | 独立 40 线程×60、20 进程×20 复现：冲突全部 exit 2/locked、成功=勾选数、重试后全完成、锁释放；doctor 报遗留锁 | **同一变更加固为真**（测试原文 40/40 为其脚本结果） |
| “B3 关闭：archive 持锁重跑全部 gates；失败规范字节不变；重跑结果写 manifest” | 独立状态门禁/工作区变化/已有规范修改型变更均复现；成功 manifest 有 archive_reverification；正常路径锁释放 | **真** |
| “I1 关闭：手写 alice/ALICE 不计入独立评审” — 01-result | 独立手写 ` Alice `/`alice`/`ALICE` 均被拒，CLI exit 2 | **真** |
| “I2 关闭：doctor 从只查 artifacts 升级为归档审计（元数据、operations、policy、能力链、规范漂移、来源）” | title/specs_after/operations/policy/canonical/链均独立检出；archived_at/acceptance_covered/evidence_digest/generator_version/archive_reverification 未检（I6） | **主干真；范围需精确** |
| “I3 关闭：timeout=1 对 sleep(8) 约 11s 的问题已修” | 独立 sleep(8) 1.68s、子进程树 1.55s 返回 timed_out/failed；进程树终止 | **真** |
| “I4 关闭：嵌套/被父 .gitignore 忽略工作区退回文件系统遍历” | 独立嵌套工作区 file_count 3→4、digest 变化、prove/archive/doctor 正常；top-level git 忽略 vs 未跟踪对照正常；上轮 3 个失败测试默认环境通过 | **真（嵌套回退纳入忽略普通文件为设计代价）** |
| “不同变更对同一能力的并发由基线 stale/重叠保护处理” — docs/limitations.md L14 | B4：同一空能力上两变更并发 archive：均成功、规范只剩 FR-002、doctor OK；顺序 stale 有效但并发不成立 | **不成立（阻断 B4）** |
| “99 项 pytest 通过；覆盖率 85.03%” — README L169/CHANGELOG | 独立 99 项通过、**85.00%**；`01-result` 也写 85.00% | **测试数真；覆盖率数字自相矛盾（M2）** |
| “首版评审未通过，迭代一修复后待复评；不是行业第一/世界级” — README L13/limitations | 与首版报告/ADR/交付一致，无自封第一；M1 的“三轮已完成”已移除 | **诚实（保留“待复评”状态；本轮结论为未通过）** |
| “结构化报告边界：只证明命令执行并报告绿色；不证明断言强/oracle 正确” — limitations/01-result | 与实现一致；I5/I7 是报告校验/对账的额外边界 | **诚实；需补充 I5/I7 精确边界** |

## 9. 迭代二最优先修复项（≤5）

1. **关闭 B4：归档合并的项目/能力级串行化与提交前 CAS**。给 archive 的“读规范→merge→写回”加项目/能力级互斥，或写回前重新校验当前规范哈希（与合并基准相同才写）；`specs_before` 从 merge 所用的同一字节快照计算；补“两变更同时 archive 同一能力”的 barrier 测试（结果必须两者都在规范中，或一个明确失败不写入；doctor 不得对丢需求报 OK）；同步修正 limitations L14。**这是本轮唯一剩余阻断门槛。**
2. **严格 JUnit 结构校验（I5）**：根必须是 `testsuite`/`testsuites`；汇总属性（若存在）必须与 testcase 逐项计数一致；否则 `prove`/`check` 判无效；补 foreign root、declared skipped/failures/errors without children、tests 属性不匹配等负例。
3. **报告/证据/归档元数据一致性（I6/I7）**：`check` 重新解析报告并逐项比较 recorded `result` 与报告推导 counts（不一致→invalid-evidence）；`doctor` 重算/校验 `evidence_digest`、`acceptance_covered`、`archive_reverification`（与 purpose=archive 证据对账），对 `archived_at`/`generator_version` 要么校验要么明确不受保护。
4. **文档与数字校准**：统一覆盖率为可复跑数字（当前实测 85.00%）；把“报告与证据不一致可检”“不同变更同能力并发由 stale 保护”等表述改为实际能力/边界；README “待填红队复评”更新为本轮结论；I5/I7 写入 limitations。
5. **迭代二功能候选（按价值排序，非本轮阻断）**：结构化 review findings 闭环 + deep 独立/对抗评审必须不同评审人（当前同一人可分别记两模式）；RED→GREEN 同 oracle/变异探针；锁崩溃/遗留自动恢复（当前仅 doctor 提示人工删锁）；schema 迁移器（v0.1→v0.2 手工）；风险 floor/降档锁；上游 importer/D6。请按迭代二预算择一做大，避免只加命令数。

## 10. 未验证项、残余边界与说明

- 未运行：Linux/macOS、Python 3.11/3.13、远端 GitHub Actions；OS 防火墙/真实断网（本轮只做 AST 标准库扫描，未重做 socket 级整链）；真实 monorepo 性能、超大输出、fuzz、断电/NFS/多主机锁。P10 类并发为真实线程/独立进程；B4 的确定性复现使用 barrier/调度延迟只扩大时序窗口，未改业务逻辑。
- 锁：崩溃遗留锁只由 doctor 警告、人工删除；不自动夺锁；锁非跨主机租约；测试覆盖正常/异常释放、并发冲突、手工遗留；未做真实 kill 进程测试。
- 结构化报告：只证明报告写出的计数；测试断言强弱/oracle 正确/先红后绿仍不能证明；`spechelix-json` 的“把多测试套件包成 1 个 check”是文档提醒的规则，不可机器禁止；JUnit 无效结构残余见 I5。
- 归档/doctor：能检出一致性不一致/链断/规范漂移，但可被全权重写重算；不能发现“从初始就自洽伪造”的完整历史；I6 字段仍可篡改。
- 本轮未独立重做 rebase 重叠守卫的所有分支（由通过的 99 项测试与代码审阅佐证）；未独立验证 deep 双评审由不同人；未验证上游 importer（不存在）；未进行外部采用/第三方安全审计；无三轮迭代（尚未发生）。
- `docs/iterations/` 的历史文件已在该 commit 内；本轮未把其他并发新增文件纳入。

## 11. 机器可读索引

- `research/evaluation/iteration1-scorecard.json`：每维 s/e/u、权重、贡献、R/A/U、G1–G5、H1–H5、旧发现状态、缺陷/复现、命令与独立探针摘要。
- 本报告所有命令与探针均在 2026-12-26 独立执行；旧→新状态见 §3，新缺陷见 §4，评分见 §5。
- **最终判定：未通过迭代一验收**（G4 未通过；B4 阻断；A=67.3±4.5 达到数值线但不足以抵消门槛失败）。
