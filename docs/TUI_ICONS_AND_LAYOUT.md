# TUI 迭代轮：布局 / 操作逻辑 / 动画 / 四类独立动态图标

> 承接 `CLAUDE_TUI_INTEGRATION.md` 与 `HERMES_MOUSE_MAPPING.md`。
> 本轮不换渲染基座、不动 Hermes 键鼠契约、不动前 13 轮任何修复链。

## 1. 关于「终端里的 SVG 图标」——先说清技术事实

**终端不渲染 SVG。** 终端是字符网格 + ANSI 转义序列，SVG 是矢量文档，没有通用
终端协议会解析它。要让图标「在终端中正常显示」且「动态」，只有两条路：

| 路径 | 结论 |
|---|---|
| Sixel / iTerm2 inline image / Kitty image protocol | 需终端支持、把 SVG 栅格化、处理单元格对齐与回滚；与 prompt_toolkit 双缓冲 diff、自管 DECSET/DECRST、tmux/SSH/conpty 普遍不兼容 |
| 把动画**相位**映射为等宽字符帧，由既有心跳驱动 | 与现有渲染管线同构，任何终端可显示，宽度可精确控制 |

本轮取第二条，并**同时交付 SVG**：`tuan_cli/tui/icons/svg/` 下四类各一个自包含
SMIL 动态 SVG，作为 **TUI 专属**设计源（不进 Web UI）；`icons/terminal.py` 是同一套图标的
终端形态。两者一一对应，不是"用字符假装 SVG"，而是同一图标的两种呈现。

## 2. 四类独立图标

| 类别 | 语义 | SVG（动态） | 终端帧（8 相位 Braille） | 语义色 | 标签 |
|---|---|---|---|---|---|
| `output` | 模型输出 | `output.svg` 文字行依次亮起 + 游标脉冲 | `⠒ ⠤ ⠖ ⠲ ⠓ ⠦ ⠴ ⠢` | primary | 输出 |
| `thinking` | 思考/推理 | `thinking.svg` 月相扫动 + 外环公转 | `⠁ ⠂ ⠄ ⠈ ⠐ ⠠ ⠄ ⠂` | plan | 思考 |
| `tool` | 调用工具 | `tool.svg` 齿轮旋转 + 中心脉冲 | `⠋ ⠙ ⠹ ⠸ ⠼ ⠴ ⠦ ⠧` | warning | 工具 |
| `search` | 联网搜索 | `search.svg` 地球自转动 + 放大镜扫描线 | `⠇ ⠏ ⠋ ⠙ ⠹ ⠸ ⠼ ⠴` | success | 联网 |

**宽度安全**：帧全部取自 U+2800 Braille 块（East Asian Width = `N`，恒 1 列）。
不用 emoji，也不用 `◉`/`◐` 这类 ambiguous 宽度几何字符——中文 locale 下它们会占
2 列，直接把底栏和对话区撑歪。每个 SVG 的 `<desc>` 都写明了对应终端帧。

**类别判定**（`detect_activity`，纯函数）：在途工具名命中 `search/web/fetch/url/
browse/http/.../联网/搜索` → `search`，否则 `tool`；无工具而有思考缓冲 →
`thinking`；流式输出 → `output`；否则无活动。工具优先，因为 `begin_tool()` 会
同时置 `_busy=True`，此时屏幕上应显示"正在跑哪个工具"而不是"还在想"。

## 3. 布局迭代

- **独立活动指示行**：流式/思考期间，正文之前单独一行 `[图标] [标签]`，与
  markdown 正文分行，不干扰 `_render_markdown_message` 的行结构。
- **状态行**：`Working (Ns · esc to interrupt)` 的固定 moon 帧换成当前类别的动态
  图标；图标档 `off` 时回退 moon，保证该行永不错宽。
- **在途工具行**：每个工具行按工具名带自己的图标，联网搜索与普通工具一眼可分。
- **底栏 builtin 区**：忙碌态常驻当前类别图标，与模式徽标以空格分隔。四个分区
  （builtin/safety/extension/right）结构不变，不侵占扩展槽。
- **思考审计标题**：`▸ 思考 (本轮)` 前置 thinking 图标，审计面板里也能区分类别。
- **`/icons status`**：在终端里列出四类图标真实字符 + 对应 SVG 路径，可直接验证
  "正常显示"而非豆腐块。

## 4. 操作逻辑迭代

- 新动作 `cycle_icons`（`c-y`，Global 上下文）：`dynamic → static → off` 三态循环，
  toast 回报当前档位。既有键位与 handler 一字未动。
- 新命令 `/icons [dynamic|static|off|toggle|status]`（专家层，已进
  `SLASH_COMMAND_NAMES` / `_CMD_META` / `EXPERT_SLASH_COMMANDS`），可持久化到
  `ui.activity_icons`；`toggle` 复用偏好循环。
- 偏好档位：`TUAN_TUI_ICONS` 环境变量 > `config.yaml` 的 `ui.activity_icons` >
  默认 `dynamic`；非法值回退 dynamic；`prefs.set_activity_icons()` 会话内切换。
- `?` 帮助面板两份 `_HELP_GROUPS` 同步标注 `c-y`。

## 5. 动画迭代

图标帧源是 `_moon_frame`（8 帧，与心跳同源），不新增线程、不新增心跳：

| 档位 | 心跳间隔（活跃） | 图标帧 |
|---|---|---|
| `full` | 90ms | 逐帧推进 |
| `reduced` | 360ms | 逐帧推进（**不二次降频**） |
| `off` | 600ms | 恒定首帧（不推进 moon 帧） |

`reduced` 档早期曾对图标帧再 `//4`，叠加 4 倍心跳间隔后变成 16 倍慢、看起来像卡死；
本轮改为只靠心跳降频，图标与月亮共享同一帧源即自动同档。`static` 档与 `off`
动画档都冻结在首帧，`off` 图标档则完全不显示。全部折算由纯函数
`icon_frame(frame, profile, mode)` 完成并加断言。

## 5.1 后续演进（本轮之后）

四个 SVG 已按 Web Workbench 设计令牌重做为**单一实色 + 负空间**的更精美版本
(olive / info / warn / moss 各一色, SMIL 缓动连贯), 并新增
`tui/icons/live.py` —— 不依赖 TUI 的独立跨平台动态渲染器, 让同一套相位真正
在 PowerShell / Linux Shell / macOS 终端里原地连贯重绘。详见
`docs/TUI_ICONS_LIVE.md`。本文件其余关于帧宽度、类别判定、布局分区与档位
的描述继续成立。

## 5.2 再演进（线条样式 / Feather MIT）

四个 SVG 已换成从 MIT 仓库 `feathericons/feather` 下载的现成线条图标，
并改用 TUI 图标层低饱和和谐色（icon* 键），不进 Web UI；
后续动效收敛为极简微呼吸
（message-square / cpu / tool / globe），原始几何逐字保留，改单色 stroke
并自配一套 SMIL 流动/脉冲/摆动/扫描动画；许可全文与署名见
`tuan_cli/tui/icons/svg/ATTRIBUTION.md`。演示 GIF 由
`scripts/icons-animated-gif.py` 生成（与 SMIL 同源相位）。详见
`docs/TUI_ICONS_LINE.md`。

## 5.7 可见动画预设（DSH / Claude Code / Codex / OpenCode / Hermes）

用户纠偏：微呼吸 / 单点微动「几乎看不出来」，要的是 DSH 那样明显在动的
动画，并参照 Claude Code 与其他优秀开源 Agent TUI。新增
`icons/motion.py` 六套可切换预设（默认 `dsh`），`/icons motion <名称>`
切换、`TUAN_TUI_MOTION` 覆盖、`ui.motion_preset` 落盘。TUI 上屏字形、
独立三端渲染器（含 shimmer 亮带与 `⏱` 已用时间）、SVG 设计源（DSH 1.5s
旋转圆弧 + Claude Code 1.44s 呼吸）、GIF 演示（12 帧 × 100ms）同源。
完整规格、来源与不做什么见 `docs/TUI_MOTION_PRESETS.md`。

## 5.6 轻微会动（放开一格，仍不表演）

只有亮度起伏太静，按用户要求加回**单点微动**：终端上屏字形只在 2 个
近邻 Braille 相位间挪一个点（1.44s 一格、2.88s 来回），SVG 加 0.35 单位
渐进位移，GIF 改 8 帧 × 360ms 且位移分摊到每帧消除单帧跳变。四类基线
互不相同，顺带修掉 thinking 与 search 上屏同为 `⠇` 的问题。详见
`docs/TUI_ICONS_LINE.md`。

## 5.5 动效收敛（极简微呼吸）

用户纠偏：TUI 常驻指示行不要表演式动效。流动描边 / DeepSeek 点阵环 /
摆动 / 扫描线 / 活动条 / 2×2 总览 GIF 全部下线；字形与布局恒定，只有
4 级亮度在 ±3% 内极缓起伏（2.88s 一轮），`live.py` 亮度不变时跳过重绘。
演示 GIF 改为单行四格 4 帧 × 800ms、约 15KB。详见
`docs/TUI_ICONS_LINE.md`。

## 5.4 配色再演进（低饱和和谐色）

四类从高饱和强调亮色换成 `common.py::_mute_icon()` 派生的 TUI 图标层：
雾蓝 / 灰紫 / 米沙 / 灰绿，明度接近、彼此和谐；`palette.py` 单一来源，
SVG / 终端 ANSI / GIF 自动同源，16 色档统一浅灰降级。详见
`docs/TUI_ICONS_LINE.md`。

## 5.3 思考动效再演进（DeepSeek 官方点阵环）

thinking 从「核心呼吸 + 四相位引脚脉冲」换成参考 DeepSeek 官方 `StateDot`
的 8 格点阵环：8 条引脚 = 8 格、125ms/格、1s 一圈、四档渐隐尾迹；
终端 Braille 帧同步换成 8 点位顺时针 3 点弧，GIF 闭合周期改 12s
（120 帧 × 100ms）。详见 `docs/TUI_ICONS_LINE.md`。

## 6. 不做清单

不引入图形协议栅格化、不把 SVG 塞进终端输出流、不动备用屏、不改
`_render_footer` 的分区结构、不改 `STATUS_BULLET`/`append_log` 去重语义、
不把相关回归集合替换为全量 pytest 结论。

## 7. 验收

`tests/test_round14_regressions.py`（31 项）：SVG 可解析/含 SMIL 动画/独立、
Braille 帧宽度恒 1 列与四类互异、类别判定优先级、档位与命令/键位操作、
布局各处的图标落点、动画联动、前几轮资产不退化。
