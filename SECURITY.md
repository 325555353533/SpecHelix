# Security Policy & Trust Model

## 报告漏洞

本仓库是本地工程交付，尚无公开的漏洞邮箱或远端 issue 跟踪器。若在采用的组织中发现问题，请通过该组织的私有安全渠道联系维护者，并在修复前避免公开披露可复现的利用细节。不要在报告中附带真实密钥、令牌或生产数据。

## 信任模型（先读）

SpecHelix v0.4 是**本地、仓库原生、离线**的 SDD 控制平面。它帮助团队让规格、变更、验证证据与评审/发现变得可审计，但**不是沙箱、SSO 系统或外部公证服务**。

### 攻击面与边界

| 面 | 现状 | 安全含义 |
|---|---|---|
| 网络 | 核心不发起任何网络请求，无遥测，无自动更新 | 离线可用；依赖/安装本身仍由包管理器负责 |
| 命令执行 | `prove` 与 `archive` 在仓库根以 `shell=True` 执行 `gates.json.command`（`archive` 在当前树重跑全部门禁） | `gates.json` 与报告书写器是受信任代码，等同 Makefile/package scripts。不要对不可信仓库运行 `prove`/`archive`。v0.3 无沙箱、无环境变量白名单；超时杀进程树只是尽力而为的本地保护 |
| 路径 | change/capability/gate ID 白名单校验；拒绝 `..`/分隔符；相对路径由 ID 构造 | 相比把用户输入直接拼路径的脚本，降低目录穿越/误删风险；未单独做符号链接逃逸的全面防护 |
| 写入 | 常规文件原子替换；归档按预检→同一规范快照合并→CAS→规范写→目录移动→manifest 写，异常时按快照尽力回滚；同变更单写锁与工作区级 archive 锁 | 防止常见并发/部分失败半写；不是断电一致性或分布式锁；CAS 与 replace 之间仍有极小外部非协作写入窗口；跨主机/NFS 不互斥 |
| 证据/评审 | 本地 JSON + SHA-256 指纹、严格 JUnit 容器/根汇总/JSON 报告结构校验与哈希、check 重解析报告比对 evidence、非作者检查（trim/casefold）、findings 原评审人关闭规则（新指纹）、deep 双评审人键分离、运行中变更检测、单写锁 | 防误用/旧证据/自审/全 skip 或零运行/报告或 evidence 被单独篡改/隐藏 JUnit 容器/其他评审人覆盖发现（工具层）；findings 与 reviewer 是归因字符串，不认证身份，换名可绕过严规则；拥有完整写权限者仍可伪造或重算。**强身份与抗篡改需受保护分支、独立 CI 重跑、评审者权限隔离或外部签名** |
| 归档 | `manifest.json` 含 artifact 哈希、归档重跑记录、前后规范哈希、evidence_digest；`doctor` 校验 artifact、字段集/元数据、operations、acceptance_covered、archived_at 与重验证据时间/摘要绑定、policy_version、archive_reverification 与归档 evidence、能力链与当前规范漂移；v0.1/v0.2 legacy 兼容 | 检测误改/损坏/内部不一致；同样不是外部不可抵赖证明；不能发现从初始就自洽伪造的完整历史（含同时重写全部字段/哈希者）；v0.2 信息性 generator_version 仅 warning、不独立验证 |
| Agent 技能 | 纯 Markdown 提示，薄适配复制 | 提示不是强制门禁；Agent 仍可能违反指令，必须由 CLI/CI 门禁兜底 |
| 测试执行超时 | `Popen` 等待；超时 Windows `taskkill /F /T`、POSIX 进程组 SIGKILL，再收集输出；超时记失败证据 | 进程树终止是尽力而为；恶意命令可逃逸/留下副作用（工作区变化会被指纹判失败）。不要把不可信命令当作安全边界 |
| 依赖/供应链 | 运行期零第三方依赖；开发期 pytest/ruff/build | 发布轮子前检查 `python -m build` 产物仅含预期源码/模板；本交付未上传任何包仓库 |

### 组织落地建议

1. 在受保护分支上要求 `spechelix check --strict --json` 与 `spechelix doctor --json` 通过；禁止作者自行推送包含手改证据/评审的变更。
2. CI **重新运行** `spechelix prove <change> --all` 或直接运行项目测试，然后 `check`；不要只相信 PR 中的本地证据。
3. 审查 `gates.json` 与测试的变更（类似审查 CI 配置与 Makefile）；对 `deep` 变更要求独立 reviewer 与对抗性审查由**不同人**完成；处理 findings 时由原评审人复核关闭，不接受其他评审人的 fresh pass 覆盖 blocker/major。
4. 用组织身份/CODEOWNERS 约束 `author` 与 `reviewer` 的真实性；CLI 中的名字只是归因，不是身份认证。
5. 不把 `.spechelix/` 中的 token 或秘密写入证据；`prove` 只保存输出尾部与摘要，但 stdout/stderr 尾部可能包含敏感日志，JUnit XML 的失败消息/属性也可能含敏感内容。运行门禁前请确保输出与报告已脱敏。证据、报告与评审文件以仓库权限存储。
6. 定期备份/版本控制 `.spechelix/`；`doctor` 不能替代备份。

## 已知非问题

- 未发现 XSS/CSRF/远程代码执行服务器面：本项目不含 Web 服务或浏览器扩展。
- 遥测/数据外传：无。
- 自动安装/升级：无。

## 版本支持

当前为 v0.4.0 工程质量基线（首版+迭代一+迭代二+迭代三）；安全修复随迭代发布，详见 `CHANGELOG.md`。本文件不构成法律建议或安全保证。
