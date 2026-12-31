# DSH 0.4 动效深度层 v4 · 滚动联动 / 拖拽 / 时间轴

> 延续「尤其重要的是 dsh 的动画效果与布局」。v3 把关键帧与几何落到可见元素,
> v4 攻上游更深的三个部分, 全部来自 `dsh-v0.4.0-rc.2`(MIT) 源码精读。

## 一、先修一个真实的布局缺陷

v3 给 `.app` 加了 `grid-template-columns:auto minmax(0,1fr)`, 但**没约束行高**:
grid 行默认 `auto`, 长会话把 `.center` 撑到 2393px、`.convo` 跟着变高,
`clientHeight == scrollHeight`, **会话滚动完全失效**。

修复:

```css
html[data-tm3-layout="1"] .app{
  display:grid;grid-template-columns:auto minmax(0,1fr);
  grid-template-rows:minmax(0,1fr);
  overflow:hidden;
}
html[data-tm3-layout="1"] .main{min-width:0;min-height:0}
```

修复后注入 28 条消息实测: `.convo` clientHeight 仍 798px,
scrollHeight 2393px, 可滚范围 1595px —— 与 AppFrame 的
`minmax(0,1fr) auto` 语义一致。这是"布局"层面的正确性, 不是装饰。

## 二、滚动驱动的动效(本轮核心)

上游 `ui-chat/src/client/chat/TurnNavigator.tsx` 开头即:
"Fixed-pitch virtual turn rail with independent activation and scroll controls",
并有 `pitch` 固定刻度、fade band、`publishOffset`、`scrollToTurn`。

v3 的侧轨只有静态几何; v4 让它随会话滚动真正活起来:

| 上游语义 | Tuan v4 | 实测 |
|---|---|---|
| fixed pitch | `--tm4-turn-pitch:24px`, mark 间距 24px | 24px |
| fade band | 上下 32px mask 渐隐; 滚动中扩到 44px | 32/44px |
| `publishOffset` | 滚动时按 `scrollTop/floor` 反推激活刻度, 更新 on/near 与 strip 位移 | 滚到 72% → 第 19 刻度, strip −114px |
| `scrollToTurn` | 按刻度比例反算 scrollTop, 平滑(减少动态 instant) | `scrollToTurn(2)` → 激活 2 |
| 独立激活与滚动控制 | 140ms 后清 scrolling 态, 不残留 | — |

刻度数随 `.msg` 数量在 6–40 之间自动伸缩(MutationObserver), 实测 8 → 28。

## 三、拖拽帧时钟

上游 `ui-dockkit/src/client/components/FloatLayer.tsx` 的 `draggedRect` /
`movedRect` / `resizedRect` / `FLOAT_MIN_SIZE` / `requestAnimationFrame(frame)`。

v4 在 `#dockTabs` 上做纯视觉拖拽: pointerdown 建状态 + 落位提示,
pointermove 用**一个 rAF** 驱动 `translate`, pointerup 清状态并用
`250ms ease-out`(AccountNotifications 的 transform 常数)回弹落位。
**不改布局真源、不改 dock 宽度**, 与上游"拖拽只改矩形、布局由 kit 规划器记录"一致。
实测: 位移 `translate(40px,30px)`、提示出现、落位动画触发。

## 四、8 条新增关键帧复刻

| 上游文件 | 关键帧 | 常数 | Tuan v4 |
|---|---|---|---|
| `FileCard.module.css` | `file-card-spin` | 0.8s linear | `tm4FileCardSpin` |
| 同上 | `file-card-progress` | 1.2s ease-in-out alternate | `tm4FileCardProgress` |
| `MessageImage.module.css` | `spinner-rotate` | 0.9s linear | `tm4SpinnerRotate` |
| `ComposerAttachments.module.css` | `image-upload-progress` | 1.2s | `tm4ImageUploadProgress` |
| `MenuView.module.css` | `dsh-menu-skeleton` | 2s `cubic-bezier(.36,0,.64,1)` | `tm4MenuSkeleton` |
| `ComposerPresetNotice.module.css` | `notice-in` | 200ms ease-out | `tm4NoticeIn` |
| `MyPluginsWorkspace.module.css` | `dsh-plugin-highlight` | 2400ms | `tm4PluginHighlight` |
| `EmptyHero.tsx` | 尾鳍/标点 1.6s 周期 | 1.6s | `tm4FinFlutter` |

配套常数: `AccountNotifications` transform 250ms ease-out、
`FeedbackDialog` 120ms 三属性过渡、`AttachmentRail` opacity 0.2s、
`FloatLayer` FLOAT_MIN_SIZE 170px。

## 五、时间轴可观测(让动画真的看得见)

复用 v3 检视台, 不新建浮层:

- **22 条可播放动效**(v3 14 + v4 8), 每条在真实 DOM 落点重播;
- **慢放控制** 0.25× / 0.5× / 1×: 用 `document.getAnimations()` 设
  `playbackRate`, 演示窗口内 rAF 同步新产生的动画, 结束自动停(默认零成本);
- **动画快照** `D.snapshot()` 显示当前活动动画数、速率、轮次轨刻度/pitch/fade;
- `D.setSpeed()` / `D.snapshot()` / `D.publishOffset()` / `D.scrollToTurn()` /
  `D.configure()` / `D.diagnose(true)` 可在控制台调用。

实测: 慢放 0.25× 时 17 个活动动画的 playbackRate 全部为 0.25。

## 六、实测与保留

真实 Chromium `file://` 离线态: v1/v2/v3/v4 四层共存, 8/8 新动效播放成功,
`pageerror` 0, 滚动联动与拖拽回弹生效。四层守护 **114 项全过**, 既有基线无新增回归。

保留: 冻结令牌(`:root{` 仍 7 处)、logo、四看板、会话三能力、CUA 面板、
CLI 接线。v4 的 CSS/JS 中 `/api/`、外链、`__DSH_` 出现次数均为 0;
`prefers-reduced-motion` 与 `data-tm4-motion="0"` 双重降级。
