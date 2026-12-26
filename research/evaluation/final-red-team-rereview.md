# SpecHelix v0.4.0 最终重评（对象 05b767d）

日期：2026-12-26｜评审：red-team（独立）｜任务：task-18｜对象：**main commit `05b767d0c7d119d8141b6541c6c67343fb4deb69`**（父 `ce6ae6b`；v0.4.0 最终修复提交）

> ## 结论先行
>
> **通过最终验收（v0.4.0）。** 实现级评分 **A = 74.1 ± 4.5**（R = 76.6，区间 [69.6, 78.6]）；较首版 65.8 净升 **+8.3**，较迭代二 71.2 提升 +2.9；**G1–G5 全部复跑通过**，A≥70 且较首版净升≥8，达到 RUBRIC 的三轮迭代最终目标。
>
> **I10 关闭**：重放第一轮全部反例——新归档只加 `generator_version:"9.9.9"`、只改根相对路径、根相对+`9.9.9`、根相对+`0.3.0`、`0.2.5` 但路径不变、`0.2.0` 但路径不变、非字符串 generator+根相对、两门禁中只有一条路径根相对——全部 `doctor ok=false`。合法真实 v0.2 fixture、独立自建真实 v0.2 归档、真实 v0.3 归档、v0.1 LedgerLite 全部通过；新归档不改写仍通过。**M6 关闭**（`at="not-a-time"`/`"x"` 被拒，合法 ISO 通过）；**M7 校准**（文档/日志为 136 passed、86.64% 并说明 86.6–86.7 波动；独立主套件 136 passed/86.68%，docs 5 passed，总计 141）。旧 B1–B5、I1–I10、findings/deep/retrack/compatibility/v0.1 兼容无回退。
>
> **残余边界**（不阻断验收，须随交付传播）：M4b 的 300 秒时间戳容差；无签名 manifest 的全权重标记边界（同时伪造 `0.2.x` generator + 全部根相对路径的完整旧版形状无法与真实 v0.2 区分，已明确披露）；本地归因身份；无 RED→GREEN/变异探针/oracle 冻结；无自动迁移/importer/UI/离开框架撤回/断电 WAL；仅 Windows+Python 3.12 本地实测、远端 CI 未运行、无外部采用或独立人类审计；不宣称世界级/行业第一。

## 1. 对象、范围与方法

- **对象**：`05b767d`（`fix: require joint legacy markers for v0.2 archives (I10), validate retrack ISO timestamps (M6), document coverage variance and final round-1 verdict`）；父 `ce6ae6b`（已把第一轮 `final-red-team-review.md`/`final-scorecard.json` 入库）。本报告与 `final-rereview-scorecard.json` 为仅新增的两个文件；第一轮 final-* 文件未覆盖，历史报告未改。
- **审阅材料**：`RUBRIC.md` v1.0；v0.4 第一轮 `final-red-team-review.md` 与评分卡；`ce6ae6b..05b767d` 的源码/测试/文档 diff；`docs/iterations/03-result.md`（尤其 §5.2、I10 后续修复、残余边界）、README/CHANGELOG、`docs/releases/0.4.0.md`、`docs/release-evidence.md`、`docs/limitations.md`、`docs/usage.md`、`docs/final-report.md`、`docs/roadmap.md`、`docs/architecture.md`、`CONTRIBUTORS.md`。
- **独立执行**：全部结果由 red-team 在本轮重新运行；探针与构建位于 main 之外 `D:\d盘\spechelix-rereview18\`，使用 `GIT_CEILING_DIRECTORIES=D:\d盘`；真实旧归档由从 `6956e4d`（v0.2.0）与 `784f686`（v0.3.0）导出的旧源码独立生成；未改 main 源码、测试、项目文档或配置。
- **环境**：Windows；CPython 3.12.10；Git 2.55.0.windows.5；项目 `.venv` 为 v0.4.0 可编辑环境。主套件使用仓库外可写 TEMP 隔离运行；docs contract 在无 dist 的干净 `git archive 05b767d` 导出中运行。

## 2. 独立复跑：主套件、docs、ruff、build、wheel、LedgerLite

| # | 检查 | 实际结果 |
|---|---|---|
| 1 | 主套件 `pytest --cov=spechelix --cov-report=term-missing -q --ignore=tests/test_docs_contract.py`（隔离 TEMP=`D:\d盘\spechelix-rereview18\t18` + Git ceiling） | **exit 0；136 项通过**（收集合计：artifacts 9、cli 12、cli_inprocess 8、compatibility_iter3 8、findings_unit 6、integrity_iter2 7、iteration1 18、iteration2 9、iteration3_edges **5**、proof_and_archive 17、reporting 8、service 16、specs 13 = **136**）；**总覆盖率独立实测 86.68%**（门槛 85%）。提交日志 `iteration3-pytest.txt` 为 **136 passed / 86.64%**；文档写明不同运行 86.6–86.7% 小幅波动、以日志运行值为准 → **在披露范围内，M7 校准有效**。 |
| 2 | 干净导出（`git archive 05b767d`，174 文件，无 dist）`pytest tests/test_docs_contract.py -o addopts=-q -q`（PYTHONPATH 指向 clean src） | **exit 0；5 passed**。docs contract 不依赖被忽略的 dist 产物；**136 + 5 = 141 项测试**，与 README L174、release-evidence、03-result 一致。 |
| 3 | `ruff check src tests` | **exit 0；All checks passed!** |
| 4 | 干净导出 `python -m build --outdir <tmp>` | **exit 0**：`spechelix-0.4.0-py3-none-any.whl` **89,287 B**；`spechelix-0.4.0.tar.gz` **136,479 B**。未与 lead 日志逐字节比对/哈希（构建元数据可能差异；不作缺陷）。 |
| 5 | fresh venv 仅装 wheel：`--version` / `init --agent all --json` / `new smoke-change --track light --json` / `doctor --json` | pip 0；`SpecHelix 0.4.0`；init 0（claude,codex,cursor,generic）；new 0；doctor **0 / ok=true / generator_version 0.4.0 / active 1 / compatibility current**。 |
| 6 | LedgerLite：`python -m unittest discover -s tests -q`；`spechelix -C examples/ledgerlite doctor --json` | unittest **exit 0；Ran 13 tests OK**（PowerShell stderr 包装非失败）；doctor **exit 0 / ok=true / 0 active / 4 archived / errors=[] / warnings=[] / compatibility current / archive_policy_versions {"1":4}**；只读（前轮已验证哈希不变，本轮代码路径未变）。 |
| 7 | 变更范围审阅 | `ce6ae6b..05b767d` 源码仅改 `policy.validate_track_history`（ISO 校验）与 `service.doctor` legacy 联合判定；其余为测试、文档、重跑日志。核心门禁/findings/deep/light/B4 并发/归档重跑代码未动，136 主套件全部通过。 |

## 3. I10 重放（第一轮全部反例 + 边界）

独立用 v0.4.0 正常新归档（policy 2、无 generator_version、归档内相对 evidence_path）逐项改 manifest（其余不变），每项后恢复原文再验证 ok=true：

| 场景（第一轮反例） | doctor 结果 | 判定 |
|---|---|---|
| 新归档不改写 | **ok=true**、errors=[]、无 warning | 正常 |
| (a) 只加 `generator_version:"9.9.9"` | **ok=false**：`manifest has invalid field set (unexpected=generator_version)` + 无来源 | 拒，正确 |
| (b) 只改 `evidence_path` 为根相对（无 generator_version） | **ok=false**：`…uses a root-relative evidence_path that is only accepted for legacy v0.2 archives.` | 拒，正确 |
| (c1) 根相对 + `generator_version:"9.9.9"` | **ok=false**：`unexpected=generator_version` + 无来源 | 拒，正确 |
| (c2) 根相对 + `generator_version:"0.3.0"` | **ok=false**：`unexpected=generator_version` + 无来源 | 拒，正确 |
| (d) `generator_version:"0.2.5"` 但路径不变 | **ok=false**：`unexpected=generator_version` + 无来源 | 拒，正确 |
| (补充) `generator_version:"0.2.0"` 但路径不变 | **ok=false**：`unexpected=generator_version` + 无来源 | 拒，正确 |
| (补充) 非字符串 generator（42）+ 根相对 | **ok=false**：`unexpected=generator_version` + 无来源 | 拒，正确 |
| **两门禁**：`0.2.0` + 仅第一条 reverify 路径根相对，第二条仍归档内相对 | **ok=false**：`unexpected=generator_version` + 无来源 | 拒，正确（“全部路径根相对”联合条件生效） |
| **两门禁**：`0.2.0` + 第二条路径错误前缀 | **ok=false**：`unexpected=generator_version` + 无来源 | 拒，正确 |
| **完整旧版形状（披露边界）**：新归档 + `generator_version:"0.2.0"`（或 `"0.2.5"`）+ **全部** reverify 路径根相对且前缀正确 | **ok=true、errors=[]**；1 条 legacy warning：`carries the legacy v0.2 informational generator_version '0.2.0'; it is tolerated for backward compatibility and is not independently verifiable.` | 接受；属已披露全权重标记边界（见下） |

**真实旧归档与正例**：

- `tests/fixtures/v02_archive`：manifest 原值 `generator_version:"0.2.0"`、policy 2、根相对路径；doctor **ok=true、errors=[]**、1 条 legacy warning、compatibility **update-available**、archive_policy_versions `{"2":1}`。
- 独立从 `6956e4d` 导出 v0.2.0 源码、重新生成真实归档（generator 0.2.0、根相对路径）：v0.4 doctor **ok=true、errors=[]**、legacy warning、update-available、policies `{"2":1}`。
- 独立从 `784f686` 导出 v0.3.0 源码生成真实归档（无 generator_version、归档内相对路径）：v0.4 doctor **ok=true、errors=[]、warnings=[]**、update-available、policies `{"2":1}`。
- LedgerLite v0.1 旧归档：doctor **ok=true、errors=[]、warnings=[]、current、policies {"1":4}**；13 项 unittest OK。

**文档残余边界核验**：`03-result.md` L26、`docs/releases/0.4.0.md` L16、`CHANGELOG.md` L9、`docs/limitations.md` L41、`docs/release-evidence.md` L45 均明确写出“manifest 无签名；有全仓写权限并同时伪造 `0.2.x` generator 与**全部**根相对路径的完整旧版形状，无法与真实 v0.2 归档区分；该重标记属已披露的本地完整性/全权伪造边界，不再宣称任何改写下必定拒绝”。本轮实测的完整旧版形状（0.2.0/0.2.5 + 全部根相对）正是该被披露边界，**不再是未披露绕过**；其余仅改单字段、路径或任意/非 0.2 generator 均被拒。I10 关闭。

## 4. M6 / M7 复核

### M6：`retracked.at` 必须为可解析 ISO-8601（关闭）

- `policy.validate_track_history` 现调用 `datetime.fromisoformat(at_value.strip().replace("Z","+00:00"))`；独立复测：
  - `at:"not-a-time"` → `('standard', ["retracked event 'at' must be a valid ISO-8601 timestamp"])`；
  - `at:"x"` → 同一 issue；
  - `at:"2026-12-26T00:00:00Z"`、`at:"2026-12-26T00:00:00+08:00"` → 无 issue（合法通过）；
  - `at:"2026-12-26"`（纯日期）与无时区的 `at:"2026-12-26T00:00:00"` 也被 Python `fromisoformat` 接受——文档写“可解析的 ISO-8601 时间戳”，与实现一致；未要求强制时区/时分秒，属可接受的解析宽松边界（非本轮缺陷）。
- `tests/test_findings_unit.py` 新增两条 `not-a-time`/`x` 反例；`tests/test_iteration2.py` 的合法 retrack 流程通过；CHANGELOG/README/limitations/usage 已同步为“可解析的 ISO-8601 时间戳”。

### M7：覆盖率与测试总数（校准有效）

- 独立主套件：退出 0、**136 passed**、**86.68%**；提交重跑日志：**136 passed、86.64%**；文档写明**运行值 86.64%、不同机器/运行在 86.6%–86.7% 间小幅波动**，并引用第一轮独立实测 86.66–86.70%；独立值 86.68 在披露区间内 → 不再是不精确矛盾。均 ≥85% 门槛。
- docs contract 干净导出 **5 passed**；总计 **141**（README/CHANGELOG/release-evidence/03-result/final-report 一致）；`tests/test_docs_contract.py` 的 `MAIN_TEST_COUNT=136`、`EXPECTED=141` 与日志一致。
- 构建字节数未与 lead 日志逐字节核对（非门槛，未发现文档不一致；仅报告本轮实测 89,287/136,479 B）。

## 5. 旧关闭项/新机制回归

- **136 项主套件全部通过**，含旧 `test_iteration1.py`（18）、`test_iteration2.py`（9）、`test_integrity_iter2.py`（7）、`test_reporting.py`（8）、`test_compatibility_iter3.py`（8）、`test_iteration3_edges.py`（5）等；本轮源码 diff 仅触及 `policy.validate_track_history` 与 `doctor` legacy 联合判定，不触及验证门/并发/发现/轨道核心路径。
- 旧项状态：**B1/B2/B3/B4**（标准报告 skip/zero/篡改、同变更与跨变更并发锁+CAS、归档重跑/回滚、旧 v0.1 归档）无回退；**B5** 原阻断经本轮真实 v0.2/v0.3/v0.1 复验仍关闭；**I1/I2/I3/I4** 无回退；**I5/I5b** 严格 JUnit 及隐藏 testcase 修复保持；**I6** 单字段 tamper 审计保持（真实旧归档兼容、I10 自声明绕过已关闭）；**I7** evidence 计数改 invalid-evidence 保持；**I8** light 只能 ADDED、MODIFIED/REMOVE/sensitive 仍 track-too-low；**I9** 缺 at/reason/空 by 仍拒且新增 ISO 校验；**M4** 600 秒成对篡改仍被检出。
- findings 生命周期/owner/同指纹与手写记录规则、deep 双评审人分离、retrack 只升不降与旧证据 stale、`doctor.compatibility` 只读/current/update-available/unsupported/schema1/3/坏 gates、fresh clone 无空目录、v0.1 示例等既有测试全部纳入 136 主套件并通过；未发现新回归。
- 真实旧归档独立生成的 v0.2/v0.3 见 §3；v0.1 LedgerLite 13 tests/doctor OK 见 §2。

## 6. 残余边界与最终交付建议

**不阻断验收但必须在交付/发布说明中继续保留**：

1. **全权重标记边界**：manifest 无签名；同时伪造 `generator_version:0.2.x` + 全部根相对路径的完整旧版形状会被作为 legacy 接受并 warning，本轮实测 0.2.0/0.2.5 + 全部根相对均 ok=true（已披露）；这属本地完整性/全权伪造威胁模型，不是抗恶意公证。
2. **M4b 时间戳容差**：`archived_at` 与 `performed_at` 成对 +60s 仍在 300s 绑定容差内通过；+600s/-60s 检出；已由 release notes/CHANGELOG/limitations 披露。
3. **身份/评审归因**：findings owner、deep 双评审人、自审 trim/casefold 仅本地归因字符串，同人换名/伪造同名仍可绕；无签名/外部信任锚。
4. **测试有效性**：RED→GREEN 同 oracle、变异探针、oracle 冻结、flaky/未验状态未实现；结构化报告/评审仍不能证明 oracle 正确或断言足够强。
5. **未实现路线图**：自动 schema 迁移器、撤回命令、断电/WAL 恢复、上游 importer/导出、UI、自动语义风险分类、身份签名未实现；ROADMAP/release-evidence/limitations 已如实列出，未计入缺陷。
6. **未验证环境**：仅 Windows + Python 3.12.10 本地实测；Linux/macOS/Python 3.11/3.13、远端 GitHub Actions、真实 OS 级断网、大仓/性能/fuzz/跨主机/NFS/断电未测；不称跨平台全绿或世界级/行业第一。外部采用、第三方审计/独立人类审计尚不存在；本评审为独立智能体复评。
7. **文档状态**：`03-result`/release-evidence/final-report/README 中第一轮“未通过”和最终“待重评”已如实保留；本重评通过后，lead 应按重评报告回填最终验收状态（不要在未回填时声称已通过），并保留旧失败记录。`03-result.md:87` 仍有一句“新格式加 generator_version 仍拒；根相对路径仅 legacy 允许”的简写，但同文件 §2.1 的 I10 后续修复与 L26/limitations/release notes 已完整披露联合条件与全权重标记边界，不构成未披露绕过（建议顺手统一措辞）。

**发布建议**：可据本重评将最终验收结论记为**通过**（v0.4.0，对象 `05b767d`），按 release notes 打 tag/附 wheel 与 sdist 校验和及日志；保持 Windows 3.12 本地证据、不称世界级、不掩盖未实现项与 disclosed 边界。

## 7. 实现级评分（RUBRIC v1.0）

权重：D1 10｜D2 15｜D3 15｜D4 10｜D5 12｜D6 8｜D7 10｜D8 20。E3(e=1.00,u=.15)、E2(.90,.35)、E1(.75,.60)、E0(.50,1.00)。

| 维 | 权重% | s | e | u | 证据级 | 原贡献 | 折后贡献 | 依据 |
|---|---:|---:|---:|---:|---|---:|---:|---|
| D1 意图与变更清晰度 | 10 | **4.0** | .90 | .35 | E2 | 8.0 | 7.2 | v0.4 目标/非目标/三轮记录/发布证据清晰；残余边界与未验证环境如实披露；无外部盲测。 |
| D2 规格↔代码↔测试可追溯性 | 15 | **3.5** | 1.00 | .15 | E3 | 10.5 | 10.5 | trace/check JSON/findings/轨道历史/归档 manifest/真实旧版 fixture 链条保持；无独立反向查询 CLI（既有缺口）。 |
| D3 独立验证强度 | 15 | **4.5** | 1.00 | .15 | E3 | 13.5 | 13.5 | I10 全部反例、真实 v0.2/v0.3/v0.1、M6 ISO、I5b、I8、I9/M4、B1–B5、findings/deep 回归均验证；仍未实现 flaky/未验状态细分、第三方复现（残余）。 |
| D4 开发者体验与认知负担 | 10 | **3.0** | .90 | .35 | E2 | 6.0 | 5.4 | CLI/JSON/人类 doctor compatibility、legacy warning 与升级提示可操作；无外部新用户盲测/命令数耗时；概念仍多。 |
| D5 Brownfield 安全与回滚 | 12 | **4.0** | 1.00 | .15 | E3 | 9.6 | 9.6 | B4 并发 archive 锁+同快照+CAS、B5 真实旧版恢复、I10 联合判定、M4 时间绑定、light 只能 ADDED、归档重跑/回滚/旧 v0.1 兼容均有独立/套件证据；disclosed 全权重标记与 300s 容差；无大改/断电/NFS 压力。 |
| D6 可扩展性与工具中立 | 8 | **2.5** | .90 | .35 | E2 | 4.0 | 3.6 | 标准库运行时、开放文本格式、无网络/LLM；无 importer/SDK/跨 OS 实测。 |
| D7 可维护性与治理 | 10 | **3.5** | .90 | .35 | E2 | 7.0 | 6.3 | v0.4 版本/ADR/真实旧 fixture/docs contract/141 tests/兼容只读体检/发布证据齐备；无自动 schema 迁移器，M4b 容差、全权重写与本地身份边界保留；远端 CI 未跑。 |
| D8 落地证据与演进性 | 20 | **4.5** | 1.00 | .15 | E3 | 18.0 | 18.0 | 三轮证据驱动：红队每轮发现→修复→复测；136 主套件（独立 86.68%）+5 docs、ruff、clean build、fresh venv wheel smoke、LedgerLite 13 tests/doctor；历史未通过与 disclosed 残余保留；无外部采用/第三方审计/RED 变异/跨平台压力，未给 5。 |
| **合计** | **100** | — | — | — | — | **R=76.6** | **A=74.1** | **U=4.52；A±U = 74.1 ± 4.5；区间 [69.6, 78.6]** |

`R=76.6`；`A=74.1`；`U=4.52`。A 较首版 65.8 **+8.3**；A≥70 且净升≥8，数值达到最终目标；所有硬门槛通过。

## 8. 硬门槛 G1–G5（最终重评）

| 门槛 | 判定 | 证据/原因 |
|---|---|---|
| **G1 单一权威源与状态机** | **通过** | `.spechelix` 单一权威；证据/评审/findings/轨道/归档由同一状态机派生；真实 v0.1/v0.2/v0.3 归档兼容；I10 修复；无第二数据库/双写。 |
| **G2 独立验证闭环** | **通过** | 标准报告/真实 pytest JUnit/多 suite 通过；I5b 隐藏 testcase 全拒；I7 evidence 重解析 invalid-evidence；I8 light 只能 ADDED（语义反转/纯文案 MODIFIED 均拒、ADDED 通过）；B1–B4/findings/deep 回归套件通过；I10 是 doctor 归档兼容审计，已关闭。残余为已披露本地身份/全权重写/无 flaky，不阻断。 |
| **G3 离线核心与零锁定** | **通过** | 标准库运行时；AST 前轮全标准库（本轮 diff 仅标准库 datetime/re），无网络/LLM/第三方运行时；开放 Markdown/JSON/XML；未做 OS 级防火墙实测（不称外部认证）。 |
| **G4 变更不破坏** | **通过** | B4 并发 archive 互斥/快照/CAS 与输家恢复保持；B5 真实 v0.2/v0.3/v0.1 归档恢复；I10 联合 legacy 判定拒仅改字段/仅改路径/任意 generator/0.2.x 但路径不变/两门禁仅一条路径；M4 600s 成对篡改检出；I8 收紧 light；回滚/重跑/遗留锁/旧 v0.1 兼容保持。 |
| **G5 诚实与合规** | **通过** | I10 单字段/根相对/任意 generator 反例已拒；docs（03-result L26、release notes L16、CHANGELOG L9、limitations L41、release-evidence L45）准确披露“完整旧版形状（0.2.x+全部根相对）无法与真实旧归档区分、属全权重写边界”；不再宣称任何改写必定拒绝；M6 ISO 与 M7 运行波动已校准；历史未通过、未实现路线图、未验证环境与无世界级自封均保留。 |

**汇总：G1–G5 全部通过 → 通过最终验收（v0.4.0，对象 `05b767d`）。** A=74.1±4.5，达到 A≥70 且较首版 +8.3。

## 9. H1–H5 最终判定

| 假设 | 判定 | 证据 |
|---|---|---|
| **H1 独立门拦住失败/伪完成/自审/改后旧证据** | **基本成立** | 标准报告/真实 JUnit/I5b 隐藏 testcase 全拒；I8 light 只能 ADDED；I7 evidence 重解析；findings owner/跨指纹、deep 分离、自审变体、归档重跑；B1–B4 无回退。残余：本地归因/全权重写、无 flaky。 |
| **H2 指纹无漏绑、不过度误伤、成本可接受** | **部分成立** | 真实 v0.2/v0.3/v0.1 归档兼容；v0.4 新归档与旧活跃/评审兼容；B4 并发安全；未做大仓/多语言/增量缓存/跨平台基准。 |
| **H3 Brownfield 基线与失败恢复** | **基本成立** | B4 并发锁+同快照+CAS 无回退；B5 真实旧归档恢复；I10 联合 legacy 判定关闭；M4 时间绑定；归档重跑/回滚/旧 v0.1 兼容保持；残余为 disclosed 全权重写、300s 容差、无大改/断电/NFS 压力。 |
| **H4 轻路径可用且独立评审现实可行** | **部分成立** | light 仅 ADDED、findings/deep/retrack/compatibility 错误提示与 JSON 可用；无外部新用户盲测/命令数耗时；单评审人无法 deep（已披露）。 |
| **H5 首版/最终可交付且不过度宣称** | **成立（有限外部证据）** | 141 项测试（136 独立/86.68%、5 docs clean export）、ruff、clean build、fresh venv wheel、LedgerLite 13 tests/doctor、真实 v0.2/v0.3/v0.1 旧归档独立验证；I10/M6/M7 关闭；文档保留历史未通过与残余边界、未自封世界级；外部采用/独立人类审计/远端 CI 仍未验证（已披露）。 |

## 10. 最终认定与交付

- **最终验收结论：通过（v0.4.0，对象 `05b767d` / 父 `ce6ae6b`）**。G1–G5 全部通过；A=74.1±4.5（R=76.6，区间 [69.6,78.6]）；较首版 +8.3，达到 A≥70 与净升≥8。
- **已关闭关键项**：I10、M6、M7（含校准）；B5/I5b/I8/I9/M4 原关闭项保持；旧 B1–B5、I1–I10、findings/deep/retrack/compatibility/v0.1 兼容无回退。
- **残余边界**：见 §6（M4b 300s 容差、无签名全权重标记、本地归因、无 RED/变异/oracle、未实现迁移/importer/UI/撤回/WAL、仅 Windows 3.12 本地实测、远端 CI 未运行、无外部采用/第三方或人类审计）。
- **交付文件**：`research/evaluation/final-red-team-rereview.md` 与 `research/evaluation/final-rereview-scorecard.json`（仅新增本两文件；第一轮 `final-red-team-review.md`/`final-scorecard.json` 未覆盖；未改 main 其他文件；临时目录已清理）。
- **机器可读索引**：`final-rereview-scorecard.json` 含 commit、每维 s/e/u、R/A/U、G1–G5、H1–H5、I10/M6/M7 重放、真实旧归档、残余边界、命令/探针与最终判定。
