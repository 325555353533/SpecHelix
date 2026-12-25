# LedgerLite `add-json-export` 独立评审（含第二轮复审）

日期：2026-12-25｜评审人：**Red Team (Independent)**（非作者）｜任务：task-12

> **当前有效结论（第二轮复审，2026-12-25）：`pass`（独立模式，fingerprint `f273a32a0bca…`）。** 首轮曾在 fingerprint `451d9d1a…` 上判 `changes-requested`；作者修复后，首轮阻断项全部关闭（见 §7）。**§1–§6 保留首轮评审的原始记录；旧 review 已因输入变化 stale，当前结论以 §7 的新 CLI review 为准。**

## 1. 范围与独立性

- 评审对象：`examples/ledgerlite` 的活跃 deep 变更 `add-json-export`（作者 `Example Author`）。
- 已阅读：`examples/ledgerlite/.spechelix/changes/add-json-export/{proposal.md,design.md,specs/ledger/spec.md,tasks.md,change.json,gates.json}`；`.spechelix/constitution.md`、`.spechelix/specs/ledger/spec.md`、`.spechelix/skills/spechelix/SKILL.md` 的相关条款；`ledgerlite/core.py`（L1–115）、`ledgerlite/__init__.py`、`tests/test_ledger.py`、`tests/test_export.py`。
- 独立性：reviewer 不是作者；**未修改任何代码、规格、测试、配置**，未运行 `prove`/`archive`/`rebase`；额外探针均通过 stdin 的内联 Python 执行，未在示例目录落盘脚本。唯一写入是本报告与下方 CLI 生成的 review 记录。
- 环境说明：`spechelix` 不在 PATH，使用仓库 `.venv\Scripts\spechelix.exe`（同一 console script）；其余命令在 `D:\d盘\spechelix\examples\ledgerlite` 执行。

## 2. 首轮实际命令与结果（均实际运行）

| # | 命令（工作目录） | 退出码 | 实际结果 |
|---|---|---:|---|
| 1 | `python -m unittest discover -s tests -q`（示例目录） | **0** | `Ran 13 tests in 0.001s` / `OK`（stdout 为空，unittest 写 stderr）；13/13 通过 |
| 2 | `.venv\Scripts\spechelix.exe -C D:\d盘\spechelix\examples\ledgerlite check add-json-export`（评审前） | **1** | `tests` gate：passed，exit 0；AC 3/3 passed；tasks 2/2；`baseline_stale=false`。仅两条 `review-required`：缺独立评审、缺对抗性评审（owner 未给通过 verdict）。 |
| 3 | 内联 Python 行为/边界探针（见 §3、§5） | 0 | 功能探针全部按代码结果输出；发现 AC-006.2 消息不特定等项（见 §3.3、§5） |
| 4 | `.venv\Scripts\spechelix.exe -C ... review add-json-export --reviewer "Red Team (Independent)" --mode independent --verdict changes-requested --notes "..."` | **0** | `Recorded independent review for add-json-export: CHANGES-REQUESTED by Red Team (Independent)`；review evidence：`.spechelix/changes/add-json-export/evidence/reviews/20261225T151800745657Z-red-team-independent-0e7d.json`；fingerprint `451d9d1aaa111a27...` |
| 5 | 同 #2，评审后 | **1** | 新增 `review-changes-requested`（Red Team (Independent) requested changes）、`review-not-passed`（无当前通过 verdict），另仍有 `review-required`（缺 adversarial）；见 §6 |

评审前 gate 证据：`.spechelix/changes/add-json-export/evidence/gates/tests/20261225T151527090292Z-451d9d1a-54eb.json`，`command="python -m unittest discover -s tests -q"`、`exit_code=0`、`passed=true`、`recorded_at="2026-12-25T15:15:27.090292Z"`、13 tests；`fingerprint=451d9d1aaa111a27cb9a122decc4cbac581b0d9074b16f81e059ae3fa125199a`，与当前 check 一致。`doctor` 在评审前为 `OK`（WARN：活跃 change 尚有 2 个 open check issue）。

## 3. 逐条 AC 对照

### 3.1 AC-005.1 — **通过**

要求（delta spec L8–11）：两次导出相同、紧凑 JSON、`schema_version` 1、entries 按录入顺序、budgets 按名称排序（food 在 transport 前）、余额保持 1550。

- 代码：`export_json`（`core.py` L76–84）复制 entry dict、budgets 按 `sorted()` 生成，`json.dumps(ensure_ascii=False, sort_keys=True, separators=(",", ":"))`；不修改 `_entries`/`_budgets`。
- 实际探针（按 AC 的样例：food 1250 note "lunch"、transport 300；budget food 2000、transport 5000，先插 transport 后插 food）：
  - 两次 `export_json()` 相等；无换行；`balance_cents()` 仍 1550。
  - 原始字符串：`{"budgets":{"food":2000,"transport":5000},"entries":[{"amount_cents":1250,"category":"food","note":"lunch"},{"amount_cents":300,"category":"transport","note":""}],"schema_version":1}`
  - 解析后 `list(payload["budgets"]) == ["food","transport"]`；entries 顺序为 food→transport；重复调用导出前后账本无变化。
- 既有测试 `tests/test_export.py` L18–35 覆盖同一组断言；`test_ledger.py` L36–42 仍通过。
- 残余说明：`sort_keys=True` 使顶层 JSON 键顺序为 budgets→entries→schema_version；AC 只要求“包含”三个键和 budgets 排序，未要求顶层键序，故不判失败；若对外契约依赖键序，应在规格中显式规定。

### 3.2 AC-006.1 — **通过**

要求（delta spec L16–19）：导入 `export_json()` 产出的有效快照后，再导出字符串相同、余额与预算相同，且恢复的预算继续阻止超支。

- 既有测试 `tests/test_export.py` L37–48：round-trip、余额 1550、budget_for("food")==2000、继续消费 750 后超预算的 1 被 `BudgetExceeded` 拒绝且余额保持 2300。
- 额外探针（均实际运行）：
  - 空账本：`export→from_json→export` 逐字节相同。
  - Unicode 分类（`" café "` 归一为 `café`）+ 含换行/emoji/引号的备注：round-trip identical，预算 1000、余额 700；两次导出相同。
  - 先设预算再录入（food 600+400，budget 1000）：round-trip identical；恢复后加 1 触发 `BudgetExceeded`（attempted 1001），余额仍 1000。
  - **预算低于已花费的合法快照**（food 花费 1500，随后 set_budget 1000）：round-trip identical；恢复后加 1 触发 `BudgetExceeded`（limit 1000、attempted 1501），余额保持 1500；满足“先重放 entries、后 set_budget”的设计顺序。
  - 在导出之后修改此前 `add_expense` 返回的 dict 不会改变账本/导出；导出本身不改账本。
- 残余说明：逐字节 round-trip 的承诺只适用于 `export_json()` 产出的规范快照；手工构造的非规范快照见 §5。

### 3.3 AC-006.2 — 首轮 **不通过（阻断）**；第二轮已关闭（见 §7）

要求（delta spec L21–24）：对非法 JSON、错误信封、非整数 1 的 `schema_version`、非法 entry、非法 budget，必须抛出 **带字段特定消息的 `ValueError`**，且不返回部分对象。

**已验证通过的部分**：既有测试 `tests/test_export.py` L50–91 与我的输入矩阵均确认下列输入抛 `ValueError`，无部分 ledger 返回：非字符串（None/bytes）、非法 JSON、尾随数据、顶层非对象、缺/多顶层字段、`schema_version` 为 2/0/"1"/None/True/False/1.0、entries 非 list、budgets 非 dict、entry 的 amount 为 0/-1/1.5/True/"100"、category 为空白/None/整数、note 为整数/None、budget limit 为 0/-1/1.5/True/"100"/None、budget 分类为空白。金额、note、budget limit 的消息均点名字段（如 `amount_cents must be a positive integer number of cents`）；`unsupported ledger schema_version` 点名了版本字段。

**未满足的部分**：结构类错误的消息不是字段特定的。

| 复现输入（`Ledger.from_json(...)`） | 实际消息（`core.py`） | AC-006.2 的期望方向 |
|---|---|---|
| `{"schema_version":1,"entries":[{"amount_cents":100,"category":"food"}],"budgets":{}}`（缺 `note`） | `ValueError: ledger entry is invalid`（L110–111） | 指明是 entry 的哪个字段缺失（如 missing required field: note） |
| `{"schema_version":1,"entries":[{"amount_cents":100,"category":"food","note":"","x":1}],"budgets":{}}`（多 `x`） | `ValueError: ledger entry is invalid`（L110–111） | 指明 unexpected field（x）或列出多出字段 |
| `{"schema_version":1,"entries":[1],"budgets":{}}`（entry 非对象） | `ValueError: ledger entry is invalid`（L110–111） | 指明 entry 必须是对象及位置/字段 |
| `{"schema_version":1,"entries":{},"budgets":{}}`（entries 类型错） | `ValueError: ledger JSON entries and budgets have invalid types`（L105–106） | 指明 `entries` 必须是 list |
| `{"schema_version":1,"entries":[],"budgets":[]}`（budgets 类型错） | `ValueError: ledger JSON entries and budgets have invalid types`（L105–106） | 指明 `budgets` 必须是 object |
| `{"schema_version":1,"entries":[]}`（缺预算信封字段） | `ValueError: ledger JSON must contain exactly schema_version, entries, and budgets`（L98–99） | 列出实际缺失/多余字段（现消息仅列全部预期字段；属次一级清晰度问题） |

**测试为何没拦住**：`tests/test_export.py` L70–77 对缺 `note` 的 entry 只断言通用字符串 `"ledger entry is invalid"`；它验证了“抛 ValueError”，却没有验证 AC-006.2 的“字段特定消息”。因此当前 13/13 通过仍不能证明 AC-006.2 满足。

**修复方向（由作者执行，红队不改代码/规格/测试）**：在 `core.py` L110–111 对非对象、缺字段、多字段分别给出字段特定的 `ValueError`；把 L105–106 拆成 `entries must be a list` / `budgets must be an object`；信封错误指出实际缺失/多余字段。同步把 `test_export.py` L70–77 的通用消息断言改为字段特定断言，并补充 entries/budgets 类型错误、非对象 entry、多余字段等用例。修改后重跑 unittest、重新 `spechelix prove` 刷新证据，再请独立评审复审。

## 4. 首轮发现：备注隐私披露未落地（第二轮已修复，见 §7）

- `design.md` Risks L11 明确：“**隐私**：备注 `note` 会原样导出；…缓解：在示例 README 与 docstring 标明导出包含备注；不做隐式加密，避免给用户‘已脱敏’的错觉。”
- 实际：`examples/ledgerlite` 根目录**没有 README**（只有 AGENTS.md、.spechelix、.agents/.claude/.cursor、ledgerlite、tests）；`core.py` L76–77 的 `export_json` docstring 只有 `"Return a deterministic, versioned JSON snapshot of entries and budgets."`，**未提示 note 会原样导出**。搜索示例目录未发现任何隐私提示。
- 判定：这是 design 自述风险缓解未落地（不是 AC-006.2 的判定依据，但属于 deep 风险承诺，放行前应修）。修复：补示例 README 与 `export_json` docstring 的备注隐私提示；或若决定不做，按变更流程显式修订 design 并说明替代缓解。修改文档/design 会改变指纹，需重新 `prove` 并复审。

## 5. 额外边界探针与非阻断残余风险

| 探针 | 实际结果 | 判定 |
|---|---|---|
| 版本严格性：2、0、-1、"1"、None、True、False、1.0 | 全部 `ValueError: unsupported ledger schema_version`；1 接受 | 通过（bool 与 float 被排除） |
| 非法数值/类型：amount 0/-1/1.5/True/"100"；category 空白/None/整数；note 整数/None；budget limit 0/-1/1.5/True/"100"/None；budget 分类空白 | 均 `ValueError`，金额/备注/预算消息点名对应字段；条目仍不返回部分对象 | 通过 |
| 手工快照：entry 分类 `" food "`；budgets 同时含 `"food":1000` 与 `" food ":2000` | 前者被接受并归一化为 `"food"`；后者被接受并把预算覆盖为 `{"food":2000}`，重新导出后只剩一个键 | **非阻断残余**：与 `add_expense`/`set_budget` 的归一化语义一致，但会静默合并。建议后续显式拒绝未归一化/归一化后碰撞的键，或在规格中说明仅规范快照可逐字节往返 |
| Python `json` 重复键：重复 `schema_version`（先 2 后 1）、重复 budgets 键、重复 entry 字段 | 取后值：`schema_version` 1 被接受；重复 budgets/note 被静默覆盖 | **非阻断残余**：AC 未规定重复键；若跨语言互操作要求严格，建议用 `object_pairs_hook` 拒绝重复键或明确文档化 |
| 极大整数：`add_expense(10**4300, "food")`（4301 位） | `add_expense` 接受（正整数），但 `export_json()` 抛 `ValueError: Exceeds the limit (4300 digits) for integer string conversion...`；手工 JSON 4301 位金额在 `from_json` 抛同类 `ValueError` | **需明确的边界**：提案非目标排除了不可信输入的 DoS 防护，但未定义支持金额上限；按 FR-005 “MUST export” 的宽读法这是边界缺口。建议在规格/设计中明确支持的整数位界限或在 `add_expense` 层定义上限（届时属于行为变更，应走规格变更）；不应悄悄忽略 |
| 非字符串 `from_json`、bytes、NaN/Infinity 字面量、深层嵌套/超大 JSON | 前两者抛 `ValueError`；NaN 版本/金额、Infinity 预算均被拒绝；深层/超大输入属提案非目标，不测资源上限 | NaN/Infinity 已被拒绝；资源上限为已知非目标，残余风险 |

此外，`tests/test_export.py` 未显式覆盖 AC-006.1 的空账本/Unicode/预算低于已花费快照（我的探针通过），也未覆盖 AC-006.2 的 category/note 非法、budget 负值/类型错误、多余 entry 字段等输入（我的探针通过但消息问题见 §3.3）。这不单独构成阻断，但建议随 §3.3 的修复一并补强回归测试。

## 6. 首轮结论与后续（历史；最新结论见 §7）

- **Verifier 结论：`changes-requested`**（独立模式）。阻断项：**AC-006.2 的结构性错误消息不字段特定**，并被 `tests/test_export.py` L70–77 的弱断言掩盖。次要不一致：**design.md L11 的备注隐私披露承诺未实现**（无 README、docstring 未提）。
- 本评审未通过：CLI 记录 `20261225T151800745657Z-red-team-independent-0e7d.json` 为 `verdict="changes-requested"`、`mode="independent"`、`reviewer="Red Team (Independent)"`、`fingerprint="451d9d1aaa111a27..."`。评审后 `spechelix check add-json-export` 退出 1，包含 `review-changes-requested`、`review-not-passed` 与仍缺 `adversarial` review（后者由 task-13 独立负责；红队未越权代替）。
- 放行前顺序：①作者修复 §3.3 的实现与测试（以及 §4 文档/设计一致性）；②在示例目录重跑 `python -m unittest discover -s tests -q` 并重新 `spechelix prove`（刷新 gate 证据指纹）；③独立评审重新记录 `pass`；④完成独立 adversarial review；⑤`check` 通过后才可进入 archive。红队当前**不建议 archive**，也不把本轮记为通过。
- 评审记录 SHA256：`832b64fba20f2d379165b03381678f4b5f0b56fb746a8c1a4e4e478f65506544`；评审前 gate 证据 SHA256：`c63c3cf092798f92e9bbfb4ba8d1757bfb2bc5b9b198b5fb8fd98f3d380772b8`。

## 7. 第二轮复审：旧判定 → 修复 → 新判定

### 7.1 旧判定失效与复审触发

| 轮次 | 时间（UTC） | 对象 fingerprint | 独立评审记录 | verdict |
|---|---|---|---|---|
| 首轮 | 2026-12-25 15:18:00 | `451d9d1aaa111a27…` | `evidence/reviews/20261225T151800745657Z-red-team-independent-0e7d.json` | `changes-requested` |
| 修复后 | 2026-12-25 15:20:19 | `f273a32a0bcaa36f…` | 新 gate 证据 `evidence/gates/tests/20261225T152019754178Z-f273a32a-9090.json`（`exit_code=0`、`passed=true`、13 tests） | — |
| **第二轮复审** | 2026-12-25 15:21:26 | `f273a32a0bcaa36fe9e2fd73a38d5115df19f2e05a6e605d9945053081f9c680` | `evidence/reviews/20261225T152126711697Z-red-team-independent-805a.json` | **`pass`** |

作者修复触及 `core.py`、`test_export.py`、`design.md`、README 等输入，`prove` 重新记录了 f273… 的 gate 证据。旧 gate 与旧 independent/adversarial review 均已被工具标为 stale；本次重新通读当前文件、重跑测试并独立探针，**未沿用首轮任何 pass/结论**。

### 7.2 首轮问题修复核对

| 首轮问题 | 作者实际修复（当前文件） | 复审核验 |
|---|---|---|
| AC-006.2 结构性错误消息不字段特定（首轮阻断） | `core.py` L102–111：信封缺失/多余字段分别点名；L117–120：entries/budgets 类型错误分别点名；L124–135：非对象 entry、缺/多字段给 entry 序号+字段；L136–143：给出分类未 trim 的字段特定消息。`tests/test_export.py` L66–116 改用具体字段断言并补 entries/budgets 类型、非对象 entry、缺/多字段、未 trim 键用例 | 见 §7.3 消息矩阵；所有首轮复现输入现均得到字段特定 ValueError（实际运行） |
| 首轮残余：手工未 trim 分类/预算键被静默归一 | `core.py` L136–143 导入要求 entry category 与 budget key 已 trim（未 trim 显式拒绝）；`design.md` L7/L16、`README.md` L22 说明“仅规范快照”；`tests/test_export.py` L94–100、L113–116 覆盖 | 探针：`" food "` 分类 → `ledger entry category must not have leading or trailing whitespace`；`" "`/`" food "` 预算键 → `ledger budget category must be a trimmed string`；不再静默折叠。已确认 export_json 产生的规范快照不受影响 |
| 首轮不一致：备注隐私缓解只在 design 承诺、未落地 | `core.py` L79–80 `export_json` docstring 增加隐私注记；`README.md` L18–20 增加“原样包含备注”说明；`design.md` L7、L11 更新为已落实 | 实际重读 README/docstring/design，文字存在且与实现一致（导出确实包含 `note` 原字段） |
| 首轮残余：超大整数导出/导入边界未说明 | `design.md` L17 与 `README.md` L21 明确：Python 3.11+ int↔str 约 4300 位上限，极端大整数可入账但不保证 JSON 导出/导入，v1 面向常规整数分金额 | 文档已明确，不再作为隐藏承诺；行为仍为已知限制（见 §7.4） |
| AC-005.1 / AC-006.1 回归 | `core.py` 既有导出/导入路径与 budgets 后置重放不变；新增 trim 检查只影响非规范快照 | §7.3 重跑样例与扩展快照探针全部通过 |

### 7.3 复审实际命令与结果

1. `python -m unittest discover -s tests -q`（示例目录）→ **exit 0**，`Ran 13 tests in 0.002s` / `OK`。
2. 评审前 `spechelix -C ... check add-json-export`（`.venv\Scripts\spechelix.exe`）→ **exit 1**，仅剩两条 `review-required`（当前指纹的 independent、adversarial）；`tests` gate passed（exit 0）、AC 3/3 passed、tasks 2/2、`baseline_stale=false`、最新 gate `recorded_at=2026-12-25T15:20:19.754178Z`。
3. 内联探针（当前 `core.py`，未落盘）：

| 探针 | 实际输出（摘要） | 判定 |
|---|---|---|
| 信封缺 budgets | `ValueError: ledger JSON missing required field(s): budgets` | 字段特定 ✓ |
| 信封多 unknown | `ValueError: ledger JSON unexpected field(s): unknown` | 字段特定 ✓ |
| 同时缺 budgets、多 unknown | `ValueError: ledger JSON missing required field(s): budgets; unexpected field(s): unknown` | 同时指出两类 ✓ |
| entries 为 `{}` | `ValueError: ledger JSON entries must be a list` | 字段特定 ✓ |
| budgets 为 `[]` | `ValueError: ledger JSON budgets must be an object` | 字段特定 ✓ |
| entry 为 `1` | `ValueError: ledger entry 0 must be an object` | 序号+字段 ✓ |
| entry 缺 note | `ValueError: ledger entry 0 missing required field(s): note` | 序号+字段 ✓ |
| entry 多 x | `ValueError: ledger entry 0 unexpected field(s): x` | 序号+字段 ✓ |
| entry 分类 `" food "` | `ValueError: ledger entry category must not have leading or trailing whitespace` | 字段特定 ✓ |
| budget 键 `" "` / `" food "` | `ValueError: ledger budget category must be a trimmed string` | 字段特定 ✓ |
| budget 空键 `""` | `ValueError: category is required`（set_budget 校验，指向 category） | 可接受 ✓ |
| budget limit 0；amount 0；note 整数 | `budget limit_cents must be a positive integer`；`amount_cents must be a positive integer number of cents`；`note must be a string` | 字段特定 ✓ |
| schema_version 2、0、-1、"1"、None、True、False、1.0；1 | 前 8 个 `unsupported ledger schema_version`；1 接受并导出 | 版本严格性 ✓ |
| AC-005.1 回归 | 两次导出 identical、raw 紧凑无换行、entries `[food, transport]`、budgets `[food, transport]`、balance 1550 | 通过 ✓ |
| AC-006.1 回归 | 空账本、Unicode/换行备注、先设预算、预算低于已花费（1500/1000）round-trip identical；恢复后加 1 均触发 `BudgetExceeded`，余额不变（1500/1000） | 通过 ✓ |
| 重复 budgets JSON 键（残余） | `{"food":1000,"food":2000}` 仍被 Python json 取后值，导出 `{"food":2000}` | 见 §7.4 非阻断残余 |

4. `spechelix review add-json-export --reviewer "Red Team (Independent)" --mode independent --verdict pass --notes ...` → **exit 0**，生成 `evidence/reviews/20261225T152126711697Z-red-team-independent-805a.json`（`reviewer="Red Team (Independent)"`、`mode="independent"`、`verdict="pass"`、`fingerprint="f273a32a0bcaa36f…"`、`recorded_at="2026-12-25T15:21:26.711697Z"`，notes 含本次实际核对与残余风险）。
5. 复审后 `spechelix check add-json-export` → **exit 1**，只剩一条 `review-required`：缺**当前指纹**的 fresh adversarial review；`trace` 显示旧 independent/adversarial 为 stale，新 independent 为 fresh pass。即：**独立评审已通过；check 尚未通过，卡在 task-13 负责的 adversarial 复审。**

### 7.4 新判定与残余风险

- **独立复审 verdict：`pass`（第二轮）**。首轮两个问题（AC-006.2 字段特定错误、隐私披露）已关闭；当前 gate 指纹与复审记录一致，gate 已刷新；未发现新的阻断问题。首轮 SHA256（review）`832b64fb…`、复审记录 SHA256 `5aeda64fce49e9d81b10b0ba7aad6b7f8fd288240711e4c4508e8bc69c994b22`。
- **放行/归档前置条件**：deep 轨道还必须获得当前指纹的 fresh **adversarial** review（旧 `451d…` adversarial 已 stale；task-13 负责，红队未越权代替）。在 `check` 退出 0 前**不得 archive**；本报告只证明独立评审这一项已通过，不等于整体验收。
- **非阻断残余（当前设计已明示）**：①重复 JSON 键由 Python `json` 取后值（如重复 budgets/schema_version），验收标准未要求拒绝，属跨语言互操作边界；如需更严可另开加固。②≥4301 位整数金额仍可入 `add_expense` 但受 Python int 转换上限影响，无法保证 JSON 导出/导入；README/design 已明确 v1 适用范围，属已披露限制（若要在规格层设硬上限，应另走规格变更）。③深层/超大不可信输入的资源上限仍为提案 Non-Goals。④导入现只接受已 trim 的规范键（比 `add_expense` 的归一化更严格）；`export_json` 产出的快照全部满足，AC-006.1 的往返承诺不受影响，且 design/README 已将其写成明确边界。
