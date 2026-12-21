# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## 版本策略 (Version Policy)
- **一月一大更新**: 主版本号 `+0.1` (如 0.3.x → 0.4.0), 承载新模块/架构级改动。
- **每周一小更新**: 补丁号 `+0.0.1` (如 0.3.1 → 0.3.2), 承载修复/小功能/依赖治理。

## [Unreleased] (B 线深挖 · B3/B5/B6/B8/B9/B10 真实缺口补齐 + Web 工作台回归)

### 2026-12-13 · 集成修复：--max-cost NameError + API 契约/文档数字重算

- **回归（真实缺陷）**：`cmd_agents` 末尾预算摘要仍引用已被统一入口删除的局部
  `max_cost`，导致每次 `tuan run` 抛 `NameError`（headless/e2e 4 例失败）。
  改为从 `apply_run_limits()` 返回值取本次生效上限；`test_cli_e2e` /
  `test_headless_parity` 恢复。
- **API 契约基线推进**：`python scripts/api_contract.py --update` 记录
  `cli_surface.subcommands: + ultrareview`（708→709，只增不改），
  `test_api_contract*` / `mobile_preview` / `web_frontend_polish` /
  `web_launcher` 快照恢复。
- **文档数字重算**：`readme_numbers.py --write` 把核心子命令 93→94
  （含嵌套 461→467）；9 个 README（含 8 个翻译）中的 `93` 断言同步为 `94`，
  `verify_doc_numbers.py` 全部一致，`day1_verify` 48 PASS / 0 FAIL。

### 2026-12-13 · B7 plugin_owner_wildcard：marketplace 来源策略（owner 通配）

- **新模块 `ecosystem/marketplace_policy.py`**：`plugins.blockedMarketplaces`
  （黑名单，优先）与 `plugins.strictKnownMarketplaces`（非空白名单）；模式支持
  `owner` / `owner/*` / `owner/repo` / `github:owner/repo` / `*`，大小写不敏感并
  规范化 `github:` 前缀与 `.git` 后缀；`owner` 与 `owner/*` 同义。
- **接线**：`tuan plugin marketplace add` 安装前对 marketplace owner 与每个
  github 条目 repo 逐一裁决；策略读取失败 fail-closed（退出码 2），
  `validate` 子命令不受影响（没有安装动作）。
- **账本**：catalog `plugin_owner_wildcard` GAP→PARTIAL，gap 24→23 /
  partial 11→12；23 个历史回归文件的冻结计数、gap_queue `by_wave`
  （B7 6→5）与 `module_depth.claimed` 67→68 同步重算，三表相加与自洽断言不变。
- **回归**：`tests/test_marketplace_policy.py` 11 项（通配语义 / blocked 优先 /
  strict 白名单 / 配置类型容错 / CLI 拒绝 / fail-closed / validate 不受影响）。
- **深度探针**：新增 `probe_marketplace_owner_wildcard`（12 条真跑，含 CLI
  门控）并计入 `module_depth_audit` —— 非 gap 模块的运行时探针 **0→1**
  （`runtime_verified_pct` 0.0%→1.5%）；新增 `probe_cost_budget`（11 条真跑）
  计入 `gap_probe_audit`（6→7 全绿）。`gap_probe_audit` 现只核销 gap 模块与
  非 catalog 子探针，已翻 partial 的模块交给 `module_depth_audit`，两表不重叠。

### 2026-12-13 · B3 hook_events_extended：FileChanged 真实派发点（工具写文件成功）

- **真实缺口（已复现）**：`FileChanged` 此前只有通知通道、被登记为「本地无对应
  生命周期（无文件监视器）」，配置了 hook 也永远 0 次触发。CC 的语义是
  「Claude 改动了文件」—— Tuan 的 `write_file` / `edit_file` 成功路径就是等价点。
- **接线**：`tools/base.py::_exec_and_record` 在工具成功且输出前缀为
  `已写入 ` / `已修改 ` 时派发 `FileChanged`（`file_path` / `change_type` /
  `tool_name`）；被安全扫描拒绝或匹配失败的写入**不派发**（handler 用字符串
  返回失败、不抛异常，必须按成功前缀判定）。
- **账本**：`NO_LOCAL_LIFECYCLE` 4→3、`LIFECYCLE_WIRED_EVENTS` 15→16、
  `coverage().wired` 29→30；`not_wired` 仍为 0，三表相加仍等于 33。
- **回归**：`tests/test_b3xiii_lifecycle.py::TestFileChanged`（write/edit 真跑
  子进程 hook + 拒绝不派发）、`module_probes.probe_hook_lifecycle_triggers`
  真写文件核销（gap_probe_audit 6/6 绿）；剩余硬理由（CC 事件面演进、
  ConfigChange post-hoc、Elicitation 语义差异、另外 3 个事件本地不适用）
  不变，仍如实标 GAP。

### 2026-12-13 · B9 cost_budget 补口：会话级 --max-cost 不再落盘 + `tuan models budget`

- **真实缺陷（已复现）**：`cmd_chat` / `cmd_agents` 把 `--max-cost`（以及
  cmd_chat 的 `--max-turns`）通过 `Config.set_user` 写进 `~/.tuan/config.yaml`
  —— 一次 `tuan run --max-cost 0.5` 会把用户的全局预算永久改成 $0.50，
  之后所有会话被静默限流。现统一走 `cli/_limits.apply_run_limits` →
  `Config.set_runtime`（仅内存、不写盘、不派发 ConfigChange）。
- **`tuan models budget [<USD>|off]`（新）**：持久上限的管理面 —— 无参显示
  当前上限与生效点；`<USD>` 显式写入用户配置（之后所有会话生效）；
  `off`/`0` 取消。与 `--max-cost` 的「仅本次」语义明确分离。
- **回归**：`tests/test_budget_hard_cap.py` 10 项（set_runtime 不落盘 /
  set_user 仍落盘对照 / 会话级覆盖不写用户配置 / models budget
  set/show/off/非法值 / `should_auto_isolate` 读 `kernel.get('config')` /
  配置关闭时脚本不进隔离分支）；`tests/test_shell_safety_guard.py` 63 项
  全绿（含此前的 MagicMock-kernel 沙箱回落用例）。

### 2026-12-13 · B9 cost_budget：--max-budget-usd 别名 (Claude Code 同名参数)

- **`--max-budget-usd` 作为 `--max-cost` 的同 dest 别名**：在三个注册点
  （`parser.py` / `parser_commands.py` / `subcommands/core_runtime.py`）把
  CC 的预算参数名直接接入既有硬上限，CC 用户迁移 `tuan run --max-budget-usd 0.5`
  直接可用且不破坏既有 `--max-cost` 语义（同 dest，后出现的覆盖先出现的，
  符合 argparse 别名语义）。
- 测试：`tests/test_cmd_run_flags.py` 新增 3 项（别名解析 / 后出现覆盖 /
  默认 0.0），共 6 项全绿。

### 2026-12-13 · B10 statusline：会话上下文注入 (Claude Code statusLine JSON)

- **`statusLine` stdin JSON 契约（对齐 Claude Code）**：`RenderMixin._statusline_segment()`
  现在把会话上下文以 JSON 经 **stdin** 传给自定义 statusline 命令（`input=$(cat)`/`jq`
  可直接解析），JSON 为 CC 同款**嵌套**结构 `hook_event_name`/`model.id`/
  `model.display_name`/`cwd`/`workspace.current_dir`/`workspace.project_dir`/
  `cost.total_cost_usd`/`context_window.total_input_tokens`/`context_window_size`/
  `used_percentage`/`remaining_percentage`（tuan 扩展 `turns`），并注入
  `COLUMNS`/`LINES` 终端尺寸（CC 用于 max_width=COLUMNS-4 裁剪）；
  `_statusline_context()` 构建上下文，字段取不到时安全降级（不写键、不阻塞渲染）。
- 测试：`tests/test_tui_statusline.py` 新增 5 项（无 agent 基础上下文 / model-cost-turns
  字段 / context 占比 / cost 异常降级 / 子进程从 stdin 读到嵌套 JSON），共 14 项全绿。

### 2026-12-13 · B10 statusline：stdout 契约对齐（多行取末行 + ANSI 感知宽度裁剪）

- **CC statusLine 输出契约修正**：CC 文档明确 statusLine 命令输出**不是**
  `type:"text"`/`segments` 结构化 JSON（此前误记，已修正）——真实契约是「每个 echo
  显示一行 + ANSI 颜色 + OSC 8 超链接」。`_statusline_segment()` 现在经
  `_sl_pick_line` 取**最后一行**（tuan 底栏单行布局，命令最终状态通常在其上），
  再经 `_sl_ansi_aware_clip` 按**显示宽度**裁剪：
  - `_SL_ESC_RE` 识别 CSI（颜色/SGR）+ OSC（超链接，BEL/ST 结尾）序列，**整体保留
    不计宽**，绝不切断转义导致颜色/链接损坏；
  - CJK/全角字符记 2 列（`_sl_char_width`），按显示宽度而非字符数截断。
- 测试：`tests/test_tui_statusline.py` 新增 8 项（多行取末行 / 单行 / 空 /
  保留 ANSI 颜色 / 保留 OSC 8 链接 / 不切断转义 / CJK 宽度 / 不截断），
  共 22 项全绿。

### 2026-12-13 · B10 statusline：statusLine.padding 配置（左右留白）

- **CC `statusLine.padding` 对齐**：CC 配置形如
  `{"statusLine": {"type":"command","command":"...","padding":2}}`，`padding` 是状态行
  文字与屏幕边缘之间的空白列数（左右对称）。此前 tuan 只有裸命令字符串、无任何留白。
  - `tuan_cli/ui/prefs.py`：新增 `statusline_padding()` / `set_statusline_padding()`，
    持久化到 `config.yaml` 的 `ui.statusline_padding`，默认 `0`，负数钳到 `0`；
    `reset_for_tests()` 一并清理缓存。
  - `tuan_cli/tui/render.py`：新增 `_sl_pad_segment(segment, padding)` 纯函数（左右对称
    填充，负值/空段安全），`_render_footer()` 消费点对 statusline 片段应用；裁剪预算
    随之收窄为 `_SL_MAX_WIDTH - 2*padding`（对齐 CC 可用宽度 `COLUMNS - 4 - 2*padding`），
    使填充后的整行不超出底栏显示宽度。
- 测试：`tests/test_tui_statusline.py` 新增 8 项（prefs 默认 0 / 读写 / 负数钳位 /
  持久化；`_sl_pad_segment` 填充 / 默认 0 / 负数钳位 / 空段），共 30 项全绿。
- 矩阵：`statusline` 仍为 `STATUS_GAP`（`refreshInterval`、`hideVimModeIndicator`、
  估算型 `used_percentage` 仍缺），`gap: 25` / `aligned: 46` 快照未动。

### 2026-12-13 · B10 statusline：statusLine.refreshInterval（可配置刷新间隔）

- **CC `statusLine.refreshInterval` 对齐**：CC 文档「The minimum is 1」——每 N 秒
  重跑命令（最小 1s），叠加在事件驱动更新之上；当前 tuan 固定 15s 缓存、无配置。
  - `tuan_cli/ui/prefs.py`：新增 `statusline_refresh()` / `set_statusline_refresh()`，
    持久化到 `config.yaml` 的 `ui.statusline_refresh`，默认 `15`，最小钳到 `1`；
    `reset_for_tests()` 一并清理缓存。
  - `tuan_cli/tui/render.py`：`_statusline_segment()` 的刷新预算 `_sl_next` 由
    固定 `15.0` 改为 `prefs.statusline_refresh()`（tuan 无 CC 的事件通道，用可配置
    轮询近似 CC 的 event-driven + timer 组合，行为向后兼容默认 15s）。
  - `tuan_cli/cli/cmd_slash.py`：`/statusline refresh <N>` 子命令设置间隔，
    `/statusline padding <N>` 子命令设置留白，无参显示当前 command/padding/refresh。
- **契约纠偏**：核实 CC 官方 statusline 文档——`statusLine` 是**单个配置对象**
  `{type, command, padding, refreshInterval, hideVimModeIndicator}`，多行来自**单命令
  多行输出**（each echo displays as a separate row）而非多命令叠加。此前 note 把
  「多命令组合」列为剩余缺口是**假想缺口**，已据实修正。
- 测试：`tests/test_tui_statusline.py` 新增 6 项（prefs 默认 15 / 读写 / 0 钳 1 /
  负钳 1 / 持久化；`_sl_next` 由 refreshInterval 驱动），共 36 项全绿。
- 矩阵：`statusline` 仍为 `STATUS_GAP`（`hideVimModeIndicator`、估算型
  `used_percentage`、部分 CC 数据字段未注入仍缺），`gap: 25` / `aligned: 46`
  快照未动。

### 2026-12-13 · B9 agent_sdk：可嵌入公开 Python Agent SDK 门面

- **`tuan_cli.sdk`（新）**：对标 Claude Code Agent SDK `query()` 的**进程内**
  等价面。`SdkAgent`/`SdkConfig` 经 `app.build_kernel` + `create_agent` 装配真实
  agent（复用 ReAct 循环/上下文压缩/Goal-Plan-YOLO），`run()` 返回
  `SdkResult`（`text`/`events`/`usage`/`turn_count`/`context_stats`/`resilience`/
  `warnings`），事件流来自 `Agent.run(on_token/on_tool/on_tool_result/on_error)`
  真实回调面（`SdkEvent`：assistant/tool_use/tool_result/error/user/system）。
- **回调式 hooks（新通道）**：`HookManager.register_inproc(event, matcher, fn)`
  （含 `@mgr.register_inproc("Event")` 装饰器形态）、`unregister_inproc`/
  `clear_inproc`/`inproc_hooks`。进程内回调与配置驱动的外部脚本 hook **共用**
  `_exec` 分派与 `_exit_gate` exit-code-2 真值表裁决（fail-closed 语义一致），
  非模拟；`_exec_inproc` 统一处理 dict/str/None 返回与回调异常闭合。
  SDK 的 `hooks` 条目挂在**真实** `agent.ctx.hooks`（bare/safe_mode 下
  create_agent 不注入时由 SDK 自行装配并留痕来源）。
- **permissions 真实注入**：`permission_mode`（default/bypassPermissions/
  acceptEdits/plan）+ `confirm` 回调直达 `create_agent(confirm=...)` 权限闸门；
  `allowed_tools` 作用域白名单接入 `ctx.allowed_tools`；默认 fail-closed。
- **`kernel_patch` 扩展点**：build_kernel 后、create_agent 前回调（模型替换/
  配置调整），供测试与高级嵌入方使用。
- 测试：`tests/test_sdk_agent.py` 17 项（事件流/error/permissions 三态/hook
  阻断与故障闭合/bare 自行装配/cancel-close 代理/register_inproc 单测 6 项）。

### 2026-12-13 · 全模块迭代：委派守卫 Windows 链路 + 调度/成本/知识库/会话健壮性

- **`tuan cron panel [--json]`（新）**：只读统一后台面板 —— cron 守护/任务
  （排期、上次/下次执行、是否到期）+ 后台 agent 作业（状态/PID 存活/心跳可疑）。
  数据层 `cron/panel.py` 支持注入时钟、坏数据逐条隔离；不改任何任务状态。
- **`CronSchedule.next_fire()`（新）+ `last_fire()` 跳表重写**：年度表达式
  `last_fire` 从 ~430ms 降到 ~0.32ms（**1345×**），`CronStore.due()` 每个 tick
  的调度开销同步下降；`next_fire` 为面板提供「下次执行」。跳表结果与逐分钟
  暴力实现做差分测试锁定等价性。
- **`tuan cost budget` 双口径**：有 `kind=usage` 记录时用真实费用求和
  （`cost_basis=usage`），没有才退回「每决策 $0.01」估算并如实标注；
  JSON 新增 `cost_basis` / `usage_cost_usd` / `usage_tokens` / `daily_cost_usd`，
  月底预测天数改用 `calendar.monthrange`（不再固定 30 天）。
- **`IpcClient` 启动失败闭合**：子进程「启动即退出」立即失败（带 rc 与脱敏后的
  stderr 尾部），并常驻排空 stderr 防管道缓冲死锁；旧实现崩溃引擎要干等
  60s×3 重试并把整套件拖过超时线。
- **安全评分热路径 30×**（`ext/safety_score.py`）：模式库 513 条 CRITICAL 超过
  `re` 的 512 条内部缓存上限，旧实现每条 shell 命令重新编译 600+ 条模式
  （实测 **350ms/命令**，200 次评分 70s）；改为模块级编译缓存后 **11.5ms/命令**
  （200 次 2.3s，**30.6×**），判定结果由回归锁定不变。
- **安全学习者训练 5.5×**（`core/security_learner.py`）：训练时同一条命令跨
  epoch/fold 被反复向量化（186 样本 ≈ 4.7 万次 × ~0.8ms）；`_vectorize` 增加
  有界命令→向量缓存（返回副本，schema 不变故无需失效），单次训练
  **14.3s → 2.6s**，CV 结果不变（TPR 1.0 / FPR 0.0）；该文件 21 例测试从
  触发 120s 超时中止整套件变为 3.5 分钟全过。
- **委派守卫 Windows 六处修复**（`guard/`）：`_pid_alive` 捕获 WinError 87
  （旧实现让异常逃逸 → `guard_env` 静默退化为不注入任何 guard 环境）；
  `guard_dir()` 改用 `tempfile.gettempdir()`（`Path("/tmp")` 与 Git Bash 的
  `/tmp` 不是同一目录）；包装器注入 `PYTHONPATH`（任意 cwd 可 `-m tuan_cli`）；
  `.exe` 后缀识别为 bash（内联脚本交给 BASH_ENV 逐条裁决）；包装器裁决用
  用户输入的命令名而非解析后的绝对路径（否则所有 PATH 工具被判
  E-UNREVIEWED-EXEC）；shim 清理自己的临时文件时不再触发一次假拒绝；
  broker `allow_path` 与客户端默认目录对齐并做 `normcase`（盘符大小写）。
- **知识库/RAG**：`ApiEmbedding` 按 `batch_size` 分片请求（端点 input 上限），
  按 `index` 还原顺序并校验条数；`KnowledgeBase.retrieve()` 在嵌入端点不可用时
  降级为空结果而不是把异常抛进对话主流程。
- **审计脱敏**：敏感键下的容器整棵子树打码（`{"password": {"value": "..."}}`
  旧实现内层键不敏感会漏明文），保留结构便于排障；HTML 报告的标题/事件类型/
  payload 全部 HTML 转义（旧实现原样拼接，审计载荷里的 `<script>` 会在浏览器
  打开报告时执行 —— 存储型 XSS）。
- **会话/索引/视觉**：`SessionStore.fork()` 不再创建 `sessions/sessions` 空目录；
  会话文件在列举与读取之间被删除时容错；`FastFileIndex` 对坏缓存（合法 JSON
  但非对象）、只读缓存目录、workspace 外路径全部安全降级；图片编码先 `stat`
  再读（旧实现先整文件读入再判大小）。
- **`tuan gh` / 媒体客户端**：`gh` 子进程输出用 `errors="replace"` 解码
  （中文 Windows 的 GBK 提示不再抛 UnicodeDecodeError）；`build_argv` 在
  Windows 剥掉 `shlex` 保留的外层引号（否则 gh 收到字面引号）；扩散客户端
  multipart 结束分隔符去掉多余的 CRLF（严格解析器会看到一个空 part）。
- **TUI 渲染**：渲染上下文取 cwd 失败时不再 `except Exception: pass`，改为
  debug 留痕（安全链「禁止静默吞异常」扫描恢复通过）。
- **测试**：新增 `test_ipc_client_robustness.py` / `test_cron_panel.py` /
  `test_cron_schedule_jump.py` / `test_knowledge_embeddings.py` /
  `test_session_store_fork.py` / `test_safety_score_cache.py` /
  `test_audit_report_html.py` / `test_diffusion_client_helpers.py`，并扩充
  audit/vision/guard/gh/fast-index 回归。**全量套件按 8 个分片串行跑完 578 个
  测试文件：10,902 passed / 49 skipped / 0 failed**（单进程整跑会被环境里的
  共享状态写入与 worker 崩溃打断，分片跑法同时消除了这两类干扰）。

### 2026-12-12 · B9 otel_metrics 收尾：标准 OTel exporter 接线 + 可达性

- **`tuan telemetry otlp --endpoint` 改走真实 `OtlpTransport`**
  （`ports/telemetry/otel.py`）：此前用 `cmd_telemetry.py` 内联 `_HttpTransport`，
  其 payload **缺 `traceId`/`spanId`/`parentSpanId`**（不是标准 OTLP span 结构），
  且不可复用、不可测试。现切到 `OtlpTransport` —— 真实 opentelemetry SDK 或
  零依赖 urllib OTLP/HTTP 回退，事件→OTLP span 携带完整 trace/span/parent id。
- **新增 `--metrics` 分支**：`tuan telemetry otlp --metrics` 把进程内计数器
  （`record_counter`）导出为 OTLP Metrics（`Sum`，`build_otlp_metrics_payload`），
  复用 `OtlpTransport.send_metrics()`（SDK meter 或 `_post_json` 回退）。
- **`ports/telemetry/__init__.py` 导出全部 OTel API**：`OtlpTransport`、
  `build_otlp_traces_payload` / `build_otlp_metrics_payload`、`otel_available`、
  `record_span` / `end_span`、`record_counter` / `snapshot_counters` /
  `reset_counters` —— 此前这些仅存在于 `otel.py` 模块内，**外部不可达**
  （`import` 不到），现已成为 `tuan_cli.ports.telemetry` 公共接口。
- **诚实边界（保持 partial）**：span/metric 采集是本地便捷层，未按 CC 语义把
  每次 Agent 循环 / 工具调用 / 模型请求映射成统一 OTel span 树并逐模型聚合
  metric；导出默认关闭（需显式 `--endpoint` / `--metrics`），无自动导出调度。
- **测试**：`tests/test_ports_telemetry.py` 新增 8 项（payload 结构 / 批次同
  trace / 失败落盘 / 采样丢弃 / 计数器 / span 栈嵌套 / 可达性）；
  `tests/test_cmd_telemetry.py` 新增 4 项（--endpoint 用真实 transport 的
  文本与 JSON 断言、--metrics 文本与 JSON 分支）。

### 2026-12-12 · B9 safety_event_otel 收尾：安全事件标准 OTel schema 导出

- **`ports/telemetry/safety_events.py` (`SafetyEventExporter`)**：对标 CC 的
  `claude_code.safety_event` / `tool_decision` 结构化 OTel 事件。
  - `CorrelationAlert` 聚合告警 → `claude_code.safety_event`（alert_kind /
    fingerprint / module / action / severity / count / sessions / message）。
  - `AuditRecord` 审计决策 → `tool_decision`（module / action / severity /
    input_summary / reasons / seq / record_hash / session_id）。
  - 字段映射容忍缺属性对象（`_attr`），输入摘要/消息截断到 500 字符。
- **接入真实审计链**（`security_auditor.py`）：`record()` 的决策与
  `_publish_correlation_alerts()` 的聚合告警都喂给全局导出器 —— **纯观测，
  绝不反作用于裁决**，与 `audit_correlation` 的既有约束一致。
- **零遥测默认**（本地零遥测优先）：未启用时 `record_*_globally` 立即返回
  None，零缓冲零开销；`export()` 无 transport 为 no-op。显式启用走
  `TUAN_SAFETY_OTEL` 环境变量或 `init_global_exporter(transport=...)`。
- **导出契约**：同步 `send(events)` / 异步 `async send(events)` / 落盘
  `save_to_disk(events)` 三种 transport 都兼容；transport 失败时**保留缓冲**
  不丢数据（下次导出重试）；有界缓冲（默认 500，溢出丢弃最旧并计数）。
- **测试**：`tests/test_safety_event_otel.py` 新增 14 项（序列化映射/截断/
  非告警对象返回 None/零遥测默认/启用缓冲/三种 transport 契约/失败保缓冲/
  有界丢弃/真实审计链接线启停）。

### 2026-12-12 · B9 cost_budget 收尾：status line 本会话花费段

- **status line cost 段 (`tuan_cli/tui/render.py` `_cost_right_hint`)**：
  底栏右端在 `N% context left` 之前渲染 `$X.XX` 本会话累计花费，与 Claude Code
  status line cost 对齐。数据源复用 `agent._estimate_total_cost()`，与
  `/cost`、ReAct 内联预算、`loop_driver` 费用安全网**同源**——底栏显示值、
  `/cost` 报告、硬上限判断三者一致，避免出现「底栏说 $1 但预算没扣」的不一致。
- **降级契约**：无 agent / usage 为 0 / 估算抛异常时**静默隐藏该段**，绝不
  渲染误导性的 `$0.00`，也绝不掀翻底栏（fail-closed 于「不显示」，而非崩溃）。
  金额格式：≥$0.01 用两位小数，更小值补到四位避免 `$0.00` 误导；`·` 分隔符
  与 context 提示共用右缘布局，窄屏放不下时整体裁剪不溢出。
- **诚实边界**：CLI 参数名为 `--max-cost` 而非 CC 的 `--max-budget-usd`
  （功能等价、参数名不同，未擅自改名）；预算基于模型定价表**估算** USD，
  非 CC 按 provider 实际账单结算金额累计。两者均如实登记在 catalog note。
- **测试**：`tests/test_tui_footer_vitals.py` 新增 6 项（显示/隐藏零成本/
  估算异常降级/无 agent 隐藏/窄屏不溢出/次序在 context 之前）。

### 2026-12-12 · 自研本地推理后端：不依赖 ComfyUI 的 ComfyUI 式后端

- **新增 `tuan_cli/local/`**：用 Python + ONNX Runtime + PyTorch 独立实现
  ComfyUI 式后端，不调用、不复制 ComfyUI（GPL-3.0）代码：
  - `model_management.py`：设备/精度/ORT provider/显存/依赖探测（状态接口
    走 `importlib.metadata`，首次调用从 42s 降到 ~1s）；
  - `latent_formats.py`：SD1.5 / SDXL / SD3 / Flux latent 通道与缩放、空 latent、
    预览；
  - `samplers.py`：normal/karras/exponential/beta/ddim_uniform 调度 +
    Euler/Euler-a/Heun/DDIM/DPM++ 2M/LMS + CFG；
  - `conditions.py`：conditioning 拼接/混合/平均/区域/时间步；
  - `onnx_backend.py`：模型清单、ORT 会话、CLIP/Simple tokenizer、文本编码、
    epsilon/v_prediction/flow→x0 去噪、VAE 编解码、t2i/i2i；
  - `nodes_local.py`：数据流图节点（模型扫描/加载、CLIP 编码、空 latent、
    KSampler、VAE 编解码、文生图、图生图、逐帧文生图、逐帧重绘）。
- **模型清单 `tuan-onnx-diffusion/v1`**：JSON 描述 text_encoder/unet/vae_decoder/
  vae_encoder/tokenizer/latent 格式/prediction_type/timestep_mode/sigma；
  支持显式清单与「标准三件套 ONNX」自动识别。示例见
  `examples/local_model_manifest.json`，文档见 `docs/LOCAL-BACKEND.md`。
- **Web 工作台**：新增 10+ 个本地节点调色板/检查器、顶部本地运行时状态、
  本地模型下拉（选中自动填入 `model_path`）；预置图
  `local_onnx_t2i` / `local_sd_chain` / `local_t2v_frames` / `local_v2v_frames`。
- **服务端 API**：`/api/local/status`、`/api/local/models`、`/api/local/model`、
  `/api/local/model/register`、`/api/local/unload`。
- **本地视频链路**：`local_frames_t2i`（多提示词逐帧出图）→ `video_from_frames`
  → `video_save`；`local_frames_i2i`（视频抽帧 → 逐帧重绘）→ 合成 mp4。
- **执行引擎对齐 ComfyUI**：`GraphRunner` 新增 `bypass`（透传首个非空输入）/
  `mute`（跳过并向下游传播 SKIPPED）/ `targets`（只跑目标及全部上游 =
  "运行到此节点"）；节点/日志新增 `bypassed` 字段。`/api/graph/run` 与
  `/api/graph/submit` 接受 `targets`。
- **前端编辑器**：节点搜索、撤销/重做（Ctrl+Z / Ctrl+Shift+Z / Ctrl+Y）、
  复制/粘贴（Ctrl+C / Ctrl+V）、多选（Shift/Ctrl 点选、Ctrl+A、Delete 批量删除）、
  节点 B/M 按钮（bypass/mute）、"▶ 运行到此节点"、多选整体拖动。
- **TorchScript 原生后端 (`tuan_cli/local/torch_backend.py`)**：同一套模型清单/
  采样器/条件，`torch.jit.load` 加载 `.pt`/`.pth`；支持固定 batch 模型在 CFG 下
  逐样本回退、Windows 中文路径 ASCII 回退；清单 `format` 改为
  `tuan-torchscript-diffusion/v1` 即自动切换后端。
- **ComfyUI workflow 兼容层 (`tuan_cli/local/comfy_compat.py`)**：把 ComfyUI
  **API 格式** workflow 自动映射为 Tuan 本地节点图（Checkpoint/CLIP/
  EmptyLatent/KSampler/VAEDecode/VAEEncode/LoadImage/ImageScale/ImageBlend/
  SaveImage/PreviewImage），保留原 node id 与连线；未支持节点默认 fail-closed，
  `strict=False` 跳过并告警。API `/api/local/workflow/convert` + 前端
  「导入 ComfyUI」按钮（文件选择 → 转换 → 载入画布）。新增 `local_image_load`。
- **编辑器视觉对齐**：节点颜色选择器（`params.__color`）、节点分组框
  （新建组/拖动组内节点/删除/双击改标题，`groups` 随图保存；后端忽略）。
- **执行缓存 / 编辑器细节**：跨运行节点缓存（ComfyUI 式 cache_hit，按 workspace
  复用；`/api/graph/cache/clear` + 前端「清缓存」）；节点标题双击重命名；
  seed 生成后控制（fixed/randomize/increment/decrement）。
- **模型清单一键初始化**：`init_manifest` / `POST /api/local/model/init`
  扫描目录里的 `text_encoder/unet/vae_decoder[/vae_encoder]`（`.onnx` 或
  `.pt`），自动识别后端并生成 `tuan_model.json`；`force` 控制覆盖。
- **ComfyUI workflow 反向导出**：`export_api_workflow` 把 Tuan 本地图导出为
  ComfyUI API workflow（Checkpoint/CLIP/EmptyLatent/KSampler/VAE/Image/Save），
  按下游用途还原 MODEL/CLIP/VAE slot；本地专有节点 strict=False 跳过并告警。
  API `/api/local/workflow/export` + 前端「导出 ComfyUI」按钮。
- **执行进度 (`tuan_cli/local/progress.py`)**：节点级 + 采样步级进度注册表，
  `GET /api/local/progress?key=` 轮询；前端后台运行显示「节点 x/y · 采样 a/b」。
- **局部重绘 (`local_inpaint`)**：VAE 编码原图 → 局部去噪 → 按遮罩贴回；
  预置图 `local_inpaint_chain`（原图 + 遮罩 → 重绘 → 保存）。
- **7 个补充节点**：`local_image_pad` / `local_image_rotate`、
  `local_mask_blur/grow/threshold/invert`、`local_latent_batch`。
- **17 个图像/latent/条件节点**：`local_image_scale/crop/composite/blend/
  invert/sharpen/blur`、`local_image_to_mask` / `local_mask_to_image` /
  `local_mask_composite`、`local_latent_upscale/composite/repeat`、
  `local_conditioning_combine/average`、`local_upscale_onnx`（Real-ESRGAN 等
  通用 ONNX 超分）、`local_model_validate`（加载各组件并报告 I/O 形状）。
- **测试**：新增 `tests/test_local_backend.py`（30 项基础层）、
  `tests/test_local_onnx.py`（21 项，torch 现场导出 tiny ONNX + 真实 ORT 端到端）、
  `tests/test_local_nodes.py`（9 项，含逐帧扩散→mp4）、
  `tests/test_local_image_nodes.py`（12 项图像/latent/条件/超分/模型校验）、
  `tests/test_local_torch.py`（9 项 TorchScript 端到端）、
  `tests/test_comfy_compat.py`（7 项 ComfyUI workflow 转换）、
  执行引擎、图缓存/进度、分组/颜色与前端调色板完整性。相关批次 **220 项全部通过**。
- **诚实边界**：当前只支持 ONNX 模型；标准 ``.safetensors`` checkpoint 需要先转
  ONNX —— 依赖无关读取器 ``tuan_cli/local/safetensors_io.py`` 已实现（零依赖，
  不引入 ``safetensors`` 包的重依赖），可解析/按需读张量/体检（
  ``GET /api/local/safetensors``），但**完整推理链路仍需真实权重验证**，故未接入
  ``discover_models`` 可加载清单（单文件无法自证架构，硬塞会产出后端加载不了的
  假阳性条目，违背 fail-closed）；
  视频为逐帧扩散 + ffmpeg，原生视频扩散模型（AnimateDiff/SVD/Wan）尚未接入。
- **`local_upscale_onnx` 分块推理**：新增 `tile_size`/`tile_pad` 参数，超大图按
  tile + halo 切块推理再拼回整图（ComfyUI 同款策略），防整图推理爆显存；
  局部感受野模型下 tile 内部与整图逐像素一致（`_upscale_tiled`）。测试
  `test_upscale_onnx_tiled_matches_whole` 用 PixelShuffle 局部模型验证一致性。

### 2026-12-12 · 视频能力对齐 ComfyUI：本地后端 + 12 个视频节点 + 异步工作台

- **本地 ComfyUI 后端 (`media/comfy_client.py`)**：新增 `ComfyUIClient`，走 ComfyUI
  官方 HTTP API（`/prompt` → `/history/{id}` 轮询 → `/view` 下载 → `/interrupt`），
  把用户本机已安装的 ComfyUI 当作后端，复用 Wan2.2 / AnimateDiff / SVD / ControlNet /
  LoRA / 自定义节点。新增图节点 `comfyui_run`：支持 API 格式 workflow（dict / JSON /
  文件路径）、`{{prompt}}` / `{{image}}` 占位符注入、`output_node` 输出过滤、超时与
  轮询间隔；UI 格式 workflow、连接失败、执行失败、超时一律 fail-closed（不做猜测性
  格式转换，不返回假产物）。
- **12 个视频专业节点 (`web/comfy_nodes.py`)**：`video_save` / `video_preview`（VHS
  VideoCombine 落盘语义）、`video_extract_audio`、`video_add_audio`（替换/混合/循环）、
  `video_transition`（xfade，含音频 acrossfade）、`video_crop`（裁剪/补边/拉伸/宽高比）、
  `video_rotate`、`video_color`（eq + curves 兜底）、`video_watermark`（九宫格/缩放/
  透明度）、`video_loop`、`video_from_frames`（逐帧处理回灌 + 音轨）、`video_thumbnail`。
- **既有视频节点增强**：`video_concat` 在 stream-copy/重编码都失败时自动按首片分辨率
  做 scale+pad+concat 归一化拼接（含音频条件拼接）；`video_speed` 默认用 atempo 链
  保留并同步音轨；`video_trim` 新增 `accurate` 精确切割；`_ffprobe_meta` 增补
  `has_audio` / `audio_codec`。
- **Web 工作台**：新增 `/api/media/upload`（原始字节流直落 `media/uploads/`，白名单
  扩展名 + 512MB 上限 + 路径护栏）、`/api/graph/submit` / `/api/graph/job` /
  `/api/graph/cancel`（后台异步跑图，轮询快照不返回整张图）、`/api/comfy/status`
  （ComfyUI 健康探测）。前端新增「后台运行/取消」「上传媒体」、ComfyUI 在线状态、
  新节点调色板与检查器（含 JSON workflow 编辑器、布尔下拉）。
- **预置图**：新增 `video_pro_chain`（裁剪→调色→淡入淡出→保存）、
  `video_frame_roundtrip`（抽帧→回灌成片）、`local_comfyui`（SD1.5 API workflow 示例）。
- **测试**：新增 `tests/test_comfy_client.py`（18 项，假 ComfyUI 服务全链路）；
  `tests/test_comfy_nodes.py` 增加新节点 fail-closed + 真实 ffmpeg 端到端；
  `tests/test_graph_frontend.py` 增加上传/异步运行/ComfyUI 状态。
  相关批次 258 项全部通过。

### 2026-12-12 · B 线深挖：B10 output_styles 全局命名风格目录补齐

- **B10 `output_styles`（全局输出风格目录，对标 CC `~/.claude/output-styles/`）**：
  `core/prompts.py` 新增 `global_output_styles_dir()` / `list_global_output_styles()` /
  `install_global_output_style()` / `remove_global_output_style()` /
  `validate_output_style_name()` / `available_output_styles()`，并让
  `resolve_output_style` 按优先级解析：工作区显式文件 → 工作区 `<name>.md` →
  全局 `~/.tuan/output-styles/<name>.md` → 工作区 `.tuan/output-style.md`。
  `/output-style` 无参列出内置 + 全局命名风格，命名风格名走路径穿越校验。
- **parity catalog note 更新**：`output_styles` note 如实登记全局目录实现与剩余硬理由
  （全局目录在 `~/.tuan/` 而非 CC 的 `~/.claude/output-styles/`，Tuan 用户级目录约定；
  无 `/output-style --install` 交互式安装向导）。刻意不翻状态，`gap: 26` 不变。

### 2026-12-12 · B 线深挖：B6 MCP 真实缺口补齐 (mcp_tasks_background + mcp_elicitation)

- **B6 `mcp_tasks_background`（长时 MCP task 立即转后台，v2.1.319 新增）**：
  新增 `tuan_cli/tools/mcp/tasks.py` 的 `MCPBackgroundTasks`（线程池 + manifest 持久化
  到 `~/.tuan/mcp-tasks/mctp-*.json` + 完成经 hooks 的 `Notification` 通道再通知）。
  双路径「长时」判定：server 级 `long_running: true` / `long_running_tools: [name...]`
  显式声明（权威）优先，否则按 `client.timeout >= mcp.tasks.long_threshold_seconds`
  （默认 30s）推断。`register_mcp_tool` 长时工具 handler 提交后台并**立即返回**提交
  确认；新增 CLI `tuan mcp task <id>` / `tuan mcp tasks [--limit N]`。
- **B6 `mcp_elicitation`（server 执行中请求用户输入的协议层通道）**：
  `MCPClient._read_loop` 不再静默丢弃 server 主动发来的 JSON-RPC 请求 —— 新增
  `_dispatch_server_request`：`elicitation` 请求经 `on_elicitation` 回调
  （`Elicitation` hook 裁决 → `ui.ask_user` / 终端兜底 → `ElicitationResult` hook 裁决）
  把答案作为 `result.answer` 写回 server；未知方法回 `-32601` 不悬挂 server。读循环
  在事件循环线程内用 `await run_in_executor` 问用户（修复：原先 `future.result(timeout)`
  同步阻塞会让排队的 executor 协程永远无法开始 → `tools/call` 死锁）。
- **parity catalog note 更新**：`mcp_tasks_background` / `mcp_elicitation` 的 note 如实
  登记本轮实现与剩余硬理由（刻意不翻状态，遵循「深度真实复现而非仅仅广度」约束）。

### 2026-12-12 · B 线深挖：B3/B5/B8 三个真实缺口补齐

- **B5 `task_list_earlier_in_session`**：`core/background.py` 新增 `_persist_final(job)`
  —— done/failed/cancelled 终态写回 BackgroundStore manifest（`_drive` 三个收尾点接入）。
  此前 `_drive` 结尾不持久化终态，重启后任务被重建为 queued，状态丢失。
  `cmd_slash_claude.py` 的 `/tasks list` 增加「已结束 (Earlier in this session)」分组 +
  `/tasks reopen <id>` 子命令（复用 `runner.resume` 断点续作）。
  测试：`tests/test_b5_finished_task_index.py`（4 个，含重启重建）。
- **B3 `hook_events_extended`（SubagentStart 白名单缺口）**：`hooks/manager.py` 的
  `_NOTIFY_EVENTS` 补 `SubagentStart` —— 此前 `run_notify("SubagentStart")` 走到
  unknown_notify_event 被静默拒绝，BackgroundRunner 接线落空（XIII 曾误判「本地无
  对应生命周期」）。`core/background.py` 的 `_work()` 派发 SubagentStart（真实子代理，
  非空转）。测试：`tests/test_b3_subagent_start_hook.py`（3 个）。
- **B3 `hook_events_extended`（StopFailure 接线）**：回合因 API 错误结束
  （`loop_provider._ModelTurnError` → `answer.startswith("[模型错误]")`）时原先
  **零事件**。现两份 `_teardown_run`（`core/agent_turn.py` 与 `core/agent.py`
  各一份独立副本）在 `[模型错误]` 分支派发 `StopFailure`（reason=stop_failure，
  与正常结束的 `Stop` 互斥）。`hooks/lifecycle.py` 的 `LIFECYCLE_WIRED_EVENTS`
  补 `StopFailure`，`coverage().not_wired` 归零（此前 1）。语义经 CC 官方认证：
  "When the turn ends due to an API error. Output and exit code are ignored"
  （EXIT2_IGNORED，非阻断）。测试：`tests/test_b3_stop_failure_hook.py`（7 个）。
- **B8 `idle_compaction`**：`cli/cmd_chat.py` 的 `_run_turn` 尾部（回答渲染后、
  `_maybe_auto_handoff` 前）新增空闲预压缩 —— `needs_compact` 为真则调用
  `compact_if_needed`（幂等安全、`try/except: pass` 非致命）。回答间隙预压缩。
  测试：`tests/test_b8_idle_compaction.py`（3 个）。
- **parity catalog 证据/note 更新**：三个模块的 note 如实登记本轮修复与剩余硬理由
  （刻意不翻状态，遵循「深度真实复现而非仅仅广度」的既定约束）。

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
