# 从"广度"到"深度"：三处名义能力的真实实现

针对"模块广度开大、深度没有"的批评，本轮先做**可复算的浅层诊断**，再挑
生产链路上真正"名义有能力、实际是占位"的三处做实，并配可复现回归。
不改模块数量、不加新特性面。

## 一、诊断口径（不靠印象）

对 `tuan_cli/**/*.py` 做 AST 扫描，统计：

| 信号 | 全仓数量 | 判定 |
|---|---|---|
| 函数体只有 `...` | 39 | 多数是抽象基类/Protocol 契约（`core/loop_provider.py`、`core/sandbox_provider.py`、`ports/kaos/kaos.py`），设计内 |
| 函数体只有 `pass` | 20 | 多数是 UI 钩子/`_NoRedirect` 等设计内 no-op |
| 公开函数直接返回常量/空容器 | 17 | 部分是合理的默认属性，部分是**假实现** |
| 含 `TODO/FIXME/XXX` 词的行 | 265 | 绝大多数是路径名/历史注释/中文"待办"词 |
| 真实 `# TODO` / `# FIXME` 注释 | **3** | 且 2 处是"todo 状态集合单一真源"的说明 |

结论：这个仓的问题**不是没写完的 TODO 堆积**，而是少数"看起来有、其实是
字符串桩或空壳"的能力。所以本轮不堆模块，只把这类点位挖出来做实。

## 二、三处深化

### 1. OTLP 磁盘兜底重放（`ports/telemetry/otel.py`）

- 原来 `retry_disk_events()` 是 `return` 空壳，而 `save_to_disk()` 会把导出
  失败的事件写成 JSONL —— **只进不出**。`EventSink.retry_disk_events()`
  和抽象基类 `TelemetryTransport` 都把这个契约定义好了，却没有真实现；
  `transport.py` 里甚至早就躺着 `RETRY_BACKOFFS_MS = (1000, 4000, 16000)`。
- 现在：严格 JSONL 解析（复用 `is_telemetry_primitive` / `is_telemetry_number`
  同一套线协议约束）→ 64 条/批 → 按 `RETRY_BACKOFFS_MS` 三档退避重试 →
  成功行移除、失败行带 `_attempts` 写回 → `os.replace` 原子替换 →
  畸形行与超过 3 次重放的行分别计数丢弃，避免兜底文件永久卡住。
- `save_to_disk` 与重放共用 `_disk_lock`，杜绝"重放读-导出-写回"与
  `send` 失败 append 交错导致丢事件；文件 IO/退避走 `asyncio.to_thread`，
  不阻塞事件循环。`last_retry_stats` 给出 `read/sent/failed/batches/
  dropped_malformed/dropped_exhausted/ok` 可断言证据。
- `ok` 严格定义为"确有事件投递成功且无失败残留"，单纯清理畸形行不算健康。

### 2. 本地小模型旁听的真实推理管线（`effects/advisor.py`）

- 原来 `LocalModelAdvisor.review()` 即使 `available=True` 也 `return None`，
  源码注释直白写着"真实实现应在此处做一次量化推理"。这是安全判定链上
  一个**有名无实的第二意见**。
- 现在：模型包约定（`model.onnx` + `vocab.json` + 可选 `calibration.json`）
  全部本地文件、不下载不联网；缺件/缺运行时在 `reason` 里点名，
  `available=False`（不拿名字冒充能力）。
- 完整管线：确定性词表分词 → `input_ids` padding + 后果 one-hot(6) +
  12 维可判定性/裁决元数据 → ONNX 会话按输入名匹配喂入 → 温度缩放
  softmax 校准 → 低置信度转 `ASK` → `deny`/`ask` 才输出 →
  墙钟超时（daemon 线程 + join）→ 任何异常/超时/非有限 logits 一律
  保守降级为 `None` 或 `ASK`。模型输出 `allow` 视为没说话，
  `fusion.with_advisor` 的单调钳制仍是唯一放松防线。
- 支持注入 `infer_fn` 接自定义推理后端，测试用它锁定整条管线。

### 3. CDP 导航历史（`tools/browser_cdp.py`）

- 原来 `back()` 用 `Page.navigate` 到 `location.href`（其实是刷新），
  `forward()` 直接 `return "已前进"` —— **向用户虚报成功**，
  `_eval_history(delta)` 忽略 delta 返回当前 URL。
- 现在走 CDP 标准协议 `Page.getNavigationHistory` +
  `Page.navigateToHistoryEntry`，对 `currentIndex`/`entries`/`id` 做形状校验；
  越界返回"已到导航历史边界"，CDP 异常返回可读错误，绝不谎称成功。
  `_eval_history` 保留兼容入口但返回真实目标项 URL。

## 三、证据

新增 3 个测试文件（`tests/test_otel_replay.py`、
`tests/test_effects_model_advisor.py`、`tests/test_browser_cdp_history.py`），
共 35 项用例，覆盖：严格解析拒绝非 primitive / 非有限数、分批与二次落盘
膨胀、退避次数、原子写回无 tmp 残留、SDK 分支、`EventSink` 委托、
特征确定性、温度校准、低置信度收紧、allow 无权放松、超时/异常降级、
fusion 单调钳制、CDP 畸形历史与边界不虚报。

生成物同步：`scripts/failopen_inventory.txt` 由 `--emit` 重生成
（430 行，未解释命中 0）；`docs/DOC_ALIGNMENT.md` 按 `--emit` 刷新
（`py_lines 294671→295044`、`test_files 576→579`，现行文档漂移仍 0）。

顺带修了一处**测试自身的环境适配缺陷**：`tests/test_ports_telemetry.py`
在 import 时无条件把 `tempfile.tempdir` 指向项目内 `.pytest-tmp`，
注释声称是为 Windows/共享 `%TEMP%` 的 stale junction 规避；在容器里反而
让 pytest 9 的 basetemp 属主校验把该模块 26 项整体判 ERROR。
现在只在 `os.name == "nt"` 时启用该覆盖，Linux/CI 走系统 tempdir。

## 三之二、第二轮：两处"静默丢能力"与"伪造成功"

按同一诊断口径继续扫"自承简化/未接入/占位"的注释（176 处，逐条读上下文
区分设计内降级与真实缺口），又做实两处：

### 4. arch LoopProviderBridge 的多 tool_calls（`arch/execution.py`）

旧代码注释直白写着"有 tool_calls -> 执行第一个 (简化: arch Loop
单工具/步)"：**模型一轮返回 3 个并行工具调用，后 2 个被静默丢弃**。
更隐蔽的是 `_execute` 自建 `bridge-xxxxxxxx` 作为 tool_call_id，与
`assistant.tool_calls` 里的原始 id 不匹配 —— 下一轮发给模型的消息违反
OpenAI 工具协议。另外 `tc.id/tc.name/tc.arguments` 的属性式访问不在 try 内，
SDK 返回 dict 形态或畸形项时整个 `run_loop` 直接崩。

现在：
- `_decide` 用 `_pending_calls` 队列逐步消费同一轮的全部调用，消费完才
  重新调用模型（`chat_calls` 不虚增）；原始 `call_id` 经 `_active_call_id`
  传给 `_execute`，tool 结果消息的 `tool_call_id` 与 assistant 严格对齐；
- `_norm_tc` 兼容 SDK 对象与 dict 两种形态，畸形项不再抛异常；
- 形状不完整项、超过每轮 16 个上限的项分别计数丢弃，`stats()` 暴露
  `executed_tool_calls` / `dropped_tool_calls`；全畸形时保守终止、不循环重问；
- 契约未变：arch `decide_fn`/`execute_fn` 仍是"一步一个 action"。

### 5. `tuan experts team` 的真实派发（`cli/cmd_experts.py`）

`ExpertTeam.run` 本身是真实实现（拓扑调度 / 黑板 / 依赖 / 异常结构化），
缺的是 CLI 传进去的 `dispatch_fn`：旧代码用
`return f"✓ {expert.name} 完成: ..."` 的 `mock_dispatch` 冒充专家产出，
界面还印"执行结果 (本地模拟)"。这属于**向用户虚报能力已执行**。

现在：
- 默认只组建团队并明确输出"未执行"，JSON 带 `executed:false` 与
  `execution_backend:"none"`，绝不再输出"✓ 完成"；
- 新增 `--execute` 显式开关，走 `_make_subagent_dispatch()`：
  `build_kernel()` → `SubAgentPool`，每位专家一个 `SubTask`，prompt 里
  携带专家身份、团队目标与前序依赖产出，真实结果写入黑板；
- 后端不可用返回 1 并给出可读原因；子任务失败抛异常，由
  `ExpertTeam.run` 记成 `failed` 并跳过依赖它的下游任务，不伪造成功；
  没有任何"ok"结果时 CLI 返回 1。

### 证据（第二轮）

新增 `tests/test_bridge_multi_tool_calls.py`（8 项：顺序、id 对齐、
多轮、畸形计数、16 上限、无调用立即结束、全畸形保守终止）与
`tests/test_cmd_experts.py` 中 5 项新用例（默认不伪造、JSON 执行后端、
真实派发、失败如实、后端不可用）+ `TestSubagentDispatchAssembly`
（prompt 组装、失败必抛）。既有 `tests/test_arch_bridges.py` 等 47 项
同批复跑全绿。生成物 `DOC_ALIGNMENT.md` 按 `--emit` 刷新
（`py_lines 295044→295163`、`test_files 579→580`，漂移仍 0），
`failopen_inventory --check` 未解释命中 0。

## 三之三、第三轮：ACP 协议体系与 MCP 结果分类

前两轮集中在遥测、效应层、浏览器、arch 桥、专家 CLI。这轮换到
**ACP / MCP 两套互操作体系**，同样先定位"有协议外形、无可靠闭环"的点。

### 6. ACP 简版 server 的权限握手（`acp/server.py`）

`_confirm` 用 `ev.wait()` 无超时；`_handle_update` 对**任何** update 类型、
错的 `toolCallId`、重复回执都回 `{}` 成功。两个缺陷叠加：IDE 崩溃或回执
丢失时 agent 线程永久挂死，客户端却以为权限已受理；`cancel` 只调
`agent.cancel()`，不释放等待中的握手。

现在：
- `permission_timeout`（默认 300s，可注入小值）给 `ev.wait` 加墙钟上限，
  超时 pop pending、按**拒绝**处理、广播 `permission_update: timeout` 并计数；
- `_handle_update` 只认 `permission_response`：未知类型 / 缺 `toolCallId`
  回 `-32602`，无 pending 回 `-32000` 并记 `unmatched`，未知 decision
  保守归 `denied` 并记 `invalid_decision`；批准语义用单一集合；
- `_handle_cancel` 与主循环 `finally` 都调 `_release_pending_permissions`，
  EOF 时不留悬挂等待者；`permission_stats()` 给出 6 项可诊断计数。

### 7. ACP 完整版 server 的反向 RPC（`runtime/acp/server.py`）

`request_permission` / `elicitation_create` 直接 `await fut`，无超时；
`serve()` 退出也不释放 `_pending`，悬挂 future 一直留着；`session/cancel`
只取消会话，不放开该会话正在等 IDE 回执的协程。

现在抽出 `_await_reverse_rpc`：`asyncio.wait_for` 带 `rpc_timeout`
（默认 300s），超时向客户端发 `$/cancel_request`、抛可读 RuntimeError
（由 interaction_bridge 兜底 rejected），并清 pending；
`_pending_sessions` 记录 rid→sessionId，`session/cancel` 精确释放该会话，
`serve()` 的 finally 全释放；`rpc_stats()` 暴露
`timeouts/released/pending`。正常响应路径与鉴权契约不变。

### 8. MCP 畸形结果分类（`runtime/mcp/errors.py` 等）

`is_mcp_malformed_result_error()` 恒 `return False` 且全仓无调用点；
`result_to_output` 直接迭代 `result.content`，畸形值会被静默折叠成
"空输出"当成功；两个 client 的 `tools/call` 把非 list 的 `content`
逐字符喂给 `from_dict`，同样静默产出怪结果。

现在：`McpMalformedResultError`（code `mcp.malformed_result`）成为真实类型，
分类函数按 isinstance 判定；HTTP/stdio client 拒绝非 list content；
`result_to_output` 校验 result/content/isError/meta 四类形状。
因为 `is_mcp_transport_failure` 只认 Connection/Transport 两类，畸形结果
**不会被误当断线重连** —— 已用 `_retry_after_reconnect` 回归锁定
`reconnect` 调用 0 次。

### 证据（第三轮）

新增 `tests/test_acp_handshake_depth.py`（19 项：超时拒绝/广播、未知类型、
缺 id、错 id 保留 pending、非法决策、重复回执、cancel/EOF 释放、
两套 server 的正常响应路径、按 session 精确释放、`$/cancel_request` 帧）
与 `tests/test_mcp_result_classification.py`（10 项：分类语义、
不误触重连、7 组畸形形状、合法结果、两个 client）。
ACP 既有 4 个测试文件、MCP 既有 6 个测试文件同批复跑全绿。

## 四、如实保留的边界

- `LocalModelAdvisor` 只有在本机确实装了 `onnxruntime`（或注入
  `infer_fn`）且模型包齐全时才 `available=True`；本沙箱没有这些运行时，
  因此**默认仍是 keyword 旁听**，本轮实现的是推理管线本身，不是"模型已上线"。
- 三处深化都不改变对外命令面、配置键与插件契约；
  `readme_numbers --check` 与 `verify_doc_numbers` 的数字真值未受影响。
- AST 诊断里剩余的 `...` / `pass` / 常量返回项，多数是抽象契约或设计内
  no-op（如 `_NoRedirect.redirect_request` 返回 None 以阻断 3xx 跟随），
  本轮未动；若后续要做"深度清单"，应以"是否有可验证证据"逐项判定，
  而不是按信号数量一刀切。
