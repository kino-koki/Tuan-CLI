# v47: 后台 CUA 指针安全真修 + 可验证副作用还原
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

## 起点：v45 的「不移动全局指针」是假的

v45 的 `window_click` 用
`xdotool mousemove --window W lx ly click --window W 1`，并在 README、返回串、
文档里宣称「不移动全局指针/焦点」。本轮在真实 Xvfb+xfwm4 上用
`xdotool getmouselocation` 直接验证：

```
before                 x:800 y:500 screen:0 window:1293
after (window_click)   x:15  y:15  screen:0 window:1293   POINTER_MOVED=True
click --window only    x:800 y:500                        POINTER_MOVED=False
```

`mousemove --window` 是真实指针移动（`XWarpPointer`/XTestFakeMotionEvent），
会直接打扰正在用电脑的用户；而 `click --window` 走的 XSendEvent 合成事件
**不带局部坐标**。两者组合既违反硬约束，也没实现宣称的「局部坐标点击」。

## 1. window_click：真·指针安全，真·局部坐标

`_xsend_button()` 用 ctypes 直接构造 `XButtonEvent`：
`type=ButtonPress/ButtonRelease`、`send_event=1`、`window=目标窗口`、
`x/y=局部坐标`、`button=1/3`、`same_screen=1`，经
`XSendEvent(dpy, wid, False, ButtonPressMask|ButtonReleaseMask, XEvent*)` 发出。
用 192 字节 buffer 承载 XEvent union，避免 `XSendEvent` 越界读。
`dblclick` 发两轮 press/release。

- 指针/焦点全程不动（演练前后 `getmouselocation` 完全一致）。
- 滚轮 / 文本 / 热键仍走 `xdotool --window`（XSendEvent，不动指针）。
- **不再假装生效**：返回串明确写 `send_event=True, 多数应用会忽略,
  不保证副作用`；README 同步改成如实口径。

## 2. restorative：真副作用 + 还原现场

显式开启（`/api/cua/policy` + 前端二次确认）后，对
click/dblclick/rightclick 走 `_restore_inject()`：

1. `XQueryPointer` + `XGetInputFocus` 快照指针/焦点；
2. `XTestFakeMotionEvent` + `XTestFakeButtonEvent` 真实注入；
3. 等 0.35s 让目标应用处理；
4. `XWarpPointer` 还原指针；原焦点窗口仍存活才 `XSetInputFocus` 还原，
   否则**不动**并如实报告 `focus_restored=false`；
5. 再取一次指针状态，`pointer_restored` 由实测比较得出，不是硬编码 true。

**BadWindow 防护**：还原到已被关闭的窗口会产生 X Error，默认 handler 直接
abort 进程。加载 libX11 时装 no-op `XSetErrorHandler` 并保活回调对象，
Web 工作台不会因一次还原崩溃。

演练实测（xmessage 弹窗）：
`restorative:click:XTest@[328,355] pointer_restored=True focus_restored=False`
，进程 `poll=0`、原生树 `25→5` 节点、指针精确回到 (811,522)。
即：真正关掉了窗口，且用户鼠标位置没被留下改变。

## 3. 面板编号过滤 WM 装饰（v46 `parent` 的下游落地）

v46 给 `X11NativeTree` 加了 `parent` 并修了评测，但 Web 面板的
`observe()` 仍把整棵 25 节点树编号展示，其中 20 个是 xfwm4 装饰窗口。
`_filter_decorations()` 用 parent 链只保留「具名 client 窗口 + 其子孙」；
无具名窗口 / 无 parent 的历史数据原样返回（不退化）。
`items`、`_last_tree`、编号视图 signature 与 `_ax_click` 的窗口命中
全部基于同一份过滤后快照。演练：25→5 项，真实按钮 `#3 @ (328,355)`。

## 4. 契约 / CI

- 契约 `cua-api-1.15 → 1.16`，新增 `window_click_pointer_safe`、
  `restorative_background_click` 能力键（56→58），登记 1.16 兼容基线。
- `scripts/cua_ci.sh` 22→23 步，新增
  `[23/23] Web 后台 CUA 指针安全 + restorative 还原演练`
  （`scripts/cua_web_pointer_drill.py` 输出 JSON，CI 断言
  `pointer_unchanged` / `restorative.closed` / `decorations_excluded>0`，
  无显示时明确 skipped 不假装通过）。
- README 生成数字块由真值重算（contract 1.16、capability keys 58、
  CI steps 23）；`test_cua_v24` 的步号结构性断言天然适配 23 步。
- `tests/test_web_cua_bridge.py` 新增 4 项（装饰过滤单测、策略/caps、
  window_click 指针不动真机、restorative 真关窗还原真机）。

## 5. 验收

- 桥接/前端回归 **26 OK**（含 4 项 v47 真机断言）；web 全量回归 **22 OK**。
- `scripts/cua_web_pointer_drill.py`：`ok=true`、`pointer_unchanged=true`、
  `restorative.closed=true`、`pointer_restored=true`、
  `decorations_excluded=20`、`image_to_model=false`。
- 契约 `verify(agent, caps)` / `verify_history()` 绿；`readme_cua_numbers --check` 绿；
  `scripts/api_contract.py --check` 绿（716 项，Web API 面未动）。
- 完整 `bash scripts/cua_ci.sh` 23 步全通 `CUA_CI_OK`。

## 诚实边界

- `window_click` 只保证「合成按钮事件已发出」，**不保证应用接受**；
  `send_event=True` 的合成事件被多数 toolkit 忽略。要真副作用必须显式切
  `restorative`（或前台模式），前端已有确认与说明。
- `restorative` 会瞬时移动指针并改变焦点，随后还原；用户活动监视与
  quiet 期让位仍在，但不是「零打扰」，审计里如实给出
  `pointer_restored` / `focus_restored` 证据。
- Xvfb 仍是无 auth 的真实 X11 协议栈带 xfwm4；无 AT-SPI 元素级点击。
- 模型侧三项能力仍为 `false`；对标全部 `comparable=False`；
  `.github/workflows/cua-ci.yml` 仍受 token 缺 `workflow` scope 限制。
