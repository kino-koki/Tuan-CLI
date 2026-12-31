# DSH 0.4 布局编排与视图切换层 v5

> 延续「尤其重要的是 dsh 的动画效果与布局」。v3 落几何与关键帧, v4 落滚动/
> 拖拽/时间轴, **v5 把"布局"从静态几何升级成可编排、有过渡的形态切换**。
> 来源 `deepseek-ai/deepseek-harness` tag `dsh-v0.4.0-rc.2`(MIT)。

## 一、本轮新精读的上游文件

| 上游文件 | 提取内容 |
|---|---|
| `ui-sidebar/src/client/SidebarRoot.module.css` | `wide-in` / `rail-in` / `rail-fade-in`; `transition: width var(--ds-transition-duration-slow) var(--ds-ease-in-out)`; 8/6/3/12px 四常数; 两套 grid |
| `ui-session-panel/src/client/SessionPanel.module.css` | `dsh-session-panel-enter/exit`, `--panel-edge:8px` / `--panel-clear:40px` / `--panel-min-width:300px` |
| `ui-sidebar-right/src/client/shell/SidebarRight.module.css` | `flashOdd` / `flashEven` **交替奇偶帧** |
| `ui-trajectory/.../TrajectoryTable.module.css` | 三套 grid, `clamp(180px, calc(36cqw - 56px), 480px)` |
| `ui-trajectory/.../TrajectoryTimeline.module.css` | `44px minmax(0,1fr)`, `transition: left 180ms ease-out` |
| `ui-chat/.../TurnProcessNodeView.module.css` | `transform` / `color` 100ms ease |
| `ui-chat/.../TurnTriggerNodeView.module.css` | `background-color` / `color` 100ms ease |
| `ui-dockkit/.../dockkit.module.css` | 120ms ease-out 三属性 + opacity |

## 二、Sidebar 三态编排(核心)

上游三条入场关键帧逐条复刻:

```
@keyframes wide-in      { from { opacity: 0; } }
@keyframes rail-in      { from { opacity: 0; transform: translateX(49px); } }
@keyframes rail-fade-in { from { opacity: 0; } }
```

Tuan v5 的 `wide / rail / hidden` 三态:

| 态 | 宽度 | 入场动效 | 宿主 `nav-collapsed` |
|---|---|---|---|
| wide | 264px (`--sidebar-w`) | `tm5WideIn` | 否 |
| rail | 56px | `tm5RailIn` + 会话行错峰 `tm5RailFadeIn` | 否 |
| hidden | 0 | — | 是 |

宽度过渡 260ms `cubic-bezier(.4,0,.2,1)`, 与上游 `--ds-transition-duration-slow`
+ `--ds-ease-in-out` 同语义。rail 态沿用 SidebarRoot 的
`grid-template-columns: 4px minmax(0,1fr) calc(8px - 2px)` 写成
`padding-left:4px; padding-right:calc(--tm5-sidebar-inline-padding - 2px)`。

**单一真源**: `setSidebar()` 单向同步 `body.nav-collapsed`, 不设反向
MutationObserver, 避免宿主折叠 class 与编排态两套真源互相打架、循环触发。

稳态实测: 264 / 56 / 0px, center 对应 996 / 1204 / 1260px;
hidden→wide 过渡中间值 12px、终值 264px, 证明 0.26s 宽度过渡真的在跑。

## 三、Dock 三档与其他编排

- `docked` 340px / `wide` 420px / `float` 340px + 圆角与大阴影;
  dock 宽度同样走 260ms 过渡。
- **交替闪烁**: 上游 `flashOdd`/`flashEven` 是两段定义相同、名字不同的关键帧,
  目的是**连续两次触发时动画会重启而不被浏览器合并**。v5 用 `flashParity`
  交替挂载, 实测四次连触发得到 `even → odd → even → odd`。
- **SessionPanel**: 8px 边缘的 `enter`/`exit` 双向关键帧, `--panel-clear:40px`
  与 `--panel-min-width:300px` 落到 `.tm5-panel`。
- **Trajectory**: 三套 grid(`clamp` 请求列 / `94px` 元信息 / `12px 12px max-content`)
  与 `44px` 时间轴列; 游标 `left` 180ms ease-out, 随会话滚动自动推进。
- **微交互**: Turn 节点 100ms `transform`/`color`/`background-color`,
  dockkit 120ms 三属性 + opacity, `@media (hover:hover)` 下轻微上浮。

## 四、统一控制台

「DSH 动效与布局控制台 · v3—v5」把**布局编排器整组置顶**:
Sidebar 三态 / Dock 三档 / 动作(面板进·面板出·右栏闪·游标) 三行按钮,
下面直接是实时几何读数(sidebar 宽、dock 宽、center 宽、app display、
过渡时长、panel-edge、轨迹游标)。往下仍是 v3 的 14 条与 v4 的 8 条动效、
慢放与时间轴快照。

自动绑定: 宿主 `#navToggle` 点击循环三态、会话切换触发面板入场、
右栏页签触发交替闪烁、会话滚动推进轨迹游标。

## 五、实测与保留

真实 Chromium `file://` 离线态: 五层共存, 三态/dock 三档/交替闪烁/
面板进出/游标全部生效, `pageerror` 0; 五层 **143 项守护全过**,
既有基线无新增回归。

保留: 冻结令牌(`:root{` 仍 7 处)、logo、四看板、会话三能力、CUA 面板、
CLI 接线。v5 的 CSS/JS 中 `/api/`、外链、`__DSH_` 出现次数均为 0;
`prefers-reduced-motion` 与 `data-tm5-motion="0"` 双重降级。
