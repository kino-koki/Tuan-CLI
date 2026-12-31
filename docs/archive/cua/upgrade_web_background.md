# v43: Web 工作台的可视操作 + 后台 CUA（不打扰用户）
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

## 先修了一个重大回归

排查时发现上一轮「整合推送」把远端 `0467c71` 之后的内容搞坏了：

- **986 个文件被误删**：`tuan_cli/resources`(323) / `tools`(198) / `ports`(77) /
  `runtime`(62) / `mediaengine`(34) / `web`(33) / `ui`(31) / `core`(12) …
- **52 个文件被降级**成旧版（例：`core/write_boundary.py` 丢了
  `ANCHOR_FD_ATTR`，导致 `tools/filesystem.py` 导入失败）。

本轮先把 986 个误删文件 `git checkout 0467c71 --` 全量恢复，再把 52 个非
本轮有意改动的文件恢复基线版本，保留 19 个合法改动文件与新增文件。
恢复后 `ANCHOR_FD_ATTR` 重新到位，CUA 工具集可正常导入。

## 可视操作面板

- 新增 `tuan_cli/web/_frontend_cua.py`：自包含 CSS/HTML/JS 片段，沿用页面
  既有设计令牌（暖纸 / 橄榄墨 / 玻璃面），移动端全宽适配。
- `tuan_cli/web/frontend.py` 用 `_inject_panel()` 在 `</body>` 前注入到**桌面与
  手机两个页面**，幂等、找不到锚点则追加，不改巨型设计稿字符串。
- 面板内容：状态徽标、画面缩略、编号观测列表（点击填入任务）、后台任务输入、
  模式切换、急停 / 恢复、动作轨迹，1.5s 轮询状态，展开时拉观测。

## 后台 CUA（不打扰）

`tuan_cli/web/cua_bridge.py` 的 `BackgroundCuaService`：

| 约束 | 落地方式 |
|---|---|
| 不抢鼠标 | 默认 `mode="background"`，点击走 `ax_click`/结构化控件树；`drive`/`guide` 需 `allow_foreground=true` 且前端二次确认 |
| 人一动就让位 | daemon 线程 0.35s 采样指针 → `InterruptController.pointer_moved()` 推进 epoch、作废在途动作 |
| 不硬闯 | 任务先 `_wait_quiet()`；用户持续活动则 `deferred_user_active`，**零动作执行** |
| 自动恢复 | 静止 `quiet_seconds` 后 `controller.resume()`（同样推进 epoch），可关 `auto_resume` |
| 不阻塞聊天 | 任务独立 daemon 线程，同一时刻仅一个 job |
| 不送图给模型 | 缩略图只给前端，`image_to_model=false`；感知走编号文本观测 |

API（同源 cookie 鉴权，复用既有 P0-03 机制）：
`GET /api/cua/status`、`GET /api/cua/observe`、
`POST /api/cua/act|mode|stop|resume`。`server.py` 与拆分版 `handler.py` 同步挂载。

## 真实修掉的缺陷

1. `observe()` 原以为截图后端返回 bytes，实际返回 `Frame(data=...)` → 真机
   上 `frame` 恒为空。已兼容 `Frame`/bytes，并从 `center`/`box` 补出 x/y。
2. `_run()` 把 `HandleResult.commands` 的 `Command` 对象塞进 `job`，
   `status()` 序列化时 **HTTP 500**。已统一 `_cmd_str()` 字符串化并加回归测试。
3. `wait_timeout` 原写死 30s，Web 交互不友好 → 改为可配置、默认 8s。

## 验证

- `tests/test_web_cua_bridge.py`：10 项全过（面板注入/幂等、前台守卫、状态形状、
  JSON 可序列化、用户活动让位、观测形状、控件齐备）。
- Xvfb `:98` 真机：`tree_source=native_ax`、4 项真实窗口（含坐标）、
  真实截图缩略帧（data URL 7819 字符）。
- 真实 `WebServer` 端到端（cookie 鉴权）：`/` 200 → `status` → `observe` →
  `act` → job `done ['scroll -3','done']` → `stop`/`resume` → 空任务 400。
- 用户持续活动演练：`deferred_user_active 用户正在操作, 已让出控制权
  (未执行任何动作)`，mode 仍 background、busy=False。

## 诚实边界

- 沙盒 Xvfb 为无 auth 的真实 X11 协议栈，非物理桌面；AT-SPI 不可用，
  控件树走 X11 原生窗口层级（故坐标有负值等原始几何）。
- `background` 模式在无 `ax_click` 后端时会**明确标注降级**为坐标点击，
  不是静默抢鼠标；当前 `build_agent` 走的是 harness 默认后端。
- 面板缩略图是"给人看"的，不等于模型侧连续视频理解；模型侧三项能力
  仍为 false。
