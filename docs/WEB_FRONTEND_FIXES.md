# 官方默认 Web 前端：窄屏视口撑破与死变量修复

> 状态注：本文记录的初版拼装实现与 `TUAN_WEB_PREVIEW` 开关已整体下线，
> 默认前端改为 `docs/preview` 转正后的设计稿；本文仅作历史留档。

> 范围说明：本文针对 **`frontend.py` 默认拼装的官方前端**
> （`_frontend_head.py` / `_frontend_body.py` / `_frontend_script.py` +
> `assets/tuan-web.css`），与 `TUAN_WEB_PREVIEW=1` 才启用的
> `docs/preview/工作台_优化设计.html` 原型是**两套东西**。
> 此前多轮完善集中在预览原型的字标光晕；本轮处理的是默认 `tuan web`
> 用户实际看到的页面。

## 实测方法

用 `frontend.py` 的同源拼装导出完整 HTML，以 `/assets/tuan-web.css`
的实际内容加载（`file://` 下该绝对路径不存在，必须先注入，
否则全部 `var()` 失效、量到的布局不可信），再用无头 Chromium 在
`is_mobile=True` 的 320/360/390dp、横屏与桌面视口逐项量
`documentElement.scrollWidth` / `innerWidth` / 固定元素宽度。

## 缺陷一：320dp 下整页被撑宽 31px

修复前 320dp 实测：

| 量 | 值 |
|---|---|
| `innerWidth` | 351（应为 320） |
| `documentElement.clientWidth` | 320 |
| `documentElement.scrollWidth` | 351 |
| `#mobile-topbar`（fixed, left:0/right:0） | 351px |
| `#side-scrim`（fixed, inset:0） | 351px |

逐元素隐藏归因：隐藏 `#mode-row` 后 `scrollWidth` 回到 320；隐藏
`#t-effort` 同样回到 320，隐藏 `#git-chip` 回到 325。定位到
`#mode-row` 是唯一撑破源。

根因：基础规则里 `#mode-row` 是 `flex-wrap:wrap`，但后续
「模式切换 = 一行四色分段按键」层把它覆盖成 `nowrap`；在 320dp
下行宽 303px，而子元素最小宽度为
`220(mode-cycle) + 8 + 80(t-effort) + 8 + 18(git-chip) = 334px`。
`nowrap` + 无横向滚动容器 → 内容把**移动版 layout viewport** 撑到
351px，于是 `position:fixed` 的顶栏、遮罩一起变宽，整页出现 31px
横向滚动与缩放。

修法：只在既有 `@media (max-width:360px)` 档内追加，不动任何既有
规则、不新增断点、不引入硬编码色值：

```css
body.mobile-ready #mode-row{
  overflow-x:auto;overflow-y:hidden;
  scrollbar-width:none;-webkit-overflow-scrolling:touch}
body.mobile-ready #mode-row::-webkit-scrollbar{display:none}
```

让这一行**内部横滑**消化多出的宽度，而不是向外撑破视口。修复后
320dp：`innerWidth=320`、`scrollWidth=320`、`#mobile-topbar=320`；
`#mode-row` 的 `scrollWidth=351 / clientWidth=303`，横滑 48px 后
`git-chip` 右缘回到 303，仍可点。360dp 同样收敛（需横滑 8px），
390dp 及以上该媒体档不生效，`overflow-x` 仍为 `visible`。

## 缺陷二：`--muted` 是未定义变量

全前端内联 CSS 与 `assets/tuan-web.css` 共定义 84 个 `--*` 令牌，
JS 模板里引用 82 个；其中 `--app-h` 是启动脚本按 `visualViewport`
动态设置的（带 `100%` 回退，设计如此），而
`_frontend_body.py` 的 `#mh-template-list` 用了 `var(--muted)` ——
令牌表只有 `--color-text-muted`，该「加载中…」文字颜色静默失效、
退到继承色。改为 `var(--color-text-muted)`，实测计算色为
`rgb(106,106,94)`（浅色）并随主题映射。

## 验证

- 六视口（1440 / 1024 / 390 / 360 / 320 / 844×390 横屏）：
  `documentElement.scrollWidth` 全部等于视口宽，零横向滚动、零 JS 报错
- 320dp 深浅主题切换、`side-open` 抽屉遮罩宽度 320、模式行横滑到底
  后 `git-chip` 可达
- `frontend.py` 拼装的 `FRONTEND_HTML` 与导出 HTML 逐字节一致；
  改动仅为 360 档内的追加 + 一处变量名替换
- 未触碰：`server.py` 95 端点冻结面、契约快照、README 生成数字、
  十语种 key、后端 Python、预览原型与 `TUAN_WEB_PREVIEW` 分支逻辑
