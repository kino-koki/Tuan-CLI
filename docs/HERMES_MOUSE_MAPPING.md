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
`CLAUDE_CODE_SCROLL_SPEED`，默认 1，clamp (0, 20]。

排查模型调用：`TUAN_HTTP_TRACE=1` 把实际端点/代理/三段超时/TLS 校验写进
`~/.tuan/http-trace.log`（可用 `TUAN_HTTP_TRACE_FILE` 改路径）。诊断走独立
文件 handler 并关闭传播，既不会被 TUI 的 logging 重定向按 WARNING 级别吞掉，
也不会把 INFO 刷进全屏界面。

## 保留的 Tuan 自有资产

SGR 1006 / X10 / Windows 三通道解码（`_decode_mouse_data`）、卡片态滚轮让位
（`_wheel_owner`）、点击坐标映射（`_on_click`）—— 这些实现是正确的，只接入新的
跟踪与加速语义，没有推倒重写。

## 同轮修复的其它问题

| 症状 | 修复 |
|---|---|
| 模型调用无论什么供应商都失败 | `_http._proxy_for` 的 NO_PROXY 前导点判断、大小写环境变量；单次请求 timeout 不再被 `**_` 吞掉；`TUAN_HTTP_TRACE=1` 零模型诊断；`Accept` 按 stream 分离；`KernelModelAdapter` 在已运行事件循环内改线程执行 |
| 模型输出不反 TUI | `TuiUI.stream` 不再 `pass`，转发 `stream_assistant`；`answer_md` 按轮去重并收尾。TUI 主对话走 `submit_in_tui` 直接调 `tui.stream_assistant`，slash 自定义命令走 `_run_turn` → `ui.stream` 桥接，两条独立路径各自接到同一个渲染入口 |
| `/` 命令重复 2 次甚至多次 | `install_user_commands` 改为包装 `cmd_slash` 真身（不再只改 PEP 562 惰性门面），单一分派面；`_handle_enter` 加 350ms 提交幂等键 |
