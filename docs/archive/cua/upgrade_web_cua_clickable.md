# v45: 让可视操作真正可点 + 契约零漂移 + 生产形态修复

## 起点：排查出三类"看着绿其实没接线"

1. **契约/文档漂移**：v43/v44 新增的 9 个 `/api/cua/*` 端点没进
   `bench/api-contract.json` 基线、`docs/API_ENDPOINTS.md` 也没重生成。
   `pytest tests/test_api_contract.py tests/test_api_contract_expanded.py` 有
   **8 项失败**（`compatibility_report_ok` / `endpoints_doc_matches_snapshot` /
   `cli_check_exits_zero` / `total_item_count` 等）。基线同时落后 19 个
   mediaengine 端点与 1 个 cli 子命令，属历史漂移。
2. **默认策略让面板不可点**：v44 默认 `strict`，点编号一律 `refused`
   （"拒绝静默降级为全局坐标点击"）。保守是对的，但「可视操作」等于没做。
3. **生产形态不可用**：`backends.build_agent()` 里
   `__import__('cua.audio_token', ...)` 隐式要求 `tuan_cli/tools` 在 sys.path；
   wheel 安装形态下没有这条路径，后台 CUA 会直接 `ModuleNotFoundError`。
   此前所有验证都带 `PYTHONPATH=".:tuan_cli/tools"`，把这个缺陷盖住了。

## 1. window_click：可用且不抢鼠标

新增第三态策略并设为默认（v44 的 strict / window_scoped 保留可切回）：

| 动作 | xdotool 调用 | 是否动全局指针/焦点 |
|---|---|---|
| click / dblclick / rightclick | `mousemove --window W lx ly click --window W 1/3` | 否 |
| scroll | `click --window W --repeat N --delay 60 4/5` | 否 |
| type | `type --window W --delay 12 ...` | 否 |
| hotkey | `key --window W <combo>` | 否 |

`--window` 一律走 XSendEvent；局部坐标 `(lx,ly)` 由编号节点 box 换算。
返回串如实标注「应用是否接受由目标窗口决定」，不把"已发出"吹成"已生效"。

**关键防回归**：Executor 只对 `click/dblclick/rightclick` 路由到 `ax_click`，
scroll/type/hotkey 会落到 `PlatformExecutor` 注入**全局键鼠**。v45 在
`_numbered_click` 里对 background 模式统一走 `_ax_click`，并复现安全闸门、
epoch 守卫与 `executor.history`；失败/拒绝也记入历史（此前审计丢负例）。

前端新增动作下拉 + 参数框、审计时间线与导出按钮，策略下拉默认
`window_click`，切换非 strict 需二次确认。

## 2. 六类编号动作

`#N` / `#N 双击` / `右键` / `滚动 -3` / `输入 hello` / `热键 ctrl+s`
（中英文关键词均可）→ `_parse_action` → `TextLocator` 定位 → `Command` →
`gate.check` → 窗口级后台执行。`#9999` 返回
`insufficient_observation:ref_unresolvable` 并拒绝猜坐标。
动作上下文经 `_pending_action` 传给 `_ax_click`（单 worker 串行，用完即清）。

## 3. 审计时间线

`GET /api/cua/timeline`：内存事件、落盘 `.tuan/cua_events.jsonl`、
`gate.export()`、`executor.history` 四来源各自标注 `source`，不合并成假流。
前端展示计数并可导出 JSON。`image_to_model` 恒 false。

## 4. 契约收口（真正的"文档零漂移"）

- `POST /api/cua/resume` 原为 `else` 分支，静态提取器只认
  `if path == "/api/..."`，端点收不进快照 → 改显式 `elif`。
- `scripts/api_contract.py --update` 推进基线并重生成
  `docs/API_ENDPOINTS.md`（web_api 122→124，共登记 9 个 cua 端点）。
- `test_total_item_count` 的写死 684 改为「现场收集与基线总量一致」的
  结构性断言（真值 716），后续合法新增不再需要回头改测试。
- 新增回归 `test_cua_endpoints_declared_and_documented`：逐个断言 9 个端点
  在契约快照、基线、端点文档中；`test_unauthorized_cua_get_rejected` 用真实
  WebServer 断言 observe/timeline/caps 无 cookie 一律 401（缩略画面是敏感数据）。

## 5. 生产形态修复

`backends.py` / `continuous_vision.py` / `switch_drill.py` /
`text_only_eval.py` 里的 `cua.xxx` 顶层导入统一改相对导入。
验证：`PYTHONPATH="."`（不含 `tuan_cli/tools`）下 `BackgroundCuaService`
可用、observe 拿到真实帧与 4 项 native_ax、编号动作真机 done。
70 个 cua 模块逐个 import 零失败。

## 6. 验证总账

- 契约测试 **48 passed**；桥接回归 **22 OK**；web 回归 **22 OK**；
  cua 模块导入 70/70。
- Xvfb `:98` 真机 6 类动作全部 `done / numbered`，`#99` refused，
  gate `allowed:6 denied:0`。
- 生产形态 HTTP 端到端（真实 WebServer + cookie 鉴权，仅 `PYTHONPATH=.`）：
  caps `window_click` → observe(4 项+真帧) → `#1` / `#1 双击` / `#1 输入 hi`
  全部 done → timeline 四来源计数 → status 全字段。
- `scripts/api_contract.py --check` 绿：未变 716 / 新增 0。

## 诚实边界

- XSendEvent 事件**已发出**，但目标应用可能忽略 `send_event=True`；
  Xvfb 无 AT-SPI，`window_click` 是窗口级而非无障碍元素级点击。
- 仍不声称模型侧原生连续视频/音频/内部激活访问（三项 false）；
  面板缩略图只给人看。
- `.github/workflows/cua-ci.yml` 仍受 token 缺 `workflow` scope 限制。
