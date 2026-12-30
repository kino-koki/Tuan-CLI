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
