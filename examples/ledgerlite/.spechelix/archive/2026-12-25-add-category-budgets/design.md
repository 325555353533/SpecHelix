# Design: Add category budgets

## Approach

在 `Ledger` 内增加 `_budgets: dict[str, int]`，以 trim 后的分类为键。`set_budget`/`budget_for` 负责校验与规范化；`add_expense` 在完成金额、分类、备注验证后，读取分类预算并计算该分类已有支出与本次金额之和。仅当超过上限时抛出 `BudgetExceeded(category, limit_cents, attempted_cents)`，且不修改 `_entries` 或 `_budgets`。设置新预算可覆盖旧值，立即对下一次写入生效。

## Risks

- 如果先 append 再检查，会留下部分写入；本设计把检查放在 append 之前，测试断言超限后余额不变。
- 分类规范化不一致（“ food ”与“food”）会导致预算绕过；读写都使用 `strip()`。
- 整数溢出在 Python 中不存在；浮点与布尔被显式拒绝（`bool` 是 `int` 子类，必须单独排除）。
- 没有时间窗口可能使用户误以为预算是永久的；在文档与错误中明确是“分类累计预算”，月度周期不在本变更范围。

## Verification Strategy

`python -m unittest discover -s tests -q` 运行新增的 `CategoryBudgetTests` 与既有 `LedgerBaselineTests`：覆盖恰好达到上限、超限回滚、分类隔离、预算替换与全部非法输入。独立评审者核对 AC-003.1、AC-003.2、AC-004.1 与测试断言一一对应，并检查 `BudgetExceeded` 的结构化属性。无持久化格式变更，代码回滚即恢复旧行为。
