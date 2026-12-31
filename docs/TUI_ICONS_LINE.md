# 线条样式 SVG 图标：MIT 现成资产 + 自配动画 + GIF

> 承接 `TUI_ICONS_LIVE.md`。本轮把四个 SVG 的**设计源**换成从 MIT 开源仓库
> 直接下载的现成线条图标，并自配一套连贯动画；同时产出可直接查看的 GIF。
> **适用范围仅 TUI**：颜色是 TUI 语义纯色，线稿不进入 Web UI。

## 1. 来源与合规

仓库：[feathericons/feather](https://github.com/feathericons/feather)，MIT
（Copyright (c) 2013-2023 Cole Bemis）。许可全文随资产放在
`tuan_cli/tui/icons/svg/LICENSE-feather.txt`，选取理由与修改清单在
`ATTRIBUTION.md`。MIT 要求的版权与许可声明因此完整保留。

| 类别 | Feather 文件 | 选取理由 | TUI 语义纯色 |
|---|---|---|---|
| output | `message-square.svg` | 圆角对话气泡 + 尾巴 = 模型输出 | primary `#63A8F8` |
| thinking | `cpu.svg` | 芯片 + 引脚 = 推理/计算 | plan `#E879F9` |
| tool | `tool.svg` | 现成扳手轮廓 = 调用工具 | warning `#E3B341` |
| search | `globe.svg` | 地球经纬 = 联网 | success `#7ED492` |

原始 `<path>/<rect>/<line>/<circle>` 几何**逐字保留**；只把
`stroke="currentColor"` 换成 TUI 语义纯色（`icons/palette.py` 单一来源，
`fill="none"`、线宽 2、圆角端点不变），
补 `<title>/<desc>/role/aria-label`，再加动画与少量同色辅助线条。

## 2. 自配的一套动画（TUAN 原创，非 Feather 内容）

**流动描边**是共性骨架：`stroke-dasharray="1.25L 0.25L"`（L≈路径长度），
`stroke-dashoffset` 线性 `0 → -1.5L`、2.4s 无限循环。首帧是完整线条轮廓，
之后只留一段 0.25L 的缺口沿路径匀速行进 —— 轮廓始终 80% 以上可见，
既连贯流动又不会变成"残缺半截图标"（早期用 `L L` 的版本会擦掉大半图形）。

四类各自的独立动效：

- **输出**：气泡描边流动 + 三条文字行按不同相位依次长出（逐行输出）。
- **思考**：芯片外框流动 + 核心呼吸 + 8 条引脚按四相位负 `begin` 错开脉冲（信号流）。
- **工具**：扳手描边流动 + 整体 `-7° → 7° → -7°` spline 缓动摆动（拧动）。
- **联网**：地球外圈流动 + 动态经线左右扫动 + 纬线扫描线上下扫，均在圆形 `clipPath` 内。

周期 2.4s（流动/摆动/扫描）与 1.6s（脉冲）在 **4.8s** 处闭合
（2.4×2 = 1.6×3 = 4.8），
循环无跳帧。全部是 SMIL，浏览器/设计工具打开 SVG 即自动播放，零 JS、零外部依赖。

## 3. 可复现装配与 GIF

```sh
python scripts/icons-animate-svg.py            # 重新生成四个带 SMIL 的 SVG
python scripts/icons-animated-gif.py --out tuan-line-icons.gif
```

GIF 生成器不是"录屏"：它把与 SMIL **同源相位**的状态逐帧展开成静态 SVG
（`flow` / `sway` / `pulse` 与 SMIL 的 `values`/`dur`/`keySplines` 对应），
CairoSVG 栅格化后由 Pillow 拼成 2×2 总览，48 帧 × 100ms = 4.8s 闭合周期、
无限循环、`disposal=2`。因此 GIF 里看到的四类动效，就是 SVG 在浏览器里的动效。

## 3.1 TUI 专属，Web UI 不展现

线稿只服务于 TUI：色值来自 `common.py::_STYLE_DICT`（深底蓝/洋红/琥珀/绿），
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
