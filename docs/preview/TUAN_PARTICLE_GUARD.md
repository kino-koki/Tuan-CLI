# TUAN 原版粒子 · 修复与守护 v6

> 用户明确: **要的是 Tuan 原版的粒子效果**。本轮不引入 DSH 的 PixelWhale
> / breach-atlas / code-fill 任何东西, 也不重写粒子算法 —— 主脚本里那套
> `buildParticleTargets` / `startParticles` / `frame` 逐字未动。

## 一、它为什么糊成一团黑刺

浏览器实测(1600×1000, 修复前): `#welcome` 宽 360px、高 268px,
但 `#tuan-canvas` 位图 **756×268**, 且内联 `width:756px`, 字形采样按
`scaleX=W/S` 铺到 756 宽。画布右侧近 400px 溢出到父容器之外,
问候语被挤在画布中间, "TUAN" 只剩半边、粒子叠成黑色毛刺。

根因是**时序**:

1. 主 IIFE 先执行 `startParticles()`, 当时 v3 的 `data-tm3-layout` 还没设,
   `#welcome` 是 `.convo-inner` 的 100% 宽(756px), 于是位图与粒子 targets
   都按 756×268 建立;
2. v3 的 `<script data-tm3>` 追加在 `</body>` 前, **在主 IIFE 之后**才设
   `data-tm3-layout="1"`, 触发
   `html[data-tm3-layout="1"] #welcome{width:min(100%,360px)}`, 把容器压到 360px;
3. 原版 `resize()` 只监听 `window.resize`, 元素尺寸变化不会重算位图;
4. 致命处: `frame()` 每帧用 `welcomeEl.clientWidth`(=360) 做
   `ctx.clearRect(0,0,w,h)`, 而位图宽 756 —— **右侧 396px 永不被清**,
   粒子逐帧叠加成一坨黑刺。

一句话: 迭代层在主视觉初始化之后改了它的容器尺寸, 却没让粒子算法重算。

## 二、修复(两步)

**① v3 撤掉对 `#welcome` 的宽度约束。**
`--tm3-hero-card-width:min(100%,360px)`(HeroShell 卡宽)与 308px 标签宽
仍作为几何读数保留, 但不再套到 `#welcome`。Tuan 原版欢迎屏就是
`width:100%` 的整幅画布。

**② v6 加一层尺寸一致性守护**, 只观察、不接管算法:

- `state()` 对比容器 `clientWidth/clientHeight`、canvas 位图、DPR 与
  `clearRect` 口径; 不变量是 **位图 = 容器 × DPR**;
- `ResizeObserver` 观察 `#welcome`, 变化用 rAF 合并后 `check()`;
- 不一致时 `repair()` 派发 `window.resize` —— 主 IIFE 已在该事件里调
  `resizeParticles()`, 让**原版算法自己**重算位图与 targets;
- `visibilitychange` 与 `prefers-reduced-motion` 切换时做一次核对, 无轮询;
- `prefers-reduced-motion` / `body.no-particles` 下标记「画布不适用」,
  静态字标降级不被误报成故障。

控制台「TUAN 原版粒子 · 守护」读数块显示容器/位图/DPR、一致率、
clearRect 覆盖、核对与重算次数, 带一个「重算」按钮。

## 三、修复后实测

| 项 | 修复前 | 修复后 |
|---|---|---|
| `#welcome` 容器 | 360×268 | **748×268**(内容宽) |
| canvas 位图 | 756×268(溢出) | **748×268** |
| 位图/容器一致 | 否 | 是 |
| clearRect 覆盖 | 否(右侧 396px 不清) | 是 |
| 视觉 | 半边字形 + 黑色毛刺 | 清晰 "TUAN" 细砂点阵 |

原版行为逐项复验:

- **呼吸脉动**: 间隔 420ms 两次画布签名不同(6605 → 6164 个不透明像素);
- **鼠标斥力**: 移到字形中心, 10490 个像素变化;
- **主题色**: 逐帧读 `data-scheme`, 浅色 `35,36,27` + 橄榄 `95,107,67`,
  深色 `243,240,226` + 苔橄榄 `169,185,138`, 每 9 颗点一颗品牌色;
- **背后无光晕**: v18「只有粒子」的 `.ambient` / `.flux` / 水渍底保持下线;
- **减少动态**: `body.no-particles` 生效, 静态 "TUAN" 字标兜底, 不干预;
- **布局编排联动**: sidebar wide/rail/hidden 切换后容器与位图仍一致;
- `pageerror` 0, 六层守护 **171 项全过**。

## 四、保留

冻结令牌(`:root{` 仍 7 处)、logo、四看板、会话三能力、CUA 面板、
CLI 接线、v1—v5 五层全部不动。v6 的 CSS/JS 中 `/api/`、外链、
`__DSH_` 出现次数均为 0; 粒子算法全文与 `_frontend_preview.py` 基线
逐字相同(守护测试有字节级断言)。
