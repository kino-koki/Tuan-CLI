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

## 2. 轻微会动（轻微，但不表演）

TUI 是常驻界面，不需要表演式动效；但只有亮度起伏又太静。流动描边、8 格
点阵环、大幅摆动、扫描线、活动条、2×2 总览 GIF 保持下线，**布局恒定**，
现在只剩两样极轻的变化叠加：

| 项 | 值 |
|---|---|
| 亮度 | `0.97;0.99;1;0.99;0.97`（4 级三角波，±3%） |
| 字形 | 一个 Braille 点在相邻两格间挪动（2 相位，1.44s 一格） |
| SVG | `opacity` 微呼吸 + `translate 0 0;0.35 0;0 0` spline 位移（1.5% 尺寸） |
| 周期 | `2.88s`（心跳 90ms × 8 帧/亮度级 × 4 级） |
| GIF | 单行四格、8 帧 × 360ms = 2.88s 精确闭合 |

`terminal.py` 的 `MICRO_FRAMES` 给每类一个独立点位对，两个字符**只差 1 个
Braille 点位**（popcount 都是 1 = 点在移动，不是忽明忽暗）；
`micro_step()` 每 16 心跳（1.44s）挪一格，比 `breath_step()` 的每 8 心跳
慢一倍，所以一轮 32 心跳里只有 4 个画面、每次只变一样。四类基线互不相同，
顺带修掉极简收敛后 thinking 与 search 上屏同为 `⠇` 无法区分的问题；
思考审计标题也改用同一 `micro_glyph` 基线。

`common.py` 的 `BREATH_STEPS` / `BREATH_MULTIPLIERS` 生成 `_ICON_BREATH`
（`iconoutput0..3` 等 16 个键）；`palette.py::TUI_BREATH_HEX` 是唯一读取点，
`live.py::colorize(..., step)`、`terminal.py::breath_step()`、GIF 演示同源。
16 色档没有低饱和亮度级，颜色保持统一浅灰，但**字形仍轻微会动**。
`live.py` 依旧亮度/字形都不变时跳过重绘，无活动条。

```sh
python scripts/icons-animate-svg.py            # 重新生成四个微动 SVG
python scripts/icons-animated-gif.py --out tuan-icons-micro.gif
```

演示 GIF 的 8 帧把 0.35 单位位移**分摊到每帧约 0.09 单位**，避免某一帧
突然"动一下"：相邻帧平均像素差 1.2–1.7/255 且彼此接近，首尾也闭合；
无重复帧、无卡片、无对照行、无文字，约 30KB。`frame_svg` / `flow` /
`sway` / `ds_dot` 等相位函数保留为**设计源复现工具**（回归与可复现性），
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
