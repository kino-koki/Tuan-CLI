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

## 2. 自配的一套动画（TUAN 原创，非 Feather 内容）

**流动描边**是共性骨架：`stroke-dasharray="1.25L 0.25L"`（L≈路径长度），
`stroke-dashoffset` 线性 `0 → -1.5L`、2.4s 无限循环。首帧是完整线条轮廓，
之后只留一段 0.25L 的缺口沿路径匀速行进 —— 轮廓始终 80% 以上可见，
既连贯流动又不会变成"残缺半截图标"（早期用 `L L` 的版本会擦掉大半图形）。

四类各自的独立动效：

- **输出**：气泡描边流动 + 三条文字行按不同相位依次长出（逐行输出）。
- **思考**：芯片外框流动 + **DeepSeek 官方点阵环**（8 格 × 125ms、1s 一圈、
  四档渐隐尾迹，详见下节）；核心静态。
- **工具**：扳手描边流动 + 整体 `-7° → 7° → -7°` spline 缓动摆动（拧动）。
- **联网**：地球外圈流动 + 动态经线左右扫动 + 纬线扫描线上下扫，均在圆形 `clipPath` 内。

周期 2.4s（流动/摆动/扫描）与 1s（点阵环）在 **12s** 处闭合
（2.4×5 = 1×12 = 12），循环无跳帧。全部是 SMIL，浏览器/设计工具打开 SVG 即自动播放，零 JS、零外部依赖。

## 3. 可复现装配与 GIF

```sh
python scripts/icons-animate-svg.py            # 重新生成四个带 SMIL 的 SVG
python scripts/icons-animated-gif.py --out tuan-line-icons.gif
```

GIF 生成器不是"录屏"：它把与 SMIL **同源相位**的状态逐帧展开成静态 SVG
（`flow` / `sway` / `ds_dot` 与 SMIL 的 `values`/`dur`/`keySplines`/负 `begin`
 对应；`ds_dot` 与 SVG 装配脚本共用同一套常量，不是复制），
CairoSVG 栅格化后由 Pillow 拼成 2×2 总览，120 帧 × 100ms = 12s 闭合周期、
无限循环、`disposal=2`；每张卡片底部展示当前相位的终端 Braille 帧。
GIF 时长以 10ms 为单位，125ms 会被量化成 120ms 破坏闭合，故采样步长取
100ms（SMIL 侧仍保留官方 125ms/格规格）。因此 GIF 里看到的四类动效，
就是 SVG 在浏览器里的动效。

## 2.0 配色：TUI 图标层低饱和和谐色

四类**不再用高饱和强调亮色**。`common.py::_mute_icon()` 按
`0.35×语义色 + 0.65×正文灰 #D4D4D4` 混合出明度接近（0.74–0.79）、
彼此和谐的雾蓝 `#ACC5E1` / 灰紫 `#DBB4E1` / 米沙 `#D9C8A1` /
灰绿 `#B6D4BD`，作为 `_STYLE_DICT` 的 `icon*` 键；`palette.py` 是唯一读取点，
SVG stroke、`live.py::PALETTE`、GIF 演示因此自动同源。输入仍是 TUI 自己的
语义色与正文色，改 TUI 主题时无需改图标。`fallback_matches_theme()` 自检
回退常量不漂移。16 色档统一降级到默认浅灰前景（ANSI 基本色里没有低饱和色，
强行取 cyan/magenta/yellow/green 会重新变鲜艳），靠标签与帧相位区分类别。

## 2.1 思考动效：参考 DeepSeek 官方点阵环

参考 `@deepseek-ai/dsh-client-ui-primitives` 的 `StateDot`（state=ongoing）：
10×10 点阵、8 个 2×2 方块围成一圈，每格 `animation-delay = (i-8)*125ms`、
周期 1s（8 格一圈），静止 `opacity .15`，关键帧 `1/.6/.35/.15`（每档
12.5% = 125ms）。TUAN 把 `cpu.svg` 的 8 条引脚按顺时针映射成这 8 格，
用 SMIL `calcMode="discrete"` 8 档 + 负 `begin` 复刻「亮点带渐隐尾巴绕行」。

**只借动画规格，不借品牌色**：颜色仍是 TUI plan 语义纯色；终端侧
`terminal.py` 的 thinking 帧同步换成 Braille 8 点位顺时针 3 点弧
（Braille 天然 8 点位，无 opacity 故用连续 3 点表达尾迹），`live.py` 的
ASCII 降级档也改为 8 相位接力点。`icons/palette.py` 新增
`fallback_matches_theme()` 自检（回退常量与 TUI 主题不漂移），由 round18 锁住。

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
