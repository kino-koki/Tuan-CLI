# DSH 0.4 布局与动画 · 专项转写(v3)

> 用户重点项。v1 = 空间/控件, v2 = 交互逻辑, **v3 = 布局与动画**。
> 来源 `deepseek-ai/deepseek-harness` tag `dsh-v0.4.0-rc.2`(MIT), 完整源码逐文件精读。

## 一、为什么布局与动画必须成对搬运

上游 `ui-chat/src/client/chat/ChatView.module.css`:

```
gap: calc(44px + var(--dsh-content-font-delta, 0px));
@keyframes running-enters-slot {
  from { opacity: 0; translate: 0 calc(-44px - var(--dsh-content-font-delta, 0px)); }
  40% { opacity: 1; }
}
```

**入场位移恰好等于消息组间距**。只抄关键帧, 动效会"飘"; 只抄间距, 布局只是空档。
Tuan v3 把二者绑成同一个 `--tm3-slot-gap`, CSS 关键帧与 WAAPI 帧都从它取值:

```
--tm3-slot-gap: calc(44px + var(--tm3-content-font-delta));
@keyframes tm3RunningEntersSlot { from { transform: translateY(calc(-1 * var(--tm3-slot-gap))); } 40% { opacity:1 } }
```

## 二、布局逐项落点

| 上游文件 | 提取的几何 | Tuan v3 落点 | 实测读数 |
|---|---|---|---|
| `ui-layout/AppFrame.module.css` | `grid-template-rows: minmax(0,1fr) auto` | `.center` → `auto minmax(0,1fr) auto` | `58px / 798px / 144px` |
| `ui-conversation/ConversationRoot.module.css` | `grid-template-columns: auto minmax(0,1fr)` | `.app` 侧栏 + 主区栅格 | `grid` |
| 同上 | gap `16px 20px` / padding `0 16px 0 20px` | 侧留白与 composer 内边距 | — |
| `ui-chat/ChatView.module.css` | `--dsh-chat-content-width` / `padding: 16px calc(side-clearance + 16px)` | `.convo-inner` 820px + 36px | 820px |
| 同上 | 44px 落槽 | `.msg` 下内边距 | 44px |
| `ui-chat/MessageItem.module.css` | `10px minmax(0,1fr) auto` / gap 10px / `2px 0 20px` / `margin: 0 8px` | agent 消息行栅格(用户气泡不动) | — |
| `ui-chat/ChatGroupSeat.module.css` | `height: min(400px,50vh)` | 折叠组上限 | — |
| `ui-chat/TurnNavigator.module.css` | `width: max(0px, calc((100% - content-width)/2))` / 300px 预览 | 右侧轨绝对定位, 宽度由 JS 反推并随 resize 更新 | **88px** |
| `ui-conversation/HeroShell.module.css` | `min(100%,360px)` 卡 / 308px 标签 / gap 12·7 | 卡宽仅作几何读数; `.hero` gap | 360px(读数) |
| `ui-conversation/InputBar.module.css` | composer max-width / gap 12·8 / `padding: 0 20px 0 8px` | `.composer` / `.cbox` | 820px |
| `ui-dockkit/dockkit.module.css` | 层 `10 / 60 / 70`、条两端渐隐 | `.dock` z-index + 页签条 mask | z 10 |

侧轨不挤占内容列: 上游 TurnNavigator 的侧轨是"内容宽之外的空白", 因此 v3 用
`position:absolute` 挂到 `.convo`, 而非塞进 `.convo-inner` 的 grid 第一列
(早期试过, 第一列塌成 0px 且 column-gap 把正文压到 732px, 已修正)。

## 三、动画逐条复刻(14 条可播放)

| 上游关键帧 | 真实定义 | Tuan v3 | 触发 |
|---|---|---|---|
| `ChatView.running-enters-slot` | `opacity 0, translate -44px; 40% opacity 1` | `tm3RunningEntersSlot` + WAAPI `slotIn()` | 新消息自动 / 检视台 |
| `HeroShell.hero-fish-swim` | 35% `rotate(-4deg) translate(-.4px,-.9px)`; 70% `rotate(1.6deg) translate(.3px,.2px)` | `tm3HeroFishSwim` 3.2s | `.brand-mark` 常驻微摆 |
| `InputBar.input-pending` | `opacity .35 → 1` | `tm3InputPending` 800ms | 发送等待 |
| `InputBar.input-sending` | `to rotate(360deg)` | `tm3InputSending` 2400ms | 发送态 |
| `TurnNavigator.dsh-turn-preview-enter` | `translateX(-4px)` | `tm3TurnPreviewEnter` 160ms | 轮次预览 |
| `TurnNavigator.dsh-turn-mark-busy` | `1 ↔ .35` | `tm3TurnMarkBusy` 1s | 侧轨忙碌标记 |
| `dockkit.dockkitStripFadeStart/End` | 自定义属性从 0 → fade | `tm3StripFadeStart/End` + `@property` | 页签溢出 / resize |
| `dockkit.dockHintIn` | `scale(.98)` | `tm3DockHintIn` 160ms | 停靠提示 |
| `dockkit.dockScrimIn` | `opacity 0→1` | `tm3DockScrimIn` 160ms | 遮罩 |
| `DropOverlay.fade-in` | `opacity 0→1` | `tm3FadeIn` 160ms | 拖入文件 |
| `ConversationRoot` | 160ms `cubic-bezier(.4,0,.2,1)` | `tm3ConversationIn` | 会话切换 |
| `chat/flow-motion.ts` | 70/50/110/80ms 一个帧时钟 | v2 `foldRows()` | 折叠批次 |
| `sidebar-right` | reveal 只发光一次 | v2 `tm2-reveal-glow` | 页签重开 |
| `notice-transition.ts` | 250ms ease-out FLIP | v2 `flipDismiss()` | 通知关闭 |

曲线: `cubic-bezier(0.2,0.8,0.2,1)`(ChatView 入场)、`cubic-bezier(0.4,0,0.2,1)`
(flow-motion / ConversationRoot)、`cubic-bezier(0.16,1,0.3,1)`(AgentPresetSeat)。

**一个必须绕开的坑**: 宿主此前轮次为消除残留动效加了
`.msg { animation: auto ease 0s ... none !important; }`, CSS 关键帧在 `.msg` 上
会被盖掉。因此落槽入场走 **WAAPI `element.animate()`** —— 与上游
`flow-motion.ts` 的帧时钟驱动方式一致, 且不受该 `!important` 影响。
实测新消息追加后 `getAnimations()` 返回 `running` 动画。

## 四、动效检视台

右下角「DSH 动效与布局」浮标(避开 CUA 悬浮按钮, 上移至 bottom 76px)打开检视台:

- 14 条动效每条可点「播放」, 在**真实页面元素**上重播, 不是常数展示;
- 顶部实时几何读数: 内容宽 / 反推侧轨 / 落槽间距=入场位移 / center 栅格 /
  hero 与 composer 宽 / dock 层;
- 三个开关: 布局 / 动效 / 自动绑定, 可一键对比 DSH 布局与原 flex 布局;
- `window.__TUAN_LAYOUT_MOTION__` 提供 `play(id)`、`slotIn(el)`、`geometry()`、
  `configure()`、`diagnose(true)`。

自动绑定(打开页面即生效, 不必点检视台): 新消息落槽、会话切换、页签条渐隐、
发送态、拖放覆层。

## 五、实测与保留

真实 Chromium `file://` 离线态: v1 10 + v2 9 控制器 + v3, **14/14 动效播放成功**,
`pageerror` 0, 布局开关 grid↔flex 可逆, 追加消息触发 WAAPI 落槽入场。
新增 `tests/test_web_layout_motion.py` 守护; 既有守护基线无新增回归。

保留: 冻结令牌(`:root{` 仍 7 处)、logo、四看板、会话三能力、CUA 面板、
CLI 接线。v3 的 CSS/JS 中 `/api/`、外链、`__DSH_` 出现次数均为 0;
`prefers-reduced-motion` 与 `data-tm3-motion="0"` 双重降级。


## 六、v4 续作与栅格修复

`.app` 栅格行高需 `minmax(0,1fr)` + `overflow:hidden`, 否则长会话撑破视口、
滚动失效(v4 已修, 实测 clientHeight 798 / scrollHeight 2393)。v4 另补
TurnNavigator 滚动联动虚拟轨、FloatLayer 拖拽帧时钟、8 条新关键帧与慢放时间轴,
检视台扩到 22 条。详见 `DSH_MOTION_DEPTH.md`。


**v6 更正**: HeroShell 的 360px 卡宽曾套到 `#welcome`, 在主脚本建立
粒子位图之后才把容器压到 360px, 造成 canvas 756×268 与容器不一致、
`clearRect` 只清左半、字形糊成黑刺。v6 已撤掉该约束, 欢迎屏恢复为
`width:100%`(实测 748×268), 并加尺寸一致性守护。详见 `TUAN_PARTICLE_GUARD.md`。
