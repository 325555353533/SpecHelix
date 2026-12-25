# Proposal: Add versioned ledger JSON export and import

## Why

用户需要把账本带到另一台设备或另一个工具，也需要在升级前做可验证的备份。目前账本只在内存中，进程退出即丢失。提供一个版本化、确定性的 JSON 交换格式，是外部数据契约，涉及金额正确性、备注隐私与向后兼容，因此按 deep 轨道处理。

## What Changes

新增 `Ledger.export_json()`：输出带 `schema_version: 1` 的确定性 JSON（键排序、紧凑分隔符），包含按录入顺序排列的 entries 和按分类排序的 budgets。新增 `Ledger.from_json(text)`：严格校验信封、版本、每个 entry 与 budget，通过既有 `add_expense`/`set_budget` 规则重建账本；未知字段、错误类型、非法金额/预算与不支持的 schema 版本全部抛出 `ValueError`，不产生部分对象。

## Alternatives Considered

- **CSV 导出**：人类可读，但类型/嵌套信息弱，解析歧义多（引号、换行、空备注/缺失字段），不适合作为完整恢复格式。
- **pickle**：实现最快，但绑定 Python 类版本、执行任意对象反序列化风险高，不可跨语言/不可审计。
- **无版本 JSON（直接 dump 内部状态）**：简单，却让未来演进无法拒绝不兼容数据，违反 INV-003。
- **带显式 schema 版本、严格字段校验与确定性序列化的 JSON（采用）**：可读、可审核、可拒绝未知版本，且仅依赖标准库。

## Non-Goals

- 不提供 CSV、加密、压缩、签名或云同步。
- 不改变现有记账、余额、预算的公开行为与内存模型。
- 不实现 schema v2 或自动迁移；未知版本必须拒绝，未来版本另开变更。
- 不承诺对不可信输入做资源上限/DoS 防护（例如超大 JSON 的内存消耗），调用方需限制输入大小。
