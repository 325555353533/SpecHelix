# 首版 v0.1.0 实测证据（E2，本地可复跑）

> 采集：2026-12-25 23:xx（Asia/Shanghai）｜环境：Windows，Python 3.12.10，Git 2.55.0｜执行：主控 lead｜原始日志：`research/evaluation/logs/baseline-*.txt`。  
> 本文件是首版的自测记录（E2）；独立评审与三轮复评由 red-team 另行出具，不在此自签。

## 1. 质量门原始结果

| 检查 | 命令 | 结果 | 原始日志 |
|---|---|---|---|
| 单元/集成/CLI 测试 + 覆盖率 | `.venv\Scripts\python -m pytest --cov=spechelix --cov-report=term-missing -q` | **exit 0；75 项通过；总覆盖率 86.71%（门槛 85%）** | `logs/baseline-pytest.txt` |
| Lint | `.venv\Scripts\ruff.exe check src tests` | **exit 0；All checks passed** | `logs/baseline-ruff.txt` |
| sdist/wheel 构建 | `.venv\Scripts\python -m build` | **exit 0**；生成 `spechelix-0.1.0.tar.gz` 与 `spechelix-0.1.0-py3-none-any.whl` | `logs/baseline-build.txt` |
| 干净 venv 安装 wheel + CLI smoke | 新建 `.spike-tmp/wheelvenv`，安装 `dist/spechelix-0.1.0-py3-none-any.whl`；`init --agent all` → `new --track light` → `doctor --json` | **exit 0**；CLI `SpecHelix 0.1.0`；模板/适配器/宪章随 wheel 可用；doctor `ok=true`，活跃变更提示 6 项未完成（预期） | `logs/baseline-wheel-smoke.txt` |

测试分布（收集计数）：`test_artifacts.py` 9、`test_cli.py` 12、`test_cli_inprocess.py` 8、`test_proof_and_archive.py` 17、`test_service.py` 16、`test_specs.py` 13，共 **75**。

未覆盖 / 未实跑：
- GitHub Actions 配置已写入 `.github/workflows/ci.yml`，但本交付无远端仓库，**未在 GitHub 实际运行**；Linux/macOS、Python 3.11/3.13 的兼容性仅有静态配置，不是实测结论。
- 未做真实断网环境测试；代码审查确认运行时不 import 网络库、不发请求，但未做网络命名空间/防火墙级验证。
- 未做超大仓库性能基准或 fuzz 测试；当前测试为确定性单元/集成/CLI 场景与故障注入。

## 2. 端到端样例（LedgerLite）：用 SpecHelix 开发并归档 4 个变更

位置：`examples/ledgerlite/`。一个真实可运行的小型 Python 账本项目（纯标准库），**先有存量代码与测试**，随后用本 CLI 初始化、编写规格/设计/任务/门禁、真实运行测试、评审、归档。最终示例：`ledgerlite` 13 项 unittest 通过；SpecHelix `doctor` 为 `OK`（1 个能力、0 活跃、4 归档、无完整性问题）。

| # | 变更 | 轨道 | 行为/验证 | 归档路径 |
|---|---|---|---|---|
| 1 | `codify-ledger-baseline` | standard | 把既有记录/余额/拒绝行为规格化，不改生产代码；Gate tests exit 0；independent review pass（示例角色） | `.spechelix/archive/2026-12-25-codify-ledger-baseline/` |
| 2 | `add-category-budgets` | standard | 新增分类累计预算，超限抛 `BudgetExceeded` 且不写入；8 项测试通过；independent review pass（示例角色） | `.spechelix/archive/2026-12-25-add-category-budgets/` |
| 3 | `clarify-amount-error` | light | 仅改非法金额错误文案并更新规格/断言；4 项测试，无 design/正式评审 | `.spechelix/archive/2026-12-25-clarify-amount-error/` |
| 4 | `add-json-export` | deep | 版本化确定性 JSON 导出/严格导入校验；外部数据契约；经历真实独立+对抗评审、修复、重新证明与再评审 | `.spechelix/archive/2026-12-25-add-json-export/` |

### 2.1 最有价值的实测事件：独立/对抗评审真的拦住了“测试全绿但 AC 未满足”

在 `add-json-export` 的首轮（指纹 `451d9d1a…`）：

1. Gate `tests` 在 13 项 unittest 全绿时通过；`check` 仅缺评审。若只信门禁与自测，会误以为可交付。
2. **独立评审 red-team** 逐条对照 AC 后发现 **AC-006.2 违反**：`from_json` 对 entry 缺字段/多字段/非对象只抛笼统的 `ledger entry is invalid`，对 entries/budgets 类型错误合并为笼统消息，而 AC 要求**字段特定**错误；测试只断言了通用消息，所以 13/13 通过掩盖了契约偏差。CLI 记录 `verdict=changes-requested, mode=independent`。
3. **对抗评审 scout-superpowers** 独立尝试后确认另一阻断项：设计承诺 README 与 docstring 告知“备注原样导出”的隐私风险，但实际没有 README、docstring 无隐私提示，deep 隐私缓解缺口；同时验证了未知版本、错误类型、预算重放顺序、循环引用隔离、随机往返 300 组与 1500 次变异未发现其他阻断逻辑缺陷。记录 `verdict=changes-requested, mode=adversarial`。
4. Lead 修复：字段特定错误（缺失/多余字段、类型拆分、entry 序号）、规范键空间（拒绝未 trim 分类/预算键，避免归一化静默碰撞）、补充 README 与 docstring 隐私说明及整数上限/大输入边界、扩充测试断言（13 项）；重新 `prove` 得到新指纹 `f273a32a0bcaa36f…`（旧证据与旧评审自动 stale，档案保留）。
5. 两位评审者在**同一新指纹**上重新执行检查/探针后分别记录 `pass`（independent：`Red Team (Independent)`；adversarial：`Superpowers Scout (Adversarial)`）。`check` 变为 `verified`，`archive` 成功；`doctor` 通过。残余风险（重复 JSON 键 last-wins、超大整数上限、深层嵌套、canonical-only 导入更严等）在报告中保留。

**这证明了什么**：本框架把“测试命令跑绿”和“验收正确 + 独立评审”分开了；证据门只能证明前者，独立评审能拦后者，CLI 的 `changes-requested` 与指纹 stale 会真实阻断归档。**这没有证明**：独立评审永远充分、测试 oracle 一定正确、或本框架已达“世界级”；一次有价值的拦截只是一个真实正例。

评审报告（独立撰写，含原始命令、攻击矩阵、逐条 AC 对照与旧判定→新判定）：

- `research/evaluation/ledgerlite-independent-review.md`（red-team）
- `research/evaluation/ledgerlite-adversarial-review.md`（scout-superpowers）
- 归档快照内证据：`examples/ledgerlite/.spechelix/archive/2026-12-25-add-json-export/evidence/reviews/`（首轮 `changes-requested` 与新指纹 `pass` 都保留，旧记录 stale 可审计）。

### 2.2 复跑示例

```powershell
# 在仓库根目录
.\.venv\Scripts\python -m pytest --cov=spechelix --cov-report=term-missing -q
.\.venv\Scripts\ruff.exe check src tests
.\.venv\Scripts\python -m build

cd examples\ledgerlite
python -m unittest discover -s tests -q
..\..\.venv\Scripts\spechelix.exe status
..\..\.venv\Scripts\spechelix.exe doctor
Get-Content .spechelix\specs\ledger\spec.md
# 归档历史：
Get-ChildItem .spechelix\archive | Select-Object Name
```

> 示例前三项变更的评审记录是演示角色名（由示例作者记录），**不**算真实独立证据；示例只有 `add-json-export` 由其他智能体真实评审。归档后从 `.spechelix/archive/` 查看完整工件；`trace` 命令只读活跃变更。

## 3. 红队 H1–H5 的首版自检（待红队独立复评）

| 假设 | 首版证据 | 状态（lead 判断，待 red-team 复核） |
|---|---|---|
| H1 独立门拦住失败/自审/改后证据 | 单测覆盖失败门、作者自审被拒、评审 stale、归档拒绝；LedgerLite 真实事件中测试全绿但 independent/adversarial 仍以 changes-requested 阻断，修复后才通过 | **部分支持**：本地信号真实；但归档不强制重跑门禁、证据可被全权重写，待红队定级 |
| H2 指纹无漏绑、可负担 | 75 项测试含源码/提案/设计/delta/gates 改动 stale、任务勾选不 stale、运行中变更过门失败；小示例毫秒级 | **部分支持**：正确性有测试；大仓库/大输出性能未测；缓存缺失 |
| H3 Brownfield 基线与恢复 | 双变更 stale→rebase/冲突、归档模拟失败回滚、doctor 归档篡改检测均测试；LedgerLite 先有存量代码再规格化 | **部分支持**：并发是同目录/顺序模拟，非多进程压力；无崩溃恢复日志/自动 repair |
| H4 轻路径可用 | 三轨均有端到端测试与示例；light 无 design/评审；CLI 错误带 hint/next；示例 4 个变更均由 CLI 完成归档 | **部分支持**：没有外部新用户盲测；命令数/耗时未做用户研究 |
| H5 首版可交付且不过度宣称 | 75 tests/86.71%/ruff/build/wheel smoke 本地成功；ADR/限制文档明确未达 45 及 v0.1 缺口 | **有证据但非独立**：red-team 首版评审待进行 |

## 4. 首版已确认未关闭的问题（进入迭代候选）

1. **归档信任缺口**：`archive` 只检查已有 fresh 证据，不重新执行门禁命令；若代码未变而证据被本地伪造/测试经过时间后不再可复现，归档可能放过。A 提案与红队 H1 都指向“归档重跑”。（迭代一首选）
2. **TDD 只能靠技能与评审**：无 RED/GREEN 同 oracle 证据或变异探针；LedgerLite 真实事件表明自测可能漏 AC，需要加强评审/反例机制，但不能靠自评。
3. **本地信任边界**：无签名/外部不可抵赖；需 CI 重跑作为组织锚点。
4. **无上游导入器**：D6 仍弱；可做 OpenSpec / Spec Kit 单向导入到 draft。
5. **归档历史查询/撤回/迁移器缺失**；进程锁、断电恢复、性能优化未做。
6. **轨道规则可被作者初始选低**：无程序化风险下限/升级锁。

首版结论：**可运行、测试充分且有一次真实拦错证据的工程基线；不是“已验收通过”或“世界级”**。下一步交 red-team 做独立首版评审，并据此启动迭代一头脑风暴。
