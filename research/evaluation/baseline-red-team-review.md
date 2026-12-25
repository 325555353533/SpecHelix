# SpecHelix v0.1.0 首版独立评审与复评打分

日期：2026-12-25｜评审：red-team（独立）｜任务：task-14｜对象：**commit `4cb013c19c0483d81b261062305cd0898624bcd8`**（v0.1.0）

> ## 结论先行
>
> **未通过首版验收。** 证据折后分 **A = 65.8 ± 4.5**（R = 68.2，区间 [61.3, 70.3]）**达到了 A≥60 的数值线**；但预先登记的硬门槛 **G2 独立验证闭环、G4 变更不破坏未通过**（G1、G3、G5 通过）。按 `RUBRIC.md` §5.4“门槛全过且 A≥60”，**本轮判定：未通过（首版验收不通过）**，不是“通过”、不是“可发布/可交付验收”。H1–H5 均只能判“部分成立”，详见 §6。
>
> 阻断级发现：① **全部测试被 skip 的门禁仍被记为 passed，change 可达 verified 并成功 archive**（G2）；② **同一变更并发写 tasks/gates 会丢更新并报 PermissionError**（G4）；③ **archive 不重跑门禁，旧证据可直接归档**（已知缺口，H1/G2 的信任缺口）。迭代一最优先修复项见 §8。

## 1. 范围、独立性与方法

- **对象**：commit `4cb013c` 的 v0.1.0 实现、测试、示例、CI 配置与文档。`git diff HEAD` 为空（仅 `docs/iterations/` 是评审期间其他成员新增的未跟踪目录，**不属于该 commit，未纳入评审与证据**）。
- **阅读**：`team/BRIEF.md`、`docs/decisions/0001-select-spec-contract-pipeline.md`、`research/evaluation/RUBRIC.md`（v1.0）、`research/evaluation/baseline-evidence.md`、`docs/limitations.md`、`README.md`、`CHANGELOG.md`、`docs/usage.md`、`docs/architecture.md` 相关章节、`.github/workflows/ci.yml`、`pyproject.toml`；`src/spechelix/*.py`、`tests/*.py`、`examples/ledgerlite/`。
- **独立复跑**：不采信 `baseline-evidence.md` 的结论；独立执行 pytest/ruff/build/wheel smoke/示例与自写探针。探针工作区位于仓库外临时目录 `D:\d盘\rt-tmp\rt14\`（用独立构造的 proposal/design/delta/tasks/gates，不依赖现有测试夹具）。
- **不修改**：本评审未修改 `src/`、`examples/`、`tests/`、`docs/`、配置或其他人的文件；只写本报告与 `baseline-scorecard.json`。临时目录评审后删除。
- **环境**：Windows；Python 3.12.10；Git 2.55.0.windows.5；仓库 `.venv`（已安装可编辑包）；`spechelix` 不在 PATH，使用 `.venv\Scripts\spechelix.exe` 或等价 `python -m spechelix`。

## 2. 实际命令与结果

### 2.1 质量门、构建、安装与示例

| # | 检查 | 实际结果 |
|---|---|---|
| 1 | `python -m pytest --cov=spechelix --cov-report=term-missing -q`（仓库根，默认环境） | **exit 1**：3 failed、coverage **85.71%**。失败：`test_artifacts.py::test_fingerprint_changes_with_inputs_and_ignores_spechelix_and_task_boxes`、`test_proof_and_archive.py::test_proof_becomes_stale_after_artifacts_or_source_change`、`test_proof_and_archive.py::test_proof_fails_when_gate_mutates_workspace_and_when_it_times_out`。根因见 I4。 |
| 2 | 同一条命令，设 `TEMP=TMP=D:\d盘\rt-tmp`（仓库外可写目录） | **exit 0**：**75 项通过**（收集计数 9+12+8+17+16+13=75），总覆盖率 **86.71%**（门槛 85%）。与 `baseline-evidence.md` 的 75/86.71 一致，但**需此隔离条件**。 |
| 3 | `ruff check src tests` | **exit 0**：`All checks passed!` |
| 4 | `git archive HEAD` 导出 clean 源码树 → `python -m build --outdir <tmp>` | **exit 0**：生成 `spechelix-0.1.0-py3-none-any.whl`（59,656 B，SHA256 前缀 `610212B9DC716BB5…`）与 `spechelix-0.1.0.tar.gz`（78,296 B，前缀 `B8EF5EBBAE8CA831…`）。 |
| 5 | 新建 clean venv，`pip install --no-deps` 安装上述 wheel → `spechelix --version` → `init --agent all --json` → `new smoke-change --track light --author "Smoke Author" --json` → `doctor --json` | pip exit 0；version = `SpecHelix 0.1.0`；init exit 0 且 `ok=true`，adapters `[claude,codex,cursor,generic]`；`new` 成功创建（doctor 报 `active_changes=1`）；doctor **exit 0 / ok=true**。确认 wheel 带齐 skill/templates/adapters。 |
| 6 | `examples/ledgerlite`：`python -m unittest discover -s tests -q`；`spechelix doctor --json`；`spechelix status` | unittest **exit 0**（Ran 13 tests，OK）；doctor **ok=true**（active 0、archived 4、errors []、warnings []）；status 报 1 capability、0 active、4 archived。 |
| 7 | AST 导入扫描 + 阻止 socket 的离线全流程 smoke | 源码 13 个模块的绝对导入全部为标准库，无第三方/网络库；用 `sitecustomize` 阻断 `socket.connect`/`create_connection` 后，`init→new→prove→check→review→archive→doctor` 全流程成功（verify=true、archive_ok=true、doctor_ok=true）。**不是 OS 防火墙级断网测试**。 |

`baseline-evidence.md` 中“75 passed / 86.71% / ruff / build / wheel smoke / 示例”的数字在控制 pytest 临时目录后均可复现；**原始默认环境的第一跑并不通过**，这一点原证据未披露（I4）。

### 2.2 独立负例/边界探针（自写工作区，非现有测试复述）

| ID | 注入/操作 | 实际结果 |
|---|---|---|
| P1 | 门禁脚本 `sys.exit(3)`；`prove` → `check` → `archive` | prove passed=false、exit=3；check verified=false、gate_state=failed、错误码含 `gate-failed`；archive 抛 `ArchiveBlockedError`（exit 1），规范文件未创建。**符合预期** |
| P2 | 作者 `Alice`：CLI 记自审（Alice / alice / " Alice "）；再手写 review 文件 reviewer 为 `Alice`；再改为 `alice` | CLI 三变体均拒绝（exit 2）；手写 `Alice` 得 `self-review-not-allowed`、未 verified；**手写 `alice` 时 check.verified=true、errors=[]**（I1） |
| P3 | 完整验证后把 `app.py` 从 `VALUE=1` 改 `VALUE=2` | verified true→false；gate stale、`evidence-stale`、`review-required`；archive exit 1；重跑 prove 后仍需新评审，Bob 重新 review 后 verified=true。**符合预期** |
| P4 | 门禁运行中写 `mutated.txt` 后 exit 0；另测 `time.sleep(8)` + `prove(timeout=1)` | 工作区变动：prove passed=false（exit=0 但 `fingerprint_changed=true`、detail `workspace changed while the gate ran`），check gate stale，archive 被拒。超时：timed_out=true、exit=null、gate failed；**但 elapsed≈11.2s（timeout=1）**（I3） |
| P5 | verified 后 monkeypatch `service.write_json` 在写 `manifest.json` 时抛 `OSError("simulated disk full")` → archive | 抛 `Archive failed and was rolled back: simulated disk full`（exit 1）；新规范被移除、active change 保留、archive 为空；重试归档成功、doctor ok。**受控异常回滚符合预期** |
| P6 | archive 后：篡改归档 `proposal.md`；恢复；篡改 `manifest.json` 的 `title`/`specs_after`/`policy_version`（仍是合法 JSON）；再恢复并把规范主文件追加一个语法合法的 requirement | 归档文件改动：doctor ok=false（`integrity check failed (modified=['proposal.md'])`）✓；**manifest 元数据篡改：doctor ok=true、errors=[]**；**archive 后把规范主文件改成另一份合法规范：doctor ok=true、errors=[]**（I2） |
| P7 | 门禁每跑一次把外部计数器 +1，第 2 次起 exit 1；prove 首次通过后 archive | prove 后 counter=1；**archive 成功且 counter 仍为 1**；手工再跑同一门禁 exit 1。确认 archive 不重跑门禁（B3） |
| P8 | 两个相同初始文件、不同路径的独立工作区分别 prove | prove 前指纹 digest 相等、code_digest 相等、file_count 均为 2；两者均 verified=true。**基础可复现性通过** |
| P9 | 门禁是 `unittest` 类，唯一测试用 `@unittest.skip("not implemented")`；门禁 exit 0，stderr 输出 `OK (skipped=1)` | prove passed=true、exit 0、evidence stderr 含 `OK (skipped=1)`；加一位非作者 review 后 **check.verified=true、errors=[]；archive 成功**（B1，阻断） |
| P10 | 40 个任务，40 个线程各自 `SpecHelix.load(root).set_task('chg', Txxx, done=True)`，4 次试验 | 4 次实际完成数：**1、1、3、1 / 40**（丢失 37–39 个更新）；每次 27–32 个线程报 `PermissionError [WinError 5]`（任务文件 os.replace 竞争）；一次简单操作即产生数据丢失与错误（B2，阻断） |
| P11 | 独立构造的 verified change 调 `svc.trace('chg')` | 返回 FR-001→AC-001.1→gate tests passed、review Bob fresh pass、issues=0、change verified=true。正向链可核验；反向查询只能读 JSON/文件，CLI 无按 AC/evidence 的反向命令。 |

## 3. 实现级评分（RUBRIC v1.0）

权重沿用预注册：D1 10｜D2 15｜D3 15｜D4 10｜D5 12｜D6 8｜D7 10｜D8 20。
证据等级：`E3` 独立复跑（e=1.00, u=.15）；`E2` 可核验工件（e=.90, u=.35）；`E1` 自述（.75/.60）；`E0` 无据（.50/1.00）。`R=20Σ(w/100·s)`；`A=20Σ(w/100·s·e)`；`U=20Σ(w/100·u)`。

| 维 | 权重% | s | e | u | 证据级 | 折后贡献 | 关键依据与扣分 |
|---|---:|---:|---:|---:|---|---:|---|
| D1 意图与变更清晰度 | 10 | **4.0** | .90 | .35 | E2 | 7.20 | README/usage/architecture/ADR 完整；五案选择与被否方案记录；LedgerLite 真实变更前/后工件与证据位置可读（陌生读者如红队能复述）。扣分：无用户理解测试；README/limitations 提前声称“三轮迭代过程”未发生。 |
| D2 规格↔代码↔测试可追溯性 | 15 | **3.5** | 1.00 | .15 | E3 | 10.50 | 稳定 FR/AC、tasks 引用、gates→AC、trace 正向链、覆盖表、跨能力 ID 唯一、archive manifest 实跑通过（P11、LedgerLite）。扣分：反向查询只能读 JSON/文件，无按 AC/证据的反向 CLI；归档后 trace 只读文件；无孤儿 evidence 检查。 |
| D3 独立验证强度 | 15 | **3.5** | 1.00 | .15 | E3 | 10.50 | 非 LLM 门、退出码/超时/指纹绑定、非作者评审、latest 裁决阻断、自审拒收、失败/stale 负例均经独立复跑（P1/P3/P4）。扣分：**skip 不单列，全 skip 仍 verified/archive（B1）**；archive 不重跑（B3）；本地证据/评审可改写；无 RED/变异探针。 |
| D4 开发者体验与认知负担 | 10 | **3.0** | .90 | .35 | E2 | 5.40 | 12 条命令均有 --json/help；`next`/hint 可行动；三轨共享底座；CLI 实跑、wheel smoke 正常。扣分：无外部用户盲测/耗时数据；light 仍需 proposal/delta/tasks/gates+prove/task/archive；概念/文档量偏大。 |
| D5 Brownfield 安全与回滚 | 12 | **3.0** | 1.00 | .15 | E3 | 7.20 | 创建时记基线；并发规范变更→baseline-stale→`rebase --reason`；delta 冲突拒绝；受控异常归档回滚（P5）与重试成功。扣分：**同变更并发写 tasks/gates 丢更新/PermissionError（B2）**；崩溃窗口无 WAL/repair；无需求语义 revert；未在含隐式不变量的真实遗留大仓演练；manifest 元数据/规范漂移不可检（I2）。 |
| D6 可扩展性与工具中立 | 8 | **2.5** | .90 | .35 | E2 | 3.60 | AST 扫描仅标准库；socket 阻断离线全流程通过；开放 Markdown/JSON；skill + 多宿主薄适配；无模型/IDE 强绑定。扣分：无上游导入/导出器；无正式扩展 SDK/插件边界（改内核需改源码）；跨执行者/跨 OS 未实测。 |
| D7 可维护性与治理 | 10 | **3.0** | .90 | .35 | E2 | 5.40 | 75 测试/86.71%/ruff/build 可复现；CI 配置覆盖 Windows/Ubuntu×3.11–3.13（未远端运行）；ADR、schema_version、doctor、确定性哈希、单状态机；源码结构清晰。扣分：无 schema 迁移器/弃用演练；无进程锁/崩溃日志；无真实升级/损坏演练；测试 hermeticity 不足（I4）。 |
| D8 落地证据与演进性 | 20 | **4.0** | 1.00 | .15 | E3 | 16.00 | 可运行 CLI、真实 LedgerLite 四次归档（含一次真实 changes-requested→修复→复审拦截）、75 测试、build/wheel 安装 smoke、离线 smoke、独立负例复跑、确定性指纹（P8）与诚实边界文档。扣分：尚无三轮迭代（anchor 5 未达）；无外部用户/团队采用；仅 Windows+Python3.12 实测；残余阻断缺陷使“可验收”不成立。 |
| **合计** | **100** | — | — | — | — | **A=65.80** | **R=68.20；U=4.52；A±U = 65.8 ± 4.5；区间 [61.3, 70.3]** |

数值门：`A=65.8 ≥ 60` **达到**；硬门槛未全过，因此按预注册规则 **未通过**。U 用 E2/E3 半宽加权；未包含评审者间差异（单名红队）。

## 4. 硬门槛 G1–G5 复跑结果

| 门槛 | 判定 | 实际证据与未过原因 |
|---|---|---|
| **G1 单一权威源与状态机** | **通过** | `.spechelix/` 单一工作区；规范、变更、证据、评审、归档都在仓库内；阶段由 evaluate 从工件派生，任务/证据无可手写“完成”状态；独立全流程与 trace P11 证实。限制：作者/Agent 手改文件仍可能绕流程（本地信任边界，已在 limitations 披露）；不是双库/双写。 |
| **G2 独立验证闭环** | **未通过** | 正面：非 LLM 门、证据绑指纹、失败/超时/运行中变更阻断、非作者评审、自审拒收与 stale 均复跑成功（P1/P3/P4）。**未过：`通过/失败/跳过/未验分开`未实现**——P9 的全 skip unittest 门禁 exit 0 → `prove.passed=true` → 非作者 review 后 `verified=true` → archive 成功；框架无 skip/未验状态。另 archive 不重跑（P7），本地证据/评审可手改重算（文档已承认），手写 review 大小写变体可绕自审（P2）。因此 G2 不能通过。 |
| **G3 离线核心与零锁定** | **通过** | 运行时依赖 `[]`；AST 扫描无第三方/网络导入；socket 阻断下完整 standard 流程成功（verify+archive+doctor）；产物为开放 Markdown/JSON；无模型/API key 要求。说明：未做 OS 防火墙/真实断网；不把本地证据称为抗恶意公证。 |
| **G4 变更不破坏** | **未通过** | 正面：基线哈希→baseline-stale→显式 rebase；delta 冲突拒绝；受控异常归档回滚并恢复 active（P5）；第二次归档成功、doctor ok。**未过：并发写不静默覆盖且可恢复不成立**——P10 实际并发 `set_task` 40 线程×4 次，丢失 37–39 个任务勾选，27–32 线程 `PermissionError`；source `set_task` 无锁读-改-写；`docs/limitations.md` L14/architecture L196 自认同一变更并发写可能后写覆盖；archive 在两次 `os.replace` 间强杀也无 WAL/自动修复（L15）。 |
| **G5 诚实与合规** | **通过（需文字更正）** | 无把未验证说成已验证、无伪造测试/证据、无自封“世界级/行业第一”；limitations 明确列举不能证明什么、无外部采用；许可 MIT，NOTICE 说明上游仅启发、不冒充官方。次要表述偏差（“三轮迭代过程”在迭代前写为已完成；doctor 完整性范围表述过宽）需修正，但不构成虚假证据或合规失败。 |

**汇总：G1/G3/G5 通过，G2/G4 未通过 → 首版验收不通过。** 数值分 A 已达到 60，不能抵消硬门槛失败。

## 5. 缺陷清单（按严重度，附复现）

### 阻断（Blocking）

**B1｜G2：全部测试被跳过的门禁仍被判 passed 并成功 archive（skip 没有被单列）**

- 证据：`src/spechelix/service.py` L491–514 只按 `returncode == 0 and not timed_out and not fingerprint_changed` 判 passed；`src/spechelix/evaluation.py` L746–748 只接受 evidence 的 `passed/exit_code/timed_out/fingerprint_changed`，不解析测试跳过；gate 状态只有 passed/failed/stale/missing/invalid/未覆盖，无 skip/未验。
- 复现（自写工作区，非现有测试）：门禁 `gate.py` 定义 `unittest.TestCase`，唯一测试 `@unittest.skip("not implemented")`；直接运行 exit 0 且 stderr `OK (skipped=1)`。`svc.prove('chg')` → `passed=True, exit=0`；`set_task`、非作者 `record_review(mode=independent, verdict=pass)` → `check.verified=True, errors=[]`；`svc.archive('chg')` 成功后归档出现。**即该变更零测试执行却通过 deep 之前的全部门（standard）并归档成功**。
- 期望：skip/未验不得计 passed；至少 standard/deep 的 gate 结果要可机器判定 skipped，并在 `check`/`archive` 阶段阻断；为全 skip/部分 skip 建负例。
- 修复方向：定义 gate 的结构化结果契约（如要求输出 JUnit XML/JSON 或在 gates.json 声明 result parser），对 skip 计数或“未运行任何测试”显式标 skipped/unverified 并阻断；禁止仅凭 exit 0 宣称测试覆盖。不得只靠文档提醒。

**B2｜G4：同一变更并发 `set_task` 丢更新并大量 PermissionError**

- 证据：`src/spechelix/service.py` L296–305 `set_task` 读取 `tasks.md` → 修改 → `atomic_write_text`，全过程无锁/无版本比较/无 CAS；`docs/limitations.md` L14、`docs/architecture.md` L196 自认同变更并发写 tasks/gates 无锁，可能后写覆盖。
- 复现（自写，真实多线程无 monkeypatch）：light 工作区 `tasks.md` 含 T001–T040；40 个线程各自 `SpecHelix.load(root).set_task('chg', 'Txxx', done=True)`。4 次试验实际勾选数 **1、1、3、1 / 40**（丢失 37–39），每次 **27–32 个线程 `PermissionError [WinError 5]`**（`os.replace` 与并发读/写竞争）。即使只看丢失的 37 个，已违反 G4“不静默覆盖”；文档披露不等于门槛满足。
- 期望：并发写同一变更工件不得静默丢更新；应明确成功/冲突（错误码/重试），并能恢复。
- 修复方向：为每个 change 的读-改-写（tasks、gates，以及归档/评审等）加 OS 级排他锁或 CAS 版本检查（冲突返回非零错误+hint）；archive 与写操作共用锁；对并发失败提供可恢复语义；补多进程/多线程负例。长期加 journal/`doctor --repair` 解决归档崩溃窗口。

**B3｜archive 不重跑门禁，只信已通过的历史证据（已披露的已知高风险缺口）**

- 证据：`src/spechelix/service.py` L579–586 的 `archive` 只 `evaluate_change` 并检查 `can_archive`，无命令重跑；`docs/limitations.md` L23、`docs/decisions/0001...` L46 自认该缺口，列为迭代一首要候选。
- 复现 P7：门禁每执行一次把仓库外计数器 +1，第 2 次起 exit 1。`prove` 首次通过（counter=1）、非作者 review 后 `archive` 成功，**counter 仍为 1**；随后手工再运行同一门禁 exit 1。说明归档时没有在当前树重跑命令。
- 影响：门禁结果若为 flaky/时间相关/被本地篡改，`archive` 都接受旧证据；H1“独立门拦住失败/伪完成”不完整。修复方向：`archive` 在写规范前持锁重算指纹并重跑所有 gate（或至少可配置强制重跑），任一步失败/运行中变化即拒绝且规范字节不变；red-team 将复测“证据伪 passed、命令实退 1 → 必须拒归档”。

### 重要（Important）

**I1｜自审绕过：读路径按字符串精确比较，大小写变体手写 review 被当成独立评审**

- 证据：`service.record_review` L325 写入时 `casefold()` 拒绝同名（CLI 正确：我们测 `Alice`/`alice`/`" Alice "` 都 exit 2）；但 `evaluation.py` L529、L541 仅 `review.reviewer == manifest.author` / `!=`。`docs/architecture.md` L144 声称“评审人同名（大小写不敏感）被拒”。P2：作者 `Alice`，手工写 `reviewer:"alice"` 的合法 review JSON（当前指纹）→ `check.verified=true`、errors=[]；`reviewer:"Alice"` 才被拒。
- 修复：读路径统一 `strip().casefold()` 同时用于 self-review 检出与“非作者”资格；补手写大小写/空白变体测试；文档明确本地手改文件的威胁边界。

**I2｜doctor 只校验归档 artifacts；manifest 元数据与规范主文件相对 archive 的漂移不检出**

- 证据：`service.doctor` L819–835 只比较 `artifacts` 哈希（`manifest.json` 被排除）；L762–776 只校验 canonical 语法/ID；无规范与 archive `specs_after` 对照。P6：把归档 manifest 的 `title` 改为 "Tampered title"、`specs_after` 改为全零哈希、`policy_version=999`（合法 JSON）→ doctor `ok=true, errors=[]`；archive 后把规范主文件追加一个语法合法的 requirement → doctor 仍 `ok=true`。`README.md` L37/L91 的“doctor 检测归档被篡改/缺失”容易被读成全量；limitations L40 实际限定为 artifact 哈希。
- 修复：或（a）给 manifest 元数据加独立完整性锚（如把 manifest 摘要写入受保护记录/前向哈希链；至少使 `evidence_digest`、`specs_after` 可被验证），并让 doctor 对照规范与最后一次归档（考虑后续合法归档链）；或（b）把 README/usage 的宣称精确缩到“artifact 内容哈希（不含 manifest 元数据与规范漂移）”。短期至少改文案并在 README 标明限制。

**I3｜Windows 下 timeout 不终止子进程树，返回被拖长（timeout=1、sleep 8 → 约 11.2s）**

- 证据：`service._prove_one` L491–507 使用 `subprocess.run(shell=True, timeout=timeout)`；超时只触发外层异常，子 Python 仍占用管道，等待其结束。P4b：`gate.py` `time.sleep(8)`，`prove(timeout=1)` 实测 elapsed≈**11.2s**，最终 `timed_out=true, exit=null, passed=false`；`docs/limitations.md` L38 只说“终止子进程树在部分平台可能不完整，只保证超时返回与失败证据”，但未说明返回可能被拖到子进程自然结束，影响迭代可用性与资源。
- 修复：在 Windows 用 Job Object/进程组终止整个子进程树（POSIX 用 start_new_session+killpg），并设硬截止；至少将“超时返回时延不保证”写入文档与测试；测试目前 sleep 5 + timeout 1 也让整套测试显著变慢。

**I4｜测试套件不 hermetic：默认环境 pytest 临时目录落在父 Git 忽略目录时 3 项失败（75→72、86.71→85.71）**

- 观察（§2 #1/#2）：在本评审环境 `TEMP/TMP` 不可写，`tempfile.gettempdir()` 回退到 `D:\d盘`；从仓库根运行 pytest 时临时工作区落进 `D:\d盘\spechelix\pytest-of-13693`，被仓库 `.gitignore` 的 `pytest-of-*/` 匹配。`_is_git_repo(temp_repo)` 因父仓库而为 true，`git ls-files --cached --others --exclude-standard` 看不到被忽略的临时文件 → 新建 `app.py/src.py/mutated.txt` 不改变指纹，三个相关测试失败；coverage 降为 85.71%（仍过 85 门槛但测试结果错）。把 `TEMP/TMP` 指向仓库外可写目录后 75/75 通过、86.71%。
- 定位：`tests/conftest.py` 的 `svc` 用 pytest `tmp_path`，未隔离外层 git/忽略规则；`src/spechelix/fingerprint.py` L103–117 的 git 感知列表按 `--exclude-standard` 过滤。
- 修复：测试启动时强制 `--basetemp` 到仓库外（或在 conftest 为每个临时仓库 `.gitignore` 不忽略测试文件/初始化独立 git/禁用 git 探测），并补充“父仓库忽略目录中的临时项目”回归；README/实测记录写明该运行条件。产品侧应在 docs 说明：位于父仓库的 SpecHelix 子项目若被父 `.gitignore` 忽略，指纹会漏掉这些文件（属于 H2 边界）。

### 次要（Minor）

**M1｜文档提前声称“三轮迭代过程”已完成，且存在占位文本**

- `README.md` L13 把“可运行、可审计、有严格测试与**三轮迭代过程**”作为当前首版定位；`docs/limitations.md` L52 也称本交付为“首版及三轮改进过程”。截至该 commit 尚无迭代记录（`docs/iterations/` 不在 commit 内），只有后续计划；`README.md` L123 的证据列还留有 `（待填/见文件）` 占位。应在迭代开始前把表述改为“将完成/进行中”，完成后补实际记录再改回；避免 G5 的诚实性被文字透支。

## 6. H1–H5 判定

| 假设 | 判定 | 本首版证据 | 不成立/未验部分 |
|---|---|---|---|
| **H1 独立门真能拦住失败、伪完成、自审与改后旧证据** | **部分成立（未完全成立）** | P1 失败门 gate-failed+archive 拒绝；P3 改源码→evidence/review stale、重跑重审才 verified；P4 运行中改工作区→passed false；CLI 自审拒收；LedgerLite 一次真实 changes-requested 拦截。 | **B1 skip 全通过**、**B3 archive 不重跑**、I1 手写小写自审变体通过、本地证据可重写（威胁模型外但已影响“不可伪完成”的强读法）。 |
| **H2 输入指纹无漏绑、不过度误伤、成本可接受** | **部分成立（小仓库正确性成立）** | P3/P4 表明源码/规格/提案/设计/门禁变更会使证据 stale，运行中变化失败；任务勾选与 evidence 不误伤；P8 两个相同工作区指纹相同；Red-team 实测小示例毫秒级。 | Git 忽略规则会漏掉被父仓库忽略的源文件（I4 根因）；未做大型/多语言仓库基准、缓存/增量、二进制大文件成本；任务勾选排除是设计选择（review 也随之不失效，需靠 review 覆盖 task 完成语义）。 |
| **H3 Brownfield 基线与失败恢复成立** | **部分成立** | 规范基线哈希、两变更 stale→rebase/冲突测试通过；P5 注入 manifest 写失败回滚规范与目录、重试成功；P6 归档 artifact 篡改检出；LedgerLite 真实 Brownfield 4 变更归档。 | **P10 同变更并发写丢更新/PermissionError**（B2）；无崩溃 WAL/自动 repair（limitations L15 承认可能半完成）；I2 manifest 元数据/规范漂移不检；未做多进程/NFS/断电与真实遗留隐式不变量仓库。 |
| **H4 轻路径可用且独立评审现实可行** | **部分成立（有 1 个真实先例）** | 三轨端到端测试与 ledgerlite 归档；light 无 design/review；`next`/错误 hint 可操作；真实 LedgerLite deep 独立+对抗评审 → changes-requested → 修复 → pass 的完整先例（本报告与上一任务）。 | 无外部新用户盲测/命令数/耗时数据；light 仍需 4 个工件+prove/task/archive；CLI 12 命令/三轨概念学习成本；未测多成员团队评审等待与可用性。 |
| **H5 首版可交付且不过度宣称** | **部分成立（工程证据较扎实，文字有越界）** | 75 tests/86.71%、ruff、build、wheel 新 venv 安装 smoke、离线 smoke、LedgerLite 13 tests/doctor/4 archives 独立复现；limitations 明确“不是世界级/未达 45/不能证明测试有效”；无自封第一。 | 首跑默认环境 pytest 3 failed（I4）；“三轮迭代过程”提前写入 README/limitations（M1）；doctor 校验范围表述过宽（I2）；未跑远端 CI、仅 Windows+3.12 实测；A≥60 但两硬门槛未过，不能称验收通过。 |

## 7. 对宣称的审查（G5/反夸大）

| 宣称 / 位置 | 核验结果 | 判定 |
|---|---|---|
| “可运行、可审计、有严格测试与三轮迭代过程” — README L13 / limitations L52 | 可运行、测试/证据可复现；**三轮迭代尚未发生**（本 commit 无迭代记录，README 表也写“即将规划”）；`待填` 占位在 L123 | **表述越界/时序错误**，需改为“将完成三轮迭代/基线”；不构成“世界级”自封，但应在 G5 修正 |
| “75 项通过、覆盖率 86.71%、ruff 通过” — README L148 / baseline-evidence | 在 TEMP 指向仓库外可写目录时复现（75/86.71/ruff exit 0）；默认环境因 I4 3 failed/85.71% | **条件可复现**；需披露运行条件，修好测试 hermeticity |
| “archive … doctor 检测归档被篡改/缺失” — README L37/L91 | 归档 artifact 内容/缺失被检；manifest 元数据、规范相对 archive 的漂移不检（P6） | **范围偏宽**；按 I2 精确限定或补校验 |
| “自审被拒（大小写不敏感）” — architecture L144 | CLI 写入路径 true；读路径仅精确比较，手写小写变体通过（P2） | **实现与文档不一致**；修 I1 |
| “运行时零第三方依赖、离线可用、无遥测” — README L5 | AST 仅标准库；socket 阻断下完整流程成功；未做 OS 级断网；无遥测代码证据 | **静态+运行级支持**；保留“未做防火墙级断网”的局限 |
| “不是已验收通过/不是世界级；A 低于 45；需外部采用与独立对照” — README L13/L128、limitations §4、ADR | 与五案评分/ADR/边界一致；无自封行业第一 | **诚实，符合 G5** |
| “v0.1 明确不做：archive 重跑、RED/变异、并发锁/断电恢复、上游导入器…” — limitations/ADR/CHANGELOG | 实际实现与之一致（P7/B1/B2 也证实边界）；未把未验证说成已验证 | **诚实披露**，但“已披露”不等于门槛通过；须迭代修复 |

整体：**未发现伪造测试结果、冒用官方或自封“世界级/行业第一”**；问题主要是把未来/部分能力写成现状（M1、I2、I1 的文档-实现不一致）及验证边界的实质缺口，不是蓄意造假。

## 8. 迭代一最优先修复项（≤5；按优先级）

1. **修复 G2 的 skip/未验语义（B1）**：门禁结果必须可机器识别 skip/skipped；全 skip 或“零测试执行”不得 passed；为全 skip、部分 skip、未运行写出负例，确保 `check`/`archive` 阻断并可复现。验收：P9 复现脚本改为 `verified=false`、archive 被拒。
2. **归档时在当前输入上重跑门禁（B3）**：`archive` 持锁重算指纹并重跑所有 gates；失败或运行中变化则拒归档且规范字节不变；test 一个“prove 通过后命令实退 1”的伪证/时间相关门禁必须拒归档；保留旧行为说明。验收：P7 的 counter=2 且 archive 被拒。
3. **关闭 G4 并发/恢复缺口（B2）**：同变更 tasks/gates 等读-改-写加锁或 CAS（冲突显式报错）；archive 与写操作互斥；设计至少能恢复归档崩溃窗口（journal 或 doctor 可检测半完成）；多进程/多线程并发测试不得丢更新。验收：P10 并发测试无丢失、无 PermissionError；模拟杀进程后 doctor 给出明确状态/补救。
4. **统一评审人身份归一化（I1）**：读路径也用 `strip().casefold()` 判自审与资格；补手写 review `alice`/`" Alice "` 负例；更新文档。验收：手写变体与 CLI 一样被拒，verified=false。
5. **收敛信任边界与宣称（I2 + M1 + I3/I4 至少先改文档/测试隔离）**：doctor 要么校验 manifest 元数据/规范一致性，要么把 README/usage 的宣称缩到“归档 artifact 内容哈希”；去掉“三轮迭代过程/待填”超前文案；修 I3 超时杀进程树与 I4 测试 hermeticity（否则“86.71%”只在特定 TEMP 下成立）。这是五项中最不“单点”的一项，但都属“别再让文字/环境跑在证据前面”。

> 说明：若迭代一只做 PR 文本而不关闭 §5 的 B1/B2/B3，下一轮复评仍将判 G2/G4 未通过；不能以“已记录在 limitations”替代硬门槛。

## 9. 未验证项与局限

- **跨平台/版本**：仅本机 Windows + Python 3.12.10 实测；Linux/macOS、Python 3.11/3.13 未运行（CI 配置仅静态存在，未触发远端 Actions）。不宣称跨平台全绿。
- **真实离线**：AST 导入扫描 + Python socket 阻断离线流程；未做 OS 防火墙/网络命名空间级断网或真实 CI runner 隔离。
- **规模/性能/鲁棒性**：未做 monorepo 基准、超大输出、fuzz、真实多进程/NFS/断电；P10 是同一进程多线程真实竞争（已足以证伪“并发不丢更新”），不替代多进程压力测试。
- **外部效度**：无外部用户/团队采用、无第三方安全审计、无跨组织对照；Usability 无用户盲测。以上方向 R/U 未包含评审者间差异（单名红队；若有第二名评审应按 RUBRIC §5.1 合议）。
- **范围**：本报告不评价上游仓库代码现状（只读引用）；不评价迭代一/二/三（尚未发生）。`docs/iterations/` 的并发新增文件不属于 commit `4cb013c`。
- **已从轻量/其他方式验证但未形成强证据**：`docs/usage.md` 的命令表/JSON 字段按 README 与源码一致；未逐条对每个 `--json` 字段做 schema 验证；上游 import 不存在为已知限制。

## 10. 机器可读与复现索引

- 机器可读评分：`research/evaluation/baseline-scorecard.json`（每维 s/e/u、权重、贡献、R/A/U、门槛、H1–H5、缺陷与命令摘要）。
- 关键证据命令与结果已列于 §2（pytest 两种环境、ruff、clean build、wheel smoke、示例、P1–P11）；所有命令与探针均在本评审期间实际执行。原始 stdout 摘要/哈希按需由评审重新运行生成；本报告未复制 lead 的 `baseline-evidence.md` 作为独立证据。
- 评审对象：`4cb013c19c0483d81b261062305cd0898624bcd8`；**判定：未通过首版验收（G2/G4 未过；A=65.8±4.5 达到数值线但不足以抵消门槛失败）**。
