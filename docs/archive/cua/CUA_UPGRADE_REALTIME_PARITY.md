# CUA 升级层 v25–v27 完善记录（实时链路与对标口径）
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

## 最后一处假接线：音频栈从未被消费
`EnergyVAD`、`AudioTokenStream`、`AudioVideoAligner`、`InputHooks` 四个模块
此前只是被 `backends` 挂成对象或被 `__init__` 导出。与本层之前修掉的
`vision_tool` 同类：有实现、有测试、无接线。`audio_input_gateway.py` 补齐：

```
PCM16 → 20ms audio token（真实时间轴） + 能量 VAD 端点
      → 与连续帧 token 合并为统一序列（对齐对可机器验证）
      → unified_payload（token 元数据 + 文本，零像素）
      → partial 增量意图：固定命令立即短路 / 生成中经 override 注入
      → final 意图：走 agent.handle 正式链路
      → 原生输入钩子（6px / 双击 Esc / 键盘接管）挂同一控制器
```

诚实口径：这是 harness 侧结构化视听统一 token 表征，text_only 模式同样可用、
零图像出口；不声称等价于模型原生 audio token 表征，也不提供连续视频跨帧
语义建模。

## 修的真缺陷：生成中重入覆盖 generator
生成流未结束时语音 partial 若直接短路 `handle`，内层 `_run_stream` 会把
`_active_gen` 设成内层迭代器，finally 又置 None，外层旧生成流被吞掉。
现生成中不重入、短路延后并明确留 `shortcut_deferred_to_override` 事件，
统一交给 `runtime.override`；`_run_stream` 另加 prev_gen 保存/恢复保护。

## 语音抢占演练的证据链
`voice_preemption_drill.py` 用真实对象（非恒真断言）复现：

| 阶段 | 实测 |
|---|---|
| 空闲 partial 短路 | 0.65ms，`scroll -3 / done` 进 trace |
| 音频+视频统一时间轴 | 30 audio token、3 video token、3 对齐对 |
| 生成中途插话 | override_queued=True、短路正确延后、epoch 0→1 |
| 旧计划作废 | `click 999 999` 等余下 chunk 不进 trace，插话前第一条保留 |
| 新计划 | `scroll -3` 执行、planner requests=2、审计有 override |
| 收尾 | `_active_gen` 为 None、零图像出口、caps 图像 flag 为 false |

## 对标基准：可比与不可比写进报告
`skydive_benchmark.py` 5 个维度重复取样取 P50/P95，参考值取公开口径
（社区盲测首击约 502ms、合成 322 次/分、17×/26×、OSWorld 2.1 约 2 分钟）。
**所有 `comparisons` 项 `comparable=False`**：对方为真实桌面 + 真实鼠标事件
+ 云端模型，我方为 dry-run 调度开销，数字不构成排名。10 次迭代实测
短路 P50 0.139ms / P95 0.402ms、语音短路 0.12ms、编号纯文本 0.194ms、
视觉桥接 0.25ms、抢占往返 0.53ms、合成吞吐 35 万动作/分——这些只表征
harness 调度上界，不是办公生产力或端到端成功率。

可确认的超越只在**可控性维度**：零图像出口、可离线本地 provider、
模型热切换、动作全程可审计、确定性命令不需要模型参与。`model_native_video`、
`model_native_audio`、`internal_activation_access` 仍为 false，不声称整体等价。

## CI 显示隔离
`ensure_display` 探测出可达显示后存入 `REAL_DISPLAY`，随即默认 `unset DISPLAY`；
只有 [4] 真机测试与 [8] 纯文本编号真机评测显式带回。修掉两类环境耦合：
Xvfb 使本地短路从亚毫秒变数百毫秒、Xvfb 中途回收污染真机 `native_ax` 断言。

## 验收
契约 `cua-api-1.11`：37 工具 / 30 方法 / 35 开关 / 49 能力键。
60 模块、643 单测（skip 11）+ 15 真机、静态门禁 60 文件 0/0、15 步 CI 全通。

## 口径不变
真机为无 auth Xvfb 的真实 X11 协议栈；`.github/workflows/cua-ci.yml` 仍受
workflow scope 限制，由 `scripts/cua_ci.sh` 等效落地。
