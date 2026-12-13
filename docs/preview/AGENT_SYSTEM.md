# 协作空间：Agent 系统完善落地说明

> 依据《优化.docx》后半段「两个团队 / 五个硬伤 / 方案 A–E / 排期」实现。
> 交付为 **opt-in 包** `tuan_cli/space/`，不改 `core/swarm.py`、
> `core/collaboration_protocol.py`、`core/orchestrator.py` 的既有裁决路径。

## 结论

文档总评说「如果只能做一件事，就做方案 A+E：把内存里的黑板换成 SQLite，
把假路由换成真路由」。这轮就是做这件事，并把 B/C/D 的关键能力接进同一空间，
让「指派 → 执行 → 验收」第一次成为可追溯的闭环。九个验收套件 **53/53**。

**三个「别急着做」都遵守了**：没做 IM 集成、没照搬百人同空间、
没先做漂亮 UI（UI 只是把已有真实状态显示出来，不是新造协作面板）。

## 五个硬伤逐条对应

| 硬伤 | 修复 | 验证 |
| --- | --- | --- |
| 成员是从消息里猜出来的 | `member` 表是真花名册；`coordinator` 显式注册为 `role=system`；不靠 `sender` 去重 | 静默成员仍可指派；发过言的 `someone` 不进花名册；不在册的指派被拒 |
| 协议层没有路由 | `recipient` 落协议字段，支持 agent id / `role:xxx` / `*`；未匹配进 `dead_letter` | 定向只到指定接收者；`value` 里伪造 `[→planner]` 不改变路由；ghost 进死信 |
| 状态易失 | SQLite WAL + `BEGIN IMMEDIATE` + `busy_timeout=30000`；黑板与协议读写同一张 `kb` 表 | 重启后黑板/花名册/消息全恢复；CLI 与 Web 两连接并发写 60 条零丢失 |
| 冲突只会选边 | `_merge3_lines` 三方行合并；失败才升级 `arbitration` 队列，两版原样保留；人可给合并稿 | 不同行改动合并后双方修改都在；同区冲突带 `<<<<<<<` 标记进队列；裁决后历史版本不删 |
| 协作质量没度量 | `audit` append-only + 每 Agent `budget_usage` + `trace_id` 贯穿 + `doctor()/board()` 计数 | 一条 trace 串起 request/status/feedback 与审计事件；每 Agent 独立预算视图 |

**有损审计也修了**：`message` 全量保留，写 12000 条零截断（原实现超 1 万截到 5 千）。

## 方案覆盖

| 方案 | 落地 | 状态 |
| --- | --- | --- |
| A 协作空间 | 六张主表 + kb/message/conflict/arbitration/grant/subscription/trigger/trigger_fire/annotation/patch/audit/budget_usage；WAL 跨进程锁；任务全链路 | ✅ 阶段 1 最小版完成 |
| E 协议修真 | 真路由 + 死信 + 全量消息 + `agent_id`/`policy_version`/`trace_id` + 三方合并与人工仲裁队列 | ✅ 阶段 1 完成 |
| B 数字员工工牌 | `AgentCard(identity/role/capabilities/data_scope/budget/approval_policy)`；grant 扩成 成员→agent→provider+工具+数据域；8 条规则号；`human` 可 `@`/可打断 | ✅ 核心完成（`agent.yaml` 极简解析，未接完整组织治理） |
| C 事件驱动自动任务 | trigger registry 五类事件；`when/then/with/limits` DSL；幂等键；触发先产「计划+待确认项」，高风险走人工 gate；后果判定复用 `effects.parse` / ECS | ✅ 核心完成（执行动作由编排层消费，未做云端 headless） |
| D 人机共创 | region 注解 → 多条意见一次提交 → patch → 三方合并 → 预览 diff → 人确认落地 → 一键回滚；artifact 版本 + SHA-256 | ✅ Markdown/代码完成；**Office 区域定位如实报未实现** |

## 与既有资产的关系

| 既有模块 | 关系 |
| --- | --- |
| `core/orchestrator.py` | DAG 校验/断点恢复/失败子树回滚**语义保留**，本包未重写调度层；任务表与 trace 为其提供可持久化的状态面 |
| `core/team_security.py` / `team_group.py` | 授权思想复用（TTL、作用域、审计）；grant 扩维度。文档建议把 TeamGroup 更名 `Vault/KeyRing`、把 `team` 让给协作空间 —— **未执行，语义冲突仍在** |
| `ext_merge3` / `ext_diff` / `ext_patch` | 合并器可替换：当前是等价的最小行合并实现，生产接线换工具即可，队列语义不变 |
| `tuan_cli/ecs` | 任务执行可选接 ECS 后果判定；`doctor()` 如实报告 `ecs_linked` |
| 三条最值钱资产 | **API 契约快照 / README 数字机器生成+CI 校验 / 十语种 key 零漂移门禁** 全部未触碰，`doctor()` 里明确列出 |

## 工作台接线

新增 dock「空间」面板与两个同源端点（沿用 `tuan_api` HttpOnly cookie）：

| 端点 | 返回 |
| --- | --- |
| `GET /api/space/doctor` | 六平面说明、存储体检、计数、ECS 联动、诚实边界、未改动资产 |
| `GET /api/space/board` | 花名册、工牌、任务、冲突/仲裁、死信、触发记录、消息数 |

视图菜单「团队」在 LIVE 下直接切到空间面板（离线仍是不绑定 Agent 的占位，不伪造数据）。
验证响应由同协议服务**直接调用真实 `tuan_cli.space` 模块**生成。

## 九组验收（53/53）

```
persistence_A      6/6  重启恢复 / CLI-Web 并发写 / WAL
true_routing_E     6/6  定向 / role: / 广播 / 伪造前缀 / 死信
full_history_E     3/3  12000 条零截断
real_conflict_E    6/6  三方合并 / 仲裁 / 两版保留 / 裁决
real_roster_A      4/4  静默成员 / 不靠消息去重
agent_identity_B   8/8  规则号授权 / 独立预算 / human @ 与打断
event_triggers_C   7/7  幂等 / 规则版本 / 触发≠决定 / 复用效应层
human_cocreate_D   7/7  3 条意见 / 未选部分零改动 / 一键回滚 / Office 如实未实现
full_trace_A       6/6  指派→执行→验收 一条 trace_id
```

运行：`python -m tuan_cli.space.selftest`（无特权、纯标准库、可离线复现）。
ECS 自检仍为 `python -m tuan_cli.ecs.selftest`，20/20。

## 排期对照与剩余边界

文档建议阶段 1 = E+A 最小版、阶段 2 = B、阶段 3 = D、阶段 4 = C+开放路线。
本轮把阶段 1 做实，B/C/D 的核心能力提前接进同一空间以便闭环可测；
**这不等于四个阶段全部完工**，缺口如实列出：

- Orchestrator 的 DAG/恢复仍是原 JSON 语义，未迁到 SQLite、未做跨进程锁统一；
- `agent.yaml` 只做极简解析，没有 MyContext 式的组织上下文与岗位治理；
- 触发器只产出计划与 gate，headless 云端执行、Temporal 式重放未做；
- Office(docx/xlsx/pptx) 区域定位未做（`cell`/`slide` 明确返回 unsupported）；
- TeamGroup 与 Space 语义未合并，两个「团队」仍并存；
- 没有 IM 集成、没有百人同空间、没有先把 UI 做漂亮；
- 安全 backlog 的 P0 三件事（默认出网姿态、三平台基准、/undo 口径）属于上一轮
  ECS 安全系统的相邻范围，本轮未改仓库默认值 —— 不改默认姿态就不宣称「已修默认」。

一句话：**通信可信、状态可持久、冲突可仲裁、任务可追溯** 这四件事现在有了地基；
离「能用的产品」还差组织层、调度层统一和 Office 共创，别急着加新入口。
