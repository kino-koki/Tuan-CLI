# CUA 升级层 v16–v18 完善记录
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

## 核心修正：v9 的 `vision_tool` 是假接线
运行时策略会为视觉必需任务给出 `vision_tool` 决策，v10 的主链接线此前
**只发了一个审计事件**——决策字符串变了，但没有任何图像/视频载荷被消费，
预算也没真正扣。v16 补上真实消费点 `vision_task_bridge.py`：

1. 连续帧缓冲补齐 `obs.frame`（否则 VisionFallback 因无帧跳过 VLM 定位）
2. 结构化优先 / 视觉 backend 单帧定位；按 `VisionFallback.calls` 真实增量
   记账，**结构化命中不算送图**
3. 有连续帧时跑 `VideoTokenPipeline`，产生真实 token 载荷与 provider 回复；
   回复里的坐标可作兜底定位
4. 每次送图显式 `RuntimeBudget.spend`，`image_calls` / `video_runs` /
   `video_tokens` 全可观测
5. 产出 `click` 命令交给既有安全闸门；text_only 直接拒绝（双保险）

`Runtime.handle` 新增 `handle_vision` 钩子，`hybrid=None` 时行为逐字不变。

## 预算耗尽从「字符串」到「真实降级」
`adaptive.degrade()` 复用 `apply` 的完整接线逻辑，把 backend、视频护栏、
编号定位器、混合控制器、能力字段全部迁移到 text_only，并**保留已耗尽的
预算账本**（降级不该重置账本）。降级后按新控制器重判当前任务，避免本轮
仍按旧策略放行——实测审计顺序为
`vision_tool → vision_task_result → budget_downgrade → blocked_visual`。

## 修的真缺陷
- MCP/ACP 调热切换时传空 `{}` 作 caps，`switch` 结果正确但 agent 自身
  `adaptive_policy` 不同步；现支持 `caps=None` 并同步能力字典。
- 有 DISPLAY 时 `observe` 会多采一帧进环形缓冲，测试原先硬断言 3 个视频
  token 偶发失败，改为 `>=3`（不是代码缺陷，是测试口径）。
- 历史测试把契约版本硬断言到具体小数版，每次升版全红；统一为前缀兼容。

## 可复现演练
`budget_drill.py` 无需 DISPLAY / 外网：注入可调用视觉 backend + 真实 PNG 帧，
预算压到 1 次图像调用，三步验证
「真实送图（click 123 45 / 3+ 视频 token / 2+ 图像调用）→ 耗尽降级 →
连续拒绝」，并断言降级后零送图、预算状态延续、审计有序、图像出口 clean。

## 验收
契约 `cua-api-1.8`（30 工具 / 23 方法 / 28 开关 / 41 能力键）；
53 模块、512 单测 + 15 真机、门禁 0/0、11 步 CI 全通。

## 口径不变
模型侧三项仍为 false；桥接用的是 harness 持有的载荷/协议/预算，
不声称提供模型内部激活或原生连续视频建模；真机为无 auth Xvfb 的真实
X11 协议栈；工作流文件仍受 workflow scope 限制，由 `scripts/cua_ci.sh`
等效落地。
