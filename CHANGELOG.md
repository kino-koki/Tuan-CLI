# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## 版本策略 (Version Policy)
- **一月一大更新**: 主版本号 `+0.1` (如 0.3.x → 0.4.0), 承载新模块/架构级改动。
- **每周一小更新**: 补丁号 `+0.0.1` (如 0.3.1 → 0.3.2), 承载修复/小功能/依赖治理。

## [Unreleased] (Web 工作台 · 跨导航与回归修复 + API 冻结准备)

### 新增 · CUA 升级层 v13–v15 完善（审计真实性 / 热切换 / 演练评测）
- 审计时间线修复：hybrid 事件补真实 `ts`/`seq`；`image_exits` 不再硬编码
  `observation_frame=false`，改为实查 perception 历史帧数；`query`/`summary`
  默认取最新快照而非挂接时的陈旧时间线。
- `TextOnlyVideoGuard` 封住 `provider` / `complete` 透传出口（此前可绕过护栏
  直接拿到真实 provider）；探针新增 `flaky` 归因而不覆盖具体降级原因；
  修 `adaptive_smoke` 文档残留的「红色圆形」，契约校验扩展 ACP 能力声明。
- `model_switch.py`：运行时热切换所选模型，清两级缓存 → force 重探 →
  完整迁移接线；审计事件按序迁移、序号接续。CLI `--adaptive-switch`、
  MCP `cua_adaptive_switch`、ACP `adaptive/switch`。
- 迁移缺陷回归：修 `ax_provider` 取错层级导致编号视图恒空；修 vision
  分支只恢复 backend 引用不恢复真实后端；修 text_only 重复包裹护栏产生
  嵌套 guard、vision 只脱一层留下幽灵 guard；修 vision 模式残留编号定位器。
- `switch_drill.py`：3 个真实本地端点往返演练（vision→text_only→抖动
  text_only→vision），逐步校验接线/能力字段/审计顺序/图像出口/端点请求数，
  并验证编号命令真实路由到执行器；CI 第 9 步一键复现。
- 契约升至 `cua-api-1.7`；`scripts/cua_ci.sh` 扩为 10 步。

### 新增 · CUA 升级层 v16–v18 完善（视觉任务真桥接 / 预算真实降级 / 演练）
- **补上 v9 遗留的假接线**：`vision_tool` 决策此前只发审计事件，不消费任何
  图像载荷。新增 `vision_task_bridge.py`：用连续帧缓冲补 `obs.frame` →
  结构化/视觉 backend 单帧定位（按真实 `calls` 增量记账，结构化命中不算送图）
  → `VideoTokenPipeline` 真实视频 token 载荷与 provider 回复 →
  `RuntimeBudget` 显式记账 → `click` 命令交既有安全闸门。text_only 直接拒绝。
- `adaptive.degrade()`：预算耗尽不再只返回字符串，复用完整接线逻辑真实
  降级到 text_only，保留已耗尽的预算账本与统计；降级后按新控制器重判当前
  任务（避免本轮仍按旧策略放行）。`Runtime.handle` 新增 `handle_vision` 钩子，
  默认 `hybrid=None` 时行为不变。
- `budget_drill.py`：一键演练「真实送图 → 耗尽 → 真实降级 → 连续拒绝」，
  校验命令轨迹、视频 token、图像调用、能力字段、接线状态、预算账本与
  审计事件顺序；CLI `--budget-drill`、MCP `cua_budget_drill`、ACP `budget/drill`。
- 修热切换经 MCP/ACP 调用时传空 caps 导致 `adaptive_policy` 不同步的真缺陷；
  `switch` 现支持 `caps=None` 并同步 agent 自身能力字典。
- 审计汇总新增 `vision_tasks` / `budget_downgrades` 与 `vision_bridge_state`
  事件；契约升至 `cua-api-1.8`（30 工具 / 23 方法 / 28 开关 / 41 能力键），
  CI 扩为 11 步；统一各版本测试的契约版本断言为前缀兼容。

### 新增 · CUA 升级层 v19–v21 完善（视图一致性 / 精准失效 / 阻断替代）
- **修静默点错目标的隐患**：`augment_prompt` 与 `wrap_stream` 此前各自独立
  调用 `from_observation`，若两次观测间控件树变化，prompt 里的 `[1]` 与
  解析器里的 `[1]` 指向不同元素。现共用同一视图快照（带 `signature()`
  指纹可比对），同一 ctx 不重复刷新。
- `blocked_alternatives.py`：对齐 Tuan-CLI「阻断时给安全替代」哲学，
  `text_only_requires_visual_observation` 不再只给 reason，而是给出
  结构化编号指代项、模型升级开关、预算耗尽说明、任务拆分建议，并写入
  `blocked_visual` 审计事件与 controller report。
- 视觉桥接加保守坐标边界：负坐标、超观测尺寸、无几何时的 16384 上限，
  以及视频 provider 回复坐标，一律校验后才允许出 `click`；越界计数可查。
- **修全局缓存污染**：`switch()` 此前 `CACHE.clear()` 会把同进程内其他
  agent / 其他模型的探测结论一并抹掉（校准图也是图像调用）。两级缓存新增
  `invalidate(key)` / `keys()`，热切按与 `run_stable_probe` 完全一致的
  `(base_url, model)` 口径精准失效新旧两个 key；切换结果带
  `cache_invalidated` 证据。
- `cache_coexistence_drill.py`：两个真实本地端点、两套 key 验证切换其一
  后另一 agent 缓存保留、零新增端点调用、仍走视觉路线。
- 契约升至 `cua-api-1.9`（32 工具 / 25 方法 / 30 开关 / 44 能力键），
  CLI/MCP/ACP 新增阻断替代与缓存共存入口；CI 扩 12 步并加自动显示保障
  （DISPLAY 不可达时自起 Xvfb，不靠环境变量冒充可用显示）。

### 新增 · CUA 升级层 v22–v24 完善（命令账本 / 影响半径回顾 / 断言口径）
- **修 HandleResult.commands 只覆盖两条路径**：此前 shortcut 与 vision 会填
  动作命令，planner / 文本编号 / 视觉桥接等流式规划路径一律返回空列表——
  上层 MCP/ACP、回放与影响半径都拿不到实际执行的命令，而历次测试只查
  `report.trace` 所以一直没暴露。现统一以 `RuntimeReport.trace` 为真实来源
  解析全部路径；blocked 路径保持零命令。`history` 也改为有界（默认与
  `ledger_capacity` 同为 200），避免长驻 agent 无上限增长。
- `action_ledger.py`：事后动作账本与影响半径回顾。用**与实际安全闸门同源**
  的 `PolicyEngine.assess` 分类风险，逐项交叉校验 `commands` 与 `trace`；
  `scope` 明确为 `post_hoc_action_ledger`，不冒充上游的事前 blast-radius
  preview。产出风险分布、注入/确认/不可逆计数、一致性违规与可导出 JSON。
- `action_ledger_drill.py`：五类路径（shortcut / 编号纯文本 / planner /
  视觉桥接 / blocked）一键演练，并含**负例**——篡改 `commands` 后账本必须
  检出违规、恢复后复检为零，证明交叉校验不是恒真断言；同时覆盖 critical
  风险动作被闸门拒绝仍正确入账。
- 契约升至 `cua-api-1.10`（34 工具 / 27 方法 / 32 开关 / 46 能力键）；
  CLI/MCP/ACP 新增动作账本与演练入口，CI 扩 13 步。
- 一次性统一历史测试口径：契约版本改前缀兼容、计数改 `>=`（只增不删）、
  CI 步数改结构性断言，消除每次升版都要回头改旧测试的问题。

### 新增 · CUA 升级层 v25–v27 完善（音频网关 / 语音抢占 / 对标基准）
- **补上最后一处假接线**：`EnergyVAD`、`AudioTokenStream`、
  `AudioVideoAligner`、`InputHooks` 此前只是被挂成对象或导出，从未被消费。
  `audio_input_gateway.py` 把它们接成真实链路：PCM16 → 20ms audio token
  → 能量 VAD 端点 → 与连续帧 token 合并成统一时间轴（可验证对齐对）
  → 结构化 `unified_payload`（只含 token 元数据与文本，**零像素**）
  → partial 增量意图命中固定命令即短路（话没说完就动手）、生成流中途
  经 `runtime.override` 注入（用户输入优先）、final 走正式 `handle`；
  原生输入钩子（6px / 双击 Esc / 键盘接管）显式挂到同一控制器。
- **修生成中重入竞态**：生成流未结束时的语音 partial 若直接短路
  `handle`，内层 `_run_stream` 会覆盖外层 `_active_gen`，旧计划彻底丢失。
  现生成中不重入、统一交给 override；`_run_stream` 增加 generator
  保存/恢复的 finally 保护。
- `voice_preemption_drill.py`：端到端证据链——空闲 partial 亚毫秒短路、
  音频/视频统一时间轴、生成流中途语音插话在 chunk 边界作废旧 generator、
  旧计划余下 chunk（含大坐标）不进 trace、新计划执行、epoch 递进与审计
  事件一致；含重入保护与零图像出口校验。
- `skydive_benchmark.py`：与 Skydive 公开口径逐项对照的可复现基准，
  5 个维度取 P50/P95（短路 / 语音短路 / 编号纯文本 / 视觉桥接 / 抢占往返）
  与合成吞吐。**所有对照项 `comparable=False`**：对方为真实桌面+真实鼠标
  事件+云端模型，我方为 dry-run 调度开销，不构成排名；可确认的超越只在
  可控性维度（零图像出口、可离线、热切换、全程可审计）。
- 契约升至 `cua-api-1.11`（37 工具 / 30 方法 / 35 开关 / 49 能力键），
  CLI/MCP/ACP 新增音频网关、语音演练、对标基准入口；CI 扩 15 步。
- CI 显示隔离：单测与本地 mock 演练默认 unset DISPLAY，只有真机步骤
  显式带回可达显示；修掉「Xvfb 使短路从亚毫秒变数百毫秒」与
  「Xvfb 中途回收污染真机断言」两类环境耦合。

### 新增 · CUA 升级层 v28–v30 完善（README 落地与宣称校验）
- **Computer use 大升级直接写进 README**：主 `README.md` 新增
  `## Computer use: the CUA upgrade layer` 完整章节（自动视觉适配、纯文本编号
  观测、实时音视频 token 时间轴、生成中抢占、四队列与 epoch 守卫、安全接线、
  一键复现命令、诚实边界），`README_zh-CN.md` 同步中文章节；"Why it's
  different" 概览表各加一行入口。
- `readme_contract.py` + `scripts/readme_cua_numbers.py`：对齐上游
  `readme_numbers.py` 的 "generated, not hand-written" 哲学，从契约 snapshot、
  模块/测试文件数、CI 步数与 `build_agent()` capabilities **现场读取**真值，
  生成并校验 README 的 `<!-- readme-cua -->` 数字块。补上原脚本没覆盖的一点：
  **只校验数字块，章节正文被删也不会报错**——现在同时校验章节存在、12 个
  关键锚点、模型侧 false 依赖如实标注、复现命令与"不构成排名"口径。
- 契约升至 `cua-api-1.12`（38 工具 / 31 方法 / 36 开关 / 50 能力键）；
  CLI `--readme-check`、MCP `cua_readme_check`、ACP `readme/check` 可随时查，
  CI 扩 16 步并在第 15 步校验 README 宣称与代码真值一致。
- 顺手修 `cua.cli --readme-check` 重复调用 `verify()` 的无谓开销。

### 新增 · CUA 升级层 v31–v35 完善（结构契约 / 跨帧 / 效果 / 并行）+ 云端分支合并
- **云端分支收口**：合并 dependabot PR #5（mypy 约束）与 #3
  （actions/checkout v7），把合并结果同步回本地；删除 4 个已被 main 完全
  包含、无独立提交的陈旧分支与已合并 PR 的遗留分支。PR #1/#2/#4 因 token
  缺 `workflow` scope 被 GitHub 规则拒绝合并，如实保留开放状态。
- **项目结构变成可校验事实**：`layers.py` 定义 8 层注册表（foundation /
  perception / execution / runtime / adaptation / assembly / drills / entry），
  AST 提取模块级依赖图（函数内延迟导入单列，不误判成环），校验覆盖完整性、
  单向依赖、循环、孤立、声明与实现一致。据此**真修**了 3 处模块级反向依赖
  并重排层序，最终 0 反向依赖、0 环、0 孤立；历史死模块 `stream_plan`
  单列 `legacy_unwired`。`structure_check.py` 做成一条命令。
- `temporal_reasoner.py`：连续帧 → 网格帧差 → 质心/速度/预测落点、瞬时弹窗
  生命周期、稳定性 → **纯文本跨帧时间线**，经 `runtime.prompt_hooks`
  注入 planner，让无视觉模型也能跨帧推理；状态写审计总线，零像素。
- `action_effect.py` + `runtime.effect_hooks`：动作后比对观测摘要（只存
  哈希/计数/签名），confirmed / no_change / ambiguous 分类，连续无变化升级
  成重新观察请求与安全替代；默认只观测不改轨迹，strict 模式才请求 observe。
- `parallel_scheduler.py`：四线程真实消费 capture / plan / review / action，
  命令仍过既有协议、闸门、执行器；演练证明首动作早于规划流结束、生成中
  采集持续推进、急停后 epoch 守卫作废在途动作。默认不启动后台线程。
- 四个演练（structure_check / parallel_drill / temporal_drill / effect_drill）
  全部带证据与负例；契约升至 `cua-api-1.13`（42 工具 / 35 方法 / 40 开关 /
  54 能力键），CLI/MCP/ACP 新增入口，CI 扩 20 步；README 中英文同步。

### 新增 · CUA 升级层 v36–v38 完善（并行主链路真接线）
- **修最后一处"有演练没接线"**：`ParallelScheduler` 此前只在
  `parallel_drill` 中跑，真实 `agent.handle()` 仍走同步 `_run_stream`。
  `parallel_runtime.py` 经 `runtime.parallel` 鸭子钩子接进主链路（runtime
  层不 import 高层），`Runtime.handle` 的流式规划路径在钩子存在时改用四线程
  消费；prompt 钩子、hybrid.wrap_stream、安全闸门、执行器、效果钩子与
  `run_complete` 审计全部沿用。默认关闭，旧链路逐字不变。
- **真修并发顺序错乱**：四线程并发追加 trace 会把 `done` 排到第一条，破坏
  `HandleResult.commands` 顺序与动作账本交叉校验。现给规划命令编号，输出
  按规划序号还原；同步/并行两条路径的命令列表与 trace **逐项同序等价**。
- 并行调度器补齐主链路语义：`done` / `stop` / `observe` 不进执行器流水线，
  内部重观察/急停/作废不冒充动作命令；`rep.commands` 按解析命令行数计数，
  与同步 `_step` 口径一致。效果钩子经 `effect_sink` 真接入并行执行流。
- 并行流中 `runtime.override` 走 `ParallelRuntime.preempt`：推进 epoch、作废
  在途动作、发审计，**明确不自动 replan**（与同步 MAX_REPLAN_DEPTH 语义
  不同，报告与 README 均如实标注）。
- `parallel_runtime_drill.py` 直接对 `agent.handle()` 出证据：首动作 51ms <
  规划结束 306ms、生成中采集 28 帧、命令等价、动作账本零违规、效果钩子
  3 次、插话后 epoch 0→1 且作废在途 2 条、启用/关闭可切换。
- 契约升至 `cua-api-1.14`（43 工具 / 36 方法 / 41 开关 / 56 能力键），
  CLI/MCP/ACP 新入口，结构分层注册新模块，CI 扩 22 步；README 中英文同步，
  `readme_contract` 新增两个必检锚点。

### 新增 · CUA 升级层 v10–v12 完善（主链接线 / 审计 / 闭环评测）
- `hybrid_runtime.py`：此前编号观测、充分性门控、任务分级与预算只挂在 agent
  旁路上，主链路并不消费；本轮通过 `Runtime.hybrid` 钩子真实接入
  `before_handle` / `augment_prompt` / `wrap_stream`，文本模型输出 `#2`
  即增量转换成 `click x y` 并进既有安全闸门。默认 `hybrid=None` 时旧链路
  逐字不变。附 `image_exits()` 图像出口扫描。
- 修复中文关键词过宽短路：含「保存/复制」等词的任务句（如「选中保存项」）
  不再被误判为语音固定动作。
- `hybrid_audit.py`：能力判定、降级、拒绝、预算、图像出口状态与闸门动作
  汇成可查询/可导出（JSON / JSONL）的审计时间线；CLI `--hybrid-audit`、
  MCP `cua_hybrid_audit`、ACP `hybrid/audit`。
- `api_contract.py` 增契约兼容演进检查：历史基线（1.0 可由远端 commit
  `320e3d1287` 复核）只增不删、breaking 变更显式报错。
- `text_only_eval.py`：4 个真实 X11 窗口任务的编号路线闭环评测，
  Xvfb 实测 4/4、P50 约 1.4s、`image_to_model=false`、出口扫描 clean。
- 契约升至 `cua-api-1.5`；`scripts/cua_ci.sh` 扩为 9 步。

### 新增 · CUA 升级层 v7–v9 完善（稳定性 / 纯文本编号观测 / 运行时预算）
- `probe_stability.py`：校准图探针连续 N 轮严格命中才开启视觉路线，失败立即
  归零并 fail-closed 回纯文本；降级原因显式分类、成功/失败分级 TTL 缓存。
- `text_observation.py`：AX/DOM/OCR 项编号成纯文本清单，文本模型输出编号或
  名称即可完成空间指代；观测充分性门控在结构化信息不足时拒绝猜测坐标。
- `runtime_policy.py`：任务分级（结构类短路 / 视觉必需 / 模糊），图像调用与
  探测耗时预算耗尽自动降级；CLI `--runtime-policy`、MCP `cua_runtime_policy`、
  ACP `runtime/policy` 同步。
- 修复中文短语后 `\b` 边界失效、宽泛指代词误判视觉必需、端点
  "does not support image input" 反向语序漏检、编号引用被门控误拦。
- `scripts/cua_ci.sh` 为不依赖 workflow scope 的 CI 等价入口；契约升至
  `cua-api-1.3`（向后兼容新增），全套 364 单测 + 15 真机 + 双模型适配通过。

### 新增 · CUA 电脑操作 Agent 升级层（v1–v6，自研 harness）
- `tuan_cli/tools/cua/` 40 个纯 Python 模块 + `CuaUpgradePlugin()` 注册：
  五层主链路、EventBus/四队列/时间线、抢占状态机、像素帧差与连续视觉、
  真实平台后端（X11 截屏 / XTest 注入 / 原生控件树 / Tesseract / ffmpeg）、
  视频与音频 token 管线、两级探针与闸门联动、真实桌面任务评测、
  完整 MCP（20 工具）/ ACP（13 方法）/ CLI（17 开关）、冻结契约
  `cua-api-1.0`、静态质量门禁与 CI。
- 模型无关：固定命令本地短路不调模型；接任意可流式吐文本的模型即可驱动；
  视频 / SSE / 视觉三条 provider 链路已用本地 mock 服务端到端跑通。
- **v6 混合版本**：用自生成的极简校准图（纯白背景上一个蓝色方形，中性地避开
  任何国旗/符号联想）问所选模型「这是什么」，只有回答完全符合蓝/方/白底三个
  特征且无矛盾信号，才开启图像/
  视频 token 路线，否则 fail-closed 走纯文本（AX/DOM/OCR 文本 + 元素 ID）；
  适配会真实摘/接视觉后端与视频管线护栏，双模型本地服务验证 `routes_differ=True`。
- 验证：298 单元 + 15 真机（Xvfb）测试、严格门禁 43 文件 0/0、
  真实桌面任务 4/4（真副作用状态检查）、CI 双版本；
  上游关键安全/契约/平台测试同批复跑通过（378 项）。
- 诚实边界：模型原生 video/audio token 支持与内部激活访问属于外部依赖，
  在 capabilities 中明示 false；真机验证使用 Xvfb（无 WM/AT-SPI，
  故用 X11 原生控件树）；桌面评测为自建任务集，非 OSWorld 官方评分器。

### 修复 · 核心审计链静默吞异常
- `tuan_cli/sandbox/manager.py` 两处 `except Exception` 补显式日志
  （strongbox 开关读取降级、EvidenceLog 写入失败），
  `test_no_silent_except_security` 由 1 failed 转 17 passed；仅日志，不改行为。


### 变更 · v18 只有粒子
- 按需求只把 **TUAN 呼吸粒子点阵**请回来：`#tuan-canvas` DOM、完整粒子
  算法（采样字形 / 呼吸脉动 / 鼠标斥力 / 触屏尾迹）、启停与重启调用全部
  恢复；浏览器实测帧哈希持续变化、鼠标斥力生效、主题切换不中断、发消息
  后画布移除、新建会话后重启。
- **背后的光效一律不要**：`.ambient` 漂移彩色光斑、`.flux` WebGL 焦散光晕、
  `.grain` 噪点、暖纸水渍底与位移折射滤镜保持下线，DOM / JS / CSS 三层
  都清干净；连历史层里已无 DOM 的 `.orb` 死规则与注释一并清除。
- v17 的 14px 实色 3px 方框字标徽章退场；`#welcome` 恢复粒子屏高度
  （桌面 268px / 竖屏 216px），桌面与竖屏垂直节奏重排。
- `prefers-reduced-motion` 降级为静态衬线字标（无障碍，非装饰水印）。
- 守护套件、预览生成器、真实服务与启动器断言同步到「只有粒子」真值。

### 变更 · v17 字标重做（参考 Claude Code 桌面端）
- 三条方向一起落地：**退场** 删掉 `#welcome::before` 的 50px / .18em /
  26% 不透明衬线大水印与 `::after` 发丝线；**收紧** TUAN 改成 14px /
  .04em 字距 / `opacity:1` 的实色小字标；**重做** 由 3px 雕版方框承托
  （真实 border + `--r-brand`），玻璃面 + blur 作结构面、新拟物双阴影作
  控件，与左上角「团」字 LOGO 形成图形版 / 文字版呼应。
- 欢迎屏重心交给 `#greet` 与输入框（Claude Code 的「一个文字层级 + 一个
  输入框」）；`#welcome` 改 `height:auto!important`，一次压掉历史累加的
  268 / 216 / 196 / 186 / 132px 五档高度；桌面 / 竖屏重排垂直节奏，实测
  竖屏上下留白 213px / 196px。
- 手机 ≤420px 四张示例卡收成整齐 2×2 全宽网格，修掉 390 宽下 3+1 折行
  且只占半宽的问题；320 / 360 / 390 / 740 四档实测零横向溢出、输入框可见。
- 守护套件、预览生成器、真实服务与启动器断言同步到 3px 方框徽章真值。

### 变更 · v16 可读性收口
- 真实浏览器 computed style 体检发现 60+ 处辅助小字/图标对比度不足：
  `--faint` 在暖纸底上仅 2.45:1、`--muted` 3.91:1（WCAG AA 小字需
  4.5:1）。三级文字令牌链整体推深一档且保持 `ink > ink-2 > muted > faint`
  层级：浅色 6.08 / 4.83:1，深色 6.13 / 5.41:1；`prefers-contrast:more`
  三套同步，消除「高对比档反而更淡」的倒挂。
- 静态字标发丝线从 `bottom:52px`（实测穿过「工作区已就绪」）移到 76px，
  落在字标底与问候语顶之间；桌面 196px / 竖屏 216px 两个 `#welcome`
  高度均实测通过。

### 变更 · v15 减法收尾与可用性收口
- 清理 v14 减法后残留的死代码: 粒子算法 / 触摸尾迹 / 光晕 CSS 规则 /
  `@keyframes drift` 与 8 处 `stopParticles()` 调用，共 11,639 字符；
  保留 `syncMobileReady` 与三处活的初始化调用。页面不再有任何指向已删
  DOM 的独立规则，node 语法与真实服务状态机回归均通过。
- 命令面板输入框桌面从 26px 收到 32px（竖屏仍 44px）；静态字标补一条
  36px 发丝线与问候语分层；≤420px 顶栏隐藏工作模式徽标给标题让位。

### 变更 · v14 欢迎屏减法
- 撤掉欢迎屏背景彩色光斑 (`.ambient`)、WebGL 焦散光晕 (`.flux` 与
  `flux-glass` 滤镜)、`.grain` 噪点层与大写 TUAN 呼吸粒子画布，DOM 节点直接
  删除而非隐藏；两条初始化路径靠既有守卫 early-return，无 rAF / WebGL 空转。
- 换静态衬线排版字标 `#welcome::before`，撤掉暖纸水渍底，桌面/竖屏分别重排
  垂直节奏；液态玻璃结构面、新拟物控件、3px 方框、LOGO 与深浅主题保留。
- 守护用例、预览生成器、真实服务与启动器断言同步到减法后的真值；
  QUICKSTART / preview README / frontend docstring 口径更新。

### 变更 · Web 工作台实现换代与双入口
- **默认前端转正**: `docs/preview` 的设计稿成为 `tuan web` / TUI `/web` 的默认
  页面；初版 `_frontend_head.py` / `_frontend_body.py` / `_frontend_script.py`
  拼装实现、`assets/tuan-web.css` 与 `TUAN_WEB_PREVIEW` 开关全部移除，
  `FRONTEND_HTML` 兼容名直接指向最新版。
- **按方向拆两个入口**: `tuan web`(8090, frontend=desktop) 与
  `tuan webphone`(8091, frontend=phone)、TUI `/web` 与 `/webphone` 各起独立实例；
  竖屏版无条件应用抽屉布局、44px 触摸目标、16px 输入、四向安全区，
  横屏特化规则只留在桌面版。
- **桌面端 v13**: 修用户气泡宽度约束落错层（短文本被挤成两行）与深色主题
  代码块与背景同色；大屏鼠标环境精修字阶、垂直节奏、选区色与 reduced-motion。
- **工具链换代**: `scripts/build_mobile_preview.py` 改为导出当前竖屏页，
  `scripts/check_mobile_layout.py` 重写为针对当前实现的三视口几何回归；
  守护用例换成 `tests/test_web_frontend_current.py`（18 项）。
- **CLI 表面**: 新增子命令 `webphone` 与斜杠命令 `/webphone`，契约基线推进
  2 条（686 条未变）；10 语种 README / wiki 数字同步 94 / 459 / 97。


### 新增 · Web 工作台互达闭环与回归修复
- **Web 工作台互达闭环**: 主工作台侧栏 footer 新增「数据流图」入口 (`#btn-graph` →
- **工作台视频渲染回归**: `tests/test_web_mh_workbench.py::test_scaffold_write_read_roundtrip`

### 2026-12-10 · 工程纪律：验收入口解释器健壮性 + 门禁真正入库

- **验收入口解释器健壮性**：`scripts/day1_verify.py` 的子进程调用原先硬编码裸
  `python`，依赖 PATH 恰好指向项目解释器。在 venv 未激活 / PATH 指向别的解释器
  的环境下，8 项检查会因 `ModuleNotFoundError: No module named 'rich'` 假失败
  （子进程解析到无项目依赖的解释器，并非依赖真的缺失）。改为 `sys.executable`
  后与运行验收脚本的解释器一致，**跨环境可复跑**。
  验收：`python scripts/day1_verify.py` → 47 PASS / 0 FAIL / 2 SKIP。
- **engine 双源重新同步**：`scripts/sync_engine.py --check` 曾报漂移
  （`+1387 new, ~124 modified`）——近期新增的 `effects/` / `guard/` / `knowledge/` /
  `integrations/` / `expert_agents.py` / `runtime_posture.py` / `modes/` 等模块未同步
  到 `Tuan-App/engine/tuan_cli/`，桌面版跑的副本落后于主线。
  执行 `python scripts/sync_engine.py` 后 `--check` 归零。
- **CI 门禁真正入库**：此前 T03/T13 声称「已接入 CI」，但 `ci.yml` 里并没有
  （`readme_numbers` / `verify_doc_numbers` / `check_locales` / `api_contract` 均缺），
  属「文档说已接入、门禁没入库」的双向误导。现补四条独立门禁，每个漂移面有各自失败信号。
- **工具面补接线（有代码、无接线）**：`tuan_cli/tools/prompt_formats.py`（反编译
  CodeArts prompt-basics 的文件格式约定：`prompt` / `instructions` / `chatagent` /
  `skill` 四类 + 编辑器约定 + 折叠 region，工具 `prompt_format_catalog` /
  `prompt_format_classify` / `prompt_format_fold_regions`）已实现但从未注册进
  `builtin_tool_plugins()`，Agent 工具面取不到。现补齐接线并实测三工具可调用；
  `docs/capability_wiring.md` 重新生成（375 工具 / 0 激活失败）。
- **发布门禁**：`publish.yml` 新增 `verify_doc_numbers.py --check-tag`（PyPI 上传不可逆，
  先把「tag 与权威版本不一致」卡住）与 SBOM 生成 / 上传 / 附到 GitHub Release。
  `day1_verify.py` 的 `workflows` 组由 SKIP 转为 PASS（子串检查升级为按脚本名校验）。



按 [TODO-2026-12-08.md](TODO-2026-12-08.md) 执行；开工先做 T00 核实，发现清单中
若干「已证实」条目来自旧 tag / Release sdist，与 main 现状不符，故按清单自身原则
「以核实结果为准」处理（详见 TODO 附录 B'/D）。

- **口径统一**：README 补「命名说明」（主 CLI `tuan` / 包 `tuan-cli` / 配置 `~/.tuan/`）
  与「默认允许出网」首屏声明；清理 `ARCHITECTURE.md` 残留的 `v0.2.018`；
  `Must-reads` 区分「安全子系统说明」与「漏洞报告渠道」。
- **数字可生成**：新增 `scripts/readme_numbers.py`（`--emit` / `--write` / `--check`），
  README 用注释块标记；接入既有 `verify_doc_numbers.py` 门禁，散落数字与生成块双重校验。
- **文档归档**：10 个过程产物 md + `.baseline_failures.txt` / `.final.txt` 移入
  `docs/archive/`；`CHANGELOG.md` 拆为「[Unreleased] + 近 3 版」，
  0.3.4~0.5.2 入 `docs/CHANGELOG-archive-0.5.md`；新增 `docs/README.md` 索引。
  **保留 10 个多语言 README 在根目录**（GitHub 语言切换惯例，硬凑「根目录 ≤6 个 md」
  会破坏外部链接），理由记在 TODO 附录 D。
- **运行姿态显式化（T08/T09/T10）**：新增 `tuan_cli/core/runtime_posture.py`，
  后端名复用运行时真正使用的 `pick_backend`；`tuan doctor --compact` 输出
  `isolation backend:` / `network default:` / `audit failures:` 三行（纯文本无 ANSI），
  为 `local` 时打 WARN 并说明「无 OS 级隔离，仅静态滤网兜底」。新增
  `tuan safe baseline strict` 一键写严格预设，**不擅自改出厂默认值**。
  审计写入失败仍**不反噬主流程**，但累加进程内 `audit_failures`，doctor 显示、
  退出前向 stderr 打一行摘要 —— 过去是「静默丢失、完全没度量」。
- **治理文件**：`.github/SECURITY.md`（漏洞报告政策）、`.github/dependabot.yml`、
  `CODEOWNERS`、`.github/pull_request_template.md`；`CONTRIBUTING.md` 写明禁止巨型
  合并提交、单一主题、AI 辅助必须声明、签名要求。
- **门禁**：新增 `scripts/check_locales.py`（10 语种 key / 空值 / 占位符零漂移）
  与 `scripts/day1_verify.py`（统一验收）；`verify_doc_numbers.py` 接入两项。
- **文档纠偏（T02）**：核实后 README 本就无「Account login」整节、`qxt login` 不存在；
  `ports/oauth/` 是 provider 的 OAuth 客户端而非用户账户登录，故不删代码，只澄清。
- **不做（附录 A）**：外部红队 / 公开挑战、功能裁剪、Git 历史补救、覆盖率 /
  mutation / fuzzing、PyPI 发布；GPG 签名与真实身份需维护者本人完成。

验证：`python scripts/day1_verify.py`；全量 pytest / mypy / 17 项门禁见交付回执。


### 公告 · API 冻结准备与 deprecation window 起算

> 这是一份**破坏性变更治理公告**, 不是 1.0 发布声明。公共 API 仍处于 `0.x`
> 未冻结阶段; 本节只确立「从现在起删东西要走什么流程」。正式冻结须经
> `docs/API_FREEZE_REVIEW.md` 评审签字后另行公告。

- **冻结候选面清单化**: 新增 `bench/api-contract.json`, 机器可读收录 6 个面
  共 367 条 —— 95 个 Web API 端点 / 8 个包级导出 / 21 个配置键 /
  42 个插件协议签名 / 11 个安全判定函数 / 95 个斜杠命令 + 95 个子命令。
- **端点清单自动生成**: `docs/API_ENDPOINTS.md` 由
  `scripts/api_contract.py --update` 从 `web/server.py` 的 `do_*` 分派生成,
  禁止手改; `--check` 校验文档漂移。
- **deprecation window 可执行化** (本公告的核心): 删除或改签名不再只靠自觉。
  `bench/api-deprecations.json` 是唯一合法登记处, 由
  `python scripts/api_contract.py --deprecate <face> <item> --remove-in <版本>
  --reason ... --changelog ...` 写入; 登记必须带原因与 CHANGELOG 锚点,
  且 `remove_in` 至少跨一个**小版本**。未登记就删除 → CI 直接红;
  登记了但窗口未满 → 同样红; 窗口届满后删除 → 放行并在报告里列出。
  **起算口径**: 在 `0.5.5` 登记条目, 最早 `0.6.0` 才允许移除。
- **Web API 端完善**: 统一 `X-Tuan-API-Version: 1` / `X-Tuan-Contract`
  响应头、新增免鉴权的 `GET /api/meta` 版本探测、`PATCH`/`TRACE`/`HEAD`
  返回 405 JSON + `Allow`、`OPTIONS /api/*` 返回 204、请求体上限 10 MiB
  (超限 413 / 畸形 Content-Length 400)、未捕获异常统一 500 JSON。
  **既有载荷形状完全不变** (版本只走响应头), 对当前前端零破坏。
- **包级导出对齐**: `tuan_cli/__init__.py` 用 PEP 562 惰性导出补齐
  `Kernel` / `Plugin` / `plugin` / `ServiceContainer` / `MiddlewareEventBus`,
  修掉 `docs/API_FREEZE.md` 声明冻结但 `__all__` 未导出的纸面契约问题。
- **`tuan doctor` 兼容性体检**: 新增 `api_contract` 检查项, 现场重算契约面
  与基线比对; 删除/改签名/文档漂移报 error, 新增报 ok 提示。
- **CI 门禁**: `scripts/verify_doc_numbers.py` 接入契约门禁;
  `.github/workflows/ci.yml` 新增 `API freeze contract gate`;
  `publish.yml` 新增发布 tag 与包版本一致性校验。
- **文档**: `docs/API_FREEZE.md` 新增 §6 Web API 冻结候选面、§7 契约快照与门禁;
  `docs/ROADMAP.md` 阶段二勾选契约快照 / Web API 完善 / 导出对齐 / 契约测试 /
  doctor 体检; 新增 `docs/API_FREEZE_REVIEW.md` 正式冻结评审清单。
- **测试**: 新增 `tests/test_api_contract.py` (30 例) 与
  `tests/test_api_deprecation.py` (27 例); 修复
  `tests/test_dynamic_workflow.py` 在 xdist 并行下的一处竞态断言。

### 续 · 冻结评审 D 组三面补齐 (9 个面 / 471 条)

- **工具协议** (70 条): `tools/tiers.py` 的 `CORE_TOOLS` / `DEFERRED_TOOLS` /
  `EXPOSURE_MODES` / `DEFAULT_EXPOSURE` 纳入 `bench/api-contract.json`。
- **记忆与账本格式** (19 条): session.jsonl / security-audit.jsonl /
  web_sessions.json 的落盘字段。**修正一处口径错误**: 初版按内存
  `_SESSIONS[sid]` 取键, 误把 `forked_from` 列为磁盘字段; 现以
  `web/_common.py::_serializable()` 为唯一权威, 并加回归测试锁住。
- **生态桥接格式** (15 条): `ecosystem/detect.py` 的路径/键名常量 +
  桥接模块固定文件名。顺带做**魔数收敛**: `.mcp.json` / `mcpServers` /
  `mcp.servers` 此前散落在 detect / mcp_import / cmd_ecosystem 三处硬编码,
  现统一为 `detect.py` 的 `CLAUDE_MCP_CONFIG` / `CLAUDE_MCP_ROOT_KEY` /
  `MCP_SERVERS_KEY`, 行为不变但契约有了单一权威来源。
- **基线内部整理**: 新增面刚落地、尚未发布时, 把 `path:` 前缀统一为语义更准的
  `const:` 并按流程显式 `--update` 推进基线 (无外部消费者, CHANGELOG 留痕)。
- **文档**: `docs/API_FREEZE.md` 新增 §8; `docs/ROADMAP.md` 阶段二 D 组转 ✅;
  `docs/API_FREEZE_REVIEW.md` D1–D3 勾选「已快照化、待语义确认」,
  并新增 D4–D6 三个仍需人工拍板的口径问题。
- **测试**: 新增 `tests/test_api_contract_expanded.py` (18 例), 覆盖三个新面、
  删除/改名检测、魔数收敛、落盘字段口径与 doctor 兼容性。

### 续 · 弃用闭环与 Web API 端细化

- **deprecation window 运行时闭环**: 登记弃用不再只是改一份 JSON ——
  `_json()` 查弃用索引, 给命中的端点自动加 `X-Tuan-Deprecated`
  (`since=...; remove_in=...`) 与 `X-Tuan-Deprecation-Window`
  (`active` / `expired`) 响应头; `/api/meta` 新增 `deprecations` 计数。
  不用逐端点手写 `DeprecationWarning`, 载荷零改动。
- **`--diff` 差异报告**: 按契约面分组输出基线 vs 现场的新增/删除/
  按窗口移除, 可直接贴进 PR; `--check` 仍是唯一判红入口。
  `--report` 增加 `top_faces` / `total_items` / `deprecations` 摘要。
- **结构化错误码**: 新增 `API_ERROR_CODES` (由 HTTP 状态码集中映射),
  错误 envelope 只增 `code` 字段, `ok` / `error` 形状不变; 49 处既有
  错误出口集中在 `_json` 一处自动生效, 调用点零改动。
  `/api/meta` 新增 `error_codes` 列表。
- **请求 ID**: 每个请求生成 `X-Tuan-Request-Id` (12 位 hex), 错误载荷同值,
  未捕获异常日志带 request_id; OPTIONS 204 也带。成功载荷不新增任何字段。
- **文档**: `docs/API_FREEZE.md` §6 补齐错误码/请求 ID/弃用信号行、
  §7.1 补运行时闭环、新增 §9 三轮完善记录; `docs/API_ENDPOINTS.md`
  自动重生成; 评审清单新增对应确认项。
- **测试**: 新增 `tests/test_api_deprecation_runtime.py` (14 例) 与
  `tests/test_api_error_codes.py` (13 例)。

### 续 · Web 工作台一键呼出 (仅 CLI 侧)

- **`tuan web` 一步呼出 (核心)**: PowerShell / CMD / 终端空窗口直接敲
  `tuan web`, 服务起来后**自动打开默认浏览器**, 打印一块纯 ASCII 边框的
  启动横幅 (URL / 工作区 / 模型 / 停止与快捷提示)。不必再先进 TUI 输
  `/web`、也不必手动复制地址。此前 `cmd_web` 只把 URL 打到 stdout,
  且端口 8090 被占用会直接崩。
- **端口避让**: 新增 `tuan_cli/web/launcher.py`, `pick_port()` 从 8090
  最多顺延 20 个端口; `--port 0` 交给内核随机分配; 全占用给出可操作提示。
  就绪探测轮询公开的 `/api/meta`, **显式禁用系统代理** (有些环境设了
  `HTTP_PROXY` 却没配 `no_proxy=127.0.0.1`, 会把回环探测发给代理)。
- **开关**: `--no-open` 只起服务不弹浏览器; `TUAN_WEB_NO_OPEN=1` 供 CI /
  远程会话全局关闭; 无图形环境 `webbrowser` 失败静默降级, 横幅仍留可复制
  URL。Windows 下 `webbrowser` 失败时用 `os.startfile` 兜底。
- **横幅兼容**: 只用 ASCII 边框 + 中文, **不输出 ANSI 转义** 与
  box-drawing 字符, PowerShell 5.1 / CMD 老控制台不会显示成乱码。
- **`/web` 统一**: TUI 里的 `/web` 复用同一个 `pick_port()` (不再各写一份),
  横幅加一句「下次可直接敲 tuan web 一步呼出」。
- **前端体验完善 (设计语言完全遵照)**: 按「完整保持原仓库设计语言与其特色,
  **仅做体验完善微调**」的口径, 工作台的视觉增强**保留并做实**: 首屏副标题
  与 5 个一键示例、消息淡入、hero 极淡品牌光晕、焦点环、减少动效支持、
  窄屏按需展开侧栏。所有新增样式**严格走原令牌表**
  (`--color-*` / `--space-*` / `--radius-*` 统一 3px / `--font-ui` /
  `--duration-base --ease-out` / `--p-focus-ring` / `--z-*` / `--shadow-*`),
  不引入任何硬编码色值、新圆角、新字体或新宽度断点; 且**不覆盖任何既有
  规则** —— 原 760/640/480 三档响应式逐字保留, 640 档 64px 图标条仍是
  收起态, 只在 `body.side-open` 时按需展开为 264px 浮层 (`--p-sidebar-w`)。
  TUAN 粒子呼吸欢迎屏、青奈暖纸底 + 深青柠令牌、hero 空会话版式、
  深浅主题、i18n、断网可用全部原样保留。
  `tests/test_web_frontend_polish.py` 逐项锁住「令牌表真源零改动 +
  原特色锚点 + 完善层令牌合规 + 不覆盖原规则」。

### 续 · 自动呼出逻辑收口

- **修复真 bug**: `launch_browser_async()` 旧实现忽略了就绪探测
  `check(url)` 的返回值, **服务没就绪也照样弹浏览器**, 用户只会看到
  「连接被拒」。现在就绪失败就干脆不弹, 让横幅里可复制的 URL 成为唯一出口。
- **结果闭环**: 新增 `on_result(ok, reason)` 回调 (`opened` /
  `open_failed` / `not_ready`); 失败时 `cmd_web` 补一行可操作提示,
  成功时保持横幅干净, 回调内异常一律吞掉不影响服务。
- **横幅措辞诚实化**: 「浏览器已自动打开」→「正在呼出浏览器」,
  与异步事实一致 (不再在打开前就宣称成功)。
- **测试**: `tests/test_web_launcher.py` 与
  `tests/test_web_frontend_polish.py` (设计语言守护, 含真实 HTTP
  首页与 `node --check` 全量 JS 语法校验)。
  **契约快照仍是 9 面 471 条, 零改动**。

### 续 · 启动体验收口 (CLI 侧)

- **不再重复起服务**: 两个进程同时写同一份 `web_sessions.json` 会互相覆盖
  会话。现在先探测目标端口是否已是运行中的 tuan 工作台 (只读公开的
  `/api/meta`, 用 `baseline` + `request_id_header` + `error_codes` 等
  4 个独有字段组合识别, 不会误认别的服务), 是则**直接呼出已有实例**,
  不构建 kernel、不启动第二个服务, 并打印「不持有服务 / 请到原终端
  Ctrl+C」的专用横幅。用户显式给了 `--workspace` / `--port 0` /
  `--no-reuse` 时尊重其意图, 仍另起一个。
- **修真 bug: 非回环绑定打不开浏览器**: `--host 0.0.0.0` 时
  `serve_forever` 传给横幅的是 `http://0.0.0.0:8090`, Chrome/Edge 在
  Windows 上直接拒绝、就绪探测也连不通。新增 `normalize_server_url()`
  把通配监听地址换成 `127.0.0.1`, **只改展示与探测地址, 不改真正绑定
  的地址, 也不动 `server.py`**; 具体内网 IP 保持原样。
- **少让人猜**: 端口顺延会在横幅写明「请求 8090 已占用, 自动顺延到
  8091」; 通配绑定写明地址已换回环; `--workspace` 指向不存在的目录会
  提示「文件树可能为空」。
- **优雅收尾**: `serve_forever` 返回后补一行「服务已停止, 会话已保存」;
  绑定失败时不打这行, 不假装成功。
- **开关**: 新增 `--no-reuse`; 复用路径的浏览器呼出是**同步**的
  (本命令马上返回, 不能交给 daemon 线程)。
- **测试**: `tests/test_web_launcher.py` 52 例 (新增真实 `/api/meta`
  识别 + 不误认别的服务、地址规范化、复用/`--no-reuse`/显式工作区/
  `--port 0` 各分支、通配绑定、顺延提示、缺失工作区、收尾提示);
  `tests/test_web_frontend_polish.py` 保持设计语言守护不变。
  **契约快照仍是 9 面 471 条零改动**。

### 续 · 澄清: 体验增强不是撤销, 是「遵照原语言」重做

用户口径澄清: 「完整保持原仓库设计语言与其特色」**不等于**把之前加过的
体验改进全部撤掉, 而是要求这些改进**严格使用原设计语言**。

- **恢复并重做**了首屏副标题 / 一键示例卡 / 消息淡入 / hero 品牌光晕 /
  `:focus-visible` / `prefers-reduced-motion` / 窄屏展开。与早期版本相比,
  这次的差别是**不再另起一套视觉语言**:
  - 示例卡沿用 `.chip` 语言 (3px 圆角 / 发丝线 / `--color-surface` 底 /
    hover 用 `--color-accent-soft` + `--color-accent-bd`), 去掉了位移抬升
    这类偏现代 SaaS 的动效, 改用色彩与描边变化, 贴合青奈雕版感;
  - 焦点环改用原令牌 `--p-focus-ring`, 不再自定 2px outline;
  - 发送按钮 hover / 代码块细边框原规则里已有, 不再重复声明;
  - **窄屏不再替换 640 档**: 收起态仍是原样 64px 图标条 (原规则逐字不动),
    汉堡按钮半嵌在侧栏右缘 (`position:absolute` 相对原已 `relative` 的
    `#sidebar`), 只在 `body.side-open` 时把侧栏浮起为 264px; 复用原 640px
    断点, 没有新增 720px 之类的第四档。
- **令牌表真源 `assets/tuan-web.css` 与云端 `9ac20ac` 逐字节一致**
  (SHA256 `f6d4963dcc05433…`), 一行没改。
- 守护测试从「frontend.py 逐字节一致」改为**语义守护**: 令牌表哈希 +
  原特色锚点 + 原 640 档逐字保留 + 完善层无硬编码色值/非令牌圆角/新断点
  + 每处 `#sidebar{` 必须带 `body.side-open` 作用域 + 增强元素存在 +
  `@` 前缀语义 + `node --check` + 真实 HTTP 首页。共 22 例。
- 前端 JS 仍是**独立 IIFE**, 不改任何既有函数 / 事件绑定 / API 调用。
  **契约快照仍是 9 面 471 条, 零改动**。

### 续 · 安卓 / 触屏兼容 + 「不绑定底层 Agent」实操页

- **移动端兼容层 (设计语言完全遵照)**: 全部新增规则挂在
  `body.mobile-ready` 作用域下 (由启动脚本在 `pointer:coarse` / 有触摸 /
  窄屏时加类), **桌面零影响**; 令牌表 `assets/tuan-web.css` 仍与云端
  `9ac20ac` 逐字节一致, 原 760/640/480 三档响应式逐字保留,
  640 档 64px 图标条收起态不动。覆盖大部分安卓机型:
  - **可视高度**: 用 `visualViewport.height` 运行时写 `--app-h(px)`,
    解决 Android Chrome 地址栏收起/展开与软键盘导致的高度抖动;
    老 WebView 无该 API 时自动回退原 `html,body{height:100%}`;
    **不依赖 `dvh` / `:has` / container query**, 渐进增强。
  - **安全区**: `viewport-fit=cover` 已就位, 补齐
    top/bottom/left/right 四个 `env(safe-area-inset-*)`, 覆盖刘海、挖孔、
    手势导航条与横屏导航栏。
  - **触摸**: 发送/停止/示例卡/汉堡/视图切换按钮在 `pointer:coarse` 下
    ≥44dp; 输入框固定 16px 防 Android 聚焦缩放; `touch-action:manipulation`
    去 300ms 延迟、`-webkit-tap-highlight-color:transparent` 去点击蓝块、
    `overscroll-behavior:contain` 去橡皮筋、`-webkit-overflow-scrolling:touch`
    兼容旧 WebView; `@media (hover:none)` 下还原 hover 态, 避免点完粘住。
  - **极窄 / 横屏**: 320~360dp 复用原 480 档再收一档 (Galaxy Fold 外屏 /
    老机型), 横屏矮屏 (`max-height:480px`) 收紧 hero 并隐藏示例卡,
    不让输入框被顶出屏幕。
  - **主题**: 从 `--color-bg` 令牌动态写 `theme-color` meta,
    不硬编码任何色值 (Android Chrome 地址栏染色)。
- **连接状态显式化**: 新增 `#agent-badge` (默认隐藏)。真实页面里若
  `/api/*` 不可达, 显示「未连接底层 Agent · 界面可离线预览」而不是白屏
  或假装已连; 用独立 IIFE 只观察 fetch, 不改返回值、不吞异常。
- **手机实操预览页 (页面显示不绑定底层 Agent)**:
  新增 `scripts/build_mobile_preview.py`, 逐字取最新版 `FRONTEND_HTML`,
  内联令牌表, 注入演示 shim **完全接管 `window.fetch` / `window.open`**
  (零真实网络请求), `/api/chat` 返回本地 SSE 流让流式渲染照常工作;
  页面强制挂 `agent-demo mobile-ready`, 显式显示
  「演示模式 · 不绑定底层 Agent」。产出单文件 HTML, 拷到手机浏览器
  (Chrome / 微信 / 系统 WebView) 即可实操, 不用起服务、不用配模型。
- **守护测试**: `test_web_frontend_polish.py` 31 例 (新增视口高度、
  四向安全区、44dp 触摸目标、无粘滞 hover、极窄/横屏、徽标、令牌化
  theme-color), `test_mobile_preview.py` 10 例 (自包含、零外链、
  fetch 全接管、SSE 契约、随最新版前端同步、3 个 script 块
  `node --check`、CLI 两种模式、契约不变)。
  **契约快照仍是 9 面 471 条, 零改动**。

### 续 · 手机端真适配（用户实测反馈后重做）

上一版只是给桌面骨架加了几条 scoped 微调, 用户实测「根本就没有适配」——
真实手机视口 (360x740, is_mobile+has_touch) 渲染证实: 侧栏仍占 64px 且
文字竖排截断、四个模式 chip 换行两排、示例卡堆两行、粒子与问候语叠成一团。
本轮动骨架, 不再堆补丁。

- **侧栏默认完全收起**: 手机端 `#sidebar{display:none}`, 主内容全宽;
  把手 `#menu-toggle` 从 sidebar 内**移到 body 直属** (sidebar 隐藏时子元素
  即使 `position:fixed` 也不显示), 固定左上角; 抽屉展开时侧栏浮起
  `min(84vw, --p-sidebar-w)`, 视图切换器收进抽屉底部, 点空白/遮罩/Esc/点
  会话/切视图自动收起。桌面与窄桌面仍保持原 640 档 64px 图标条。
- **横屏不再漏掉**: 骨架条件从 `max-width:640px` 改成
  `@media (max-width:820px), (max-height:480px) and (pointer:coarse)`;
  此前手机横屏 740x360 宽度大于 640, 整段骨架失效。遮罩规则也一并移进
  骨架段, 修掉「横屏抽屉能开却关不掉」。
- **hero 重排**: 粒子与问候占上半、输入区贴底, 不再整块垂直居中;
  `#msgs` 可伸缩、`#welcome` 自适应剩余高度并覆盖原 `min-height:340px`;
  问候语与粒子分区, 不再叠字。
- **一行放得下**: 连接徽标压成一行; 模式行单行; 示例卡改成**横向可滑动**
  一行 (`overflow-x:auto` + `-webkit-overflow-scrolling:touch`), 不再堆两行。
- **多模式切换改成单一按钮**: 原 4 个 `mode-chip` (chat/sync/auto/yolo)
  在窄屏换行两排太乱, 合并为 `#mode-cycle` 一个循环按钮
  (chat → sync → auto → yolo → chat), 显示当前完整模式名 + `›`,
  统一青柠实底, 不再按模式换四种颜色; `#model-chip` / `#mode-hint` 手机端
  隐藏, 桌面保留。`/api/mode` 契约、`/mode` / `/plan` 斜杠命令与
  `window._curMode` 全部保持兼容。
- **粒子: 滑动滚过, 不再点一下换一下**:
  - 根因是只有 `mousemove` 斥力, 手机上只有点击合成的那一帧有反应;
    问候语还每 6s `setInterval(pickGreet,6000)` 随机换一句并重放入场动画,
    观感就是「一跳一换」。**去掉自动轮换**, 欢迎语只在新建会话时定一句。
  - 新增 `touchstart/touchmove/touchend/touchcancel` passive 监听, 把手指
    轨迹写成带时间戳的 `trail` (最近 16 点 / 260ms), 每帧对每个尾迹点施加
    径向斥力 + **沿滑动方向的切向带动力**, 粒子被连续推开并缓慢回位;
    不 `preventDefault`, 页面滚动 / 下拉刷新 / 输入框聚焦都不受影响;
    触屏合成的 `mousemove` 在 800ms 内忽略, 避免把斥力点钉在点击处。
  - 手机端粒子字改为**等比缩放并放在欢迎区上部** (桌面逐字保持原拉伸),
    矮横屏再收一档占比 (`H<220 ? .42 : .56`), 不压扁也不盖住问候语。
- **真实视口回归**: 新增 `scripts/check_mobile_layout.py` (Playwright +
  系统 Chrome, 缺依赖自动 SKIP), 按 360x740 / 320x568 / 740x360 三种
  is_mobile+has_touch 视口渲染, 量 DOM 几何, 点开/关闭抽屉、点单按钮循环、
  CDP 模拟手指滑动, 断言零 JS 异常; 可出静态首屏与滑动后截图。
  三种视口全部通过: 主内容全宽 359/319/739px、模式 1 按钮、模式行 34px、
  示例卡 48/48/0px (横屏按设计隐藏)、输入区均在视口内。
- **守护测试**: 前端设计语言与手机骨架扩充 (单按钮、body 直属把手、
  骨架/遮罩/横屏条件、滑动尾迹与切向带动、问候语无 6000ms 轮换、
  粒子等比布局), 预览页扩充 (mode 回显、单按钮同步、短徽标)。
  **令牌表仍与云端 `9ac20ac` 逐字节一致; 契约快照 9 面 471 条零改动**。

### 续 · 模式切换改回「不同的彩色按键」(但不再乱)

用户看完单色循环按钮后要求「模式切换按钮需要不同的彩色按键」。上一轮为了
治「乱」把四色一起删掉了, 其实乱的是**布局**不是颜色 —— 旧版 4 个独立
chip 在窄屏换行两排, 旁边还挤着模型 chip 与说明文字; 颜色本身是原仓库
按权限分档的设计语言。本轮把颜色还回来, 同时保留上一轮所有骨架简化。

- **一行四色分段按键**: `#mode-cycle` 从单个按钮改为一个 `role="group"`
  容器, 内含 4 个 `.mode-key`。每个模式各一色, 全部走原令牌:
  `chat` 墨灰 `--color-text-muted` / `sync` 青柠 `--color-accent` /
  `auto` 琥珀 `--color-warn` / `yolo` 朱红 `--color-danger`;
  未选态用各色 soft 底 + 同色描边 + 同色字, 选中态该色实底 +
  `--color-surface-raised` 反差字 (深浅主题自动适配), **零硬编码色值**。
- **依然不乱**: 单行 `flex-wrap:nowrap`, 手机端 4 格**等宽**、
  44dp 触摸目标、`--text-2xs` 字号, 完整模式名 + 图标都放得下;
  模型 chip 与说明文字手机端仍隐藏; 原 760/640/480 三档逐字保留,
  令牌表 `tuan-web.css` 仍与云端 `9ac20ac` 逐字节一致。
- **交互**: **点哪个按键就切到哪个**, 点当前项幂等不发请求 ——
  单色循环按钮时期留下的「点当前却跳到下一个」在有 4 个明确按键后
  变得反直觉, 一并去掉 (`nextMode` 移除)。`/api/mode` 契约、
  `/mode` `/plan` 斜杠命令、`window._curMode` 全部兼容;
  `#mode-cycle.dataset.mode` 仍暴露当前模式供外部读取。
- **真实颜色回归**: `scripts/check_mobile_layout.py` 现在读真实
  computed style, 断言浅色/深色两种主题下 4 个按键底色互不相同、
  恰 1 个高亮、且切换后原选中项与新高亮项底色都真的变了;
  三种触屏视口全部通过 (模式行 44px 单行); 另断言点 auto 直选成功、
  再点 auto 保持不动。
- 守护测试更新: 4 个 `.mode-key`、4 组 soft/active 规则、4 个色令牌、
  直选+循环逻辑、手机端等宽 44dp; 演示页 `/api/mode` 回显照旧,
  点彩色按键在**不连 Agent** 的预览页里也能真切换。
  **契约快照仍是 9 面 471 条, 零改动**。

### 续 · 真实浏览器诊断出的 4 个 bug + 4 项收口

用 Playwright + 系统 Chrome 按手机设备参数逐项实测, 不靠静态审查猜:

| 现象 | 根因 | 修复 |
| --- | --- | --- |
| **严格 `file://` / 部分安卓 WebView 下页面「半残」**: 问候语空白、模式按键没内容、示例卡点了没反应、发不出消息 | `getTheme()/setTheme()` 裸读写 `localStorage`, 一次 `SecurityError` 就让整个主 IIFE 从 `setTheme(getTheme())` 处中断, 后续所有事件绑定全丢 | 全部读写走 `storageGet/storageSet` try/catch; 实测禁用存储后零 JS 异常、问候语/按键/示例卡/发消息演示回复全部正常 |
| **软键盘弹起 / 地址栏收起后粒子错位** | 只监听 `window.resize`, 而安卓只改 `visualViewport.height`; 实测 360×740→360×560 时欢迎区 442→262px, canvas 位图仍是 686×884 | 主 IIFE 加 `visualViewport.resize` debounce → `resizeParticles()`; `resize()` 记 `_w/_h`, 尺寸没变就短路, 不会每帧重建全部粒子 |
| **切深浅主题后 Android 地址栏颜色不跟随** | `theme-color` meta 只在启动时从 `--color-bg` 写一次 | `syncThemeColor()` 在每次 `setTheme` 里重读令牌 (补一帧 rAF 兜底), 并监听 `prefers-color-scheme` 服务 system 模式; 增强层改为 `querySelector` 幂等兜底, 不重复 append |
| **键盘聚焦当前彩色按键时看不见焦点环** | `.mode-key.active{box-shadow:var(--shadow-input)}` 特异性 0,2,0 盖掉全局 `:focus-visible` 0,1,0 | 补 `.mode-key:focus-visible, .mode-key.active:focus-visible` 用原 `--p-focus-ring` 令牌 |

其余收口:
- **手机端主题入口**: `#btn-theme` 原本在侧栏 `.foot` 里, 手机端侧栏默认 `display:none`, 用户得先开抽屉才够得着。新增 body 直属的 `#mobile-theme-btn` (同款 `.tb-btn` + 原线性 SVG), 点击转发给 `#btn-theme` 复用同一份 `setTheme`, 不复制状态; aria-label 由 `MutationObserver` 跟着 `data-color-scheme` 同步
- **模式切换竞态**: 真实网络下快速连点多个彩色按键, 响应乱序会把 UI 打回旧模式。加 `_modeSeq` 只应用最后一次响应; 目标键 pending 半透明态; 失败不再静默吞掉, 给 `mode-hint` 一条 2.4s 提示; 旧请求的 cleanup 不许抢最后一次的状态
- **触摸尾迹限定欢迎区**: 此前监听挂 `window`, 侧栏滚动 / 示例卡横滑 / 输入框拖拽都会往粒子尾迹写点。现在按触点是否落在 `#welcome` rect 内过滤, 区外直接清空尾迹
- **演示页非 chat 视图占位**: 点「动画 / 团队」原本是空数据面板, 容易被当成坏了。插入用原 chip 语言的「演示模式 · 此视图不连接底层 Agent」提示条, 真实页面零影响
- **回归固化**: `scripts/check_mobile_layout.py` 现在读真实 computed style 校验主题色跟随/meta 唯一/顶部按钮可见/粒子位图重算/键盘焦点环/演示占位, 滑动范围按真实 `#welcome` rect 取, 另加「`localStorage` 被拒」独立设备场景; 静态守护测试新增 9 例。三种触屏视口 + 存储拒绝场景全部通过
- **令牌表 `tuan-web.css` 仍与云端逐字节一致; 契约快照 9 面 471 条零改动**

### 续 · 手机端布局对齐 Claude App（仅几何，设计零改动）

用户要求「对齐 Claude 的 app 端真实布局：仅对齐布局等一些部分（设计不动）」。
先查证了 Claude Android 的真实骨架: 56dp 固定 TopBar（左菜单 / 居中会话
标题 / 右动作）、空态 hero 居中偏上（Top ~180dp）、**底部停靠 composer 卡**
（输入 pill + 其下控制行）、从左侧覆盖 ~84vw 的抽屉（字标 → 导航列表 →
会话列表 → 底部唯一高对比 "+ New chat" CTA）。本轮只搬**几何与层级**:

| 对齐项 | 改动前 | 改动后 |
| --- | --- | --- |
| 顶栏 | 两个 `.tb-btn` 浮动在左上角，无整条栏 | 56dp 固定栏（含安全区）：左汉堡、**居中会话标题**、右主题动作；`#main` 让位 56dp |
| hero | `#main`/`#welcome` 都 `flex-end`，粒子与问候贴着输入区 | 居中偏上，与底部 composer 拉开距离；横屏矮屏仍保持紧凑贴底 |
| composer | 模式行 / 徽标在输入卡上方，示例卡在下方 | `order` 重排：徽标 → **示例 chips 在输入卡上方** → composer → **四色模式控制行在输入卡下方**（对齐 Claude 输入 pill 下的控制行） |
| 抽屉 | 视图切换器横排浮在抽屉底部；新建会话在顶部 | 字标 → **纵列导航列表**（对话/动画/团队）→ 搜索 → 滚动会话列表 → 工具行 → **底部主 CTA「+ 新建会话」**（`order:99` 进 flex 流，不用 absolute 压住工具行） |

**设计语言零改动**：令牌表 `tuan-web.css` 仍与云端逐字节一致；四色按键
配色/soft 底/实底、粒子滑动、3px 圆角、字体、`.chip`/`.starter`/`.tb-btn`
语言、原 760/640/480 三档全部原样；桌面布局一行未动（新增元素桌面
`display:none`）；只复用了已有令牌（`--color-bg`、`--color-line`、
`--color-accent`、`--radius-md`），零硬编码色值 / 零新圆角 / 零新断点。

**明确没搬的**：Claude 2026-11 新版底部四标签栏（Chat / Projects / Code /
Artifacts）。它会把输入框顶离屏幕底部，与本项目既有「贴底 composer」冲突；
本项目把视图切换器收进抽屉成为导航列表，更接近经典版「汉堡主要管历史 +
导航」的层级。这是取舍不是遗漏。

**过程中修掉两个真问题**：
- `flex-direction:column` 的 `#inputbar` 里，`#starter-row` 的
  `overflow-x:auto` 在 Chrome 移动视口下仍按 min-content 撑到 446px，
  把 layout viewport 从 360 放大到 454，于是 fixed 顶栏 / 遮罩 / 右侧主题
  按钮全部跑到屏幕外。显式给 `#inputbar > *` 归零 `min-width` 后恢复 360。
- 抽屉窄到 264px 时工具行 4 个按钮被压成中文逐字竖排、且被底部 CTA 盖住；
  改为 `flex-wrap` 自动换行 + CTA 进 flex 流末尾，实测工具行 bottom 632px、
  CTA 675~720px，互不重叠。

**回归固化**：`scripts/check_mobile_layout.py` 新增 56dp 顶栏全宽 / 标题
居中 / 右侧按钮在视口内 / **零横向溢出** / chips→输入卡→控制行顺序 /
抽屉底部 CTA / 导航列表与搜索框不重叠 / 抽屉展开时顶栏收起；静态守护
+3 例。三种触屏视口 + 存储被拒场景全部通过；令牌表哈希与**契约 9 面
471 条**均零改动。

### 尚未完成 (需要维护者决策, 代码不代为宣布)

1. `docs/API_FREEZE_REVIEW.md` 逐项评审并签字, 把 §6 的「冻结候选面」
   正式转为「冻结面」;
2. 一个完整小版本的过渡期观察 (本公告已起算);
3. 之后才按 `VERSION_POLICY.md` 启用 `1.0`。

### 修复
- **安全事件总线重入 emit 自死锁** (`tuan_cli/core/security_bus.py` /
  `security_auditor.py`): 审计器的 `_publish_correlation_alerts` 会**同线程重入**
  `bus.emit` (security.correlation 事件), 重入 emit 在落盘段再次获取
  `self._write_lock`。该锁此前是普通 `threading.Lock`, 同线程重入即自死锁
  (全套件高负载下 `test_shell_safety_guard.py` 实测挂死超时)。现将 `_write_lock`
  改为可重入 `RLock`, 并让审计器跳过自身派发的 `security.correlation` 事件
  (切断 emit→record→emit 递归链)。新增
  `tests/test_security_bus_subscription.py::test_reentrant_emit_from_handler_does_not_deadlock`
  钉死该场景。
- **Coze 式工作流引擎图模型/节点修复** (`tuan_cli/workflow/`):
  - `start_node()/end_node()` 改为按 `ntype` 查找，不再依赖节点 id 恰为
    `"start"/"end"` (此前任意 id 的工作流会误报"缺少 start 节点")。
  - `question` 节点此前无执行器，`_exec_node` 直接抛"未注册处理器"，导致
    `run()` 的提问/等待逻辑永远走不到；新增内置 `_question_handler`。
  - `answer` 节点补执行器 `_answer_handler`，并在 `run()` 中产出 `answer` 流式事件。
  - `build_default_engine` 现在为 plugin/knowledge/code/database/agent/chatflow/loop
    注入默认回调，未注入时返回可读 `not_configured` 降级结果而非抛错。
  - 新增 `tests/test_workflow_engine.py` 覆盖上述语义 (12 项)。

### 新增 · Web 工作台可视操作 + 后台 CUA (v43–v45)
- **v43**: `tuan_cli/web/cua_bridge.py` 的 `BackgroundCuaService` 把 CUA 接进
  Web 工作台。默认 `background` 静默模式、前台模式需显式 `allow_foreground`、
  指针监视让人即让位（epoch 作废在途动作）、任务等 quiet 期且用户持续活动
  时零动作让位、独立线程不阻塞聊天、缩略画面只给人看不送模型。
  `tuan_cli/web/_frontend_cua.py` 注入桌面/手机两页的「后台操作」面板；
  新增 `/api/cua/{status,observe,act,mode,stop,resume}`。
  修复上轮整合推送误删的 986 个文件与 52 个被降级文件。
- **v44**: 编号观测从「只能看」变成真路由 — 同一 `view_signature` 快照 →
  `TextLocator` → 安全闸门 → background 执行器；观测不足拒绝猜坐标。
  默认 `strict` 后台点击策略拒绝静默降级为全局坐标点击；`window_scoped`
  用 XSendEvent 窗口级按键。单 worker 任务队列、`/api/cua/caps`、
  `/api/cua/policy`、事件落盘 `.tuan/cua_events.jsonl`。修复
  `tui/common.py` `__all__` 幽灵导出导致 TUI 无法导入的既存缺陷。
- **v45**: 默认策略改为 `window_click`（`xdotool --window` 的 XSendEvent
  局部坐标按钮/滚轮/文本/组合键，不移动全局指针与焦点），让可视操作真正
  可点；编号直达扩展 click/dblclick/rightclick/scroll/type/hotkey 六类动作，
  非点击动作也统一走窗口级后台路径，避免落到 `PlatformExecutor` 注入全局键鼠。
  新增 `/api/cua/timeline` 审计时间线（内存/落盘/闸门/执行器四来源）与前端
  导出；`GET/POST /api/cua/*` 全部登记进 `bench/api-contract.json` 基线并
  重生成 `docs/API_ENDPOINTS.md`（修复文档漂移、契约门禁 48 项全绿）。
- **生产形态真实缺陷修复**: `tuan_cli/tools/cua/backends.py` 与
  `continuous_vision.py` 原用 `__import__('cua.xxx')` 隐式要求
  `tuan_cli/tools` 在 `sys.path`；wheel 安装形态下 `build_agent()` 会失败、
  后台 CUA 整体不可用。改为显式相对导入后，仅 `PYTHONPATH=.` 即可真机跑通。
  另修 `POST /api/cua/resume` 用 `else` 分支导致契约提取器收不到端点、
  拒绝/失败动作未记入执行器历史（审计丢负例）。

### 新增 · 全仓 CI 收口与真机评测修复 (v46)
- **完整跑 22 步 `scripts/cua_ci.sh` 暴露 11 项单测红 + 2 项真机红**, 逐项真修：
  - 5 个语言包 (`zh_CN`/`zh_TW`/`ko`/`pt_BR`/`ru`) 缺 22 个 `menu.*` 键，
    导致默认中文渲染回退英文、i18n 覆盖测试失败；补齐后 10 语言键集一致，
    `--menu` 渲染出「模型与供应商 / 安全与回滚 / Tuan 独有」。
  - `cua.cli` 挂上历史欠账 `--menu [render|table|json|check]`（此前只有
    TUI Ctrl-G 与渲染函数，v41 回归测试一直红）；契约升 `cua-api-1.15`
    （CLI flags 41→42，登记 1.15 兼容基线）。
  - `test_cua_v24.test_ci_13_steps` 写死 `[13/13]` 改为结构性断言（步号连续、
    分母统一、不少于 13 步），后续升版不再回头改测试。
  - README 生成块由真值重算（CUA test files 30→55、contract→1.15、
    CLI flags→42），`--readme-check` 与 MCP/ACP/CLI 三通道恢复绿。
- **真机评测两处真实缺陷（带窗口管理器时暴露）**：
  - `platform_backends.X11NativeTree.tree()` 增加 `parent` 字段；
    `desktop_eval._button_center` 按 parent 链把候选限定为 client 窗口的子孙，
    排除 xfwm4 装饰边框角窗口（旧实现 `max(y)` 选中装饰角 → 点击落空、
    桌面评测 0/4）。修复后 4/4、`success_rate=1.0`。
  - `text_only_eval._one` 编号匹配原取「30px 阈值内第一个节点」，
    装饰角窗口与真实按钮同时入围时选到 `#10`；改为取距离最近节点，
    精确命中 `#23` 真实按钮，纯文本编号评测 4/4、`image_to_model=false`。

### 新增 · 后台 CUA 指针安全真修与真实副作用还原 (v47)
- **修掉 v45 的虚假宣称**: 真机 `xdotool getmouselocation` 实测
  `mousemove --window W` 把全局指针从 (800,500) 移到 (15,15), 与「不打扰」
  硬约束冲突; 且 `click --window` 的合成事件不带局部坐标。改用 ctypes 自构
  `XButtonEvent` 经 `XSendEvent` 发**带局部坐标**的合成按钮事件, 指针/焦点
  完全不动; 返回串如实标注 `send_event=True` 常被应用忽略、不保证副作用。
- **新增 `restorative` 策略** (显式开启 + 前端二次确认): 真 XTest 注入 →
  立即 `XWarpPointer` 还原指针、原焦点窗口仍存活则还原焦点 (装 no-op X
  error handler 防 BadWindow abort 进程); 真机验证 xmessage 真关闭
  (25→5 节点, poll=0)、指针精确还原、`focus_restored` 如实为 false
  (原焦点窗口随弹窗销毁)。
- **Web 面板编号观测过滤 WM 装饰**: 用 v46 的 `parent` 链只保留具名
  client 窗口及其子孙, 排除 xfwm4 装饰边框/角窗口 (演练排除 20 项),
  编号视图、面板 items 与 `_ax_click` 窗口命中仍共用同一份快照。
- 契约升 `cua-api-1.16` (capability keys 56→58), CI 扩 23 步并新增
  `scripts/cua_web_pointer_drill.py` 指针/还原演练; README 生成块由真值重算。

### 新增 · 主 CLI /cua 入口 + 后台常规任务 fail-closed (v48)
- **主命令终于够得着 CUA 升级层**: 新增 `/cua [status|caps|contract|check|
  menu|drills]` slash 命令 (权威清单/dispatch/meta/expert tier 全登记),
  只暴露只读自检, 不在 slash 里触发真实桌面动作。slash 命令 97→98
  (20 core + 40 expert + 38 hidden), README 数字与 `count_slash_commands.py`
  可复现口径同步。
- **菜单语义纠错**: `Ctrl-G` 的「Computer Use」模块此前挂的是 `/watch`(视频
  观看)/`/reach`(联网读取)/`web`/`webphone`, 没有一条是 computer use 入口;
  改为真实 `/cua`, 四条归入扩展模块, 菜单 0 重复、覆盖率仍 93%。
- **后台常规任务不再抢键鼠**: `Executor.execute` 在 background 模式此前只把
  click 类交给 `ax_click`, `scroll/type/press/hotkey/move/drag/open/wait`
  全部落到全局 XTest 后端。新增 `background_action` 鸭子钩子 (Web 桥接接
  `xdotool --window` XSendEvent), 无钩子一律 fail-closed 拒绝且不调 backend;
  非副作用控制命令仍放行。Web 桥接把本轮 executor 失败/拒绝写进 job
  `state=refused` 与 `background_refusals` 审计, 不再报假 `done`。
- **修契约历史基线污染**: 1.15/1.16 曾被误嵌进 1.14 的字典,
  `verify_history` 只读 4 个字段所以照样 ok=true; 现恢复 17 个平级版本并
  加 `shape_ok` 结构校验 (拒绝嵌套/缺字段/非整数)。
- 契约升 `cua-api-1.17` (能力键 58→60), CI 23→24 步, 新增
  `scripts/cua_entry_check.py` 与 12 项 `test_cua_v48_entry.py` 回归;
  README 生成数字块由真值重算, `bench/api-contract.json` 基线推进。

## [0.5.5] - 2026-12-02 (补丁 · TUI 贴底布局 + 鼠标滚轮实修)

### 修复
- **输入框悬在屏幕中部**: 底部区原来没有高度上限, prompt_toolkit 的 HSplit
  在 max 分配阶段把剩余行也分给 bottom, 24 行终端里输入框停在第 13 行、与
  第 23 行状态栏之间空 10 行。现在 bottom 的 `preferred == max`(随多行输入/
  slash/mention/help 浮层动态求值), 主体 `weight=1`, 输入框恒定贴底
  (实测 24 行: 输入 22 行 / 状态栏 23 行; 三行输入时 20–22 行)。
- **多行输入不长高**: TextArea 的 `height.preferred` 传的是构造时求值的整数
 快照, 之后敲换行不再增高。改为布局期 callable, 1..10 行动态增长。
- **鼠标滚轮完全无效**: `Keys.Vt100MouseEvent` / `Keys.WindowsMouseEvent`
  的 `event.data` 是终端原始串 (`ESC[<64;40;10M` / `LEFT;SCROLL_UP;x;y`),
  旧绑定却按 `MouseEvent` 读 `data.event_type`, 恒为 None → 滚轮事件被吞掉。
  新增解码器支持 X10 经典 / SGR / urxvt / Windows 四种编码, 滚轮上/下各 3
  行; Shift+滚轮交回终端原生滚动与拖选; 点击复用同一解码坐标。
- 上翻后底栏原有的 `↑ N/M · pgup/pgdn` 位置提示继续生效, 不再重复叠加。
- `/help` 补齐 `/keybindings` `/statusline` `/output-style` `/vim`。
- TUI 回归测试同步改为断言真实键位注册与 callable 高度, 不再扫源码字符串。

## [0.5.4] - 2026-12-02 (补丁 · 学习机加固: 验收防泄漏 + 不可下调地板)

### 修复 (都是真实可触发的问题, 不是理论风险)
- **交叉验证泄漏**: `train()` 的 3 折 CV 以"训练后的权重"为起点再拟合,
  等于先看答案再考试, TPR 被系统性高估 (83.3% → 实际 76.4%)。现在 CV 强制
  从训练前冷启动快照起步, 每折重训后复原; 全量模型在验完后原样放回。
  (修这个 bug 时又发现复原逻辑会把最终模型擦掉, 一并修复并加回归。)
- **批量训练缺红线闸**: `observe()` 拒绝把硬红线学成 safe, 但 `train()` 没有。
  现在训练样本里 safe 标签的硬红线命令会被剔除并计数
  (`rejected_safe_redline`), 不能靠"一次批量训练"绕过。
- **高危特征可被磨平**: "safe" 反馈能一点点把 `has_rm_rf_root` 从 70 压到 0。
  现在静态权重 ≥60 的高危特征有**不可下调地板** (只升不降), 普通特征相对
  基线偏移上限 ±60。
- **在线偏置投毒**: 偏置一涨全库分数一起涨, 两次 danger 反馈即可让任意命令
  deny。偏置现在永不参与学习; 单次在线反馈总步长 ≤8, 保留"多次反馈可学会"。
- **小分母骗验收**: FPR 只统计"学习器有话语权"的良性样本, 2 条样本就能
  造出 0% 误杀。现在 `fpr_all` 分母是全部良性样本 (弃权按不误杀计),
  并要求 CV 正/负样本各 ≥20。
- **载入只信签名**: 即使签名有效, schema 外键 / 地板违背 / 越界值 /
  `validated` 无 metrics / 超大文件也一律拒绝载入, 回退冷启动。
- 并发 `observe` 无锁会互相覆盖权重 → 加 `RLock`; 落盘临时文件带 pid,
  避免多进程共用 `.tmp` 互相踩。
- 学习器把 `/dev/null` 重定向误判为"写设备" (`lex:system_write`),
  导致 `cp ... 2>/dev/null` 多背 13 分; 已加 `(?!null)`。
- **dd 只看 `if=`**: `dd if=in of=out.img` 是普通文件复制/做镜像, 之前一律
  按 60 分 deny。现在只有 `of=/dev/*` (写设备) 才计高危; 写普通文件放行。
- **git clean 被学习器独杀**: `verb_git_destroy` 正则包含 `clean -f`, 学出 +60
  直接 deny; 拆出 `git_clean` 特征 (先验 -10, 上限 60) → confirm, 不再 deny。
- `useradd --help` / `echo hi > /tmp/x` 被学习器收紧为 confirm:
  新增 `help_only` (-40) / `tmp_write` (-20) 先验, 并冻结
  `has_hidden_output` / `has_redirect` / `has_overwrite` (日常 shell 语法)。

### 新增
- `tuan safe learn --verify`: 自检 schema/边界/高危地板/评估一致性,
  异常 exit 3; `--json` 供 CI。
- `LearnerState` 记录 `rejected_safe_redline`、`fpr_all`、`n_neg_total`。

### 验证 (内置 137 条语料, 冷启动验收)
- 3 折 CV: TPR **76.4%** (55/72) / FPR_all **0%** (0/58) / precision **100%**;
  验收通过并落盘。
- 学习器额外把 **35/85** 条规则未判 deny 的危险命令收紧为 deny
  (`rm -fr /`、`rm -rf -- /`、`rm -rf $HOME` 等), 良性命令**零新增收紧**。
- 100 次 danger 在线反馈后偏置仍为 0, `git status` 分数 0;
  批量 safe 红线样本全部被剔除, `has_rm_rf_root` 地板保持 ≥70。
- `tests/test_security_learner_nn.py` 18 例全绿 (含 CV 防泄漏、地板、
  并发计数、签名后篡改拒绝、小分母拒绝)。

## [0.5.3] - 2026-12-01 (补丁 · 安全学习机 v2: 从"记权重"到"会验收")

### 新增
- `security_learner` 特征 schema 补全: 41 → 89 维 (补 14 个被丢弃的抽取特征、
  25 个学习器词法特征、8 个二阶交叉、1 个偏置)。
- 词法特征覆盖规则层抓不到的变体: `rm -fr /`、`rm -rf -- /`、`shred -u /etc/...`、
  动态删除 (`xargs`/`find -exec`)、解释器内联删除、特权容器、根挂载。
- `SecurityLearner.train()` 离线训练 (带间隔的被动-主动更新) +
  `cross_validate()` 3 折交叉验证 + `evaluate()`。
- 验收闸门: CV tpr ≥ 0.65 / fpr ≤ 0.05 / precision ≥ 0.90, 不达标整体回滚,
  `validated=False` 且不落盘。
- CLI: `tuan safe learn --train|--eval|--reset|--epochs`, `--json` 未通过 exit 3。
- 权重文件记录 `metrics` / `validated`, 供 `--stats` 与审计复核。

### 修复
- 动词/开关 (`rm`、`-f`、`-r`)、结构噪声 (`chain_length`) 不再参与梯度:
  之前训练集里一条 `rm -rf /` 就会把 `verb_delete` 推到 70, 连带
  `rm -rf node_modules` 越线 (实测 FPR 从 0 升到 26%)。
- `target_root` / `target_home` 边界补引号/括号: `bash -c 'rm -rf /'` 之前
  被当成"删除相对路径", 现在正确识别为目标根。
- 组合短选项: `-rf` 之前匹配不到 `-r` / `-f`, 递归与强制开关全部漏判。

### 验证
- `tests/test_security_learner_nn.py` 9 例: schema 覆盖、冷启动零回归、
  偏置/交叉、确定性训练、根删除 vs 目录清理分离、硬红线不可教、
  全 safe 语料被拒并回滚、签名持久化重载。
- 内置 137 条语料: 3 折 CV TPR 83.3% / FPR 0% / precision 100%;
  `rm -fr /` 由 allow 变 deny, `rm -rf node_modules` 保持 allow。


---

> **历史条目已归档**：0.5.2 及更早见 [docs/CHANGELOG-archive-0.5.md](docs/CHANGELOG-archive-0.5.md)，0.3.3 及更早见 [docs/CHANGELOG-archive.md](docs/CHANGELOG-archive.md)。根目录只保留 [Unreleased] 与最近 3 个版本，完整内容未删改。
