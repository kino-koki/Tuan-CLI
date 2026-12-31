# 四类纯色动态图标：在 PowerShell / Linux Shell / macOS 终端真正跑起来

> 承接 `TUI_ICONS_AND_LAYOUT.md`。本轮把图标从「TUI 内的字符帧」推进到
> **独立跨平台终端动画**：不依赖 TUI、不依赖 prompt_toolkit、不依赖第三方库，
> 只用 Python 标准库 + ANSI/VT 转义序列，在三种终端里以自己的时钟连贯运行。

## 1. 两种运行形态，同源相位

| 形态 | 驱动 | 适用 |
|---|---|---|
| `tui/icons/terminal.py` | prompt_toolkit `_animate` 心跳 (90ms) | TUI 全屏内的状态行、工具行、底栏 |
| `tui/icons/live.py` | 独立 `time.monotonic()` 时钟 | 裸终端里的独立动画（本轮新增） |

两者共用 `ICON_SPECS.frames` 的 8 相位序列，SVG 的 SMIL 动效是同一套相位的
矢量表达；所以「精美纯色 SVG / 终端 Braille 帧 / 独立 live 动画」三者是同一个
图标的三种呈现，而不是三套东西。

## 2. 配色：TUI 图标层低饱和和谐色（不在 Web UI 展现）

线稿**仅给 TUI 设计，Web UI 不展现**，因此也不套 Web 工作台的暖纸/橄榄/苔绿色板，
也不用高饱和强调亮色。四类颜色取 `tuan_cli/tui/common.py::_STYLE_DICT` 的
图标层键（`common.py::_mute_icon()` 把语义色与正文灰混合降饱和），经
`icons/palette.py` 单一来源解析（`ICON_SPECS[kind].style` 的 `class:icon*`），
与终端帧、`live.py` 的 ANSI 序列、GIF 演示完全同源：

| 类别 | TUI class | 柔和色 | 可见动效（默认 `dsh`） |
|---|---|---|---|
| 输出 | iconoutput | 雾蓝 `#ACC5E1` | 8 相位 3 点弧 + 4 级亮度呼吸 |
| 思考 | iconthinking | 灰紫 `#DBB4E1` | 8 相位 3 点弧（错位）+ 4 级亮度呼吸 |
| 工具 | icontool | 米沙 `#D9C8A1` | 8 相位 3 点弧（错位）+ 4 级亮度呼吸 |
| 联网 | iconsearch | 灰绿 `#B6D4BD` | 8 相位 3 点弧（错位）+ 4 级亮度呼吸 |

16 色档统一降级到默认浅灰前景（ANSI 基本色没有低饱和色，强行映射会重新
变鲜艳）；256 色及以上由 `_xterm256()` 取柔和近似。

`'纯色'` 的检验是机器可断言的：每个 SVG 的 `stroke` 只允许一个色值且
`fill="none"`；工作台/graph/phone 前端不引用它们，`/assets/` 拒绝 `.svg`
（见 `docs/TUI_ICONS_LINE.md` 的适用范围一节）。历史上的实心填充版本与
Web Workbench 配色已被这版线条样式取代。

## 3. 三端启动

```powershell
# PowerShell 5.1 (conhost) / PowerShell 7 / Windows Terminal
.\scripts\icons-live.ps1
.\scripts\icons-live.ps1 -Frames 40 -Ascii
```

```sh
# Linux Shell / macOS Terminal / iTerm2
./scripts/icons-live.sh
./scripts/icons-live.sh --frames 40 --ascii
```

```text
# 三端等价的直接入口（也便于 CI）
python -m tuan_cli.tui.icons.live --caps
python -m tuan_cli.tui.icons.live --interval 0.09 --kind search
```

`--caps` 打印探测到的能力；`--frames N` 跑 N 帧后退出；`--ascii` 强制 ASCII
降级；`--color truecolor|256|16|none` 强制颜色档；`--kind` 只看一类。

## 4. 跨平台差异是怎么被抹平的

| 终端 | 关键差异 | 处理 |
|---|---|---|
| PowerShell 5.1 / conhost | 不解析 ANSI；OEM 代码页；字体常缺 U+2800 | `enable_windows_vt()` 用 `SetConsoleMode(ENABLE_VIRTUAL_TERMINAL_PROCESSING=0x0004)`；`SetConsoleCP/OutputCP(65001)`；`.ps1` 里同步设 `[Console]::OutputEncoding` 与 `chcp 65001`；自动 `glyphs=ascii` |
| Windows Terminal / pwsh 7 | 已支持 VT + truecolor | `WT_SESSION` → `truecolor` + `braille`，VT 设置幂等 |
| macOS Terminal / iTerm2 | `COLORTERM` 常缺失；`TERM_PROGRAM` 是主要信号 | `TERM_PROGRAM=iTerm.app / Apple_Terminal` 或 `TERM=*256color` → `truecolor` |
| Linux xterm / tmux / screen | 通常带 `COLORTERM=truecolor` | 直接 `truecolor` |
| Linux 控制台 / `TERM=dumb` | 仅 16 色 | `color=16`，`_BASIC` 近似映射；`.sh` 给 `TERM` 兜底 |

能力探测是纯函数 `detect_capabilities(env=..., is_tty=...)`，可用环境变量
`TUAN_ICON_COLOR` / `TUAN_ICON_GLYPHS` 强制覆盖；`_xterm256()` 把工作台纯色
映射到 xterm 立方索引供 256 色档，`colorize()` 负责各档序列。

## 5. 「动态连贯」的具体做法

- **原地重绘**：固定 4 行输出区（每类一行：图标 + 标签 + 流动条）。首帧发
  `ESC[?25l` 隐光标并预留 4 行；之后每帧 `ESC[4A` 上移 4 行、逐行 `ESC[2K`
  清行再重写。不刷屏、不堆叠历史、不撕裂半帧（整帧一次 `write` + `flush`）。
- **单一时钟**：帧号 `int((monotonic - t0) / interval)` 推导，而不是「睡一觉
  +1」。慢帧不累积漂移，快帧自动追上，长时间运行相位稳定。
- **四类独立相位**：`_bar()` 每类偏移 2 格、三角波首尾相接（不是跳变），
  Braille/ASCII 帧各自 8 相位循环；四类同屏但节奏可辨。
- **纯色不靠多色**：每行只有该类别的单一工作台色，填充段用 `#`、未填充用
  `-`，颜色值全程不变；`16` 色档映射到基本色，`none` 档完全无色。
- **优雅退出**：Ctrl+C / EOF / `--frames` 用尽都会发 `ESC[0m` + `ESC[?25h`
  恢复光标与颜色并换行，不留残帧、不吞提示符。

## 6. 验证

- 伪终端 (pty) 实跑 8 帧：8 帧输出、7 次 `ESC[4A`、32 次 `ESC[2K`、四个标签
  齐全、olive truecolor 序列正确、退出时恢复光标。
- 能力矩阵断言：Windows Terminal / 老 conhost / iTerm2 / Apple Terminal /
  Linux xterm / Linux 控制台六档。
- ASCII 档断言输出中**不含**任何 U+2800 字符（豆腐块防护）。
- `tests/test_round15_regressions.py` 覆盖 SVG 单色与 SMIL、能力探测、颜色档、
  帧序列、连贯时钟、包装脚本与资产不退化。

## 6.1 线条样式、TUI 专属配色与可见动画预设

四个 SVG 的**设计源**已换成 MIT 仓库 Feather 的现成线条几何（见
`icons/svg/ATTRIBUTION.md`），并自配 SMIL 动画；本文件关于 `live.py`
跨平台渲染、`PALETTE` 四色、帧相位与 ANSI 原地重绘的描述继续成立 ——
`live.py` 不读 SVG 文件。动效由 `--preset` / `TUAN_TUI_MOTION` 选择
`icons/motion.py` 的六套预设（默认 `dsh`），字形按帧序列**明显推进**；
`claude`/`codex` 额外对状态文字做 3 字亮带 shimmer（同色向白提亮），
`claude`/`hermes` 行尾显示 `⏱ Ns` 已用时间。无活动条，帧内容不变时
才跳过重绘。`--caps` 会打印生效预设。演示 GIF 12 帧 × 100ms 单行四格。
详见 `docs/TUI_MOTION_PRESETS.md`。

## 7. 不做清单

不改 TUI 渲染基座、不动 Hermes 键鼠契约、不用 Sixel/iTerm2/Kitty 图形协议
（那需要在终端里栅格化 SVG，与双缓冲 diff、tmux/SSH、三端一致性全部冲突）、
不引入第三方依赖、不把 Braille 强制塞给缺字体的老 conhost。
