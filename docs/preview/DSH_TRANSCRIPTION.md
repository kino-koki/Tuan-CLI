# DeepSeek Harness 0.4 → Tuan Web 工作台 · 能力转写对照

**来源**：`deepseek-ai/deepseek-harness` tag `dsh-v0.4.0-rc.2`（完整开源源码，MIT，
Copyright (c) 2026 DeepSeek）；npm 完整分发包 `@deepseek-ai/dsh@0.4.0-rc.2`
（949 文件 / 11.3 MB 解包）与 `@deepseek-ai/dsh@0.4.1-alpha.1`（983 文件 / 11.4 MB）。
许可文本随仓保存在 `THIRD_PARTY_LICENSES/DeepSeek-Harness-LICENSE.txt`。

**方式**：**转写，不是搬运**。上游是 Cordis 插件化 React/TypeScript monorepo；Tuan 是
纯 Python + 单页内联 HTML/CSS/JS 工作台。本轮把上游的**交互范式、状态机语义与
标定常数**逐项重写成 Tuan 自身设计语言的独立实现：和纸玻璃、`--r-brand:3px`
雕版方框、墨色四级、中国红。不复制上游代码，不引入上游 `data-*` 契约，
不新增 `:root{`，不改冻结令牌、logo 与 CLI 接线。

---

## 一、逐项映射

| # | 上游文件 / 子系统 | 提取的语义或常数 | Tuan 落点（v2 控制器） |
|---|---|---|---|
| 1 | `client/shortcuts/README.md`、`client/ui-shortcuts/README.md` | 命令目录 + 平台默认 + 冲突仲裁 + origin-local `dsh.keybindings.v1`；`stopSequenceMs` 默认 **500ms** 双 Esc；480×600 总览卡、42px 行、有序子序列搜索、固定动作只读 | §1 `CMDS`/`FIXED` 注册表、`conflicts()`、`M2.bind()`、`tuan.keybindings.v1`、`buildShortcutCard()`、`stopSequence()` |
| 2 | `subsystems/session-search.md`、`upgrade-guide/v0.4.0-alpha.2/session-search-service` | `ctx.sessionSearch`；可选 `fields`：标题/提问/回复/思考/工具调用/工具结果；大小写折叠子串匹配；结果带 **excerpt** | §2 `FIELDS`、`localCorpus()`、`excerpt()`、字段 chips 与命中高亮；纯本地 DOM 数据，零请求 |
| 3 | `client/ui-chat/src/client/chat/use-scroll-follow.ts` | `ScrollFollow`：`nearBottom(threshold)`、`sample()`、`settle()`、`jump()`、`toBottom()`；**原生滚动动画不算读者移动**；`scrollend` 收敛；减少动态用 `instant` | §3 `ScrollFollow` 原型类 + `scroll`/`scrollend` 绑定，阈值 48px |
| 4 | `client/ui-chat/src/client/chat/flow-motion.ts` | `FADE_OUT_MS=70`、`CLOSE_DELAY_MS=50`、`CLOSE_MS=110`、`SETTLE_SLACK_MS=80`、`EASING=cubic-bezier(0.4,0,0.2,1)`；一个帧时钟驱动整批折叠；**读相/写相分离**；临时样式必清 | §4 `foldRows()`：一次量完高度再逐帧写，`tm2-folding`/`tm2-fade-out`/`tm2-close`，结束清 `--tm2-h` |
| 5 | `subsystems/sidebar-right.md` | 身份 `(kind, address)`；四步 **claim → focus → seat → expand** 记为**一条历史项**；已打开页签的 reveal 让 pane **只发光一次**，且不切换页签/不展开时不发光；布局历史可恢复 | §5 `dockIdentity()` / `dockOpen()`、`dockHistory`（上限 50）、`tm2-reveal-glow`（500ms 不重播）、页脚历史行 |
| 6 | `client/ui-account-notifications/src/client/notice-transition.ts` | 关卡前量存活兄弟矩形 → 提交关闭 → 从新矩形反向位移 **250ms ease-out** FLIP；无 WAAPI 或过渡 `0s` 直接提交 | §6 `flipDismiss()` |
| 7 | `client/ui-conversation/src/client/skeleton/InputBar.module.css` | `input-pending` **800ms**、`input-sending` **2400ms** | §7 `tm2-pending` / `tm2-sending` + 状态观察 |
| 8 | `client/ui-agent-preset/src/client/AgentPresetSeat.module.css` | `seat-icon-in` **0.15s**、`seat-char-in` **0.4s**、`cubic-bezier(0.16,1,0.3,1)` | §7 `tm2-seat-icon`/`tm2-seat-char`，模式键 18ms 错峰 |
| 9 | `client/ui-chat/.../ChatView.module.css`、`TurnNavigator.module.css` | `running-enters-slot` **140ms**、`cubic-bezier(0.2,0.8,0.2,1)`；`dsh-turn-preview-enter` **120ms**、`dsh-turn-mark-busy` **1s** | CSS `tm2-running` / `tm2-turn-preview` / `tm2-turn-busy` |
| 10 | `upgrade-guide/v0.4.0-alpha.2/conversation-scroll-marks` | 滚动标记只落在 **scrollport 自身**；`overscroll`/`scroll-anchor`；composer 高度单独用令牌传递 | §8 在 `#convo` 上写 `data-tm2-overscroll` / `data-tm2-scroll-anchor`；`ResizeObserver` 同步 `--tm2-composer-height` |
| 11 | `subsystems/conversation.md` | `publication` 三档：`immediate`（结构/终态）、`animation-frame`（高频可见 delta）、`none`；**每帧最多发布一次** | §9 `publish(kind, fn)` + 单 rAF 批处理 |
| 12 | `subsystems/web-client.md` | 共享 modal 仲裁**顶层 Esc** 并**恢复焦点**；命令所有者与鼠标控件共用同一动作 | §1 尊重 `defaultPrevented`、不抢宿主绑定；命令 `action` 一律点击宿主既有控件 |
| 13 | `subsystems/settings.md` / `ui-plugin-manager`（0.4 双栏导航） | 分区开关、搜索框固定 | `M2.configure()` 十项分区开关 + `tuan-workbench.iteration.v2` origin-local 存储 |
| 14 | `0.4.1-alpha.1` `auto-review-response-review` / `session-modes` | 一次回复整批审查、会话模式收敛为智能体模式（概念层） | 本轮**只转写 UI/交互层**；审批与模式的能力链仍归 Tuan 自有 CLI 接线，未改动 |

## 二、常数清单（可在浏览器里复核）

```js
window.__TUAN_ITERATION_V2__.constants
// flowMotion: 70 / 50 / 110 / 80ms, cubic-bezier(0.4, 0, 0.2, 1)
// chatView: 140ms / 160ms, cubic-bezier(0.2, 0.8, 0.2, 1)
// turnNavigator: 120ms / 1s
// inputBar: 800ms / 2400ms
// agentPresetSeat: 150ms / 400ms
// noticeFlip: 250ms ease-out
// shortcuts.stopSequenceMs: 500
// scrollFollow.threshold: 48
```

`M2.diagnose(true)` 才开启轨迹（默认零成本：不采样、不留环形缓冲、不写存储），
可查看 `ctrl`、`cap`、`cfg`、`conflicts`、`dockHistory`。

## 三、注入链与保留项

```
_frontend_preview.PREVIEW_FRONTEND_HTML
  → apply_iteration()        (v1: 空间 / 控件 / 交互 / 动效)
  → apply_iteration_v2()     (v2: 本轮 DSH 转写层)
  → apply_layout_motion()    (v3: 布局与动画重点层)
  → apply_motion_depth()     (v4: 滚动联动 / 拖拽 / 时间轴)
  → apply_choreography()     (v5: 布局编排与视图切换)
  → apply_particle_guard()    (v6: 原版粒子守护, 非 DSH 转写)
  → _inject_panel(CUA_PANEL_HTML)
  → frontend.FRONTEND_HTML   (server.py GET / 下发)
```

**v3 补强(用户重点项「动画效果与布局」)**: v2 主要落在状态机与常数, 主体布局与
可见动画不够突出; v3 从上游逐文件精读真实关键帧与几何, 补上
`AppFrame` / `ConversationRoot` 栅格、`ChatView` 44px 落槽(间距 = 入场位移)、
`MessageItem` 三列栅格、`TurnNavigator` 侧轨反推、`HeroShell` / `InputBar` /
`dockkit` 几何, 以及 12 条上游关键帧复刻 + 14 条可播放动效检视台。
详见 `DSH_LAYOUT_MOTION.md`。

**v4 补强**: 修正 `.app` 栅格行高导致的长会话滚动失效, 补上
`TurnNavigator` 滚动联动虚拟轨、`FloatLayer` 拖拽帧时钟与 8 条新关键帧,
并把检视台扩到 22 条动效 + 0.25×/0.5× 慢放。详见 `DSH_MOTION_DEPTH.md`。

**v5 补强**: 把布局从静态几何升级为可编排、有过渡的形态切换 ——
Sidebar wide/rail/hidden 三态(260ms 宽度过渡 + 三条入场关键帧)、
Dock 三档、SessionPanel 8px 进出、SidebarRight 交替奇偶闪烁、Trajectory
三套栅格与 180ms 游标; 编排器置顶于统一控制台。详见 `DSH_CHOREOGRAPHY.md`。

v2 用 `data-tm2="iteration"` 属性标签，不进入既有守护测试的裸
`<style>`/`<script>` 切片与 `rfind("<script>")` 约定；CUA 面板仍是最后一个裸脚本块。
`FRONTEND_HTML == DESKTOP_FRONTEND_HTML`，竖屏页不注入。

**未改动**：`:root` 与 `html[data-scheme="dark"]` 冻结令牌（`H.count(":root{") == 7`）、
`--tuan-logo` / `--tuan-logo-raw` base64、四块看板与会话三能力、审批/提问/`/undo`、
CUA 面板、任何 `/api/*` 端点。v2 的 CSS 与 JS 里 `/api/`、外链 URL、
`__DSH_`、`@scope(`、`data-chat-motion` 出现次数均为 **0**。

## 四、验证

- v2 模块 `node --check` 通过；注入后裸 `<script>` 块仍为 2 个且都通过。
- `tests/test_web_workbench_iteration_v2.py` 静态契约守护（含常数、边界、降级）。
- 真实 Chromium `file://` 离线态实测控制器清单、`pageerror` 0、转写层可查询。
- 既有守护基线（v1 23 项 + 其余套件）改动前后一致，无回归。

**v6 修复(非 DSH 转写)**: 用户要的是 Tuan 原版粒子, 不是 DSH 的
PixelWhale。v3 的 360px 卡宽在主脚本建好粒子位图之后才压窄 `#welcome`,
使 `clearRect` 只清半张画布、字形糊成黑刺。v6 撤掉该约束、恢复
`width:100%`, 并用 ResizeObserver 守护容器/位图一致性; 粒子算法逐字未动。
详见 `TUAN_PARTICLE_GUARD.md`。
