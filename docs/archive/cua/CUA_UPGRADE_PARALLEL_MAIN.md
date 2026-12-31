# CUA 升级层 v36–v38：并行主链路真接线
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

## 修的缺口
`ParallelScheduler` 有实现、有演练、有测试，但 `agent.handle()` 仍走同步
`_run_stream`——和历次修掉的"假接线"同类。本轮通过 `runtime.parallel` 鸭子
钩子接入（runtime 层 3 不 import assembly 层 5，保持 0 反向依赖）：

```
agent.handle → Runtime.handle ③流式规划
  → build_prompt + hybrid.augment_prompt + prompt_hooks（跨帧时间线）
  → planner.stream + hybrid.wrap_stream
  → runtime.parallel.run(chunks) 四线程：capture / plan / review / action
  → 统一 trace 回填 RuntimeReport
  → HandleResult.commands / 动作账本 / run_complete 审计（与同步同源）
```

默认 `runtime.parallel is None` → 旧链路逐字不变；`enable()` 或
`config.parallel_mode` 开启，可随时 `disable()` 切回。

## 真修的并发缺陷
四线程并发 `trace.append` 会让 `done` 排到第一条（review 线程比 action 线程
快），直接破坏 `HandleResult.commands` 顺序与动作账本交叉校验。现给规划命令
编号，输出按序号还原；并统一口径：

| 命令 | 同步 `_step` | 并行 |
|---|---|---|
| click 等 | gate → executor → trace | 同 |
| deny | trace（decision=deny） | 同 |
| done | trace `{"cmd":"done"}` | 同 |
| observe | 内部重观察，**不进 trace** | 同（记 special.observes） |
| stop | 急停，不进 trace | 同 |
| cancelled | 只计 cancelled | 同 |

`rep.commands` 按解析出的命令行数计（含内部命令），与同步一致。

## 演练证据（`parallel_runtime_drill`，直接跑 agent.handle）
| 项 | 实测 |
|---|---|
| 首动作 / 规划流结束 | 51.48ms / 306.27ms |
| 生成期间采集推进 | 28 帧 |
| 同步 vs 并行命令列表 | 逐项同序等价（4 条） |
| 动作账本交叉校验 | 0 违规 |
| 效果钩子 | 并行执行流 3 次 |
| 审计 | `run_complete` + `parallel_main_path` |
| 插话 | epoch 0→1、作废在途 2 条、无自动 replan、未误设 stopped |
| 开关 | enable/disable 后回到同步且命令等价 |

## 边界
并行流中插话**不自动 replan**（需新 `handle`），与同步 `MAX_REPLAN_DEPTH`
语义不同，README/审计/报告均标注。dry-run 下执行器按设计 skipped，报告说
"派发到真实执行器"，不冒充物理事件注入。

## 验收
契约 `cua-api-1.14`（43 工具 / 36 方法 / 41 开关 / 56 能力键）；结构 8 层
0 反向依赖 / 0 环 / 0 孤立；22 步 CI 全通。模型侧三项仍 false，对标
`comparable=False`，真机为无 auth Xvfb，workflow 改动仍受 token scope 限制。
