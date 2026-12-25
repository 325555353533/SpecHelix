# Proposal: Clarify invalid amount error

## Why

当前非法金额的报错是 “amount must be a positive integer”，调用者容易误传 12.5 元而不是 1250 分，或在看到报错后仍不知道参数单位。把错误文案明确为“amount_cents 必须是正整数分值”，可减少误用，不改变任何控制流。

## What Changes

将非法金额的 `ValueError` 文案改为 `amount_cents must be a positive integer number of cents`，并更新规格 FR-002 与测试断言。接受/拒绝的输入集合与账本状态完全不变。这是低风险、可逆的文案级变更，因此使用 light 轨道。
