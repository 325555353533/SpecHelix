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
| `gates.json` | `schema_version: 1`，`gates`: `[{id, command, acceptance, description?, timeout?}]`；`acceptance` 必须覆盖本变更全部 AC，命令可重复运行且必须在仓库根执行。 |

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
  "schema_version": 1,
  "gates": [
    {"id": "tests", "command": "python -m pytest -q", "acceptance": ["AC-001.1"], "timeout": 300}
  ]
}
```

`command` 是在仓库根通过 shell 执行的受信任项目命令（类似 `make test`）。不要写永远成功的命令；弱的测试不能靠门禁自动发现，必须由独立评审补足。

## 4. 三条轨道怎么选

| 场景 | 轨道 | 额外要求 |
|---|---|---|
| 改一处错误文案、无行为风险的局部小修 | `light` | 仍需 Why/What Changes、delta、AC、任务与至少一条真实验证门；不需要 design 与正式评审 |
| 常规功能或行为变更 | `standard` | 备选方案 + design + 一位非作者 fresh independent pass |
| 认证/支付/隐私/数据迁移/公共契约/大重构/不变量变化 | `deep` | 另需 Non-Goals、Rollback；一位非作者 independent pass + 一位非作者 adversarial pass |

不确定时选更高轨道；**不要为了让门禁通过而降档**。v0.1 的轨道在创建时写入 manifest，没有自动分类器或强制升级锁；这属于责任边界，不是机制强制。

### 小改示例（light，最短路径）

`new fix-typo --track light` → 填 proposal、一个 delta（一条需求/AC）、一条任务、`gates.json` → `prove` → `task` → `archive`。只有 4 个必填文件（proposal/delta/tasks/gates），没有设计文档或评审仪式；仍需当前输入上的真实门禁证据。

### 高风险示例（deep）

除 standard 外：提案解释非目标；设计解释回滚；至少两位不同评审人（或同一位评审人分两次）分别记录 independent 与 adversarial 的 pass。对抗评审应主动尝试绕过验收（边界值、权限、数据丢失、回滚失败等），并在 notes 写清攻击面与残余风险。

## 5. 命令参考

所有写/读项目命令都有 `--json`（诊断错误仍写 stderr 并以非零退出）；JSON 顶层包含命令语义字段，本版本未使用统一信封。退出码：`0` 成功；`1` 校验/门/归档/doctor 业务失败；`2` 用法、未初始化、未知对象或配置错误。

| 命令 | 作用 | 关键选项 |
|---|---|---|
| `spechelix init` | 初始化或 `--force` 刷新生成物 | `--project`, `--track`, `--agent generic\|claude\|codex\|cursor\|all`, `--force`, `--json` |
| `spechelix new <id> --title …` | 创建带轨道模板的变更 | `--track`, `--capability`（可重复，默认 core）, `--author`, `--json` |
| `spechelix status` | 项目看板 | `--json` |
| `spechelix next [id]` | 确定性下一步 | `--json` |
| `spechelix check [id]` | 结构/追溯/证据/评审/基线检查 | `--strict`（警告也算失败）, `--json` |
| `spechelix prove <id>` | 运行门禁并记录证据 | `--gate ID`（可重复）, `--all`（默认）, `--timeout 1..3600`, `--json` |
| `spechelix review <id>` | 记录非作者评审 | `--reviewer`, `--mode independent\|adversarial`, `--verdict pass\|changes-requested`, `--notes`, `--json` |
| `spechelix task <id> <task>` | 勾选/重开任务 | `--undone`, `--json` |
| `spechelix trace <id>` | 追溯链 | `--json` |
| `spechelix archive <id>` | 门禁复查、合并、归档 | `--json` |
| `spechelix rebase <id>` | 接受当前规范基线（并发后） | `--reason`（必填）, `--json` |
| `spechelix doctor` | 完整性/一致性诊断 | `--json` |

全局：`-C/--root <dir>`，`--version`，`--help`。

### JSON 输出速览

- `new --json`: `{ok, change: ChangeReport}`
- `check [id] --json`: `{ok, strict, changes: [ChangeReport]}`
- `next --json`: `{ok, changes: [{id,title,track,phase,next_steps}]}`
- `prove --json`: `{change, passed, results: [{gate,passed,exit_code,timed_out,fingerprint_changed,fingerprint,duration_ms,recorded_at,evidence_path,detail,command}]}`
- `review --json`: `{change,reviewer,mode,verdict,fresh,recorded_at,evidence_path,fingerprint}`
- `trace --json`: `{change, requirements:[{id,title,operation,capability,statement,acceptance:[{id,title,coverage,gates[]}],tasks[]}], reviews[], issues[]}`
- `archive --json`: 成功 `{ok:true, change_id, archive_path, merged_capabilities, specs_before, specs_after, manifest}`；被阻断时 `{ok:false, error, change: ChangeReport}` 且退出 1。
- `rebase --json`: `ChangeReport`；`status --json` 看板；`doctor --json` `{ok, project, generator_version, canonical_capabilities, active_changes, archived_changes, errors, warnings}`。

`ChangeReport` 字段：`id,title,track,author,phase,verified,can_archive,baseline_stale,tasks{done,total},gates{passed,total},acceptance{covered,total,by_criterion[]},issues[{code,message,severity,hint?}],next_steps[],gate_statuses[],reviews[],requirements[],task_list[]`。

## 6. 证据、过期与评审

- `prove` 绑定当前指纹；**之后编辑源码、测试、宪章、proposal、design、delta、gates 或变更 track**都会使旧证据 stale；用 `check` 可以看到 `evidence-stale`，然后重新 `prove`。任务勾选与证据文件本身不改变指纹。
- 标准/深度变更中，证据 stale 后旧评审也失效，需要重新评审（因为评审绑定的是旧输入）。
- 评审结论为 `changes-requested` 时不要试图让另一个评审人的 pass 覆盖；必须由提出者重审并记录 pass。`review` 拒绝作者自评。
- `prove` 运行期间源码/工件被修改（哈希变化）则该门直接失败，即使退出码为 0。
- 本地证据文件是普通 JSON + 哈希，可以手工改；**这不是抗恶意公证**。请用分支保护与 CI 中重新运行 `spechelix check`/`prove` 建立组织信任锚。

## 7. 并发、rebase 与失败恢复

场景：A、B 两个变更都基于 `auth` 的同一规范快照创建；A 先归档。此时 B 的 `check` 返回 `baseline-stale` 并拒绝归档。

1. 检查 B 的 delta 与 A 引入的新规范是否语义冲突。
2. 若仍成立：`spechelix rebase B --reason "说明 B 与 A 独立且仍满足新基线"`；基线哈希更新，history 追加事件。
3. 重新 `check B`：若 delta 变得非法（例如 ADD 了 A 已加的 ID），报 `delta-conflict`，必须修改规格/提案后重新证明与评审。
4. 若有效，evidence/review 是否仍 fresh 取决于指纹是否变化（规范主文件不在指纹内；delta/源码变化才失效）。最终 `prove`/`archive` 之前请以 `check` 为准。

归档中途失败（如磁盘/写 manifest 错误）时，`archive` 尽力回滚规范与目录并报错；修复后重试。没有 `doctor --repair`；`doctor` 用于检出规范/归档损坏，不自动修数据。

## 8. CI 与团队使用建议

在 CI 中作为必过检查（示例）：

```yaml
- run: pip install .
- run: spechelix check --strict --json
- run: spechelix doctor --json
```

CI 不应只跑 `check` 就声明测试通过——`check` 读取已有证据；要独立建立信任，应在受保护 CI 环境中重新运行 `prove`（或直接运行项目测试）再 `check`。详见 [`SECURITY.md`](../SECURITY.md) 与 [`docs/limitations.md`](limitations.md)。

## 9. 故障排查

| 现象 | 处理 |
|---|---|
| `not initialized` | 在仓库根执行 `spechelix init`，或用 `-C <root>` |
| `baseline-stale` | 另一变更改了规范；检查重叠后 `rebase --reason` |
| `delta-conflict` | delta 在当前规范上不成立（如 ADD 已存在）；修改规格并重新证明/评审 |
| `evidence-stale` | 输入已变；重新 `spechelix prove` |
| `review-required` | 需要非作者在当前输入上记录评审；确认 `--mode` 与轨道匹配 |
| `open-tasks` | 完成切片并用 `spechelix task` 勾选 |
| `invalid-gates` / `unmapped-gate` | 按错误消息修 `gates.json` 的字段/AC ID，再 `prove` |
| `archive` 被拒 | 看输出里 Blocking issues，或 `spechelix check <id> --json` |
| `doctor` 报 archive integrity failed | 归档被改动/损坏；从版本控制恢复，不要手改清单掩盖 |
| 想撤回未归档变更 | v0.1 无 `withdraw` 命令；可把变更目录移出工作区或另开新变更说明，生产使用请先确认不影响协作者（路线图） |
