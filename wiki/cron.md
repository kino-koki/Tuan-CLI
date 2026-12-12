# Cron 调度

> 本条目对应 `tuan_cli/cron/`（8 文件/1469 行）、`tuan_cli/cli/cmd_cron.py`。

## 是什么

Hermes 理念的**周期任务调度**：

- `cron/`（8 文件/1469 行）：调度器、任务存储、触发。
- `cli/cmd_cron.py`：`/cron` 命令。

## 为什么

让青小团能**定时执行**任务（每日报告、定时安全检查、周期提醒），而非仅交互式。

## 关键文件

| 文件 | 职责 |
|---|---|
| `cron/` | 调度器 |
| `cli/cmd_cron.py` | cron CLI |

## 卖点

- Cron 调度已实现（诊断 2026-11-15 核实）。
- 周期任务 + 持久化存储。
- `tuan cron panel [--json]`：只读统一后台面板 —— 守护进程状态、每个任务的
  排期/上次/下次执行/是否到期，以及后台 agent 作业的状态/PID/心跳可疑标注。
  数据层 `cron/panel.py` 可注入时钟、坏数据逐条隔离，绝不因单条损坏整体失败。
- 排期计算用「天/时/分跳表」：年度表达式 `last_fire` 从 ~430ms 降到 ~0.3ms
  （1345×），并新增对称的 `next_fire()` 供面板展示下次执行。

## 局限

- Cron 依赖宿主进程存活（无系统级 daemon 集成）。
- `panel` 只读：心跳超时的后台作业只标注 `stale`，真正回收仍由
  `BackgroundStore.reconcile_stale()` 负责。
