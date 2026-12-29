# Web 工作台界面布局重设计 · 依据 DSH 最新版真实源码

## 取材

自己去 GitHub 拉了 `deepseek-ai/deepseek-harness` 的最新源码：默认分支 `master`，
HEAD `c66d095128`（即 tag `dsh-v0.4.1-alpha.1`，2026-12-29 的推送），不是二手文档。
布局层精读这四个文件：

- `packages/client/ui-layout/src/client/AppFrame.tsx`
- `packages/client/ui-layout/src/client/AppFrame.module.css`
- `packages/client/ui-layout/src/client/columns.ts`
- `packages/client/ui-layout/README.zh.md`

README 里写明的骨架：三栏 AppFrame（右栏作为贴边面板的轨道）、两行 grid
（`minmax(0,1fr)` 主区 + `auto` 的 `shell.bottom`）、侧栏 264~420px 默认 280px、
收起保留 56px 控制栏、低于 768px 走模态抽屉、`shell.bottom` 跨三列下方整行、
列宽拖拽手柄止于底部内容上方、离散开合用 `data-animating` 上过渡、
拖拽用 `data-dragging` 关掉过渡、宽度偏好刷新后保留。

## 骨架映射

| DSH 源码 | 本工作台 |
|---|---|
| `.frame` 两行三列 grid | `.app`（`display:grid`），`.main` 改 `display:contents` 让 `.center`/`.dock` 直接成为网格子项 |
| `sidebarCol` | `.sidebar`，`--frame-sidebar` 280px；收起 `--frame-rail` 56px 只留图标；窄屏抽屉不占列宽 |
| `centerCol` + `mainPanel` | `.center`（顶栏 / 对话 / composer 的纵向 flex 不变） |
| `rightbarCol`（先让步保护中栏、面板贴右缘悬挂） | `.dock`，`--frame-rightbar` 340px；`body.dock-closed` 轨道归零；≤1000px 不占轨道 |
| `bottomRow` / `shell.bottom` | 新增 `.bottom-row`，跨三列 34px 低调状态行，可收起；两个可展开的会话统计（轮次与速度 / 上下文与缓存） |
| `DragHandle`（8px 命中条、rAF 节流、按 drag 起点宽度累加 dx） | 新增 `.frame-handle[data-side]`，`left` 直接绑 `--frame-*` 列边界，`bottom` 止于 `var(--frame-bottom)` |
| `data-animating` / `data-dragging` | 同名属性：离散开合给轨道过渡，拖拽与视口变化立即落地 |
| 宽度偏好刷新保留 | `localStorage` 键 `tuan.frame.widths` |
| `shell.overlay` | 既有 palette / modal / 快捷键 / 上下文菜单层，仍覆盖整个框架 |
| `shell.leading` | rail 上的字标点击 = 重新展开侧栏 |

## 减法（简洁 UI）

- 顶栏常驻控件收成三个：主题、视图、设置降到 0.3 透明度，悬停或键盘聚焦才亮；标题与工作模式常驻。
- 会话统计不再塞进顶栏或右栏，集中到底部状态行的两个摘要，点开看明细。
- 侧栏收起不再整列消失，留 56px rail（与 DSH 一致），会话列表与文字让位给图标。
- 面板/弹层结构、业务脚本、斜杠命令、快捷键一律不动，新布局脚本是解耦的独立 IIFE。

## 设计令牌不变

`:root` 与 `html[data-scheme="dark"]` 两块**逐字节未动**，另有多处 `:root` 追加块
（`--r-brand:3px` 等）也全部原样。暖纸底、墨色四级、橄榄/柠檬绿、
统一后的中国红 `--danger:#C8161D` 与 `--danger-soft`、3px 方框语言、三套字体、
液态玻璃与新拟物、4px 间距刻度、发丝线与 whisper 阴影，全部沿用。
`mediaengine/web_tokens.py` 令牌副本未改动。
新引入的只有 `--frame-sidebar` / `--frame-rightbar` / `--frame-rail` / `--frame-bottom`
四个布局尺度变量，不覆盖任何颜色、字体、圆角、阴影或间距令牌。

## 验证

用系统 Chromium + Playwright 实际渲染 `file://` 页面，逐状态量了几何、收了
`pageerror` 与 console error：

| 状态 | grid 列 | grid 行 |
|---|---|---|
| 桌面 1440×900 | `280px 820px 340px` | `866px 34px` |
| 侧栏 rail | `56px 1044px 340px` | `866px 34px` |
| 右栏关闭 | `280px 1160px 0px` | `866px 34px` |
| 拖左边界 +60px | `340px 760px 340px` | `866px 34px` |
| 状态行收起 | 不变 | `900px 0px` |
| 窄屏 390×844 | `0px 390px 0px` | `810px 34px` |

两个手柄、折叠后重新展开、统计明细浮层、窄屏抽屉均验证过；JS 错误 0。
