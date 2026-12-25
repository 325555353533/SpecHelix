# SpecHelix 术语表

本表只定义领域语言；实现细节与操作步骤见 [`docs/architecture.md`](docs/architecture.md) 与 [`docs/usage.md`](docs/usage.md)。

| 术语 | 定义 |
|---|---|
| **Workspace（工作区）** | 一个被 `.spechelix/` 初始化的代码仓库；全部 SDD 状态的唯一权威范围。 |
| **Constitution（宪章）** | 工作区级、由人拥有的使命、不可变不变量与质量底线。它约束所有变更；不得为了通过门禁而临时改写。 |
| **Capability（能力）** | 一组相关行为的稳定命名空间（如 `auth`、`billing`）。每个能力至多有一份规范主文件。 |
| **Canonical Spec（规范主文件）** | `.spechelix/specs/<capability>/spec.md`，记录当前已归档、生效的需求及验收标准；只由 `archive` 修改。 |
| **Change（变更）** | 一次可审计的意图单位，位于 `.spechelix/changes/<change-id>/`；包含提案、设计（按轨道）、增量规格、任务、门禁与证据。 |
| **Delta Spec（增量规格）** | 用 ADDED / MODIFIED / REMOVED 表达对某一能力规范主文件的提议修改；归档时确定性合并。 |
| **Requirement（需求）** | 带全局唯一稳定编号的规范条款（如 `FR-001`），必须以 MUST/SHALL 陈述可观察义务。 |
| **Acceptance Criterion（验收标准，AC）** | 一条可证伪的 Given/When/Then 场景（如 `AC-001.1`）；它是需求与验证门之间的锚点。 |
| **Task（任务）** | 对某个增量需求的实现切片（如 `T001`），必须引用需求编号；复选框是进度记录，不是完成证明。 |
| **Gate（门禁）** | 在 `gates.json` 中配置的一条验证命令，映射到一或多个 AC；由 `prove` 显式运行。 |
| **Evidence（证据）** | `prove` 生成的一条不可变记录：命令、退出码、时间、耗时、输出摘要、Git 快照与输入指纹。 |
| **Fingerprint（输入指纹）** | 对宪章、提案、设计、增量规格、门禁定义与整棵源码树计算的 SHA-256；任一输入变化都会让旧的证据与评审失效（stale）。 |
| **Review（评审）** | 非作者在特定输入指纹上记录的独立或对抗性审查结论；作者不得评审自己的变更。 |
| **Track（轨道）** | 风险自适应的流程强度：`light`、`standard`、`deep`。三条轨道共享同一权威源、状态语义与证据规则。 |
| **Phase（派生阶段）** | 由工件与证据推导的状态：`draft → specified → planned → in_progress → implemented → verified`；不是可手改的字段。 |
| **Verified（已验证）** | 当前输入上所有必要结构检查、任务完成、门禁证据与评审都满足；才允许进入归档。 |
| **Baseline（基线）** | 创建变更时记录的目标能力规范主文件 SHA-256；用于发现并发规格变化。 |
| **Rebase（变基）** | 在审查重叠后，显式声明当前规范基线仍适用于本变更并更新基线哈希的受审计操作；不重写规范正文，也不豁免门禁。 |
| **Archive（归档）** | 重新检查、合并增量、移动变更目录并写入不可变清单（前后哈希、证据摘要、artifact 哈希）的原子操作。 |
| **Archive Manifest（归档清单）** | `.spechelix/archive/<date>-<id>/manifest.json`，归档审计的机器可读记录；`doctor` 会核验其 artifact 哈希。 |

## 状态语义速查

| Phase | 含义 |
|---|---|
| `draft` | 提案或增量规格不完整/有结构错误，或规范基线冲突导致无法合并。 |
| `specified` | 规格与提案有效，但设计文档或任务计划尚未满足该轨道要求。 |
| `planned` | 计划有效，尚无已完成任务。 |
| `in_progress` | 部分任务已完成，仍有开放任务。 |
| `implemented` | 所有任务已勾选，但门禁或评审尚未全部满足。 |
| `verified` | 当前输入上的所有检查通过，可归档。 |
