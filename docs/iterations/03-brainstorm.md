# 迭代三：头脑风暴与取舍（发布收口、只读兼容体检与诚实证据索引）

> 起点：v0.3.0（main `44b0020`；代码合并 `784f686`/实现 `d5fda96`），123 项测试、85.48% 覆盖率；迭代二独立复评由 red-team 进行中。  
> 参与者：architect-a、architect-b、architect-c、scout-landscape（4 人各 3 候选，共 12 条，主题高度一致）；主控取舍。  
> 本轮定位：**最后一轮不做平台扩张**，只做“可运营/可维护的发布收口”。若迭代二独立复评报告新阻断/重要项，则最高优先级改为先修复它们（同前两轮规则），再完成本收口。

## 1. 候选汇总

| 候选 | 提出者 | 价值 | 成本 | 风险 / 必拦负例 | 决定 |
|---|---|---|---|---|---|
| **发布一致性收口 + 只读兼容体检** | a,b,c,landscape（4/4；b/c 条件纳入，a/landscape 直接推荐） | D4/D7/D8：新维护者能看懂项目由哪个版本生成、活跃 gates 是哪个 schema、旧归档能否继续校验；升级有手工指引，不静默迁移；清理旧说法 | S（代码只增 doctor 只读 `compatibility` 段，不新增命令、不升 schema） | 误报/自动改文件；未知或未来 schema 必须 fail-closed 提示不支持而非当旧版；旧 v0.1 归档仍须 doctor OK；活跃 schema 1 仍由 check/prove 拒绝 | **纳入（唯一技术+文档范围）** |
| **发布证据索引 / 维护者 runbook / ROADMAP / 贡献表 / 白皮书** | a,b,c,landscape（4/4） | 每条主张能追到 commit、命令、日志；残余风险、未跑项与延后路线图单一来源；团队与 Agent 贡献透明 | S（文档 + 确定性契约测试） | 数字/版本与日志/CHANGELOG 不一致；把未实现写成已实现；把红队未回写成通过；链接腐坏 | **纳入（作为验收附件）** |
| **轻量只读兼容摘要的具体实现（不新增命令）** | a,b,c（landscape 不建议写代码） | 维护者升级时可一眼看到 CLI/project generator、gates schema、归档 policy 分布与建议动作 | S | 见上；仅读不写，只作 doctor 补充，不改变现有 check/prove/archive 语义 | **纳入**（合并到第一项） |
| **自动 schema 迁移器 / 兼容改写层** | b,c 提出但明确不推荐；a 也只要提示 | 省手工改 gates | M | 会动用户证据链；可能把旧证据洗成新 schema、无新报告却放行；半成品风险 | **不做**；只保留 doctor 提示与 usage 手工升级表 |
| **RED→GREEN 同 oracle / 撤实现反证 / oracle 冻结 / 变异探针** | a,b,c,landscape（4/4 认为继续延后） | 提升测试有效性证据（D3） | M–L | 补票 RED、外部依赖天然红、换测试/命令后旧 RED 配新 GREEN、合法重构被冻结卡死、变异补丁脆弱；最后迭代做只会半成品 | **不做代码**；写进 ROADMAP 的“未实现/不在验证声明内”与进入条件 |
| **真实跨平台矩阵（Linux/macOS/Python 3.11–3.13）** | a（条件备选，不纳入承诺） | 把仅 Windows 3.12 本地实测扩展为多平台证据（CI 已配置但未远端运行） | S–M | 环境/网络/不稳定会让最后一轮失稳；为 CI 变绿而删用例不可接受；跑不成要如实写未验证 | **不作承诺**；如环境现成可补跑并如实记录，否则明确未跑 |
| **新命令/签名/导入器/撤回/断电日志/UI** | 无队友推荐 | — | M–L | 平台扩张，稀释核心；非本轮 | **不做** |

## 2. 主控取舍

### 本轮范围（版本 0.4.0）

1. **`doctor` 只读 `compatibility` 体检（S）**
   - `doctor --json` 新增 `compatibility` 对象（人类输出增加一行/几行摘要），纯读取 `.spechelix/config.json`、活跃 `gates.json` 的 `schema_version`、归档 manifest 的 `policy_version`/`archive_reverification`、review 记录是否含 findings 字段等；不写任何文件、不自动迁移。
   - 字段（实现可微调并写入 usage）：`cli_version`、`project_generator_version`、`generator_matches_cli`、`fingerprint_policy_version`、`active_changes`、`active_gates_schemas`（字符串键计数）、`reviews_without_findings`（活跃评审记录计数，说明旧 review 仍兼容）、`archived_changes`、`archive_policy_versions`、`legacy_archives_without_reverification`、`unsupported_items`（如未来 gates schema/未知归档 policy；字符串列表）、`status`（`current` / `upgrade-available` / `unsupported` / `legacy`? 简化：`current`、`update-available`、`unsupported`，仍由 warnings/errors 给详情）、`recommended_actions`（可操作提示，如 `spechelix retrack ...`、`init --force`、按 docs/usage 升级 gates、升级 CLI）。
   - **fail-closed**：活跃 gates schema 不是 2、归档 policy_version 不在 {1, current} 时列入 `unsupported_items`，不得给出“兼容通过”的暗示；doctor 既有 errors/warnings 仍按原语义；旧 v0.1 归档仍 doctor OK（legacy 计数，不要求 archive_reverification）。
   - 不改变 `check`/`prove`/`archive` 行为，不新增 CLI 命令/选项，不改 schema/fingerprint 版本。生成器版本不同只作提示，不删除/刷新文件；`init --force` 仍是显式手工刷新。
2. **发布一致性收口（S）**
   - 清理文档中过时说法：README 的 v0.1.0 标题；usage 中 deep 仍写“同一位评审人分两次”的旧句、多处 v0.2 口径；limitations 的 v0.2 旧口径；compatibility 中 v0.1 历史句如仍易误读则标注为历史/更新。
   - 新增：`docs/release-evidence.md`（主张 → commit/命令/原始日志/退出码/环境/未验证项，含 SHA-256 与明确“主控自测≠独立复评”）；`docs/releases/0.4.0.md`（发布说明/升级指引/已知边界）；`docs/roadmap.md`（RED→GREEN、oracle 冻结、撤实现反证、变异探针、身份签名、导入器、断电日志等未实现项与进入条件，不承诺）；`CONTRIBUTORS.md`（10 名队友 + 主控分工、Agent 参与与独立红队）。
   - 白皮书/最终报告：`docs/final-report.md`，一页事实型总览（问题→研究→5 方案与评分→决策→三次迭代→证据/边界→团队/路线图），只链接 architecture/ADR/结果文档，不新增无证据宣称。
3. **确定性文档/发布契约测试（S）**
   - `tests/test_docs_contract.py`：校验 `__version__` 与 pyproject 版本、README/CHANGELOG 首节一致；`docs/releases/<version>.md`、release-evidence、roadmap、CONTRIBUTORS、final-report 文件存在且关键链接目标存在；原始迭代二日志存在且包含预期测试/覆盖率/构建数字（123/85.48%/0.3.0）；README/结果不得出现“世界级已达成/跨平台全绿/RED 已验证”等未证明断言；旧失败记录（baseline-red-team、iteration1-red-team）仍存在。仅测确定性事实，不做 brittle 全篇文本快照。
   - 可能视需要更新 CI 中运行 docs 契约（pytest 自动发现即可）。
4. **版本**：升至 **0.4.0**（pyproject/`__init__`/wheel/sdist），CHANGELOG 新增 0.4.0；更新 README/usage/architecture/limitations/SECURITY/SKILL？本轮无新机制给 Agent，SKILL 仅在版本/兼容句必要时校正；示例工作区刷新适配（`init --force`）并复跑 doctor。保留历史 0.1–0.3 记录不删。
5. **验证与独立复评**：ruff、pytest（预计 >123，覆盖率 ≥85%）、build、clean venv wheel smoke（`SpecHelix 0.4.0`）、LedgerLite 13 tests/doctor OK、CLI doctor --json 样例；请求 red-team 做最终复评/验收（或迭代三复评 + 最终验收在 rel-review 阶段合并），据报告修复后完成最终交付。

### 明确不做

- 自动迁移器/兼容改写层、`withdraw`、上游 importer、UI、身份签名、断电 WAL、RED/GREEN/变异/oracle 冻结的半成品代码。
- 不为“功能多”新增命令或选项；`doctor` 仅增只读 JSON 字段/人类摘要。
- 不做无法本地验证的跨平台承诺（若环境现成可补跑并记录，否则不写“已验证 Linux/macOS”）。

## 3. 验收标准（先写后做）

- **C1 只读兼容体检**：`doctor --json` 含 `compatibility`；对当前 v0.3 示例/新项目：`cli_version=0.4.0`（或当前版本）、`generator_matches_cli=false` 时给建议但不改文件；v0.1 旧归档 doctor `ok:true` 且 legacy 计数正确；活跃 gates schema 1 的变更：`unsupported_items` 明示，`check`/`prove` 仍拒绝；未知未来 schema/policy 同样明示不支持；`doctor` 运行前后工作区文件树哈希不变（纯读）；人类输出有简洁兼容摘要；`doctor` 旧字段保持兼容（只增字段）。
- **C2 文档一致性**：README 标题/版本/测试数/覆盖率/复评状态与日志一致（迭代二红队结果回填；迭代三结果待 final 阶段回填或如实标待复评）；usage 不再出现“deep 允许同一评审人分两次”的旧规则；无 `v0.2 仍无...` 当前时态错误（历史章节除外）；新增 release evidence/roadmap/CONTRIBUTORS/0.4.0 release notes/final report 且链接存在。
- **C3 契约测试**：`tests/test_docs_contract.py` 覆盖版本/日志数字/禁止性宣称/关键链接；全量 pytest 通过、覆盖率 ≥85%；ruff 通过；build + wheel smoke + 示例通过。
- **C4 诚实边界**：release-evidence 明示仅 Windows 3.12 本地实测、远端 CI 未运行、红队复评结果如实；ROADMAP 不把未实现写成已交付；不宣称“世界级/行业第一/测试有效性已证明”。
- **C5 独立复评**：red-team 对迭代三/最终对象做独立检查；所有阻断/重要项关闭或明确记录为未通过；最终回复不替代红队结论。

## 4. 预期代价与收益

- 收益：收口前两轮遗留的文档漂移与“升级时不知道旧项目是否兼容”的维护者痛点；全部关键声明可追到原始证据；最终交付更可运营、更诚实。
- 代价：迭代三没有新增 SDD 理论能力（测试有效性等仍延后）；只读兼容摘要不解决迁移自动化；仅本地 Windows 3.12 证据，跨平台仍是未知。
