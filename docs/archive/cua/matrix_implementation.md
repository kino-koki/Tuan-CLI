# 方案 → v2 实现逐项对照
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

| 方案能力 | v2 实现 | 证据 | 状态 |
|---|---|---|---|
| 固定语音命令直执行 | router + EnergyVAD | 0.068ms；260ms 静音窗口 | 已复刻 |
| 逐行流式、写到一行执行一行 | LineStreamParser + Runtime | 首动作 181.9ms vs 904.9ms（5×） | 已复刻 |
| 四套队列 / 背压 / 取消 / 超时 | QueueSet | 4 线程 512 完成 / 3488 拒绝 | 已复刻 |
| 统一时间线与跨帧因果 | Timeline | `action_context()`、causal_chain | 已复刻 |
| 用户插话改需求的抢占语义 | PreemptionManager 7 态 | 1000 次抢占均值 0.017ms | 已复刻（语义层） |
| 像素帧差、动态采样、token 估算 | FrameDifferencer | 1807 帧/秒，bbox/热区/裁剪 | 已复刻 |
| 6px / 双击 Esc 打断 | InputHooks + InterruptController | 200 次在途 100% 作废 | 已复刻（钩子需平台库） |
| 结构化优先、单帧 VLM 兜底 | Perception + VisionFallback | ax/OCR 命中不调模型 | 已复刻 |
| 四模式、浮层、blast-radius | Executor + Overlay | cua_impact | 已复刻 |
| 策略写在代码、硬红线、注入标记 | PolicyEngine | 3 条 critical 全拦 | 已复刻 |
| 事务回滚 /undo（200 条淘汰） | UndoLedger | 快照回滚、turn 回滚 | 已复刻 |
| ToolContext.confirm / YOLO 边界 | plugin.bind | 10 工具注册 | 已复刻 |
| 任意模型流式 planner | planner_providers | SSE / Ollama / CLI / 降级 | 已复刻 |
| 四层评测框架 | EvalHarness | 20 任务 + 分项口径 | 已复刻 |
| 桥接原有 computer_use | backends | capabilities 自报 | 已复刻 |
| 原生 audio token + 视频同空间理解 | 无 | caps=false | 需模型侧 |
| 连续整屏视频 / 跨帧时间建模 | 无（仅 change-gated 单帧） | caps=false | 需云侧 |
| 模型内部激活两级 Probe | 改策略闸门 + 规则引擎 | 文档明确替代架构 | 不可精确复刻 |
| 17×/26×、约 502ms 视觉反应保证 | 不承诺 | 基准只报本层延迟 | 不可承诺 |
