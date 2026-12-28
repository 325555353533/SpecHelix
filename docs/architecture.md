# 架构说明：三螺旋如何落到确定性内核

## 1. 问题陈述与设计原则

三张课程截图里的 OpenSpec、Spec Kit、Superpowers 各自覆盖了规格变更、全流程工件与 Agent 工程纪律。上游核验（`research/upstream/`）表明：三者的“自动/验证/归档”多依赖 Agent 自觉、自评或 LLM 启发式。把三套命令叠在一起只会制造重复真相源与认知负担。

SpecHelix v0.4 用以下原则整合三者：

1. **一个权威源**：`.spechelix/` 内的 Markdown + JSON 是唯一 SDD 状态；上游工具只提供思想/格式兼容，不形成第二写入口。
2. **一个确定性内核**：状态派生、结构校验、追溯、delta 合并、指纹、证据、评审记录、归档与完整性检查全部由 Python 3.11+ 标准库完成，不联网、不调用 LLM、不需要 API key。
3. **一个完成定义**：任何“已验证”都必须同时满足：结构有效、任务完成、全部门禁在当前输入上成功并产出**绿色结构化报告**、所需独立评审通过、无基线冲突；归档时还要在当前树上重跑全部门禁。Agent 的叙述与任务复选框都不是证明。
4. **Agent 是执行者而非裁判**：`SKILL.md` 与 `AGENTS.md` 托管块把“先澄清—比较备选—验收—TDD—评审”的纪律交给 Agent；CLI 负责它不能伪造的检查，两者职责清楚。
5. **风险自适应而非流程一刀切**：`light/standard/deep` 只调整文档与评审强度，不降低任何轨道的证据与归档安全。
6. **默认安静且可退出**：无遥测、无网络调用、无自动升级、无隐藏全局状态；所有产物是人可读、可 diff 的文本。

## 2. 逻辑分层

```
┌─────────────────────────────────────────────────────────────────────┐
│ 使用者 / 编码 Agent / CI                                            │
│   AGENTS.md（托管块） + .spechelix/skills/spechelix/SKILL.md         │
│   spechelix CLI（人类输出） / --json（自动化）                       │
└───────────────────────────────┬─────────────────────────────────────┘
                                │ 只有一个写入口
┌───────────────────────────────▼─────────────────────────────────────┐
│ 门面：service.SpecHelix（init/new/check/prove/review/task/archive…） │
├────────────────────┬─────────────────────┬──────────────────────────┤
│ 评估 evaluation    │ 运行与恢复 service  │ 输入指纹 fingerprint     │
│ 规则+证据+评审     │ prove/review/archive│ 源码树+文档+门禁          │
│ 派生 phase/next    │ rebase/rollback     │ Git 元数据（仅审计）      │
├────────────────────┴─────────────────────┴──────────────────────────┤
│ 工件层：specs.py（需求/AC/合并） artifacts.py（proposal/tasks/gates）│
│         templates.py（唯一模板源） workspace.py（布局/配置/manifest） │
├─────────────────────────────────────────────────────────────────────┤
│ 物理真相：.spechelix/{specs,changes,archive,skills,constitution.md}  │
│           AGENTS.md 托管块 + 薄适配器文件                            │
└─────────────────────────────────────────────────────────────────────┘
```

### 模块职责与接缝

| 模块 | 职责 | 主要接缝（测试面） |
|---|---|---|
| `specs.py` | 需求/AC 语法、规范文件与增量解析、确定性合并与渲染 | `parse_canonical`, `parse_delta`, `merge_delta`, `render_canonical` |
| `artifacts.py` | `##` 章节抽取（忽略 HTML 注释/围栏）、任务复选框、门禁 JSON 校验 | `extract_h2_sections`, `parse_tasks`, `set_task_checkbox`, `parse_gates_document` |
| `capture.py` | 单流有界增量捕获：SHA-256、字节/字符/行计数、有界 head/tail | `StreamCapture`, `StreamCaptureResult` |
| `runner.py` | 双流并发读取、超时、进程树/Job Object 清理、10 秒清理预算 | `run_gate_command`, `CommandOutcome` |
| `fingerprint.py` | 工作区输入指纹；Git 感知/纯文件系统回退；Git 审计快照 | `compute_fingerprint`, `list_source_files`, `hash_source_tree` |
| `fingerprint_service.py` | 严格读取、内容与文件集合复核、绑定校验和模式诊断 | `FingerprintService.compute`, `FingerprintResult` |
| `check_state.py` | 记录本轮评估读取的任务、规范、评审及生效证据，供返回前复核 | `observe_check_inputs` |
| `event_source.py` | 诊断 Windows NTFS USN 事件和文件 ID，不能授权复用摘要 | `UsnJournalEventSource`, `EventSource`, `EventIdentityMap` |
| `git_guard.py` | 供测试原型观测外部 Git 配置和忽略规则 | `capture_git_guard`, `GitGuard.token` |
| `workspace.py` | 布局、初始化/刷新、适配器、AGENTS 托管块、manifest 校验 | `Workspace.init`, `Workspace.load`, `validate_manifest_data` |
| `evaluation.py` | 纯读评估：需求/任务/门禁/证据/评审/基线→`ChangeReport` | `evaluate_change` |
| `service.py` | 唯一写门面：创建、证明、评审、勾选、变基、归档、doctor | `SpecHelix.*` 公共方法 |
| `cli.py` | 参数解析、人类输出、JSON 输出、退出码映射 | `main(argv)` / 子进程 CLI |
| `templates.py` + `assets/` | 随包分发的宪章、技能、提案/设计/增量/任务模板 | 模板产物与解析器往返测试 |

`specs.py` 不依赖 I/O；`evaluation.py` 只读文件，不写状态；`service.py` 承担所有写入。这样，解析/合并/规则可被单元测试穷尽，状态变更只有一个审计入口。

### PR-05 的指纹读取边界

Windows NTFS 的 `NextUsn` 只反映已记录的事件。未刷盘的 `mmap` 写入能改变普通读取可见的源码或忽略规则，即使映射已关闭，日志也可能没有相应记录。进程内 USN 镜像移至 `tests/usn_prototype.py`，仅供对照，不随产品包发行。正式评估拒绝用该原型或缓存命中判定证据新鲜度。G2 仍未达标。

显式请求 `fast` 时，`FingerprintService.compute` 和 `SpecHelix.check` 都执行严格回退，即使调用方注入事件源也不复用旧摘要。

1. 每轮重新采集源码和 Git 审计信息。一次 `check` 的多个变更共享本轮 `ReadScope`，分别重读变更清单、绑定文件、证据和评审。
2. 返回前逐文件重算内容摘要，并用 `list_source_files` 重新枚举，比较完整路径集合。这样也能发现隐藏的 `.gitignore` 或 `.git/info/exclude` 使文件进出 Git 集合的情况。每个变更的清单和绑定输入也要再次核对。大树按路径分批并行读取，最多八个工作线程，按原路径顺序合成 v2 摘要。
   检查在解析之前和全树复核之后分别读取任务、增量规范、主规范、当前门禁证据、报告和评审，核对风险配置。这些观察值只用于丢弃不一致的评估，不会写入证据指纹。报告的解析和哈希使用同一份字节。
3. 复核发现变化时丢弃整轮结果，用新快照重试一次。仍不稳定则抛出 `SourceUnstableError`。两次观察不能保证文件系统级原子快照。

默认 `check` 的输出契约不变。`prove`、`archive` 和 `review` 保持独立严格核验。

### PR-06 的有界输出捕获

`prove` 不再使用 `communicate()` 把 stdout/stderr 全量放进内存。每条流由独立读取线程按 64 KiB 上限拉取（Windows 用 `PeekNamedPipe` 只在有数据时读取，POSIX 用 `select` 超时轮询，均可在停止信号后退出）；`StreamCapture` 增量更新 SHA-256、字节/字符数、`str.splitlines()` 等价行状态，只保留首尾各 4000 个解码字符。UTF-8 使用增量 `errors="replace"` 解码，跨块多字节、CRLF、无尾换行及所有 Unicode 行界与旧完整解码一致。

证据保留旧扁平字段，追加 `stdout_head/stderr_head`、截断标记、`capture_complete`、`capture_version=1` 与失败时的 `capture_error`；`launch_error` 在记录顶层单列。超时与启动说明不再拼入原始 stderr/SHA-256，因此新证据的摘要口径是“真实输出字节”，旧证据仍按旧字段读取。`check` 对 `passed=true` 但 `capture_complete=false`、`capture_error` 非空或 `launch_error` 非空的记录判 `invalid-evidence`，捕获不完整不能放行。

Windows 用 Job Object：进程以 `CREATE_SUSPENDED` 创建，加入带 `KILL_ON_JOB_CLOSE` 的 Job 后恢复线程；这样根进程先退出时仍可终止持管道的后代（原 `taskkill /T` 对已退出根 PID 失败，已由 run-01 探针复现）。POSIX 继续使用独立进程组。超时后继续并发排空；触发清理后 10 秒总预算内终止树、排空、取消读取并回收句柄，最终进程清理兜底也使用同一期限。读取线程异常、到期、清理失败，或 attach/resume 失败，均记录 `capture_complete=false` 并使门禁失败；Job 创建失败按启动失败单列 `launch_error`（`capture_complete` 可为 true，门禁仍因启动失败不通过）。Job Object/含继承的进程树清理仍是本地保护，不是沙箱。

## 3. 领域对象与磁盘布局

```
<repo>/
  AGENTS.md                              # 追加/更新托管块，保留用户内容
  .spechelix/
    config.json                          # schema_version, project, default_track, adapters…
    constitution.md                      # 人拥有的使命/不变量/质量底线
    skills/spechelix/SKILL.md            # 唯一 Agent 技能源
    specs/<capability>/spec.md           # 规范主文件（唯一当前真相）
    changes/<change-id>/
      change.json                        # id/title/track/author/created_at/baseline/history
      proposal.md                        # Why / What Changes / (Alternatives / Non-Goals)
      design.md                          # standard/deep：Approach/Risks/Verification Strategy(/Rollback)
      specs/<capability>/spec.md         # delta：ADDED / MODIFIED / REMOVED
      tasks.md                           # - [ ] T001 [FR-001] 描述
      gates.json                         # schema_version + gates[]
      evidence/
        gates/<gate-id>/<timestamp>-<fp>.json
        reviews/<timestamp>-<reviewer>.json
    archive/<YYYY-MM-DD>-<change-id>/
      …完整变更快照（含证据/评审）
      manifest.json                      # 归档清单：合并前后哈希、artifact 哈希、证据摘要
```

薄适配器（仅 `init` 时按 `--agent` 写入）：`.claude/skills/spechelix/SKILL.md`、`.agents/skills/spechelix/SKILL.md`、`.cursor/rules/spechelix.mdc`。内容同源；不承诺特定宿主版本的行为等价，见 `docs/compatibility.md`。

### 唯一权威与“当前 vs 提议”

- 规范主文件是**当前已生效**的真相；任何变更只能写自己的 delta，不能直接写规范主文件。
- delta 是**提议**：`ADDED` 只能引入不存在于目标能力的需求；`MODIFIED`/`REMOVED` 必须命中当前规范；`MODIFIED` 必须重述完整需求与全部 AC。
- 归档是唯一把提议变为规范真相的操作；归档前记录 `specs_before`/`specs_after`，归档后快照与 manifest 永久保留。

### 身份与唯一性

- 需求 ID：`[A-Z][A-Z0-9]*-\d+`（如 `FR-001`、`NFR-002`）；验收 ID：`AC-…`（如 `AC-001.1`）。
- ID 在**整个项目**全局唯一（跨能力也唯一），避免 `trace`/证据映射歧义。改名/改身份通过 REMOVE + ADD 新 ID 完成，旧 ID 留在归档历史。
- 变更 ID 与能力：小写 kebab-case；归档后变更 ID 不可复用。
- 重复需求 ID、重复 AC、跨 delta/跨规范冲突、无效引用、未映射 AC、未覆盖需求都会形成阻断错误。

### 派生阶段

阶段不落盘，由评估实时推导：

```
draft ──(提案+delta 有效)──▶ specified ──(设计/任务计划有效)──▶ planned
                                                    │
                                      mark first task done
                                                    ▼
                                               in_progress ──▶ implemented ──(全部门禁通过+评审通过)──▶ verified
```

任何输入变化可能让 `verified` 退回 `implemented` 或更早阶段：证据/评审过期，或任务被重新打开。`verified` 不是永久徽章。

## 4. 关键数据流

### 4.1 `new`：建立基线并选择轨道

1. 校验 change id/capability/title/author；检测 active/archive 重名。
2. 计算每个目标能力当前规范主文件的 SHA-256（不存在为 `null`）写入 `change.json.baseline`；同时把当前规范**原始字节**复制为该变更的基线快照 `.spechelix/changes/<id>/baseline/<cap>.md`（不存在则无快照）。快照用于以后判断“另一变更是否改过本 delta 修改/删除的同一条款”。
3. 在隐藏临时目录生成模板、基线快照后原子重命名，避免半初始化目录。
4. 产生 `draft` 报告，`next` 给出可操作步骤。

### 4.2 `check`：纯读评估

`evaluate_change` 顺序：

1. manifest 严格校验（schema/字段/基线格式/轨道）。
2. 提案/设计必需章节（忽略注释与空占位）与按轨道的最低要求。
3. 解析各 delta 与目标规范；要求至少一个 ADDED/MODIFIED；规范性 MUST/SHALL；每个 AC 含 Given/When/Then；全局 ID 唯一性；合并可行性。
4. 基线比对：若规范文件哈希 ≠ manifest 基线 → `baseline-stale`（阻断归档）；若与基线相等但基线快照缺失/哈希不符 → `baseline-snapshot-invalid`（阻断归档，要求恢复快照或显式 rebase 刷新）。
5. 任务解析：非空、格式正确、引用已知需求、每个 ADDED/MODIFIED 需求至少被一个任务引用；未完成任务报 `open-tasks`。
6. 门禁：schema v2、非空、每门有合法 `report` 配置、AC 映射存在且覆盖全部 AC。
7. 计算当前输入指纹；对每个 gate 读取最新证据并与当前指纹、命令/AC/报告定义核对；验证报告文件哈希与证据中记录的哈希一致，并用 `reporting.result_is_green` 验证结构化计数。派生 `passed/failed/stale/missing/invalid`。
8. 读取评审记录，仅“当前指纹 + 非作者（trim/casefold 比较）+ 最新结论”可用于满足轨道要求；任何未关闭的 `changes-requested` 阻断。折叠 findings 账本：未关闭 blocker/major 报 `open-findings`（跨指纹保留）；open minor 仅 warning。Deep 两种有效 pass 的归一化 reviewer 必须不同，否则 `dual-mode-reviewer-separation`。
9. 轨道历史校验：从 history 推导有效轨道；手改降档/不一致报 `track-history-mismatch`。Light 执行契约地板：REMOVE 既有需求、增删改既有 AC、命中 `sensitive_capabilities` → `track-too-low`。
10. 计算 phase、coverage、can_archive、issues（error/warning）、next_steps、findings 状态。

输出是稳定 JSON 契约（`ChangeReport.to_dict()`），人类输出只是渲染。

### 4.3 `prove`：真实运行命令并生成证据

- 先获取变更级单写锁；选择 `--gate` 或全部；执行前验证 `gates.json`（schema 2）与 AC 映射，拒绝运行 schema 有问题的门禁。
- 删除旧报告，创建报告父目录；每次运行前计算 `fingerprint_before`。门禁仍通过 `Popen(shell=True, cwd=repo_root, stdout=PIPE, stderr=PIPE)` 启动，但 stdout/stderr 由两条线程并发增量读取；Windows 用挂起启动 + Job Object（`KILL_ON_JOB_CLOSE`）并在超时/结束时清理整棵树，POSIX 用独立进程组。超时后继续排空，触发清理后 10 秒预算内终止、排空并取消读取。捕获退出码、超时、每流 SHA-256、字节/字符/行数和首尾各 4000 个解码字符（明确截断标记）；超时/启动说明单列，不拼入原始字节摘要。
- 运行后解析**新生成**的报告（`junit-xml` 或 `spechelix-json`），验证计数一致性、run>0、skip/failed/errors=0，并记录报告 SHA-256。报告无效/缺失/不绿时，即使命令退出 0 也失败。
- 运行后再次计算指纹；若与运行前不同，命令被标记失败（`fingerprint_changed=true`），因为无法证明退出码对应同一份输入。即使退出码为 0 也不算通过。
- 证据文件名含 UTC 微秒时间与指纹前缀；记录写入 `evidence/gates/<gate>/` 后才向调用者报告成功；失败命令同样留证，便于审计。记录包含 `result` 计数、`result_ok`、`result_error`、`report` 元数据与 `purpose`（`prove`/`archive`）。
- 返回值 `{"change","passed","purpose","results":[…]}`；CLI 退出码 0 全部通过，1 有门失败，2 配置/用法错误。锁冲突返回 2，不覆盖进行中的操作。

### 4.4 `review`：非作者、绑定输入

- 作者身份来自 `change.json.author`；评审人同名（大小写不敏感）被拒。
- 评审记录绑定当前指纹与 Git 快照；`verdict=pass|changes-requested`；`mode=independent|adversarial`。
- 轨道要求：light 无正式评审；standard 至少 1 位非作者的最新 fresh independent 结论为 pass；deep 还需至少 1 位非作者的 fresh adversarial pass，且两种模式的 reviewer 归一化键必须不同（只要求存在一对不同，归因约束而非身份认证）。
- 任一评审人当前最新结论为 `changes-requested`（且未有同人后续 pass）都阻断，即便另一位已 pass。输入变化后旧评审自动失效，需要重新评审。
- **Findings 账本（v0.3）**：review 可选 `findings[{id,severity(blocker|major|minor),summary}]` 与 `resolves[ID]`。按 `recorded_at` 顺序折叠：resolve 必须指向已存在、未关闭、由**原评审人**（trim/casefold）提出、且记录指纹不同于提出时指纹的 finding；同一记录先处理 resolves 再加入本次新 findings，故不能自提自关。未关闭 blocker/major 阻断；open minor 为 warning。`pass` 记录不得新提 blocker/major。旧评审无这两个字段视为空。

### 4.5 `archive`：检查、合并、落账、可回滚

1. 获取变更级单写锁，再获取**工作区级 archive 锁** `.spechelix/locks/archive.lock`（不同变更并发归档串行化；拿不到锁立即报错退出 2，等待并重新检查基线）。重新评估；只要有任何 error 或 `can_archive=false`，拒绝并展示阻断项；规范主文件保持不变（此阶段不重跑门禁）。
2. **当前树重跑**：删除旧报告，在当前工作区重跑所有配置门禁，记录 `purpose="archive"` 的新证据；任一失败、超时、工作区变化或报告不绿则重新评估并拒绝归档，规范字节不变。
3. 重跑成功后再评估，必须仍为 verified；对全部规范主文件**只读一次**形成 `canonical_snapshots`，从这份字节解析、对每个 delta 执行 `merge_delta` 并渲染；再次检查全项目需求/AC 全局唯一；解析失败或 merge 冲突则拒绝。
4. 用同一快照记录 `specs_before`（不存在为 null）、`specs_after` 哈希、全部变更目录 artifact（含报告）哈希、`evidence_digest`（对 `evidence/` 条目的摘要）与 `archive_reverification`（本次重跑结果、归档内 evidence 相对路径、时间、同一终局指纹）。归档 manifest 字段集固定并由 doctor 严格校验；不再写不可独立验证的 generator_version。
5. **写前 CAS**：再次读取每个目标规范并与此前快照逐字节比较；若被外部改动则拒绝且不写任何文件。随后按规范原子写入（临时文件+fsync+`os.replace`）；`os.replace(change_dir, archive/<date>-<id>)`；最后原子写入 `manifest.json`。归档时间用微秒精度，便于能力链排序。
6. 步骤 5 任一步失败：尝试把归档目录搬回、清除半写 manifest、按原始字节恢复旧规范/删除新建规范与空目录，返回“已回滚”错误。这里提供的是**受控失败下的尽力回滚**，不是分布式事务或断电恢复（见局限）。
7. 成功后活跃目录消失，规范生效；释放 archive 锁与变更锁。`doctor` 离线核验归档 artifact 哈希、固定字段集/manifest 元数据与归档 change.json 对账、operations 与归档 delta 对账、acceptance_covered 与 delta/重验门禁映射、evidence_digest、archived_at 时间戳与本地归档日期、policy_version 与证据一致性、`archive_reverification` 与归档 archive-purpose evidence/绿色结果/门禁覆盖；对旧 v0.1 归档（policy_version 1、无 archive_reverification）保持兼容。同时校验跨归档能力哈希链与当前规范是否等于链尾（否则报漂移）或没有归档来源。

### 4.6 `rebase`：并发规格修改的显式协调

另一个变更先归档后，本变更的基线会变旧。`rebase` 在锁内读取 delta 的 MODIFIED/REMOVED 条款和基线快照，与当前规范逐条比较：

- 如果某条被本 delta 修改/删除的需求，其当前内容与基线快照不同（包括当前规范中被删除、或缺失基线快照的遗留变更被保守视为重叠），则拒绝 rebase 并列出这些 ID。调用者必须把当前变化并入 delta，之后逐条传 `--accept-overlap <ID>`；未知/不重叠 ID 会被拒绝，不存在一键全部接受。
- 若仅 ADDED 新需求或涉及条款未被别人改动，则无需 overlap 旗标即可 rebase。无论是否需要旗标，基线哈希/快照都会更新。
- rebase 更新基线快照与 manifest 并追加 history（含 `accepted_overlaps`）；原基线/快照写入失败时回滚。rebase 成功后旧证据/评审因指纹变化自动 stale（要求重新 prove/review）；如果 delta 在新规范上仍非法（如 MODIFIED 目标已被删除、ADDED ID 已存在），`check` 报 `delta-conflict`。因此 rebase 是显式接受新基线的审计动作，不是自动合并，也不是绕过门禁。

## 5. 输入指纹与新鲜度

`fingerprint.digest = SHA-256(canonical_json({...}))` 覆盖：

- `policy_version` 与指纹 schema 版本；当前 `track`；
- `.spechelix/constitution.md` 的文件哈希；
- 本变更的 `proposal.md`、`design.md`、`gates.json` 的文件哈希；
- `specs/` 下所有 delta 文件的相对路径与哈希（按路径排序）；
- 已接受的 `baseline` 哈希映射与 `baseline/` 下所有快照文件的路径/哈希；
- 源码树摘要 `code_digest`（相对路径+内容哈希，按路径排序）与文件计数。

**明确排除**：`tasks.md`（勾选任务不应让已验证的行为失效）、`evidence/`（证据/报告自身不得改变输入指纹）、`.spechelix/` 其余状态、`.git/` 与常见缓存/构建/VCS 目录。仅当工作区根就是 Git 顶层时用 `git ls-files --cached --others --exclude-standard` 纳入已跟踪与未忽略的未跟踪文件；嵌套工作区（包括被父 `.gitignore` 忽略的目录）退回确定性文件系统遍历，跳过已知缓存目录。Git HEAD/branch/dirty 只写入证据作审计定位，不参与 digest（因此提交本身不会使证据过期，内容变化会）。

**证据何时 stale**：指纹变化（代码/测试/宪章/提案/设计/delta/门禁/track/基线映射或基线快照任一改动，含任何 rebase 引起的基线变化）；或证据内命令/AC/报告定义与当前 gate 不一致；或报告文件哈希与证据记录不符（此时为 invalid）。**何时 invalidation 是刻意的**：注释或空白改动也会改变字节→旧证据失效，这是保守设计，错误方向是“多跑一次”而非“放过错误”。

**局限**：全树哈希在超大仓库/大二进制文件上可能昂贵；没有内容寻址缓存、增量哈希或路径白名单。门禁输出已按流有界捕获（内存不随输出总量增长），但证据仍只保存摘要、计数和有界首尾，不保存完整日志；需要完整日志时由门禁自行写到受控位置。这些边界在路线图中。

## 6. 风险自适应轨道

| 维度 | light | standard | deep |
|---|---|---|---|
| 适用 | 低风险、可逆、无安全/数据/公共 API/不变量影响的小改（文案、局部修复） | 常规功能/行为变更 | 安全/隐私/支付、数据迁移或丢失、公共契约、跨切面架构、不变量变化、大重构 |
| Proposal 必需章节 | Why、What Changes | + Alternatives Considered | + Non-Goals |
| Design | 不需要 | Approach、Risks、Verification Strategy | + Rollback |
| 任务/AC/证据 | 同样必需 | 同样必需 | 同样必需 |
| 评审 | 不需要正式评审（仍建议自审） | 1 位非作者 independent pass | independent + adversarial pass（均非作者） |
| 归档 | 全门禁 + 当前证据 | 同上 + 评审 | 同上 + 两类评审 |

分类仍是人的判断，但 v0.4 增加确定性护栏：有效轨道由 history 的 `created`/`retracked` 事件推导，只允许严格升档；`retracked` 事件须带非空 `at`（须为可解析的 ISO-8601 时间戳）、`reason`，新记录带 `by`（变更作者）。`spechelix retrack` 是唯一 CLI 升档方式（写 reason、改变指纹并令旧证据/评审 stale）。Light 有契约地板：**只能 ADDED 新需求，不得 MODIFY 或 REMOVE 既有需求**（v0.3 曾允许 AC 不变的陈述修改，v0.4 因“MUST reject → MUST accept”可保持 AC 逐字不变而反转语义，收紧为任何既有需求修改均须升档）；项目可通过 `sensitive_capabilities` 声明硬 floor；ADDED 的初始选轨仍由作者负责。Deep 双模式要求不同评审人键。

## 7. 安全与信任边界

- **无网络/无遥测/无自动升级**；安装后运行时零第三方依赖。
- **路径与 ID 校验**：change id/capability/gate id 采用白名单式正则；`..`、路径分隔符、绝对路径被拒；归档/规范路径由经校验的 ID 构造。
- **任意命令执行面**：`gates.json.command` 是受信任仓库代码，`prove`/`archive` 显式运行它（类似 `make test`）；`shell=True` 是跨平台兼容选择，但意味着不接受不可信仓库的 gates。JSON 只读，命令不会被远端自动触发；CI 中运行同样需要信任该仓库。超时终止进程树（Windows Job Object / POSIX 进程组）是尽力而为的本地保护，不是沙箱；输出首/尾可能含敏感文本，报告/证据按仓库敏感数据保护。
- **单写锁、归档全局锁与原子写/回滚**：`prove`/`review`/`task`/`rebase`/`retrack`/`archive` 用 `.spechelix/locks/<change>.lock`（`O_EXCL`）串行化同一变更；`archive` 另取工作区级 `.spechelix/locks/archive.lock`，对跨变更同能力合并串行化，并用同一规范快照 + 写前 CAS 防止外部改动被覆盖。锁是本地、人工清理陈旧锁的协作机制，不防跨主机/恶意抢锁。常规 JSON/Markdown 写入使用同目录临时文件 + `fsync` + `os.replace`；归档在受控异常下按原始字节回滚（见 4.5）。仍无 WAL/断电恢复日志，进程在归档两次替换间被强杀可能需要 Git/人工恢复。
- **本地证据不是抗恶意公证**：证据/评审/归档清单是本仓库 JSON/XML + 哈希；`check` 重解析当前报告并与 evidence 计数/哈希比对，`doctor` 校验归档字段一致性与时间/证据绑定、旧 v0.1/v0.2 兼容、能力链与漂移；但拥有完整写权限者可以一致地重写全部。强身份与抗篡改信任锚必须来自受保护分支、CI 重跑与外部签名——不在 v0.4 内。Review findings 只是归因与流程约束，不认证身份。
- **测试有效性仍不能自动证明**：`prove` 证明命令在当前输入上退出 0 且严格结构化报告 green（JUnit 根/容器（properties 只含 property、system-out/err 与 testcase 内容只含文本）/汇总含 testsuites 根汇总一致，或严格 JSON；至少执行一个 check、skip/failed/errors=0、报告未被改动且与 evidence 重解析一致）；它不能证明断言足够强、oracle 正确或验收被完整捕获。独立/对抗评审与 findings 闭环是补偿；RED/GREEN 同 oracle、撤实现反证、变异探针仍在路线图中。
- **v0.4 增量**：v0.2 legacy 归档路径/信息性 generator_version 归一化与 warning、JUnit 隐藏容器封堵、归档时间与重验证据记录时间绑定、light 收紧为仅 ADDED、retrack 审计字段校验、`doctor` 只读 `compatibility` 体检（不改 check/prove/archive 语义）；发布收口与证据索引见 `docs/final-report.md`、`docs/release-evidence.md`。
- **许可/归属**：原创代码自本版本起采用 SpecHelix No-Claude Non-Commercial License 1.0（禁止商用，排除 Anthropic / Claude；历史副本至 commit `206deb8` 仍为 MIT）；不包含上游代码；只在文档中引用并归属上游名称与事实。未复制 CC BY-SA 的 CoC 或来源不明内容。见 `LICENSE`、`LICENSE-MIT` 与 `THIRD_PARTY_NOTICES.md`。

## 8. 可扩展性

当前没有正式插件 SDK；可预测的扩展点是：

1. **门禁**：任意在仓库根可执行的测试/静态检查/脚本都能作为 gate。
2. **Capability 与模板**：新的能力只需 `specs/<cap>/spec.md`；模板由 `templates.py` 单一源维护。
3. **Agent 接入**：`AGENTS.md` + 通用 `SKILL.md` 已被主流编码 Agent 识别；新增薄适配只需复制同一技能或写转换层，不触碰内核。
4. **上游兼容（计划）**：OpenSpec 的 delta 与 Spec Kit 的 spec/plan/tasks 可作为单向导入器的输入，落到本框架 draft，不形成双写。

扩展必须遵守：不引入第二权威/第二完成定义、不绕过指纹与评审、不把 LLM 自评包装成确定性门。

## 9. 在 SpecHelix 之上的维护操作

| 操作 | 命令 | 结果 |
|---|---|---|
| 看板 | `status [--json]` | 能力、活跃变更阶段/计数、归档数 |
| 下一步 | `next [change] [--json]` | 按 blocking 原因排序的可执行下一步 |
| 校验 | `check [change] [--strict] [--json]` | 错误/警告与退出码（0/1/2） |
| 追溯 | `trace <change> [--json]` | 需求→AC→任务→门→证据/评审 |
| 归档审计 | `doctor [--json]` | 必需文件、规范有效性、ID 唯一性、归档 artifact/元数据/操作/能力链/漂移、锁与活跃问题提示 |
| 交付证据 | `spechelix prove …` | 结构化报告校验后的新证据记录；随后 `check`/`archive` 才生效 |
| 显式并发协调 | `rebase <change> --reason [--accept-overlap ID]` | 校验重叠、更新基线/快照并写入 history；旧证据/评审 stale |
| 格式升级 | 暂未提供迁移器 | 未支持 schema 时拒绝，不静默降级；路线图 |

## 10. 设计决策与未决问题

- ADR-0001：五案比较、条件性选定 A 主线及融合边界；迭代一已关闭“归档不重跑”“无单写锁”“rebase 仅换哈希”三项缺口（见 `docs/iterations/01-result.md` 与 red-team 复评）。
- 主要未决问题：RED/GREEN 同 oracle、撤实现反证与测试变异探针；真实身份认证/外部签名；归档断电恢复日志；上游导入器/schema 迁移器；大规模仓库指纹性能；跨平台 CI 实测；初始 light 误选仍靠作者判断（只有确定性契约地板，无语义分类器）。
- 这些未决问题不应靠文档修辞掩盖，应在迭代记录与红队复评中按证据关闭或保留。
