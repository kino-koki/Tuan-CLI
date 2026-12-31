# v44: Web 后台 CUA 的编号直达 / 队列 / 不抢鼠标硬约束
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

承接 v43（面板 + 后台服务）。v43 里「可视操作」其实**只能看，点了编号只是填进输入框**，
且后台点击会静默降级成全局坐标点击——与「不打扰用户同时使用」硬约束冲突。
v44 把这两处假接线补成真接线。

## 1. 编号直达是真路由

面板点 `[2]` → `POST /api/cua/act {"task":"# 2"}` → `_numbered_click()`：

1. 正则解析 `#N` / `第 N 项`（非编号任务原样交 `agent.handle()`）；
2. 用 **observe() 缓存的同一份结构化树** 构造 `TextualObservation` →
   `TextLocator.click_command("#N")`；`view_signature` 可机器比对，
   杜绝「面板看到的 [2] 与点击时解析的 [2] 不是同一控件」；
3. 得到 `Command("click", {"x":..., "y":...})` → `agent.gate.check()`
   （沿用既有安全闸门/策略/审计）→`agent.executor.execute()`（带 controller
   的 epoch 竞态守卫）；
4. 观测不足（`ref_unresolvable`）**拒绝猜坐标**，job 标 `refused` 并给原因。

全程不调模型、不送任何图像 token：`image_to_model=false`。

## 2. 后台点击策略：strict 不抢鼠标

`Executor._background_click` 在 `ax_click=None` 时会走「[降级坐标]」分支，
即注入全局鼠标——这会打扰用户。v43 的 `build_agent()` 从未传 `ax_click`，
所以该分支是**默认命中**的。v44 在 `_ensure()` 给执行器挂上 `_ax_click`：

| 策略 | 行为 |
|---|---|
| `strict`（默认） | 无元素级无障碍后端时抛错 → Executor 返回失败，**绝不降级为全局坐标点击**；给安全替代提示 |
| `window_scoped`（显式开启） | 通过节点 `id` 找目标 X11 窗口 → `xdotool key --window <id> Return` 发 XSendEvent，**不移动全局指针、不抢焦点**，返回串如实标注范围 |

切换经 `POST /api/cua/policy` + 前端二次确认；找不到窗口则拒绝猜测。
Xvfb 真机实测：`[后台无障碍] window_scoped:key_to_x11:2097153
(XSendEvent, 未移动全局指针)`，`executor.history[-1].ok=True`、
`mode=background`；strict 下 `ok=False` 且无「[降级坐标]」。

## 3. 队列 / 能力 / 审计

- **单 worker 任务队列**：连续 `act` 入队而非返回 `busy`，返回 `queued` 深度；
  `stop()` 清队列并把在途 job 标 `stopped`；job_id 用单调序号（修了同毫秒碰撞）。
- `GET /api/cua/caps`：契约 `cua-api-1.14`、编号直达/队列/监视/策略状态、
  `gate_stats`，模型侧三项能力如实 `false`。
- 指针监视降级明示：`user_activity_monitor` / `monitor_degraded` 进 status/caps，
  前端徽标显示「指针监视降级 · 保守」。
- 事件追加落盘 `<workspace>/.tuan/cua_events.jsonl`，失败不影响主流程。
- 前端：编号项**点击即执行**、队列深度、契约/能力行、策略下拉（带确认）。

## 4. 顺手修掉的真缺陷

1. `tui/common.py` 的 `__all__` 列了 `_bm` / `_bridge_meta` / `_head` / `_subs`
   等**函数内局部名**，导致 `state.py` 的 `from .common import *` 抛
   `AttributeError`，TUI 整体无法导入（上游既存，HEAD/基线都有）。
   移除 4 个幽灵导出后 `QxtTUI` 相关回归恢复。
2. 连续两任务同一毫秒 + 队列已消费时 `job_id` 完全相同 → 单调序号。
3. `_ax_click` 只从 `name` 里找 `x11:<id>`，命中 `xfwm4` 这类有名窗口时
   误报「未找到目标 X11 窗口」→ 优先用节点 `id` 字段。

## 5. 验证

- `tests/test_web_cua_bridge.py`：16 项全过（新增 caps/policy/队列/编号 strict
  不抢鼠标/编号 window_scoped 真后端/视图签名稳定 6 项）。
- Web 相关回归 16 项全过（`test_web_*` / `test_frontend_*` / `test_cmd_web*`）。
- HTTP 端到端（真实 WebServer + cookie 鉴权，端口 18101）：
  `caps` → `observe`(4 项 + 真帧 + signature) → 非法 policy 拒绝 →
  strict `#1` refused → `window_scoped` → `#1` done `[后台无障碍]` →
  两任务入队 → 最终 `done` / `queue_len=0`。

## 诚实边界

- Xvfb 为无 auth 的真实 X11 协议栈，无 AT-SPI；`window_scoped` 走 `xdotool
  key --window` 的 XSendEvent，是**窗口级按键**而非无障碍元素点击，
  不代表已具备原生 AX 元素级后台点击。
- `strict` 下编号点击会被拒绝（这是设计上的保守），用户可显式切
  `window_scoped` 或前台模式；前端均已标注，不假装成功。
- 模型侧连续视频/原生音频/内部激活访问仍为 `false`；面板缩略图只给人看。
- `.github/workflows/cua-ci.yml` 仍受 token 缺 `workflow` scope 限制，
  由 `scripts/cua_ci.sh` 等效落地。
