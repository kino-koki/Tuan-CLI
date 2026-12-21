# 青小团 (tuan) 架构文档

> 目标：让新贡献者 10 分钟看懂「内核怎么转、安全怎么拦、Loop 怎么切、模型怎么路由」，
> 降低上手与贡献门槛。配套命令：`tuan others`（能力目录）、`tuan safe`（安全总入口）、
> `tuan models`（模型与本地 LLM）。

青小团是一个**插件化宿主 + 分层安全栈**架构的 Agent CLI。核心容器 `core/kernel.py`（Kernel）
本身不携带任何 Agent 能力, 只负责「插件注册 / 服务发现 / 生命周期事件」；所有能力（工具、
模型适配器、记忆、技能、安全、路由、Loop）都以**插件**形式挂载。

（术语说明: 早期文档把 Kernel 称作「微内核 / microkernel」, 这并不准确 —— 经典微内核
（microkernel）指把操作系统服务移到用户态、内核只保留最小机制（地址空间 / IPC / 调度）。
本项目的 Kernel 更接近「**插件容器 / plugin container**」或「插件式宿主」: 它保留服务注册表
（ServiceContainer）与事件总线（MiddlewareEventBus）这两个"较厚"的设施, 并非最小化内核。
故本架构文档统一改称「**插件容器**」; 整体产品架构是「插件化宿主 + 分层安全栈」, 不泛称微内核。）

公式：**模型负责思考，Harness（青小团）负责让思考可控地运行。**

---

## 1. 五大子系统一览

| 子系统 | 职责 | 核心模块 | 关键类 / 函数 |
| --- | --- | --- | --- |
| **Kernel** | 插件容器：插件生命周期、服务注册表、事件总线 | `core/kernel.py` | `Kernel` · `Plugin` · `@plugin` · `ServiceContainer` · `MiddlewareEventBus` |
| **Plugin** | 能力即插件：工具 / 模型 / 记忆 / 安全 / Loop 都注册为服务 | `core/loop_plugin.py` 及各 `@plugin` 类 | `LoopPlugin` · `provide()` / `require()` |
| **Loop** | Agent 主循环策略：ReAct / 规划-执行 / 开发循环，可热切换 | `core/loop_provider.py` · `core/loop_plugin.py` | `LoopRegistry` · `ReActLoop` · `PlannerExecuteLoop` · `DevLoopProvider` · `set_current()` |
| **Security** | 红线拦截、白名单放行、审计落盘、本地黑名单减负、效应层判定、子代理安全继承、学习机收紧 | `ext/safety_engine.py` · `core/whitelist.py` · `core/security_bus.py` · `core/blacklist_override.py` · `ext/security_gate.py` · `effects/` · `guard/` · `core/security_learner.py` · `sandbox/` | `is_redline()` · `is_hard_redline()` · `score()` · `WhitelistManager` · `SecurityEventBus` · `emit_command_blocked()` · `effects.analyze()` · `guard.broker` · `SecurityLearner` |
| **Router** | 按任务难度自动升级/降级模型，省成本不降质，fail-safe | `models/router.py` · `core/auto_route.py` · `models/provider_catalog.py` | `ModelRouter.decide()` · `AutoRouter` · `RouteSession` · `decide_override()` |

---

## 2. 五大子系统交互图

```
                         ┌──────────────────────────────────────────┐
                         │           Kernel (插件容器)                 │
                         │  ServiceContainer  ·  MiddlewareEventBus   │
                         │  provide("loop_provider") / require(...)    │
                         └───────────────┬───────────────┬────────────┘
                                         │ 激活插件       │ 激活插件
                       ┌─────────────────┘               └─────────────────┐
                       ▼                                                   ▼
              ┌─────────────────┐                                ┌────────────────────┐
              │  Loop Plugin    │  注册 LoopRegistry             │  其它插件 (工具/模型/ │
              │  (loop_plugin)  │  ── ReAct / Planner / Dev      │   记忆/技能/MCP...)   │
              └────────┬────────┘                                └─────────┬──────────┘
                       │ set_current(name)                                │ 取模型适配器
                       ▼                                                  ▼
              ┌─────────────────┐  每个工具调用前               ┌────────────────────┐
              │  LoopRegistry   │ ───────────────────────────▶ │   Security 子系统    │
              │  get_current()  │   工具护栏 _pre_exec_guard     │  is_redline? / 白名单?│
              └────────┬────────┘                               └─────────┬──────────┘
                       │ 执行工具                                       │ 拦截→emit / 放行
                       ▼                                                  ▼
              ┌─────────────────┐                      ┌──────────────────────────┐
              │   Agent.run()   │ ── 难度/失败观察 ──▶  │  SecurityEventBus          │
              │  (think→tool)   │                      │  emit_command_blocked()    │
              └────────┬────────┘                      │  → security-audit.jsonl    │
                       │ 自动路由                                       └──────────────────────────┘
                       ▼
              ┌─────────────────┐
              │  Router 子系统   │  ModelRouter.decide() / AutoRouter.decide_override()
              │  升级 / 降级模型  │  失败保险: 无凭证绝不切换
              └─────────────────┘
```

调用链一句话：**Kernel 装载插件 → Loop 决定怎么思考 → Security 在每次工具执行前把关 →
Router 按难度/卡住情况升降级模型 → 所有安全事件落盘审计。**

---

## 3. 请求生命周期（一次 `tuan run "任务"` 的完整旅程）

```
[1] 启动 (fast_start / main)
    └─ load_dotenv() 把 ~/.tuan/.env 的密钥载入环境
    └─ build_parser() 解析子命令 (run / dev / agent / safe / models / others ...)

[2] Kernel 启动并激活插件
    └─ Kernel 扫描 @plugin 类, 按 requires 拓扑排序后逐个 activate()
    └─ config 插件先激活 (提供 "config" 服务)
    └─ LoopPlugin.activate(): 建 LoopRegistry, register(ReAct/Planner/Dev)
       按 config.loop.provider 设默认 → provide("loop_registry") / provide("loop_provider")
    └─ 模型 / 工具 / 记忆 / 技能 / 安全 插件各自 provide() 出服务

[3] 构造 Agent
    └─ Agent 从 kernel.require("loop_provider") 拿到当前 Loop
    └─ Agent 持有 model 适配器、工具集、router、auto_route 状态

[4] Loop 驱动主循环 (think → tool → observe → think ...)
    └─ 每轮: 模型产出下一步 (可能是工具调用)

[5] Security 把关 (核心！每次工具执行前)
    └─ tools/shell.py _pre_exec_guard 调用安全引擎:
       · is_hard_redline(cmd) ? → 永不自动执行 (rm -rf / / dd / force push / shutdown ...)
       · is_redline(cmd)       ? → 关键级, 多阶段确认 (含 SQL 破坏性操作)
       · WhitelistManager 命中 ? → 直接放行 (用户在本地自主添加)
       · 通过 → 执行; 拦截 → SecurityEventBus.emit_command_blocked(cmd, reason)
    └─ MCP 调用经 security_gate.decide_mcp_tool(); 文件写入经 decide_file_write()
    └─ 审计事件异步落盘 ~/.tuan/security-audit.jsonl

[6] Router 升降级模型 (与 Loop 并行, 每轮决策)
    └─ AutoRouter.observe_turn() 统计「连续失败轮数」
    └─ AutoRouter.decide_override(session) → 难度覆盖值 (0/2/10)
    └─ agent._maybe_route_model 调用 ModelRouter.decide(task, difficulty, available_providers)
       · 简单/卡住救场结束 → 降级到便宜模型 (省钱)
       · 难/卡住 → 升级到强模型 (保质量)
       · 失败保险: 候选模型无配置密钥 → 保持当前, 绝不切到无凭证端点

[7] 收尾
    └─ Loop 返回最终答案; undo/impact 账本记录改动
    └─ session 落盘; 安全审计保留可追溯
```

---

## 4. 各子系统详解

### 4.1 Kernel（插件容器）
- 文件：`core/kernel.py`
- 三件事：**插件注册/激活/依赖解析**、**服务注册表**（插件间经服务名发现，不直接 import）、
  **生命周期事件**（append-only 事件总线 + 中间件管线）。
- 关键 API：
  - `@plugin("svc.name", provides=[...], requires=[...])` 一行声明插件元数据。
  - `kernel.provide("name", impl)` / `kernel.require("name")` 服务注册与发现。
  - `kernel.emit("event", payload)` / `MiddlewareEventBus` 支持中间件拦截与改事件。
  - `ServiceContainer`：懒工厂 (`provide_factory`)、生命周期钩子、类型安全 `typed()`。
- 设计要点：**内核零业务**。任何能力想加，都做成插件，不要往内核塞逻辑。

### 4.2 Plugin（能力即插件）
- 模式：子类 `Plugin` + 实现 `activate(kernel)`（在此 `provide` 服务）。
- 示例 `LoopPlugin`（`core/loop_plugin.py`）：声明 `provides=["loop_registry","loop_provider"]`、
  `requires=["config"]`；`activate` 里建 `LoopRegistry` 并注册三种内置 Loop。
- 运行时切换：`LoopPlugin.switch_loop(kernel, name)` → `registry.set_current(name)` +
  更新 `loop_provider` 快捷引用 + `kernel.emit("loop.switched", ...)`（供 `/loop` 命令）。
- 贡献新能力：写一个 `@plugin(...)` 类，`activate` 里 `provide` 你的服务即可，无需改内核。

### 4.3 Loop（主循环策略）
- 文件：`core/loop_provider.py` · 注册：`core/loop_plugin.py`
- `LoopRegistry`：`register(loop)` / `set_current(name)` / `get_current()` / `current_name` /
  `list_available()`。
- 三种内置实现：
  - `ReActLoop`（默认）：标准 think→tool→observe。
  - `PlannerExecuteLoop`：强模型规划、便宜模型执行。
  - `DevLoopProvider`：包装 DevLoop，自主迭代开发。
- 切换语义：`set_current("planner")` 立即换「脑子」，不影响已加载的服务；Agent 每轮读
  `kernel.require("loop_provider")` 拿当前 Loop。
- **硬红线语义**：Loop 切换是策略切换，不改变 Security 的拦截口径（见 4.4）。
- **弃用兼容层（`core/loop_registry.py`）**：⚠ 已弃用，仅供向后兼容。事件管线已合并到
  `arch/execution.py`（`SemanticBus` + `ToolPipeline`，支持 EMIT/OBSERVE/DECIDE/REFLECT/TERMINATE
  五种语义 + 中间件链 + handler 异常隔离）。新代码请使用 `arch/execution` 或
  `core/loop_provider.py` 的 `LoopProvider` / `ReActLoop` / `PlannerExecuteLoop`，不要新引入
  对 `core/loop_registry` 的依赖。

### 4.4 Security（安全子系统）
- 文件：
  - **安全引擎（2026-10-06 按职责拆为四个模块）**：
    - `ext/safety_engine.py` — **兼容转发层**：原模块路径保持不变，仅 re-export 各符号
      与 IPC 入口（`SafetyEngine().run()`）。外部按旧路径导入不受影响。
    - `ext/safety_normalize.py`（~700 行）— **归一化 / 混淆还原**：`_normalize`、
      间接调用展开（`_unwrap_indirection`）、ANSI-C/Base64/Unicode 还原、tokenize、段切分。
    - `ext/safety_redline.py`（~1439 行）— **红线模式库与判定**：`is_redline` /
      `is_hard_redline` / `is_benign_dev_command` 及 `_CRITICAL/_HIGH/_MEDIUM_PATTERNS`。
    - `ext/safety_score.py`（~201 行）— **`SafetyEngine` IPC 门面**：`score` / `analyze`
      方法；`SafetyEngine.score(params)` 是静态评分入口（旧文档中的模块级 `score()` 已收敛至此）。
  - `core/whitelist.py` — `WhitelistManager`：用户本地自主添加的放行名单。
  - `core/security_bus.py` — `SecurityEventBus`：事件总线 + JSONL 持久化
    （默认落盘 `~/.tuan/security-audit.jsonl`）。
  - `ext/security_gate.py` — 统一闸门：`decide_shell` / `decide_mcp_tool` / `decide_file_write`。
  - `core/blacklist_override.py` — **用户本地黑名单减负**（见下）。
  - `tools/shell.py` — `_pre_exec_guard`：每次 shell 工具执行前的实际拦截点。
- 两层判定：
  1. **硬红线**（`is_hard_redline`）：OS/文件系统级毁灭操作（rm -rf /、dd、mkfs、force push、
     shutdown 等 token 化检测）。即使在 YOLO 模式也**永不自动执行**。
  2. **综合红线**（`is_redline`）：在硬红线基础上叠加 `_CRITICAL_PATTERNS` 正则库（含 SQL
     破坏性操作 DROP/DELETE/TRUNCATE，归为「可确认关键级」，经多阶段确认放行）。
- **审计落盘**：拦截/放行事件经 `emit_command_blocked` / `emit_command_allowed` 写入
  `security-audit.jsonl`，可用 `tuan safe status` 查看路径与统计。
- **用户本地黑名单减负（`blacklist_override`）**：某些内置模式在用户环境属误杀或可信。
  用户在 `~/.tuan/blacklist-override.json` 声明要抑制的模式 label 关键字，
  `is_redline` / `is_hard_redline` / `SafetyEngine.score` 即跳过这些模式。
  - 安全边界：**只抑制正则模式库条目**；不可逆/OS 级的 token 化硬红线（rm -rf / force push /
    shutdown …）走独立判定，**永不**受减负影响。
  - 用法：`tuan safe reduce <关键字>`（如 `tuan safe reduce format`）、
    `tuan safe restore <关键字>`、`tuan safe blacklist` 查看清单。
  - 提示：README 中提到的 `nc` 端口探测、`tar|ssh` 外传等 **fail-closed 保守误杀**，
    同样可经 `tuan safe reduce` 按 label 关键字调回，无需改代码。
- **效应层（`effects/`，与红线并列的第二套判据）**：红线问"像不像危险命令"，效应层问
  "会写到哪、删到哪、连到哪、执行谁"。`effects/parse.py` 把命令拆成
  `EXEC/READ/WRITE/DELETE/NET/PERSIST` 六类效应（含 `bash -c` / `python -c` 递归、
  命令替换抽取、`mv` 记源删除、`find -delete`/`tar -C`/`dd of=`/`docker -v` 折叠），
  `policy.py` 按"越界"给 `E-*` 规则号与三档裁决（`allow < ask < deny`，只升不降），
  `advisor.py` 的旁听者（确定性 keyword / 可选本地小模型）只能收紧、不能放松。
  接入点 `tools/shell.py::_guard_effects`（阶段 1.5，紧跟红线之后）：
  - `deny`（删系统骨架/递归删区外/密钥外泄/写后执行）→ 永不自动执行，有确认通道时可人工放行一次；
  - `ask + 需兜底`（装包/装 cron/读密钥/未审脚本/解析失败）→ **有真隔离后端就改走隔离执行**
    （复用 `sandbox/verdict.py` + `_route_sandbox_isolation()`），否则要人点头，两者都没有就拒绝；
  - `ask`（软档：工作区外写、出网、`git clean`）→ 只挂建议，把决定权留给既有确认链，
    不重复弹窗、不额外阻断。
  细节与规则号清单见 `docs/effects.md`；`tuan safe effects "<cmd>"` 可复现任一裁决。
- 白名单：`tuan safe allow <命令>` 把可信命令加入（红线命令拒绝加入）；`tuan safe deny` 移除。
- 多阶段确认：极高风险 5 次、高风险 3 次确认（见 `ext/security_gate.py`），含 TOCTOU 脚本检测。
- **系统级沙箱强隔离（`sandbox/`）**：`SandboxManager` 提供 L0 意图 / L1 信任 / L2 资源 /
  L3 强隔离四层滤网。L3 强隔离依赖后端可用性（Windows jobobject、Linux landlock、Docker 等）；
  **默认 `enforce_required=True`**（`sandbox/manager.py::DEFAULT_POLICY` 与 `config/defaults.py`
  一致）—— 需要强隔离却探测不到强后端时**fail-closed 拒绝**，不静默降级为裸执行。
  若部署确实没有强后端、又要跑高危命令，把 `sandbox.enforce_required` 显式置为 `False`
  并由审批/审计承担后果；`tuan harden status` 会把这一项列为安全降级。
  （旧文本写的是 `False`，与代码相反 —— 文档骗人比代码有洞更危险，已纠正。）
- **子代理安全继承（`guard/`，0.5.2）**：Tuan 起只监听 `127.0.0.1` 的审批代理，被委派的
  agent（`claude -p` / `codex` / 子 agent）经 `BASH_ENV` + 地址 + 令牌接入，其每个
  非交互 bash 命令先回 Tuan 判一遍，被拒即不执行（钩子 `exit 1`）。判据只一份
  （红线 + `effects/`），与模型无关（不调 LLM），fail-closed（代理不可达/令牌错一律
  deny，可 `TUAN_GUARD_FAILCLOSED=0` 显式降级），在途上限 32（满则 `G-BUSY` 按拒）。
  `tuan safe inherit selftest|doctor|audit|run`；细节见 `docs/guard-inheritance.md`。
- **安全学习机（`core/security_learner.py`，0.5.3）**：几十个参数的纯标准库小网络，
  回答"这条命令该放还是该杀"，插在规则层（`ext/security_gate`）与特征加权打分
  （`core/security_classifier`）之间，**只收紧、不放松**（max 合成，阈值 60/30 不变）。
  v2：特征补全 41→102 维（含被丢弃的 14 个抽取特征、学习器词法特征、二阶交叉、偏置）、
  离线训练 + 3 折交叉验证验收闸门（不达标整体回滚、不落盘）、在线逐条反馈
  （`tuan safe learn --command … --label danger|safe` / `--train` / `--eval` / `--reset`）。
  细节见 `docs/security-learning.md`。

### 4.5 Router（模型路由）
- 文件：`models/router.py` · `core/auto_route.py` · `models/provider_catalog.py`
- `ModelRouter.decide(task, context, current_provider, current_model, available_providers, …)`
  返回 `{switch, reason, provider, model, capabilities, difficulty}`。
- 决策规则（省钱 + 不降质 + 失败保险）：
  - 自定义模型（不在预设）→ 不切换，尊重用户指定的「脑子」。
  - 难度超出当前模型能力，或缺少必需能力（如挂图需 vision）→ **升级**。
  - 更便宜且仍能胜任 → **降级**省钱。
  - 候选模型**无配置密钥** → 保持当前，绝不切到无凭证端点（核心 fail-safe）。
- `AutoRouter`（规划-执行 + 卡住升级）：
  - `RouteSession` 跨 turn 记录 `stuck`（连续失败轮数）。
  - `plan_execute`：规划首轮用强模型（难度 10），执行阶段用便宜模型（难度 2）。
  - `escalate_on_stuck`：便宜模型连续失败达到阈值 → 升级强模型救场，救完降回。
- 本地模型：`models/provider_catalog.py` 预置 `ollama`（:11434）、`llamacpp`（:8080/v1）等
  自托管供应商；`models/openai_compat.py` 对 localhost 端点放通空 key（本地 LLM 无需密钥）；
  `models/offline.py` 的 `detect_local_models()` 探测本机 Ollama + llama.cpp 模型
  （`tuan models local` 调用）。

### 4.6 分层封装层（`arch/`）—— 门面层，被生产路径复用

`arch/` 把安全 / 执行 / 编排 / 上下文 / 可观测五个关注点封装成统一的"五层架构"门面，
并复用 `core/`、`ext/` 的既有基建。

**`arch/` 的两个身份，请分开看：**

1. **作为内核插件（生产路径）**：`app.py::build_kernel` 会 `kernel.register(ArchPlugin())`
   把五层门面注册为一等公民服务；`codedev/engine.py` 的编排阶段直接复用
   `arch.orchestration.Orchestrator` / `AgentSpec` 并发派发子代理；
   `sandbox/manager.py` 复用 `arch.platform.run_syscall_sandboxed`。
   这些是**实际生效**的调用，修改 `arch/orchestration.py`、`arch/platform.py` 会影响生产行为。
2. **作为参考实现（测试/原型）**：`arch/execution.py` 的 `ReActLoop`、`context.py`、
   `observability.py` 等主要供单元测试与原型验证使用——**生产环境的 Agent 循环、上下文与
   事件总线由 `core/loop_provider`、`context/manager.py`（`ContextManager`）、`core/event_sourcer` 承载**，
   不要以 `arch/` 中的这些同名实现为权威。

> 结论：**新增功能请接入 `core/`**；改 `arch/` 时请先确认它是被 `codedev` / `sandbox` 复用的
> 生产件（orchestration / platform），还是仅供测试的参考件（execution / context / observability / security）。
> 其中 `arch/security.py`（`ImmutableSecurityPolicy` / `SyscallSandbox` / `CryptoVault`）经
> `ArchPlugin` 注册为一等公民服务，但生产**安全裁决**（红线 / 评分 / 网络门控 / 审计）实际由
> `ext/safety_engine` + `ext/security_gate` + `core/security_{classifier,guard,bus,auditor,plugin}` 承载，
> `arch/security.py` 属参考件/策略原型，修改它不会改变生产安全行为。

---

## 5. 关键数据流：安全拦截 → 审计记录 → Loop 切换 → 模型路由升降级

这是 E2E 测试基线（`tests/test_e2e_security_loop_routing.py`）覆盖的全链路：

```
命令字符串
  │
  ▼  tools/shell._pre_exec_guard
is_redline(cmd) / is_hard_redline(cmd)
  ├─ 命中硬红线              → 拦截 (YOLO 也不放行)
  ├─ 命中综合红线            → 多阶段确认
  ├─ 命中白名单              → 放行
  └─ 通过                    → 执行
  │
  ▼  SecurityEventBus.emit_command_blocked(cmd, reason)
persist → ~/.tuan/security-audit.jsonl   ← 审计记录
  │
  ▼  LoopRegistry.set_current(name)              ← Loop 切换 (策略热换)
Agent 用新 Loop 跑下一轮
  │
  ▼  AutoRouter.observe_turn / decide_override
ModelRouter.decide(task, difficulty, available_providers)
  ├─ switch=True, reason=升级  → 换强模型
  └─ switch=True, reason=降级  → 换便宜模型    ← 模型路由升降级
```

四个阶段各自可独立单测，组合即「安全→审计→Loop→路由」端到端闭环。

---

## 6. 生态互操作层（Ecosystem Bridge）

> 把青小团从「一个 Agent」变成「Agent 生态的互操作枢纽」：Claude Code / Hermes Agent
> 在本机积累的技能、命名 Agent、记忆、SOUL 人格与 MCP 配置，三方直接互相复用。

实现落在 `tuan_cli/ecosystem/`（历史版本新增，现行版本见 [CHANGELOG.md](CHANGELOG.md)），CLI 入口 `tuan ecosystem`：

| 模块 | 职责 | 关键接口 |
| --- | --- | --- |
| `detect.py` | 探测本机 Claude Code / Hermes 安装状态与全部资产（只读） | `EcosystemProbe.probe(workspace, hermes_home=)` · `render_probe()` |
| `skills_bridge.py` | 技能双向搬运（SKILL.md 开放标准；导出为可移植 `<slug>/SKILL.md` 目录包，跳过 tuan 专有字段） | `import_skills()` · `export_skills()` |
| `memory_bridge.py` | 记忆/人格互通（Hermes `§` 记忆解析、去重导入、SOUL.md 不覆盖复制、按字符预算导出） | `import_hermes_memory()` · `export_to_hermes()` |
| `agents_bridge.py` | 命名 Agent 双向同步（`.claude/agents/*.md` ⇄ tuan） | `import_claude_agents()` · `export_to_claude()` |
| `mcp_import.py` | MCP 配置互导（`.mcp.json` / Hermes `config.yaml` ⇄ tuan；密钥 env 脱敏为占位符） | `import_mcp_servers()` · `export_to_claude_mcp_json()` · `export_to_hermes_config()` |
| `mcp_server.py` | MCP Server（`tuan ecosystem serve`）：纯标准库 stdio、JSON-RPC 2.0 换行帧 | `McpToolServer.handle_line()` · `serve_stdio()` |
| `invoke.py` | 委派工具插件（`claude_code_run` / `hermes_run`），CLI 存在才注册 | `EcosystemPlugin` |
| `registry.py` | 远程仓库 Registry 客户端（Tuan-Skills / Tuan-Craft），用于技能/资产的外部源发现与拉取 | `list_skills()` · `list_craft()` · `install()` |

**运行时接线（零配置即生效）**：
- `skills/manager.py::_build_search_dirs` 把 `项目/.claude/skills`、`~/.claude/skills`、
  `~/.hermes/skills`、`~/.hermes/profiles/*/skills` 按优先级并入技能搜索目录
  （受 `ecosystem.claude_code.enabled` / `ecosystem.hermes.enabled` 开关控制）——
  对方生态装过的技能，青小团会话直接可用。
- `agents_registry` 三层发现本就覆盖 `.claude/agents`（项目级与用户级）——
  Claude Code 的子代理在青小团里就是同名 Agent。
- `app.py::build_kernel` 非 bare 模式注册 `EcosystemPlugin`，注入委派工具
  `claude_code_run`（`claude -p --output-format text`）与 `hermes_run`（`hermes chat -q`）。

**反向挂载（被对方调用）**：`tuan ecosystem serve` 以 MCP stdio server 运行，
暴露 `tuan_status` / `tuan_run` / `memory_search` / `memory_write` / `skill_list` /
`skill_read` / `agent_list` / `context_files` 八个受控工具；危险工具 `run_shell`
默认 fail-closed 不暴露（`ecosystem.mcp.allow_dangerous_tools=true` 时才开放，
且仍由安全引擎判定）。`tuan ecosystem link` 写 Claude Code 项目 `.mcp.json`
或 Hermes `config.yaml` 的 `mcp.servers`。

**安全设计**：危险工具 fail-closed；MCP 配置互导时含 `secret/token/password/api_key/key`
的 env 一律脱敏；导入按名去重幂等（`--force` 覆盖）；`scan/status` 纯只读。

---

## 7. 能力层（0.5.0）：视频观看 · 多平台读取 · 审批三档 · TUI 执行面板

v0.5.0 在五大子系统之上加了一条**纯能力层**：不触碰 Kernel / Loop / Security 的判定口径，
只把「外部世界的内容」变成 Agent 可消费的结构化输入，并把「人机协作节奏」显式化。

### 7.1 `videowatch/` — 看视频（字幕优先 + 抽帧）
- 文件：`videowatch/probe.py`（探测容器/时长/音轨）、`videowatch/frames.py`（按档位抽帧）、
  `videowatch/transcript.py`（字幕优先：内嵌字幕 → 外挂 `.srt/.vtt` → ASR 兜底）、
  `videowatch/watch.py`（编排：转写 + 抽帧 + 定位问题所在时间轴）。
- 设计口径：**字幕优先、抽帧补充**。能拿到文字绝不靠看帧猜；抽帧只是给「转写没覆盖的段落」
  提供画面证据，避免把视频问答做成纯图像问答。
- 工具入口：`tools/video_watch_tool.py`；斜杠命令：`/watch <路径|URL> [问题] [--detail 档位]`。

### 7.2 `reach/` — 多平台联网读取
- 文件：`reach/channels.py`（渠道实现：网页正文 / 社交平台 / 文档站等按渠道分派）、
  `reach/registry.py`（渠道注册与能力声明）、`reach/base.py`（渠道基类契约）、
  `reach/doctor.py`（渠道自检：凭证 / 依赖 / 连通性，对应 `/reach doctor`）。
- 设计口径：**渠道即插拔 + 能力自声明**。每个渠道声明自己读什么、缺什么前置条件，
  `doctor` 直接把缺口说清楚，而不是让 Agent 在失败里反复撞墙。
- 工具入口：`tools/reach_tool.py`；斜杠命令：`/reach <URL>` · `/reach channels` · `/reach doctor`。

### 7.3 `/approvals` — 审批三档
- 交互范式对齐 Codex CLI：**read-only / auto / full-access** 三档审批口径可会话内切换。
  档位只改变「哪些操作需要人点头」，**永不改变 Security 的硬红线判定**（硬红线在任何档位下都拦）。
- 实现位于 TUI 面板与斜杠命令层（`cli/cmd_slash.py` + `tui/panels.py`），审计照常落盘。

### 7.4 TUI F3 执行面板 — Agent 的 todo 进度可见
- F3 开合右侧「执行清单」面板（与 Ctrl+D diff 面板互斥，共用右栏位）：
  `_fetch_todos()` 读 `<workspace>/.tuan/todo.json`（与 `tools/todo_tool.py` 同一数据源），
  失败只降级为错误提示，绝不抛异常打断渲染循环。
- 面板按 `in_progress → pending → completed` 排序，进行中条目走 `class:accent` 高亮，
  宽度复用 `_diff_panel_width()`（终端宽 40%，钳制 `[32,64]`），列宽不足时面板整体隐藏。

### 7.5 Web 工作台设计语言 — 青奈令牌表
- **`tuan web` 一步呼出**本地 Web 工作台（`cli/cmd_web.py`，自动开浏览器；仓库明确 **no TUI、no `/web`、no copy-paste**）。
  Web 前端设计语言统一收敛到 `web/assets/tuan-web.css` 的 CSS 令牌表
  （`frontend.py` 里的 `FRONTEND_HTML` 只引用 `var(--*)`，不再自带硬编码取值）：
  暖纸底 `#FCFCFA`、极细发丝线、mono 大写标签、统一 3px 圆角、olive `#7A9C22` +
  lime `#B8D640` 青橄榄主行动色、`Georgia + 苹方 + IBM Plex Mono` 字体栈；
  三主题（light 默认 / `[data-color-scheme="dark"]` / `prefers-color-scheme: dark` 下的 system 派生）。
- **两套令牌各管一摊，勿混用**：`tuan_cli/ui/theme.py` 的 `BRAND_PRIMARY="#5F6B43"` /
  `BRAND_SECONDARY="#B5C979"` 是 **TUI skin 与官网** 的 olive-ink/moss/lime 品牌色（README
  「Straight answers」明确它是唯一品牌色）；而 `tuan-web.css` 是 **Web 工作台** 的青奈
  设计系统版令牌（olive `#7A9C22` + lime `#B8D640`）。`docs/preview/` 的可选预览原型
  按官网品牌色 `#5F6B43` 取色，不参与默认前端拼装，也不改 `tuan-web.css`。
- 令牌缺失会由测试门禁兜住：`tests/test_web_server.py` 断言关键令牌取值，
  渲染端引用 `var(--*)` 而 CSS 未定义时会在视觉回归中暴露。

---

## 8. 扩展点（贡献指南）

| 想加什么 | 怎么做 | 入口文件 |
| --- | --- | --- |
| 新 Loop 策略 | 继承 `LoopProvider`，在 `LoopPlugin.activate` 里 `register` | `core/loop_provider.py` |
| 新安全责任/模式 | 在 `_CRITICAL/_HIGH/_MEDIUM_PATTERNS` 加 `(regex, label)`；红线命令拒绝加白名单 | `ext/safety_engine.py` |
| 本地黑名单减负 | 用户侧 `tuan safe reduce <label关键字>`，无需改代码 | `core/blacklist_override.py` |
| 新模型供应商 | 在 `provider_catalog.py` 加 `ProviderPreset`（含 `category="本地部署"` 可标本地） | `models/provider_catalog.py` |
| 新插件能力 | `@plugin("svc", provides=[...], requires=[...])` + `activate` 里 `provide` | `core/kernel.py` |
| 新 reach 渠道 | 在 `reach/channels.py` 实现渠道并注册（含能力/前置条件自声明），`/reach doctor` 自动覆盖 | `reach/registry.py` |
| 新能力层（视频等） | 参照 `videowatch/`：探测 → 转写/抽帧 → 编排，再挂 `tools/*_tool.py` + 斜杠命令 | `videowatch/watch.py` |
| 新 CLI 子命令 | 在 `cli/parser.py` 加 subparser + `_resolve_func` 分支 + `cli/cmd_*.py` | `tuan_cli/cli/` |

---

## 9. 本地化与配置

- 主目录：`~/.tuan`（可用环境变量 `TUAN_HOME` 覆盖，便于测试隔离）。
- 关键文件：
  - `security-audit.jsonl` — 安全审计落盘（可通过 `tuan safe status` 查看）。
  - `whitelist.json` — 白名单。
  - `blacklist-override.json` — 本地黑名单减负声明。
  - `.env` — 密钥集中管理（权限应 600，不进版本库）。
- 本地模型：安装 Ollama（:11434）或 llama.cpp（:8080/v1）后，`tuan models local` 探测，
  `tuan models set ollama <模型>` / `tuan models set llamacpp <模型>` 接入。

---

## 10. 相关文档
- `tuan help` — 完整子命令与参数。
- `tuan others` — 友好能力目录（新手入口）。
- `tuan safe` — 安全总入口（状态 / 白名单 / 黑名单减负 / 更新）。
- `tuan models` — 模型与本地 LLM 管理。
- `tuan ecosystem` — 生态互操作（Claude Code / Hermes 资产双向搬运）。
- `/watch` · `/reach` — 看视频（字幕优先 + 抽帧）· 多平台联网读取（见第 7 节）。
- `docs/ecosystem_bridge.md` — 生态互操作层详解（格式对照 / 安全设计 / 目录结构）。
- `SECURITY.md` · `CONTRIBUTING.md` · `CHANGELOG.md` — 安全策略 / 贡献规范 / 变更记录。
- `HARDENING.md` — 加固模块启用与配置速查。
- `SUPPORTED_MODELS.md` — 支持的模型与供应商清单。
- `VERSION_POLICY.md` · `VERSION_FAQ.md` — 版本迭代纪律与常见问题。
- `KERNEL_PATCH_LAYER.md` — 内核补丁层（声明式可回滚扩展）。
