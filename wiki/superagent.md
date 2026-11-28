# SuperAgent 超级 Agent 架构

> 本条目对应 `tuan_cli/superagent/`（8 文件/约 1200 行）+ `tuan_cli/agents/`（14 文件/759 行）。

## 是什么

青小团的**超级 Agent 系统**，对标 DeepSeek《Super-agent 设计探索：迈向更自主的 Agent 系统》(2026-10-31) 的**四项基础特征与五大组成模块**：

### 四项基础特征

1. **连续（Continuous）**：同一 Agent 可在 IM / GitHub / 本地文件等不同渠道连续交互
   - 实现：`EventSource` 抽象基类 + `TriggerSource` 枚举（IM/GITHUB/CI/MAIL/FILE/SCHEDULE/LOCAL）

2. **高效（Efficient）**：并行处理多个复杂任务
   - 实现：`Router` 分派 + `WorkerPool` 隔离并发（默认 max_workers=5）

3. **主动（Proactive）**：持续观察环境事件，自行推进值得处理的事项
   - 实现：两级过滤（程序规则 `ProgramRule` → 模型研判 `Router.assess()`）+ 投机执行（`_speculative` 队列）

4. **持久（Persistent）**：始终在线，长期运行中能从异常状态恢复
   - 实现：`StateStore` 状态落盘（JSON/SQLite）+ `Watchdog` 独立巡检 + 重启恢复 `_recover_pending()`

### 五大组成模块

1. **双层架构**：Router 层（承接交互/维护全局上下文/分派）+ Worker 层（隔离并发执行）
   - 代码：`superagent/router.py`（Router）+ `superagent/worker.py`（Worker/WorkerPool）

2. **事件驱动**：Trigger → 程序规则过滤 → 模型研判 → 分派；已关联事件经 Subscription 直达 Worker
   - 代码：`superagent/events.py`（EventBus/ProgramRule）+ `superagent/models.py`（Trigger/Thread/Ticket/Subscription）

3. **面向人的交互**：异步 ReAct Loop（start/stop），投机执行，结构化提问，面板优先展示
   - 代码：`superagent/panel.py`（Panel/PanelItem）+ `engine.py:198-250`（投机执行回调）

4. **计算与状态及环境分离**：状态落盘，执行环境可指向本地 daemon（BYOM）
   - 代码：`superagent/store.py`（StateStore）+ `engine.py:90-104`（跨任务上下文恢复）

5. **Watchdog**：独立巡检会话，监控进展与方向，异常时介入修复
   - 代码：`superagent/watchdog.py`（Watchdog）

## 为什么

单 Agent 只能连一个模型、处理一个任务，无法应对多渠道连续交互与并行复杂任务。SuperAgent 让青小团**作为一个超级 Agent 派发到多个后端**，按会话模式与引擎健康动态选择最优执行路径。

## 关键文件

| 文件 | 职责 |
|------|------|
| `superagent/engine.py` | SuperAgent 引擎主入口（组装 Router/Worker/Watchdog/StateStore） |
| `superagent/router.py` | Router 层（研判事件、建立 Thread/Ticket、分派给 Worker） |
| `superagent/worker.py` | Worker 层（隔离并发执行、协作式终止、异步 ReAct） |
| `superagent/events.py` | EventBus + ProgramRule（程序层过滤） |
| `superagent/watchdog.py` | Watchdog（独立巡检、异常介入） |
| `superagent/store.py` | StateStore（状态持久化） |
| `superagent/panel.py` | Panel（人机交互面板） |
| `superagent/models.py` | 领域对象（Trigger/Thread/Ticket/Subscription/WorkMode） |
| `agents/router.py` | 五适配器路由（DeepSeek/Kimi/Claude/Codex/Hermes） |
| `agents/adapters/*.py` | 各引擎适配器 |
| `agents/factory.py` | Agent 工厂 |

## 卖点

- **四特征五模块全部实现**：连续/高效/主动/持久 + 双层架构/事件驱动/面向人的交互/计算状态分离/Watchdog
- **投机执行**：在尚未确定结果是否被采用时，提前在后台尝试（复现问题/找修复方案），有价值的结果再交付
- **两级过滤**：程序层（`ProgramRule`）排除无关消息 + 模型层（`Router.assess()`）结合规则与上下文研判
- **异步 ReAct**：Worker 后台跑，前台继续收消息，需要人时挂起（`request_input`），回复后恢复
- **跨任务上下文**：`observe_text()` 记录用户对话为上下文，让外部事件（PR/CI/群聊）在研判时有背景可依

## 局限

- **Watchdog 巡检逻辑较简单**：仅监控 Worker 进度与超时，未实现复杂的方向纠正（如"偏离目标时介入"）
- **投机执行价值判定较粗**：`_looks_like_error()` 只检查异常关键词（Traceback/Error/Exception），未实现更细粒度的价值评估
- **状态持久化仅单机**：StateStore 使用 JSON/SQLite，无分布式锁（单机语义）
- **事件源抽象较薄**：`EventSource` 只是基类，未提供 IM/GitHub/文件监视的完整实现

## 时间线对比

### Tuan-CLI 多 Agent 协作理念时间线

| 时间 | 版本/提交 | 事件 |
|------|-----------|------|
| **2026-10-24 22:10** | `aef928d9` | **`agents/` Agent-of-Agents 派发层首次 promote 为头条特性**（早于 DSH 论文 7 天） |
| 2026-10-31 | DSH 论文发布 | DeepSeek《Super-agent 设计探索》发布 |
| 2026-10-31 10:43 | `ce2fc4fd` | `agents/` 再次 promote（同一天） |
| **2026-11-07 18:18** | `a6bc8f2c` | **`superagent/` 模块首次出现**（对标 DSH 论文，晚于论文 7 天） |
| 2026-11-13 | v0.4.0 | 确立公共 API 冻结基线 |
| 2026-11-15 | v0.4.3 | 四维理念补齐（A 反思进化 / B 持久化编排 / C 人机协同 / D UX 双栈） |

### 结论

- **`agents/`（Agent-of-Agents 多后端路由）早于 DSH 论文 7 天**（2026-10-24 vs 2026-10-31）
- **`superagent/`（对齐 DSH 四特征五模块）晚于 DSH 论文 7 天**（2026-11-07 vs 2026-10-31）
- 两个模块的理念有交集（都是多 Agent 协作），但侧重点不同：
  - `agents/`：多后端路由派发（更偏工程实践，五适配器路由 + mode/health 路由）
  - `superagent/`：连续/高效/主动/持久（更偏架构哲学，双层架构 + 事件驱动 + Watchdog）

**结论**：青小团的**多 Agent 协作实践早于 DSH 论文**（2026-10-24 的 `agents/`），但**专门对标 DSH 的 `superagent/` 模块是在论文发布后落地**（2026-11-07）。

## 与 Agent-of-Agents / Orchestrator 的关系

```
┌─────────────────────────────────────────────────────────────┐
│                    SuperAgent (架构哲学层)                     │
│  连续/高效/主动/持久 + 双层架构/事件驱动/面向人的交互/Watchdog   │
└─────────────────────────────────────────────────────────────┘
                            ↓
┌─────────────────────────────────────────────────────────────┐
│              Agent-of-Agents (多后端路由派发层)                 │
│  五适配器路由 (DeepSeek/Kimi/Claude/Codex/Hermes) + mode/health │
└─────────────────────────────────────────────────────────────┘
                            ↓
┌─────────────────────────────────────────────────────────────┐
│              Orchestrator (持久化编排与故障恢复层)               │
│  GroupState 持久化 + DAG 断点恢复 + 失败重试/回滚 + 事务账本      │
└─────────────────────────────────────────────────────────────┘
```

- **SuperAgent**（`superagent/`）：架构哲学层，定义四特征五模块，是理想模型
- **Agent-of-Agents**（`agents/`）：多后端路由派发层，是工程实践，把任务派发到多个后端引擎
- **Orchestrator**（`core/orchestrator.py`）：持久化编排层，是生产可用保障，处理断点恢复与故障回滚

三者互补，共同构成青小团的超级 Agent 系统。
