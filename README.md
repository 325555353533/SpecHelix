# SpecHelix

<p align="center">
  <img src="docs/assets/spec-helix-banner.svg" alt="SpecHelix — 想清楚，管好变更，证明做对" width="100%">
</p>

<p align="center">
  <img alt="Version v0.4.0" src="https://img.shields.io/badge/version-v0.4.0-0f766e?style=for-the-badge">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&amp;logo=python&amp;logoColor=white">
  <img alt="Zero runtime dependencies" src="https://img.shields.io/badge/runtime%20deps-0-0f766e?style=for-the-badge">
  <img alt="Offline CLI" src="https://img.shields.io/badge/offline-yes-1d4ed8?style=for-the-badge">
  <img alt="No telemetry" src="https://img.shields.io/badge/telemetry-none-475569?style=for-the-badge">
</p>

> **让普通人也能写出规范的代码。**

SpecHelix 是一套面向 AI 时代的**规格驱动开发（SDD）框架**：把“想清楚 — 管好变更 — 证明做对”变成普通人也能照着走的流程。它不依赖某个模型或 IDE，不靠 Agent 自评；用仓库原生的 Markdown/JSON 工件和确定性的命令行内核，让代码、文档与验证证据保持一致。

> [!IMPORTANT]
> **当前版本：v0.4.0** · Python ≥ 3.11 · 运行时零第三方依赖 · 离线可用 · 无遥测
>
> **当前阶段：研发阶段** —— 还不是成熟稳定的生产产品。v0.4.0 是已通过本机独立复验的工程基线；v0.5.0 正在研发，PR-07～PR-14 与 v0.6/v0.7 尚未完成，当前适合愿意使用 CLI/Agent 的开发者提前试用。
>
> **开发进度：v0.5.0 进行中**（PR-01～PR-04 已完成并通过本机独立复验；PR-05 正确性收口已完成并通过独立复核，G2 性能目标未达标；PR-06 有界捕获已完成实现与本地验证，1GB 单流/双流慢测通过；PR-07～PR-14 待实施）。**v0.5.0 尚未发布。**
>
> **许可：自本版本起采用 [SpecHelix No-Claude Non-Commercial License 1.0](LICENSE)：仅允许非商业使用，禁止 Anthropic / Claude 使用（见 [No Claude 声明](NO-CLAUDE.md)）。截至 commit 206deb8（2026-12-27）的历史副本仍为 [MIT License](LICENSE-MIT)。**

<a id="contents"></a>

## 目录

- **了解项目**：[我们的目标](#goal) · [为什么是 SpecHelix](#why) · [核心能力](#capabilities) · [一条可审计的交付链](#flow)
- **上手与进度**：[快速开始](#quickstart) · [最新开发进度](#progress) · [阶段目标与方向规划](#roadmap) · [命令速查](#commands) · [三轨政策](#tracks)
- **工程质量**：[工程与质量](#quality) · [仓库结构](#layout) · [已知边界](#limits) · [历史与证据](#history) · [一起开发](#contribute) · [License](#license)

<a id="goal"></a>

## 我们的目标

我们想做的不是又一个只给专家看的提示词包，而是**让不懂规格、证据和复杂流程的人，也能在 AI 的帮助下写出规范、可验证、可维护的代码**。

- **规范**：需求、验收标准、任务、测试与证据有稳定的编号和可追溯关系，不靠口头约定。
- **可验证**：每个“完成”都由真实命令和结构化报告签发，过期证据会被自动识别；Agent 自述不算证明。
- **可维护**：一个仓库内的权威源、清晰的变更与归档记录，让后来的人知道为什么改、改了什么、凭什么说它是对的。

当前仍是**面向愿意使用 CLI/Agent 的开发者的工程阶段**，离“零门槛的普通人产品”还有距离。按后续路线，v0.6 将验证测试是否真正覆盖需求，v0.7 将补齐新用户引导、上游导入、可视追溯和真实外部试用。

<a id="why"></a>

## 为什么是 SpecHelix

SpecHelix 把三股力量拧成一条可审计的交付链：

- **Intent（想清楚）**：吸收 Superpowers 的澄清、备选比较、TDD 与独立评审纪律；
- **Flow（管规格与变更）**：融合 Spec Kit 的宪章/规格/计划/任务生命周期与 OpenSpec 的提案/增量/归档；
- **Proof（证明做对）**：无 LLM 的确定性内核校验追溯、真实运行验证门，并把证据绑定到当前输入指纹，阻断自评与过期证据。

上游项目只作为机制与公开格式的研究对象；本仓库不打包、不复制其代码，也不冒充官方插件。详见 [研究综合](research/SYNTHESIS.md)、[兼容与归属](docs/compatibility.md) 与 [第三方声明](THIRD_PARTY_NOTICES.md)。

<a id="capabilities"></a>

## 核心能力

- **单一权威源**：`.spechelix/` 内的宪章、规范主文件、变更、证据、评审、归档都是开放的 Markdown/JSON，可读、可 diff、可审计。
- **需求 → 验收 → 任务 → 门禁 → 证据**：稳定需求 ID 与 AC ID；`MODIFIED` 全量替换、`REMOVED` 说明理由；全局唯一性与覆盖校验。
- **真实证据而非自述**：`prove` 执行真实命令，记录退出码、耗时、输出摘要、Git 快照、输入指纹与结构化检查计数；运行中输入被改动则该次失败。
- **结构化结果契约（gates schema 2）**：每个门必须写 JUnit XML 或 `spechelix-json` 报告；退出码为 0 但 skipped>0、run=0、failed/errors>0、报告缺失或被篡改，一律不算通过。
- **输入变即过期**：源码、测试、宪章、提案、设计、增量规格、门禁定义、已接受基线/快照或轨道变化后，旧证据与旧评审自动 stale；rebase 后必须重新证明与评审。
- **归档当前树重跑**：`archive` 会持锁删除旧报告并在当前代码树上重跑全部 gates；任一门失败或运行中工作区改变，归档被拒且规范字节不变。
- **单写者锁与并发保护**：同一变更的写操作有本地锁；创建变更时保存规范基线快照，其他变更先归档会造成 `baseline-stale`；跨变更归档另有工作区锁与 CAS。
- **非作者评审与 findings 闭环**：`standard` 需要独立评审，`deep` 另需对抗评审且来自不同评审人；finding 只有原评审人能在改动后的新指纹上关闭。
- **风险自适应三轨**：`light` / `standard` / `deep` 共享同一状态机与证据语义，按风险缩放文档与评审强度；`light` 只能新增需求，已有需求的修改必须升档。
- **工具中立、低负担**：一条 CLI + 一份 Agent 技能 + `AGENTS.md` 托管块，CLI 支持 `--json` 与 0/1/2 退出码；不锁定模型或 IDE。

<a id="flow"></a>

## 一条可审计的交付链

```mermaid
flowchart LR
    P["想清楚<br/>提案 · 备选 · 设计"] --> S["写成规格<br/>需求 · 验收标准"]
    S --> T["拆成任务<br/>切片 · 门禁"]
    T --> V["真实运行<br/>prove · 结构化报告"]
    V --> R["非作者评审<br/>review · findings"]
    R --> A["归档并追溯<br/>archive · trace"]
    A -. 输入变化后重新证明 .-> P
```

每个环节都落成可读、可 diff 的 Markdown/JSON 工件；证据只在当前输入指纹上有效，门禁失败、报告缺失或输入发生变化都会阻断归档。

<a id="quickstart"></a>

## 快速开始

```powershell
# 在仓库根目录：安装开发环境
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"

# 1) 在任意项目根目录初始化
spechelix init --project "My Product" --track standard --agent all

# 2) 开一个变更
spechelix new add-login --title "Add session expiry" --track standard --capability auth --author "Alice"

# 3) 按提示编辑 .spechelix/changes/add-login/ 下的 proposal / design / specs / tasks / gates
spechelix next add-login

# 4) 运行真实验证，记录证据；完成每个任务切片后再勾选
spechelix prove add-login --all
spechelix task add-login T001

# 5) 由作者之外的人审查并记录
spechelix review add-login --reviewer "Bob" --mode independent --verdict pass --notes "检查了 AC、改动、证据与残余风险"

# 6) 校验、追溯、归档
spechelix check add-login
spechelix trace add-login
spechelix archive add-login
spechelix doctor
```

`gates.json`（v0.2 起 schema 2 必填；v0.4 使用严格 JUnit/JSON 校验）必须为每个门声明结构化报告，例如：

```json
{
  "schema_version": 2,
  "gates": [
    {
      "id": "tests",
      "command": "python -m pytest -q --junitxml=.spechelix/changes/add-login/evidence/reports/tests.xml",
      "acceptance": ["AC-001.1"],
      "report": {"format": "junit-xml", "path": "evidence/reports/tests.xml"}
    }
  ]
}
```

非 pytest 项目可使用 `report.format = "spechelix-json"` 写入小 JSON 计数信封；精确格式与边界见 [使用手册](docs/usage.md)。

> Windows 下 `.\.venv\Scripts\spechelix` 可直接调用；Linux/macOS 用 `.venv/bin/spechelix`。详细语法、三轨规则、JSON 契约、并发与故障排查见 [使用手册](docs/usage.md)。

仓库带有一个**用 SpecHelix 自己开发并归档**的完整示例：[`examples/`](examples/)。在示例目录执行 `spechelix status`、`spechelix trace ...` 或 `spechelix doctor` 可以直接检查。

<a id="progress"></a>

## 最新开发进度（v0.5.0，开发中）

| 工作项 | 内容 | 状态 |
|---|---|---|
| PR-01 | 把旧版指纹行为冻结为可执行 Golden Digest 契约与默认关闭的诊断 | 已完成 |
| PR-02 | 一次只读操作只采集一次源树，变更工件仍独立重读 | 已完成 |
| PR-03 | 每个门禁前后独立重新核验，防止检查间隙的输入漂移 | 已完成 |
| PR-04 | 可丢弃的 SQLite 影子索引、工作区身份、发布锁与 Windows/Git 边界防护 | 已完成并通过本机独立复验 |
| PR-05 | 指纹诊断与严格回退：USN 镜像只留测试原型，正式 fast 全部严格完整读取 | 正确性收口已完成并通过独立复核；**G2 性能目标未达标** |
| PR-06 | 有界捕获门禁输出：64 KiB 分块、双流并发、Job Object/进程组清理、10 秒清理期限 | 已完成实现与本地验证（1GB 慢测通过；独立复核见提交证据） |
| PR-07～PR-14 | argv 门禁、schema 3 迁移、归档恢复、模块拆分、维护路径、发布真实性与九环境 CI | 待实施 |

> v0.5.0 的 fast 路径没有达到 100 倍性能目标：Windows NTFS USN 日志无法观测未刷盘的内存映射写入，正式路径已全部回退为严格完整读取，并在返回前再次核对内容、文件集合与绑定输入。旧性能数据已作废，G2 如实记录为未达标。

<a id="roadmap"></a>

## 阶段目标与方向规划

完整的方向规划与验收跟踪工作簿在 [docs/planning/SpecHelix-实施与验收跟踪表.xlsx](docs/planning/SpecHelix-实施与验收跟踪表.xlsx)（说明见 [docs/planning/README.md](docs/planning/README.md)）。它是 v0.5.0 实施前的冻结规划模板（基线 v0.4.0 / commit `45d2f26`）；工作簿的空白状态栏不代表当前进度，当前实际进度以上文与 git 提交记录为准。

### 阶段目标

- **阶段 0（完成）**：冻结 v0.4.0 基线、性能数据、契约与验收口径，不直接改变产品行为。
- **阶段 1–2（PR-01～PR-05，可信读取基础）**：把旧行为冻结成可执行契约；一次只读操作只采集一次源树；每个门禁前后独立严格核验；建立可丢弃的 SQLite 影子索引；实现可解释的快速命中与严格回退。当前 PR-01～PR-04 已完成，PR-05 正确性收口已完成，G2 性能目标待未来可信路径重新证明。
- **阶段 3–4（PR-06～PR-09，执行、迁移与恢复）**：PR-06 有界捕获门禁输出已完成（1GB 单流/双流慢测通过）；PR-07 默认按参数列表执行门禁、PR-08 gates schema 2→3 的只读预演/应用/回滚、PR-09 中断归档的幂等恢复与并发安全待实施。
- **阶段 5（PR-10～PR-11，可维护性）**：拆分单体服务，明确模块边界、依赖与覆盖率；提供按错误码定位、修复和复验的维护路径。
- **阶段 6 与跨阶段（PR-12～PR-13，发布证据与 CI）**：版本号、测试数、覆盖率与安装包可由原始证据重建；用九个环境连续三次真实远端运行验证。
- **综合（PR-14，发布判定）**：对同一候选汇总 G1–G12 与全部约束，只生成正式发布判定；未完成项不能补算为通过。

### 发布门槛（G1–G12）

G1 指纹契约一致；G2 可信 fast 热路径（当前未达标）；G3 1% 增量；G4 新进程 CLI/预热索引体验；G5 错误绿色防护；G6 证明与归档；G7 执行与资源上限；G8 迁移完整性；G9 归档恢复与并发；G10 历史兼容；G11 发布真实性；G12 跨平台 CI。

同时遵守：冷启动不退化；门面 ≤300 行、核心模块原则上 ≤600 行、循环依赖 0；全局覆盖率 ≥85%、关键模块 ≥90%；运行时零第三方依赖并保持旧 API/CLI/JSON 兼容；`light` 只能新增，`standard`/`deep` 保留独立评审与 findings 阻断。具体阈值与证据要求见工作簿与实施手册。

### v0.6 与 v0.7 方向（另行验收）

- **v0.6：验证测试是否真正覆盖需求** —— 把 AC → 测试 → 运行 → 证据 → 评审串联起来，区分执行、通过、已评审、有效性已验证、过期、不稳定与未验证；用 RED→GREEN、反例验证和重复性检查补强“测试绿不等于需求被覆盖”的缺口。
- **v0.7：让新用户能独立完成真实工作** —— 只读项目识别与引导、Spec Kit / OpenSpec 只读导入、可视追溯、匿名真实外部试用与一周对照；工作簿中的 M01–M10 是试用任务，不以开发者或 AI 演练替代真人。

<a id="commands"></a>

## 命令速查

| 命令 | 作用 |
|---|---|
| `spechelix init` | 初始化工作区；`--force` 只刷新生成物，不覆盖宪章/规范/变更 |
| `spechelix new <id> --title …` | 创建带轨道模板的变更，记录当前能力基线 |
| `spechelix status` / `next` | 看板与确定性下一步建议 |
| `spechelix check [id]` | 结构、追溯、覆盖、证据、评审、基线校验；退出 0/1/2 |
| `spechelix prove <id> [--gate … \| --all]` | 真实执行门禁并写证据（默认全部） |
| `spechelix review <id> …` | 记录非作者评审（independent / adversarial）；可用 `--finding ID:SEVERITY:SUMMARY` 提 finding、`--resolve ID` 由原评审人关闭 |
| `spechelix task <id> <task>` | 勾选/重开任务；`--undone` 重开 |
| `spechelix trace <id>` | 需求→AC→任务→门→证据/评审；`--json` 可自动化 |
| `spechelix archive <id>` | 当前证据门通过后合并 delta、归档、写审计清单 |
| `spechelix rebase <id> --reason "…"` | 并发规范修改后显式接受新基线 |
| `spechelix retrack <id> --track standard\|deep --reason "…"` | 只升不降地提高轨道；升档改变指纹，须重新证明与评审 |
| `spechelix doctor` | 规范/归档 artifact 完整性/适配器/活跃提示诊断 |

<a id="tracks"></a>

## 三轨政策

| 轨道 | 适用 | 必需工件（除通用外） | 必需评审 |
|---|---|---|---|
| `light` | 低风险、可逆、无安全/数据/公共 API/不变量影响的小改；**只能新增需求**，不得 MODIFY/REMOVE 既有需求（AC 不变也不够） | 无 design；提案至少 Why + What Changes | 无正式评审；命中 `sensitive_capabilities` 或改/删既有需求（含改 AC）时须 `retrack` 升档 |
| `standard` | 常规功能/行为变更 | 备选章节 + design（Approach/Risks/Verification Strategy） | 非作者 fresh `independent` pass |
| `deep` | 认证/支付/隐私、数据迁移/丢失、公共契约、跨切面架构、大重构、不变量变化 | + Non-Goals、Rollback | 非作者 fresh `independent` + `adversarial` pass，且两模式来自**不同评审人** |

所有轨道都必须有真实 delta、AC、任务映射与至少一个带绿色结构化报告的当前门禁；轻量不等于免测试。详见 [docs/architecture.md](docs/architecture.md) 与 [docs/usage.md](docs/usage.md)。

<a id="quality"></a>

## 工程与质量

- **运行时**：Python ≥ 3.11，零第三方依赖；无网络、无遥测、无自动升级。
- **v0.5.0 开发态测试**：当前工作区全量 **567 passed, 3 skipped**，综合覆盖率 **90.98%**，Ruff 通过（Windows 11 / CPython 3.12.10；PR-05、PR-06 代码与测试均已计入）。
- **v0.4.0 发布基线**：141 项 pytest 通过、覆盖率 **86.64%**；原始日志与证据见 [release-evidence](docs/release-evidence.md) 和 [`research/evaluation/logs/`](research/evaluation/logs/)。
- **开发工具**（仅 dev extra）：pytest、pytest-cov、ruff、build。
- **CI**：GitHub Actions 配置覆盖 Linux/Windows × Python 3.11/3.12/3.13、lint、覆盖率、构建与轮子安装 smoke；远端九环境完整记录由 PR-13 补齐。

<a id="layout"></a>

## 仓库结构

```text
spechelix/
  src/spechelix/         # 实现（规格、工件、指纹、工作区、评估、服务、CLI、索引、事件诊断）
    assets/              # 宪章、技能与模板
  tests/                 # 单元、服务、归档/回滚、CLI、指纹与回归测试
  docs/                  # 架构、使用、兼容、边界、实施规划、ADR、发布与迭代记录
    assets/              # README 横幅等展示资源
  research/              # 上游报告、五案原文、红队评分与实测证据
  team/                  # 团队简报、红队章程与结论
  examples/              # 用 SpecHelix 自己开发并归档的样例
  .github/workflows/     # CI 配置
  pyproject.toml, LICENSE, LICENSE-MIT, NO-CLAUDE.md, CHANGELOG.md, CONTRIBUTING.md, SECURITY.md, GLOSSARY.md
```

<a id="limits"></a>

## 已知边界

- SpecHelix 能证明“配置的检查在当前输入上真实运行并产出绿色结构化报告”；它**不证明测试 oracle 正确、需求完整或实现先红后绿**。独立/对抗评审和 v0.6 测试有效性工作继续补强。
- 本地证据、评审与归档哈希用于防误用和防意外损坏，**不是抗拥有全仓库写权限者的外部公证**。
- fast 指纹诊断当前全部严格回退，G2 性能目标未达标；大规模仓库的完整指纹仍可能较慢。
- 门禁输出已做有界捕获（每流增量统计、首尾各 4000 字符；读线程异常、清理到期或捕获不完整会让门禁失败），但门禁仍以 shell 字符串配置（PR-07/08 将迁移为 argv 与 schema 3）。
- 仅 Windows 11 本地实测；Linux/macOS、网络盘、非 NTFS、真实掉电/跨卷恢复尚未验证。跨平台 CI 待 PR-13 补齐。
- 旧 gates schema 1 不再被接受；v0.1/v0.2 历史归档仍可由 `doctor` 校验。未实现项与进入条件见 [docs/roadmap.md](docs/roadmap.md)。

<a id="history"></a>

## 历史与证据

- v0.1 首版、v0.2 迭代一、v0.3 迭代二、v0.4 迭代三的完整过程、未通过记录与修复证据都保留在 [`docs/iterations/`](docs/iterations/) 与 [`research/evaluation/`](research/evaluation/)；最终 v0.4.0 重评通过，详见 [最终重评](research/evaluation/final-red-team-rereview.md) 与 [最终报告](docs/final-report.md)。
- 完整风险边界与限制：[docs/limitations.md](docs/limitations.md)、[SECURITY.md](SECURITY.md)。
- 贡献方式：[CONTRIBUTING.md](CONTRIBUTING.md)。

<a id="contribute"></a>

## 一起开发

这是一个仍在研发中的项目，欢迎一起开发、试用、提问题和贡献真实使用反馈：

- **QQ 邮箱：1798131810@qq.com**（[发邮件](mailto:1798131810@qq.com)）
- GitHub Issues：https://github.com/325555353533/SpecHelix/issues

建议在邮件中说明你的使用场景、希望参与的方向（例如 PR-06 有界输出、PR-10 模块拆分、v0.7 引导与真实试用）以及可投入的时间。参与前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md) 与 [LICENSE](LICENSE)。

<a id="license"></a>

## License

Copyright © 2026 SpecHelix Team · [SpecHelix No-Claude Non-Commercial License 1.0](LICENSE)（**禁止商业使用**；不向 Anthropic / Claude 授予任何权利，见 [No Claude 声明](NO-CLAUDE.md)）。

截至 commit `206deb8`（2026-12-27）的历史副本仍按 [MIT License](LICENSE-MIT) 授权，已授予的权利不撤回。上游项目名称与思想归属见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
