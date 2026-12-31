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
- **自配 SMIL 动画：DSH 旋转圆弧 + Claude Code 呼吸**（TUAN 原创，非 Feather 内容）：
  25% 完整圆环上叠一条 `1.5s` 匀速旋转的灰色圆弧，`stroke-dasharray`
  `12 60;24 48;12 60`（DSH 新版 `StateDot` 12→24→12 规格），
  `stroke-dashoffset 0;-6;0`（**首尾都为零**，循环边界不重置）；再叠
  `1.44s` 的 scale 呼吸 `1 1;1.06 1.06;1 1`（Claude Code `SpinnerGlyph`
  正反镜像的等价表达）与 `2.88s` 的 4 级亮度三角波。共 7 个 SMIL 动画，
  全部 `repeatCount="indefinite"`，**明显在动**。旧流动描边 / 点阵引脚 /
  大幅摆动 / 扫描线保持下线。

装配可复现：`python scripts/icons-animate-svg.py`；演示 GIF 由
`python scripts/icons-animated-gif.py --preset dsh` 生成：**单行四张图标、
12 帧 × 100ms = 1.2s 精确闭合**，圆弧每帧转 30°、dash 12→24→12、
图标呼吸 1→1.06→1；统一调色板，相邻帧平均像素差 2.4–6.8/255。
无 2×2 卡片、无活动条、无终端帧对照行、无文字。

## 动效演进：为什么现在是可见动画

曾参考 `@deepseek-ai/dsh-client-ui-primitives` 的 `StateDot`
（8 格 × 125ms、1s 一圈、四档渐隐）做过 thinking 点阵环，并给四张 SVG
各配流动描边 / 摆动 / 扫描，再加 2×2 总览 GIF 与终端活动条；因观感
**太复杂、太繁杂**全部收起。随后又收敛到「几乎看不出来的微呼吸 / 单点微动」，
用户再次纠偏：要的是 DSH 那样**明显在动**的动画，并参照 Claude Code 与
其他优秀开源 Agent TUI。

现落地为 `icons/motion.py` 的**六套可切换预设**（默认 `dsh`）：

- `dsh`：8 格追逐 → Braille 8 点位顺时针 3 点弧，每类起始相位互异；
- `claude`：6 字符正反镜像呼吸 + 3 字亮带 shimmer + `⏱` 已用时间；
- `codex`：cosine 波文字 shimmer（基本终端 `•`/`◦` 降级）；
- `hermes`：思考/工具不同 Braille 帧集 + `⏱` 已用时间；
- `opencode`：block pulsing bar；
- `minimal`：此前的单点微动，保留给偏好静止的用户。

`/icons motion <名称>` 切换，环境变量 `TUAN_TUI_MOTION` 覆盖，配置落在
`ui.motion_preset`。完整来源、规格与不做什么见 `docs/TUI_MOTION_PRESETS.md`。
`ds_dot` / `DS_LEVELS` / `frame_svg` / `flow` / `sway` 等相位函数保留为
*设计源复现工具*（回归与可复现性），不再进入 SVG 或演示 GIF。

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
