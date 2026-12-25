# Design: Codify existing ledger behaviour

## Approach

只写规格与验证计划，不触碰 `ledgerlite/core.py`。需求按用户可观察的结果编号；每条 AC 都指向已有行为测试能够断言的场景。把“记录并汇总”“拒绝非法金额”“拒绝非法分类/备注”拆成不同需求，便于后续只修改其中一条。

## Risks

- 规格可能把实现细节当成契约（例如内部列表结构）。缓解：只陈述公开方法 `add_expense`、`balance_cents` 的可观察结果。
- 现有测试遗漏了 `True`/`None` 等边界；本基线补齐这些测试，不改生产代码。
- 基线归档后，任何错误文案变化都必须走 MODIFIED delta，防止“隐式规格漂移”。

## Verification Strategy

运行 `python -m unittest discover -s tests -q` 覆盖记录/余额、金额验证与分类/备注验证。证据由 `spechelix prove` 记录；另一位评审者核对每条 AC 是否真的被测试断言、是否只是重复实现。无跨边界写操作，因此不需要额外回滚步骤。
