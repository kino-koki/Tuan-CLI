# Tuan Web 工作台 · 自有形态（撤销 dsh 对齐）

## 决定

按用户要求「撤销这几次对齐 dsh 的所有改动，回归自己」，`tuan_cli/web/_frontend_preview.py`
回到 dsh 对齐轮之前的 Tuan 自有和纸玻璃工作台，撤销全部 17 轮 dsh 对齐产物：

- `ui-layout/AppFrame` 三列 grid 骨架、`columns.ts` 求解、`computeColumns` 双次求解
- `data-animating` / `data-dragging` / `frame-*` 布局尺度与全部框架 `data-*` 契约
- `ui-sidebar` / `ui-sidebar-right` 外壳契约、抽屉 inert / 焦点转交 / 偏好存储
- ThemePresenter、`data-ds-theme-source`、`color-scheme` 双值声明、theme-color 单节点
- 第十六轮服用的 105 份 dsh 样式（含 `@scope` 组件席位与 Montserrat 内嵌）
- 第十七轮真实动画机制：TextShimmer 双层扫光、AnimatedRows FLIP、flow-motion 帧时钟、
  StopSequence 双 Esc、`data-chat-motion` 契约
- dsh 简洁执行链、思考行、轨迹条、QueueDock 排队与停止定稿

自有形态：`display:flex` 的 `.app`、和纸玻璃层、3px 雕版方框、三套字体骨架、
`--canvas/--surface/--ink-*` 墨色四级，仍是 Tuan 自己的语言。

## 保留项

设计令牌两块（`:root` 与 `html[data-scheme="dark"]`）逐字节未动：
中国红 `--danger:#C8161D` 两处、`--r-brand:3px`、三套字体与暗色玻璃叠层全在。
`mediaengine/web_tokens.py` 同源令牌副本不动；`simplcore-official-site` 的 `text/` 文本包不动。

以下成果是用户明确要求过的**内容与功能层**，不属 dsh 对齐，予以保留：

| 项 | 状态 |
|---|---|
| 删示例会话 / 删底部账户 logo（左上角字标保留） | 保留 |
| 删圈内 starter-row / recent-row，首屏只剩字标与问候 | 保留 |
| 工作区面板 12→4（改动 / 任务 / 审批 / 安全） | 保留 |
| 四块看板接 `server.py` 冻结面真端点并实时（3s 轮询 + SSE + tab 即时刷新） | 保留 |
| 审批真发 `/api/approve`、提问真发 `/api/ask`、`/undo` 真发 | 保留 |
| 用户手动上拉页面不被 agent 输出拽回 | 保留（自有实现，不带 dsh 契约） |

看板控制器 `__PANELS__` 是自包含 IIFE，端点全部取自冻结面，不伪造假数字；
`file://` 离线态不轮询、四面板统一显示「离线预览 · 未连接 Agent」。

## 验证

`verify_revert.py`：
- 自有 `flex` 骨架，无任何 dsh 层符号（`__DSH_ADOPT__` / `__DSH_REAL__` / `__OPS__` /
  `__FLOW__` / `@scope` / `data-dsh-frame` 零残留）
- 中国红与 3px 方框、内容清理、4 看板与 `.live-tag` 实时标记均在
- 明暗切换正常（暗色 `rgb(20,22,16)`）
- 上滚后输出增长 floor 687→837 而 scrollTop 保持 0，点回到底部恢复跟随
- 窄屏抽屉与首屏正常，JS 错误 0

`verify_live_panels.py` 全通过：真 diff 分段、3s 轮询、SSE 审批入队与角标 2→1→0、
批准/回答/`/undo` 真发、隐藏页暂停、`node --check` 通过。

## 追加轮 · 版本号 / 停止态粉色 / 会话更多能力

**① 修掉 `vv0.5.6`**：`/api/meta` 的 `server_version` 本身带 `v` 前缀
（如 `v0.5.6`），旧代码又拼了一次 `'v'+`，徽标显示成双 v。现在写入前
`replace(/^v+/i,'')` 规范化，服务端返回带不带 v 都只显示一个。
初始静态值 `v0.5.5` 不动。

**② 停止按钮改用已有的粉色**：生成中 `#send.stopping` 原是实心中国红方块，
现在回到页面已有的淡粉口径 `--danger-soft`（浅 `#F7E6E4` / 暗 `#3A1C1E`）
配中国红字与 30% 发丝边框，与 `.btn.danger`、`.diff-line.del`、
`.ap-tag.warn` 同源。`.send:hover` 在后面用 `--send-hi` 压背景，
因此停止态用 `.send.stopping:hover` 同族更高特异性守住粉色，暗色也一致。

**③ 会话更多能力（三种不同逻辑）**：每条会话包一层 `.sess-wrap`，行尾加
安静的 `···` 入口（悬停/聚焦才亮，`@media (hover:none)` 下常显可点），
右键仍可唤起同一菜单。菜单收敛成用户点名的三项，旧的「设计稿演示操作」
toast 全部删除：

| 能力 | 端点 / 语义 | 与其余两项的区别 |
|---|---|---|
| 从此分叉 | `POST /api/sessions/fork`，服务端复制消息生成新 id 与「· 分支」标题，随后 `linkOpen` 切过去 | 新增一条会话，原会话不动 |
| 归档 · 暂存 | **不发任何删除请求**，只把 sid 写进 `localStorage`，从会话列表移出并放进「暂存 · 归档」区，可 `↩` 恢复；刷新后仍生效 | 是暂存，不是删除；服务端会话保留 |
| 删除 | 菜单内二次确认（「确认删除 / 取消」）后 `DELETE /api/sessions?session=<id>`，真删且不可恢复；删当前会话则回到新会话 | 真删、需确认、不可恢复 |

离线预览不伪造后端：分叉/删除在 `LINK.sessions` 上做同语义的本端操作
并如实标注「离线预览 · 本端」，归档与恢复的本端语义不变。
`renderSessions` 重绘后由 `__SESS__.apply()` 复筛暂存项，
`body.live-agent` 的分组隐藏规则放行 `.sb-stash`。

`verify_session_powers.py` 端到端断言：徽标 `v0.5.6`、停止态
`rgb(247,230,228)` / `rgb(200,22,29)`、菜单恰三项且无演示文案、
fork 真发并新增 `fork03`、归档不发 DELETE 且可恢复、删除确认前后
与真 `DELETE /api/sessions`、刷新后暂存持久化；另实测右键菜单、
暗色停止态 `rgb(58,28,30)`、触屏抽屉内 `···` 可点并归档。
`verify_revert.py` 与 `verify_live_panels.py` 全通过，`node --check` 通过，
JS 错误 0。设计令牌与自有形态不变。

## 再一轮 · 会话能力收口（正确性 / 可访问性 / 边界）

菜单项仍保持三项不变，这轮只修交互里会骗人的地方：

**① 归档项漏进搜索面板（真 bug）**。`renderSessions` 原先先算 `paletteData`
再调 `__SESS__.apply()` 复筛，于是刚归档的会话还留在搜索数据里，⌘K
仍能搜到并点开。现在顺序调成「先复筛暂存标记、再抓搜索数据」，且
`paletteData` 只取 `.sess-wrap:not([data-stashed]) .sess`。实测归档后
搜索面板只剩「真会话甲」。

**② 暂存与服务端真值对账**。「暂存 · 可恢复」在服务端会话已被别处删除时
是一句假话。现在复用 `__PANELS__` 每 3s 轮询到的冻结面 `/api/sessions`
真值（不新增任何请求），`reconcile()` 每 3.2s 比对一次，仅状态变化才重绘：
失效项改成「服务端已移除 · 可清理」、`↩` 变 `×`，点 `×` 只清本地存档、
**不发任何请求**。离线预览不做对账，避免拿空真值误判。实测外部移除后
4.2s 内标记出现，清理后暂存区收起且零请求增量。

**③ 菜单可访问性**。`#pop` 加 `role="menu"`，项加 `role="menuitem"`；
`···` 加 `aria-haspopup="menu"` / `aria-expanded`（打开 true、关闭 false）；
打开时首项聚焦，↑/↓ 在项间走焦点、Enter 走原生按钮；`hidePop` 关闭时
把焦点还给触发控件（判据同时覆盖焦点在 body 与在浮层内），键盘用户不再
掉回 body。删除确认层同样有 menuitem 语义与首项聚焦。

`verify_session_polish.py` 断言：菜单语义与焦点链路、Esc 归还到 `s1`、
搜索面板不漏归档、服务端移除→失效标记→清理零请求、fork 与二次确认
真删不回归。三套历史回归（session_powers / revert / live_panels）
与 `node --check` 全通过，JS 错误 0。设计令牌与自有形态不变。

## 再一轮 · 会话边界收口（作用域 / 转义 / 浮层 / 键盘）

菜单仍三项、设计令牌与自有形态不变。这轮补的都是边界上会出事的地方：

**① 暂存按站点隔离 + 旧版迁移**。原 key 是全局 `tuan.session.stash.v1`，
同一浏览器里换端口/后端实例会串台。改成
`tuan.session.stash.v2:<origin>`，页面初始化时把 v1 数据一次性搬过去并删旧
key，已有暂存不丢。`stash()` 同时加了脏数据校验：非数组、非法 JSON、缺 id
的项一律过滤，不再让 `apply()` 炸掉。

**② 属性值专用转义**。`esc()` 只处理 `& < >`，会话 id/标题进 `data-*` 时
含引号就会破属性。新增 `attr()` 补齐 `" '`，用于 `data-sid` / `data-title` /
`data-more` / `data-restore` / `data-purge` / `data-a`；菜单里找触发控件也改成
`$$('.sess-more').filter(dataset)`，不再拼属性选择器。实测注入
`s"x<&` 与 `标题 "引号" <b>不该成标签</b>`：DOM 属性完整、标题不生成 `<b>`、
`···` 与删除确认层都正常。

**③ 浮层按真实尺寸夹进视口 + 互斥**。原定位写死 `innerWidth-200` /
`innerHeight-240`，删除确认层比菜单高，靠右下角会被裁。现在 `placePop()`
在 open 后读 `offsetWidth/offsetHeight`，四边留 12px 夹住；打开菜单同时清掉
搜索面板与视图菜单的开态，不叠层。390×620 视口从右下角右键：
菜单 `188,476 → 378,608`、确认层 `188,445 → 378,607`，均在视口内。

**④ Tab 限域 + 即时对账**。菜单内 ↑/↓ 之外补 Tab/Shift+Tab 循环（实测
6 次 Tab 焦点始终在三项内）；页面重新可见时立即 `reconcile()`；
本地对账间隔从 3.2s 收到 1.2s（纯本地比对，不发请求），避免与 v28 的
3s 真值轮询相位叠加导致失效标记迟迟不出现。

`verify_session_scope.py` 覆盖：v1 迁移与站点 key、三组脏数据、特殊
id/标题的转义与菜单、浮层互斥、Tab 限域、窄视口右下角定位。
五套验证（scope / polish / powers / revert / live_panels）与
`node --check` 全通过，JS 错误 0。`verify_live_panels.py` 的 ask 收尾
断言改成轮询收敛窗口，消除 mock SSE 与 3s 轮询同帧的偶发串扰（产品代码未动）。

**⑤ `···` 菜单右对齐到按钮**。原先 `r.left-40` 让 190px 宽的菜单跨出
264px 侧栏、压到中栏上；改成 `r.right-190` 后实测 `left=53 / right=243`，
完全落在侧栏内，仍由 `placePop` 做视口兜底。

## 收官轮 · 真正接入真实系统（不是只改设计稿）

**先厘清真实下发链**：`tuan_cli/web/frontend.py` 把
`_frontend_preview.PREVIEW_FRONTEND_HTML` 作为 `DESKTOP_FRONTEND_HTML`，
经 `_inject_panel(CUA_PANEL_HTML)` 注入后台 CUA 面板后导出
`FRONTEND_HTML`；`server.py` 的 `WebServer._page_html` 取它，`GET /`
由 `_serve_page()` 下发并附 `Set-Cookie: tuan_api=...; HttpOnly; SameSite=Lax`。
因此前面各轮改的 `_frontend_preview.py` 本就在这条链上；本轮把
**真实 `WebServer` 起起来**（`WebServer(None, repo, host=127.0.0.1, port=8099)`）
逐项验证并修掉真值呈现的偏差，不再只靠 mock。

### 真实系统暴露并修掉的四处

1. **版本号短暂显示旧值**：`/api/meta` 是探测时最先拿到的真值，但徽标原先
   只在 `/api/info` 的批量 `Promise.all` 完成后由 `applyInfo` 更新。后端启动
   预热期间实测 3s 仍是静态 `v0.5.5`。现在抽 `setVersion()`，拿到 meta
   立即写 `v0.5.6`，`applyInfo` 保持幂等。实测启动 0.5s 即为 `v0.5.6`。
2. **非 git 工作区把 git 用法文本铺满改动看板**：真实 `/api/diff` 在
   非仓库下返回 `warning: Not a git repository` + `usage: git diff ...`，
   `parseDiff` 把前 300 字当 stat 展示、空态再重复一次。现在分类成
   「工作区不是 git 仓库」/「git diff 未产出差异（后端返回提示文本）」，
   不铺原文、不重复。
3. **基准存档铺半截 JSON**：真实 `/api/security` 的 `benchmark` 是嵌套
   大对象，原先把 `JSON.stringify(v).slice(0,60)` 直接显示。新增
   `benchLine()` 只取 `total / passed / failed / seconds / seed` 可复核计数，
   实测显示 `total 10000 · seconds 416.76 · seed 20260906`；
   `generated_at` 的长 ISO 串只取日期 `2026-12-24`，不再撑宽右栏。
4. **偶发 `/favicon.ico` 404 与暗色手机状态栏**：head 加
   `<link rel="icon" href="data:,">`（零外链）抑制 404；补
   `<meta name="theme-color">` 并由 `setScheme` 在明暗间同步
   `#F4F0E4` / `#141610`。实测暗色切换后 meta 跟到 `#141610`，
   console 零 404、JS 错误 0。

### 守护测试（随仓库交付）

`tests/test_web_workbench_real_integration.py`，10 项纯静态契约核对：
默认下发页 = 注入 CUA 面板后的桌面页；前端消费的 `/api/*` 端点必须落在
`server.py` 冻结面（未注册的预览扩展面必须匹配 `PREVIEW_EXT` 且带
「未注册进」标注）；会话三能力与四看板端点真值；`q.put`/`_sse` 的
SSE 事件集合全部被前端 `case` 覆盖；版本号源 `tuan_cli/version.py`
不带 v 前缀且前端有去重；diff 分类与基准摘要在位；无演示 toast、
无 mock/dsh 对齐残留。

### 真实系统端到端验证

`verify_real_integration.py` 在真服务（非 mock）上跑：
HttpOnly cookie（JS 读不到但 LIVE 连上）、CUA 面板注入、4 看板实时真值、
`/api/chat` 真实建会话 → `···` 菜单 → 真 `POST /api/sessions/fork`
（后端出现 `forked_from` 与「· 分支」）、归档只改本地且后端会话仍在、
恢复、二次确认后真 `DELETE /api/sessions`、真实 SSE `error`/`done`
被消费、停止态计算值 `rgb(247,230,228)`、暗色 `theme-color`。
五套历史回归（scope / polish / powers / revert / live_panels）与
`node --check` 全通过，设计令牌、中国红、自有形态不变。

## P0 落地 · Claude Code 桌面端调研后的契约补齐

依据 `ClaudeCode桌面端体验调研与Tuan工作台融入方案.md` 的 P0 阶段，
只动前端单文件，不新增后端端点、不动设计令牌、不重构布局。

**① 全局无障碍降级**：`@media (prefers-reduced-motion: reduce)` 统一把
animation / transition / scroll-behavior 压到近零（`!important`），不动任何
静态视觉令牌。实测开启减少动态效果后过渡时长 `1e-06s`。

**② aria 契约**：`#convo` 为 `role=log aria-live=polite`、`.cfoot` 为
`role=status aria-live=polite`、审批看板为 `role=region aria-live=polite`；
动态审批项与静态卡补 `role=group`；`#send` 补
`aria-keyshortcuts="Escape"`（与既有 `LINK.busy` 时的 Esc 停止一致）；
会话列用 `role=navigation aria-label=会话列表` + `.sess` 的
`aria-current` 表达当前会话。

> 与报告的一处工程偏差：方案写的是 `listbox`/`aria-selected`，落地改用
> `navigation` + `aria-current`。会话项本来就是 `<button>`，套
> `role=option` 会丢掉按钮语义并需要另写方向键导航契约；`aria-current`
> 与现有 `.sess.active` 一一对应，读屏可达且不新增键盘负担。

**③ 转录密度三态**（对应官方 Normal / Verbose / Summary）：输入栏控制行
新增 `#densityPill`，循环 正常 → 详细 → 摘要，档位存
`tuan-web.transcript-density`；`liveTool` / `liveReason` 给每行挂
`data-transcript` 与 `.transcript-full` 全文块，`applyDensity()` 纯本地
切换显隐。实测 verbose 展开工具参数与思考全文、summary 收起全部轨迹、
切三次档位期间**请求增量为 0**、`__PANELS__` state 引用不变，刷新后档位恢复。
顺手修了一个真问题：`liveText()` 原本每次 delta 都 `$('.thinking').remove()`，
思考行一闪而过；现在只清 `liveAgent` 的「生成中 · Esc 停止」占位
（`.thinking:not([data-transcript])`），`endLive` 同口径，思考轨迹才真正可见。

**④ 审批注释（可选）**：审批看板每项加 `data-ap-comment` 输入框，
非空时并入现有 `/api/approve` 请求体的 `comment` 字段；不填时请求体与
之前完全一致。实测请求体
`{id, decision:allow, comment:'请限定在 build 目录'}`。

> 如实边界：真实 `server.py` 的 `/api/approve` 目前只读 `id`/`decision`，
> 注释**会被后端忽略**，本轮不宣称「注释回灌给 Agent」；要做回灌是
> 报告里的 P2 产品决策。对话流的 `liveApproval` 也同步加了同名字段，
> 但 `onEvent` 对 `approval`/`ask` 提前交给看板处理，它是兼容保留的
> 死路径，验证里明确不实测。另：未引入官方 `Ctrl/Cmd+O` 循环键位，
> 避免与 Tuan 既有键位和宿主快捷键冲突，档位只由按钮切换。

**守护与验证**：`tests/test_web_workbench_real_integration.py` 新增
`TestP0Contracts` 4 项静态契约（aria / reduced-motion / 密度视图态 /
审批注释可选），共 14 项；`verify_claude_p0.py` 在 mock 上端到端验证
aria、降级计算值、三态显隐与请求增量为 0、刷新恢复、注释请求体、
暗色与 390dp 手机。P0 验证 + 五套历史回归 + 真系统端到端 +
`node --check` 全通过，JS 错误 0。设计令牌、中国红、自有形态与四项
看板真值不变；P1/P2 未动工。
