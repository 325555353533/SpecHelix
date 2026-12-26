# SpecHelix

> **想清楚 · 管好变更 · 证明做对** —— 一套仓库原生、证据门禁、工具中立的规格驱动开发（SDD）控制平面。

**当前版本：v0.4.0（首版 + 迭代一 + 迭代二 + 迭代三）** · Python ≥ 3.11 · 运行时零第三方依赖 · 离线可用 · 无遥测

SpecHelix 把三股力量拧成一条可审计的交付链：

- **Intent（想清楚）**：吸收 Superpowers 的澄清、真备选比较、TDD 与独立评审纪律；
- **Flow（管规格与变更）**：融合 Spec Kit 的宪章/规格/计划/任务生命周期与 OpenSpec 的提案/增量/归档；
- **Proof（证明做对）**：无 LLM 的确定性内核校验追溯、真实运行验证门、将证据与当前输入指纹绑定，并阻断自评与过期证据。

> 准确边界：这是一套**可运行、可审计、有严格测试与真实评审/迭代证据**的工程基线，不是已被外部认证的“行业第一”。红队按预注册量表给五案设计评分均低于 45 分入围线；A《规格契约流水线》以 44.4 分成为**条件性主线**，不是“正式通过”。首版红队评审未通过（A=65.8，G2/G4 未过）；迭代一关闭 B1/B2/B3 与 I1–I4，但复评仍判未通过（A=67.3，G4 未过：跨变更并发 archive 可丢需求 B4）；迭代二修复 B4/I5/I6/I7/M2 并加入 findings 闭环、light 地板、轨道只升不降与 deep 双评审人，但红队复评仍未通过（A=71.2，数值达 70，**G5 未过**：v0.2 归档兼容回归 B5、隐藏 JUnit testcase I5b、light 语义反转 I8、I9/M4）。迭代三 v0.4.0 修复 B5/I5b/I8/I9/M4，加入 doctor 只读 `compatibility` 与发布收口；最终复评第一轮仍未通过（A=74.1，G5 未过：新发现 I10——新归档改根相对路径可被误判为 legacy v0.2；M6/M7 次要）。I10/M6/M7 已在后续提交修复；**最终重评（对象 05b767d）判定通过最终验收**：A=74.1±4.5（R=76.6；较首版 +8.3），**G1–G5 全部通过**，I10 关闭、M6/M7 解决，仅余已披露残余边界。这是工程验收结论，不等于外部认证或“世界级”。详见 [ADR-0001](docs/decisions/0001-select-spec-contract-pipeline.md)、[五案独立评分](research/evaluation/SCORES.md)、[首版](research/evaluation/baseline-red-team-review.md)/[迭代一](research/evaluation/iteration1-red-team-review.md)/[迭代二](research/evaluation/iteration2-red-team-review.md)/[最终复评第一轮](research/evaluation/final-red-team-review.md)/[最终重评（通过）](research/evaluation/final-red-team-rereview.md) 与 [最终报告](docs/final-report.md)。

## 为什么不是把三套命令都装上？

三张课程截图把 OpenSpec、Spec Kit、Superpowers 分别定位为“变更/版本”“全流程方法”“工程纪律”。我们逐条核对了 2026-12-25 的上游真实代码，发现：

| 课程/截图说法 | 上游实测 | SpecHelix 的回应 |
|---|---|---|
| OpenSpec 的 `/verify` 三维验证 | 是扩展档 LLM 提示技能，不跑测试、不落证据、不阻断归档；真正确定性的是 validate/archive | 不把 LLM 启发式叫证据；吸收 change/delta/归档安全，补上真实命令门禁与稳定 ID |
| Spec Kit 四步、Constitution“强制执行” | 已扩为 9 个 Agent 命令、41 个具名集成；质量门主要是 Agent 自评/自勾，脚本不解析 FR/SC/T；无 archive | 吸收宪章/规格/计划/任务分层；用解析器直接校验编号、引用、覆盖与归档 |
| Superpowers“最自动、自动 TDD、BDD 内置、6 个 Agent” | 仅会话启动注入是自动；TDD/评审是提示词；15 个技能、15 个产品、11 套原生适配；无 BDD 内置 | 吸收备选比较/纵切计划/TDD/独立评审纪律；把纪律落地为可验证工件与证据 |
| 三者可以按层融合 | 三者“完成”的语义不同，直接叠加会形成三套真相源/完成定义 | 一个权威源 `.spechelix/`、一个确定性内核、一份技能；上游只做机制借鉴与兼容边界 |

上游 commit、版本、许可证、核验方法与逐条纠偏见 [研究综合](research/SYNTHESIS.md)、[兼容与归属](docs/compatibility.md)。完整研究在 [`research/`](research/)。

## 核心能力（v0.4.0）

- **单一权威源**：`.spechelix/` 内的宪章、规范主文件、变更、证据、评审、归档都是开放的 Markdown/JSON。
- **需求→验收→任务→门禁→证据链**：稳定需求 ID 与 AC ID；`MODIFIED` 全量替换、`REMOVED` 说明理由；全局唯一性与覆盖校验。
- **风险自适应三轨**：`light` / `standard` / `deep` 共享同一状态机与证据语义，按风险缩放文档与评审强度。
- **真实证据而非自述**：`prove` 执行真实命令，记录退出码、耗时、stdout/stderr 摘要与尾部、Git 快照、输入指纹与结构化检查计数；运行中输入被改动则该次失败。
- **结构化结果契约（gates schema 2）**：每个门必须写 JUnit XML 或 `spechelix-json` 报告；退出码为 0 但 skipped>0、run=0、failed/errors>0、报告缺失或被篡改，一律不算通过。报告先删后跑，旧报告无法复用。
- **归档当前树重跑**：`archive` 不仅检查已有证据，还会持锁删除旧报告并在当前代码树上重跑全部 gates；任一门失败或运行中工作区改变，归档被拒且规范字节不变。重跑结果写入归档 manifest。
- **输入变即过期**：源码、测试、宪章、提案、设计、增量规格、门禁定义、已接受基线/快照或轨道变化后，旧证据与旧评审自动 stale；任务勾选与证据文件本身不误伤。rebase 后必须重新证明与评审。
- **非作者评审**：standard 需 independent pass，deep 另需 adversarial pass；作者自评被拒，未关闭的 `changes-requested` 阻断。
- **结构化 findings 闭环（v0.3）**：review 可提 `blocker/major/minor` finding；未关闭的 blocker/major 跨指纹保留并阻断归档，只有原评审人能在改动后的新指纹上 resolve；minor 作为 warning；findings 在 `check --json`/`trace` 可查。旧评审记录无 findings 字段仍兼容。
- **Deep 双评审人分离（v0.3）**：deep 的 independent 与 adversarial pass 必须来自不同的归一化 reviewer 名；同一人（含大小写/空白变体）两条 pass 不足以 verified。
- **Light 契约地板 + 轨道只升不降（v0.4 收紧）**：light **只能 ADDED 新需求**，不得 MODIFY 或 REMOVE 任何既有需求（即使 AC 逐字不变，词句变化也可能反转 MUST/MUST NOT 等规范语义）。任何既有需求改动都要 `retrack` 到 standard/deep 并取得独立评审。项目可在 config 用 `sensitive_capabilities` 声明硬 floor。手改 manifest 轨道/历史不一致报 `track-history-mismatch`/`track-history-invalid`；`spechelix retrack --track standard|deep --reason` 只升不降，升档使旧证据/评审 stale。
- **Brownfield 并发保护**：创建变更时保存目标规范基线快照；其他变更先归档会造成 `baseline-stale`。若本变更 MODIFY/REMOVE 的条款已被别人修改，`rebase` 拒绝并列出重叠 ID，必须把当前文本并入 delta 后逐条 `--accept-overlap <ID>`；没有“全部接受”旗标，rebase 后旧证据/评审失效。纯 ADDED 不相关需求无需重叠旗标，但仍需重新举证。
- **单写者锁**：`prove`/`review`/`task`/`rebase`/`archive` 对同一变更持有 `O_EXCL` 本地锁；并发写入得到明确的 locked 错误而非静默丢更新；崩溃遗留锁由 `doctor` 提示人工清理，不自动抢锁。
- **安全归档与审计**：归档记录合并前后规范哈希、证据摘要、artifact 哈希、重跑记录；受控失败时回滚规范与目录；`doctor` 检查归档 artifact、manifest 元数据（与归档 `change.json` 对账）、操作/策略版本、跨归档能力链及当前规范是否偏离最新归档。
- **归档全局串行 + CAS（v0.3）**：除变更锁外，archive 还持工作区级 `archive.lock`，不同变更并发归档不再互相覆盖；合并、`specs_before` 与写前 CAS 使用同一份规范快照。并发冲突明确报 `locked`，失败方须重新 `check`/`rebase`。
- **工具中立与低负担**：一条 CLI + 一份 Agent 技能 + `AGENTS.md` 托管块；可选 Claude/Codex/Cursor 薄适配；CLI 全 `--json`、退出码 0/1/2。
- **零遥测、零联网、零自动升级**；不锁定模型或 IDE。

## 快速开始

```powershell
# 在仓库根目录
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

`gates.json`（自 v0.2 起 schema 2 必填；v0.4 使用严格 JUnit/JSON 校验）必须为每个门声明结构化报告，例如：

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

非 pytest 项目可使用 `report.format = "spechelix-json"` 写入小 JSON 计数信封；不能用“包一层脚本就算 1 个 check”的方式掩盖多测试套件的 skip。精确格式与边界见 [使用手册](docs/usage.md)。

> Windows 下 `.\.venv\Scripts\spechelix` 可直接调用；Linux/macOS 用 `.venv/bin/spechelix`。详细语法、三轨规则、JSON 契约、并发与故障排查见 [使用手册](docs/usage.md)。

### 一个真实的最小闭环

仓库带有一个**用 SpecHelix 自己开发并归档**的完整示例：[`examples/`](examples/)。它包含真实的 Python 小型应用、测试、变更工件、`prove` 证据与归档清单；在示例目录执行 `spechelix status`、`spechelix trace ...` 或 `spechelix doctor` 可以直接检查。示例与实测结果见下文“实测证据”。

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

## 三轨政策

| 轨道 | 适用 | 必需工件（除通用外） | 必需评审 |
|---|---|---|---|
| `light` | 低风险、可逆、无安全/数据/公共 API/不变量影响的小改；**只能新增需求**，不得 MODIFY/REMOVE 既有需求（AC 不变也不够） | 无 design；提案至少 Why + What Changes | 无正式评审；命中 `sensitive_capabilities` 或改/删既有需求（含改 AC）时须 `retrack` 升档 |
| `standard` | 常规功能/行为变更 | 备选章节 + design（Approach/Risks/Verification Strategy） | 非作者 fresh `independent` pass |
| `deep` | 认证/支付/隐私、数据迁移/丢失、公共契约、跨切面架构、大重构、不变量变化 | + Non-Goals、Rollback | 非作者 fresh `independent` + `adversarial` pass，且两模式来自**不同评审人** |

所有轨道都必须有真实 delta、AC、任务映射与至少一个带绿色结构化报告的当前门禁；轻量不等于免测试。详见 [docs/architecture.md](docs/architecture.md) 与 [docs/usage.md](docs/usage.md)。

## 五套方案、独立评分与条件性选择

五名架构师在互不阅读对方方案的前提下独立撰稿，红队按预注册 RUBRIC 独立评分（设计级，全案 E1，无实现证据）：

| 排名 | 方案 | 折后 A ± U（门槛 45） | 结论 |
|---:|---|---:|---|
| 1 | **A 规格契约流水线** | **44.4 ± 12.0** | 相对最优 / 条件性候选，未达线 |
| 2 | B 变更图谱 | 43.7 ± 12.0 | 第二备选，未达线 |
| 3 | C 验证内核 | 42.8 ± 12.0 | 未达线；验证设计最深 |
| 4 | E 风险自适应双轨 | 42.0 ± 12.0 | 未达线；轻路径体验最好 |
| 5 | D 协议与适配器联邦 | 41.9 ± 12.0 | 未达线；最开放 |

A−B 仅 0.75，远小于不确定度阈值 16.97，**未显著领先**。主控在 [ADR-0001](docs/decisions/0001-select-spec-contract-pipeline.md) 中作**条件性工程选择**：以 A 为 v0.1 主线，吸收 B 的基线与归档审计、C 的输入指纹新鲜度、E 的三轨政策、D 的工具中立；并记录 v0.1 相对 A 提案的精简偏差（例如归档尚未强制重跑门禁）。五案原文：[`research/options/`](research/options/)；评分：[`research/evaluation/SCORES.md`](research/evaluation/SCORES.md)；红队建议：[`team/red-team-options.md`](team/red-team-options.md)。

## 三轮迭代与实测证据

本仓库按“发现→头脑风暴→改动→复测→红队复核→复盘”推进三轮迭代，详见 [`docs/iterations/`](docs/iterations/)；每轮保留被否想法、原始命令输出与未关闭风险。

| 阶段 | 主题 | 关键变化（摘要） | 证据 |
|---|---|---|---|
| 首版 v0.1.0 | 可运行纵切 | 零依赖内核、三轨、证据指纹、非作者评审、并发基线、回滚、75 项测试；红队评审：A=65.8 但 G2/G4 未过，**未通过** | [首版实测](research/evaluation/baseline-evidence.md) · [红队首版评审](research/evaluation/baseline-red-team-review.md) |
| 迭代一 v0.2.0 | 让验证与归档可信 | gates schema 2 结构化结果报告（skip/零测试不算过）、归档当前树重跑、基线快照/rebase 重叠保护、单写者锁、timeout 杀进程树、doctor 归档溯源链、自审大小写归一；99 项测试。红队复评：A=67.3，**仍未通过**（B1/B2/B3/I1–I4 关闭；新增 B4 并发 archive、I5 JUnit 宽松、I6/I7 审计缺口） | [头脑风暴](docs/iterations/01-brainstorm.md) · [迭代一结果](docs/iterations/01-result.md) · [红队复评](research/evaluation/iteration1-red-team-review.md) |
| 迭代二 v0.3.0 | 让评审发现与轨道约束闭环 | 归档全局锁+CAS（B4）、严格 JUnit 结构校验（I5）、证据重解析报告（I7）、doctor 全归档字段审计（I6）、findings 闭环、light 契约地板、轨道只升不降+`retrack`、deep 不同评审人；**123 项测试**。红队复评：A=71.2，**仍未通过**（G5 未过；B4/I5/I6/I7/M2 关闭；新 B5/I5b/I8/I9/M4） | [头脑风暴](docs/iterations/02-brainstorm.md) · [迭代二结果](docs/iterations/02-result.md) · [红队复评](research/evaluation/iteration2-red-team-review.md) |
| 迭代三 v0.4.0 | 修复复评阻断与发布收口 | 关闭 B5（恢复真实 v0.2 归档兼容，新增真实旧版 fixture）、I5b（JUnit 容器/根汇总严格化）、I8（light 收紧为只能 ADDED）、I9（retrack 审计字段）、M4（归档时间与重验证据绑定）；`doctor.compatibility` 只读体检；发布证据索引/ROADMAP/贡献者/最终报告/文档契约测试；**141 项测试（主套件 136 + 文档契约 5）**。最终复评第一轮：A=74.1，未通过（G5 未过：I10 legacy 判定可自我声明；M6/M7 次要）；修复 I10/M6/M7 后**最终重评通过**（A=74.1±4.5，G1–G5 全过，I10 关闭） | [头脑风暴](docs/iterations/03-brainstorm.md) · [迭代三结果](docs/iterations/03-result.md) · [第一轮](research/evaluation/final-red-team-review.md) · [最终重评（通过）](research/evaluation/final-red-team-rereview.md) |

> 每一轮的结果只在其证据范围内有效；未达的里程碑会如实标注。测试全绿、覆盖率、内部自评都不等于“世界级”；外部采用/行业对照尚不存在。

## 仓库结构

```text
spechelix/
  src/spechelix/         # 实现（specs/artifacts/fingerprint/workspace/evaluation/service/cli）
    assets/              # 宪章、技能与模板
  tests/                 # 单元、服务、归档/回滚、CLI（子进程与进程内覆盖）
  docs/                  # 截图分析、架构、使用、兼容、边界、ADR、迭代记录
  research/              # 上游报告、综合、五案原文、红队评分、实测证据
  team/                  # 团队简报、红队章程与结论
  examples/              # 用 SpecHelix 自己开发并归档的样例
  .github/workflows/     # CI 配置（待远端首次运行）
  pyproject.toml, LICENSE, CHANGELOG.md, CONTRIBUTING.md, SECURITY.md, GLOSSARY.md
```

## 工程与质量

- **运行时**：Python ≥ 3.11，零第三方依赖；无网络/遥测/自动升级。
- **当前测试（v0.4.0）**：**141 项 pytest 通过**（主套件 136 项 + 文档契约 5 项，分两个原始日志）；覆盖率 **86.64%**（门槛 85%；本次日志运行值，不同机器/运行在 86.6%–86.7% 间可小幅波动；`research/evaluation/logs/iteration3-pytest.txt`）；`ruff check src tests` 通过；轮子与 sdist 构建成功，clean venv wheel smoke 通过。原始输出见 [`research/evaluation/logs/`](research/evaluation/logs/) 与 [迭代三结果](docs/iterations/03-result.md)；完整主张→证据见 [release-evidence](docs/release-evidence.md)。
- **开发工具**（仅 dev extra）：pytest、pytest-cov、ruff、build。
- **测试面**：规格解析/合并、工件/门禁 schema 2 与严格 JUnit/JSON 报告、三轨生命周期、失败/超时/运行中变更、skip/zero tests、自审大小写变体、评审失效、findings 跨指纹生命周期与 owner 规则、基线快照/重叠 rebase/冲突、light 只能 ADDED 与轨道历史/retrack 审计、deep 双评审人、单写者锁与 40 线程并发冲突、跨变更并发 archive 与全局锁/CAS、归档重跑与回滚、doctor 全字段/能力链/漂移、v0.2 真实旧归档兼容、只读 compatibility、CLI 子进程与进程内路径、发布文档契约。
- **CI**：GitHub Actions 配置覆盖 Ubuntu/Windows × Python 3.11/3.12/3.13、lint、覆盖率、构建、轮子安装 smoke；**本地未运行远端 Actions**，首次远端运行前不应称跨平台全绿。
- **依赖/许可**：原创代码 MIT；无上游代码打包；见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。

## 已知边界（请先读）

- `prove` 证明命令在当前输入上退出 0 且结构化报告绿色，**仍不证明测试 oracle 正确、需求完整或实现先红后绿**；LedgerLite 的独立评审已给出一次“13 tests 全绿却违反 AC”的真实案例。独立/对抗评审与后续迭代补强这一层。
- 本地证据/评审/归档哈希是**防误用与防意外损坏**，不是抗拥有全仓库写权限者的外部公证；强信任须受保护分支、CI 重跑与身份隔离。
- 全仓指纹在超大仓库可能昂贵；门禁输出全量读入内存后仅落盘尾部；无增量缓存。锁是本地单写者锁，不是跨主机分布式锁；崩溃遗留锁需人工移除。
- v0.4 无上游导入器、自动语义风险分类器、撤回命令、RED/GREEN 同 oracle、变异探针、schema 迁移器、断电恢复日志；结构化 findings 已实现但不是身份认证，light **只能 ADDED 新需求**（初始误选 light 的责任仍在作者与评审；任何 MODIFIED/REMOVED 既有需求已由 `track-too-low` 强制升档）。
- 旧 gates schema 1 不再被接受；升级迁移见 [`docs/usage.md`](docs/usage.md)，v0.1/v0.2 历史归档仍可读并由 `doctor` 校验（v0.2 兼容于 v0.4 恢复）。未实现与进入条件见 [`docs/roadmap.md`](docs/roadmap.md)。
- 测试临时目录可能位于被父 `.gitignore` 忽略的路径；指纹只在工作区为 Git 顶层时使用 `git ls-files`，嵌套工作区改用确定性文件系统遍历（已修复并测试）。
- 完整清单与威胁模型：[`docs/limitations.md`](docs/limitations.md)、[`SECURITY.md`](SECURITY.md)。

## 参与贡献

见 [`CONTRIBUTING.md`](CONTRIBUTING.md)。提交前请运行 lint、带覆盖率的测试与构建；非平凡改动优先用 SpecHelix 自己的流程，并同步更新限制文档与证据。

## License

MIT © 2026 SpecHelix Team。上游项目名称与思想归属见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。
