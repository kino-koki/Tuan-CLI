# Tuan-CLI 键鼠映射：替换为 Hermes Agent TUI 映射

本轮把 Tuan 自己那套「固定 3 行滚轮 + 二值鼠标开关 + Ctrl+↑↓ 主路径」整体替换为
NousResearch/hermes-agent 的 TUI 鼠标映射（行为契约移植，**非源码逐字复制**）。
所有改动都在 Tuan-CLI 单仓库内，没有开新项目。

## 参考来源（全权参考）

| 上游 | 移植内容 |
|---|---|
| `ui-tui/src/lib/wheelAccel.ts` | 滚轮加速状态机：native / xterm.js 双路径、bounce / wheel-mode、`frac` 小数余量、`HERMES_TUI_SCROLL_SPEED` 速度旋钮 |
| `ui-tui/src/app/useInputHandlers.ts` | precision mode（meta/ctrl + sticky 80ms）、Shift+Up/Down 逐行、PageUp/PageDown 半屏、busy 时加速流式 |
| TUI 指南 `/mouse [on\|off\|toggle\|wheel\|buttons\|all]` | 四态分级跟踪与 `display.mouse_tracking` 持久化 |
| `ui-tui/src/config/env.ts` | 启动优先级：env 显式覆盖 > legacy kill switch > config > Termux 默认 off / Desktop 默认 all |
| `fix(dashboard): pin TUI composer and restore wheel scroll` | SGR button 64/65 作为滚轮上报的标准编码，保留原生加速与修饰键语义 |

许可：Hermes 侧 Apache-2.0（NOTICE 第 11 条）；本仓库侧保持 README 声明的 MITNC-1.0。

## 落地位置

- `tuan_cli/tui/inputkit/hermes_mouse.py`（新增）：`WheelAccelState` / `compute_wheel_step` /
  `PrecisionWheel` / `resolve_mouse_tracking` / `mouse_tracking_sequences` / `page_step` 等。
- `tuan_cli/tui/interact.py`：`_mouse_wheel` 改用加速状态机；鼠标绑定按分级跟踪消费事件；
  PageUp/PageDown 半屏；Shift+↑↓ 精确 1 行；Ctrl+↑↓ 降级为等价键；新增 `/` 命令提交幂等键。
- `tuan_cli/tui/tui.py`：停用 prompt_toolkit 的二值 `mouse_support`，基线行数改为 1（Hermes 默认）。
- `tuan_cli/tui/state.py` / `lifecycle.py`：`apply_mouse_tracking()` 发 DECSET/DECRST 序列，
  首帧应用、退出撤销；`set_mouse_tracking()` 运行时切换；`set_ready` 读 `ui.mouse_tracking`。
- `tuan_cli/ui/tui_bridge.py`：`/mouse` 桥接转发。
- `tuan_cli/cli/cmd_slash.py`：`/mouse` 命令分支 + 权威清单 / meta / 帮助文本。
- `tests/test_hermes_mouse.py`（新增）+ `tests/test_tui_mouse_wheel.py`（更新）：39 项鼠标回归。

## 使用方式

```
/mouse                     查看当前档位
/mouse wheel               1000+1006 滚轮，无悬停（tmux 内推荐）
/mouse buttons             加 1002 拖拽选择
/mouse all                 加 1003 悬停驱动 UI（默认）
/mouse off                 关鼠标上报，恢复终端原生选择/滚动
/mouse toggle              all <-> off
```

档位会写入 `config.yaml` 的 `ui.mouse_tracking`；环境变量 `TUAN_TUI_MOUSE_TRACKING`
（`HERMES_TUI_MOUSE_TRACKING` 亦可）优先，`TUAN_NO_MOUSE=1` 为 legacy kill switch。

滚轮手感旋钮：`TUAN_TUI_SCROLL_SPEED` / `HERMES_TUI_SCROLL_SPEED` /
`CLAUDE_CODE_SCROLL_SPEED`，默认 1，clamp (0, 20]。旋钮由
`init_wheel_accel_for_host()` 内部统一读取，调用方不要再传 `base` 覆盖。

排查模型调用：`TUAN_HTTP_TRACE=1` 把实际端点/代理/三段超时/TLS 校验写进
`~/.tuan/http-trace.log`（可用 `TUAN_HTTP_TRACE_FILE` 改路径）。诊断走独立
独立子 logger 并关闭传播，既不会被 TUI 的 logging 重定向按 WARNING 级别吞掉，
也不会把 INFO 刷进全屏界面；同时 `_http` 自身的 WARNING 报错照旧能进 TUI。

## 保留的 Tuan 自有资产

SGR 1006 / X10 / Windows 三通道解码（`_decode_mouse_data`）、卡片态滚轮让位
（`_wheel_owner`）、点击坐标映射（`_on_click`）—— 这些实现是正确的，只接入新的
跟踪与加速语义，没有推倒重写。

## 分级跟踪下的点击安全

`buttons` / `all` 档开启 1002/1003 后，拖拽选择会产生 button-motion 事件并在松手时
上报 `MOUSE_UP`。若不加判定，拖选终点落在卡片/菜单行上会直接误触选项（甚至执行命令）。
因此鼠标绑定维护一个按下坐标：`MOUSE_DOWN` 记录、`MOUSE_MOVE` 置 `"drag"` 哨兵作废、
`MOUSE_UP` 仅当按下点与释放点一致（或终端只发 UP 时按兼容路径）才调 `_on_click`。
`wheel` 档 `tracking_allows_buttons()` 返回 False，完全不接点击映射，交回终端原生复制。

## 行数口径: 旋钮只生效一次

`WheelAccelState.mult` 是**相对倍率**（1.0 起步，cap 6 / wheel-mode cap 15），
`base` 是速度旋钮的基线行数；最终行数 = `mult * base`，**只乘一次**。两条加速
路径（native ramp、xterm.js 衰减）的 `compute_wheel_step()` 都返回这个最终行数，
`_mouse_wheel` 直接 `direction * rows`，不得再乘 `base`。precision 模式返回 1 步，
单独乘 `base` 换算成一个 wheelStep，不参与加速。

早期实现把 `mult` 从 `base` 起步（与 native 的绝对 cap 6 冲突，base>6 时旋钮反而
失效），调用方又乘一次 `base`：base=3 时 native 滚 9 行、xterm.js 滚 54 行，
base=20 到 400 / 2400 行。现在由 `test_regressions_speed_knob.py` 捕获 `_scroll_log`
的 delta 精确锁定。

## precision sticky 的窗口起点

`PrecisionWheel` 的 sticky 是「释放修饰键后固定 `PRECISION_WHEEL_STICKY_MS`
(80ms) 窗口」，防止 trackpad momentum 中途串档。窗口起点记在
`last_modifier_at_ms`，**只随带修饰键的事件推进**；早期实现记的是
`last_event_at_ms` 并在每个 sticky 事件里续期，而 momentum 间隔通常 <80ms，
结果 sticky 自我续命、`compute_wheel_step` 永远拿不到事件，滚轮被锁死在逐行
慢速。现在 80ms 后自动脱离并交回加速状态机（由
`test_precision_long_momentum_returns_to_accel` 用可控时钟锁住）。

## 分级跟踪的终端残留处理

`reset_mouse_tracking_sequences()` 除 1003/1002/1006/1000 外还撤销 **1015
(urxvt)**：prompt_toolkit 的 `enable_mouse_support()` 会开它，同进程内若曾以
`mouse_support=True` 起过 TUI，残留 1015 会让滚轮改走 urxvt 编码上报，且退出后
污染宿主终端。`detach_ui()` 会复位 `_mouse_tracking_applied`，保证同一实例重新
attach 时 `_animate` 首帧能再发 DECSET。

## 融入轮的不退化声明

Claude Code TUI 融入轮（键位上下文 / 动画档位 / 底栏分区）**未修改本文件描述的
任何鼠标契约**：`/mouse` 四态、加速状态机、precision sticky、三通道解码、
`_wheel_owner`、DECSET/DECRST 序列与 1015 撤销全部保持原样。动画档位只在
`_animate` 心跳上降频，不调用 `Renderer.reset()`、不临时退出备用屏（那会连带
禁用 bracketed paste 并干扰自管终端序列）。详见 `CLAUDE_TUI_INTEGRATION.md`。

## 韧性层与超时收敛

`RetryPolicy.call` 的 `max_retries` 是最大尝试次数，0 归一为 1（仍调用一次）。
`core.retry.classify_error` 把 `tuan_cli._http` 的异常一并委托给适配器，超时
才能被 `max_timeout_retries` 收敛；`Retry-After` 同时接受秒数与 HTTP-date。
已流出 token 后的失败由 `StreamInterrupted` 原样上抛，不重试也不做故障转移；
主路径、备用路径与 sticky 窗口共享同一 `tokens_emitted` 状态，sticky 中断
不会被当成普通失败降级回主模型（那会叠加第三份输出）。

## 流式 chunk 的三种形态

`_chat_stream` 先记 `finish_reason`，再取 `choice.delta or choice.message`：
收尾帧可能只有 `finish_reason`（无 `delta` 时 SDK 替身把 `delta` 置 None），
部分网关则用 `message` 承载增量；usage-only 帧直接跳过。多 choice 时稳定选
`index==0` 一路，工具增量按归一化 index 聚合，缺失 index 进专用隐式槽。

## SSE 帧与推理分片

`_iter_sse_completions` 跟踪 `event:` 字段，error 类事件或带 `error` 且无
`choices` 的数据帧会抛 `OpenAIError` 并透出服务端原因，不再静默 yield 空
chunk。`id` / `retry` / `:` 心跳按规范忽略，事件类型不跨空帧留存。

推理分片统一走 `tui.stream_reason` 累积进审计面板：`TuiUI.reason` 早期逐
token `append_log`，既刷屏又被 `_is_duplicate_event` 把连续相同 token 丢掉。

## 流式文本的解码边界

`Response.iter_lines()` 用 `codecs.getincrementaldecoder("utf-8")` 跨 4096
字节 chunk 累积解码，SSE 规范固定 UTF-8。早期每个 chunk 独立解码，中文与
emoji 落在 chunk 边界会变成 `U+FFFD`，TUI 里表现为随机乱码方块。

## 零模型诊断的日志边界

`TUAN_HTTP_TRACE=1` 走独立子 logger `tuan_cli._http.trace`（文件 handler +
`propagate=False`），**不改动** `tuan_cli._http` 的 level / propagate / handlers。
这样 INFO 诊断只进文件，而 `_http` 模块自身的 WARNING 报错（TLS 校验失败、连接错误）
仍能经 `attach_ui()` 的桥接进 TUI 渲染层——两者互不干扰。诊断里的代理
只显示 `host:port (proxy-auth)`，不写 Basic 值或明文口令。代理路径按
scheme 分路：https 走 CONNECT 隧道（认证在 CONNECT 头），http 走正向代理
absolute-form 请求行（认证在普通请求头）。

## 同轮修复的其它问题

| 症状 | 修复 |
|---|---|
| 模型调用无论什么供应商都失败 | `_http._proxy_for` 的 NO_PROXY 前导点判断、大小写环境变量；单次请求 timeout 不再被 `**_` 吞掉；`TUAN_HTTP_TRACE=1` 零模型诊断；`Accept` 按 stream 分离；`KernelModelAdapter` 在已运行事件循环内改线程执行 |
| 模型输出不反 TUI | `TuiUI.stream` 不再 `pass`，转发 `stream_assistant`；`answer_md` 按轮去重并收尾。TUI 主对话走 `submit_in_tui` 直接调 `tui.stream_assistant`，slash 自定义命令走 `_run_turn` → `ui.stream` 桥接，两条独立路径各自接到同一个渲染入口 |
| `/` 命令重复 2 次甚至多次 | `install_user_commands` 改为包装 `cmd_slash` 真身（不再只改 PEP 562 惰性门面），单一分派面；`_handle_enter` 加 350ms 提交幂等键 |
| `stream=False` 输出重复 | `KernelModelAdapter.chat` 仅在 `stream=True` 时挂 `on_token`/`on_reasoning`，与 legacy adapter 契约一致 |
| 拖选松手误触选项 | 按下/释放坐标一致性判定，button-motion 作废按下点；`wheel` 档不接点击 |
| `/mouse` 非 TUI 提示误导 | 区分「已切换为」「已写入配置，下次启动 TUI 生效」「落盘失败」三种反馈 |
| 释放修饰键后滚轮锁死慢速 | `PrecisionWheel` 的 sticky 起点改为最后一次带修饰键事件，80ms 后回到加速路径 |
| 1015 残留 / 重进 TUI 滚轮失效 | reset 序列补 `1015l`；`detach_ui` 复位 `_mouse_tracking_applied` |
| 速度旋钮一格翻出整个历史 | `mult` 改相对倍率、行数只乘一次 `base`；两条加速路径口径统一 |
| 认证代理下全供应商失败 | `_proxy_for` 改用 `urlsplit` 支持 `user:pass@proxy`，CONNECT 下发 `Proxy-Authorization`（含百分号解码、诊断脱敏） |
| http 端点经代理全挂 | `_connect_socket` 按 scheme 分路，CONNECT 仅用于 https；http 正向代理改用 absolute-form 请求行 |
| 严格网关 400 duplicate Host | `putrequest(skip_host=True, skip_accept_encoding=True)` 关掉 `http.client` 的隐式头注入 |
| 流式中文/emoji 随机乱码 | `iter_lines` 改用增量 UTF-8 解码器跨 chunk 累积，EOF 用 `final=True` 冲刷 |
| 400 自愈剔掉核心字段 | `_DROPPABLE_FIELDS` 白名单 + `_MAX_FIELD_RETRIES=3`，白名单外直接抛原始错误 |
| 流中间报错却无输出无报错 | SSE 解析器跟踪 `event:`，`event: error` 或带 `error` 无 `choices` 的帧抛 `OpenAIError` 透出原因 |
| 思考分片刷屏且缺字 | `TuiUI.reason` 转发 `tui.stream_reason`，不再逐 token `append_log` 被去重吞掉 |
| gzip 错误正文自愈失效 | 流式 `Response.content` 补 `_maybe_decode`，与非流式形态口径统一 |
| 收尾帧崩溃 / 工具调用崩 | `_chat_stream` 容忍无 `delta` 帧；`_tool_slot_index` 归一 index 并用专用隐式槽 |
| n>1 响应内容串台 | `_stream_choice()` 稳定选 `index==0` 的 choice，不依赖分片顺序 |
| `max_retries=0` 完全不调用模型 | `RetryPolicy.max_retries` clamp 到 >=1，0 表示只调用一次不重试 |
| 读超时满额重试十几分钟 | `classify_error` 委托条件覆盖 `tuan_cli._http` 异常，`max_timeout_retries` 生效 |
| 429 退避不足 | `retry_after_seconds` 支持 RFC 7231 HTTP-date 形式 |
| 备用/sticky 路径重复输出 | `_call_fallback` 补 `StreamInterrupted` 守卫，sticky 中断不回主路径，`_failover` 优先上抛中断 |
