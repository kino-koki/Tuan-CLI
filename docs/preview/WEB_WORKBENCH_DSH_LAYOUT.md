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
