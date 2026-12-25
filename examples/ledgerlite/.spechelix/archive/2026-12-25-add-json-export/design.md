# Design: Add versioned ledger JSON export and import

## Approach

在 `ledgerlite.core` 引入常量 `EXPORT_SCHEMA_VERSION = 1`。`export_json` 构造只含 `schema_version`、`entries`、`budgets` 的字典：entries 复制为独立 dict（防止调用方改动内部状态），budgets 按分类名排序；`json.dumps(..., ensure_ascii=False, sort_keys=True, separators=(",", ":"))` 保证同一账本在同一环境得到完全相同的字符串。

`Ledger.from_json(text)` 先解析 JSON，再严格验证信封（恰为三个字段；缺失/多余字段分别点名）、版本（必须是整数 1，显式排除 bool）、entries 为 list、budgets 为 dict。对每个 entry 分别检查“是对象、字段齐全且无多余字段、分类已 trim”，错误消息点名 entry 序号与具体字段；budgets 的键也必须已 trim。随后创建空 Ledger，按顺序调用 `add_expense` 重放 entries，使既有金额/分类/备注校验成为唯一规则来源；再调用 `set_budget` 重放 budgets（预算在 entries 之后设置，因此即使合法账本中预算低于已花费也能恢复，不触发写入检查）。任何步骤抛出的 ValueError 向上传播，调用方不会得到半初始化对象；没有共享可变状态。`export_json` 的 docstring 与示例 README 明确提示：备注会原样导出，快照应按敏感数据保管。

## Risks

- **隐私**：备注 `note` 会原样导出；这是用户要求的完整恢复，但导出文件可能含敏感文本。缓解：在示例 README 与 docstring 标明导出包含备注；不做隐式加密，避免给用户“已脱敏”的错觉。
- **兼容性**：改变字段集合/类型会造成旧文件无法导入。缓解：显式版本 + 严格字段集合 + 拒绝未知版本；未来版本另立变更。
- **非确定性序列化**：dict 插入顺序、空白差异会让相同数据产生不同输出，影响缓存/审计。缓解：`sort_keys=True` 与固定 budgets 排序；entries 的顺序本身是业务数据，保留语义顺序。
- **导入期间施加预算检查**：若先设预算再重放 entries，可能拒绝一个先前合法导出的快照。缓解：先重放 entries 后设置 budgets，最终仍通过 `set_budget` 校验。
- **恶意/损坏输入**：超深 JSON 或超大输入不在 v0.1 防护范围；非字符串、非法 JSON、未知字段与错误类型均转成明确 ValueError。
- **规范键空间**：导入只接受已 trim 的分类/预算键，避免 `"food"` 与 `" food "` 在归一时静默折叠；非规范快照被显式拒绝。
- **超大整数边界**：Python 3.11+ 对 int↔str 约有 4300 位安全上限；`add_expense` 不限制金额上界，因此极端大整数可以入账但不能保证 JSON 导出/导入。v1 面向常规整数分金额；该已知限制写入示例 README，不用全局放宽解释器安全限制来掩盖。

## Verification Strategy

`python -m unittest discover -s tests -q` 运行新增 `LedgerExportTests` 与全部既有测试（13 项）。测试独立断言：schema 版本、entries 顺序与金额、budgets 排序、同账本两次导出相等、导出→导入→再导出相等、导入后预算仍能阻断超支；并覆盖非法 JSON、非对象/缺失字段/多余字段（分别点名）、错误版本（2、0、"1"、None、True）、entries/budgets 类型错误、非对象 entry、未 trim 分类/预算键、非法金额（0、-1、True、1.5）与非法预算/分类。独立评审核对 AC-005.1/AC-006.1/AC-006.2 与断言对应；对抗性评审重点尝试“未知版本被接受”“预算检查顺序绕过”“部分写入/共享引用”“错误类型混入”“归一化碰撞”“超大整数边界”六类攻击。

## Rollback

本变更只追加函数与常量，不修改持久化格式、不修改既有 `add_expense`/`balance_cents`/预算行为。若上线后发现缺陷：回退本次代码提交即可恢复原接口；已有导出文件保留为普通 JSON，不影响内存账本。若已向用户发布对外契约，则通过后续新增变更提供修复/新版本，不静默改变 v1 语义。无需数据迁移或破坏性清理。
