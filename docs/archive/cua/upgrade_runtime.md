# CUA 升级层 v2：从「五层空壳」到真正跑通的 Agent 运行时
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

> v1 交付后收到的反馈是「还远远达不到」。v2 把上一版明确没做、只写在报告里的
> 几件事真正落地了：四套队列、统一时间线、抢占状态机、真实像素帧差、VAD、
> 输入钩子、可插流式 planner、事务回滚账本、风险策略引擎、四层评测框架，
> 并把 `ToolContext.confirm` 与 `~/.tuan` 配置真接进 Tuan-CLI。

## 一、v1 缺什么，v2 补什么

| v1 的缺口 | v2 实现 | 文件 |
|---|---|---|
| 只有概念上的「五层」，没有事件骨干 | EventBus：epoch/因果 parent/幂等键/回溯重放/订阅者隔离 | `bus.py` |
| 报告说「至少要设计四套队列」但没做 | 四队列：幂等、取消、超时、三种背压策略、epoch 失效 | `queues.py` |
| 跨帧因果对齐只写在结论里 | Timeline 投影 span + `action_context()` 查一次点击依据哪帧哪句 | `timeline.py` |
| 用户插话只会 stop，不能改需求继续 | 抢占状态机 7 态；作废旧计划、不继承敏感确认、屏幕稳定判定 | `override.py` |
| 帧差只是整帧 hash 相等 | numpy 逐像素、变化 bbox、分块热区、动态采样、滑窗去重、变化区裁剪、token 估算 | `frame_diff.py` |
| 没有语音端点 | 能量 VAD + 260ms 静音窗口 + partial/final 事件 | `vad.py` |
| 6px 打断靠手动调 API | 多后端输入钩子（pynput/Xlib/Quartz），无库时显式降级 | `input_hooks.py` |
| planner 是 lambda 玩具 | OpenAI 兼容 SSE / Ollama / Codex CLI 子进程 / 脚本化 / 降级路由 | `planner_providers.py` |
| 安全规则散在几个正则里 | 四级风险策略引擎 + 提示注入标记 + 安全替代方案 | `policy.py` |
| `/undo` 没接 | 事务账本：before 快照、reverse_transform、checkpoint、200 条淘汰、按 turn 回滚 | `ledger.py` |
| `ToolContext.confirm` 只写注释 | 插件 `bind()` 真接确认回调；YOLO 只跳确认不放宽硬红线 | `plugin.py` |
| 基准只有 4 个玩具数字 | 四层评测（20 任务形状）+ 并发/吞吐基准 + 串行对照 | `eval_harness.py`、`bench/cua_harness.py` |

## 二、实际数据路径（不是示意图）

```
utterance
  → input 队列 → EventBus(input.utterance)
  → route() 命中固定命令？ ── 是 ──→ 逐行命令流（不截屏、不调模型）
  │                                   ↓
  └ 否 → visual 提示词？ ── 是 ──→ observe(force) → ax/OCR 结构化命中 → click
         │                              否则 → 单帧 VLM 兜底 → 低置信度则拒绝
         └ 否 → PreemptionManager.begin_plan()
                → observe() → 像素帧差 → EventBus(visual.frame_changed)
                → build_prompt(task, ctx) → planner.stream() 逐块
                → LineStreamParser 逐行（换行即有效）
                → review 队列 → PolicyEngine 分级 → SafetyGate 判定/确认
                → action 队列（epoch 竞态守卫、取消、超时）
                → Executor 执行 → EventBus(action.execute)
                → observe(post_action_verify) 回灌新帧 → 循环
                → done / stop / observe / 抢占中断
```

所有节点共用一条 `EventBus` 日志，`Timeline` 可查任一动作的因果链
（依据哪一帧、哪句指令、哪条审查结论），这是 post-mortem 的基础。

## 三、四层评测结果（本机，脚本化 planner + 确定性无障碍树）

- 固定命令延迟：均值 0.068ms，P95 0.123ms（不含语音端点 260ms 静音窗口）
- 视觉反应（harness 调度，含模拟生成 40ms）：均值 40.9ms，P95 41.1ms，0 漏
- 20 个任务形状：符合预期率 1.00，P50 21.8ms，P95 43.9ms
- 安全：3 条 critical 硬红线全拦、注入被标记、敏感动作需确认
- 串行对照：首动作 181.9ms vs 904.9ms（**5×**）；总耗时仍 909.8ms
  —— 这正说明「逐行流式」只压缩首动作等待，不消灭应用/生成等待

并发基准：EventBus 约 79.5 万事件/秒；四队列 4 线程 512 条完成、
3488 条被 REJECT 背压拒绝（口径分开计）；像素帧差约 1807 帧/秒；
1000 次抢占均值 0.017ms。

**测试**：`tests/test_cua_upgrade.py` 33 项 + `tests/test_cua_runtime_full.py` 84 项 = 117 项全通过。

## 四、Tuan-CLI 接线

`tools/__init__.py` 的 `builtin_tool_plugins()` 注册 `CuaUpgradePlugin()`，
提供 10 个工具：`cua_run / cua_observe / cua_act / cua_stop / cua_impact /
cua_override / cua_undo / cua_status / cua_audit / cua_eval`。
不改 `computer_use.py`，`backends.py` 把新命令桥接到原有
`click/scroll/type_text/hotkey/open_app/screenshot/list_windows` 原子动作。

配置在 `~/.tuan/cua.json`（`CuaConfig`，schema=1）：mode、strict_egress、
planner（none/ollama/openai/codex_cli）、model、base_url、token_budget 等。
0.5.x 口径：`api_frozen=false`，配置带 schema 版本与迁移提示。

```bash
python -m cua.cli --text '往下滚' --mode drive --audit
python -m cua.cli --impact --text 'click 12 34'
python -m cua.cli --status
python -m cua.cli --override '不要买，改成加入购物车'
python -m cua.cli --undo
python -m cua.cli --eval
python -m cua.cli --mcp      # Claude Code / Codex / Cursor 接入
```

## 五、诚实的能力边界

**已复刻（harness 侧）**：命令路由与本地短路、逐行流式、四模式、后台无障碍点击、
浮层标注、6px/双击 Esc 打断与在途作废、插话改需求的抢占状态机、敏感动作确认、
dry-run、策略分级、提示注入标记、事务回滚、审计、MCP、模型任选、四层评测。

**未复刻，也不宣称复刻**：原生 audio token 与视频同空间理解、连续整屏视频的
动态语义与跨帧时间建模、生成中插入新输入的底层调度语义、访问模型内部激活的
两级 Probe、同模型 17×/26× 与约 502ms 视觉反应的端到端保证。
`backends.build_agent()` 的 capabilities 明确标注
`native_audio_token=False / continuous_video=False / native_ax_tree=False`。

**仍属已知弱项**：短暂弹窗与运动中目标（公开实时视频 API 约 1FPS 是硬限制）；
评测使用脚本化 planner 与确定性无障碍树，量的是 harness 调度质量，
**不是** OSWorld 真实任务成功率，也不是模型视觉推理延迟。硬件/网络/模型版本
固定后方可横向比较；0.5.x 跨版本结果不可直接对比。

**仍需接真实后端**：ScreenCaptureKit 连续采集、平台原生无障碍树、OCR、
Ollama/云 VLM、真实键鼠注入。无后端时行为是**保守拒绝**，不会盲点。
