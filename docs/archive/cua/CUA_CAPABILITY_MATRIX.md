# 方案 → 实现逐项对照
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

| 方案能力 | 实现 | 证据 | 状态 |
|---|---|---|---|
| 固定语音命令直执行 | `router.py` 规则表 | 短路 0.022ms；单测 TestRouter | 已复刻 |
| 逐行流式命令、写到一行执行一行 | `stream_plan.py` + `protocol.py` | 首动作 180.8ms vs 串行 904.9ms（5×） | 已复刻 |
| 鼠标轨迹/速率控制 | `protocol.py wait/move`、`safety_gate.py` 速率限制 | TestSafety、TestExecutor | 已复刻 |
| 透明浮层、标注、教学 | `overlay.py`、guide 模式 | `cua_impact`、TestOverlay | 已复刻 |
| 急停、6px 打断、在途动作取消 | `interrupt.py` epoch 机制 | 200 次在途动作 100% 作废 | 已复刻 |
| 无障碍树后台点击 | `executor.py` background 模式 | TestExecutor | 已复刻（需真实 ax 注入） |
| MCP 接入 | `mcp_server.py` 4 方法 | TestAgentAndMCP | 已复刻 |
| 本地小模型视觉兜底 | `vision_fallback.py` OpenAI 兼容端点 | TestVision | 已复刻（ provider 无关） |
| 敏感动作确认、dry-run、审计 | `safety_gate.py` 硬红线 + ledger | 7 条混合指令拦截 4 条 | 已复刻 |
| 帧差门控、降采样、结构化优先 | `perception.py` | TestPerception | 已复刻 |
| 桥接原有 computer_use 原子动作 | `backends.py` | `build_agent()` capabilities | 已复刻 |
| 持续整屏视频上传 | 未实现（仅 change-gated 单帧） | caps.continuous_video=false | 需云侧 |
| 原生 audio token 与视频同空间理解 | 未实现 | caps.native_audio_token=false | 需模型侧 |
| 30FPS 级动态语义更新 / 跨帧记忆 | 未实现 | 公开 API 约 1FPS 为硬限制 | 需模型侧 |
| 生成中插入新输入的底层调度 | 部分（抢占式打断 + epoch） | `interrupt.py` | harness 近似 |
| 两级「激活探针 + 推理审查」 | 未实现（改策略闸门 + 规则引擎） | `safety_gate.py` | 不可精确复刻 |
| 同模型 17×/26×、约 502ms 视觉反应 | 未承诺 | 基准只报首动作与本层延迟 | 不可承诺 |

结论：五层 harness 全部落地并接线；护城河部分保持诚实标注为未实现。
