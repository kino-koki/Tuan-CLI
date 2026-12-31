# CUA 升级层能力矩阵 v7–v9
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

| 能力 | 实现 | 证据 |
|---|---|---|
| 探针多轮稳定确认 | `probe_stability.py` | v7 19 测试，flaky 端点不升级 |
| 降级原因分类 | 7 类 + override | caps `vision_probe_degrade_reason` |
| 纯文本编号观测 | `text_observation.py` | v8 23 测试 + Xvfb 真机关窗 |
| 观测充分性门控 | `insufficient_observation` | 不足时拒绝出点击命令 |
| 运行时任务分级 | `runtime_policy.py` | v9 24 测试，结构类短路 |
| 预算耗尽降级 | `RuntimeBudget` | `budget_exhausted` 留痕 |
| 协议收口 | CLI/MCP/ACP | `cua-api-1.3` |
| CI 等价入口 | `scripts/cua_ci.sh` | 364 单测 + 15 真机全通 |

未变边界：`model_native_video` / `model_native_audio` / `internal_activation_access`
仍为 false（外部模型依赖）；校准图仍为白底蓝色方形；真机为无 auth Xvfb 的
真实 X11 协议栈 + XTest，非物理桌面。
