# 使用手册

## 1. 环境与安装

- Python ≥ 3.11（在 3.12 上开发与实测；CI 目标包含 3.11/3.12/3.13）。
- 运行时零第三方依赖；不需要网络、API key 或 LLM。
- 在仓库根目录执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"   # Windows PowerShell
# 或：python -m pip install .                          # 仅运行 CLI
spechelix --version
```

Linux/macOS 将 `.venv\Scripts\python` 换成 `.venv/bin/python` 即可。`shx` 是同一入口的短别名。

> 开发、测试、构建命令见 [`CONTRIBUTING.md`](../CONTRIBUTING.md)。

## 2. 初始化

在项目根目录：

```bash
spechelix init --project "My Product" --track standard --agent all
```

会创建：

- `.spechelix/config.json`、`constitution.md`、`specs/`、`changes/`、`archive/`、`skills/spechelix/SKILL.md`；
- `AGENTS.md` 中的 SpecHelix 托管块（保留已有内容，不重复追加）；
- `--agent` 选 `claude` / `codex` / `cursor` / `all` 时的薄适配文件（默认 `generic` 只写通用技能与 AGENTS 块）。

重复 `init` 会返回退出码 2；`init --force` 刷新生成的技能/适配器/AGENTS 托管块，但**不覆盖**宪章、规范、变更或已有正文。随后请编辑 `.spechelix/constitution.md`，写入项目的使命、不变量和质量底线。

错误用法示例：`init` 发现不完整的 AGENTS 标记会停止并提示修复，不覆盖未知正文。

## 3. 一条完整主路径（以 standard 为例）

```bash
spechelix new add-login --title "Add session expiry" --track standard --capability auth
# 按模板填写 5 个文件（见下一节），真实项目里通常由 Agent 在 SKILL.md 指导下完成
spechelix next add-login             # 任何时候都可查看下一步
spechelix check add-login            # 只读校验；失败退出 1
spechelix prove add-login --all      # 真实运行 gates.json 中全部命令，生成证据
spechelix task add-login T001        # 只有在相应测试/检查通过后才勾选
spechelix review add-login --reviewer "Reviewer Name" --mode independent --verdict pass --notes "检查了 AC、改动、证据；残余风险：…"
spechelix check add-login            # 退出 0 且 phase=verified 才可归档
spechelix trace add-login            # 看需求→AC→任务→门→证据链
spechelix archive add-login          # 再次全量校验并原子合并、归档
spechelix doctor                     # 完整性复查
```

快捷约定：`prove <change>` 不带 `--gate` 时等同 `--all`；也可重复 `--gate tests --gate lint`。所有项目命令支持全局 `-C <dir>`（放在子命令前）；不传时从当前目录向上寻找 `.spechelix/config.json`。

### 需要编辑的工件

| 文件 | 规则 |
|---|---|
| `proposal.md` | `## Why`、`## What Changes` 必填；standard/deep 还需 `## Alternatives Considered`；deep 还需 `## Non-Goals`。占位注释不算内容。 |
| `design.md` | standard/deep 必需：`## Approach`、`## Risks`、`## Verification Strategy`；deep 另需 `## Rollback`。light 不需要。 |
| `specs/<cap>/spec.md` | 至少一个 `ADDED` 或 `MODIFIED` 需求；见下方语法。 |
| `tasks.md` | 每行 `- [ ] T001 [FR-001] 小切片`；可多个引用 `[FR-001, NFR-001]`；新增/修改需求必须至少被一个任务引用。 |
| `gates.json` | `schema_version: 2`，`gates`: `[{id, command, acceptance, report:{format,path}, description?, timeout?}]`；`acceptance` 必须覆盖本变更全部 AC，命令可重复运行且必须在仓库根执行。`report.path` 必须是变更目录内 `evidence/` 下的相对 POSIX 路径。 |

Delta 语法：

```markdown
# Delta Spec: auth

## ADDED Requirements

### FR-001 Session expiry
The system MUST reject session tokens after their expiry time.

#### AC-001.1 Expired token is rejected
- **Given** a session token expired one minute ago
- **When** the client calls a protected endpoint
- **Then** the response status is 401 and no protected data is returned

## MODIFIED Requirements
<!-- 必须重述完整需求与全部 AC；不能只写改动片段 -->

## REMOVED Requirements
<!-- 标题 + 作为说明的简短正文（为什么可以移除/迁移） -->
```

- 需求标题必须以稳定 ID 开头：`### FR-001 标题`（也接受 OpenSpec 风格的可选前缀 `Requirement:`）；AC 标题：`#### AC-001.1 标题`（可选 `Scenario:`）。
- 每条新增/修改需求的正文必须含 MUST 或 SHALL；每条 AC 场景须含 Given、When、Then（大小写不敏感，可写在同一行）。
- 需求 ID 全局唯一（跨能力），AC ID 全局唯一；MODIFIED/REMOVED 必须命中当前规范，ADDED 不得重复；`MODIFIED` 整块替换。
- `gates.json` 示例：

```json
{
  "schema_version": 2,
  "gates": [
    {
      "id": "tests",
      "command": "python -m pytest -q --junitxml=.spechelix/changes/add-login/evidence/reports/tests.xml",
      "acceptance": ["AC-001.1"],
      "report": {"format": "junit-xml", "path": "evidence/reports/tests.xml"},
      "timeout": 300
    }
  ]
}
```

`command` 是在仓库根通过 shell 执行的受信任项目命令（类似 `make test`）。**gates schema 1（仅退出码）已被拒绝**：每个门都必须声明结构化报告，支持两种格式：

- `junit-xml`：标准 JUnit XML 报告（pytest 用 `--junitxml=...` 生成；其他测试运行器使用等价 XML）。根必须是 `<testsuite>` 或 `<testsuites>`（后者只直接包含 `<testsuite>`）；每个 `<testsuite>` 必须带 `tests`、`failures`、`errors` 汇总属性（建议也带 `skipped`），且这些汇总必须与实际直接子 `<testcase>` 的分类计数一致。只统计 `<testsuite>` 的直接 `<testcase>` 子节点；`properties`/`system-out`/`system-err` 可忽略，嵌套的测试容器/未知元素会被拒绝。0 个用例、有 skip/failure/error 都不算绿色。`spechelix` 不内置测试运行器，只解析报告，因此可用任意语言/框架。
- `spechelix-json`：由你自己的检查脚本写入的小型 JSON 计数信封：
  ```json
  {"schema_version": 1, "tests_run": 13, "tests_passed": 13, "tests_failed": 0, "tests_errors": 0, "tests_skipped": 0}
  ```
  所有计数必须是非负整数，且 `tests_run = tests_passed + tests_failed + tests_errors + tests_skipped`。单个非测试检查（如 lint 包装）可记作 `tests_run=1` 的一个 check，但**不要把多测试套件整体包装成一个 check**，否则 skip 会被掩盖；这类套件应输出真实计数或 JUnit XML。

`prove` 运行前会删除旧报告；运行后若报告缺失、XML 结构/汇总不一致、JSON 无效、计数不一致、run=0、skip/failed/errors 非零，即使命令 exit 0 且工作区指纹未变，该门也失败并写失败证据。报告哈希写入证据；`check` 会核对报告哈希、**重新解析报告**并与证据中记录的计数比对（只改 evidence 的 `passed`/`result` 会被判 `invalid-evidence`）。

**门禁输出有界捕获**：`prove`/`archive` 以两条读取线程并发处理 stdout/stderr，按 64 KiB 上限增量读取并计算 SHA-256、字节数、行数；只保留前/后各 4000 个解码字符（UTF-8 `errors="replace"`）。旧字段 `stdout_sha256/stderr_sha256`、`stdout_bytes/stderr_bytes`、`stdout_lines/stderr_lines`、`stdout_tail/stderr_tail`、`stdout_tail_truncated/stderr_tail_truncated` 保持名称和语义；新增 `stdout_head/stderr_head`、对应截断标记、`capture_complete`、`capture_version`（当前为 `1`）与失败时的 `capture_error`。`launch_error` 单独写在证据顶层；超时由 `timed_out` 与 `detail` 表示，二者都不再拼进原始字节摘要。

**捕获失败关闭**：读取线程异常、清理期限到期、进程树/Job Object 清理失败或捕获不完整时，`capture_complete=false`，即使命令退出 0 且结构化报告 green，该门也失败。`check` 会把“声称通过但捕获不完整、带 `capture_error` 或 `launch_error`”的证据判为 `invalid-evidence`。缺少这些新字段的旧证据仍按旧版完整证据兼容读取；旧证据与旧归档不需要迁移。

**从 v0.1 升级**：旧 `gates.json`（schema 1，无 `report`）会被 `check`/`prove` 拒绝；为每个门添加 `report`（推荐 pytest JUnit XML；其他脚本写 `spechelix-json`）并把 `schema_version` 改为 2。旧归档仍可读；活跃变更需改 gates 后重新 `prove` 与评审（指纹会变化）。当前版本（v0.4）没有自动迁移器；`doctor --json` 的只读 `compatibility` 段会列出活跃 gates schema 与手工升级提示，不会写文件。

## 4. 三条轨道怎么选

| 场景 | 轨道 | 额外要求 |
|---|---|---|
| 改一处错误文案、无行为风险的局部小修 | `light` | 仍需 Why/What Changes、delta、AC、任务与至少一条真实验证门；不需要 design 与正式评审 |
| 常规功能或行为变更 | `standard` | 备选方案 + design + 一位非作者 fresh independent pass |
| 认证/支付/隐私/数据迁移/公共契约/大重构/不变量变化 | `deep` | 另需 Non-Goals、Rollback；一位非作者 independent pass + 一位非作者 adversarial pass |

不确定时选更高轨道；**不要为了让门禁通过而降档**。v0.3 的轨道规则：

- **Light 契约地板（v0.4 收紧）**：`light` **只允许 ADDED 新需求**。不得 MODIFY 或 REMOVE 任何既有需求；即使标题/陈述看似只是“措辞”或 AC 逐字不变，也可能反转规范语义（例如 `MUST reject` → `MUST accept`），所以一律报 `track-too-low` 并阻断归档，必须先 `retrack` 到 standard/deep 并独立评审。项目可在 `.spechelix/config.json` 的 `sensitive_capabilities`（默认 `[]`）声明敏感能力；命中该列表的变更不得使用 light（`new`/`check` 会报 `track-too-low`）。
- **只升不降**：有效轨道由 manifest `history` 的 `created` 与 `retracked` 事件推导；`retracked` 必须带非空 `at`（须为可解析的 ISO-8601 时间戳）、`reason` 与（新记录）`by` 变更作者，缺字段或非法格式报 `track-history-invalid`。手改 `change.json.track` 降低或未留历史的改动报 `track-history-mismatch`。需要提高强度时运行：
  `spechelix retrack <id> --track standard --reason "既有 AC 变化需独立评审"`
  只允许 light→standard、light→deep、standard→deep（可跨级升，不能同档或降档）。升档后按新轨道补齐 design/备选章节等要求；轨道进入指纹，旧证据与评审全部 stale，必须重新 `prove`/评审。没有自动语义风险分类器，初始选轨仍由作者负责；light 新增需求仍需门禁与归档重跑，但不需要独立评审（这是已知边界）。

### 小改示例（light，最短路径）

`new fix-typo --track light` → 填 proposal、一个 delta（一条需求/AC）、一条任务、`gates.json` → `prove` → `task` → `archive`。只有 4 个必填文件（proposal/delta/tasks/gates），没有设计文档或评审仪式；仍需当前输入上的真实门禁证据。

### 高风险示例（deep）

除 standard 外：提案解释非目标；设计解释回滚；至少两位不同评审人分别记录 independent 与 adversarial 的 pass（v0.3 起同一评审人含大小写/空白变体的两条 pass 报 `dual-mode-reviewer-separation`，不能 verified）。对抗评审应主动尝试绕过验收（边界值、权限、数据丢失、回滚失败等），并在 notes 写清攻击面与残余风险。

## 5. 命令参考

所有写/读项目命令都有 `--json`（诊断错误仍写 stderr 并以非零退出）；JSON 顶层包含命令语义字段，本版本未使用统一信封。退出码：`0` 成功；`1` 校验/门/归档/doctor 业务失败；`2` 用法、未初始化、未知对象或配置错误。

| 命令 | 作用 | 关键选项 |
|---|---|---|
| `spechelix init` | 初始化或 `--force` 刷新生成物 | `--project`, `--track`, `--agent generic\|claude\|codex\|cursor\|all`, `--force`, `--json` |
| `spechelix new <id> --title …` | 创建带轨道模板的变更 | `--track`, `--capability`（可重复，默认 core）, `--author`, `--json` |
| `spechelix status` | 项目看板 | `--json` |
| `spechelix next [id]` | 确定性下一步 | `--json` |
| `spechelix check [id]` | 结构/追溯/证据/评审/基线检查 | `--strict`（警告也算失败）, `--fingerprint-mode strict\|fast`, `--json` |
| `spechelix prove <id>` | 运行门禁、校验结构化报告并记录证据 | `--gate ID`（可重复）, `--all`（默认）, `--timeout 1..3600`, `--json` |
| `spechelix review <id>` | 记录非作者评审、raise/resolve findings | `--reviewer`, `--mode independent\|adversarial`, `--verdict pass\|changes-requested`, `--notes`, `--finding ID:SEVERITY:SUMMARY`（可重复）, `--resolve ID`（可重复）, `--json` |
| `spechelix task <id> <task>` | 勾选/重开任务 | `--undone`, `--json` |
| `spechelix trace <id>` | 追溯链 | `--json` |
| `spechelix archive <id>` | 当前树重跑全部门禁并校验、合并、归档 | `--json` |
| `spechelix rebase <id>` | 接受当前规范基线；重叠需求需显式确认 | `--reason`（必填）, `--accept-overlap REQ_ID`（可重复，仅列实际重叠 ID）, `--json` |
| `spechelix retrack <id>` | 只升不降地提高轨道并记录历史 | `--track standard\|deep`, `--reason`（必填）, `--json` |
| `spechelix doctor` | 完整性/一致性/归档全字段与溯源诊断 | `--json` |

全局：`-C/--root <dir>`，`--version`，`--help`。

### 指纹诊断（v0.5.0 PR-01，默认关闭）

`spechelix --diagnostics <command> …` 开启一次指纹观测（全局旗标放在子命令之前）。不加该旗标时不读计时器、不输出、返回值与 JSON 均不变。开启后在 stderr 追加一行 JSON：

```text
{"fingerprint_diagnostics": {"compute_calls": 1, "git_subprocess_count": 5, "git_subcommands": {"branch": 1, "head": 1, "ls_files": 1, "status": 1, "top_level_probe": 1}, "timings_ms": {"enumerate": 12.3, "content_hash": 4.5, "binding": 0.8, "git_audit": 9.1, "total": 28.4}, "timings_note": "stage timings overlap and must not be added"}}
```

- `git_subcommands` 按类别计数：`top_level_probe`、`ls_files`、`head`、`branch`、`status`、`other`；只记类别与次数，不记原始命令、环境或文件内容。
- `timings_ms` 是各阶段累计毫秒。阶段之间存在包含关系（`total` 包含其他阶段，`enumerate` 与 `content_hash` 分别计时），**不可相加**。
- 正常路径 stderr 只有这一行；错误路径保留既有错误文字与退出码，最后一行仍是诊断 JSON；stdout 的 `--json` 仍可独立解析。
- Python API：`with fingerprint_diagnostics() as diag:` 后用 `diag.to_dict()` 读取；嵌套上下文、异常与下一次调用互不串数据。
- PR-02 后，默认查询共享一次源树采集与 Git 顶层探测（`top_level_probe` 1 次、总 Git 子进程 5 次）。默认关闭时新路径也不读取计时器；`ReadScope(measure_timing=True)` 仅用于显式测量脚本。
- 诊断只帮助定位（例如 10k 文件 p95 的耗时在枚举或 Git 子进程），不是性能验收的唯一证据，也不改变 `digest`/`code_digest` 的语义。

### 查看指纹回退原因（v0.5.0 PR-05）

日常使用 `spechelix check` 即可。显式请求 `fast` 只用于排查指纹问题，当前所有平台均严格回退。Windows USN 日志可能漏掉未刷盘的内存映射写入，镜像原型只在测试中使用。G2 加速目标未达标。

```powershell
spechelix check bench-change --fingerprint-mode fast --json
```

只有显式请求 fast 才会增加顶层 `fingerprint_mode: "fast"`。查看各变更的 `fingerprint` 对象即可判断实际执行路径。

| 字段 | 当前含义 |
|---|---|
| `requested_mode` / `effective_mode` | 请求 `fast`，实际执行 `strict` |
| `fallback_reason` | Windows 下通常为 `usn-mmap-unobservable`，即日志无法证明内容未变化。这是回退原因，不表示检测到了映射写入 |
| `hit_source` / `watcher_continuous` | 分别为 `null` 和 `false`，未使用缓存命中或监听连续性 |
| `full_read_files` / `rehashed_files` | 完整读取覆盖的文件数等于 `file_count`。增量重算清单为空，文件数不按读取次数累加 |
| `git_audit_stale` | `false`，Git 审计信息来自本轮采集 |

显式 `fast` 在返回前再次核对文件内容、Git 选入的路径集合和变更绑定输入，可能比默认检查更慢。还会核对本轮任务、评审、最新证据、报告、规范和风险配置。发现变化时丢弃报告，整轮重试一次。若仍提示输入不稳定，请等待写入结束后重新运行 `check`。

- 默认 `check --json` 和显式 `--fingerprint-mode strict` 均保持原有 JSON 结构。
- `check --strict` 表示“警告也失败”，与 `--fingerprint-mode fast` 同用时退出码为 2。`prove`、`archive`、`review` 不接受该指纹选项。
- Python API 的 `FingerprintService.compute(mode="fast")` 同样执行严格回退。传入的变更目录必须属于该工作区的活跃变更，跨工作区输入会被拒绝。`FingerprintResult.to_dict()` 提供上述诊断和当前 `digest`、`code_digest`、`file_count`、`track`、`git`。

### JSON 输出速览

- `new --json`: `{ok, change: ChangeReport}`
- `check [id] --json`: `{ok, strict, changes: [ChangeReport]}`；显式 fast 另加顶层 `fingerprint_mode` 与每个变更的 `fingerprint` 诊断对象。
- `next --json`: `{ok, changes: [{id,title,track,phase,next_steps}]}`
- `prove --json`: `{change, passed, purpose:"prove", results: [{gate,purpose,passed,exit_code,timed_out,fingerprint_changed,fingerprint,duration_ms,recorded_at,evidence_path,detail,command,result,result_error,report_path,report_sha256}]}`；`result` 是 `{tests_run,tests_passed,tests_failed,tests_errors,tests_skipped}` 或 `null`。
- `review --json`: `{change,reviewer,mode,verdict,fresh,recorded_at,evidence_path,fingerprint}`
- `review --json`（v0.3 追加）: `findings`（本次新提）, `resolves`, `open_blocking_findings`；`review` 记录 JSON 还保存 `findings[{id,severity,summary}]` 与 `resolves[]`。
- `trace --json`: `{change, requirements:[{id,title,operation,capability,statement,acceptance:[{id,title,coverage,gates[]}],tasks[]}], reviews[], findings[], issues[]}`
- `archive --json`: 成功 `{ok:true, change_id, archive_path, merged_capabilities, specs_before, specs_after, manifest, reverified:true, reverification:[{gate,passed,exit_code,recorded_at,evidence_path}]}`（`reverification[].evidence_path` 为归档目录内相对路径）；被阻断时 `{ok:false, error, change: ChangeReport}` 且退出 1（含重跑失败时的新证据状态）。
- `rebase --json`: `ChangeReport`；`status --json` 看板；`doctor --json` `{ok, project, generator_version, canonical_capabilities, active_changes, archived_changes, errors, warnings, compatibility}`（`compatibility` 为 v0.4 追加，见下）。

**`doctor` 只读 `compatibility` 体检（v0.4）**：`doctor --json` 的 `compatibility` 对象字段为 `status`（`current` / `update-available` / `unsupported`）、`cli_version`、`project_generator_version`、`generator_matches_cli`、`fingerprint_policy_version`、`active_changes`、`active_gates_schemas`（如 `{"2": 1}`）、`legacy_reviews_without_findings`（缺 findings/resolves 字段的旧 review 记录数；仍兼容无需迁移）、`archived_changes`、`archive_policy_versions`（如 `{"1": 4}`）、`legacy_archives_without_reverification`、`unsupported_items`、`recommended_actions`、`notes`。它只读取 `config.json`、活跃 `gates.json`、review 记录与归档 manifest，**不写任何文件、不自动迁移、不改变 `check`/`prove`/`archive` 语义**；`doctor.ok` 仍只由归档/工作区完整性错误决定。活跃 gates schema 不是 2（包括旧 schema 1 或未来 schema）会进入 `unsupported_items` 并给出手工升级动作（`check`/`prove` 照旧拒绝）；旧 v0.1 归档（policy_version 1）不算 unsupported，只统计为 legacy 并给出 `notes`。生成器版本与 CLI 不同提示 `update-available`，可人工决定是否 `init --force` 刷新 Agent 托管文件。人类 `doctor` 输出会打印 `compatibility:` 摘要与 `[ACTION]`/`[INFO]` 行。

`ChangeReport` 字段：`id,title,track,author,phase,verified,can_archive,baseline_stale,tasks{done,total},gates{passed,total},acceptance{covered,total,by_criterion[]},issues[{code,message,severity,hint?}],next_steps[],gate_statuses[],reviews[],findings[{id,severity,summary,status,blocking,raised_by,raised_mode,raised_at,raised_in_fingerprint,resolved_by,resolved_at,resolved_in_fingerprint}],requirements[],task_list[]`。

## 6. 证据、过期与评审

- `prove` 绑定当前指纹；**之后编辑源码、测试、宪章、proposal、design、delta、gates、变更 track、已接受基线/快照**都会使旧证据 stale；用 `check` 可以看到 `evidence-stale`，然后重新 `prove`。任务勾选与证据/报告文件本身不改变指纹（报告写入在 `.spechelix/` 内）。
- **结构化结果**：exit 0 不等于通过。`prove` 删除旧报告后运行命令，再解析 `junit-xml` 或 `spechelix-json`；0 个用例、任意 skipped/failed/errored、计数不一致、报告缺失/无效都使门失败。报告文件哈希纳入证据，事后修改报告会使证据 `invalid`。
- 标准/深度变更中，证据 stale 后旧评审也失效，需要重新评审（因为评审绑定的是旧输入）。
- 评审结论为 `changes-requested` 时不要试图让另一个评审人的 pass 覆盖；必须由提出者重审并记录 pass。`review` 拒绝作者自评（按 trim + 大小写不敏感比较）；手写 JSON 绕过 CLI 同样会被 `check` 拒绝。
- **结构化 findings（v0.3）**：评审人用 `--finding F1:blocker:summary` 提出问题，严重度为 `blocker|major|minor`。`pass` 记录不得新提 blocker/major；`changes-requested` 可提任意。未关闭的 blocker/major 跨指纹保留并阻断归档；任何其他评审人的 fresh pass 都不能清除。只有**原评审人**（trim+casefold）可以在**后续记录**中用 `--resolve F1` 关闭，且该记录必须位于与原提出不同的指纹（在改动并重新证明之后）。同一指纹关闭会报错；未知/重复/非原评审人 resolve 也会报错。open minor 只形成 warning（`--strict` 下失败），不阻断归档。finding ID 在变更内唯一（`F1`…），旧记录没有 findings 字段视为空。
- **Deep 双评审人**：deep 两种模式的有效 fresh pass 必须来自不同归一化 reviewer 名；同一人（含大小写/空白变体）两条 pass 仍报 `dual-mode-reviewer-separation`。这只是归因约束，不认证身份；单评审人团队无法完成 deep。
- `prove` 运行期间源码/工件被修改（哈希变化）则该门直接失败，即使退出码为 0。PR-03 起每个门禁开始前与报告校验后都独立重读 manifest/gates 并重算指纹；门禁中改 track、baseline、规格或 gates 也会失败；门禁间指纹漂移则不启动下一门禁。
- **有界输出与超时（PR-06）**：每条流增量计算 SHA-256/字节/行数并保留首尾各 4000 个解码字符；stdout/stderr 各有读取线程。超时后仍并发排空已产生的输出，Windows 用 Job Object 清理整个后代树，POSIX 用独立进程组；触发清理后的总预算为 10 秒。读线程异常/取消、清理失败或超出预算会写 `capture_complete=false` 并使门禁失败。新的原始字节摘要只包含程序实际输出，不再包含超时或启动说明；这使新旧证据在该失败场景的摘要口径不同，但旧证据仍可读取。
- 本地证据文件是普通 JSON + 哈希，可以手工改；**这不是抗恶意公证**。请用分支保护与 CI 中重新运行 `spechelix check`/`prove` 建立组织信任锚。

## 7. 并发、rebase 与失败恢复

场景：A、B 两个变更都基于 `auth` 的同一规范快照创建；A 先归档。此时 B 的 `check` 返回 `baseline-stale` 并拒绝归档。

1. 检查 B 的 delta 与 A 引入的新规范是否语义冲突。变更创建时保存了目标规范的基线快照（`.spechelix/changes/<id>/baseline/<cap>.md`）；不要手改它。
2. 先直接运行 `spechelix rebase B --reason "说明为何需要接受新基线"`：
   - 若 B 只 ADDED 新需求，或只改/删了 A 未触碰的条款：rebase 成功，基线/快照与 history 更新；
   - 若 B 的 MODIFIED/REMOVED 条款在 A 之后已变化（或当前规范缺失/基线快照缺失），rebase **拒绝**并列出重叠 ID；它不会想当然地覆盖 A 的条款。
3. 对重叠项：把当前规范文本（A 的变化）并入 B 的完整替换条款/删除理由，再逐条接受：
   `spechelix rebase B --reason "已把 A 的刷新令牌撤销并入 B" --accept-overlap FR-001`
   没有 `--accept-overlap all`；未列全所有重叠 ID、或列了不重叠的 ID 都会报错。rebase 成功后，基线哈希/快照进入输入指纹，**旧证据与旧评审全部 stale**，必须重新 `prove` 与评审；`check` 若发现 delta 已不合法（例如 MODIFIED 的目标被删除、ADD 的 ID 已存在），报 `delta-conflict`，需改规格。
4. 只有重新证明/评审后 `check` 为 verified，才能 `archive`；归档还会再重跑全部门禁。

**锁**：`prove`/`review`/`task`/`rebase`/`retrack`/`archive` 会获取 `.spechelix/locks/<change>.lock`（`O_CREAT|O_EXCL`，内容含 operation/pid/host/time/nonce）。同一变更的并发操作只有一个能进行，其他立即得到退出码 2 的 `locked` 错误且不丢已完成写入；正常结束或异常退出都会释放自己持有的锁。`archive` 还必须在变更锁之后获取**工作区级** `.spechelix/locks/archive.lock`：不同变更并发归档（可能修改同一能力）被串行化；拿不到的一方立即报 "Another archive is already in progress"，须等前者结束后重新 `check`（基线可能已 stale，按要求 rebase/重新举证）。归档的合并、`specs_before` 与写前 CAS 使用同一份规范快照；写回前若规范字节已被外部改动则 CAS 失败且不写任何文件。崩溃遗留的锁不会被自动抢占：`doctor` 会列出锁文件与持有者信息；确认没有进程运行后由人删除。锁是本地单写者协议，不是跨主机/NFS 租约。

**归档重跑**：`archive` 通过初检后，会删除旧报告并在当前代码树上重跑全部配置门禁（记录 `purpose:"archive"` 的新证据）。若重跑失败/超时/工作区变化或结构化报告不绿，归档被拒且规范字节不变；此时最新证据是失败的，修复后需重新 `prove` 再归档。成功后归档 manifest 写入 `archive_reverification` 记录本次重跑结果与指纹。

归档目录沿用写入机器的本地日期。`archived_at` 与 `archive_reverification.performed_at` 保留该机器的 UTC 偏移（包括 `+00:00`），`doctor` 按时间先后检查能力链。旧版 `Z` 时间戳没有记录写入机器的偏移，目录日期只校验是否在 UTC−12 至 UTC+14 的可能日期内。重验证据的 300 秒校验保持原样。

归档中途失败（如磁盘/写 manifest 错误）时，`archive` 尽力回滚规范与目录并报错；修复后重试。没有 `doctor --repair`；`doctor` 用于检出规范/归档损坏、manifest 字段集/元数据/操作/策略版本与归档 change.json 不一致、`archived_at` 与归档日期、`acceptance_covered` 与 delta/重跑门禁、`evidence_digest` 与 artifact、`archive_reverification` 与归档 evidence/报告、能力哈希链断裂、当前规范偏离最新归档或无归档来源、锁文件，不自动修数据。旧 v0.1 归档（policy_version 1、无 `archive_reverification`）仍兼容校验。

## 8. CI 与团队使用建议

在 CI 中作为必过检查（示例）：

```yaml
- run: pip install .
- run: spechelix check --strict --json
- run: spechelix doctor --json
```

CI 不应只跑 `check` 就声明测试通过——`check` 读取已有证据；要独立建立信任，应在受保护 CI 环境中重新运行 `prove` 或 `archive`（会在当前树重跑门禁）再 `check`。详见 [`SECURITY.md`](../SECURITY.md) 与 [`docs/limitations.md`](limitations.md)。

## 9. 故障排查

| 现象 | 处理 |
|---|---|
| `not initialized` | 在仓库根执行 `spechelix init`，或用 `-C <root>` |
| `baseline-stale` | 另一变更改了规范；先 `rebase --reason`，若报重叠则并入当前文本后逐条 `--accept-overlap ID`，再重新 `prove`/评审 |
| `delta-conflict` | delta 在当前规范上不成立（如 ADD 已存在）；修改规格并重新证明/评审 |
| `evidence-stale` | 输入已变；重新 `spechelix prove` |
| `review-required` | 需要非作者在当前输入上记录评审；确认 `--mode` 与轨道匹配 |
| `open-tasks` | 完成切片并用 `spechelix task` 勾选 |
| `invalid-gates` / `unmapped-gate` | 按错误消息修 `gates.json`（当前版本 v0.4 需要 schema 2 + 严格 report）的字段/AC ID，再 `prove` |
| `gate-failed` 但 exit_code=0 | 查看证据里的 `result`/`result_error`：skipped、零用例、failed/errors 或报告无效；若 `output.capture_complete=false`，看 `output.capture_error`（读线程/清理/10 秒期限），修门禁或运行环境后重跑；不要改 evidence 文件 |
| `locked` | 同一变更有其他操作正在运行；等待后重试。崩溃后才由人确认并移除 `.spechelix/locks/<change>.lock` |
| `baseline-snapshot-invalid` | 基线快照缺失/被改；从版本控制恢复，或显式 `rebase --reason "refresh baseline snapshot"`（随后重新举证） |
| `doctor` 报 canonical drift / no archive provenance | 规范只能由 `archive` 修改；不要手改，恢复版本控制中的规范或走正常变更流程 |
| `archive` 被拒 | 看输出里 Blocking issues，或 `spechelix check <id> --json` |
| `doctor` 报 archive integrity failed | 归档被改动/损坏；从版本控制恢复，不要手改清单掩盖 |
| 想撤回未归档变更 | 当前版本（v0.4）仍无 `withdraw` 命令；可把变更目录移出工作区或另开新变更说明，生产使用请先确认不影响协作者（路线图） |
