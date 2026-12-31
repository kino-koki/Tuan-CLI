# TUI 可见动画预设（DSH / Claude Code / Codex / OpenCode / Hermes）

用户纠偏：前几轮的「微呼吸 / 单点微动」**几乎看不出来**，要的是 DSH 那样
明显在动的动画，并参照 Claude Code 与其他优秀开源 Agent TUI。本轮把动效
抽象成 `tuan_cli/tui/icons/motion.py` 的可切换预设，**默认 `dsh`**，
同步落到 TUI 上屏、独立三端渲染器、SVG 设计源与 GIF 演示。

## 借鉴来源（公开可核对的规格）

| 来源 | 关键规格 | 本轮取用 |
|---|---|---|
| DSH `@deepseek-ai/dsh-client-ui-primitives` `StateDot(state=ongoing)` 旧版 | 10×10 点阵 8 个 2×2 方块围成一圈 `[[0,0],[4,0],[8,0],[8,4],[8,8],[4,8],[0,8],[0,4]]`；`animation-delay=(i-8)*125ms`，1s 一圈；静止 `.15`，关键帧 `1/.6/.35/.15` | 8 格追逐 → Braille 8 点位顺时针 3 点弧（主点 + 2 点尾迹），960ms 一圈 |
| DSH `StateDot` 新版（Agent Note: 纯色标记与旋转 loading） | `ongoing` 默认 14px，25% 完整圆环 + tertiary label 灰色圆弧；**1.5s 持续旋转**；圆弧 12→24→12 dash；**偏移首尾都为零**避免循环边界重置 | SVG/GIF 的旋转圆弧规格；否决像素追逐的理由（方块不沿用圆形语言）也一并记录 |
| Claude Code `SpinnerGlyph` / `GlimmerMessage` | 6 字符 `· ✢ ✳ ✶ ✻ ✽` 正反镜像，120ms/帧，1.44s 一次呼吸；50ms 主时钟驱动 6 条子动画；shimmer **只涂 3 字**亮带；3s stalled 阈值 + 2s RGB 插值；`reducedMotion` 切断时钟；187 条等待文案 | `claude` 预设（含窄宽度 locale 的 Braille 等价集）、`shimmer_band()`、1.44s scale 呼吸 |
| Codex CLI（Rust + ratatui） | **cosine 波 shimmer** 扫过状态文字：`brightness=cos(position-time)`，TrueColor 向背景色逐字符混合，单 `•` 不是 frame-based spinner；基本终端 `•`/`◦` 交替降级 | `codex` 预设、16 色档 bullet 降级 |
| OpenCode `mini.work_spinner` | 15 个 spinner ID（`block-soft-sweep`、`block-low-comet`、`quadrant-orbit` 等）；`▁▂▃▄▅▆▇█` pulsing bar 属同类 block 语言 | `opencode` 预设的 block pulsing bar |
| Hermes Agent | `⠋⠙⠹…` Braille 忙碌动画，**思考与工具阶段用不同盲文帧集**；`/statusbar indicator` 颜文字/emoji 帧；ASCII `| / - \`；状态栏 `⏱ Ns` 已用时间 | `hermes` 预设、`ASCII_FALLBACK`、`format_elapsed()` |
| Agent Visual Identity Reference | `braille` / `circle` / `block` / `eye-animate` / `none` / `random` spinner styles；`{L}{R}` 面部模板 | 预设分级与「每类独立帧集」的设计校验 |

终端是字符网格，不照搬像素/圆弧绘制，而是取**同一运动语言**的等宽字符帧序列；
每类活动仍给独立帧集，一眼能分辨在做什么。

## 预设表

| 预设 | 默认 | 帧 | 每帧 | 附加 |
|---|---|---|---|---|
| `dsh` | ✅ | 8 相位 Braille 3 点弧 | 120ms（90ms 心跳折算，一圈 ≈960ms） | 四类起始相位互异 |
| `claude` | | 10 帧 `· ✢ ✳ ✶ ✻ ✽` 正反镜像 | 120ms | 3 字亮带 shimmer + `⏱` 已用时间；中文 locale 走 `CC_NARROW` |
| `codex` | | `•`/`◦` | 100ms | cosine 波文字 shimmer（truecolor 逐字符提亮） |
| `hermes` | | 10 帧 Braille | 100ms | 思考/工具不同帧集 + `⏱` 已用时间 |
| `opencode` | | 14 帧 block pulsing bar | 100ms | 四类相位偏移 |
| `minimal` | | 2 相位单点微动 | 1440ms | 保留给偏好静止的用户（前几轮口径） |

**宽度安全**：默认帧取自 U+2800 Braille 块（East Asian Width = N，恒占 1 列）。
`claude` 原文 6 字符是 ambiguous 宽度，中文/日文/韩文 locale 自动走
`CC_NARROW`（`.` + Braille），不会撑歪底栏。ASCII 降级表按预设同相位提供。

## 切换方式

```
/icons motion                     # 查看当前预设与可选列表
/icons motion dsh                 # 切换（并写入 ui.motion_preset）
/icons motion cycle               # 按预设表循环
TUAN_TUI_MOTION=hermes tuan       # 环境变量覆盖
python -m tuan_cli.tui.icons.live --preset codex   # 独立三端预览
python scripts/icons-animated-gif.py --preset claude  # 生成演示 GIF
```

`prefs.motion_preset()` 优先级：`TUAN_TUI_MOTION` > `config.yaml` 的
`ui.motion_preset` > 默认 `dsh`；非法值一律回退 `dsh`（fail-safe）。
`animation_profile` 仍是总闸：`static` / `off` / `reduced` 分别冻结首帧、
隐藏图标、按 360ms 心跳保持同一真实时间节奏。

## 落地层与单一来源

| 层 | 文件 | 职责 |
|---|---|---|
| 预设注册表 | `icons/motion.py` | 帧集、周期、shimmer 亮带、已用时间、ASCII 降级 |
| 档位偏好 | `ui/prefs.py` | `motion_preset` / `set_motion_preset` / `cycle_motion_preset` |
| TUI 上屏 | `icons/terminal.py` | `motion_glyph` / `motion_step` / `icon_fragment` |
| 渲染接线 | `tui/render.py` | `_icon_frag` 传 `preset=_p.motion_preset()` |
| 审计面板 | `tui/state.py` | 思考标题用同一 `motion_glyph` 基线 |
| 独立三端 | `icons/live.py` | 预设帧 + shimmer + `⏱`，`--preset` / `--caps` |
| SVG 设计源 | `scripts/icons-animate-svg.py` | DSH 1.5s 旋转圆弧 + CC 1.44s 呼吸 scale + 亮度波 |
| GIF 演示 | `scripts/icons-animated-gif.py` | 12 帧 × 100ms = 1.2s 闭合，`--preset` |

`palette.py` 仍是唯一色源：shimmer 只是**同一色相向白提亮**，不引入新色，
TUI 图标层低饱和和谐色（雾蓝 / 灰紫 / 米沙 / 灰绿）不变；Web UI 继续
不展现这四张 SVG（`web/server.py` 拒绝所有 `.svg` 请求）。

## 不做什么

- 不恢复已下线的旧流动描边（`dashoffset 0;-<L>`）、8 格离散点阵引脚动画、
  扳手大幅摆动、经纬扫描线、终端活动条、2×2 总览 GIF 与终端帧对照行；
- 不引入 Claude Code 的 terracotta / DeepSeek 品牌蓝等外来品牌色；
- 不新增线程或心跳，`_moon_frame` 与 `prefs.animation_interval` 仍是唯一时钟；
- 不改 `config.yaml` 之外的持久化路径，不改 git 署名口径。
