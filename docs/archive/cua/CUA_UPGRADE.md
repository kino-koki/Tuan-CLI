# CUA 升级层：把截图—思考—动作串行回路换成「分流 + 逐行流式 + 可打断」
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

## 为什么做

`computer_use.py` 提供的是一组原子动作（click / type / screenshot / hotkey …），
上层仍需「截一张图 → 等模型完整回复 → 点一下 → 再截一张」的回合制循环。
本包不改动原有插件，以共存方式补上 Agent 层本身：
**模型负责想，harness 负责让想法安全、连续、可打断地落地。**

## 五层架构

| 层 | 文件 | 职责 |
|---|---|---|
| ① 本地输入 | `interrupt.py` | VAD/唤醒钩子、6px 鼠标打断、双击 Esc 急停、epoch 竞态作废 |
| ② 路由分流 | `router.py` | 固定命令短路（滚动/复制/打开应用…），不截屏不调模型 |
| ③ 状态与视觉 | `perception.py`、`vision_fallback.py` | 无障碍树/OCR 优先、帧差门控、降采样、单帧 VLM 兜底 |
| ④ 安全闸门 | `safety_gate.py` | 逐条策略检查、硬红线、敏感动作确认、动作预算、速率限制、审计 |
| ⑤ 执行与呈现 | `executor.py`、`overlay.py` | 四模式、后台无障碍点击、透明浮层标注、blast-radius 预览 |

核心调度在 `stream_plan.py`：规划模型不输出 JSON tool call，而是**一行一条命令**；
换行符处即可 parse → gate → execute，第一行点击可落在模型还在生成余下回答时。
`agent.py` 总装三路径（短路 / 单帧定位 / 流式规划），
`mcp_server.py` 暴露 `cua_observe`、`cua_run_task`、`cua_act`、`cua_stop`，
`cli.py` 提供命令行，`plugin.py` 接入 Tuan-CLI 内核。

## 接入方式

`tools/__init__.py` 的 `builtin_tool_plugins()` 中新增 `CuaUpgradePlugin()`，
注册 5 个工具：`cua_run` / `cua_observe` / `cua_act` / `cua_stop` / `cua_impact`。
默认 `dry-run`；`cua_run` 可传 `mode=dry-run|background|drive|guide`。

```bash
python -m cua.cli --text '往下滚' --mode dry-run
python -m cua.cli --impact --text 'click 12 34'
python -m cua.cli --mcp        # 挂给 Claude Code / Codex / Cursor
```

## 逐行命令协议

`move / click / dblclick / rightclick / drag / scroll / type / press / hotkey /
open / say / mark / wait / observe / stop / done`，坐标是截图像素。
任何能吐文本的普通模型都能驱动，不要求 function-calling。

## 实测（本机基准，见 `bench_cua.py`）

- 固定命令短路：平均 **0.022ms**、P95 0.026ms（不含语音识别静音窗口）
- 逐行流式首动作 **180.8ms** vs 等整段回复 **904.9ms**，首动作 **5×**（模拟每步 180ms）
- 急停竞态：200 次里 100 个在途动作全部作废，无误放
- 硬红线：7 条混合指令拦截 4 条危险项，3 条正常动作放行，审计 7 条
- 33 个单元测试全通过（1 项按平台跳过）（`tests/test_cua_upgrade.py`）

## 能力边界（重要）

**已复刻**：命令路由与本地短路、逐行流式执行、四模式、后台无障碍点击、
浮层标注、6px/双击 Esc 打断与在途作废、敏感动作确认门、dry-run、审计、MCP、模型任选。

**未复刻，也不宣称复刻**：原生 audio token 与视频同空间理解、连续整屏视频的
动态语义与跨帧时间建模、生成中插入新输入的底层调度、访问模型内部激活的两级 Probe、
以及同模型 17×/26× 与约 502ms 视觉反应的端到端保证。这些依赖模型侧与云端
实时多模态基础设施，不是 harness 能凭空补出的。

**仍需接真实后端**：`capture`（macOS ScreenCaptureKit）、`ax_provider`（无障碍树）、
`ocr_provider`、`vision_backend`（Ollama / OpenAI 兼容端点）、`backend`（真实键鼠注入）。
当前默认注入为空，因此无后端时行为是**保守拒绝**，不会盲点。

## 后续建议

1. 把 `ToolContext.confirm` 真正接到 `SafetyGate.confirm`（当前读 `yolo` 兜底）；
2. `/undo` 与 `MutationLedger` 对接，让结构化写入可回滚；
3. 接入 `~.tuan/` 配置与 `tuan safe baseline strict` 的网络姿态；
4. 用 `docs/threat_model.md` 的攻击用例替换 `bench_safety` 的玩具集。
