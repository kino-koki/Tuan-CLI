# 线条样式 SVG 图标：MIT 现成资产 + 自配动画 + GIF

> 承接 `TUI_ICONS_LIVE.md`。本轮把四个 SVG 的**设计源**换成从 MIT 开源仓库
> 直接下载的现成线条图标，并自配一套连贯动画；同时产出可直接查看的 GIF。
> **适用范围仅 TUI**：颜色是 TUI 语义纯色，线稿不进入 Web UI。

## 1. 来源与合规

仓库：[feathericons/feather](https://github.com/feathericons/feather)，MIT
（Copyright (c) 2013-2023 Cole Bemis）。许可全文随资产放在
`tuan_cli/tui/icons/svg/LICENSE-feather.txt`，选取理由与修改清单在
`ATTRIBUTION.md`。MIT 要求的版权与许可声明因此完整保留。

| 类别 | Feather 文件 | 选取理由 | TUI 图标层柔和色 |
|---|---|---|---|
| output | `message-square.svg` | 圆角对话气泡 + 尾巴 = 模型输出 | 雾蓝 `#ACC5E1` |
| thinking | `cpu.svg` | 芯片 + 引脚 = 推理/计算 | 灰紫 `#DBB4E1` |
| tool | `tool.svg` | 现成扳手轮廓 = 调用工具 | 米沙 `#D9C8A1` |
| search | `globe.svg` | 地球经纬 = 联网 | 灰绿 `#B6D4BD` |

原始 `<path>/<rect>/<line>/<circle>` 几何**逐字保留**；只把
`stroke="currentColor"` 换成 **TUI 图标层低饱和和谐色**
（`common.py::_mute_icon()` 把语义色与正文灰混合，`icons/palette.py` 单一来源，
`fill="none"`、线宽 2、圆角端点不变），
补 `<title>/<desc>/role/aria-label`，再加动画与少量同色辅助线条。

## 2. 可见动画（DSH 式，不是几乎看不出来）

用户纠偏：微呼吸 / 单点微动太静，要的是 DSH 那样**明显在动**的动画，
并参照 Claude Code 与其他优秀开源 Agent TUI。现由
`icons/motion.py` 提供六套可切换预设（默认 `dsh`），完整来源与规格见
`docs/TUI_MOTION_PRESETS.md`。

| 项 | 值 |
|---|---|
| 预设 | `dsh` / `claude` / `codex` / `hermes` / `opencode` / `minimal` |
| 默认 `dsh` | 8 相位 Braille 3 点弧（DSH 8 格追逐等价），120ms/格，一圈 ≈960ms |
| SVG | DSH 1.5s 旋转圆弧（12→24→12 dash、偏移首尾为 0）+ Claude Code 1.44s scale 呼吸 + 2.88s 亮度波，共 7 个 SMIL |
| GIF | 单行四格、12 帧 × 100ms = 1.2s 闭合，圆弧每帧 30° |
| 附加 | `claude`/`codex` 文字亮带 shimmer；`claude`/`hermes` `⏱` 已用时间 |

`terminal.py` 的 `motion_glyph` / `motion_step` 按预设帧序列推进，
`render.py` 把 `preset=_p.motion_preset()` 传入 `icon_fragment`；
`step_at()` 用累积真实毫秒而非整除心跳，所以 120ms 的预设在 90ms
心跳下得到 `0,0,1,2,3,3,…` 的节奏，一圈仍贴合 DSH 官方 1s。
`reduced` 档传 360ms 心跳保持同样真实时间节奏，`static`/`off` 冻结首帧。

四类每类有独立帧集（起始相位不同），一眼能分辨在做什么；思考审计标题
（`state.py::end_stream`）也改用同一 `motion_glyph` 基线。
`palette.py` 仍是唯一色源，shimmer 只是同色向白提亮，不引入新色；
16 色档颜色统一浅灰，但字形仍明显在动。

```sh
python scripts/icons-animate-svg.py            # 重新生成四个可见动效 SVG
python scripts/icons-animated-gif.py --preset dsh --out tuan-icons-motion.gif
/icons motion claude                          # 会话内切换
```

演示 GIF 用统一调色板避免局部色表漂移，相邻帧平均像素差 2.4–6.8/255
（微动版仅 1.2–1.7/255），约 65KB，明显看得出圆弧在转。
`frame_svg` / `flow` / `sway` / `ds_dot` 保留为**设计源复现工具**，
不再用于这张 GIF。

## 2.1 配色：TUI 图标层低饱和和谐色

四类**不再用高饱和强调亮色**。`common.py::_mute_icon()` 按
`0.35×语义色 + 0.65×正文灰 #D4D4D4` 混合出明度接近（0.74–0.79）、
彼此和谐的雾蓝 `#ACC5E1` / 灰紫 `#DBB4E1` / 米沙 `#D9C8A1` /
灰绿 `#B6D4BD`，作为 `_STYLE_DICT` 的 `icon*` 键；`palette.py` 是唯一读取点，
SVG stroke、`live.py::PALETTE`、GIF 演示因此自动同源。输入仍是 TUI 自己的
语义色与正文色，改 TUI 主题时无需改图标。`fallback_matches_theme()` 自检
回退常量不漂移。16 色档统一降级到默认浅灰前景（ANSI 基本色里没有低饱和色，
强行取 cyan/magenta/yellow/green 会重新变鲜艳），靠标签与字形区分类别。

## 2.2 已收起的参考：DeepSeek 官方点阵环

上一轮参考 `@deepseek-ai/dsh-client-ui-primitives` 的 `StateDot`
（10×10 点阵、8 格 × 125ms、1s 一圈、四档渐隐）实现过 thinking 点阵环，
因观感过于繁杂已下线；`ds_dot` / `DS_LEVELS` 作为复现工具保留。
只借过动画规格、从未借品牌色，颜色始终取自 TUI 图标层。

## 3.1 TUI 专属，Web UI 不展现

线稿只服务于 TUI：色值来自 `common.py::_STYLE_DICT` 的图标层键
（`iconoutput`/`iconthinking`/`icontool`/`iconsearch`，由深底语义色降饱和派生），
GIF 也换成 TUI 深底 `#1E1E1E` 呈现；Web 工作台、graph/phone 前端不引用这些
SVG，`web/server.py` 的 `/assets/` 显式拒绝 `.svg`，静态目录只有 logo PNG。
回归测试同时断言前端无引用、`/assets/*.svg` 返回 404。

## 4. 与终端侧的关系（不变）

`terminal.py`（TUI 内 Braille 帧）与 `live.py`（跨平台独立 ANSI 动画）
读的是 `ICON_SPECS.frames` / `PALETTE`，**不读 SVG 文件**。所以换设计源不影响
PowerShell / Linux / macOS 里的动态终端渲染；四类色板与相位语义保持一致。
`/icons status`、`c-y`、Hermes 键鼠契约、前 15 轮修复链均不退化。

## 5. 验收

`tests/test_round16_regressions.py` 覆盖：MIT 许可与署名文件、原始几何逐字保留、
单色 stroke + fill none、SMIL 无限循环与流动描边首尾等价、相位闭合、
GIF 生成器同源性与可运行、既有资产不退化。
