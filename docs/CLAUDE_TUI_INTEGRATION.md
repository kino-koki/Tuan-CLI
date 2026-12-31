# Claude Code TUI 融入轮（操作逻辑 / 动画 / 模块化分区）

> 依据：`Claude_Code_TUI_与_Tuan_TUI_整合策划.md`（四层调研与 P0–P3 策划）。
> 本轮为**首轮落地**，只取「收益/破坏面比最高」的增量，不改渲染基座、不换备用屏、
> 不引入 Node 工具链、不动 Hermes 键鼠契约与安全裁决语义。

## 1. 本轮做了什么

### 1.1 操作逻辑（P0 子集）

| 融入项 | Claude Code 语义 | Tuan 落地 | 位置 |
|---|---|---|---|
| 键位上下文分组 | `keybindings.json` 按 context 分组，输入框处先匹配上下文绑定 | `CONTEXTS` / `ACTION_CONTEXTS`；同名文件支持 `{"bindings":…, "contexts":…}`，旧格式继续可用 | `tui/keybindings.py` |
| 键位热加载 | 配置热加载无需重启 | 动画心跳轮询 `bindings_mtime()`，变化时 `app.key_bindings = _build_keys()` | `tui/lifecycle.py` `_maybe_reload_bindings` |
| `\`+Enter 续行 | 行尾反斜杠续行（最通用的多行入口） | 奇数个行尾 `\` 时删除续行符并 `insert_text("\n", fire_event=False)`；偶数个按普通提交 | `tui/interact.py` `_handle_enter` |
| 草稿暂存 | `Ctrl+S`，连光标位置与模式都能恢复 | `c-s` 同键双义：有内容暂存（含 cursor）、空输入恢复 | `tui/interact.py` `draft_stash` |
| 模式可见性 | `Shift+Tab` 循环权限模式 + 状态栏指示器 | `s-tab` 在 `chat/sync/auto/plan` 间循环（**不含 yolo**），空闲/忙碌底栏均显示档位 | `tui/state.py` `_cycle_permission_mode`；`tui/render.py` |
| transcript 导出 | `c` 复制原始 Markdown；`>` 刷进 scrollback 供搜索 | `c` 复用 `_copy_last_answer`；`>` 落临时 .txt + 同步剪贴板 + toast 给出路径 | `tui/transcript_export.py` |
| 帮助一致性 | 键位表与 UI 帮助同源 | `?` 面板两份 `_HELP_GROUPS` 与实际绑定同步（修正 ctrl+r / alt+shift+tab 等漂移项） | `tui/tui.py`、`tui/render.py` |

**上下文判定顺序**（`_current_key_context`，`interact.py`）：
`Help > Confirmation > Task > Transcript > Autocomplete > Chat`。
覆盖层优先，与 Esc 逐层关闭的层次一致。`context=` 绑定转成 prompt_toolkit `Condition`，
后注册者胜出（`matches[-1]`），不匹配时 filter 为假自动落回既有全局绑定 —— **既有键位与
handler 一个都没改**。

**字符劫持防护**：`c` / `>` 只在 `Transcript` 上下文且输入框为空时接管，避免审计面板
开着就打不出 `c` 开头的消息。

**未做（明确留给下一轮）**：`Ctrl+R` 历史搜索面板与 `c-r` 撞键消解、`!` bash 快捷、
`@` 文件引用 chip、vim `jj` 重映射。它们需要新面板/新执行入口，破坏面高于本轮门槛；
`c-r` 仍为会话选择器，帮助面板已如实标注。

### 1.2 动画（P3 可行性验证，不做第二渲染器）

Claude Code 为屏幕阅读器 / tmux -CC / Windows SSH 等场景回退经典渲染器；Tuan 的
prompt_toolkit 全屏由自管 DECSET/DECRST + 双缓冲 diff 驱动，临时退出备用屏会触发
`Renderer.reset()` 连带禁用 bracketed paste、且与 Hermes 鼠标契约冲突。因此**只借
降级语义、不照搬实现**：在既有 `_animate` 心跳上做档位。

| 档位 | 帧推进 | 心跳间隔（活跃 / 空闲） |
|---|---|---|
| `full`（默认） | 推进月亮/splash 帧 | 90ms / 300ms（既有行为逐字不变） |
| `reduced` | 推进，降频 | 360ms / 1.2s |
| `off` | 不推进动画帧 | 600ms（仍 invalidate，让 toast / 徽标过期） |

配置：`TUAN_TUI_ANIMATION=full|reduced|off`（环境变量优先）或 `config.yaml` 的
`ui.animation`；非法值一律回退 full。运行时可用 `prefs.set_animation_profile()`
会话内切换。纯函数 `animation_interval()` 可直接断言。

### 1.3 模块化分区

`_render_footer` 历史是一条不断 append 的线性链。本轮把分区契约抽成纯数据模块
`tui/footer_zones.py`（无 prompt_toolkit 依赖，可查询、可测试）：

| 区 | 内容 | 来源 | 可被用户脚本覆盖 |
|---|---|---|---|
| `builtin` | 模式/模型/目录/分支徽章 | tuan | 否（reserved） |
| `safety` | 沙箱滤网 / 账本影响半径 | tuan | 否（reserved） |
| `extension` | `/statusline` 命令输出（CC statusLine 语义） | claude-code | 是（独立槽，标 `[CC]`） |
| `right` | context / cost 右缘提示 | tuan | 否（reserved） |

- 忙碌态底栏在模式徽标后常驻 `[sandbox·ledger]`（Tuan 自有安全徽章），用户脚本异常 /
  超时只会让 `extension` 槽为空，**不会把沙箱裁决与账本影响半径挤掉**。
- 空闲态以 muted 色常驻 `[当前档位]`，配合 Shift+Tab 循环的可见性语义。
- `extension` 槽输出前标注 `[CC]`，UI 上显式区分「复用自 Claude」与「Tuan 自有」。
- `_footer_zones()` 提供可查询清单，供 `/status` 与诊断使用。

## 2. 与策划报告「不做清单」的对照

全部遵守：不换渲染基座、不做备用屏/全屏渲染切换（P3 只做低动画档位）、不实现
`auto` 分类器与 `dontAsk`、不照搬 Claude 鼠标捕获模型、不写回 `~/.claude`、不重建
插件/市场体系、不做「超集」宣称、不把相关回归集合替换为全量 pytest 结论。

**`>` 的实现是刻意的语义等价而非逐字对齐**：CC 写终端原生 scrollback，Tuan 落
临时文件 + 剪贴板（同样可搜索、可粘贴），理由是避免与自管 DECSET/DECRST 及双缓冲
diff 交互。这正是报告 6.2「只能借语义、不能照搬实现」的一条实例。

## 3. 验收

`tests/test_regressions_tui_keys.py`（35 项）：键位上下文与新格式、热加载 mtime、
绑定与 filter 语义、反斜杠续行（奇/偶）、草稿往返、模式循环不含 yolo、转写导出、
动画档位与间隔、底栏分区与来源标记、帮助一致性。

施工前/后的合并回归集合（含前 12 轮全部回归、Hermes 键鼠、footer、动画、slogans）
见本轮提交说明。

## 4. 资产不退化清单

- Hermes 键鼠契约与 `docs/HERMES_MOUSE_MAPPING.md` 一字未动；鼠标四态、加速状态机、
  precision sticky、三通道解码、`_wheel_owner` 全部保留。
- 前 12 轮的模型调用 / SSE / 韧性 / 输出桥接修复链一字未动。
- `git` 署名恒为 `kino-koki`；纯 Python、单仓库、无 Node 工具链。
