# Third-Party Notices and Attribution

SpecHelix 原创代码与文档自本版本起采用 **SpecHelix No-Claude Non-Commercial License 1.0**（见 `LICENSE`）：禁止商业使用，并排除 Anthropic / Claude；截至 commit `206deb8`（2026-12-27）的历史副本仍为 MIT License（见 `LICENSE-MIT`）。本仓库**未打包、复制或修改**任何上游项目的源代码。下列项目仅作为机制、概念与事实的研究对象，其自身仍按各自许可证授权；名称与商标归各自权利人所有。这不是法律意见；采用前请核对上游最新许可证。

| 项目 | 权利人/维护者 | 仓库 | 许可证（采集于 2026-12-25 的上游 LICENSE） | 本项目的使用方式 |
|---|---|---|---|---|
| OpenSpec | Fission AI Inc. | https://github.com/Fission-AI/OpenSpec | MIT | 参考变更提案/delta/归档审计机制；报告中的事实与行号引用 |
| GitHub Spec Kit | GitHub, Inc. | https://github.com/github/spec-kit | MIT | 参考宪章/规格/计划/任务分层与编号思想；不复制模板长文 |
| Superpowers | Jesse Vincent（obra） | https://github.com/obra/superpowers | MIT（仓库中 Contributing Covenant 等第三方片段另有许可） | 参考澄清、备选比较、TDD/独立评审纪律；未复制长文、CoC 或来源不明材料 |
| BMAD Method | BMAD 社区/维护者 | https://github.com/bmad-code-org/BMAD-METHOD | MIT + 商标条款（GitHub API 识别为 NOASSERTION） | 仅生态扫描与机制对照，不复制代码/文档 |
| Agent OS | Builder Methods | https://github.com/buildermethods/agent-os | 见上游 | 仅生态扫描 |
| SpecAtlas | AlonsoAM | https://github.com/AlonsoAM/specatlas | MIT | 仅生态扫描与“前车”对照 |
| Specstride 等 | 各自维护者 | 见 `research/upstream/landscape.md` | 各自许可 | 仅生态扫描 |
| Kiro | AWS | 官方产品文档（闭源） | 不适用 | 仅概念对照（specs/steering/EARS） |

## 概念与标准的归属

- “Spec-Driven Development（SDD）”为通用行业术语，非本项目首创。
- Given/When/Then（BDD）、EARS、Constitution 等为公开工程实践/方法名；本项目实现的是自己的受限语法与轻量检查，不声称兼容或认证任何标准。
- AGENTS.md 是开放约定；本项目只向其写入带标记的托管块。

## 上游事实核验范围

- 时间：2026-12-25（Asia/Shanghai）；方法：浅克隆 `--depth 1` 静态阅读 + Git 元数据 + 部分 GitHub API/npm registry 快照。**未**运行上游安装、测试或 LLM 行为评估。
- 具体 commit、版本、行号与局限见 `research/upstream/{openspec,spec-kit,superpowers,landscape}.md`。
- 若未来实现导入/导出适配器，应另行核对上游许可证文本与商标政策，并在发布包中附带必要的许可与 NOTICE。
