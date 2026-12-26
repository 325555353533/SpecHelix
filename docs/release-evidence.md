# 发布证据索引（v0.4.0）

> 目的：把每条对外主张连接到**可复跑命令、原始日志、版本/提交与环境**，并明确列出未验证项。  
> **重要区分**：以下日志是主控（lead）在本地生成的自测结果；独立红队复评报告另行列出，二者不可混同。**主控自测 ≠ 独立验收通过**。  
> 当前结论：迭代一、迭代二独立复评均判定“未通过”；迭代二发现的 B5/I5b/I8/I9/M4 已在 v0.4.0 修复。最终复评第一轮仍判未通过（A=74.1，G5 未过：I10 新归档可被改写成 legacy v0.2 形状；M6/M7 次要）。I10/M6/M7 在 `05b767d` 修复后，red-team **最终重评判定通过最终验收**：A=74.1±4.5（R=76.6，较首版 +8.3），**G1–G5 全部通过**，I10 关闭、M6/M7 解决；失败历史与残余边界完整保留。验收通过仅指工程基线门槛，不等于世界级、外部采用或独立人类审计。

## 1. 版本与环境

| 项 | 值 |
|---|---|
| 发布版本 | `0.4.0`（`pyproject.toml` = `spechelix.__version__`） |
| 历史版本 | v0.1.0 首版 `4cb013c`；v0.2.0 迭代一 `6a2db7b` / 文档 `6956e4d`；v0.3.0 迭代二 `784f686` / 实现 `d5fda96`；v0.4.0 迭代三实现与合并提交见最终 `git log` |
| 运行环境（实测） | Windows（`win32`），CPython **3.12.10**，本地 PowerShell；仅此环境实际运行测试 |
| 运行时依赖 | Python ≥3.11，零第三方运行时依赖（仅标准库）；开发期 pytest/pytest-cov/ruff/build |
| 远端 CI | `.github/workflows/ci.yml` 已配置但远端**未运行**（未在远端运行） |
| 未验证平台 | Linux、macOS、Python 3.11/3.13 等**未实测**；不宣称跨平台全绿 |
| 独立红队 | 首版、迭代一、迭代二、`final-red-team-review.md`（第一轮未通过）与 `final-red-team-rereview.md`（最终重评：**通过最终验收**，对象 `05b767d`）均已入库；评分卡 `final-rereview-scorecard.json` |
| 本地产物 SHA-256（主仓 `dist/`，构建时间/元数据会使重新构建的字节数略变） | wheel `spechelix-0.4.0-py3-none-any.whl`（89,272 B）：`527c7a2bb84dc9b7ee1d6d03bf9026c3a62ffa5955c407c08ea95a3d98d74067`；sdist `spechelix-0.4.0.tar.gz`（137,012 B）：`315e0828f4c96321b34f149647ed70e58c2324c64e07c08eddfdb2ea929143a9`。red-team 独立干净构建得到略有差异的字节数（wheel 89,287 B / sdist 136,479 B），属构建元数据差异，不作同一字节比对 |

## 2. 本轮（迭代三 v0.4.0）质量门

命令在 `D:\d盘\spechelix\.worktrees\iter3`（合并后等价于 main）以项目 venv 执行。Windows 下测试临时目录若位于父级 Git 仓库内，`git status` 可能极慢；本次最终运行使用独立临时目录/`GIT_CEILING_DIRECTORIES`（详见日志与迭代三结果）。

| 检查 | 命令（要点） | 结果 | 原始日志 |
|---|---|---|---|
| 主测试套件 + 覆盖率 | `python -m pytest --ignore=tests/test_docs_contract.py --cov=spechelix --cov-report=term-missing`（I10/M6 修复后重跑） | **136 passed；总覆盖率 86.64%（门槛 85%）** | [`research/evaluation/logs/iteration3-pytest.txt`](../research/evaluation/logs/iteration3-pytest.txt) |
| 文档契约测试（在主日志生成后执行） | `python -m pytest tests/test_docs_contract.py -o addopts=-q -q` | **5 passed** | [`research/evaluation/logs/iteration3-docs.txt`](../research/evaluation/logs/iteration3-docs.txt) |
| Lint | `ruff check src tests` | **All checks passed!**（0 error） | [`iteration3-ruff.txt`](../research/evaluation/logs/iteration3-ruff.txt) |
| 构建 | `python -m build` | **成功**；`spechelix-0.4.0-py3-none-any.whl` 与 `spechelix-0.4.0.tar.gz`（字节数见日志/下表） | [`iteration3-build.txt`](../research/evaluation/logs/iteration3-build.txt) |
| clean venv wheel smoke | 新建 venv 仅安装 wheel，执行 `--version`、`init`、`doctor`、`new`、`check` | CLI 输出 `SpecHelix 0.4.0`；init `ok:true`；doctor `ok:true`；draft 新变更可创建（check 如实为 draft 未绿） | [`iteration3-wheel-smoke.txt`](../research/evaluation/logs/iteration3-wheel-smoke.txt) |
| LedgerLite 示例 | `spechelix -C examples/ledgerlite doctor --json`；`python -m unittest discover -s tests -q` | doctor `ok:true`，0 active / 4 archived / 1 capability，兼容性 `current` 且 4 个 legacy v0.1 归档被识别为 read-only（notes）；**Ran 13 tests ... OK** | [`iteration3-example.txt`](../research/evaluation/logs/iteration3-example.txt) |

> **共 141 项测试**（主套件 136 + 文档契约 5，均为本轮实际运行）。文档契约测试校验主日志中的通过数/覆盖率/禁用宣称/链接，因此它在主日志生成后单独运行并保存第二份原始日志；两份日志合起来覆盖全部 141 项。覆盖率是**本次日志运行值**（不同机器/运行在 86.6%–86.7% 间小幅波动；独立复评第一轮实测 86.66%–86.70%，均 ≥85%），本文档写提交日志的精确值并说明波动；若日志与本文件不一致，视为发布阻断并由 `tests/test_docs_contract.py` 检出。

## 3. 主张 → 证据映射

| 主张（在什么范围内成立） | 代码/机制位置 | 验证证据（可复跑） |
|---|---|---|
| 可安装 CLI、零运行时第三方依赖 | `pyproject.toml`、`src/spechelix/` | clean venv wheel smoke 日志；`tests/` 全量；AST/导入检查见红队报告 |
| 单一权威源、proposal/design/delta/tasks/gates、需求→AC→任务→门禁追溯 | `specs.py`、`artifacts.py`、`evaluation.py` | `tests/test_specs.py`、`test_artifacts.py`、`test_service.py`、`test_iteration1.py` |
| 门禁 schema 2、严格 JUnit/JSON 结构化报告、skip/zero/failed 不绿 | `reporting.py`、`evaluation.py` | `tests/test_reporting.py`（含 17 类非法输入）、`test_integrity_iter2.py`、`test_iteration1.py` |
| check 重解析报告并与 evidence 计数比对（只改 evidence 的 passed/result 会 invalid-evidence） | `evaluation.py::_evaluate_gate_evidence` | `tests/test_integrity_iter2.py::test_tampering_only_evidence_result_and_passed_flags_is_detected`；红队 iteration2 复评 I7 |
| archive 当前树重跑全部门禁；失败不写规范 | `service.py::_archive_locked` | `tests/test_iteration1.py`、`test_integrity_iter2.py`、`test_proof_and_archive.py` |
| 同一变更并发单写锁；不同变更并发 archive 串行化 + 同快照合并 + CAS | `service.py::_change_lock`、`_project_archive_lock`、`_archive_locked` | `tests/test_iteration1.py::test_concurrent_task_updates...`、`tests/test_integrity_iter2.py`（并发 archive、手工锁、CAS 注入）；红队 iteration2 独立复现 B4 关闭 |
| 归档 manifest 字段/元数据/operations/acceptance_covered/evidence_digest/archive_reverification/时间戳证据绑定；v0.1 与 v0.2 旧归档兼容 | `service.py::doctor` | `tests/test_iteration1.py` doctor 测试、`test_integrity_iter2.py::test_doctor_detects_tampering...`、`tests/test_compatibility_iter3.py`（真实 v0.2 fixture、时间绑定、v0.1 示例） |
| 新归档不能自我声明为 legacy v0.2：只加 generator_version、只改根相对路径、任意非 0.2.x generator+根相对均拒；仅 `generator_version:0.2.x` 且全部路径根相对才进入 legacy（真实 v0.2 形状）；无签名全权重标记属已披露边界 | `service.py::doctor` legacy_v02_layout 联合判定 | `tests/test_iteration3_edges.py::test_current_archive_cannot_self_declare_itself_legacy_v02`、`test_doctor_rejects_malformed_v02_legacy_archive_edges`、`tests/test_compatibility_iter3.py::test_real_v02_archive_fixture...` |
| 非作者评审、自审 trim/casefold 拒绝、findings 跨指纹闭环（原评审人新指纹 resolve） | `evaluation.py`、`findings.py`、`service.py::record_review` | `tests/test_iteration2.py`、`tests/test_findings_unit.py`、`tests/test_proof_and_archive.py` |
| deep 独立与对抗 pass 必须来自不同归一化评审人 | `evaluation.py` | `tests/test_iteration2.py::test_deep_independent_and_adversarial_must_be_different_reviewer_keys` |
| light 只能 ADDED；MODIFIED/REMOVED 既有需求、sensitive_capabilities → `track-too-low`；语义反转与纯文案澄清均拒 | `evaluation.py`、`workspace.py` | `tests/test_iteration2.py::test_light_modified_acceptance_or_removal...`、`test_light_cannot_modify_existing_requirement_even_with_identical_acceptance`、`test_sensitive_capability_floor...`；红队 iteration2 I8 关闭回归 |
| 轨道只升不降；`retrack` 记录审计字段（at/reason/by）；手改/降档/缺字段报错 | `policy.py`、`service.py::retrack_change` | `tests/test_iteration2.py`、`tests/test_findings_unit.py::test_validate_track_history...` |
| 归档、重新证明/评审、doctor 全链路可操作；LedgerLite 真实评审档案（含独立/对抗评审） | `examples/ledgerlite/` | 示例 `doctor` 与 13 unittest 日志；`research/evaluation/ledgerlite-{independent,adversarial}-review.md` |
| doctor 只读 compatibility 体检；不自动迁移、不改 ok/check/prove/archive 语义；旧/未来 schema fail-closed 提示 | `service.py::_compatibility_summary`、`cli.py::_cmd_doctor` | `tests/test_compatibility_iter3.py`（current/update-available/unsupported、v0.2 fixture、只读哈希、v0.1 示例、人类输出） |
| 发布证据/版本/日志一致、关键链接存在、无越界宣称 | 文档 + 契约测试 | `tests/test_docs_contract.py` |
| 主控对每轮范围/证据/边界的诚实说明 | `docs/iterations/01-*`、`02-*`、`03-*`、`docs/decisions/0001-*` | 文档与红队报告 |

## 4. 历史迭代证据（保留，不因后续修复而改写）

| 版本 | 独立复评结论 | 自测证据 |
|---|---|---|
| v0.1.0 `4cb013c` | **未通过**（A=65.8±4.5，G2/G4 未过；B1 全 skip、B2 并发写丢更新、B3 archive 不重跑等） | `research/evaluation/baseline-red-team-review.md`、`baseline-evidence.md` |
| v0.2.0 `6956e4d` | **未通过**（A=67.3±4.5，较首版 +1.5，G4 未过；旧 B1/B2/B3/I1–I4 关闭；新增 B4 并发 archive 丢需求、I5/I6/I7/M2） | `iteration1-red-team-review.md`、`logs/iteration1-pytest.txt`（99 passed / 85.00%）、`iteration1-build.txt` |
| v0.3.0 `784f686` | **未通过**（A=71.2±4.5，较迭代一 +3.9、较首版 +5.4，数值达 70；G5 未过；B4/I5 原项/I6/I7/M2 关闭；新增 B5 v0.2 归档兼容回归、I5b 隐藏 JUnit testcase、I8 light 语义反转、I9/M4） | `iteration2-red-team-review.md`、`iteration2-scorecard.json`、`logs/iteration2-pytest.txt`（123 passed / 85.48%）、`iteration2-build.txt` |
| v0.4.0 | 修复 B5/I5b/I8/I9/M4 + 发布收口；最终复评第一轮未通过（A=74.1，G5 未过：I10；M6/M7 次要）；I10/M6/M7 修复后**最终重评通过最终验收**（A=74.1±4.5，G1–G5 全过，I10 关闭） | `final-red-team-review.md`、`final-rereview-scorecard.json`、`final-red-team-rereview.md`；本轮日志见 §2；`docs/iterations/03-result.md` |

## 5. 独立红队评审状态

- 首版、迭代一、迭代二均由 `red-team` 独立出具报告/评分卡；结论均为**未通过验收**，未删除失败记录。
- v0.4.0 最终复评第一轮（对象 `5304425`）：red-team 判定 **未通过**（A=74.1±4.5；G1–G4 通过、**G5 未过**；I10 重要）。报告 `final-red-team-review.md`、`final-scorecard.json` 已入库保留，不删除。
- **最终重评（对象 `05b767d`，父 `ce6ae6b`）**：red-team 判定 **通过最终验收**。实现级 **A=74.1±4.5**（R=76.6，区间 [69.6,78.6]）；较迭代二 +2.9、较首版 +8.3；**G1–G5 全部复跑通过**。I10 重放全部反例通过（只加 generator、只改根相对、任意非 0.2 generator+根相对、0.2.x 但路径不变等均 `ok=false`）；真实 v0.2 fixture 与独立自建 v0.2、真实 v0.3、v0.1 LedgerLite 均通过；M6 `at="not-a-time"/"x"` 被拒、合法 ISO 通过；独立隔离 TEMP 主套件 **136 passed / 86.68%**，clean `git archive 05b767d`（无 dist）文档契约 **5 passed**，合计 **141**；ruff/clean build/fresh venv wheel smoke/LedgerLite 均通过。报告 `final-red-team-rereview.md`（SHA256 前缀 `502ad52d8e0c8599`）、`final-rereview-scorecard.json`（前缀 `6f5c182e8e7d86cd`）。
- 残余边界（不阻断验收，已披露）：M4b 的 300s 时间绑定容差（+60s 成对位移仍通过；600s/-60s 被检出）；无签名 manifest 的全权“0.2.x generator + 全部根相对路径”完整旧版重标记不可与真实旧版区分；本地归因身份；RED→GREEN/变异探针/oracle 冻结/自动迁移/真实签名/importer/UI/断电恢复未实现；仅 Windows 3.12 本地实测、远端 CI 未运行；无外部采用、第三方或独立人类审计。
- 红队评审属于独立智能体评审，不是独立人类审计或外部认证。

## 6. 未验证 / 不主张

- 未实现：RED→GREEN 同 oracle、撤实现反证、变异探针、oracle 冻结签核、自动 schema 迁移器、断电/WAL 恢复、真实身份签名、上游 importer/导出、`withdraw`、UI、语义风险分类器（见 [roadmap.md](roadmap.md)）。
- 未验证：Linux/macOS/其他 Python 版本、远端 CI、大规模仓库性能、跨主机/NFS 并发锁。
- 非威胁模型：拥有完整写权限并可一致重写全部 manifest/artifact/evidence 的行为者可伪造自洽历史；findings/reviewer/deep 分离只防流程误用，不认证身份。
- “世界级/行业第一”不是本仓库能自证的结论；只有真实外部采用、对照与长期维护证据才能支持，本交付仅提供可审计的工程基线。

## 7. 复跑入口

```powershell
# 在仓库根（Windows PowerShell；确保 Python 3.11+）
python -m pip install -e ".[dev]"      # 或安装 dist 下 wheel
python -m pytest --cov=spechelix --cov-report=term-missing
ruff check src tests
python -m build
python -m spechelix -C examples\ledgerlite doctor --json
python -m unittest discover -s examples\ledgerlite\tests -q
```

> 若本机 `D:\d盘` 是父级 Git 仓库，测试临时目录放在仓库内会让 `git status` 变慢；可把 `TEMP/TMP` 指到仓库外，或设置 `GIT_CEILING_DIRECTORIES` 阻止向上发现，或使用带自身 `.git` 的隔离测试根。此为测试环境提示，不改变产品安全边界。
