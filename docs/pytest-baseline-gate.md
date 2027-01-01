# pytest 单调基线门禁

> 由本分支引入，配套脚本 `scripts/pytest_baseline_gate.py`、基线
> `bench/pytest-baseline.json`。CI 步骤仍叫 `Test suite`，只是把裸
> `python -m pytest tests/` 换成 `python scripts/pytest_baseline_gate.py --check`。

## 为什么不是 skip / 静音步骤

此前 CI 在 `Type check` 步骤即判红，`Test suite` 从未真正跑完。前置门禁
清掉后，全量套件首次落地，暴露出约 120 个测试文件、四百余项
「测试期望 vs 当前实现」漂移：web UI 审计加固的冻结哈希、OS boundary、
执行加固口径等，多数是其它分支在制品尚未合入 `main` 留下的既有债，
不是任何一次 CI 修复引入的回归。

把这些文件逐个 skip、或把步骤改成 `|| true`，等于把既有债变成不可见；
放宽断言同理。项目已有的 `mypy_gate.py` 给出过更好的答案：**棘轮**
(ratchet) —— 真跑、如实记录、锁死上限、只允许变少。

## 判据（不放宽）

1. 真跑 `pytest tests/`，按 `(python 版本, 文件)` 聚合 `FAILED` / `ERROR`；
2. 与显式入库的基线比对，**任何新增或增加的失败判红**；
3. 减少只打印 `--update` 提示，不自动降基线；
4. 异常退出（`rc` 不在 0/1）、输出无短摘要、当前版本无基线 → fail-closed 判红；
   判红时额外打 `::error::PYTEST_RATCHET` annotation，列出每个新增/增加失败的
   文件与增量、`structural` 与 `rc`，不必依赖可能被策略拦截的 job 日志；
5. 错误行单独计数，因此短摘要的 `failed` 数不与 `FAILED/ERROR` 行数做硬相等，
   只用于证明 pytest 真的跑完了全程。

`--json` 输出结构化结果；`--update` 在人工确认后重算并写回基线，日志带
`baseline=旧->新 converged=收敛项数` 使每次推进数字可审计，保留其它 python
版本的基线，**且只允许收敛** —— 新增或增加的失败、以及 pytest 未跑完的结构异常一律拒绝写入，
`--update` 不是棘轮的旁路；收敛项同时以 `PYTEST_CONVERGED` notice 逐项列出
`旧值->新值`，使推进过程在 CI 日志里可审计；
无基线时进入 bootstrap 模式，分 8 条 notice 输出完整分布，供从 CI 注解采集。

## 当前基线真值

采集自本分支 bootstrap 运行（每个矩阵作业一次完整 `pytest tests/`）：

| Python | 失败文件数 | 历史失败数 |
|---|---|---|
| 3.11 | 120 | 461 |
| 3.12 | 115 | 455 |
| 3.13 | 114 | 454 |

## 绿的确切含义

**CI 绿 = 历史债被诚实记录并锁死、不再增长，不等于债消失。**

- 每笔减少都要人工 `--update` 显式推进，收敛过程在基线 diff 里可见；
- 其它分支实现合入 `main` 后，`tests/conftest.py` 对缺失
  `tuan_cli.core.command_risk` 的条件隔离会自动失效、恢复收集；
  若新实现与冻结期望有差异，棘轮会如实判红而不是静默放过；
- 三层自检共 23 项：`tests/test_pytest_baseline_gate.py` 钉住解析、比对、
  分批、基线结构与 annotation；`tests/test_pytest_baseline_gate_main.py`
  端到端跑 `main()` 各分支（含「拒绝时基线逐字节不变」「推进时保留其它
  版本」），防止纯函数全对但主流程没接上；`tests/test_ci_ratchet_governance.py`
  钉住棘轮与 CI 终态治理的接线和摘除负例。

## 三份 CI 真值

`.github/workflows/ci.yml`、`scripts/fixes/ci-final.yml`、归档
`scripts/fixes/ci-gates-final.patch` 逐字一致；`scripts/ci_posture_gate.py`
的 `REQUIRED_GATES` 已登记本脚本，`REQUIRED_STEPS` 已登记 `Test suite`，
防止棘轮被从 workflow 悄悄摘掉。
