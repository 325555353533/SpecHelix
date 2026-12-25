# Proposal: Add category budgets

## Why

用户希望在记账前就发现超支，而不是月底对账才发现。LedgerLite 目前只有总余额，无法表达“food 类最多花 1000 分”。在已有账本上增加按分类的预算，是最小且可独立验证的风险控制能力。

## What Changes

新增 `Ledger.set_budget(category, limit_cents)` 与 `Ledger.budget_for(category)`；当某分类存在预算时，`add_expense` 在写入前检查“该分类已花费 + 本次金额”是否超过上限。超限时抛出 `BudgetExceeded`，且账本不发生变化（INV-002）。非法预算被拒绝（INV-001）。

## Alternatives Considered

- **在调用方检查预算**：不改库，但每个调用者都要重复实现同一规则，且无法保证“拒绝时不写入”的一致性。
- **先写入、再在查询时报告超支**：实现更简单，却违反“尽早发现超支”的意图，并会留下被拒绝的支出。
- **在 `add_expense` 写入前原子检查（采用）**：改动集中在一个写入路径，容易测试，也保持既有调用者行为兼容（只有设置预算的分类才受影响）。

## Non-Goals

- 不做按月份/周期的预算重置，不做跨分类共享预算，不做币种换算；这些需要额外的时间维度或汇率契约，留给后续变更。
