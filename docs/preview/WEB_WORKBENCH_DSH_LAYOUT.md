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

## 第二轮 · 忠实 `computeColumns` 与阅读型减法

继续读同一 commit 的 `columns.ts`、`AppFrame.tsx`、
`ui-conversation/skeleton/control-row-layout.ts`、`ui-sidebar/README.zh.md`、
`HeroShell.module.css`，补上四层：

**① 原生 grid 求解（`columns.ts` 常量照搬）**
`CENTER_MIN=400`、`RIGHTBAR_MIN=300`、`RIGHTBAR_MAX_RATIO=0.7`、`SIDEBAR_AUTO_COLLAPSE=1024`。
`AppFrame.tsx` 的做法是让 grid 自己解挤压、JS 只保留离散决策，避免
ResizeObserver+rAF 滞后带来的中栏抖动。据此把三列改成
`var(--frame-sidebar) minmax(400px,1fr) minmax(0px,var(--frame-rightbar))`：
右栏先让步、失去轨道（`data-track="0"`，中栏 min 归 0），中栏才降到最小。
JS 每次只算 `rightbarMax = clamp(pref,300,0.7×viewport)` 与 track，
手柄的 `left` 绑到 grid 实际解出的 `--frame-rightbar-actual`。
1024 以下自动收 56px rail（与 `SIDEBAR_AUTO_COLLAPSE` 一致），手动展开过就不再接管。

**② 控制行模型折叠（`control-row-layout.ts` 移植）**
`observeControlRow` 用 ResizeObserver + rAF + MutationObserver 测
「展开控件共不下一行」，需要时才给 `.cbar` 打 `data-model-compact`，
模型文字收成图标。测量时排除 flex 占位的 `.sp`（工作台自有结构）。
默认态不折叠——挤不下才动，这正是原函数的语义。

**③ 侧栏几何（`ui-sidebar/README.zh.md`）**
展开态 32px 行、2px 间距、8px 外距、前置单元 16px 与标签间隔 6px；
状态圈行尾化（左侧竖条退成弱标记）；时间让位给行内操作；
分组标题与动作默认安静，悬停或聚焦才亮。

**④ 阅读型减法**
顶栏只留一道发丝阴影；`.convo` 顶边 12px 渐隐、滚动不被硬切；
滚动条常态透明、悬停才现；`.cfoot` 与顶栏 badge 默认半透明，指针靠近才亮。
`HeroShell.module.css` 的 12px 堆叠节奏与卡片居中没有硬搬，
工作台的粒子字标与 composer 结构原样保留。

### 第二轮验证（Playwright + Chromium 实渲）

| 视口 | 三列 | track | 自动 rail |
|---|---|---|---|
| 1440 | `280 / 820 / 340` | 1 | — |
| 1200 | `280 / 580 / 340` | 1 | — |
| 1100 | `280 / 480 / 340` | 1 | — |
| 1024 | `280 / 404 / 340` | 1 | — |
| 1000 | `56 / 944 / 0` | 0 | 是 |
| 900 | `56 / 844 / 0` | 0 | 是 |
| 820 / 390 | `0 / 满宽 / 0` | 0 | 抽屉 |

1024px 的 `280/404/340` 正是 `computeColumns` 的结果：
`available = 1024−280−400 = 344 ≥ 300`，右栏取 `min(344,340)`，中栏剩 404。
1000px 自动 rail 后手动展开 → `280/620/0` 且 `nav-manual` 生效，再手动收起回 rail。
把 composer 压到 200px 时 `data-model-compact` 触发、模型文字 `font-size:0` 收成图标。
收起/展开/右栏关闭/拖拽 +50px/状态行折叠往返/窄屏抽屉全部回归通过，
`node --check` 通过，JS 错误 0。`:root` 与 `dark` 令牌块仍逐字节未动，
`--danger:#C8161D` 两处、`web_tokens.py` 未改。

## 第三轮 · 结构面平列化与框架层收口

继续读同一 commit 的 `ui-sidebar-right/README.zh.md`、`AppFrame.tsx`
的 `inertProps`、`ui-sidebar/README.zh.md` 的抽屉焦点约束、
`theme-presenter.ts`、`stores.ts` 的偏好恢复契约。四层收口：

**① 结构面从「浮起的玻璃卡片」退回「页面的一列」**
`ui-sidebar-right` README 原话：「面板取会话区的底色与正文字号，而不是自成
一层浮起的表面：它是页面的一列，不是压在页面上的卡片。」
`AppFrame.module.css` 也只用 `--dsw-specific-sidebar-fill` /
`--dsw-alias-bg-base` + `0.5px` 的 `border-l3`，没有 backdrop-filter 和
玻璃景深；只有 darwin 桌面壳才给侧栏加 translucent tint/wash。
据此把 `.app .sidebar` / `.topbar` / `.dock` 三个结构列改成实心底、
无折射、无景深、0.5px 发丝边界，去掉 `::before` 折射高光；
右栏与中栏取同一底色。滚动态顶栏只加一道 `var(--hair)` 极轻阴影。
遮罩按 `.drawerMask` 补一层 2px 轻模糊。
**玻璃变量、`.glass` 类、弹层/卡片/控件上的玻璃用法全部保留** ——
玻璃留给浮层，列不浮。这是用法调整，不是令牌改动。

**② `inert` 与抽屉焦点约束（`AppFrame.tsx` / `ui-sidebar` README）**
抽屉打开时给 `.center` / `.dock` / `.bottom-row` / 拖拽手柄 / 明细浮层加
`inert`；首聚焦收起按钮，Tab 只在抽屉内循环；Escape 与点蒙层仍由工作台
原有键盘体系和 scrim 关闭，关闭后把焦点还给打开它的控件。

**③ ThemePresenter lite（`theme-presenter.ts`）**
根 `color-scheme`、主题源属性、`<meta name="theme-color">` 跟随
`getComputedStyle(document.body).backgroundColor`；主题切换后自动刷新，
颜色权威仍是令牌样式表。

**④ 布局偏好契约（`stores.ts` 的 `restoreWidths` / `setRightbar`）**
只接有限数字；`sidebar<=0` 回默认 280 且不落盘、其余 clamp 到 `[264,420]`；
`rightbar` 下限 300、拖拽上限改为 `max(300,0.7×frame)`；
跨 `1024/768` 断点清窄屏展开覆盖，打开右栏也清覆盖。
工作台已有 340px 右栏偏好，不套用 dsh 的 `0.45×frame` 首次打开默认
（那是停靠套件自己的偏好），与 `saveLayoutWidths` 的「首次默认不保存」一致。

期间修掉一处真实回归：偏好规范化曾把 inline `--frame-sidebar:280px` 写进
`.app`，压过了收起态的 56px rail。改为「无偏好不写 inline、有非法值删 inline」，
并让 rail 的自定义属性用 `!important` 覆盖拖拽留下的 inline 偏好；
展开态自动回落到拖拽宽度 —— 正是 `toggleSidebar` 的「只翻覆盖、
宽度偏好不动」。

### 第三轮验证（Playwright + Chromium 实渲）

| 项 | 结果 |
|---|---|
| 三列 computed | `backdrop-filter:none`、`box-shadow:none`、`::before:none`；0.5px `var(--line)` 边界 |
| 滚动态顶栏 | 实心 `rgb(244,240,228)` + 一道 `rgba(48,44,30,.067) 0 1px 0`，不发玻璃 |
| 主题切换 | `color-scheme` / `data-theme-source` = `dark`，`theme-color` 跟随 `rgb(20,22,16)` |
| 抽屉 | `inert` 命中 5 处、首聚焦 `navToggle`、Tab 循环、Escape 后 `inert=0` 且焦点回 `hamb` |
| 偏好契约 | `{sidebar:-3,rightbar:12}` → `{rightbar:300}` 且 sidebar 回落 280；`{sidebar:999,rightbar:120}` → `{420,300}` |
| rail 回归 | 拖拽到 330px → rail `56px` → 展开回 `330px` |
| 原有交互 | 右栏关闭 `280/1160/0`、状态行折叠往返、拖手柄、`node --check` 全过 |

JS 错误 0。`:root` 与 `dark` 令牌块仍逐字节未动，
`--danger:#C8161D` 两处、`--r-brand:3px`、`web_tokens.py` 全原样。

## 第四轮 · 工作区面板极简化（12 → 4 个看板）

右侧「工作区面板」原有 12 个 dtab 模块看板，读起来像把全部后端端点平铺成
导航。按「只留 2~4 个最主要模块看板，其他直接删除」清到 **4 个**：

| 保留 | 理由 |
|---|---|
| 改动 `diff` | 爆破半径预览与 /undo 账本的落点，默认激活；`/diff /cost /budget /stats` 映射至此与 `tasks` |
| 任务 `tasks` | 会话执行进度，`markLivePanels` 与工作模式切换都指向它 |
| 审批 `approve` | 红线闸门，待处理审批直接出现在对话流 |
| 安全 `safe` | ECS / 安全姿态基准，`/sandbox /impact /audit /offline` 的目标 |

删除 8 个看板：文件、空间、后端、薄 Harness、组织、收口、团队·沙箱、办公。

### 不是隐藏，是删除

- **DOM**：8 个 `.dtab` 与 8 个 `.panel` 内容块整块移除，保留 `.dock-head`、
  `.dock-tabs`、`.dock-scroll` 与 `.feed-bar` 骨架。
- **数据链路**：`refreshPanels()` 里 16 个只服务这些看板的 `feedApi(...)` 条目
  一并删掉（`/api/context`、`/api/completion/*`、`/api/teamsandbox/*`、
  `/api/office/*`、`/api/org/*`、`/api/freehand/*`、`/api/backends/*`、
  `/api/space/*`、`/api/files?path=`）。保留 5 条：`/api/security`、`/api/diff`、
  `/api/ecs/doctor`、`/api/ecs/bench`、`/api/mcp`。
  `FEED_LABEL` 同步收窄，`PREVIEW_EXT` 收成 `/api/ecs/`，不再产生无关的
  「端点未注册」提示条。
- **死引用**：`offlinePlaceholders` 的 `#tsBoundary/#ofBoundary` 兜底删除；
  `WM_SPEC` 的 dock 指向重定向（team→tasks、cowork→approve，comfy 仍 tasks），
  视图菜单「团队协作」改指 tasks。
- **孤儿 CSS**：删除 67 行仅供被删看板使用的规则（`.sp-*`、`.be-*`、
  `.fh-*`、`.og-*`、`.cp-row`、`.of-*` 等），保留仍被 JS 兜底引用的
  `.sp-empty` 与 `.sb-empty*`。

设计令牌、三轮布局层（三列 grid / `computeColumns` 求解 / 平列化 / inert /
ThemePresenter / 偏好契约）全部未动。

### 验证（Playwright + Chromium 实渲）

4 tab / 4 panel，逐个点击 active 与 panel 同步；`/diff /sandbox /stats
/impact /cost /budget` 经 `send()` → `runSlash` 全部落到保留看板；
rail `56px`、右栏关闭 `280/1160/0`、暗色 `theme-color`、状态行折叠往返、
窄屏抽屉 `inert` 与焦点归还全回归通过；`node --check` 通过，JS 错误 0。
期间修掉一处结构风险：删末尾 panel 块时多删了 `.dock-scroll`/`.dock`/`.main`
的闭合标签，导致底行脱离 grid；已补回并复验 `.app` 的 7 个子项与
`866px 34px` 两行。

## 第五轮 · AppFrame 契约完整对齐（基本完全一样）

再精读同一 commit 的 `AppFrame.tsx` 全文与 `AppFrame.module.css` 全文，
把**框架层**从"形似"推到"契约一致"：新增 v22 控制器成为唯一几何权威，
并把右栏标题行按 `ui-sidebar-right` README 收编。

### ① `gridTemplateColumns` 公式原样搬来

`AppFrame.tsx` 的 render 里是：

```
`${cols.sidebar}px minmax(${cols.rightbar === 0 ? 0 : CENTER_MIN}px, 1fr) minmax(0px, ${rightbarMax}px)`
```

v22 用同一公式写进 `.app` 的 inline style，替换前几轮分散在 CSS 媒体查询里的
track 分支。配套把 `computeColumns` 原样移植（含 `centeredSidebar` 与
`collapsedWidth` 参数），并复刻 `normal` / `cols` 双次求解：
`normal` 供 occupant 宽度与手柄，`cols` 只留离散决策；
`rightbarMax = cols.rightbar===0 ? 0 : clamp(pref,300,.7×viewport)`；
`sidebarWidth = drawer ? min(saved,viewport−48) : cols.sidebar`。
9 档视口实渲与手算逐档一致，1024px 得 `280/404/340` —— 正是
`available=344≥300 → 右栏 340、中栏 404`。

### ② 8 个 frame `data-*` 契约

`data-sidebar-collapsed`、`data-sidebar-drawer`、`data-sidebar-instant`、
`data-rightbar-collapsed`、`data-rightbar-fullscreen`、`data-rightbar-instant`、
`data-dragging`、`data-animating`。列/席位侧补 `data-rightbar-col`（`.dock`）、
`data-sidebar-mask`（`.scrim`）、`data-shell-overlay`（`.br-detail`），
`data-shell-bottom` 本来就有。

`animateTracks` / `trackToggle` 按 TSX 复刻：
`trackToggle = ${sidebarCollapsed}:${rightbarTrack}:${centeredSidebar}`；
**只有 viewport 不变且离散 toggle 变化**才挂 `data-animating`，
`transitionend`（`grid-template-columns`）或 600ms fallback 清除；
视口变化立即清 animating。`sidebarTransition` 用 TSX 的
`useState({drawer, collapsed, instant:true})` 初值，抽屉首屏正确挂
`data-sidebar-instant`。

### ③ `AppFrame.module.css` 规则对齐

- `.frame[data-animating]` 只对 `grid-template-columns` 做 slow/ease-in-out；
  `[data-dragging]` / `[data-rightbar-fullscreen]` / `[data-rightbar-instant]` `transition:none`。
- `.handle` 是 frame 直接子项、`grid-area:1/1/2/-1`、**inline `left` 骑列边界**、
  `[data-animating]` 时 `transition:left` 同一条曲线。两个手柄的 left 现在是
  `cols.sidebar` 与 `viewport − normal.rightbar`，挂载条件也照 TSX。
- `.drawerMask`（`.scrim`）：frame 绝对定位子元素、`inset:chrome-top 0 0`、
  `z-index:70`、opacity 过渡、非 collapsed 才亮。
- `[data-sidebar-drawer]`：`overflow:clip`；`.sidebarCol` 绝对定位、
  `z-index:71`、`transform:none` / `translateX(-100%)` +
  `visibility` 延迟隐藏、`[data-sidebar-instant]` 无过渡。
- `.rightbarCol` `overflow:visible`，无轨道时退成零宽悬挂；
  `.bottomRow` 跨三列；`.overlayLayer` 自身不抢指针、子项才接管。
- 三处 `prefers-reduced-motion` 与 TSX/CSS 对应。

### ④ 右栏标题行收编（`ui-sidebar-right` README §形态）

「面板没有标题行。它的两个控件——形态切换与折叠按钮——搭在套件 chrome
席位上，位于右上格 tab 条的最末端，因此 tab 条就是面板的整条上边。」
据此删掉 `.dock-head`（"工作区面板" + 收起），把 `#dockClose` 作为
`data-panel-control` 移到 `#dockTabs` 末端并 `margin-left:auto`。
面板从"带标题的卡片"变成"由 tab 条直接封顶的一列"。

### ⑤ 期间修掉两处真实回归

- v20 的 `autoRail()` 在窄屏自动收起时把 `nav-collapsed` 写进 body，
  跨回宽屏后残留，导致 1024px 得 `56/628/340` 而非 `280/404/340`。
  改为**只在从窄屏跨回宽屏时**清响应态（与 `setViewportWidth` 跨断点清
  `narrowExpanded` 同义）——不能每次调用都清，否则会撤销用户在宽屏的手动收起。
- 顺带确认 `data-animating` 期间 computed 轨道值是缓动中间态（如 88px），
  与 dsh 的 `transition: grid-template-columns` 一致，不是 bug。

### 第五轮验证

`gridTemplateColumns` 公式逐字符一致；9 档视口 + 1024 手算比对；
8 个 `data-*` 与 4 个列属性齐备；离散 toggle 挂/清 `data-animating`；
拖拽 `data-dragging` 关过渡且手柄 left 实时跟随；右栏关闭得
`minmax(0px,1fr) minmax(0px,0px)`；抽屉 `instant`/遮罩层级/侧栏
`transform`/`visibility`/`inert`/焦点归还全过；
4 个看板切换、`/diff /sandbox /stats`、暗色主题、状态行折叠、
`node --check` 全回归通过，JS 错误 0。
设计令牌仍逐字节不动：`#C8161D` 两处、`--r-brand:3px`、`web_tokens.py` 原样。
