# Changelog

本项目遵循语义化版本；日期为 Asia/Shanghai。早期迭代记录按“基线 → 迭代一 → 迭代二 → 迭代三”保留，不删除历史缺口。

## [0.1.0] — 2026-12-25（首版）

### Added

- 零第三方运行时依赖的 Python 3.11+ `spechelix` / `shx` CLI 与 `service.SpecHelix` 门面。
- 仓库原生工作区 `.spechelix/`：宪章、规范主文件、变更、归档与证据。
- 受限 Markdown 规格语法：稳定需求 ID、Given/When/Then AC、delta `ADDED/MODIFIED/REMOVED`、确定性合并与渲染。
- 三条风险自适应轨道（light/standard/deep）及提案/设计/评审最低要求。
- `init`（含 `--force` 刷新、AGENTS 托管块、Claude/Codex/Cursor/通用薄适配）与 `new`（轨道模板）。
- 确定性评估：结构/规范/追溯/覆盖/门禁/评审/基线，派生 `draft→…→verified` 阶段与 `next` 建议。
- `prove`：真实执行门禁命令，记录退出码、耗时、输出摘要/尾部、Git 快照与输入指纹；检测运行中工作区变化与超时。
- 输入指纹：覆盖宪章、提案、设计、增量规格、门禁与源码树；任务勾选/证据文件不误伤；Git 感知 + 文件系统回退。
- 非作者评审记录（independent/adversarial；pass/changes-requested），同作者被拒；证据/评审随输入失效。
- `archive`：当前证据门校验、delta 合并、全局 ID 唯一性、前后规范哈希、artifact 哈希清单、受控失败回滚。
- 基线哈希、`baseline-stale` 检测、显式 `rebase --reason` 与 history。
- `trace` 正向链、`doctor`（规范/归档完整性/适配器/活跃提示）。
- 75 项 pytest 测试（覆盖率 86.71%，门槛 85%）、ruff 清零、构建配置、CI 配置。
- 研究：三张截图分析、三份上游核验、生态扫描、五案设计、红队独立评分、条件性选择 ADR。

### Known Gaps

- `archive` 尚未在当前输入上重跑门禁（仅接受已经 fresh 的证据）。
- 无 RED/GREEN 同 oracle 证据、变异探针、结构化评审 finding、自动风险路由/升级锁、撤回命令、上游导入器、schema 迁移器、进程锁/崩溃恢复日志。
- 本地证据/评审可被全权重写；无外部身份、签名或抗恶意公证。
- 仅 Windows + Python 3.12 本地实测；CI 配置未在远端执行。
