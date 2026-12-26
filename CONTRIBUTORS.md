# 贡献者与团队分工

SpecHelix 由 **1 名主控（lead）+ 10 名智能体队友**协作完成；用户提供原始需求、课程截图与三个 AtomGit/GitHub 上游入口，并授权使用 10 个智能体、5 套方案、首版与三轮迭代。以下分工与贡献均可在 `team/`、`research/`、`docs/iterations/` 与 git 历史中追溯。

## 智能体团队（共 10 名）

| 名称 | 角色 | 主要贡献 | 产出位置 |
|---|---|---|---|
| `scout-openspec` | OpenSpec 上游调研 | 核验默认分支 commit、版本、技能/命令、verify 真实性质、archive 合并、许可与截图纠偏 | `research/upstream/openspec.md` |
| `scout-speckit` | GitHub Spec Kit 上游调研 | 核验命令/集成/质量门真实实现、版本、模板与工作流、纠偏“四步流程” | `research/upstream/spec-kit.md` |
| `scout-superpowers` | Superpowers 上游调研 | 核验 skills/hooks/TDD 与评审纪律真实执行边界、版本、适配面 | `research/upstream/superpowers.md` |
| `scout-landscape` | GitHub SDD 生态扫描 | 补充扫描 BMAD、SpecAtlas、Specstride、Kiro、cc-sdd 等，提取差异化与过度声称风险 | `research/upstream/landscape.md` |
| `architect-a` | 方案 A 架构师 | 《规格契约流水线》：SpecHelix 主线骨架（单一状态机、delta、证据门、三轨）；参与迭代一/二/三头脑风暴 | `research/options/A-spec-contract-pipeline.md` 等 |
| `architect-b` | 方案 B 架构师 | 《变更图/基线与审计》方案；贡献 Brownfield 基线快照、rebase 重叠保护、findings 闭环等候选 | `research/options/B-change-graph.md` |
| `architect-c` | 方案 C 架构师 | 《验证内核》方案；贡献证据过期、RED/反证、结构化 findings、doctor 兼容体检等候选 | `research/options/C-verification-kernel.md` |
| `architect-d` | 方案 D 架构师 | 《协议/联邦》方案与工具中立视角 | `research/options/D-protocol-federation.md` |
| `architect-e` | 方案 E 架构师 | 《风险自适应》方案与三轨/护栏取舍 | `research/options/E-risk-adaptive.md` |
| `red-team` | 独立红队/评审 | 预注册 RUBRIC、五案独立评分与红队意见；首版/迭代一/迭代二/迭代三独立复评与攻击性复现（不写源码） | `research/evaluation/RUBRIC.md`、`SCORES.md`、`baseline-red-team-review.md`、`iteration*-red-team-review.md`、`ledgerlite-*-review.md` |

## 主控（lead）

- 汇总上游与生态研究，组织五案评分与 ADR 决策（A 条件性主线 + B/C/E/D 吸收项）。
- 实现全部生产代码（`src/spechelix/`）、测试（`tests/`）、示例 LedgerLite、构建/文档与发布证据；吸收每次 red-team 阻断与重要发现。
- 主持每轮头脑风暴与取舍、范围控制（明确延后 RED/GREEN、变异探针、自动迁移、UI、签名等）、最终交付与诚实边界说明。
- 协调 10 名队友与共享任务板/时间线；确保子代理不编辑生产源码（除主控外），红队只写评审报告。

## 人类与外部贡献

- 用户：原始需求、三张课程截图、三个上游镜像入口、授权强度与精简路线选择（“1”）；未直接编写代码或数据。
- 无其他外部人类贡献者、无上游代码复制。OpenSpec、GitHub Spec Kit、Superpowers 与生态项目仅作为公开事实/思想来源，归属见 `THIRD_PARTY_NOTICES.md` 与各上游报告。
- **AI 参与说明**：除用户输入外，本项目的研究、方案、实现、测试、文档与红队评审均由 AI 智能体在用户授权下完成；红队与实现由不同智能体角色承担，以减少自证偏差，但**不是独立人类审计或外部认证**。真实世界采用、对照与外部审计尚不存在；“世界级”是追求目标，不是已证明结论。
- 独立红队报告保留所有未通过结论（首版未通过、迭代一未通过、迭代二未通过及后续结果），不删除失败记录。
