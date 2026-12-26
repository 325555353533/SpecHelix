# SpecHelix v0.3.0（迭代二）独立复评

日期：2026-12-26｜评审：red-team（独立）｜任务：task-16｜对象：**main commit `784f6863b36762aee64e8c47685eea998284ca39`**（迭代二合并，实现提交 `d5fda96`，v0.3.0）

> ## 结论先行
>
> **未通过迭代二验收。** 实现级评分 **A = 71.2 ± 4.5**（R = 73.6，区间 [66.7, 75.7]），数值上已达 A≥70、较首版 +5.4；但硬门槛 **G5 未通过**（其余 G1–G4 通过）。**G5 的否决来自可核验的事实错误与兼容回归**：v0.2.0 真实创建的归档在 v0.3.0 `doctor` 下报错（违反迭代二预注册 F4“v0.2 归档/评审记录兼容”与“历史归档仍可读并由 doctor 校验”）；CHANGELOG 宣称“拒绝隐藏 testcase”但把失败 testcase 藏进合法允许的 `<properties>` / `<system-out>` / `<testcase>` 容器仍被当绿。B5 是**阻断级兼容回归**；I5b、I8 是重要残余；I9/M4 次要。
>
> **已关闭/保持关闭**：B4（跨变更 archive 全局锁 + 同一快照 + CAS，独立并发复现通过且输家可 rebase/re-prove/archive）；I6 单项字段 tamper 全部检出；I7 只改 evidence 变 invalid-evidence；M2 数字校准（README 123 测试/85.48%，旧 85.00% 记录正确）；B1/B2/B3/I1/I2/I3/I4/M1 无回退。新机制 findings 生命周期/owner/深双评审人分离主路径通过；light 地板对 AC/REMOVE/sensitive 有效，但存在规范陈述语义反转的残余（I8）。

## 1. 对象、范围与方法

- **对象**：commit `784f686`（v0.3.0）；读取 `docs/iterations/02-brainstorm.md`、`02-result.md`、上一轮红队 `iteration1-red-team-review.md` 与 `iteration1-scorecard.json`、`RUBRIC.md`、更新后的 README/CHANGELOG/usage/architecture/limitations、`src/spechelix/findings.py`、`policy.py`、`reporting.py`、`evaluation.py`、`service.py`（archive 全局锁、快照/CAS、doctor、record_review、retrack）、`workspace.py`、`cli.py` 及新增/改写测试。
- **独立性**：不采信 `02-result.md` 的“待复评”；所有结论来自 red-team 本轮实际复跑与自写探针。探针与临时构建位于仓库外 `D:\d盘\rt-tmp16\`（独立临时目录；不修改 main 的源码/测试/文档/配置）。另以 `git archive 6956e4d` 导出 v0.2.0 源码在临时目录创建**真实 v0.2 归档**，再用 v0.3.0 代码验 doctor。
- **提交状态说明**：评审进行中 main `HEAD` 由 lead 的文档提交 `44b0020` 前移；`git diff 784f686..44b0020` 仅文档与 iteration1 红队文件，无源码差异。本报告的对象与全部代码结论均针对 `784f686`/`d5fda96`。
- **环境**：Windows；Python 3.12.10；Git 2.55.0.windows.5；`.venv` 可编辑 v0.3.0。TEMP/TMP 隔离在仓库外临时目录。

## 2. 独立复跑：回归、构建、wheel 与示例

| # | 检查 | 实测结果 |
|---|---|---|
| 1 | `pytest --cov=spechelix --cov-report=term-missing -q`（TEMP/TMP 指向仓库外） | **exit 0；123 项通过**（收集计数：artifacts 9、cli 12、cli_inprocess 8、findings_unit 6、integrity_iter2 7、iteration1 18、iteration2 9、proof_and_archive 17、reporting 8、service 16、specs 13）；**Total coverage 85.48%**（门槛 85%）。 |
| 2 | 默认 TEMP（本机不可写，回退到被父 `.gitignore` 忽略的仓库内）重跑上一轮 I4 失败的 3 项 | **exit 0，3 passed**；I4 修复无回退。 |
| 3 | `ruff check src tests` | **exit 0**，`All checks passed!` |
| 4 | 从 clean `git archive 784f686` 执行 `python -m build --outdir <tmp>` | **exit 0**：`spechelix-0.3.0-py3-none-any.whl` **85,279 B**，`spechelix-0.3.0.tar.gz` **124,306 B**。（与 02-result 记录的 85,217/124,676 B 略有差异；未对比哈希，构建环境/归档元数据可能造成，不作为缺陷。） |
| 5 | 新 venv 仅 `pip install --no-deps` 该 wheel → `--version` / `init --agent all --json` / `new smoke-change --track light --json` / `doctor --json` | pip 0、version **SpecHelix 0.3.0**、init 0（adapters claude,codex,cursor,generic）、new 0、doctor **0 / ok=true / generator_version 0.3.0 / active 1**。全部 exit 0。 |
| 6 | `examples/ledgerlite`：`python -m unittest discover -s tests -q`；`doctor --json`；`status` | unittest **exit 0，13 tests OK**（stderr 仅 unittest 正常输出，非失败）；doctor **exit 0 / ok=true / generator_version 0.3.0 / 0 active / 4 archived / errors=[] / warnings=[]**；status 1 capability、0 active、4 archived。旧 v0.1 LedgerLite 归档兼容通过。 |
| 7 | AST 绝对导入扫描（14 个模块） | 全部为标准库（含 `xml.etree.ElementTree`、`socket` 仅 `gethostname`）；无第三方运行时依赖。 |
| 8 | 真实 v0.2 兼容对照 | **v0.2 active 标准变更 + 旧无 findings 字段评审** → v0.3 `check` verified=true、errors=[]、doctor ok=true。**v0.2 已归档变更 → v0.3 `doctor` ok=false（B5，见 §4）**。 |

## 3. 首轮旧关闭项/迭代一关闭项：无回退复测

| 项 | 本轮独立复测 | 状态 |
|---|---|---|
| **B1 / G2** 标准合法报告 skip/zero/failed/errors；schema 1；报告篡改 | skip 报告 prove passed=false/verified=false；zero 报告 false/false；schema 1 被拒（旧测试套件覆盖）；绿色报告仅加一个空白 → verified=false、`invalid-evidence`。 | **无回退** |
| **B2 / G4** 同变更锁 | 20 线程×20 任务 `set_task`：**1 成功、19 个 HelixError exit 2 且 locked**，tasks 勾选数=1，锁文件最终不存在。 | **无回退** |
| **B3 / H1** archive 当前树重跑 | 状态门禁首次通过后置 rerun.flag → archive **ArchiveBlockedError exit 1**，gate-failed，规范未创建、锁清理（locks=[]）。 | **无回退** |
| **I1** 手写自审变体 | 手写 `" alice "`/`alice`/`ALICE` 评审（当前指纹）→ verified=false，codes=`review-required`+`self-review-not-allowed`。 | **无回退** |
| **I2** doctor 归档审计 | 原核心字段（title/specs_after/operations/policy_version/规范漂移/链）在新增全字段审计下仍检出；旧 v0.1 LedgerLite doctor OK。 | **无回退**（v0.2 归档兼容另见 B5） |
| **I3** timeout 进程树 | 门禁派生子进程 `sleep(3)`，timeout=1：**elapsed=1.48s**、passed=false、timed_out=true、exit=null、gate failed、锁释放。 | **无回退** |
| **I4** 嵌套/被忽略工作区 | 默认环境 3 个旧失败测试 exit 0；全套 123 测试含嵌套工作区测试通过。 | **无回退** |
| **M1** 文档诚实性（原三轮/占位） | v0.3 文档不把三轮写成已完成；但新增 v0.2 兼容/隐藏 testcase 等不实表述（B5/I5b，G5）。 | **原则无回退；新表述需更正** |

## 4. 迭代二目标项逐项复测（B4/I5/I6/I7/M2）

### B4｜**已关闭**：跨变更 archive 不再丢需求，doctor 最终 OK

- 独立构造同一空 `auth` 上的 alpha（ADD FR-001）与 beta（ADD FR-002）两个 light 变更（各自独立慢门禁 `time.sleep(0.5)`，两个 gate 脚本在 prove 前都存在）；两者分别 prove/verified=true。用 `threading.Barrier(2)` 使两个线程同时调用 `archive`。
- 结果：**alpha OK → `.spechelix/archive/2026-12-26-alpha`；beta `HelixError` exit 2**，消息 `Another archive is already in progress for this workspace… Holder: change=alpha… Wait for it to finish, then run 'spechelix check <change>' again…`。规范只含 FR-001；archive 目录只有 alpha；最终 locks=[]。
- 输家恢复：beta `check` → `baseline-stale`；`rebase(beta, reason="accept winner baseline, ADDED only")` → 无 overlap 问题，phase=implemented、codes=`evidence-stale`；`prove` passed=true；`check` verified=true；`archive` 成功。**最终规范同时含 FR-001 与 FR-002；两个 archive 目录；doctor ok=true、errors=[]、locks=[]**。
- **CAS**：以 `merge_delta` 钩子在快照后向规范写 `OUTSIDE EDIT` → archive `HelixError` exit 1：`canonical spec 'auth' changed after the merge snapshot was read (CAS mismatch). No files were written…`；外部编辑未被覆盖、无归档目录、锁已释放。**只读一次快照、specs_before 与 merge 同一字节**（`service.py` L1098–1118、L1151–1161、L1214–1225；`archive()` L1081 先变更锁后项目 archive 锁）。
- **遗留 archive.lock**：手工写合法 `.spechelix/locks/archive.lock` → archive exit 2，错误含 holder、scope、change；doctor ok=true 但 warnings 含 `Lock file present: .spechelix/locks/archive.lock (operation=archive, pid=999999…)`；人工删除后 archive 成功、无锁残留。
- 结论：**B4 关闭；G4 原并发/回滚缺陷关闭**。CAS→replace 极小外部窗口与崩溃遗留锁仍在 limitations 披露。

### I5｜**核心关闭，但重要残余 I5b：允许的元数据容器内隐藏 testcase 仍被当绿**

- 通过/符合预期：
  - 合法单 suite、多 suite、命名空间、`properties/property`、suite 级 `system-out/system-err` 及 testcase 内 `system-out`：独立 `validate_report_file` 计数正确、green；**真实 pytest `--junitxml` 产物**（2 passing）被解析为 2 run/2 passed/green。
  - 错误根 `<report>`、缺少 `tests`/`failures`/`errors` 必需属性、`skipped=1`/`failures=1`/`errors=1` 汇总与子节点不符、`tests=3` 实际 1、嵌套 suite、未知 suite 子元素 `<foo>`、空 testsuites、`testcase` 同时含 error+failure 等：全部 `counts=None` 或非绿，错误信息明确。完整 prove 的合法多 suite JUnit → passed=true、verified=true。
- **I5b（重要，未关闭）**：以下“隐藏失败 testcase”均被解析为 **1 passed、0 failed、green**，完整 prove 也 passed=true/verified=true：
  - `<testsuite tests="1" failures="0" errors="0"><properties><testcase name="hidden_fail"><failure/></testcase></properties><testcase name="a"/></testsuite>`
  - 同型把 `<testcase><failure/></testcase>` 放进 `<system-out>…</system-out>`：green。
  - `<testsuite tests="1" failures="0" errors="0"><testcase name="a"><testcase name="hidden_fail"><failure/></testcase></testcase></testsuite>`：green。
  - `<testsuites tests="5" failures="4" errors="3"><testsuite tests="1" failures="0" errors="0"><testcase name="a"/></testsuite></testsuites>`：testsuites 汇总不一致也 green（suite 汇总一致）。
  - 原因：`reporting._load_junit_xml` 只统计 suite 的**直接 testcase**，对允许容器 `properties`、`system-out`、`system-err` 及 testcase 的孩子不限制（没有校验 properties 只能是 property、system-out/err 不得含元素、testcase 内不得再嵌 testcase）。这直接与 `CHANGELOG.md` L10“拒绝…隐藏 testcase…只允许 properties/system-out/system-err 等元数据子元素”不符。
- **影响**：合法严格汇总被正确验证，但“隐藏 testcase 被拒”的声称不成立；无效 JUnit 仍可掩盖 failure 并 verified。修复：验证 `properties` 直接子元素只能 `<property>`（可加属性校验）；`system-out/system-err` 不得含元素子节点；`testcase` 仅允许 `failure/error/skipped/system-out/system-err`（不允许嵌套 testcase/未知元素）；若 testsuites 声明汇总属性亦应比对；为上述 4 个反例加测试。

### I6｜**单字段闭合；v0.2 归档兼容回归 B5；M4 成对时间戳**

- 独立 archive 后逐项改 manifest，`doctor` 均 ok=false（恢复原文后 ok=true）：
  - `archived_at`=2000-01-01… → errors：`archived_at … does not match its local archive date`、`performed_at does not match archived_at`；
  - `acceptance_covered=[]` → 不匹配归档 delta 活跃 AC 与重验门禁映射（两条 error）；
  - `evidence_digest='0'*64` → `does not match its archived evidence artifacts`；
  - 缺 `archive_reverification` / 未知字段 `generator_version` / `unexpected` → `invalid field set (missing/unexpected=…)`；
  - `policy_version=1` → 不匹配证据 policy 2 + reverify 要求；
  - `reverify.performed_at` 改、`fingerprint` 清零、`results=[]`、`result.passed=false`、`exit_code=1`、`recorded_at` 改、`evidence_path` 不存在/改指 prove 证据、`gate=other` → 均有对应 doctor error。
- 新归档 manifest 字段集为 `acceptance_covered, archive_reverification, archived_at, artifacts, author, change_id, created_at, evidence_digest, operations, policy_version, schema_version, specs_after, specs_before, title, track`（无 generator_version）。旧 LedgerLite v0.1 归档 doctor OK（0 active/4 archived）。
- **B5（阻断回归）**：真实 v0.2.0（从 6956e4d 导出源码）创建的 archive 在 v0.3.0 doctor **ok=false, archived=1**：
  - v0.2 manifest 含 `generator_version: "0.2.0"`、`policy_version: 2`，`archive_reverification.results[0].evidence_path` 为 `.spechelix/changes/v02-change/evidence/gates/tests/…json`（变更根相对，而非归档内相对）。
  - v0.3 报 `manifest has invalid field set (unexpected=generator_version)` + `Canonical capability 'auth' has no archive provenance…`；只删 generator_version 后仍报 `archive_reverification.results[0] evidence_path is missing from archived artifacts`；再把 evidence_path 改成归档内相对 `evidence/gates/tests/…` 后 `doctor ok=true, errors=[]`。
  - `docs/iterations/02-brainstorm.md` L62 的 **F4 明确写“v0.2 归档/评审记录兼容”**；README L186 写“历史归档仍可读并由 doctor 校验”。实际只兼容 v0.1 旧归档与 v0.2 评审/活跃变更，**v0.2 归档不兼容且未披露**。修复：doctor 对 policy 2 的 v0.2 旧 manifest 兼容（允许并校验/标明 generator_version 的 legacy 语义；旧 `.spechelix/changes/<id>/…` evidence_path 归一化为归档内相对，再按 artifacts/证据核对），加入真实 v0.2 归档 fixture 回归测试；若决定不兼容则必须撤回 F4 并文档明示迁移，但用户升级会 doctor 失败，仍应修复。
- **M4（次要，残余）**：单独改 archived_at/performed_at 会被检；但**同时**把 `archived_at` 与 `archive_reverification.performed_at` 改到另一个同一本地日期的 UTC 时间（如 2026-12-25T17:00:00Z，目录日期仍为 2026-12-26）→ doctor ok=true、errors=[]（未与证据 recorded_at 或文件时间锚定）。这属于已披露“全权重写可重算整段历史”的边界，但“全字段篡改检测”的表述应说明：成对一致改写时间戳不检；若要更强可锚定 evidence recorded_at/目录日期+有序链，或文档列明。

### I7｜**已关闭**：只改 evidence 的 passed/result 不再通过

- 跳过报告（tests_skipped=1，exit0）→ prove passed=false、check verified=false。仅编辑 evidence 的 `passed/result/result_ok/result_error` 为绿色 counts（报告文件与哈希不动）→ check **verified=false、codes=[invalid-evidence]、gate=invalid、detail=`recorded result counts do not match the parsed structured report`**。
- 通过报告后仅改 evidence 的 counts/passed（报告仍为通过）→ 同样 `invalid-evidence`、gate invalid。check 在报告 hash 匹配后重新 `validate_report_file` 并逐字段比对 recorded result（evaluation `_evaluate_gate_evidence` 新逻辑）。文档所述“报告与证据不一致”至少对只改 evidence 生效；同时改证据+报告仍是已披露全权重写边界。

### M2｜**已关闭**

- 独立实测 **123 tests、85.48%**（TEMP 隔离），README L174 与 CHANGELOG/02-result 一致；旧 85.00%/99 项历史记录保留且 01-result 更新为红队迭代一未通过结论；`85.03` 不再作为当前数字。README “待填红队复评”在复评后应更新（见 §11）。

## 5. 新机制攻击结果

### 5.1 findings 闭环——主路径与绕过测试均符合设计（无阻断）

| 场景 | 实测 |
|---|---|
| Bob `changes-requested` 提 `F1:blocker` | check codes=`open-findings`,`review-changes-requested`,`review-not-passed`；verified=false；archive blocked exit1 |
| Carol 独立 fresh pass（不 resolve） | 仍 `open-findings`+`review-changes-requested`，verified=false；archive exit1 |
| Bob 同指纹 `--resolve F1`（pass） | HelixError：`finding F1 cannot be resolved on the same fingerprint where it was raised…` |
| Carol 尝试 resolve Bob 的 F1 | HelixError：`can only be resolved by its original reviewer (Bob), not Carol` |
| 修改源码 → `prove` 新指纹 → Bob fresh pass + resolve F1 | check verified=true、codes=[]、warnings=[]；trace finding `('F1','blocker','resolved','Bob','Bob')`；archive OK、doctor OK |
| pass 新提 blocker/major | HelixError：`A pass review cannot introduce blocker/major findings…` |
| pass 新提 minor；未关 minor | verified=true、warnings=`open-minor-findings`；普通 archive 成功（warning 非阻断） |
| 未知 resolve F9 / 重复 finding id（跨评审人） | 均 HelixError；错误信息明确 |
| 手写 pass + blocker F1 | check verified=false、codes=`open-findings`（不会因 pass 而被忽略） |
| 手写同指纹 resolve / 手写不同指纹由 Carol resolve | verified=false、codes 含 `invalid-finding`+`open-findings` |
| 旧无 findings/resolves 字段记录 | v0.2 活跃标准变更 + 旧评审 → v0.3 check verified=true、doctor ok=true（兼容） |

说明：reviewer 是本地归因字符串，换名/伪造同名仍可绕过 owner，docs/limitations 已明确；同一人换名亦可满足 deep 分离。未将其重复记为新的阻断，但应保留残余披露。

### 5.2 Deep 两模式不同评审人——符合设计

- deep 变更 prove 通过；`Bob` independent pass + `"  BOB  "` adversarial pass → verified=false、codes=`dual-mode-reviewer-separation`；archive blocked exit1。
- 再加 `Carol` independent pass（independent={bob,carol}、adversarial={bob}，存在 Carol↔Bob 不同）→ verified=true、archive OK、doctor OK。大小写/空白归一化与“存在一对不同即可”均按文档工作。

### 5.3 Light 契约地板 / 轨道 / retrack——主路径符合，但有 I8/I9

- 在已有规范 FR-001（MUST reject expired sessions；AC-001.1 Then 401）上新建 light：
  - `REMOVED FR-001` → `track-too-low`（`Light track cannot REMOVE existing requirement(s)…`），archive blocked exit1；
  - MODIFIED 把 AC-001.1 Then 改成 403 → `track-too-low`（`…cannot add, remove, or change acceptance criteria…`）；
  - MODIFIED 只改陈述（MUST reject → MUST reject and MUST record）且 AC 逐字不变 → verified=true，archive OK，规范写入新陈述；
  - Light ADDED FR-002（normative MUST）→ verified=true；
  - config `sensitive_capabilities=["auth"]` 后 light ADDED FR-003 → `track-too-low`（`…declared sensitive…`），prove 通过但 verified=false。
- **I8（重要，残余）**：light MODIFIED 把陈述从 **`The system MUST reject expired sessions.`** 改为 **`The system MUST accept all expired sessions.`**，AC 保持逐字不变（Then 401 is returned）→ `prove` passed=true、`check` **verified=true、errors=[]**、`archive` 成功、`doctor` ok=true；规范最终写入 `The system MUST accept all expired sessions.`。这是规范语义反转，不是“措辞”；因 light 无独立评审，语义契约可在不被 review 的情况下被改反。F2 的预注册文字确实说“仅改陈述且 AC 不变可 light”，所以实现忠于该条，但目标的“light 契约地板/AC 不变=只改措辞”不成立：`Requirement.statement` 是规范正文，`evaluation.py` L346–379 对 MODIFIED 只比较 `acceptance` 对象是否相等，不检查 MUST/SHOULD/MAY、否定词或语义；`README` L40/L123/L185、`02-result` L60 将其称为“措辞/非验收契约”。修复建议：对 light 的任何 MODIFIED，若 normative 词或 statement 文本变化，要求 retrack standard/deep（至少禁止 MUST↔MUST NOT/否定/ SHOULD/MAY 等规范语义变化）；若坚持允许，应明确它是**规范语义变更而非措辞**并写入 limitations，不可作为“契约地板已保护”。
- **I9（次要，审计）**：手工把 `history` 写成 `[{"event":"created","track":"light"},{"event":"retracked","from":"light","to":"standard"}]` 且 track=standard → `policy.validate_track_history` 返回 `('standard', [])`；check 只报 evidence-stale/missing-design/missing-proposal-section/review-required，**无 `track-history-*` error**。合法 `retrack_change` 写 reason/at，但验证器不要求 `retracked` 事件的 `at`/`reason`/author；手写合法升档不需要审计理由。建议验证 retracked 字段（at 为合法时间、reason 非空≤500、author=变更作者或受审计），并补手写缺字段测试；纯手写重造 created 历史仍是已披露全权重写边界。
- 其余轨道测试：手改 manifest track（light→standard/deep）均 `track-history-mismatch` 并阻断；`retrack light→light`、`standard→light`、`deep→standard` 均 HelixError“only be raised”；`light→standard→deep` 成功且旧证据/评审 stale（evidence-stale/review-required），仍缺文档；`track`/历史进入指纹，旧证据失效。主路径符合。

### 5.4 归档全局锁 / CAS / 其他边缘

- **B4 全局锁**：见 §4，线程同时 archive 只一方成功，另一方明确 exit2 locked；输家 baseline-stale 后恢复成功；doctor 最终 OK。
- **遗留 archive.lock**：报 holder、doctor 警告、人工删后恢复；同变更锁冲突 exit2 同前。锁不是跨主机/崩溃租约，已披露。
- **CAS**：merge 后外部写规范 → exit1 CAS mismatch、未写任何规范/归档、锁释放；见 §4。
- **fresh clone 无空目录**：init 后删除空的 `specs/`、`changes/`、`archive/`，doctor **ok=true、errors=[]**；随后 `new_change` 成功重建；doctor ok=true（仅 expected draft warning）。修复有效。
- **CLI/JSON 契约**：`review --help` 含 `--finding/--resolve`；`retrack --help` 含 `--track/--reason`；`check --json` 的每个 change 有 `findings`（开放 F1 的完整字段、blocking、raised_by/mode/fingerprint 等），`trace --json` 输出 findings；`check` 对 open finding exit1。`check`/`status` 发现项输出正常。`--finding ID:SEVERITY:SUMMARY` 用 `split(":",2)` 可含摘要冒号，合法。
- **v0.2 归档兼容**：失败（B5，见 §4），是本轮最重要的新回归。v0.2 **活跃**变更/旧评审兼容通过（§2 行 8）。
- **旧 v0.1 归档**：LedgerLite 4 个归档 doctor OK；未发现回退。

## 6. 新发现与剩余缺陷（等级）

### 阻断（Blocking）

**B5｜v0.2.0 真实归档在 v0.3.0 `doctor` 失败（兼容回归；违反预注册 F4）**

- **最小复现**：`git archive 6956e4d` 导出 v0.2 源码到临时目录（PYTHONPATH 指向其 src）；创建 light 变更、绿色 spechelix-json gate、prove、archive（v0.2 成功，manifest 含 `generator_version:"0.2.0"`、`archive_reverification.results[0].evidence_path=".spechelix/changes/v02-change/evidence/gates/tests/…json"`）。切换 v0.3 源码执行 `SpecHelix.load(root).doctor()`：
  - `ok=false, archived_changes=1`；
  - `Archive '2026-12-26-v02-change' manifest has invalid field set (unexpected=generator_version).`
  - `Canonical capability 'auth' has no archive provenance; canonical specs may only change through archive.`
  - 仅删除 generator_version → `archive_reverification.results[0] evidence_path is missing from archived artifacts.`；再把路径归一化为归档内 `evidence/gates/tests/…` → `ok=true, errors=[]`。
- **依据**：`docs/iterations/02-brainstorm.md` L62 F4 要求“**v0.2 归档/评审记录兼容**”；README L186“历史归档仍可读并由 `doctor` 校验”；02-result/limitations 只声明旧 v0.1 兼容，未披露 v0.2 归档会失败。v0.2 有 99 测试/真实发布历史，其归档是有效旧状态，升级后 doctor 报错使合规审计不可用。
- **影响/定级**：阻断（向后兼容回归，迭代二验收 F4 未满足；不丢文件但等于升级后无法通过既有归档审计）；并触发 G5（对外兼容宣称与实测不符）。修复：doctor 兼容 policy 2 的 v0.2 manifest：允许/明确 legacy `generator_version`（无需验证则标 legacy）并归一化根相对 evidence_path，再做既有 artifacts/证据核对；加真实 v0.2 归档 fixture 回归测试；文档明确兼容矩阵与修复说明。

### 重要（Important）

**I5b｜允许容器内的隐藏 testcase 仍被当绿（I5 残余）**——见 §4 的 4 个 XML 反例；`reporting._load_junit_xml` 对 `properties/system-out/system-err` 与 testcase 的孩子不验证元素结构，只数 direct testcase。完整 prove 对 `properties` 内隐藏 failure 的 XML 返回 passed=true/verified=true。与 CHANGELOG“拒绝隐藏 testcase”宣称不符。修复：严格验证这些容器的子元素、禁止任何嵌套 testcase；testsuites 汇总若声明也校验；补回归测试。等级：重要（G2 标准合法报告主路径仍成立）。

**I8｜light 可语义反转规范陈述而 AC 不变，verified/archive/doctor 均通过**——见 §5.3。`The system MUST reject expired sessions.` → `The system MUST accept all expired sessions.`，AC 逐字不变；无独立评审，规范被改反。当前实现忠于 F2“仅改陈述可 light”的预注册文字，但违背“AC 不变=仅措辞/契约地板”的安全目标，且 README 仍称“措辞修改”。等级：重要（新机制设计缺口；不必在本轮作为硬阻断，但迭代三必须收口）。修复：light MODIFIED 对声明性规范语句的变化也要求 retrack/standard（至少检测 normative keyword / statement 文本变化），或明确降级为已披露重大残余并提示必须人工评审；补正反例测试。

### 次要（Minor）

**I9｜手写合法升档 history 缺 `at`/`reason` 也通过历史校验**——见 §5.3；`policy.validate_track_history` 只校验事件序列与 from/to，不验证审计字段；手工构造无 reason 的 light→standard 记录不产生 `track-history-*`，只触发新政策所需文档/证据错误（真实 retrack 则写 reason/at）。建议补字段与测试；纯重造 created 历史属于已披露全权重写边界。

**M4｜成对改 archived_at 与 archive_reverification.performed_at 到同一本地日期另一时间，doctor 仍 OK**——单字段 tamper 全检；成对一致改写不检（未与 evidence.recorded_at/目录 mtime 锚定）。在 limitations 的“全权重写可重算整段历史”边界内，但“全字段”表述应收窄或锚定更多证据时间。

**M5｜G5 文档表述需修正**——README L186 的“历史归档仍可读并由 doctor 校验”（对 v0.2 归档不成立）、CHANGELOG L10 的“拒绝隐藏 testcase”（I5b 反例）、README/02-result 把 statement 变更称“措辞”（I8 语义反转）。修代码后同步改文档；若本轮不修，则必须明确这些是未支持/未保护边界。

## 7. 实现级评分（RUBRIC v1.0）

权重：D1 10｜D2 15｜D3 15｜D4 10｜D5 12｜D6 8｜D7 10｜D8 20。E3(e=1.00,u=.15)、E2(.90,.35)、E1(.75,.60)、E0(.50,1.00)。

| 维 | 权重% | s | e | u | 证据级 | 原贡献 | 折后贡献 | 依据 |
|---|---:|---:|---:|---:|---|---:|---:|---|
| D1 意图与变更清晰度 | 10 | **4.0** | .90 | .35 | E2 | 8.0 | 7.2 | 迭代二目标、非目标、验收 F1–F5 与改动对应；文档自述清晰；无外部盲测；兼容/隐藏用例表述失实。 |
| D2 规格↔代码↔测试可追溯性 | 15 | **3.5** | 1.00 | .15 | E3 | 10.5 | 10.5 | 既有 trace/trace JSON + findings/轨道历史 + `check --json` findings；独立抽样可核验；仍无独立反向查询 CLI；旧 v0.2 归档链在 doctor 失效（B5）。 |
| D3 独立验证强度 | 15 | **4.5** | 1.00 | .15 | E3 | 13.5 | 13.5 | 独立复跑：B4 并发锁/CAS、findings owner/跨指纹/手写、deep 分离/大小写、light AC/REMOVE/sensitive、I5 多类非法汇总、I7 重解析、I6 逐字段均按预期；标准报告与真实 pytest JUnit 正常。未达 5：I5b 隐藏 testcase 可绿、无 flaky/未验细分、无第三方复现。 |
| D4 开发者体验与认知负担 | 10 | **3.0** | .90 | .35 | E2 | 6.0 | 5.4 | CLI/help/JSON 新契约工作；错误 hint 可操作；findings 多参数、retrack/全局锁/报告结构增加仪式；无新用户盲测/命令数耗时。 |
| D5 Brownfield 安全与回滚 | 12 | **4.0** | 1.00 | .15 | E3 | 9.6 | 9.6 | **B4 关闭**：真实并发两变更仅一方成功、输家 exit2/baseline-stale，rebase/re-prove/archive 后两需求保留、doctor OK；CAS 拒外部写且无写入/锁释放；遗留锁/回滚/旧 v0.1 示例通过。扣分：v0.2 归档兼容回归 B5（历史状态审计破坏）与 light 规范语义反转 I8；仍无大规模重构/断电演练。 |
| D6 可扩展性与工具中立 | 8 | **2.5** | .90 | .35 | E2 | 4.0 | 3.6 | 全部标准库（AST）；开放文本/JSON；无模型/网络；仍无 importer/扩展 SDK/跨 OS 实测。 |
| D7 可维护性与治理 | 10 | **3.0** | .90 | .35 | E2 | 6.0 | 5.4 | 版本 0.3、测试 123/85.48、ADR/doctor/审计链/并发治理增强；无 schema 迁移器（v0.1 gates 手工），**升级后 v0.2 归档 doctor 失败**说明版本兼容治理倒退；CI 未远端运行。 |
| D8 落地证据与演进性 | 20 | **4.0** | 1.00 | .15 | E3 | 16.0 | 16.0 | 独立复跑 123 测试/85.48、ruff、clean build、fresh venv wheel smoke、LedgerLite 13 tests/doctor OK；真实 v0.2 源码对照暴露 B5；迭代二由红队发现驱动并交付真实修复；仍只两轮迭代（未达 5 轮的“三轮以上+对照/压力”），新增重要残余。 |
| **合计** | **100** | — | — | — | — | **R=73.6** | **A=71.2** | **U=4.52；A±U = 71.2 ± 4.5；区间 [66.7, 75.7]** |

`R=20Σ(w/100·s)=73.6`；`A=20Σ(w/100·s·e)=71.2`；`U=20Σ(w/100·u)=4.52`。A 较迭代一 67.3 **+3.9**，较首版 65.8 **+5.4**；数值过 70，但 **G5 一票否决**，且只完成两轮迭代，不能宣布三轮迭代完成。

## 8. 硬门槛 G1–G5（实现级复评）

| 门槛 | 判定 | 证据/原因 |
|---|---|---|
| **G1 单一权威源与状态机** | **通过** | `.spechelix` 单一权威；锁/证据/评审/findings/轨道均由同一状态机派生；无第二数据库/双写；v0.2 活跃变更/评审可在 v0.3 解析（归档字段兼容失败归入 B5/G5，不是第二权威）。 |
| **G2 独立验证闭环** | **通过（附重要残余 I5b）** | 标准合法报告/真实 pytest JUnit/多 suite/命名空间正常；skip/zero/failed/errors/错误根/缺汇总/不一致汇总/嵌套 suite/未知 suite 子元素/报告篡改/evidence 改计数均被独立复现拦截；findings/deep 分离/自审规则成立。残余：允许元数据容器中的隐藏 testcase 仍可被当绿（I5b）；无 flaky 状态；仍以本地归因为边界。 |
| **G3 离线核心与零锁定** | **通过** | AST 绝对导入全部标准库；无第三方运行时依赖/网络/LLM/遥测；Markdown/JSON/XML 开放格式；未做 OS 级断网重跑（沿用标准库静态证据；不称外部认证）。 |
| **G4 变更不破坏** | **通过（并发/回滚原缺陷已关闭）** | B4 独立并发复现：全局 archive 锁使两变更仅一方成功，输家明确 exit2 locked；输家 check→baseline-stale→rebase→re-prove→archive 后规范同时保留 FR-001/FR-002、两个归档、doctor OK、无锁。CAS/回滚/遗留锁/同变更锁/归档重跑均通过。**注：B5 是旧归档兼容/审计回归，按 G5 与 F4 处理；不作为 G4 并发失败。** |
| **G5 诚实与合规** | **未通过** | 可核验的事实宣称被证伪：① F4/README 的 v0.2 归档兼容与“历史归档仍可读并由 doctor 校验”被真实 v0.2 归档 doctor 失败推翻（B5，未披露）；② CHANGELOG“拒绝隐藏 testcase”被 I5b 推翻；③ 文档把规范陈述语义反转称为“措辞修改”（I8）。其余无伪造/无世界级自封、限制披露较好，但按 G5“文本、证据、引用可核验，无虚假或越界宣称”与一票否决，本轮验收作废；修复代码+更正文档后可复评。 |

**汇总：G1/G2/G3/G4 通过，G5 未通过 → 未通过迭代二验收（A=71.2 不能抵消 G5；B5 阻断）。**

## 9. H1–H5 判定

| 假设 | 判定 | 证据 |
|---|---|---|
| **H1 独立门拦住失败/伪完成/自审/改后旧证据** | **基本成立（新残余 I5b/I8）** | 标准报告/真实 pytest JUnit/多类非法汇总/evidence 重解析、findings 跨指纹 owner、deep 分离、自审大小写、归档重跑均独立通过；I5b 隐藏 testcase 可绿、I8 语义反转可在 light 无评审通过。 |
| **H2 指纹无漏绑、不过度误伤、成本可接受** | **部分成立** | v0.2 活跃证据/旧评审在 v0.3 检查通过；I4 嵌套/忽略目录回归通过；findings/轨道/报告计入/evaluation 工作正常。未做大仓/多语言/二进制/缓存基准；v0.2 归档在 doctor 兼容回归（B5）。 |
| **H3 Brownfield 基线与失败恢复** | **基本成立（B5/I8 扣）** | B4 并发锁+同快照+CAS 独立通过；输家 rebase/re-prove/archive 成功；CAS 拒绝外部写并回滚；受控失败/遗留锁/归档重跑无回退。B5 旧 v0.2 归档 doctor 失败；light I8 语义反转；无真实大改/断电/NFS 压测。 |
| **H4 轻路径可用且独立评审现实可行** | **部分成立** | light 纯陈述/ADDED 路径仍可用、错误提示 retrack；findings/deep 有可操作 hint；wheel/CLI smoke 正常。findings 参数更多、retrack/sensitive/global lock 增加概念；无新用户盲测/命令数耗时；单评审人无法 deep（已文档）。 |
| **H5 首版/迭代二可交付且不过度宣称** | **部分成立/因 G5 否决** | 123 测试/85.48、ruff、clean build、fresh venv wheel、LedgerLite 13 tests/doctor OK 均独立复现；提交由证据驱动闭环；但 B5 兼容回归与隐藏 testcase/“措辞”宣称导致 G5 未通过，不能宣布迭代二验收通过。 |

## 10. 宣称/文档核验摘录

| 宣称/来源 | 实测 | 判定 |
|---|---|---|
| “B4 关闭：全局 archive 锁 + 同一快照 + CAS，不同变更并发 archive 不再丢需求” — 02-result/CHANGELOG | §4：两线程同时 archive → 一方 OK、另一方 exit2 locked；输家恢复后两需求都在、doctor OK；CAS 拒绝外部写、无写入、锁释放 | **真（本轮关闭）** |
| “I5 严格 JUnit：合法多 suite 通过；不一致汇总/错误根/隐藏 testcase 拒绝” — CHANGELOG L10/02-result | 合法单/多 suite、namespace、pytest JUnit 通过；错误根/汇总不一致/嵌套/未知容器拒绝；但 properties/system-out/testcase 内隐藏 failure 绿（I5b） | **主干真；隐藏 testcase 宣称不成立** |
| “I6 doctor 全归档字段审计（archived_at/acceptance_covered/evidence_digest/archive_reverification/generator_version 未预期字段）；旧 v0.1 兼容” — 02-result L91 | 单字段逐项均检出；旧 LedgerLite v0.1 OK；**v0.2 真实归档因 generator_version + 根相对 evidence_path 失败（B5）**；成对时间戳可一致改写（M4） | **v0.3 新归档字段审计真；旧版本兼容范围不足/文档不清** |
| “I7 check 重解析报告并比对计数” — 02-result L40 | 仅改 evidence 的 passed/result/counts → invalid-evidence，gate invalid；报告文件篡改 → invalid-evidence | **真** |
| “M2：README 123 tests、85.48%，旧 85.00% 记录修正” — README/CHANGELOG | 独立 123/85.48%；历史 99/85.00% 记录仍在；`85.03` 不再用作当前值 | **真** |
| “v0.2 归档/评审记录兼容” — 02-brainstorm F4 L62；README L186“历史归档仍可读并由 doctor 校验” | v0.2 真实归档 doctor **ok=false**（unexpected generator_version；删除后 evidence_path missing），v0.2 活跃变更/旧评审 check 通过 | **归档兼容为假（B5）；评审/活跃兼容真** |
| “Light 只允许 AC 逐字不变时改标题/陈述措辞” — README L40/L123/L185、02-result L60 | REMOVE/改 AC/sensitive 被拦；仅改陈述/ADDED 通过；MUST reject→MUST accept（AC 不变）verified/archive/doctor OK | **确定性规则实现为真；但“措辞”是语义错误界定（I8）** |
| “findings 闭环：未关 blocker/major 跨指纹保留，只有原评审人新指纹 resolve，他人 fresh pass 不清除” — README L38/02-result | 独立通过：同指纹/他人 resolve 拒；Carol pass 不清除；Bob 新指纹 pass+resolve 后 verified/archive；手写 pass+blocker 仍阻断；手写非法 resolve invalid-finding | **真（身份归因限制已披露）** |
| “Deep 两模式必须不同评审人（trim/casefold）；存在一对不同即可” — README L39/02-result | Bob independent + `"  BOB  "` adversarial → dual-mode-reviewer-separation、archive 拒；Bob/Carol independent + Bob adversarial → verified/archive OK | **真（身份归因限制已披露）** |
| “v0.3 无 importer/语义风险分类/RED-GREEN/变异/迁移器；不是抗全权重写” — README/limitations | 与代码/我们观察一致；无上游事实/许可问题；无“世界级”自封；但上述 B5/I5b/I8 表述超界 | **残余披露总体诚实；G5 因具体不实宣称未过** |

## 11. 迭代三最优先修复项（≤5）

1. **关闭 B5 兼容回归**：doctor 兼容 policy 2 的 v0.2 旧归档（legacy generator_version、根相对 evidence_path 归一化）并加真实 v0.2 fixture 回归；更正 F4/README/CHANGELOG 兼容矩阵。验收：真实 v0.2.0 归档（含 reverify）与 v0.1 LedgerLite 均 doctor OK，v0.3 新归档仍全字段敏感。
2. **关闭 I5b**：严格校验 `properties` 子元素（仅 property）、`system-out/system-err` 不得有元素子节点、`testcase` 子元素白名单且禁止嵌套 testcase；testsuites 汇总属性（若存在）也一致；把 4 个反例加入 test_reporting；更新“隐藏 testcase 被拒”表述。
3. **收口 I8 light 语义反转**：light 的 MODIFIED 若 statement/title 规范文本变化（至少 normative keyword/否定词/statement 任意变化）→ `track-too-low`，须 retrack standard/deep；或在无法做语义判断时要求任何 statement 改动需独立评审；补 MUST reject→MUST accept / 纯文案两类测试，更正“措辞”文档。
4. **补轨道/findings 审计字段与文档校准**：校验 `retracked.at/reason/author`（I9），拒绝手写缺 reason 的升档历史；统一“全字段”时间戳边界（M4）；把 G5 涉及的所有不实/越界表述修正（README/CHANGELOG/02-result），M2 已完成的数字保持可复跑。
5. **迭代三功能取舍（不堆平台）**：在 B5/I5b/I8 修复前不新增功能；之后优先 RED→GREEN 同 oracle/变异探针或 flaky/未验状态，再考虑 schema 迁移器/上游 importer/扩展 SDK；deep 同人换名、本地全权重写仍是已披露边界，若要更强依赖受保护 CI/外部身份，不做自创签名。

## 12. 未验证项与残余

- 未运行：Linux/macOS、Python 3.11/3.13、远端 GitHub Actions；真实 OS 断网（本轮仅 AST 标准库扫描）；大仓/多语言/超大输出/增量缓存性能；fuzz、真实断电/NFS/多主机/跨进程压力（B4 并发为同进程两线程；锁为 O_EXCL 本机文件，同进程/文件系统语义，未做跨主机）。
- 身份仍是本地归因字符串：同人换名/手写同名可满足 findings owner/deep 分离/自审；本地全权重写可重算 findings、归档与 manifest；本轮未做签名/外部锚。`retrack` 手写重造 created 历史同样属全权重写边界（I9 仅补字段校验）。
- 无 RED→GREEN、变异探针、oracle 冻结、flaky/未验状态；无 schema 迁移器/撤回命令/断电日志；无 importer/UI/外部采用/第三方审计。
- v0.2 归档兼容（B5）已由真实 v0.2 源码复现；修复后需重评。v0.2 活跃/旧评审兼容验证通过。
- 02-result 的 wheel/sdist 大小与 clean build 略有差异（未深究，可能时间元数据）；未做可复现构建/哈希对比。

## 13. 机器可读索引

- `research/evaluation/iteration2-scorecard.json`：commit、每维 s/e/u/权重/贡献、R/A/U/区间、G1–G5、H1–H5、旧项关闭状态、缺陷等级与最小复现、命令与独立探针、迭代三优先项。
- **最终判定：未通过迭代二验收。** A=71.2±4.5（数值达 70），但 **G5 未通过**（B5 阻断兼容回归 + I5b/I8 不实/越界表述）；G1–G4 通过。修复 B5/I5b/I8 并更正文档后可进入下一轮复评；不得宣称已达三轮迭代完成或“世界级”。
