# 迭代一结果：v0.2.0（让验证与归档可信）

- 基线：v0.1.0，commit `4cb013c`。首版 red-team 评审判定**未通过**（A=65.8±4.5，G2/G4 未过），详见 `research/evaluation/baseline-red-team-review.md`。
- 迭代分支：`iter1`，实现提交 `2185a4b`，合并提交 `6a2db7b`（`main`）。版本 `0.2.0`。
- 输入：首版自测、真实 LedgerLite 评审事件、五名队友的 30 个头脑风暴候选（`01-brainstorm.md`）、red-team 首版报告中的阻断/重要/次要发现。
- 独立复评：**未通过验收**。red-team 对 v0.2.0（对象 commit `6956e4d`）复评：实现级 **A=67.3±4.5**（R=69.7，区间 [62.8, 71.8]，较首版 65.8 +1.5，数值高于 60），但硬门槛 **G4 未通过**（G1/G2/G3/G5 通过），未达最终 A≥70/净升≥8 且无门槛回退。**本文件只记录主控自测与改动，不自判通过**；完整报告 `research/evaluation/iteration1-red-team-review.md`、`research/evaluation/iteration1-scorecard.json`。

## 1. 首版阻断/重要项与处理结果

| 发现（首版 red-team） | 严重度 | 迭代一处理 | 可复跑的负例/证据 |
|---|---|---|---|
| **B1 / G2：全 skip 门禁仍通过**（exit 0 → prove pass → review → archive） | 阻断 | gates **schema 2** 强制每门写结构化报告：`junit-xml` 或 `spechelix-json`；`prove` 先删旧报告、运行后检查报告存在/合法/哈希、run>0、skip/failed/errors=0、计数一致；`check` 复核证据中报告哈希与 counts；schema 1 被拒 | `tests/test_iteration1.py::test_zero_exit_with_skipped_zero_or_failed_report_never_passes`（6 种红报告 + 1 种绿 JUnit）；`test_reporting.py`；`test_artifacts.py::test_parse_gates_document_valid_and_schema_errors`；`test_report_file_tampering_after_proof_is_detected` |
| **B2 / G4：同变更并发写丢更新**（40 线程仅 1/40 完成，PermissionError） | 阻断 | `prove`/`review`/`task`/`rebase`/`archive` 使用变更级 `O_CREAT\|O_EXCL` 锁；冲突退出 2、错误带持有者；正常/异常释放自身锁；`doctor` 报遗留锁；归档持锁贯穿重跑与合并 | `test_concurrent_task_updates_conflict_explicitly_and_lose_no_completed_work`（16 并发 worker / 40 任务：成功数=完成复选框数，冲突均 locked，显式重试后 40/40 完成）；`test_change_lock_blocks_mutations_and_doctor_reports_stale_lock` 等 4 项锁测试 |
| **B3 / H1：archive 不重跑门禁**（首轮计数通过后当前树失败仍可归档） | 阻断 | 归档持锁初检后删除旧报告，在当前树重跑全部 gates；任一失败/超时/指纹变化/报告不绿即拒绝且规范字节不变；新证据 `purpose=archive`；归档 manifest 记 `archive_reverification`；重跑失败后旧证据被失败证据取代，须修复并重新 `prove` | `test_archive_reruns_gates_and_fails_when_current_run_fails`；`test_archive_reverification_failure_leaves_existing_canonical_untouched`；`test_archive_still_blocks_before_rerun_when_tasks_or_reviews_are_missing` |
| **I1：手写评审 `alice`/` ALICE ` 绕过自审** | 重要 | 作者/评审人比较改为 `strip().casefold()`；聚合最新评审按归一化 reviewer 键；手写文件同样被拒 | `test_handwritten_self_review_with_case_or_whitespace_variant_is_not_counted` |
| **I2：doctor 只查 artifacts，manifest 字段与规范漂移漏检** | 重要 | doctor 新增：归档 change.json 元数据对账、operations 对账、policy_version 对证据对账、跨归档能力哈希链、基线快照校验、当前规范与链尾一致性、无归档来源检测；归档时间微秒精度 | `test_doctor_detects_manifest_metadata_tampering_and_canonical_drift`；`test_doctor_detects_broken_archive_chain_and_operations_tampering`；`test_doctor_detects_unproven_manual_canonical`；LedgerLite 旧归档仍 `doctor OK` |
| **I3：timeout=1 对 sleep(8) 实际约 11s** | 重要 | 改用 `Popen`；超时 Windows `taskkill /F /T /PID`、POSIX 进程组 SIGKILL 后收集输出；超时仍记 `exit_code=null, timed_out=true, passed=false` | `test_proof_fails_when_gate_mutates_workspace_and_when_it_times_out`：对 sleep(5) 设 timeout=1，断言返回耗时 <4s；旧断言 `gate-failed` 保持 |
| **I4：pytest 临时目录被父 `.gitignore` 忽略 → 嵌套工作区指纹漏源码** | 重要 | `_is_git_repo` 仅在 workspace 根 == Git 顶层时使用 `git ls-files`；嵌套/被父规则忽略的工作区退回确定性文件系统遍历（跳过缓存） | 全部测试项目位于被忽略的 pytest 临时目录下仍通过；`test_list_source_files_*` 覆盖 Git 顶层与回退 |
| **M1：README 将未完成三轮写为现状、占位符** | 次要 | v0.2 文档明确“首版+迭代一，后续进行中”；占位内容逐步消除；保留首版/迭代一失败记录 | 最终版 README/局限/CHANGELOG 审阅；红队复评 |

### 额外吸收：architect-b 头脑风暴发现的 Brownfield 竞态

首版 `rebase` 只换 baseline 哈希，若 A 修改 FR-001 并归档、B 也 MODIFIED/REMOVED FR-001，B 仅 `rebase` 即可用旧 delta 静默覆盖 A 的新条款。迭代一修复：

- `new` 保存基线快照 `baseline/<cap>.md`（原始字节），基线映射与快照都进入输入指纹（指纹/policy schema 2）。
- `rebase` 比较本 delta 的 MODIFIED/REMOVED 条款在基线快照与当前规范中的块内容；重叠则拒绝并列出 ID；必须把当前文本并入 delta 后逐条 `--accept-overlap <ID>`，没有 all 旗标。
- rebase 更新基线/快照并写 history（`accepted_overlaps`）；旧证据/评审自动 stale，必须重新证明/评审。若目标已被删除或 ADDED ID 已存在，仍以 `delta-conflict` 阻断。
- 测试：`test_rebase_overlap_guard_requires_explicit_acceptance_and_reproof`、`test_rebase_of_unrelated_added_requirement_still_requires_reproof`、`test_rebase_when_other_change_removed_the_modified_requirement`、`test_cli_rebase_overlap_requires_flag_and_archive_reports_reverification`。

## 2. 黑盒/负例实测（本地 Windows 3.12.10）

| 检查 | 结果 |
|---|---|
| `pytest --cov=spechelix --cov-report=term-missing -q` | **exit 0；99 项通过；总覆盖率 85.00%（门槛 85%）**；原始日志 `research/evaluation/logs/iteration1-pytest.txt` |
| `ruff check src tests` | **exit 0；All checks passed**；`logs/iteration1-ruff.txt` |
| `python -m build` | **exit 0；spechelix-0.2.0.tar.gz（100,602 B）与 wheel（71,892 B）**；`logs/iteration1-build.txt` |
| 干净 venv 安装 wheel + `init --agent all` → `new` → `doctor` | **exit 0**；CLI `SpecHelix 0.2.0`；`generator_version=0.2.0`；`logs/iteration1-wheel-smoke.txt` |
| LedgerLite 旧归档兼容 | `init --force` 刷新技能/适配器；`doctor` **OK**（0.2.0；1 能力、0 活跃、4 归档；新审计规则未发现错误）；`examples/ledgerlite` 13 项 unittest 通过 |
| 首版已知项回归 | 失败门拒归档、作者自审拒收、源码/提案变更 stale、运行中变更失败、归档写失败回滚、归档篡改/缺失检测等原 75 项全部保留并通过 |

测试数分布：`test_artifacts.py` 9、`test_cli.py` 12、`test_cli_inprocess.py` 8、`test_iteration1.py` 18、`test_proof_and_archive.py` 17、`test_reporting.py` 6、`test_service.py` 16、`test_specs.py` 13，共 **99**。

### 说明与迁移

- 这是**破坏性 schema 升级**：gates schema 1 不再被接受（否则 B1 绕过仍存在）；v0.1 活跃变更需把 gates 改为 schema 2 + report 并重新 `prove`/评审。历史归档仍可读、可被 `doctor` 校验；LedgerLite 旧归档已验证兼容。
- 报告格式是“结构化结果契约”，不是“测试有效性证明”：它拦住全 skip/零运行/失败计数/报告被改，但一个错误/弱的绿色报告生成器仍可能给出全绿。此边界写入 limitations 与 skill；RED/GREEN 同 oracle、变异探针仍在后续迭代候选。
- 归档重跑使归档耗时增加、flaky 门更容易暴露——这是刻意取舍；文档与错误提示明确。

## 3. 未关闭/延后（迭代二候选）

按头脑风暴取舍，迭代一**没有**实现以下内容（不得宣称已完成）：

1. **结构化 review findings 闭环**：评审 notes 仍为自由文本；同一评审人后续 pass 可覆盖先前 changes-requested 的 findings（但旧记录保留、评审受指纹约束）；无逐条 finding ID/关闭状态。
2. **RED→GREEN 同 oracle / 撤实现反证 / 变异探针**：TDD 仍靠技能层 + 独立评审；LedgerLite 的首轮漏测说明其重要性。
3. **轨道硬 floor / 自动升级 / 防降档**：light 仍由作者选择；修改已有需求/安全敏感路径的变更也可能选 light（仍需 delta/gate/归档重跑，但无独立评审）。
4. **上游 importer / 撤回 / 迁移器**：无 OpenSpec/Spec Kit 导入；无 `withdraw`；v0.1→v0.2 仅文档迁移步骤。
5. **身份/外部锚**：评审人仍是本地归因（trim/casefold 防误用，不做真实身份认证）；强信任依赖受保护 CI/外部签名。
6. **跨平台与性能**：仅 Windows+3.12 本地实测；Linux/macOS/3.11/3.13 的 CI 配置未在远端运行；无大仓指纹/超长输出/多进程压力数据；无断电/NFS/多主机锁测试。
7. **deep 双模式评审可由同一人分别记录**：已有非作者与 freshness 约束，但未强制独立+对抗由不同评审人完成（头脑风暴/红队提过，尚未纳入本轮）。

## 4. 红队复评

### 4.1 结论与旧发现状态

- **判定：未通过验收**（G4 未过；A=67.3±4.5 高于 60，但未达最终 A≥70/净升≥8 且无门槛回退）。
- **关闭**：B1/G2（仅标准合法报告；遗留 I5/I7）、B2/G4（同变更 40 线程×60 任务：1 成功 59 locked，重试 60/60；20 进程×20 任务：1 成功 19 exit2 locked，重试 20/20；成功数=勾选数；锁释放；doctor 报锁与 holder）、B3/H1（归档重跑失败 exit1，规范未写/既有规范逐字节不变，active 保留，锁释放；成功 manifest 含 archive_reverification；重跑中写源码因指纹变化被拒）、I1（手写 `' Alice '`/`alice`/`ALICE` 自审均被拒）、I2 核心（title/specs_after/operations/policy_version/规范漂移/两归档链均检出）、I3（timeout=1 对 sleep8 直接/派生子进程约 1.55–1.68 秒返回失败）、I4（嵌套被忽略工作区 file_count/digest 正常；上轮 3 个失败测试默认环境通过）、M1 基本关闭。
- **独立复跑**：隔离 TEMP 后 pytest exit 0、99 通过、85.00%；ruff exit 0；clean archive build exit 0；fresh venv 装 wheel 后 0.2.0 init/new/doctor 通过；LedgerLite 13 tests OK、doctor ok（0 active/4 archived）；AST 绝对导入全标准库。

### 4.2 仍未关闭（迭代二必须处理）

| ID | 级别 | 发现 | 迭代二处理 |
|---|---|---|---|
| **B4** | **阻断 / G4** | 不同变更并发 archive 同一能力可丢需求且 doctor 报 OK。注入 barrier 后 alpha(ADD FR-001)、beta(ADD FR-002) 同时归档：两者返回 OK，规范只剩 FR-002；`specs_before` 取自 alpha 写后快照但 merge 基于空快照，链条看似连续。根因：archive 仅按 change_id 持锁，无工作区/能力级互斥或写前 CAS。 | 工作区级 archive.lock + 同一快照合并/specs_before + 写前 CAS；并发/锁/CAS 测试；修正文档并撤销“并发由 baseline 保护”的错误表述 |
| I5 | 重要 | 不合法/不一致 JUnit 被接受（汇总 skipped/failures/errors 与 testcase 不符、错误根名、未知容器隐藏 testcase、tests 汇总不符仍 prove passed） | 严格根/直接 testcase/必需汇总属性/一致性校验 + 攻击测试 |
| I6 | 重要 | doctor 未校验 archived_at、acceptance_covered、evidence_digest、generator_version、archive_reverification；逐项合法篡改仍 OK | doctor 固定字段集与全字段溯源校验；删除不可验证的 generator_version；旧 v0.1 兼容 |
| I7 | 重要 | 只改 evidence 的 passed/result 为绿色（报告文件不动）→ check.verified=true | check 重解析报告并与 evidence 记录计数比对；失败证据合法无效报告判 gate-failed，虚假绿色判 invalid-evidence |
| M2 | 次要 | README/CHANGELOG 覆盖率写 85.03%，实测与 01-result 为 85.00% | 文档统一 85.00% 并更新复评状态 |

> 迭代二（v0.3.0）已对 B4、I5、I6、I7、M2 逐项修复并新增测试，同时实现 findings 闭环、light 契约地板、轨道只升不降/deep 双评审人分离；独立复评待 red-team 对象 commit 更新后另出 `iteration2-*` 报告。
