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
- **自配一套 SMIL 动画**（TUAN 原创，非 Feather 内容）：
  - 流动描边：`stroke-dasharray="1.25L 0.25L"` + `stroke-dashoffset` 线性
    `0 → -1.5L`、2.4s 循环，轮廓始终 80% 以上可见，缺口沿路径匀速行进；
  - 输出：三条文字行以不同相位依次长出；
  - 思考：**参考 DeepSeek 官方「运行中」点阵环规格**（见下节），
    8 条引脚 = 8 格，125ms/格、1s 一圈、四档渐隐尾迹；
  - 工具：整体 `-7° → 7° → -7°` 缓动摆动（拧动）；
  - 联网：经线左右扫动 + 纬线扫描线上下扫，均在圆形 `clipPath` 内。
  - 周期 2.4s（流动/摆动/扫描）与 1s（点阵环）在 12s 处闭合，循环无跳帧。
- 少量同色辅助线条（文字行、动态经线、扫描线）用于承载动画。

装配可复现：`python scripts/icons-animate-svg.py`；动画演示 GIF 由
`python scripts/icons-animated-gif.py` 生成（逐帧展开与 SMIL 同源相位，
120 帧 × 100ms = 12s 闭合周期；每张卡片底部同时显示终端 Braille 帧）。

## 思考动效的参考来源：DeepSeek 官方点阵环

参考 `@deepseek-ai/dsh-client-ui-primitives` 的 `StateDot`（state=ongoing）
产物规格：10×10 点阵、8 个 2×2 方块围成一圈
`[[0,0],[4,0],[8,0],[8,4],[8,8],[4,8],[0,8],[0,4]]`；
每格 `animation-delay = (i - 8) * 125ms`，周期 1s（8 格一圈）；
静止 `opacity .15`，关键帧 `1 / .6 / .35 / .15`（每档 12.5% = 125ms）。

TUAN 把 Feather `cpu.svg` 的 **8 条引脚**按顺时针映射成这 8 格（几何逐字
保留），用 `calcMode="discrete"` 的 8 档 `values` + 负 `begin` 精确复刻
「一圈亮点带渐隐尾巴绕行」；芯片核心改为静态，外框仍用共性流动描边。
**只借动画规格，不借品牌色** —— 颜色始终是 TUI 的 plan 语义纯色，
没有引入 DeepSeek 品牌蓝。终端侧 `terminal.py` 的 thinking 帧同步换成
Braille 8 点位顺时针 3 点弧（Braille 天然 8 点位，终端无 opacity，
用连续 3 点表达尾迹），与 SVG 的 8 格 / 1s 一圈同语义。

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
