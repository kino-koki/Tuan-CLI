# 图标来源与署名 (Feather / MIT)

`tuan_cli/tui/icons/svg/` 下四个 `*.svg` 的**基础几何**下载自
[feathericons/feather](https://github.com/feathericons/feather)（默认分支 `main`），
仓库许可证为 **MIT**（Copyright (c) 2013-2023 Cole Bemis），全文见同目录
`LICENSE-feather.txt`。MIT 允许使用/复制/修改/再分发，条件是保留版权与许可
声明 —— 本文件与许可副本即为该条件的履行。

## 选取（四类各自最合适的现成线条图标）

| TUAN 类别 | Feather 文件 | 为什么是它 | TUI 语义纯色 |
|---|---|---|---|
| output 输出 | `message-square.svg` | 圆角对话气泡 + 尾巴，正是「模型输出」的通用语汇 | primary `#63A8F8` |
| thinking 思考 | `cpu.svg` | 芯片 + 引脚，比"灯泡/问号"更贴推理/计算过程 | plan `#E879F9` |
| tool 工具 | `tool.svg` | 现成扳手轮廓，直接对应「调用工具」 | warning `#E3B341` |
| search 联网搜索 | `globe.svg` | 地球经纬 = 联网，比放大镜更贴"出网"语义 | success `#7ED492` |

## 做了哪些修改

原始几何（`<path>` / `<rect>` / `<line>` / `<circle>` 的 `d`/坐标）**逐字保留**，
只做以下装配：

- `stroke="currentColor"` → **TUI 自己的语义纯色**（`primary/plan/warning/success`，
  来自 `tuan_cli/tui/common.py` 的 `_STYLE_DICT`，经 `icons/palette.py` 单一来源
  取值）；`fill="none"`，
  `stroke-width=2`、圆角端点/连接保持不变（仍是纯线条样式，无渐变/无多色）。
- 补 `<title>` / `<desc>` / `role` / `aria-label`。
- **自配一套 SMIL 动画**（TUAN 原创，非 Feather 内容）：
  - 流动描边：`stroke-dasharray="1.25L 0.25L"` + `stroke-dashoffset` 线性
    `0 → -1.5L`、2.4s 循环，轮廓始终 80% 以上可见，缺口沿路径匀速行进；
  - 输出：三条文字行以不同相位依次长出；
  - 思考：核心呼吸 + 8 条引脚按四相位负 `begin` 错开脉冲；
  - 工具：整体 `-7° → 7° → -7°` 缓动摆动（拧动）；
  - 联网：经线左右扫动 + 纬线扫描线上下扫，均在圆形 `clipPath` 内。
  - 周期 2.4s（流动/摆动/扫描）与 1.6s（脉冲）在 4.8s 处闭合，循环无跳帧。
- 少量同色辅助线条（文字行、动态经线、扫描线）用于承载动画。

装配可复现：`python scripts/icons-animate-svg.py`；动画演示 GIF 由
`python scripts/icons-animated-gif.py` 生成（逐帧展开与 SMIL 同源相位，
48 帧 × 100ms = 4.8s 闭合周期）。

## 适用范围：仅 TUI，Web UI 不展现

这四张线稿**是为 TUI 设计的**，不是 Web 工作台资产：

- 颜色取 TUI 深底语义色板，不取 Web 工作台的橄榄/苔绿暖纸色系；
- 工作台页面、graph/phone 前端均不引用 `tuan_cli/tui/icons/svg/`；
- `tuan_cli/web/server.py` 的 `/assets/` 路由显式拒绝所有 `.svg` 请求，
  且其静态目录只有 `tuan-logo-mask.png`，线稿没有进入浏览器的路径；
- GIF 是给使用者查看动效的演示产物（TUI 深底），也不是 Web UI 资源。

终端侧（`terminal.py` 的 Braille 帧、`live.py` 的独立 ANSI 渲染器）沿用
TUAN 自有的四套相位与同一套 TUI 色板，与 Feather 几何无关，不受本署名影响。
