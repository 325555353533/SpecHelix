# LedgerLite 深度变更 `add-json-export` 对抗性评审报告（第二轮复审 · 当前状态）

- 评审人：**Superpowers Scout (Adversarial)**，非作者（`change.json` 的 author=`Example Author`）
- 模式：`adversarial`；复审时间：2026-12-25 23:20–23:23（Asia/Shanghai）
- 当前变更指纹：`f273a32a0bcaa36fe9e2fd73a38d5115df19f2e05a6e605d9945053081f9c680`
- 当前 CLI 记录（fresh pass）：`examples/ledgerlite/.spechelix/changes/add-json-export/evidence/reviews/20261225T152219147461Z-superpowers-scout-advers-f6f3.json`（recorded_at `2026-12-25T15:22:19.147461Z`；28,197 字节；notes 4,453 字符）
- **最终裁定：`pass`** — 首轮唯一阻断 B-1（承诺的备注隐私告知缺失）已修复；对修复后代码重跑整套攻击，未发现阻断缺陷。少量非阻断残余见 §6。
- 历史：首轮评审记录 `20261225T151927511077Z-superpowers-scout-advers-6bf6.json`（指纹 `451d9d1aaa111a27cb9a122decc4cbac581b0d9074b16f81e059ae3fa125199a`，`changes-requested`）保留但已 **stale**，不参与当前门禁；其唯一阻断 B-1 的复核见 §3。

## 1. 结论摘要

1. **B-1 已修复**：`README.md:18-23` 新增“数据与隐私说明”，明确导出快照**原样包含每条 `note`**、应与原账本同等小心保管、不应公开分享未脱敏数据；`ledgerlite/core.py:76-81` 的 `export_json` docstring 新增 “Privacy note: each entry's `note` is exported verbatim. Treat the exported snapshot as sensitive as the original ledger.”。备注原样导出仍是 FR-005 的契约内行为（不是缺陷），承诺的告知现已落地。
2. **修复后功能面未发现阻断缺陷**：重新执行 121 个定向应拒输入（A–D 共 121 个全部 `ValueError`）、300 个随机账本往返/越界探针（300/300）、200 个对合法导出注入首尾空白 category/预算键（200/200 被拒）、1500 次单字段类型变异（1411 次 ValueError、89 次仍合法被接受、0 次 KeyError/TypeError 等其他异常）。
3. **真实测试与门禁**：`python -B -m unittest discover -s tests -v` → **13/13 OK**，exit=0；最新 gate evidence `20261225T152019754178Z-f273a32a-9090.json` 的 fingerprint 与当前一致（`f273a32a…`）、`exit_code=0`、`passed=True`。评审前 `check` 只剩 `review-required`（adversarial；independent 已由 Red Team (Independent) 在 `f273a32a…` 上记录 pass）；记录本次 pass 后 `check` → `[OK] add-json-export [deep] phase=verified - every gate and required review is satisfied`，exit=0。
4. 新发现仅 **1 项非阻断文案偏差**：`design.md:7` 称“错误消息点名 entry 序号与具体字段”，但未 trim 分类的消息是 `ledger entry category must not have leading or trailing whitespace`，点了字段未点 entry 序号（仍为字段级 `ValueError`，不是阻断）。详见 §5.4 与 §6 R-7。

## 2. 复审依据、只读约束与命令证据

- 首轮 B-1 修复后，lead 重跑了 `prove`：当前最新 gate evidence 为 `20261225T152019754178Z-f273a32a-9090.json`，`recorded_at=2026-12-25T15:20:19.754178Z`，`command=python -m unittest discover -s tests -q`，`exit_code=0`，`passed=True`，`fingerprint=f273a32a0bcaa36fe9e2fd73a38d5115df19f2e05a6e605d9945053081f9c680`。工作区另保留旧指纹 `451d9d1a…` 的 gate/review 记录（stale，不被 check 计入）。
- 只读约束：未改示例代码/规格/测试/任务/gates/归档。临时脚本仅在 `%TEMP%`：`C:\Users\13693\AppData\Local\Temp\ledgerlite_adversarial_probe_v2.py`、`..._fuzz_v2.py`，不在示例目录。运行测试均加 `-B` + `PYTHONDONTWRITEBYTECODE=1`。评审前后源文件 SHA-256 前缀不变：
  - `ledgerlite/core.py`=`01CAFAA785748E19`；`tests/test_export.py`=`AE318D804D0AD83F`；`README.md`=`014399FBA00808B1`；`changes/add-json-export/design.md`=`7EAFE1504288CB17`；delta `specs/ledger/spec.md`=`77CFD288B8F14345`。
- 与首轮相比的文件变化（由 lead/作者侧完成）：`core.py`（6406 B，字段级错误/分型/规范键校验/docstring）、`tests/test_export.py`（5959 B，扩展断言）、新增 `README.md`（2925 B）、`design.md` 更新（4189 B）；delta spec/canonical spec 未改。

命令（可复现）：

```powershell
$ex = 'D:\d盘\spechelix\examples\ledgerlite'
$shx = 'D:\d盘\spechelix\.venv\Scripts\spechelix.exe'

# 1) 评审前状态（复核当前状态）
& $shx -C $ex check add-json-export
# 输出：[FAIL] add-json-export [deep] phase=implemented
#   [ERROR] review-required: deep track requires a fresh adversarial review ... 
# 仅剩 adversarial 评审缺失；independent 已在当前指纹 pass。exit=1。

# 2) 真实测试
cd $ex
python -B -m unittest discover -s tests -v
# Ran 13 tests in 0.005s / OK / exit=0

# 3) 修复后重新写的对抗探针（均在 %TEMP%）
$env:PYTHONPATH = $ex
& 'D:\d盘\spechelix\.venv\Scripts\python.exe' -B "$env:TEMP\ledgerlite_adversarial_probe_v2.py"   # exit=0
& 'D:\d盘\spechelix\.venv\Scripts\python.exe' -B "$env:TEMP\ledgerlite_adversarial_fuzz_v2.py"    # exit=0

# 4) 记录 pass 后
& $shx -C $ex check add-json-export
# [OK] add-json-export [deep] phase=verified - every gate and required review is satisfied
#   No issues. exit=0
```

## 3. 首轮唯一阻断 B-1 的复核（已解决）

| 首轮 B-1 要求 | 当前证据 | 状态 |
|---|---|---|
| 示例 README 标明导出含备注/隐私风险 | `README.md:18-23` “数据与隐私说明”：导出快照**原样包含每条记录的 `note` 备注**；应与原始账本同等小心保管；不应公开分享未脱敏数据。并补充 4300 位超大整数边界（21）与规范快照/未知版本/资源隔离 Non-Goal（22-23） | **已修复** |
| `export_json` docstring 标明备注原样导出 | `core.py:76-81`：`Privacy note: each entry's ``note`` is exported verbatim. Treat the exported snapshot as sensitive as the original ledger.`（实测 `Ledger.export_json.__doc__` 含该段） | **已修复** |
| 不做隐式加密/脱敏，保持全保真 | 实测 `add_expense(10,"food",note="PRIVATE-NOTE-9f3c-ALPHA").export_json()` → `{"budgets":{},"entries":[{"amount_cents":10,"category":"food","note":"PRIVATE-NOTE-9f3c-ALPHA"}],"schema_version":1}`；README 明示按敏感数据保管；未引入加密/脱敏 | 符合设计（备注明文是契约，不是缺陷） |
| 设计文档同步 | `design.md:7,11` 已写明 docstring+README 的隐私告知；`README:34` 指向独立/对抗评审报告 | 已同步 |

结论：**B-1 阻断关闭**。旧 `changes-requested` 记录保留在 `evidence/reviews/` 作为审计历史，但因指纹不同已 stale，不满足/不阻断当前状态（当前 `check` 未将其计入）。

## 4. 修复后的实际攻击矩阵（重新执行，非沿用首轮）

探针 v2 针对当前实现重写，`exit=0`；A–D 共 **121** 个应拒输入全部抛出 `ValueError` 且消息符合断言：

| 攻击面 | 本轮实际输入 | 观察结果（当前代码） |
|---|---|---|
| schema 版本 | `2,0,-1,99,"1","01","1 ",1.0,True,False,None,[],{},10**20`；raw `NaN/Infinity/-Infinity/1e0/-0`；缺失 `schema_version` | 全部 `ValueError("unsupported ledger schema_version")` 或 `missing required field(s): schema_version`；21 例 |
| 重复 JSON 键（额外） | `{"schema_version":2,"schema_version":1,...}` / 反向 | Python last-wins：前→后 1 被接受；反向拒绝 → **残余 R-3（非阻断）** |
| 信封 | 非法 JSON/空/空白/尾随垃圾/BOM；`[]/null/true/1/"str"/{}`；缺 `entries`/`budgets`；extra `unknown`；同时缺 `budgets`+多 `extra`；entries 为 `{}/"x"/null`；budgets 为 `[]/"x"/null/10` | 全部 `ValueError`；缺失/多余分别点名（如 `ledger JSON missing required field(s): budgets; unexpected field(s): extra`）；类型错误分型为 `ledger JSON entries must be a list` / `ledger JSON budgets must be an object`；23 例 |
| entry 字段/类型 | 非法 amount：`0,-1,-100,True,False,1.5,100.0,"100",None,[],{},-0/1e2/NaN/Infinity/-Infinity/1.0000000000000002`；缺 amount/category/note；extra `memo`/空键/`__proto__`/`amount`；非对象 `[]/"x"/1/null/true`；category `""/None/42/True/[]/{}`；note `None/42/True/[]/{}` | amount → `amount_cents must be a positive integer number of cents`；缺字段 `ledger entry 0 missing required field(s): <字段>`；多余 `ledger entry 0 unexpected field(s): <字段>`（多缺/多多余按字段名排序）；非对象 `ledger entry {i} must be an object`；category → `category is required`；note → `note must be a string`；49 例（含下方 canonical） |
| **新**：未 trim 分类/预算键 | entry category：`"   "`, `" food "`, `"food "`, `"\tfood"`, `"food\n"`, `"\u00a0food"`, `"food\u3000"` → 全部 `ledger entry category must not have leading or trailing whitespace`；budget keys `" "`, `"\t"`, `"\u00a0"`, `" food "`, `"food "`, `"\t\n"` → `budget category must be a trimmed string`；空预算键 `""` → `category is required`；空白重复键 `{"food":100," food ":50}` 两种顺序均拒 | **归一化碰撞被拒**（首轮 R-6 已关闭）；public `add_expense(100," food ")` / `set_budget(" food ",500)` 仍 trim 为 `food`（既有行为不变，实测导出 `{"budgets":{"food":500},...}`） |
| 非法/零/负预算 | limit `0,-1,-9223372036854775808,True,False,1.0,"100",None,[],{},-0/1e2/NaN/Infinity/-Infinity`；budgets 容器 `[]/"x"/10/null` | 全部 `ValueError`（`budget limit_cents must be a positive integer` / `ledger JSON budgets must be an object`）；28 例 |
| 合法极端值 | amount=`2**128`；budget=`2**128`；canonical category `"food"`；中文+换行备注 | 接受；往返/再导出保持。非规范 `" food "` 只在公开写 API 被 trim，在 JSON 导入中拒绝（见 §5.4） |
| 预算重放顺序 | 见 §5.1 | 接受可达超支快照，但后续 `+1` 被拒且余额不变；不变量成立 |
| 顺序/预算排序 | 见 §5.2 | 顺序保持、预算稳定排序、字节一致 |
| 共享状态 | 见 §5.3 | 隔离成立 |
| 备注/异常消息 | 见 §5.4 | 值不泄漏；新字段名回显/序号小偏差见残余 |
| 大/深输入 | 见 §5.5 | 已文档化边界；非阻断 |

所有应拒输入均得到 `ValueError`；探针未观察到“非法输入被接受”或“合法导出被拒”的功能性反例。

## 5. 关键不变量实测

### 5.1 预算重放顺序（仍按设计，不构成绕过）

```python
orig = Ledger(); orig.set_budget("food", 1000); orig.add_expense(800, "food"); orig.set_budget("food", 700)
snap = orig.export_json()
# {"budgets":{"food":700},"entries":[{"amount_cents":800,"category":"food","note":""}],"schema_version":1}
rest = Ledger.from_json(snap)
assert rest.export_json() == snap and rest.budget_for("food") == 700 and rest.balance_cents() == 800
rest.add_expense(1, "food")     # BudgetExceeded: limit 700, attempted 801；balance 仍 800
rest.add_expense(1, "other")    # 允许；balance 801
```

任意快照 `entries:[800]`, `budgets:{"food":100}` 也被接受，但 `add_expense(1,"food")` → `BudgetExceeded: limit 100, attempted 801`、balance 保持 800。结论同首轮：implementation 先 entries 后 budgets（`core.py:122-144`），`design.md:7,14` 明示该恢复语义；该状态可由公开 `set_budget` 降低已有预算到达。**任何新费用越过预算仍被拒且不改账本**；“导入接受 spent>budget、只拦未来新增”仍是残留学语义（R-2），不是绕过。

### 5.2 顺序与确定性

- 预算反序插入构造的同一账本导出完全相同；entries 顺序 `zeta, Alpha, 中文, zeta` 保持；反转 entries 导出不同（预期）。
- 预算键顺序 == `sorted(["zeta","Alpha","éclair","中文","_x","a"])` == `["Alpha","_x","a","zeta","éclair","中文"]`；输出 == `json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))`，无裸换行；`export→from_json→export` 与两次导出均相等。
- **fuzz v2（300 随机账本，exit=0）**：随机 amount（含 `2**80`）、Unicode/换行/逗号引号备注、带空白输入由公开 API trim、预算先后设置/事后压到超支；断言导出中所有 entry category 与 budget key 均已 trim；往返逐字节一致、balance/budgets 一致、每预算分类最小越界探针 `max(1, limit - spent + 1)` 均 `BudgetExceeded` 且 balance 不变 → **300/300**。
- **canonical fuzz（200/200）**：对合法导出给 entry category 或某个预算键加首尾空白，再 `from_json` → 全部被拒（与 README:22 一致）。
- **mutation fuzz（1500）**：单字段类型替换（version/entries/entry_key/amount/category/note/budgets/budget_val/extra/untrim 等）：`{'ValueError': 1411, 'accepted': 89, 'OTHER': 0}`；抽查 accepted 例子为合法值如 category/note 字符串 `"x"`、`"NaN"`（作为字符串）、budgets `{"x":1}`，未发现非 ValueError 的崩溃或非法状态。

### 5.3 共享可变状态（未回归）

| 攻击 | 当前结果 |
|---|---|
| 篡改 `json.loads(export_json())` 解析出的 dict（amount/category/budgets） | 原账本再次导出不变，balance 仍 1010 |
| 篡改 `add_expense()` 返回 dict 的 amount/category | 内部存储最后 entry 仍 `{"amount_cents":7,"category":"misc","note":"ret"}` |
| 同一快照两次 `from_json` 后修改 `r_a`、`r_b` | `r_b` 导出仍等于原快照；原账本不受影响 |
| 导出返回值 | 新 `str` 对象（不可变）；`is` 为 False |

证据：`core.py:85` `dict(entry)` 浅拷贝；值仅 int/str 不可变；`core.py:86` 新 budgets dict；`core.py:88` `json.dumps` 新字符串；`from_json` 每次 `cls()` 并重新解析，不保留输入 dict 引用。未发现共享状态回归。

### 5.4 隐私与错误消息（B-1 修复后）

- **导出**：`note` 仍原样进入 JSON（FR-005 全保真；README/docstring 已披露风险）。本轮没有新增泄漏面。
- **错误值不回显**：非法 amount+`note=secret` → 仅 `amount_cents must be a positive integer number of cents`；entry 多余字段值=`secret` → 只显示字段名 `leak`，不显示值；顶层 extra 值=`secret` → 只显示 `x`；非法 JSON 含 secret → `ledger JSON is invalid`，不含 secret。未 trim category 为 `" secret "` → 固定消息，不含值。
- **新行为：多余字段名被回显**（设计上为了字段级诊断）：`ledger entry 0 unexpected field(s): SECRET-AS-FIELD-NAME-4d2e`（实测 key 原样出现在消息，值不出现）。若字段名本身承载敏感数据，或调用方把异常原文写入日志，需注意。列为残余 R-6（非阻断）。另 `sorted(extra)` 键名可含换行/超长内容，消息未截断；未发现值/备注泄漏。
- **链式异常**：`core.py:96-99` `raise ValueError("ledger JSON is invalid") from exc`；`__cause__` 是标准 `json.JSONDecodeError`，其 `.doc` 保留调用方传入的原文。外层消息不显示；标准库行为、调用方本持有输入。列残余 R-8（日志不要记录 `__cause__.doc`）。
- **一处文案偏差（非阻断）**：`design.md:7` 称“错误消息点名 entry 序号与具体字段”。实测未 trim category 的消息为 `ledger entry category must not have leading or trailing whitespace`，**没有 entry 序号**；而缺/多字段消息有 `ledger entry {index}`。仍是字段级 `ValueError`，不影响校验/安全；列 R-7，建议消息改为 `ledger entry {index} category …` 或收窄设计措辞。对应测试 `test_export.py:99` 只匹配 “category must not have leading or trailing whitespace”，未断言 index。

### 5.5 大/深输入与超大整数边界（现已文档化）

| 输入 | 本轮实测 | 文档/判定 |
|---|---|---|
| 1000 entries | import 0.0021s / export 0.0011s，54,063 B，往返一致，balance 250,500 | 正常 |
| 5000 entries | import 0.0099s / export 0.0044s，272,399 B，往返一致，balance 1,252,500 | 正常 |
| 顶层数组深度 2000 | `ValueError("ledger JSON must be an object")` | 正常拒绝 |
| 深度 5000/10000 | `json.loads` 抛 **`RecursionError`**（非 ValueError） | README:23 已声明“不提供不可信大输入的资源隔离”；design:15 列超深/超大输入不在 v0.1 防护 → 已声明边界，R-5 非阻断 |
| 5000 位 amount 的原始 JSON | 原生 `ValueError: Exceeds the limit (4300 digits)…`（仍是 ValueError，非字段专属消息） | README:21、design:17 明示 int↔str 约 4300 位上限与不保证极端整数导出/导入；R-5 已文档化 |
| `add_expense(10**5000,"food")` | 可入内存；随后 `export_json()` 抛同类 `ValueError`（4300 位） | 与 README:21 的“可入内存但不能保证 JSON 导出/导入”一致，已披露边界 |
| note 原始 token `NaN`/`Infinity` | `ValueError("note must be a string")` | 正常拒绝 |
| JSON 转义 `\\ud800` 孤立代理项 | 被接受；`export_json()` 返回含 U+D800 的 str；`.encode("utf-8")` 抛 `UnicodeEncodeError` | README 未提，非阻断加固项 R-4 |

## 6. 残余风险（全部非阻断）与加固建议

| 编号 | 残余 | 证据/说明 | 建议 |
|---|---|---|---|
| R-1 | 备注明文导出，不加密/脱敏 | FR-005 全保真；README:18-23 与 export_json docstring 已披露 | 保持；使用方按敏感备份保管；README 可提醒“分享前自行脱敏” |
| R-2 | 导入接受已超支快照（spent>budget），只拦后续新增 | §5.1；`design.md:7,14` 有意 entries-first；公开 API 可达 | 保持；README 可明确“预算是新增支出闸门，不保证存量 spent≤budget”；若全局不变量则另立变更 |
| R-3 | 重复 JSON 键 last-wins | `{"schema_version":2,"schema_version":1,...}` 被接受；反向拒绝 | 需严格互操作可加 `object_pairs_hook` 拒绝重复键并加负向测试；目前属标准 `json` 行为 |
| R-4 | 孤立代理项 \ud800 被接受，导出 str 无法 UTF-8 编码 | §5.5；README 未提 | 导入/`add_expense` 校验并拒绝未配对代理项，或导出用 `ensure_ascii=True` 并明确处理；补边界测试 |
| R-5 | 深输入 ≥5000 `RecursionError`、超大整数边界/资源无上限 | README:21,23、design:15,17 已明示；对 FR-006“invalid input MUST raise ValueError”的极端例外已披露 | 调用方限输入大小/深度；测试/deep probe 不要把 `RecursionError` 当校验失败；可在类型文档标注边界 |
| R-6 | 多余字段名在错误消息中回显（值不回显） | 新字段级消息见 §5.4；key 可含敏感信息/换行 | 日志只记错误类别或截断/转义字段名；不要把原始异常直接外发 |
| R-7 | 未 trim category 的错误消息缺 entry 序号，与 design:7 措辞不符 | `"ledger entry category must not have leading or trailing whitespace"`；缺/多字段消息有 index | 改为 `ledger entry {index} category …`，或收窄 design 措辞；非阻断 |
| R-8 | 链式 `JSONDecodeError.doc` 保留原始输入 | 标准库；外层消息不含 secret | 日志/遥测不要记录 `__cause__.doc`；只记固定消息 |
| R-9 | canonical-only 导入比 `add_expense/set_budget` 更严格 | 公开写 API 仍 trim 并接受 `" food "`；JSON 导入拒绝未 trim 分类/预算键 | 已在 README:22、design:7,16 写明；保持“导出永远 canonical、导入只收 canonical”的成对契约；如外部手写 JSON 需先 canonicalize |

首轮发现 R-6（空白重复预算键静默折叠）已在本轮 **关闭**：`{"food":100," food ":50}` 与反序均被拒。首轮 B-1 **关闭**。其余为已披露或低风险加固项。

## 7. CLI 记录、门禁状态与可追溯性

执行（reviewer/mode/verdict/notes 按任务要求；notes 4,453 字符，覆盖 B-1 复核、本轮攻击、残余风险）：

```powershell
& 'D:\d盘\spechelix\.venv\Scripts\spechelix.exe' -C 'D:\d盘\spechelix\examples\ledgerlite' review add-json-export `
  --reviewer "Superpowers Scout (Adversarial)" --mode adversarial --verdict pass --notes "<实际攻击、结果、残余风险>"
```

CLI（`--json`）返回：

```json
{
  "change": "add-json-export",
  "reviewer": "Superpowers Scout (Adversarial)",
  "mode": "adversarial",
  "verdict": "pass",
  "fresh": true,
  "recorded_at": "2026-12-25T15:22:19.147461Z",
  "evidence_path": ".spechelix/changes/add-json-export/evidence/reviews/20261225T152219147461Z-superpowers-scout-advers-f6f3.json",
  "fingerprint": "f273a32a0bcaa36fe9e2fd73a38d5115df19f2e05a6e605d9945053081f9c680"
}
```

当前 `evidence/reviews/` 清单（评审后）：

| 文件 | reviewer / mode / verdict | fingerprint 前缀 | 是否 fresh |
|---|---|---|---|
| `20261225T151800745657Z-red-team-independent-0e7d.json` | Red Team (Independent) / independent / changes-requested | `451d9d1aaa11` | 否（stale 历史） |
| `20261225T151927511077Z-superpowers-scout-advers-6bf6.json` | Superpowers Scout (Adversarial) / adversarial / changes-requested | `451d9d1aaa11` | 否（stale 历史；首轮） |
| `20261225T152126711697Z-red-team-independent-805a.json` | Red Team (Independent) / independent / pass | `f273a32a0bca` | 是 |
| `20261225T152219147461Z-superpowers-scout-advers-f6f3.json` | Superpowers Scout (Adversarial) / adversarial / pass | `f273a32a0bca` | 是（本次） |

评审后 `spechelix -C examples/ledgerlite check add-json-export` 实际输出：

```text
[OK] add-json-export [deep] phase=verified - every gate and required review is satisfied
  No issues.
exit=0
```

源文件 SHA-256 前后不变（`core.py` 前缀 `01CAFAA785748E19`；`test_export.py` `AE318D804D0AD83F`；`README.md` `014399FBA00808B1`；`design.md` `7EAFE1504288CB17`；delta spec `77CFD288B8F14345`）。临时探针仅在 `%TEMP%`（`ledgerlite_adversarial_probe_v2.py`、`ledgerlite_adversarial_fuzz_v2.py` 及其 `.out`），未留示例目录。

## 8. 最终结论

- **Verdict：`pass`**（当前指纹 `f273a32a0bcaa36fe9e2fd73a38d5115df19f2e05a6e605d9945053081f9c680`）。
- **首轮唯一阻断 B-1 已关闭**：README 隐私说明 + `export_json` docstring 隐私提示已落地，备注全保真导出与文档一致。
- **无阻断缺陷**：修复后的 canonical 校验、字段级错误分型、预算重放后继续拦截新增超支、顺序确定性、状态隔离、错误值不回显、已文档化的深/大输入与 4300 位整数边界，在本轮实际探针与 fuzz 中均成立。
- **非阻断残余**：§6 的 R-1…R-9，重点为备注明文导出（已告知）、已超支快照可导入（设计）、重复键 last-wins、孤立代理项、多余字段名回显、未 trim category 消息缺 index（design:7 文案偏差）、深输入 RecursionError/4300 位整数边界（已文档化）。
- 本报告更新后，task-13 的对抗性评审在当前指纹上完成：CLI `fresh=true`、`verdict=pass`；`check` 全绿（`phase=verified`）。
