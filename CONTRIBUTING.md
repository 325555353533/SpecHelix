# Contributing to SpecHelix

感谢你帮助把 SpecHelix 做得更可靠、更诚实。

## 开发环境

要求 Python ≥ 3.11。运行时零第三方依赖；开发期依赖仅用于测试、覆盖率、lint 与打包。

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
.\.venv\Scripts\python -m pytest --cov=spechelix --cov-report=term-missing -q
.\.venv\Scripts\ruff.exe check src tests
.\.venv\Scripts\python -m build
```

Linux/macOS 用 `.venv/bin/python` 与 `.venv/bin/ruff`。

## 工程红线

1. **核心运行时零第三方依赖**：`src/spechelix` 只 import Python 标准库。
2. **单一写入口**：会改状态的逻辑只放在 `service.py` 的 `SpecHelix` 门面；`evaluation.py` 保持纯读；解析/合并算法在 `specs.py` 并配往返测试。
3. **错误先于成功**：所有失败路径使用 `HelixError` 及退出码 1/2；不用 `assert` 做运行时校验；不吞异常。
4. **证据与身份边界不能被宣传掩盖**：改门禁/证据/评审语义时，同步更新 `docs/limitations.md`、`SKILL.md` 与测试。
5. **测试写行为，不写实现细节**：公共接缝是 `SpecHelix` 方法与 `spechelix` CLI；不要只测私有函数。
6. **默认无网络/遥测/自动升级**：不要添加隐式联网或自升级行为。

## 变更流程（自食其果 / dogfooding）

非平凡改动请优先按 SpecHelix 自己的流程走：

```bash
spechelix new my-change --title "Outcome" --track standard --capability core
# 填写 proposal / design / delta / tasks / gates
spechelix prove my-change --all
spechelix task my-change T001
spechelix review my-change --reviewer "<别的名字>" --mode independent --verdict pass --notes "…"
spechelix check my-change
spechelix archive my-change
```

如果框架当前无法承载这次改动（例如改的就是证据语义），请在 PR 描述和迭代记录里明确写出为什么绕过以及补了什么负例。

## 测试面

- `tests/test_specs.py`：规范/AC/delta 语法、解析、合并、冲突。
- `tests/test_artifacts.py`：章节抽取、任务、门禁校验、模板、指纹与源码枚举。
- `tests/test_service.py`：初始化、模板、三轨道阶段、trace、评审与生命周期。
- `tests/test_proof_and_archive.py`：失败证据、stale、运行中变更、超时、自审、并发基线/rebase、回滚、doctor。
- `tests/test_cli.py`（子进程）与 `tests/test_cli_inprocess.py`（覆盖）：退出码、JSON 契约、人类输出与根目录发现。

新增行为至少有一个正向测试和一个反向测试；修复 bug 先加能复现失败的回归测试。

## 提交与 PR

- 小步提交，信息说明“为什么/行为变化”；不提交 `.venv/`、`dist/`、缓存或研究用上游浅克隆（见 `.gitignore`）。
- PR 描述包含：变更意图、关键取舍/被否方案、验证命令与结果、残余风险。
- 不删除或弱化他人的失败测试来变绿；若测试本身有误，说明原因并在提交中同时展示旧失败/新行为。
- 不在 PR 中宣称“世界级/行业第一/彻底解决”；请给出可复跑指标与范围。

## 报告安全问题

见 [`SECURITY.md`](SECURITY.md)。不要在公开 issue 中粘贴利用细节或真实凭据。

## 许可

提交贡献即表示你同意以 [SpecHelix No-Claude Non-Commercial License 1.0](LICENSE) 发布你的贡献；不要引入与该许可不兼容或来源不明的第三方文本/代码。引用上游机制时在 `docs/compatibility.md` 与 `THIRD_PARTY_NOTICES.md` 更新归属。
