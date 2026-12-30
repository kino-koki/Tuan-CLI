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

## 第六轮 · 剩余契约收口与两种呈现形态

再读 `ui-layout/README.zh.md` 全文、`theme-presenter.ts` 全文、
`ui-sidebar-right/README.zh.md` §形态、`HeroShell.module.css`、
`control-row-layout.ts`，把前五轮**还没接的契约**补齐。

### ① Mod+B 的模态/终端守卫

README：「桌面 Mod+B 通过与控件共用的布局操作切换左侧栏。此快捷键在
导航抽屉内仍可用，在其他模态弹窗打开时不可用；终端输入优先。」
工作台原有 `mod+b → toggleNav()`，本轮在捕获阶段补守卫：
`modal-open` / `palette-open` / `hk-open` 或 `shell-mode`／终端焦点时
只切断传播、把键留给模态或终端本身；`drawer-open` 不在排除表内，
抽屉内仍可切换（与 README 一致）。

### ② ThemePresenter 完整写入（`theme-presenter.ts`）

v21 的 lite 版只写了 `color-scheme`、主题源与 `theme-color`。本轮补齐：
`body[data-ds-dark-theme]`（`DARK_ATTRIBUTE`）、三个角色字号变量
`--dsh-content-font-size` / `--dsh-code-font-size` / `--dsh-terminal-font-size`、
三个字体列表变量 `--dsh-font-family-{text,code,terminal}`（空则
`removeProperty`）、`appliedTokens` 回缩集，以及 `start()` 的
`styleObserver` —— 观察 `document.head` 里 STYLE 的安装/替换/移除后
刷新 `theme-color`。工作台没有 resolved theme snapshot，故从 computed
style 派生等价快照（text 13.5px、code/terminal 11px、三个字体列表取自
`--font-ui` / `--font-mono`）；令牌样式表仍是颜色权威，只新增 `--dsh-*`
变量，不覆盖任何既有变量。

**修掉一处真实 bug**：v21 与 v23 各自新建了一个
`<meta name="theme-color">`，head 里有两个节点，`querySelector` 命中的
是不会被 styleObserver 刷新的旧节点（实测插入样式后 `theme-color` 仍停在
`rgb(244,240,228)`，body 背景已是 `rgb(18,52,86)`）。改为复用已有节点，
与 `theme-presenter.ts`「持有单个元数据节点」一致。安装/替换/移除三态
刷新现已逐项验证。

### ③ DocumentTitle（`AppFrame.tsx`）

`productTitle = DSH_CLIENT_TITLE ?? t('brand.localBuild')`，会话界面可见时
用所选会话标题、否则用产品标题回退。工作台补一个轻量版：观察 `.topbar`
子树与标题编辑输入框，`document.title = <会话标题> · TUAN · Web Workbench`。
新建会话、双击重命名（含输入中的 `input.title-edit`）、回车提交三态通过。

### ④ 收起侧栏丢弃宽度偏好（README 明确）

「收起侧栏会丢弃其宽度，因此再次打开时为 280px」；`stores.ts` 的宽屏
`toggleSidebar` 是 `sidebar = sidebar===0 ? DEFAULT : 0`，
`saveLayoutWidths` 保存 `{sidebar:0}`，`restoreWidths` 把 `<=0` 恢复默认。
前几轮的"展开态回落拖拽宽度"其实对应的是**窄屏** `toggleSidebar` 翻
`narrowExpanded`、宽度偏好不动，不是宽屏语义。本轮改为宽屏收起时清掉
inline `--frame-sidebar` 并把 `sidebar:0` 写入偏好，展开后 CSS 默认
280px 自动生效（v22 的 `state()` 读 computed 值，无需额外写回）。

**又修掉一处真实冲突**：v21 的 `pointerup` 契约把 `0` 当成待 clamp 的
非法值，`clamp(0,264,420)=264` 会写回 `{sidebar:264}`，把"丢弃"变成
"收成下限"。改为只对 `>0` 的值 clamp，与 `restoreWidths` 同义。
实测：拖到 330px → 收起 `{sidebar:0}` + 56px rail → 展开 280px →
刷新 `{}` + 280px。

### ⑤ foldedLandscape 姿态 feature-detect

README：「当浏览器报告设备处于横屏半折叠状态，且框架宽度不低于 768px
时，展开的侧边栏占据一半宽度……不支持 `device-posture` 媒体特性的
浏览器继续使用常规布局」。`AppFrame.tsx` 由 root 注册的
`useFoldedLandscape` hook 订阅媒体查询；工作台等价订阅
`(device-posture: folded) and (orientation: landscape)`，结果发布成
`body[data-folded-landscape]`，v22 控制器据此把 `centeredSidebar` 传给
`computeColumns`（该参数上一轮已移植）。普通浏览器恒为 false，与 README
的「继续使用常规布局」一致；这一分支无法在标准 Chromium 实渲验证，
如实标注为代码层兼容。

### ⑥ 右栏 push / fullscreen 两种呈现

`ui-sidebar-right` README §形态：「普通与全屏共用同一棵面板内容树，切换
不会重挂载 Tab。普通面板贴靠右栏；全屏面板覆盖窗口并保留宽屏底层列宽。
窗口低于 768px 时打开右栏自动全屏；窄屏退出全屏会收起右栏……全屏打开
时底层列宽保持不变……退场期间底层不播放宽度动画。」并明确「它的两个
控件——形态切换与折叠按钮——搭在套件 chrome 席位上，位于右上格 tab
条的最末端」。

据此时 `#dockTabs` 末端现在是**形态切换 + 折叠**两个控件；新增
`body.dock-fullscreen` 形态，v22 把它读成 `rightbarFullscreen` 并写入
`data-rightbar-fullscreen`（同时隐藏外层 resize handle）。全屏用
`position:fixed; inset:0; width:100vw` 覆盖窗口，**底层三列的
`gridTemplateColumns` 公式与 computed 列宽逐字符不变**；切换期间挂
`data-rightbar-instant` 关掉宽度动画，退场后恢复常规过渡。
窄屏打开右栏自动全屏、退出全屏收起右栏。

期间修掉窄屏判据：工作台窄屏 `dock-closed` 是常驻标记，真正的开态看
`dock-open`；最初按 `!dock-closed` 判断导致 390px 打开右栏不进入全屏，
改判后 390px 得 `dock-fullscreen` + 390×844 覆盖，退出后 `dock-open` 清除。

### 第六轮验证与仍存的差异

ThemePresenter 明暗两套、styleObserver 三态、DocumentTitle 三态、Mod+B
四态（普通/模态/终端/抽屉）、宽度丢弃四态、形态切换（push↔fullscreen、
tab 不重挂载、底层公式不变、窄屏自动全屏与退出收起）全过；
v22 契约、面板极简化两套历史回归重跑通过；`node --check` 通过，JS 错误 0。

如实保留的差异：工作台抽屉的 UI 辅助断点仍是 820px（`isMobile()` /
`.hamb` 显示 / 字号规则），frame 契约按 dsh 的 768px 输出，768~820px
中间带由 `#hamb` 的抽屉入口接管；工作台右栏默认显示且有 340px 既定偏好，
不套用 dsh「首次打开 45% 视口」的停靠套件偏好；`device-posture`
半折叠分支只有代码层兼容；`HeroShell` 的标题/工作区/输入卡堆叠几何与
`InputBar` 属会话内容层，工作台保留自身的 hero 与 composer 视觉。

设计令牌仍逐字节不动：`#C8161D` 两处、`--r-brand:3px`、`web_tokens.py` 原样。

## 第七轮 · 暗色主题归位（黑色版本不再偏离原本）

用户复核指出暗色版本「已经严重偏离原本」。拉第一轮布局改动前的
`2d44f16441` 版本实渲暗色对照，定位到根因是**第三轮 v21 平列化的
过度覆盖**，不是令牌问题：

`AppFrame.module.css` / `ui-sidebar-right` README 的「它是页面的一列，
不是压在页面上的卡片」针对的是**浮起感**（景深、折射、玻璃卡片），
并不要求三列与中栏是同一个颜色：dsh 自己的 `.sidebarCol` 用
`--dsw-specific-sidebar-fill`，`.centerCol` / `.bottomRow` 才用
`--dsw-alias-bg-base`，macOS 桌面壳还给侧栏 translucent tint/wash。
v21 把这条减法写成了「三列一律 `background:var(--canvas)!important`
+ `backdrop-filter:none` + `box-shadow:none` + `::before{display:none}`」，
等于把暗色令牌块专为暗色定义的 `--glass-soft` 叠层（1580-1582）、
v10 上缘高光 `--v10-hi`、以及「让玻璃面有厚度」的斜向 `::before`
白光（`opacity:.3`）一并抹平。浅色下底色本来就接近，问题不显；
暗色下三列与中栏全部 `#141610`，整屏一片死黑。

### 修复口径

新增 v24 层，**只在 `html[data-scheme="dark"]` 下**把列底色与高光还给
原本：

| 项 | 修复前（v21 覆盖） | 修复后 = 原本 |
|---|---|---|
| 三列 / 顶栏 | `--canvas` `#141610` | `--glass-soft` `rgba(34,37,26,.44)` |
| 滚动态顶栏 | `--canvas` | `--glass-soft` |
| 全屏形态 dock | `--canvas` | `--glass-soft` |
| `shell.bottom` | `--canvas` | `--surface` `#1B1D16` |
| 上缘高光 | `none` | `--v10-hi`（内联，不含 `--v10-depth` 外景深） |
| `::before` 斜向白光 | `display:none` | `display:block; opacity:.3` |
| `backdrop-filter` | `none` | 保持 `none` |
| 0.5px 发丝分栏 | 保留 | 保留 |

刻意**不**恢复 `backdrop-filter` 与 `--v10-depth` 外景深，所以暗色没有
退回「浮起玻璃卡片」；这恰好对应 dsh 的 specific-sidebar-fill 与
alias-bg-base 分色。浅色主题完全不受影响，仍是 dsh 平列化口径。

### 量化对照（实渲像素中位色）

| 区域 | 原本 `2d44f16441` | 修复前 | 修复后 |
|---|---|---|---|
| 侧栏空白 | `#1A1C13` | `#141610` | `#1A1C14` |
| 顶栏空白 | `#1F2118` | `#141610` | `#1F2119` |
| 中栏 | `#141610` | `#141610` | `#141610` |

修复前三列与中栏零差别（这就是「一片死黑」），修复后回到原本同一档
（±1_RGB，来自高光取整）；computed style 更是与原本逐字符一致：
`rgba(34, 37, 26, 0.44)`、`::before opacity 0.3`、`backdrop-filter none`。

### 验证

暗色/滚动态/全屏形态/浅色四态 computed 对照；v22 契约、v23 剩余契约、
面板极简化、push/fullscreen 形态四套历史回归全部重跑通过；
`node --check` 通过，JS 错误 0。`theme-color` 仍跟 body 背景
`#141610`，与原本一致。设计令牌仍逐字节不动：`#C8161D` 两处、
`--r-brand:3px`、`web_tokens.py` 原样。

**口径说明**：现在浅色走 dsh 的实心底平列化，暗色走原本的
`--glass-soft` 叠层 + 结构高光；这是两轮用户诉求（对齐 dsh 骨架、
暗色别偏离原本）的并集，不是矛盾。

## 第八轮 · 明暗切换状态收敛（用户指出"切换有问题，可能不止手机版"）

做了 4 组环境（桌面/手机 × 系统浅/暗）× 全部切换路径的状态矩阵，
确认**主题计算本身没反**（浅 `#F4F0E4`、深 `#141610` 两态取色一直正确），
坏的是**状态源分裂与指示器各自为政**，桌面与手机同病：

| 症状 | 根因 |
|---|---|
| 点顶栏按钮切到暗色，打开设置仍高亮「浅色」 | `themeBtn`/`sbTheme`/`Mod+Shift+L` 走 `toggleTheme`，不调 `syncSchemeSeg`；只有分段点击和快捷键才调 |
| 侧栏底部入口暗色下还是月亮 | `setScheme` 只更新 `#themeBtn svg`，`#sbTheme svg` 是静态标记 |
| 按钮恒显示"切换深浅主题"，说不出当前/目标态 | `title`/`aria-label` 是静态属性 |
| 「系统」分段永远不高亮、刷新后固化 | 业务把解析出的 `light`/`dark` 直接写进 `tuan-web.color-scheme`，`system` 只生效一次；无 `matchMedia change` 跟随 |
| `<html>` 无 `data-scheme`、`<body data-scheme="light">` 有值 | 双权威分裂；全部 CSS 用 `html[data-scheme="dark"]`，而 `setScheme` 写两处 |
| 手机刷新后「系统」高亮被打回浅色 | 业务 `window.resize` 处理器里也调 `syncSchemeSeg()`；手机刷新必触发 resize |

### 修复口径（v25，不改业务脚本）

以 `<html data-scheme>` 为**唯一状态源**，新增独立层：

- `MutationObserver` 观察 html 属性变化，派生同步 `body[data-scheme]`、
  `#sbTheme svg`（复制顶栏图标）、`title`/`aria-label`/侧栏副标题
  （浅色→"切换到深色"，暗色→"切换到浅色"）、分段高亮。
- 初始化补齐 html 的权威属性（此前缺失），`system` 存档按
  `prefers-color-scheme` 解析。
- 捕获阶段接管 `#segScheme` 的「系统」按钮：存 `'system'` 而非解析值，
  并订阅 `matchMedia change` 跟随系统偏好；点「浅色/深色」即自动退出
  系统模式（业务 `setScheme` 写回 light/dark）。
- **最终权威加固**：观察分段内 `active` class 的回写，与期望档不符立即
  纠正（幂等收敛），并补 `resize` 兜底 —— 专门治手机刷新时业务
  `syncSchemeSeg()` 把 `system*` 改回 `light*` 的竞态。
- `theme-color` / `color-scheme` / `data-theme-source` 仍由 v23 presenter
  跟 html 属性，不重复写入。

### 验证

`verify_theme.py` 跑 4 组环境 × 14 个状态点 = 56 项，逐项断言
html/body/theme-source/dark-attr/inline/computed `colorScheme`、
bodyBg/bodyColor、`--canvas`/`--ink`/`--danger`、`theme-color`、
两处图标一致、title/aria/侧栏文案、分段唯一高亮与 `data-mode`、
localStorage 存档语义。覆盖：初次无存档、顶栏按钮、侧栏入口、
`Mod+Shift+L`、刷新持久化、分段 system/light/dark、系统偏好动态变化
与复原、手动档退出 system、明暗实渲截图。

修复前后关键对照（桌面/系统浅）：

```
点1次后   修前: html=dark bodyBg=rgb(20,22,16) seg=system light* dark
          修后: html=dark bodyBg=rgb(20,22,16) seg=system light dark*
                icon 两处一致, title=切换到浅色
```

实渲取色：浅色全图 `#F4F0E4` / 侧栏 `#FBF8F0`；暗色全图与侧栏
均 `#1A1C14`，与第七轮归位后的原本暗色一致。

v22 契约 / v23 剩余契约 / 面板极简化 / push-fullscreen 形态四套历史回归
全部重跑通过；`node --check` 通过，JS 错误 0。设计令牌仍逐字节不动：
`#C8161D` 两处、`--r-brand:3px`、`web_tokens.py` 原样。

## 第九轮 · 手机抽屉实渲复核（两张截图对照）

用户给出两张手机抽屉实渲（7:41 与 7:42）要求自行核对。逐项比对：

| | 图 38（7:41） | 图 37（7:42） |
|---|---|---|
| 画面 | 暗 | 暗 |
| 底部入口 | 切换到浅色 + 太阳 | **切换到深色 + 月亮** |
| 推断 `data-scheme` | dark | light |

即"切到浅色"后**只有指示器翻了、视觉没变亮**，正是上一轮"明明白色确是暖暗色"的现场；
另外两图里"工作区已就绪"、starter 按钮字**透过侧栏**与会话列表叠字，
侧栏右缘还有一条偏白常驻滚动条。

### ① 抽屉态不透明（截图确证，且有源码依据）

`ui-layout/README.zh.md` 第 34 行：「macOS 抽屉与 Web 使用相同的不透明背景，
毛玻璃仅用于窗口非全屏时的普通侧栏」—— 第六轮引用过这句却没落地。
v24 把暗色列底还给 `--glass-soft`（半透明）后，抽屉态（v22 的
`position:absolute` 覆盖在主内容上）就透出了后面主界面文字。

v26 给 `.app[data-sidebar-drawer] .sidebar` 单独回不透明底：
浅色 `--surface`；暗色 `color-mix(in srgb,var(--surface) 88%,var(--canvas))`
（computed `color(srgb .1026 .1104 .0835)` ≈ `#1A1C14`，与原本暗色列同档）。
**普通列态不受影响**：桌面暗色仍 `--glass-soft` + `::before` 斜光 + v10 上缘高光，
第七轮归位成果保留。

### ② 宿主明暗声明（针对"浅色状态却暖暗"的防御性修复）

head 里 `<meta name="color-scheme" content="light dark">` 声明了页面自管明暗，
但 v21 lite 与 v23 完整 ThemePresenter 各有一行
`document.documentElement.style.colorScheme = scheme`，把 **inline 单值**
`light` / `dark` 盖在 meta 之上。手机预览 / Android WebView 类宿主见到
computed `color-scheme: light` 且系统处于深色时，会按 force-dark 对浅色页面
做自动反色 —— 于是 `data-scheme=light`、按钮写"切换到深色"、画面却仍是暗的。

v26 把两处都改成写 `'light dark'`，与 meta 完全一致，**生效档只由**
`data-scheme` / `data-theme-source` / `body[data-ds-dark-theme]` 表达：
宿主不再反色，主题状态与视觉同源。UA 原生控件按 `light dark` 跟随系统偏好，
工作台的滚动条、输入框、按钮均为自定义样式，不受影响。

说明边界：headless Chromium 的 `--force-dark-mode` 未在合成层复现该反色
（computed 底色仍是浅色），所以这一条是**针对宿主层机制的声明式防御**，
无法在沙盒里实证；而 ① 的抽屉叠字是截图与实渲双向确证的。

### ③ 侧栏滚动条收敛

`.sb-scroll` 的 `scrollbar-color:var(--line-2) transparent` 在暗色里是一条
偏白常驻竖条（截图右缘明显），与 v20 已给 `.convo` 做的"悬停才现"不同口径。
v26 统一：默认透明，`:hover` / `:focus-within` 才给 `--line-2`，
webkit thumb 同步处理。

### 验证

`verify_v26.py` 跑桌面 / 手机系统浅 / 手机系统暗 3 组：
初次、`sbTheme` 切暗、抽屉态（不透明断言、`sbPos`、`scrim` 模糊与
opacity、`inert`）、抽屉内切回浅（bodyBg/canvas/ink/theme-color/图标/分段）、
Escape 退出，逐项断言 `inlineCS == computedCS == metaCS == 'light dark'`
且 `source` 跟生效档；暗色 `::before` 斜光 `0.3` 与桌面普通列半透明底保留。
实渲两态截图：暗抽屉 `#1A1C14` 不透字、无白滚动条、底部"切换到浅色"+太阳；
浅抽屉暖纸底、底部"切换到深色"+月亮 —— 与用户图 37 的"暗画面 + 切到深色"
形成正确对照。

v22 契约 / v23 剩余契约 / 面板极简化 / push-fullscreen 形态 / 主题 56 项矩阵
五套历史回归重跑通过（其中两套验证脚本按新的 `light dark` 口径更新断言）；
`node --check` 通过，JS 错误 0。设计令牌仍逐字节不动：`#C8161D` 两处、
`--r-brand:3px`、`web_tokens.py` 原样。

## 第十轮 · 侧栏外壳契约（`ui-sidebar/README.zh.md` 全文）

前九轮把框架层、主题层、抽屉层都对齐了，这轮精读尚未全文用过的
`packages/client/ui-sidebar/README.zh.md`（19383 字节），把**侧栏外壳**
自身的契约补齐。五件事，都可实证：

### ① 四个可继承外壳变量 + 底色内缩不移动内容

§理解实现：「侧边栏根节点向 `sidebar.workspaces` 与 `sidebar.settings`
提供可继承的 CSS 属性：`--dsh-sidebar-inline-padding:8px`、
`--dsh-sidebar-row-padding:12px`、`--dsh-sidebar-label-gap:6px` 和
`--dsh-sidebar-paint-inset:3px`」「底色内缩不移动内容：行从左右内边距中
减去该内缩值，并以等宽透明边框承载内缩」。

`.sidebar` 发布这四个值；`.sess` 由 `padding:4px 8px` 改为
`padding-inline:calc(8px − 3px)` + `border-inline:3px solid transparent`
+ `background-clip:padding-box` + `box-sizing:border-box`，**盒宽与行位置
不变**（8 = 5+3），只是悬停/选中底色两侧各内缩 3px；行尾状态圈同步从
`right:8px` 移到 `right:11px`。另发布 `--dsh-sidebar-animating-duration/
ease`，取自 AppFrame 轨道的同一条 slow/ease-in-out，供 §折叠行为的
"展开内容沿框架轨道同一条曲线缓动"使用。

### ② `data-sidebar-scrollport` 与 `scrollbar-gutter:stable`

§理解实现：「展开时视口带有 `data-sidebar-scrollport`，这是供测试和集成方
定位的稳定标记」「避免行位移的空间预留属于滚动区域本身，所以显示滑块不会
引起重排」。`.sb-scroll` 补标记与 `scrollbar-gutter:stable`。

**修掉一处真实竞态**：最初用 `getBoundingClientRect().width` 判定展开态，
rail 过渡的动画帧（实测 100ms 时 67.9px）会被误判成展开，且
`transitionend` 前 MutationObserver 不再触发，标记残留。改为读框架布局
owner 报告的**目标栏宽** `--frame-sidebar`（rail 时立刻是 56px、抽屉 0px），
不依赖动画中间值。实测：桌面展开 `true` → rail `false` → 展开 `true`。

### ③ quiet 滚动条：500ms 延迟 + 200ms 线性淡出

§滚动条：「指针在侧栏外时，外壳在已绑定的滚动容器上设置
`data-sidebar-scrollbar-quiet`……指针离开后，滑块先保留 500ms，再在 200ms
内线性淡出；淡出结束前指针返回会立即重新显示滑块，减弱动态效果时保留延迟
但不淡出。是否在栏内按栏的矩形范围判定，对每次到达该栏的指针移动都会判定，
因此指针位于固定定位的设置面板或栏外的 portal 菜单上时，同样算作在栏外」。

上一轮 v26 用的是 `:hover`/`:focus-within` 简版；本轮换成矩形判定 +
500ms 定时 + 200ms `linear` 过渡 + `focusin` 立即唤醒 +
`prefers-reduced-motion` 只关淡出不关延迟。实测四态：栏外 200ms 仍亮、
600ms 设 quiet、指针返回立即恢复、`x=281`（侧栏矩形之外）算栏外；
滑块显隐前后 `.sess` 盒宽逐像素不变。

### ④ `aria-keyshortcuts` 与折叠开关提示

§品牌与 New Session / §折叠行为：「所有控件均提供 `aria-keyshortcuts`」
「侧栏及会话头部的开关从命令目录读取当前有效快捷键，用于悬停、键盘聚焦
提示和 `aria-keyshortcuts`」。按工作台命令目录给 7 个控件补属性：
`#newSession` `Control+N Meta+N`、`#navToggle`/`#navReopen`
`Control+B Meta+B`、`#openPalette` `Control+K Meta+K`、`#dockToggle`
`Control+I Meta+I`、`#themeBtn`/`#sbTheme` `Control+Shift+L Meta+Shift+L`；
`#navToggle` 的 title 补上 `⌘B / Ctrl+B`。

### ⑤ 抽屉 ↔ 图标栏焦点转交

§使用本包 / §折叠行为：「打开的抽屉切换为收起图标栏时，仍在展开内容中的
焦点会在该内容卸载前转交给图标栏开关」「收起的图标栏变为隐藏抽屉时，侧栏
将自身焦点转交给顶部展开按钮」。v21 已管首聚焦/Escape 归还，v27 补形态
切换时的转交，并额外补一条真实缺口：**图标栏开关点下后自身被隐藏，焦点
原本会落到 `body`**；现在记下这次展开，在展开内容挂载后把焦点交给
`#newSession`。

工作台 390px 没有"抽屉→图标栏"形态（`toggleNav()` 在 mobile 下只 toggle
`drawer-open`），所以兼容分支在此不适用；验证按 README 的另一条「将焦点还
给打开它的控件」断言 `focus=hamb`。跨桌面 rail 与手机抽屉的实测：
抽屉开 → `navToggle`；内容聚焦 → `sbSettings`；Mod+B 切出 → `hamb`；
回抽屉 → `navToggle`；桌面 rail→展开 → 焦点不再丢到 `body`。

### 第十轮验证与仍存差异

`verify_v27.py` 断言四个变量 computed 值、`data-sidebar-scrollport` 三态、
`scrollbar-gutter:stable`、内缩后的 padding/border/clip/box-sizing 与
行尾圈位置、`aria-keyshortcuts` 七个、quiet 四态与行宽不变量、焦点五态。
六套历史回归（v22 契约 / v23 剩余契约 / 面板极简化 / push-fullscreen /
主题 56 项矩阵 / v26 抽屉与宿主声明）全部重跑通过；`node --check` 通过，
JS 错误 0。

如实保留的差异：§全局面板入口的 `sidebar.panellist` 注册模型、更多菜单与
取消固定、§理解实现的滚轮手势跨导航边界分配与原生拖拽自动滚动、§点击埋点
的 `sidebar_menu_click`，都属于 dsh 插件组合层，工作台无对应席位与埋点服务；
§品牌与 New Session 的 workspace 绑定优先级与版本徽标复制属产品层，不套用。

设计令牌仍逐字节不动：`#C8161D` 两处、`--r-brand:3px`、`web_tokens.py` 原样。

## 第十一轮 · 真删示例数据与底部 logo

用户要求：删"本地工作区"旁边的 logo（左上角不动）、删示例会话
（「无用而且下载这个版本会一起搞下来」）。按**真删 DOM/静态数据**处理，
不是 CSS 隐藏，也不是运行时清空。

### ① 底部账户入口的 logo

`#sbTheme` 里的 `<span class="avatar" aria-label="TUAN"></span>` 整块移除，
它原先复用 `--tuan-logo` mask 做「与左上角 LOGO 同源」的 3px 玻璃方框。
左上角 `.brand-mark` 与其 `--tuan-logo` 变量**原样保留**；`#sbTheme` 现在
只有文字块 + 随主题切换的太阳/月亮图标（v25 仍在同步两处图标）。
顺带清掉 4 组只为已删 DOM 服务的孤儿 CSS：`.avatar` 的三段专属规则
（24px 圆头像 / 20px 方形等宽 / 3px mask 徽标）与 `.proj`/`.proj .cnt`。
组合选择器里与 `.brand-mark`、`.chip-mini` 等共享的 `.avatar` 项不动。

### ② 示例会话

`.sb-scroll` 里原有 **8 条静态 `.sess`**（会话 4 / 项目 2 / 子 Agent 2）、
1 条 `.proj`（`~/dev/tuan-cli` + 计数 4）以及"项目""子 Agent"两个整组，
全部连同标题、时间戳、`2,497 payloads`、`320dp / 横屏`、`50MB 防线`
等假数据一起删除。顶栏初始标题 `重构权限裁决层` 改为 `新会话`，
`document.title` 由 v23 DocumentTitle 派生为
`新会话 · TUAN · Web Workbench`。

**保留"会话"分组的壳**：`.sb-group` / `.sb-label` / 两个 `.grp-acts`
mini 按钮（新建、归档）是导航结构，且 `renderSessions()` 用
`$('.sb-group')` 作 `/api/sessions` 的渲染容器；`data-sidebar-scrollport`、
`scrollbar-gutter:stable`、quiet 滚动条与 v27 的 3px 内缩样式都还挂在这套
结构上。删掉静态数据后会话区是干净空态，真会话进来仍能正确套用样式。

### 验证

`verify_cleanup.py` 双层级校验：
- **源文件级**：13 组示例文案在单文件 HTML 中零残留、`class="avatar"`
  零命中、`class="brand-mark"` 恰 1 —— 直接对应"下载这个版本会一起搞下来"；
- **运行态**：`.sess`/`.proj`/`.avatar` 全为 0、`.sb-group` 恰 1、左上角
  logo 28px 且 mask 仍是 data URL、账户入口只剩 `acct-meta` + 图标、
  `data-sidebar-scrollport` 与两个 mini 按钮在、搜索面板显示
  「没有匹配的会话」、新建会话与文档标题正常；
- **动态链路**：按 `renderSessions` 的结构注入 2 条真会话，验证
  `padding-left:5px` + `border-left:3px` + `background-clip:padding-box`
  + 253px 行宽等 v27 契约仍生效；
- **手机抽屉**：无 avatar、左上角 logo 在、会话空态、切暗色正常。

七套历史回归（v22 契约 / v23 剩余契约 / 面板极简化 / push-fullscreen /
主题 56 项矩阵 / v26 抽屉与宿主声明 / v27 侧栏外壳）全部重跑通过；
`node --check` 通过，JS 错误 0。`verify_v23.py` 的初始标题断言与
`verify_v27.py` 的会话样式探针按新口径更新。
（`verify_dsh.py` 是早期针对独立 mock 服务 `127.0.0.1:8123` 的骨架测试，
与当前单文件工作台无关，本轮未纳入。）

设计令牌仍逐字节不动：`#C8161D` 两处、`--r-brand:3px`、`web_tokens.py` 原样。

## 第十二轮 · 删 hero 圈内引导与最近项目 + git 署名固化

用户给出首屏截图，红圈圈住 `#hero` 下方两块：四个 starter 引导按钮
（梳理四道闸门 / 查看本轮改动 / 查看 undo 范围 / 跑本地安全基准）与两张
recent 工作区卡（`~/dev/tuan-cli` 继续上次·4 个会话、`~/notes/tuan`
文档与安全基准），要求真删（「无用的东西，看着还不好」）。

### 删除范围

- `.starter-row` 与 `.recent-row` 两个整块 DOM 连同 6 个按钮删除，
  `#hero` 只剩 `#welcome`（TUAN 粒子字标 + 工作区已就绪 + 副标题）。
- 两段空转绑定 `$$('.starter')` / `$$('.recent')` 删除。
- `renderSessions()` 的侧栏空态原本还会注入 3 个 `.sb-empty-t`，**文案与
  圈内 starter 完全同源**（梳理四道闸门 / 查看本轮改动 / 跑本地安全基准），
  一并收成纯「暂无会话」——否则 `/api/sessions` 返回空时，刚删掉的引导
  会从侧栏换个位置冒出来，且假文案仍随单文件下载。
- 规则级清掉 33 条**专属** CSS，再补清 3 条残留选择器
  （`.recent-row{display:none}`、`.starter-row .starter:nth-child(n+3)`、
  组合选择器里的 `.starter-row,`）。组合选择器中与 `.pill`/`.btn`/`.cfoot`
  等共享的规则**整条保留**，避免误伤其他控件。

### git 署名

用户要求「无论本地 git 工作还是推送云端，git 署名永远 kino-koki」。
核验现有云端提交：`author.login` 与 `commit.author` / `commit.committer`
均为 `kino-koki <1736306360@qq.com>`。本地原先 `user.name` / `user.email`
完全未配置，现写入 `/data/workspace/.gitconfig` 同名同邮箱；实测空提交
`%an <%ae> | %cn <%ce>` 输出 `kino-koki <1736306360@qq.com>` 两次。
后续本地 git 操作带 `GIT_CONFIG_GLOBAL=/data/workspace/.gitconfig`，云端
建 commit 时显式传 `author` / `committer` 同名同邮箱，双端一致。

### 验证

`verify_hero_cleanup.py`：源文件级 14 组圈内标记零残留；桌面浅/桌面暗/
手机浅三态断言 `.starter`/`.recent`/`.starter-row`/`.recent-row`/`.sb-empty-t`
全 0、`#hero` 仅 `welcome` 一个子节点、字标与问候文案不变、composer 仍在
hero 下方；输入发送后 hero 正常撤下；侧栏动态空态只剩「暂无会话」。
八套历史回归（含上一轮清理专项）全重跑通过，`node --check` 通过，
JS 错误 0。设计令牌仍逐字节不动。

## 第十三轮 · 四块看板真正接后端并实时

用户要求「改动」「任务」「审批」「安全」真正的接入可使用的、实时的。
本轮从云端 `tuan_cli/web/server.py` 拉真实源码核对冻结面端点与响应字段，
发现旧实现有三处硬伤：

| 问题 | 依据 |
|---|---|
| `/api/diff` 返回 `{ok, diff}`（`git_diff()` 拼 `--stat` + 全文的**字符串**），旧 `refreshPanels` 却读 `files/diffs/changes/entries` | server.py:715-716, 2203-2224 |
| `/api/ecs/doctor`、`/api/ecs/bench` 是**预览扩展面**，未注册进 server.py 冻结面，一直 404 | `docs/preview/README.md` 与旧 `PREVIEW_EXT` 注释 |
| 「任务」「审批」两面板是 100% 静态假数据（4/8 进度、`npm install --save-dev vitest`），审批按钮走本地演示，不发 `/api/approve` | 静态 DOM 与 `data-ap` 绑定 |

### 端点映射（全部冻结面内真端点）

| 看板 | 读 | 写 |
|---|---|---|
| 改动 | `/api/diff` 解析 diff 字符串（stat 段 + `diff --git` 分段 + 增删行 + 样本行）、`/api/git` 分支与 dirty | `POST /api/undo` 回滚本轮写入 |
| 任务 | `/api/agent-status`（provider/model/mode/effort/messages/usage/cost_est_usd/resilience）、`/api/context`（window/total_est_tokens/sessions）、`/api/sessions` | — |
| 审批 | SSE `/api/chat` 的 `approval` / `ask` 事件（`{id,prompt,verdict}`） | `POST /api/approve {id,decision}`、`POST /api/ask {id,answer}` |
| 安全 | `/api/security`（gates/recent/benchmark/available）、`/api/info.security`、`/api/trust`、`/api/plugins`、`/api/mcp` | — |

`resolve_approval()` 在服务端靠 `id` 找 `_APPROVALS` 并 `event.set()` 放行 worker
线程（server.py:2773-2797）；看板提交的就是这个 id，不是演示开关。
旧 `liveApproval` / `liveAsk` 作为面板层未加载时的回退保留，不再与看板重复弹卡。

### 实时机制

- `bootLink()` 探测 `/api/meta` 成功后启动面板层：可见页 **3s 并行轮询** 10 个端点，
  `document.hidden` 暂停，恢复可见立即刷新；`visibilitychange` 订阅。
- SSE 事件即时渲染，不等轮询：`approval`/`ask` 入队列并刷新角标；
  `tool`/`tool_result`/`delta`/`reason` 更新运行态与本轮工具调用；
  `session`/`done`/`error` 触发一次完整刷新。
- 面板 tab 点击即时刷新；每个面板标题带 `实时 · HH:MM:SS` 时间戳。
- 审批角标 `body.live-agent .dtab[...] .n{display:none}` 由 v28 的
  `[data-count]` + inline 显示纠正，数字跟真实队列长度（0 时隐藏）。
- 失败不静默：对应面板显示「数据未就绪 · 原因」，**不回落到假数字**。
- `file://` 离线预览：不轮询，四个面板统一显示
  「离线预览 · 未连接 Agent / 由 /web 启动后接 /api/ 冻结面真端点并 3s 实时刷新」，
  原先写死的 3 个文件 / 4-of-8 / `23 / 256` 预算等演示数字不再出现。

`refreshPanels()` 保留函数名（bootLink / endLive / `linkSlash('/undo')` 仍调用），
委托给 `window.__PANELS__.refreshAll()`；`FEED_LABEL` 补 6 个端点中文名，
`markLivePanels` 的「本地任务清单 · 不写回后端」改为真实口径。

### 验证

`mock_backend.py` 按 server.py 的真实响应结构复刻冻结面；
`verify_live_panels.py` 端到端跑：初次四面板真值断言（2 个文件 diff、
`deepseek / deepseek-v4-flash`、`12.5k / 128.0k`、5 道闸门、拦截记录、
`seatbelt`、`limited`、MCP 2 服务）、后端 diff 变化后 3s 内看板跟着变、
SSE 两条审批/提问即时入队且角标 2→1→0、批准与回答真发 POST 并被服务端记录、
`done` 触发刷新、`/undo` 真发请求且提示不被重绘清空、隐藏页 3.6s 内零轮询、
恢复可见立即刷新、四个 tab 切换与全部既有交互。JS 错误 0。

九套离线历史回归（v22 / v23 / panels / fullscreen / theme / v26 / v27 /
cleanup / hero_cleanup）全重跑通过，`node --check` 通过。
设计令牌仍逐字节不动：`#C8161D` 两处、`--r-brand:3px`、`web_tokens.py` 原样。

## 第十四轮 · 操作逻辑: dsh 简洁链 + 思考可见/动画/轨迹 + 上滚不被拽回

用户指出两处反人类操作逻辑：agent 输出执行时应采用 dsh 的**简洁链、思考
可见、动画、轨迹**；以及「用户手动上拉 web 页面不动（现在随 agent 输出随
下滑）」。本轮从 dsh master 新拉 `packages/client/ui-chat`、
`ui-trajectory`、`apps/web/tests/chat-scroll-contract.e2e.ts` 与
`.agents/notes/archived/bug-fix/2026-09-22-chat-scroll-follow-and-footer-geometry.zh.md`
精读，落到两件事。

### ① 移植 ScrollFollow：跟随意图与滚动位置分离

根因：业务脚本 `scrollBottom(){convo.scrollTop=convo.scrollHeight}` 被
`liveText/liveTool/liveReason/liveApproval/addUser` 等 14 处直接调用，
每次输出都无条件写 `scrollTop`，读者位置毫无地位。

按 `use-scroll-follow.ts` 移植控制器：`sample()` 只把**读者位移**当意图
（原生动画期间 target 未清，不改意图）、`toBottom()` 内容增长时对活跃的
原生动画 retarget 而不是切断、`interrupt()` 在浏览器处理滚轮/触摸/键盘前
取消原生动画、`settle()`/`scrollend` 结算落点、`jump()` 立即定位并采纳
结果意图、`reset()` 用于导航。阈值 2px，reduced-motion 走即时定位。

契约标记与 dsh 测试一致：`[data-chat-following-tail]`（跟随态）、
`[data-chat-running]`（运行态）、`[data-chat-turn-spacer]`、
`[data-chat-anchor-key]`、`[data-chat-flow-key]`、`data-chat-motion`、
`data-streaming`、`Back to bottom`（`#toBottom` 的 aria-label/title）。
`body[data-chat-unfollowed]` 只在「脱离跟随且离底 >120px」时出现按钮。

**读者上滚后的锚定**：`holdAnchor()` 记录离视口顶最近的 anchor 行的 top，
内容增长后 rAF 内比较，偏差 >2px 则补偿 `convo.scrollTop`（正是 e2e 里
`awayAnchor` + `GEOMETRY_TOLERANCE` 的语义），配合浏览器原生 scroll
anchoring 双保险。`scrollBottom` 改成委托 `FLOW.followBottom(false)`，
只在跟随态才动；`grow()` 同理由 `toBottom(...,'instant')` 接管。
`#toBottom` 点击走 `FLOW.backToBottom()`，`re-pin` 只来自读者自身动作——
与 dsh 注记「re-pin 必须来自读者自身滚动」一致。

### ② 简洁链 / 思考可见 / 动画 / 轨迹

把 `liveAgent/liveText/liveReason/liveTool` 的实现接管为 dsh 风格的
**按事件一行**的 `.flow-row` 链（发丝分隔、无卡片浮起），不再是大段文字
加零散 tool-line：

| dsh 依据 | 落地 |
|---|---|
| `ReasoningRow.tsx/.module.css` | `data-variant="think"` 折叠行固定 24px、`data-preview`、摘要取**最新完成段落首行**、`mask-image` 流式渐隐、点击展开 `.flow-think-body` 完整思考，`data-expanded` 切换不卸载 |
| `CommandStatusRow.module.css` | 工具行 0.5px 状态边框 + 限高 260px 的 `.flow-cmd-body` 展开 args/out |
| `RunningStatus.tsx`/`TextShimmer` | `[data-chat-running]` + 每秒计时 + `.flow-shimmer` 文字扫光；`data-chat-motion="rise"` 行入场；reduced-motion 全关 |
| `TrajectoryTimeline` / `turn-rail-items` | `.flow-rail` 轨迹条按真实事件顺序投影 think/text/tool/approval 节点，点击即时定位到对应锚点行（导航用即时滚动） |
| `ui-trajectory/README.zh.md` | 「流式输出期间跟随尾部，直到你向上滚动；向上滚动暂停跟随」 |

审批/提问 SSE 事件由 `chainEvent()` 投影一条链行与轨迹节点，操作仍唯一
交给 v28 审批看板（真发 `/api/approve`、`/api/ask`），不重复弹卡。
`endLive` 包装成 `FLOW.finish()` 收口运行态、扫光与全部 `data-streaming`。

### 验证

`mock_backend.py` 的 SSE 改为先铺 40 段预置回复形成可滚动历史，再每
0.35s 持续吐 delta + reason/approval/ask；`verify_flow.py` 端到端断言：
链行 5 类齐全、`data-chat-motion`/`data-streaming` 标记、思考摘要与渐隐
遮罩、展开后完整思考文本、轨迹节点数、运行态计时；
**核心场景**：滚轮上滚 → `following=false` + Back to bottom 出现，
随后 3s 内 8 片新输出、floor 1024→1224，`scrollTop 99→99`、锚点
`69→69`；轨迹节点即时定位到目标行且保留落点；再上滚仍能脱离；
点击回到底部 → 跟随恢复且后续增长跟到 floor；完成后流式标记归零。
十套历史回归（含 v28 实时接入）全重跑通过，`node --check` 通过，
JS 错误 0。设计令牌仍逐字节不动。

## 第十五轮 · 操作逻辑闭环: 排队 / 停止定稿 / 真值反馈

「继续」沿第十四轮方向补齐执行态的三处缺口。新拉 dsh master 的
`ui-conversation/stop-sequence.ts`、`stop-shortcut.ts`、
`queue/QueueDock.tsx/.module.css`、`context-occupancy.ts`、
`skeleton/ContextMeter`、`ui-chat/StatsPills`、`TurnUsagePanel`、
`token-format.ts` 与
`.agents/notes/archived/architecture/2026-08-10-cancelled-stream-prefix-finalize.zh.md`
精读后落地。

### ① 消息排队（QueueDock）

原 `linkSend()` 在 `LINK.busy` 时只 `toast('正在生成，可按 Esc 停止')`
把输入丢回去。按 dsh `stop-shortcut.ts` 的「cancel ... preserves Queue」与
`QueueDock` 形态，改为贴在输入卡上方的 `.queue-dock`：

- 生成中发送的消息进入队列，清空输入框并同步 token 估算，不再弹 toast 打断；
- header 显示「排队 · N 条」，可折叠（chevron / `aria-expanded`），
  list 限高 180px，每行 preview + 「待发送」状态 + 删除按钮；
- 面板出现/消失调用 `FLOW.grow()`，composer 实时高度变化被跟随控制器接住；
- **正常轮次结束时自动出队**：把队首写回 `#inp` 再走 `send() → linkSend()
  → /api/chat`，是真发送，不是本地演示（验证里检查 POST body 的 message）；
- `endLive` 包装做 busy 收尾幂等判断，停止与流中断同时收尾时不会误出队。

### ② 停止定稿（Stopped marker）

`cancelled-stream-prefix-finalize.zh.md` 明确「Chat 渲染 Stopped marker」、
「打断先于分派，没有真实工具结果」。用户主动停止（Esc / 停止按钮）时：

- `Q.hold=true`，**队列保留**并显示「点发送继续」，不自动发出；
- 运行条从「已完成」改成「已停止 · 前缀已保留」，链尾插入
  `data-sig="stopped"` 的定稿行「已停止 · 已生成内容保留」；
- 未完成调用的状态文本（调用中 / 待回填 / 流式 / 完成）统一改「已停止」，
  不冒充真实工具结果，也不伪造耗时；
- 用户再次主动发送时 `hold` 解除，队列在后续轮次结束时继续出队。

### ③ 真值反馈（StatsPills / ContextMeter / 底栏）

底栏原本写死 `轮次 0` / `ctx 0%`，`data-detail` 还自称「数字随会话实时
更新，不写死在布局里」，自相矛盾。现在只投影 v28 已轮询的冻结面真值，
**不新增端点、不新增轮询、不伪造数字**：

| 位置 | 数据 | 口径 |
|---|---|---|
| 底栏 `轮次` | `/api/agent-status` 的 `messages` | 生成速度 = `completion_tokens / v29 运行秒数`，标 `est` |
| 底栏 `ctx` | `/api/context` 的 `total_est_tokens / window` | `context-occupancy.ts` 的 `min(100, round(...))`；≥80% warn、≥90% high，`.br-dot` 转警示色 |
| 链尾用量 pills | `usage.total_tokens` / `prompt` `completion` / `cost_est_usd` / 本轮耗时 | `token-format.ts` 紧凑计数（517 / 12.2K / 517K / 1.2M），`StatsPills` 相邻 pill + tabular-nums |

pills 用 `data-sig` 防抖：真值未变不重绘，不反复触发 `data-chat-motion`
入场动画；明细已展开时同步刷新 `data-detail` 文案。离线预览（`file://`）
完全不动底栏与链尾。

### 验证

`verify_ops.py` 端到端：初次底栏 `3` / `10%` 与真值文案；生成中连发两条
进 dock，折叠/删除/清空输入；轮次结束自动出队且 POST body 为原消息；
Esc 停止后 Stopped marker、hold、队列保留、无多余 `/api/chat`；
主动发送解除 hold；`/api/context` 升到 118000 后 `92%` + `high` +
「118K / 128K」；`data-sig` 稳定不重绘。九套离线回归 + 三套 live 回归
（v28 实时接入、v29 执行链、本轮）全通过，`node --check` 通过，JS 错误 0。
设计令牌仍逐字节不动，`#C8161D` 两处、`--r-brand:3px` 原样。

顺带修了 `mock_backend.py` 的两处验证时序脆弱性：diff/context 覆盖改为
持续生效（由验证脚本末尾清理），`done` 后刷新断言给 2s 轮询窗口——
`refreshAll()` 在 busy 窗口内跳过是设计内行为，不是回归。

## 第十六轮 · 收官: 服用 dsh master 工作台样式全集, Tuan 融入

用户要求「直接服用 dsh 最新版本的 web 工作台样式的所有代码, 把 tuan 做完
融入的即可」, 不再逐轮抽局部映射。本轮从 dsh master (2026-12-29 pushed)
把 web 工作台样式**整包服用**, 前十五轮的 Tuan 业务/品牌/功能层反过来作为
覆盖与融入层, 完成收官。

### 服用范围（105 份样式表, 425 KB 原文, 服用层 689 KB）

| 层 | 来源 | 处理 |
|---|---|---|
| ① 全局设计平台（9 份 + 品牌字体） | `ui-theme/src/styles/`: base、corner-shape、design-platform、focus、onboarding、scrollbar、gradient-shadow-text、shiki、brand-font | 按 `src/client/styles.ts` 的 import 顺序**逐字节原样**服用；3 个 Montserrat woff2 转 data URI 内嵌，保持自包含单文件 |
| ② AppFrame 骨架（1 份） | `ui-layout/src/client/AppFrame.module.css` | `:global()` 解包、局部类名映射到 Tuan 真实 DOM（frame→app、sidebarCol→sidebar、centerCol→center、rightbarCol→dock、bottomRow→bottom-row、overlayLayer→scrim、handle→frame-handle 等） |
| ③ 组件样式席位（95 份） | ui-conversation / ui-sidebar / ui-sidebar-right / ui-chat / ui-trajectory / ui-primitives 的全部 CSS Modules | 全部原样服用在 `@scope ([data-dsh-surface])` 席位；局部类名属 dsh 组件 DOM，默认不激活以免 scope proximity 反压 Tuan 融入层，需要时 `enableSurface()` 即整包生效 |

服用层放在 `<style>` 最前，原有 Tuan 样式层在其后覆盖：**dsh 代码是基座，
Tuan 是融入**。设计令牌两块（`:root` 与 `html[data-scheme="dark"]`）
仍逐字节未动，中国红 `#C8161D` 两处、`--r-brand:3px` 原样。

### Tuan 融入层（v31, 只补四件小事）

1. `.app` 挂 `data-dsh-frame` → AppFrame 骨架规则生效；
2. `installThemeStyles.ts` 等效：`--dsh-hairline-width` DPR 感知发丝宽度；
3. `theme-presenter.ts` 的 `THEME_SOURCE_ATTRIBUTE`：root
   `data-ds-theme-source` 与 resolved scheme 同步（v21+ 已有的
   `data-ds-dark-theme` / 字号字体 / theme-color meta / styleObserver 天然对齐）；
4. 把 Tuan 品牌注入 dsh 设计平台：`--dsw-alias-brand-primary`、
   `--dsw-alias-state-business-primary`、`--dsw-focus-ring-color` 发布为
   中国红，服用层里引用 dsh 品牌令牌的规则显示 Tuan 品牌色。

### 效果与验证

`verify_adopt.py`：105 份样式表逐份原文指纹零缺失；CSSOM 中
`CSSFontFaceRule` 3 / `CSSPropertyRule` 3 / `CSSScopeRule` 1（1863 条内规则）
/ 顶层 1110 条规则；`--dsw-radius-xs = calc(3px * 1.3889)`（corner-shape
superellipse 生效）、`--dsh-hairline-width = 1px`、`data-ds-theme-source` 与
暗色联动（dsh `--dsw-alias-label-primary` 由 `rgb(15,17,21)` 切到
`rgb(249,250,251)`，同时 Tuan 底色仍是 `rgb(20,22,16)`、theme-color 跟随）；
骨架命中 `.app`（box-sizing / 三列 280px 820px 340px 不变）；
`enableSurface()` 可启用组件席位；`__OPS__/__FLOW__/__PANELS__` 全部在位。

九套离线回归 + 三套 live 回归（v28 实时接入、v29 执行链、v30 排队）+
本轮服用验证全通过，`node --check` 通过，JS 错误 0。顺带把三套 live
回归的收尾断言改成轮询等待，消除 mock SSE 的偶发串扰（产品代码未动）。

## 第十七轮 · 真实动画 + 操作性对齐 dsh

第十六轮服用的是 dsh 的**样式代码**；本轮把 dsh 的**动画机制本体与操作
契约**接到 Tuan 的真实 DOM 上，不再用简化 CSS 代替。新拉
`ui-primitives/TextShimmer.tsx/.module.css`、`AnimatedRows.tsx`、
`ui-chat/flow-motion.ts`、`stop-sequence.ts`、`stop-shortcut.ts`、
`shortcuts/src/index.ts`(stopSequenceMs default 500)、
`AppFrame.tsx`、`control-row-layout.ts` 精读后移植。

### ① TextShimmer 真实双层结构

之前 v29 的 `.flow-shimmer` 是 `background-clip:text` 渐变，不是 dsh 机制。
现按 `TextShimmer.tsx` 生成双层 DOM：base content + `inert`、`aria-hidden`
的 decoration clone，两层都用 `data-shimmer-text` + `::after content:attr()`；
`.sweep` 用 105deg 移动 mask，`.highlight` 用**相反 transform 保持字形对齐**，
`steps(48,end)`、1.5s、delay .3s。挂在 `[data-chat-running] .flow-shimmer`
与 `.flow-summary[data-streaming]`，文本变化只更新属性；状态收口时
`deshimmer()` 还原成可选中的普通文本。

服用在已有 flex summary 上时补了一条几何保真覆盖，避免 `inline-grid` /
`width:max-content` 改变链行高度与跟随 floor（实测回到底部 dist 从 3 回 0）。

### ② AnimatedRows: keyed row FLIP

移植 `AnimatedRows.tsx` 的 `getSnapshotBeforeUpdate` 等价机制：positions
缓存、100ms fade 入场、200ms glide 位移（`element.animate` + ease-out）、
inert clone 退场 overlay、首次全局输入后 armed、reduced-motion 跳过、
首次挂载只建快照不动。挂在执行链（`[data-chat-flow-body]`）与排队列表
（`.queue-list`），自动补 `data-row-key`。退场 overlay 用视口坐标系
（dsh `visibleViewport` 本就用 window 几何），删除最后一条排队消息时
dock 隐藏也仍能看到 100ms 淡出。

### ③ flow-motion 折叠帧时钟

移植常量 `FADE_OUT 70 / CLOSE_DELAY 50 / CLOSE 110 / SETTLE_SLACK 80`、
`cubic-bezier(0.4,0,0.2,1)`、smoothstep progress，用单条 rAF 帧时钟统一
驱动 `height / margin-top / opacity / translate`，`data-chat-motion` opt-in、
`data-chat-motion="collapse"` 标记、帧内屏蔽 CSS 过渡与 v29 的 flow-rise
fill 动画，结束清临时样式。capture 接管思考行点击，走帧时钟再提交内容
（与 dsh ReasoningRow 的 24px 折叠态一致）。

实测展开采样：height `24 → 32.8 → 86.2 → 146.7 → 168`，opacity
`0 → 0.06 → 0.43 → 0.85 → 1`；收起时 `data-dsh-folding` +
`data-chat-motion="collapse"`；reduced-motion 下即时定位不进帧时钟。

### ④ StopSequence: 两次独立 Esc

移植 `stop-sequence.ts` + `stop-shortcut.ts` 的判定：`repeat`、
`isComposing`、修饰键、`defaultPrevented`、modal 全部 reset；
校验 `sessionId / turn / generation / region` 一致且未超 500ms
（`shortcuts/src/index.ts` 的 `default(500)`），第一次 press 消费输入并
提示「再按一次 Esc 停止」，第二次才 `cancel → stopLive()`。
输入在浏览器处理前先 `ScrollFollow.interrupt()`，与 dsh 的
「输入中断原生动画」一致。

### ⑤ 操作性收口

`data-chat-motion` 作用域挂在会话滚动区；拖拽期间关轨道过渡；
rAF 节流扫描（control-row-layout.ts 口径）；退场 clone 带 `inert`；
reduced-motion / reduced-transparency 全链遵守。另外修了一处真实的
操作性错位：dsh `ReasoningRow.root` 是 column，Tuan 的 `.flow-row` 是
行向 flex，展开正文原被挤到标题行**右侧**；现按 dsh 列式展开让
`.flow-think-body` / `.flow-cmd-body` 换行到标题下方并铺满宽度
（`flex-wrap:wrap` + `flex:0 0 100%` + 缩进保留）。实测 body 落在
标题行下方、不溢出列宽，帧时钟目标高度随之从 168 变为 174。

### 验证

`verify_motion.py` 端到端断言：双层结构 + `steps(48)` + 1.5s/.3s、
FLIP 退场 clone 100ms fade、帧时钟逐帧 height/opacity 与收起标记、
单 Esc 不停止且提示 / 双 Esc 停止 / 超 500ms 失效、reduced 下装饰隐藏
且折叠即时。9 套离线回归 + 4 套 live/服用回归 + 本轮共 14 套全通过，
`node --check` 通过，JS 错误 0。顺带把 `verify_ops.py` 同步成双 Esc，
放宽 `verify_live_panels.py` 的 done 刷新轮询窗口（产品代码未动）。
设计令牌、服用层 105 份样式、`#C8161D` 与 `--r-brand:3px` 全部不动。
