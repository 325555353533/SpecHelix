# LedgerLite — SpecHelix 端到端样例

LedgerLite 是一个刻意保持小巧的费用账本，用来演示在存量 Python 项目上用 SpecHelix 建立规格基线、管理三类变更并留下可检查的证据与归档。项目本身只依赖 Python 标准库。

## 运行测试

```powershell
cd examples/ledgerlite
python -m unittest discover -s tests -q
```

## 账本行为

- 金额一律为正整数分；分类会 trim；备注可选、必须为字符串。
- 可按分类设置累计预算；写入前检查，超限抛 `BudgetExceeded` 且不改变账本。
- `export_json()` 导出带 `schema_version: 1` 的确定性紧凑 JSON；`Ledger.from_json(text)` 严格校验并重建账本，未知版本/字段或非法值抛 `ValueError`。

### 数据与隐私说明

- 导出快照**原样包含每条记录的 `note` 备注**；导出文件应与原始账本同等小心保管，不应公开分享未脱敏数据。
- 金额支持范围：常规整数分金额；由于 Python 3.11+ 对超大整数与字符串互转有约 4300 位安全上限，超过该范围的极端整数可以进入内存账本但不能保证 JSON 导出/导入。v1 不承诺任意精度十进制/外汇金额。
- 导入只接受规范快照：分类与预算键不得带首尾空白、字段集合必须精确匹配、版本必须是整数 `1`。未知版本不会被猜测或自动迁移。
- 不提供 CSV、加密、压缩、签名、云同步或不可信大输入的资源隔离（见该变更的 Non-Goals）。

## 归档变更（按时间顺序）

| 变更 | 轨道 | 内容 | 结果 |
|---|---|---|---|
| `codify-ledger-baseline` | standard | 把既有记录/余额/拒绝行为写成规格基线 | independent review pass，已归档 |
| `add-category-budgets` | standard | 增加分类累计预算与原子拒绝 | independent review pass，已归档 |
| `clarify-amount-error` | light | 澄清非法金额错误文案 | 无正式评审，已归档 |
| `add-json-export` | deep | 版本化 JSON 导出/导入（外部数据契约） | 首轮 independent 与 adversarial 均 changes-requested → 修复字段级错误与隐私告知 → 两位评审者在同一新指纹上 pass → 归档 |

> 独立性说明：前三个变更的评审记录使用演示角色名，不能作为真实独立评审的证据；它们只展示工件格式与门禁如何工作。`add-json-export` 的评审由 SpecHelix 团队中不参与该示例实现的其他智能体实际执行，报告见 `research/evaluation/ledgerlite-{independent,adversarial}-review.md`。该示例是产品演示夹具，不是外部用户案例。

## 检查工作区

```powershell
spechelix -C examples/ledgerlite status
spechelix -C examples/ledgerlite doctor
spechelix -C examples/ledgerlite check                # 活跃变更（当前为 0）
```

归档后的完整工件在 `.spechelix/archive/`（`trace` 只读活跃变更，归档历史直接查看目录）。规范主文件在 `.spechelix/specs/ledger/spec.md`；归档审计清单是各归档目录下的 `manifest.json`。独立/对抗评审报告见仓库根目录 `research/evaluation/ledgerlite-{independent,adversarial}-review.md`。

> 版本说明：四个归档由 SpecHelix v0.1.0 生成并保留为历史快照（gates schema 1 + `python -m unittest` 命令）。当前 v0.4.0 不接受新的 schema 1 门禁：若在此示例上继续开发，请按 `docs/usage.md` 为新的 `gates.json` 使用 `schema_version: 2` 与严格 JUnit XML / `spechelix-json` 结构化报告。旧归档在 v0.4.0 的增强型 `doctor` 下仍验证通过。另：v0.4.0 的 light 契约地板**只允许 ADDED 新需求**，任何 MODIFY/REMOVE 既有需求（包括本示例历史 `clarify-amount-error` 的改 AC 文案）都需要先 `retrack` 到 standard/deep 并获独立评审（旧归档不重评）。
