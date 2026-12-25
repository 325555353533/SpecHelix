# Constitution — LedgerLite

## Mission

LedgerLite 是一个刻意保持小巧的费用账本，用来演示 SpecHelix 如何在存量代码上建立规格基线、管理行为变更并证明交付。正确、可审计、可逆优先于功能数量。

## Non-Negotiable Invariants

- **INV-001 — Money is integer cents.** 金额一律用整数分表示；不得用浮点数记账或做相等判断。
- **INV-002 — Rejected writes change nothing.** 被验证拒绝的操作不得部分写入账本或预算。
- **INV-003 — External data is versioned.** 任何导出/导入格式必须带显式 schema 版本，未知版本必须拒绝。
- **INV-004 — No silent behavior change.** 既有行为的变化必须由显式的前后规格与新增/修改的验收标准说明。

## Quality Bar

- 每条验收标准必须有可重跑的行为测试；边界与失败路径与正常路径同等重要。
- 所有需求编号与验收编号全局唯一；变更完成后由非作者评审。
- 高风险/外部契约变更（如导入导出）必须写回滚方案并做对抗性评审。

## Decision Rules

- 当简洁与功能数量冲突时选择简洁；当便利与账本不变量冲突时选择不变量。
- 新的可选行为默认不破坏既有调用者；不引入第三方运行时依赖。

## Amendment

宪章由项目所有者修订；不得为了让某个变更通过门禁而临时改写不变量。

_Last reviewed: 2026-12-25_
