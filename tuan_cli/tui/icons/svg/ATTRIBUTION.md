# 图标来源与署名 (Feather / MIT)

`tuan_cli/tui/icons/svg/` 下四个 `*.svg` 的**基础几何**下载自
[feathericons/feather](https://github.com/feathericons/feather)（默认分支 `main`），
仓库许可证为 **MIT**（Copyright (c) 2013-2023 Cole Bemis），全文见同目录
`LICENSE-feather.txt`。MIT 允许使用/复制/修改/再分发，条件是保留版权与许可
声明 —— 本文件与许可副本即为该条件的履行。

## 选取（四类各自最合适的现成线条图标）

| TUAN 类别 | Feather 文件 | 为什么是它 | TUI 图标层柔和色 |
|---|---|---|---|
| output 输出 | `message-square.svg` | 圆角对话气泡 + 尾巴，正是「模型输出」的通用语汇 | 雾蓝 `#ACC5E1` |
| thinking 思考 | `cpu.svg` | 芯片 + 引脚，比"灯泡/问号"更贴推理/计算过程 | 灰紫 `#DBB4E1` |
| tool 工具 | `tool.svg` | 现成扳手轮廓，直接对应「调用工具」 | 米沙 `#D9C8A1` |
| search 联网搜索 | `globe.svg` | 地球经纬 = 联网，比放大镜更贴"出网"语义 | 灰绿 `#B6D4BD` |

## 做了哪些修改

原始几何（`<path>` / `<rect>` / `<line>` / `<circle>` 的 `d`/坐标）**逐字保留**，
只做以下装配：

- `stroke="currentColor"` → **TUI 图标层低饱和和谐色**
  （`iconoutput/iconthinking/icontool/iconsearch`，由 `common.py::_mute_icon()`
  把 TUI 语义色与正文灰 `#D4D4D4` 混合降饱和得到，经 `icons/palette.py`
  单一来源取值）；`fill="none"`，
  `stroke-width=2`、圆角端点/连接保持不变（仍是纯线条样式，无渐变/无多色）。
- 补 `<title>` / `<desc>` / `role` / `aria-label`。
- **自配 SMIL 动画：极简微动**（TUAN 原创，非 Feather 内容）：
  整组 `opacity` 走 4 级三角波 `0.97;0.99;1;0.99;0.97`，并叠加一条
  `translate 0 0;0.35 0;0 0` 的 spline 缓动位移（`0.35/24 ≈ 1.5%` 图标尺寸，
  小于线宽 2）；同为 `2.88s` 一轮、`repeatCount="indefinite"`。
  无流动描边、无点阵环、无大幅摆动、无扫描线、无旋转 —— **轻微地会动**。

装配可复现：`python scripts/icons-animate-svg.py`；演示 GIF 由
`python scripts/icons-animated-gif.py` 生成：**单行四张图标、8 帧 × 360ms
= 2.88s 精确闭合**；4 级亮度三角波 + 每帧约 0.09 单位的渐进位移，
相邻帧只变一点点、无单帧跳变，无 2×2 卡片、无活动条、无终端帧对照行。
相邻帧平均像素差 1.2–1.7/255，文件约 30KB（此前 120 帧总览版 2.7MB）。

## 动效收敛：为什么下线了点阵环与流动描边

上一轮曾参考 `@deepseek-ai/dsh-client-ui-primitives` 的 `StateDot`
（8 格 × 125ms、1s 一圈、四档渐隐）做 thinking 动效，并给四张 SVG 各配
流动描边 / 摆动 / 扫描，再加 2×2 总览 GIF 与终端活动条。实测观感是
**表演式动效，太复杂、太繁杂**，不适合常驻 TUI 指示行。现已全部收起：

- SVG 每类只剩 `opacity` 微呼吸 + `0.35` 单位极轻位移各 1 个动画；
- `terminal.py::icon_fragment` 上屏字符只在 `MICRO_FRAMES` 的 2 个近邻
  相位间挪**一个 Braille 点**（1.44s 挪一格，2.88s 来回），
  `class:icon*0..3` 切亮度级（±3%，2.88s 一轮）；
- `live.py` 不再输出活动条，且亮度级不变时**跳过重绘**；
- `ds_dot` / `DS_LEVELS` / `frame_svg` / `_bar` 等相位函数保留为
  *设计源复现工具*（回归与可复现性），不再进入 SVG 或演示 GIF；
- DeepSeek 官方规格与 Feather 几何的署名/来源说明依然有效。

随后按「还是要轻微的会动」把静止口径再放开一格：见 `docs/TUI_ICONS_LINE.md`
的「轻微会动」一节。终端受字符网格限制只能用单点 2 相位，
SVG/GIF 则是连续细分位移，三者同一节奏、同一设计意图。

## 适用范围：仅 TUI，Web UI 不展现

这四张线稿**是为 TUI 设计的**，不是 Web 工作台资产：

- 颜色取 TUI 主题内派生的低饱和图标层（明度接近、彼此和谐），
  既不取 Web 工作台的橄榄/苔绿暖纸色系，也不取高饱和强调亮色；
- 工作台页面、graph/phone 前端均不引用 `tuan_cli/tui/icons/svg/`；
- `tuan_cli/web/server.py` 的 `/assets/` 路由显式拒绝所有 `.svg` 请求，
  且其静态目录只有 `tuan-logo-mask.png`，线稿没有进入浏览器的路径；
- GIF 是给使用者查看动效的演示产物（TUI 深底），也不是 Web UI 资源。

## 为什么换成柔和色

原先四类直接取 `primary #63A8F8` / `plan #E879F9` / `warning #E3B341` /
`success #7ED492`，这些是**强调**用的高饱和亮色，放在常驻活动指示行上过于
鲜艳。现在由 `common.py::_mute_icon()` 按 `0.35×语义色 + 0.65×正文灰` 逐通道
混合，得到明度都落在 0.74–0.79 的一组雾色：雾蓝 / 灰紫 / 米沙 / 灰绿。
输入仍是 TUI 自己的语义色与正文色、定义仍在 TUI 的 `common.py`，换主题会
自动跟随；只是把对比从「抢眼」降到「和谐」。16 色终端没有低饱和色，统一
降级到默认浅灰前景，靠标签与帧相位区分，不重新引入鲜艳的 ANSI 基本色。

终端侧（`terminal.py` 的 Braille 帧、`live.py` 的独立 ANSI 渲染器）沿用
TUAN 自有的四套相位与同一套 TUI 色板，与 Feather 几何无关，不受本署名影响。
