# Changelog

本项目遵循语义化版本；日期为 Asia/Shanghai。早期迭代记录按“基线 → 迭代一 → 迭代二 → 迭代三”保留，不删除历史缺口。

## [0.2.0] — 2026-12-26（迭代一：让验证与归档可信）

### Fixed（来自首版红队阻断项）

- **B1 / G2：exit 0 + 全 skip 或零测试不再通过。** gates schema 升级为 **2**，每个门必须声明结构化报告（`junit-xml` 或 `spechelix-json`，路径限于变更目录 `evidence/` 下）。`prove` 先删除旧报告再运行，校验测试数/通过/失败/错误/skip 计数与报告哈希；0 skip、0 run、失败/错误、报告缺失或篡改都不通过。`archive` 与 `check` 同样验证结构化结果。
- **B2 / G4：同一变更并发写不再静默丢更新。** `prove`/`review`/`task`/`rebase`/`archive` 获取 `O_CREAT|O_EXCL` 单写锁 `.spechelix/locks/<change>.lock`；并发冲突明确报锁定（退出码 2），不写状态；正常/异常路径释放自身锁；`doctor` 报告遗留锁。40 线程并发测试验证完成数=成功调用数，显式重试后 40/40 无丢失。
- **B3 / H1：`archive` 不再只信旧证据。** 持锁通过初检后删除旧报告并在当前树上重跑全部 gates；任一失败/超时/运行中变化/报告不绿即拒绝归档且规范字节不变；重跑结果、指纹写入证据与归档 manifest 的 `archive_reverification`。
- **I1：自审大小写/空白变体绕过修复。** `check` 对作者与评审人统一 `strip().casefold()` 比较；手写 `alice`/` ALICE ` 评审不计入独立评审，CLI 记录路径同样拒绝。
- **I2：`doctor` 从“只查 artifact 哈希”升级为归档审计。** 新增归档 `change.json` 元数据对账（id/title/track/author/created_at）、operations 与归档 delta 对账、policy_version 与证据对账、specs_before/after 能力哈希链、初始基线快照校验、当前规范与最新归档一致性（防手改漂移）与规范来源检查。归档时间戳改为微秒精度。
- **I3：超时不再拖延到子进程自然结束。** 门禁命令改用 `Popen`，超时后 Windows `taskkill /F /T`、POSIX 进程组 `SIGKILL` 终止进程树并回收输出；测试确认 timeout=1 对 sleep(5) 子进程在 4 秒内返回失败证据。
- **I4：嵌套工作区指纹可靠性。** 仅当工作区根就是 Git 顶层时使用 `git ls-files`；嵌套/被父 `.gitignore` 忽略的工作区退回确定性文件系统遍历，避免 git 视图为空导致源码被漏哈希。修复了测试临时目录被父仓库忽略时的误失败。
- **M1：文档诚实性。** README/局限不再把未完成的三轮迭代写成现状（v0.2 文档明确“首版+迭代一，后续进行中”）；旧版 review 与失败记录保留。

### Added / Changed

- **基线快照与 rebase 重叠保护（architect-b 的发现）**：`new` 保存目标规范原始字节快照 `.spechelix/changes/<id>/baseline/<cap>.md`；`rebase` 逐条比较本 delta 的 MODIFIED/REMOVED 需求与基线快照/当前规范。若他人在本变更创建后改过同一条款，rebase 拒绝并列出重叠 ID；必须并入当前文本后逐条 `--accept-overlap <REQ_ID>`（无 all 旗标）。rebase 更新基线/快照与 history；因基线映射/快照纳入输入指纹，旧证据与评审必然 stale，必须重新证明/评审；删除目标或 ADD 已存在等仍报 `delta-conflict`。
- 新增 `baseline-snapshot-invalid`、`report` 解析错误、`result_error`、锁定错误等可操作提示；`next`/`check` 指引同步更新。
- 指纹 schema 与 policy version 升至 2；主版本升至 0.2.0。v0.1 活跃变更的旧证据会因 policy version 变化而 stale；gates schema 1 不再被接受（升级步骤见 docs/usage.md）。
- 新增 `src/spechelix/reporting.py`（结构化结果契约解析与绿色判定）、`tests/test_reporting.py`、`tests/test_iteration1.py`；总计 **99 项测试通过、覆盖率 85.03%、ruff 清零、build 成功**（详见 `docs/iterations/01-result.md` 与 red-team 复评）。
- 技能/AGENTS 托管块、README、使用/架构/边界/安全文档同步；LedgerLite 旧归档在增强的 `doctor` 下仍通过（4 归档、1 能力、0 活跃、0 错误）。历史归档为 v0.1 gates 产物；新建变更需使用 schema 2。

### Known Gaps（迭代一后）

- 结构化报告只约束“真实执行并报告了至少一个绿色 check”，不证明测试断言一定强或 oracle 正确；无 RED→GREEN 同 oracle、变异探针。
- 无结构化 review findings 闭环（评审 notes 仍为文字）；deep 的 independent 与 adversarial 仍可由同一评审人分别记录。
- 无自动风险分类/防降档锁；无上游导入器/迁移器/撤回命令；无断电恢复日志/跨主机锁。
- Windows + Python 3.12 本地实测；远端 CI 尚未运行。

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

### Known Gaps（历史快照；B1/B2/B3 等在 v0.2.0 已修复）

- `archive` 尚未在当前输入上重跑门禁（仅接受已经 fresh 的证据）。
- 无 RED/GREEN 同 oracle 证据、变异探针、结构化评审 finding、自动风险路由/升级锁、撤回命令、上游导入器、schema 迁移器、进程锁/崩溃恢复日志。
- 本地证据/评审可被全权重写；无外部身份、签名或抗恶意公证。
- 仅 Windows + Python 3.12 本地实测；CI 配置未在远端执行。
