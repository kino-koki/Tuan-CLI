# CUA 升级层 v13–v15 完善记录

## 本轮修的 6 个真实缺陷（都不是加功能，是把"看起来对"改成"真的对"）

| 缺陷 | 后果 | 修复 |
|---|---|---|
| hybrid 事件无 ts | 审计时间线全部压成采集时刻 | 真实 `ts` + `seq` |
| `image_exits.observation_frame` 硬编码 false | 出口扫描有假阴性 | 实查 perception 帧历史 |
| guard 透传 `provider`/`complete` | 可绕过护栏拿到真实 provider | 封闭出口 + `complete` 拒绝 |
| `ax_provider` 取错层级 | text_only 编号视图恒空、caps 报 0 | 从 `runtime.perception` 取 |
| vision 分支只恢复引用 | text_only→vision 后视觉兜底实际没接回 | 暂存并恢复真实 backend |
| text_only 重复包裹护栏 | 嵌套 guard，vision 只脱一层留幽灵 | 不重复包裹 + 逐层解包 |

另修：`adaptive_smoke` docstring 残留「红色圆形」；vision 模式残留编号定位器；
flaky 判定原先覆盖具体降级原因（改为新增 `flaky` 字段）。

## v14 运行时热切换
`model_switch.switch()`：换模型不重建 agent → 清 `ps.CACHE`/`vc.CACHE` →
`force` 重探 → `adaptive.apply` 完整迁移（视觉后端、视频护栏、编号定位器、
运行时策略、混合控制器、能力字段）→ 审计 `model_switch` 事件。旧 hybrid
事件按原顺序迁移、序号接续。CLI / MCP / ACP 三处可调。

## v15 往返演练
`switch_drill.py` 起 3 个真实 OpenAI 兼容本地端点（视觉 / 纯文本 / 抖动），
序列 `vision → text_only → 抖动 text_only → vision`，逐步校验 8 项真实接线、
能力字段、图像出口、审计顺序与端点请求数：

- `vision_endpoint=4`（初始 2 轮 + 切回 2 轮）、`text_endpoint=1`（首轮失败即止）、
  `flaky_endpoint=2`（通过一轮后抖动失败且**不升级**）
- 审计时间线有序、图像出口零违规、编号命令真实路由到执行器（dry-run 下按设计跳过）
- 约 0.5s 跑完，无 DISPLAY 依赖；CI 第 9 步一键复现

## 口径
契约 `cua-api-1.7`（28 工具 / 21 方法 / 26 开关 / 39 能力键），历史基线
只增不删。51 模块、469 单测 + 15 真机、门禁 0/0、10 步 CI 全通。
模型侧三项仍为 false；真机为无 auth Xvfb 的真实 X11 协议栈；
`.github/workflows/cua-ci.yml` 仍受 workflow scope 限制，由 `scripts/cua_ci.sh` 等效落地。
