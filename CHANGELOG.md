# Changelog

本项目遵循语义化版本；日期为 Asia/Shanghai。早期迭代记录按“基线 → 迭代一 → 迭代二 → 迭代三”保留，不删除历史缺口。

## [Unreleased] — v0.5.0（PR-01 Golden Digest 契约与诊断；PR-02 共享源树快照；PR-03 门禁前后独立核验；PR-04 可丢弃 SQLite 源索引影子模式；PR-05 指纹诊断与严格回退；PR-06 有界捕获门禁输出）

> 进行中的 v0.5.0 第一项；版本号保持 0.4.0，不是发布。旧摘要语义与默认路径输出均未改变。

- **Golden Digest 可执行契约**：新增 `tests/golden_fixtures.py`、`tests/golden/golden_digest_oracle.json`、`tests/test_golden_digest.py`。期望值由隔离的 v0.4.0（commit `45d2f26`）wheel 生成并用旧版复读；日常测试只读 oracle，不能刷新期望值。覆盖非 Git 回退与嵌套非顶层（GD-01/01N）、Git tracked/untracked/ignored/嵌套 ignore（GD-02）、ignore 规则进出集合（GD-03）、symlink 与 Git/非 Git 目录链接差异（GD-04/04G）、逐个绑定输入变化（GD-05）、任务/证据/评审/findings 与 HEAD/branch 不进入绑定（GD-06/06G）、内容/路径变化 vs mtime/权限变化（GD-07）。GD-04 在本机因 Windows 无 symlink 权限显式 skip，oracle 为契约推导并标注，POSIX 真实运行仍待补。
- **三代真实归档 + 破坏副本（GD-08）**：除 v0.1 LedgerLite 示例与 v0.2 fixture 外，新增由 v0.3.0（commit `784f686`）真实证明/评审/归档的 `tests/fixtures/v03_archive/`；`doctor` 结果与旧版 oracle 比对，归档运行前后文件哈希不变，故意改坏副本的错误与旧版一致。
- **默认关闭的指纹诊断**：`src/spechelix/fingerprint.py` 新增 `FingerprintDiagnostics` 与 `fingerprint_diagnostics()` ContextVar 上下文；`src/spechelix/cli.py` 新增全局 `--diagnostics`（放在子命令之前）。开启时按类别统计 Git 子命令数量，记录 enumerate/content_hash/binding/git_audit/total 阶段耗时并只在 stderr 输出一行 JSON；默认不采集、不打印、结果不变。嵌套上下文、异常与下次调用互不串数据；只读 `check` 开关前后工作树不变。详见 `docs/usage.md`。
- **PR-02 共享源树快照**：`fingerprint.py` 拆出 `collect_source()` 与 `bind_change()`（原 `compute_fingerprint` 委托两者），同次采集只做一次 Git 顶层探测；新增 `snapshot.py` 的惰性 `ReadScope`，`SpecHelix.check()`（以及 `status`、`next`、`trace` 的入口）一次查询只采集一次源树。每个变更仍独立重读绑定文件、任务、证据、评审与规范；两次独立查询之间修改报告或任务立即可见。`ReadScope(per_change_fallback=True)` 是仅供验证的旧扫描次数回退路径，结果一致。诊断 `compute_calls` 随 `bind_change` 计数。
- **PR-03 门禁前后独立核验**：`_prove_locked` 开始时记录选定的 gates 及绑定清单/门禁文件初始版本；每个 `_prove_one` 在门禁开始前与报告校验后分别通过 `_strict_change_state` 独立重读 manifest、gates 并重新计算指纹，不再把同一个 manifest 对象传给两次计算。门禁期间修改源码、track、baseline、规格或 gates 均记失败并写失败证据；`after` 核验在 finally 路径执行；报告删除失败直接报错；配置漂移后不执行剩余门禁。`record_review` 同样走严格重读入口。成功路径的 `prove(G)` 为 `2G` 次计算，`archive(G)` 为 `2G+2` 次（初始评估 + 全量重跑 + 最终评估）。
- **PR-03 独立复核修复**：跨门禁完整指纹漂移（源码/绑定在上一门禁 after 后、下一门禁 before 前变化）会拒绝启动下一门禁；归档终评必须逐个使用本次重跑产生的新证据，且逐出 artifact 缺项即阻断；报告只读取一次字节并同时用于验证与 SHA-256，验证后改变或消失即失败。`ReadScope` 为单次 `check` 所有并与工作区绑定；共享采集遇文件消失重试一次并报告原因；默认关闭诊断时不读计时器，文档示例计数更新为 top_level_probe 1 / 总 Git 5。
- **PR-04 可丢弃 SQLite 源索引（影子模式）**：新增 `workspace_identity.py`（规范化根 + 文件系统身份 + Git 工作树身份）与 `source_index.py`（用户缓存外置、WAL、短写事务、epoch 乐观并发、文件行/工作区状态两表、批读批写）。`run_shadow()` 只做严格快照与索引候选的逐次比对，不把索引用于任何证据、评审或归档判断；`safe_cache_dir()` 无法安全定位时禁用持久层并回退严格读取。PR-04 仍重新读取所有当前文件内容，不使用 `size+mtime+file_id` 授权旧摘要；新进程预热索引的首次实测（1000 文件）未带来收益，已原样记录。详见 `PR-04-report.md`。
- **PR-05 指纹诊断与严格回退**。Windows NTFS 的 USN 日志可能漏掉未刷盘的内存映射写入，导致已过期证据仍显示通过。正式 API 和 `check --fingerprint-mode fast` 均回退到完整读取，返回前再次核对源码内容、文件集合和绑定输入。发现变化时整轮重试一次，仍不稳定则报错。默认 `check --json` 保持原有结构。
- PR-05 复核修复。拒绝跨工作区混用变更与源码。显式快速请求在返回前核对任务、主规范、评审、最新证据、报告和风险策略的变化。大树分批并行读取，保留全量内容校验与有序摘要。
- USN 镜像仅保留为测试对照，不随产品包发行。旧命中数据不用于验收，**G2（100 倍热路径）未达标**。
- **PR-06 有界捕获门禁输出**：新增 `capture.py`（64 KiB 固定块、增量 SHA-256/字节/行计数、有界 head/tail 各 4000 解码字符）与 `runner.py`（stdout/stderr 各一读取线程、主线程管理退出/超时/清理/排空、10 秒清理总期限）。行数与旧 `str.splitlines()`、尾部与 `text[-4000:]` 逐项保持一致；UTF-8 跨块、CRLF、无尾换行与超长单行均有回归。
- **进程树与失败关闭**：Windows 探针确认 `communicate(timeout)` 不覆盖后代持管道（旧路径实测等待 60.2 秒）、已退出根 PID 的 `taskkill /T` 无法杀后代，因此改为挂起启动→加入带 `KILL_ON_JOB_CLOSE` 的 Job Object→恢复线程；POSIX 继续使用独立进程组。读线程异常、取消、清理到期或 Job 失败都会令 `capture_complete=false`，即使退出 0 且结构化报告 green 也不得通过；`check` 会拒绝声称通过但捕获不完整的证据。
- **证据兼容与口径**：保留旧扁平字段，新增 `stdout_head/stderr_head`、截断标记、`capture_complete`、`capture_version=1`、失败时的 `capture_error`；`launch_error` 单列。超时/启动说明不再拼入原始 stderr 字节摘要，因此新旧证据的摘要口径不同；缺少新字段的旧证据与旧归档仍可读取。CLI 失败尾部展示兼容旧证据，并对不完整捕获给出明确提示。
- **1GB 本地慢测（Windows 11 / CPython 3.12.10）**：单流 stdout 1,000,000,000 字节（8.552s）、双流 stdout/stderr 各 1,000,000,000 字节交错（37.193s）；外部已知块增量计算的 SHA-256、字节/行数、首尾全部一致。父进程峰值 35.08–35.12 MiB，较空门禁增量 −0.04～0.00 MiB，低于 256,000,000 字节（244.14 MiB）判定线；探针脚本只持有 1,000,000 字节块。原始证据见 `D:\d盘\spechelix-runs\pr-06\run-01\`。
- 后续 PR 仍需完成 argv/env、gates schema 3 迁移和归档事务日志等工作。

## [0.4.0] — 2026-12-26（迭代三：修复复评阻断与发布收口）

### Fixed（来自迭代二 red-team 复评）

- **B5（阻断 / G5）：恢复真实 v0.2 policy-2 归档兼容。** v0.2 manifest 含信息性 `generator_version: "0.2.x"` 且所有重验 `evidence_path` 为根相对（`.spechelix/changes/<id>/...`）。`doctor` 仅当 **旧版特征同时成立**（`generator_version` 为 `0.2.<digits>` 且全部 reverify 路径为根相对）才进入 legacy v0.2 模式：对该信息字段发 warning（不宣称已独立验证）并归一化为归档内相对路径后对账 artifacts/evidence。因此只加 `generator_version`、只把路径改根相对、加任意非 `0.2.x` generator 与根相对、或 `0.2.x` 但路径仍为归档内相对，都**不**进入 legacy 并被拒（I10 修复）；v0.4 新归档本身仍只写归档内相对路径、不写 `generator_version`。**残余边界（如实披露）**：无签名 manifest 无法与“拥有全权重写、同时伪造 `generator_version:0.2.x` 且全部根相对路径的完整旧版形状”区分；该重标记属于已披露的本地完整性/全权伪造威胁模型，不再宣称“新格式在任何改写下必定拒绝”。新增由真实 v0.2.0 CLI 生成并提交的 fixture `tests/fixtures/v02_archive/` 回归；旧 v0.1 LedgerLite 归档仍通过。
- **I5b：堵住隐藏 JUnit testcase。** `<properties>` 只许 `<property>`（且 property 无子元素）；`system-out/system-err` 只许文本；`<testcase>` 子元素白名单 `error|failure|skipped|system-out|system-err` 且只许文本，嵌套 testcase/未知容器拒绝；`<testsuites>` 根若声明 `tests/failures/errors/skipped` 汇总必须为非负整数且等于实际总计。新增反例；合法 pytest JUnit/多 suite/命名空间/properties 保持通过。
- **I8：light 收紧为只能 ADDED。** v0.3 允许“仅改标题/陈述且 AC 逐字不变”的 light MODIFIED，可被 “MUST reject → MUST accept all” 这类语义反转击穿。现 light **只能 ADDED 新需求**；任何 MODIFIED/REMOVED 既有需求（含看似纯文案、AC 不变）报 `track-too-low`，必须 `retrack` standard/deep + 补文档/重证/独立评审。文档/SKILL/AGENTS 同步更正。
- **I9：retrack 审计字段。** `retracked` 事件必须含非空 `at`（**须为可解析的 ISO-8601 时间戳**）、`reason`（可选 `by` 若非空）；新 `retrack` 写 `by=变更作者`；缺失/非法报 `track-history-invalid`。
- **M4：归档时间与重验证据绑定。** 每个重验 evidence 的 `recorded_at` 不得晚于 `archived_at`，且早于不超过 300 秒；同时改 `archived_at` 与 `reverify.performed_at` 到同日另一时间会被检出。仍明确：有全仓写权限并一致重写全部者超出本地完整性威胁模型。

### Added / Changed

- **`doctor` 只读 `compatibility` 体检（不新增命令/选项、不自动迁移、不改变 `doctor.ok`/check/prove/archive 语义）**：`doctor --json` 新增 `compatibility{status, cli_version, project_generator_version, generator_matches_cli, fingerprint_policy_version, active_changes, active_gates_schemas, legacy_reviews_without_findings, archived_changes, archive_policy_versions, legacy_archives_without_reverification, unsupported_items, recommended_actions, notes}`；人类输出打印摘要与 `[ACTION]`/`[INFO]`。活跃 gates schema 1/未来 schema 属 unsupported 并给手工升级动作；v0.1/v0.2 旧归档按 legacy 统计；生成器版本差异仅 `update-available` 提示。测试覆盖只读哈希不变、v0.2 fixture、时间绑定、v0.1 示例与人类输出。
- **发布收口**：新增 `docs/release-evidence.md`（主张→命令/日志/环境/未验证项）、`docs/releases/0.4.0.md`、`docs/roadmap.md`（RED→GREEN/变异探针/oracle 冻结/自动迁移/身份/导入器等未实现项与进入条件）、`CONTRIBUTORS.md`（10 名队友+主控、AI 参与与独立红队）、`docs/final-report.md`（一页事实总览）、`tests/test_docs_contract.py`（版本/日志/链接/非主张的确定性契约测试）。
- **文档校准**：清理 README “核心能力（v0.1.0）”、usage 中 deep “同一评审人分两次”旧句、多处 v0.2 现在时残留；迭代一/二结果补入真实红队“未通过”结论与 v0.4 更正；compatibility 矩阵更新至 v0.4。
- 版本升至 **0.4.0**；示例适配刷新至 v0.4（旧 v0.1 归档保持不变）；测试/覆盖率/构建/示例日志见 `research/evaluation/logs/iteration3-*` 与 `docs/release-evidence.md`。

### Known Gaps（未在 v0.4 实现）

- 无 RED→GREEN 同 oracle、撤实现反证、变异探针、oracle/测试冻结签核；无自动 schema 迁移器/断电 WAL/身份签名/上游导入器/`withdraw`/UI/语义风险分类器。
- 评审人/finding owner/deep 分离仍是本地归因字符串；全仓写权限者可一致重写本地证据。仅 Windows + Python 3.12 本地实测，远端 CI 与 Linux/macOS 未验证。
- light ADDED 初始误选仍由作者/组织流程负责；最终重评（对象 `05b767d`）判定通过最终验收（A=74.1±4.5，G1–G5 全过，I10 关闭）；首版/迭代一/迭代二/最终第一轮未通过记录保留，残余边界见 `research/evaluation/final-red-team-rereview.md`。

## [0.3.0] — 2026-12-26（迭代二：让评审发现与轨道约束闭环）

### Fixed（来自迭代一红队复评的新阻断/重要发现）

- **B4 / G4（阻断）：不同变更并发 archive 同能力丢需求。** `archive` 在变更锁之外增加工作区级 `.spechelix/locks/archive.lock`（`O_CREAT|O_EXCL`，payload 含 change/pid/host/time/nonce）；不同变更的归档合并被串行化，冲突方立即得到退出码 2 的明确错误，必须等待并重新 `check`（基线 stale 后走 rebase/re-prove）。合并、`specs_before` 与写前 CAS 使用同一份 `canonical_snapshots` 字节；写回前若目标规范已变化则 CAS 拒绝且不写任何文件；失败回滚仍用同一快照。测试覆盖并发 archive、人工锁文件与注入 CAS 竞态。
- **I5：JUnit XML 结构/汇总严格校验。** 根必须为 `<testsuite>` 或 `<testsuites>`（后者只直接包含 testsuite）；每个 suite 必须有 `tests`、`failures`、`errors` 汇总属性（`skipped` 若给出也校验），汇总必须与实际直接 `<testcase>` 分类计数一致；拒绝未知容器、嵌套 testsuite、隐藏 testcase、错误根名；只允许 `properties/system-out/system-err` 等元数据子元素。任意 suite 失败仍按实际子节点汇总判定（非绿即失败）。
- **I7：check 重解析结构化报告并与 evidence 记录比对。** 报告哈希匹配后再解析并核对 evidence 中的 `result` 计数；只修改 evidence 的 `passed`/`exit_code`/`result`/`result_ok` 会被判 `invalid-evidence`。失败证明可合法记录无效报告（判 gate-failed）；若证据声称 pass/有结果而报告无效则判 invalid-evidence。
- **I6：doctor 补齐归档全字段审计。** 固定 archive manifest 字段集（未知字段如 `generator_version` 报错；新归档不再写不可验证的 generator_version）；校验 `archived_at` 为带时区 ISO 时间且本地日期匹配归档目录日期、与 `archive_reverification.performed_at` 一致；校验 `acceptance_covered` 为排序唯一列表并同时与归档 delta 的活跃 AC、重验门禁的 AC 映射一致；校验 `evidence_digest` 与归档 evidence artifact 一致；对 policy_version 2 归档强制校验 `archive_reverification` 的 shape、指纹、逐门禁 archive-purpose evidence（change/gate/purpose/passed/exit/fingerprint/recorded_at/绿色 result）及门禁覆盖。旧 v0.1 归档兼容。
- **M2：文档数字与状态校准。** 迭代一覆盖率按实际日志为 **85.00%**（非 85.03%）；README/CHANGELOG/迭代一结果更新为红队复评“未通过（A=67.3，G4 B4）”，并列出仍未关闭项由迭代二处理。
- **附带修复：** `doctor` 不再要求 `specs/changes/archive` 目录存在（Git 不跟踪空目录，新克隆应通过）；归档 manifest 的 `archive_reverification[].evidence_path` 改为归档内相对路径。

### Added / Changed

- **结构化 review findings 闭环（四案共识）**：review 可选 `findings[{id,severity(blocker|major|minor),summary}]` 与 `resolves[ID]`；CLI 新增 `--finding ID:SEVERITY:SUMMARY`、`--resolve ID`（可重复）。open blocker/major 跨指纹保留并阻断 `verified`/archive；任何其他评审人的 fresh pass 不能清除；仅原评审人（trim+casefold）可在不同指纹的后续记录 resolve；同指纹 resolve、未知/重复/非原评审人 resolve、pass 新提 blocker/major 均被拒。open minor 只形成 `open-minor-findings` warning。`check --json`/`trace` 输出 findings 状态与提出/解决指纹；旧评审记录无 findings 字段兼容。模块 `src/spechelix/findings.py`。
- **Light 契约地板**：light 不得 REMOVE 既有需求、不得增删改既有 AC；仅修改需求标题/陈述且 AC 的 ID/标题/正文逐字不变仍可用 light；新增需求仍允许 light。违规报 `track-too-low` 并提示升档。`.spechelix/config.json` 新增可选 `sensitive_capabilities`（默认 `[]`）；命中能力的变更不得用 light（即使只 ADDED）。
- **轨道只升不降 + `retrack`**：有效轨道由 history 的 `created`/`retracked` 事件推导；手改 manifest 轨道（降档或未留历史）报 `track-history-mismatch`。新增 `spechelix retrack <id> --track standard|deep --reason "..."`，只允许提高轨道并写审计历史；轨道进入指纹，旧证据/评审 stale，须按新轨道补齐文档并重新证明/评审。
- **Deep 双评审人分离**：deep 的 independent 与 adversarial 有效 pass 必须来自不同归一化 reviewer 名（`dual-mode-reviewer-separation`）；存在一对不同即可；同一人/大小写空白变体两条 pass 不足。仅归因约束，不认证身份。
- 版本升至 0.3.0；新增 `tests/test_iteration2.py`、`tests/test_integrity_iter2.py`、`tests/test_findings_unit.py`；测试总数与覆盖率见 `docs/iterations/02-result.md` 和 `research/evaluation/logs/iteration2-*`。
- SKILL/AGENTS 托管块、README、usage/architecture/limitations/SECURITY、ADR 同步；LedgerLite 旧归档仍由增强 `doctor` 校验通过（v0.1 归档 4 个、0 活跃、1 能力）。

### Known Gaps（迭代二后）

- RED→GREEN 同 oracle、撤实现反证、变异探针、oracle/测试冻结签核仍延后（设计分歧大，避免半成品）。
- 身份仍为本地归因字符串：换名可绕过 findings owner/deep 双评审/自审规则；无签名或外部信任锚。
- light 初始误选（尤其新增高风险需求）仍由作者负责，只有确定性契约地板与显式 sensitive_capabilities，无语义分类器；无 importer/迁移器/撤回命令/断电恢复日志。
- 远端 CI 尚未运行；Windows + Python 3.12 本地实测。

## [0.2.0] — 2026-12-26（迭代一：让验证与归档可信）

### Fixed（来自首版红队阻断项）

- **B1 / G2：exit 0 + 全 skip 或零测试不再通过。** gates schema 升级为 **2**，每个门必须声明结构化报告（`junit-xml` 或 `spechelix-json`，路径限于变更目录 `evidence/` 下）。`prove` 先删除旧报告再运行，校验测试数/通过/失败/错误/skip 计数与报告哈希；0 skip、0 run、失败/错误、报告缺失或篡改都不通过。`archive` 与 `check` 同样验证结构化结果。
- **B2 / G4：同一变更并发写不再静默丢更新。** `prove`/`review`/`task`/`rebase`/`archive` 获取 `O_CREAT|O_EXCL` 单写锁 `.spechelix/locks/<change>.lock`；并发冲突明确报锁定（退出码 2），不写状态；正常/异常路径释放自身锁；`doctor` 报告遗留锁。40 线程并发测试验证完成数=成功调用数，显式重试后 40/40 无丢失。
- **B3 / H1：`archive` 不再只信旧证据。** 持锁通过初检后删除旧报告并在当前树上重跑全部 gates；任一失败/超时/运行中变化/报告不绿即拒绝归档且规范字节不变；重跑结果、指纹写入证据与归档 manifest 的 `archive_reverification`。
- **I1：自审大小写/空白变体绕过修复。** `check` 对作者与评审人统一 `strip().casefold()` 比较；手写 `alice`/` ALICE ` 评审不计入独立评审，CLI 记录路径同样拒绝。
- **I2：`doctor` 从“只查 artifact 哈希”升级为归档审计。** 新增归档 `change.json` 元数据对账（id/title/track/author/created_at）、operations 与归档 delta 对账、policy_version 与证据对账、specs_before/after 能力哈希链、初始基线快照校验、当前规范与最新归档一致性（防手改漂移）与规范来源检查。归档时间戳改为微秒精度。
- **I3：超时不再拖延到子进程自然结束。** 门禁命令改用 `Popen`，超时后 Windows `taskkill /F /T`、POSIX 进程组 `SIGKILL` 终止进程树并回收输出；测试确认 timeout=1 对 sleep(5) 子进程在 4 秒内返回失败证据。
- **I4：嵌套工作区指纹可靠性。** 仅当工作区根就是 Git 顶层时使用 `git ls-files`；嵌套/被父 `.gitignore` 忽略的工作区退回确定性文件系统遍历，避免 git 视图为空导致源码被漏哈希。修复了测试临时目录被父仓库忽略时的误失败。
- **M1：文档诚实性。** README/局限不再把未完成的三轮迭代写成现状（v0.2 文档明确“首版+迭代一，后续进行中”）；旧版 review 与失败记录保留。

### Added / Changed

- **基线快照与 rebase 重叠保护（architect-b 的发现）**：`new` 保存目标规范原始字节快照 `.spechelix/changes/<id>/baseline/<cap>.md`；`rebase` 逐条比较本 delta 的 MODIFIED/REMOVED 需求与基线快照/当前规范。若他人在本变更创建后改过同一条款，rebase 拒绝并列出重叠 ID；必须并入当前文本后逐条 `--accept-overlap <REQ_ID>`（无 all 旗标）。rebase 更新基线/快照与 history；因基线映射/快照纳入输入指纹，旧证据与评审必然 stale，必须重新证明/评审；删除目标或 ADD 已存在等仍报 `delta-conflict`。
- 新增 `baseline-snapshot-invalid`、`report` 解析错误、`result_error`、锁定错误等可操作提示；`next`/`check` 指引同步更新。
- 指纹 schema 与 policy version 升至 2；主版本升至 0.2.0。v0.1 活跃变更的旧证据会因 policy version 变化而 stale；gates schema 1 不再被接受（升级步骤见 docs/usage.md）。
- 新增 `src/spechelix/reporting.py`（结构化结果契约解析与绿色判定）、`tests/test_reporting.py`、`tests/test_iteration1.py`；总计 **99 项测试通过、覆盖率 85.00%、ruff 清零、build 成功**（详见 `docs/iterations/01-result.md` 与红队复评）。
- 技能/AGENTS 托管块、README、使用/架构/边界/安全文档同步；LedgerLite 旧归档在增强的 `doctor` 下仍通过（4 归档、1 能力、0 活跃、0 错误）。历史归档为 v0.1 gates 产物；新建变更需使用 schema 2。

### Known Gaps（迭代一后）

- 结构化报告只约束“真实执行并报告了至少一个绿色 check”，不证明测试断言一定强或 oracle 正确；无 RED→GREEN 同 oracle、变异探针。
- 无结构化 review findings 闭环（评审 notes 仍为文字）；deep 的 independent 与 adversarial 仍可由同一评审人分别记录。
- 无自动风险分类/防降档锁；无上游导入器/迁移器/撤回命令；无断电恢复日志/跨主机锁。
- Windows + Python 3.12 本地实测；远端 CI 尚未运行。

## [0.1.0] — 2026-12-25（首版）

### Added

- 零第三方运行时依赖的 Python 3.11+ `spechelix` / `shx` CLI 与 `service.SpecHelix` 门面。
- 仓库原生工作区 `.spechelix/`：宪章、规范主文件、变更、归档与证据。
- 受限 Markdown 规格语法：稳定需求 ID、Given/When/Then AC、delta `ADDED/MODIFIED/REMOVED`、确定性合并与渲染。
- 三条风险自适应轨道（light/standard/deep）及提案/设计/评审最低要求。
- `init`（含 `--force` 刷新、AGENTS 托管块、Claude/Codex/Cursor/通用薄适配）与 `new`（轨道模板）。
- 确定性评估：结构/规范/追溯/覆盖/门禁/评审/基线，派生 `draft→…→verified` 阶段与 `next` 建议。
- `prove`：真实执行门禁命令，记录退出码、耗时、输出摘要/尾部、Git 快照与输入指纹；检测运行中工作区变化与超时。
- 输入指纹：覆盖宪章、提案、设计、增量规格、门禁与源码树；任务勾选/证据文件不误伤；Git 感知 + 文件系统回退。
- 非作者评审记录（independent/adversarial；pass/changes-requested），同作者被拒；证据/评审随输入失效。
- `archive`：当前证据门校验、delta 合并、全局 ID 唯一性、前后规范哈希、artifact 哈希清单、受控失败回滚。
- 基线哈希、`baseline-stale` 检测、显式 `rebase --reason` 与 history。
- `trace` 正向链、`doctor`（规范/归档完整性/适配器/活跃提示）。
- 75 项 pytest 测试（覆盖率 86.71%，门槛 85%）、ruff 清零、构建配置、CI 配置。
- 研究：三张截图分析、三份上游核验、生态扫描、五案设计、红队独立评分、条件性选择 ADR。

### Known Gaps（历史快照；B1/B2/B3 等在 v0.2.0 已修复）

- `archive` 尚未在当前输入上重跑门禁（仅接受已经 fresh 的证据）。
- 无 RED/GREEN 同 oracle 证据、变异探针、结构化评审 finding、自动风险路由/升级锁、撤回命令、上游导入器、schema 迁移器、进程锁/崩溃恢复日志。
- 本地证据/评审可被全权重写；无外部身份、签名或抗恶意公证。
- 仅 Windows + Python 3.12 本地实测；CI 配置未在远端执行。
