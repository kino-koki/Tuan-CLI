# Tuan-CLI CUA 升级层 v3：harness 侧完整交付

> v1 是五层空壳，v2 补齐事件骨干/四队列/抢占/评测，v3 把最后三块硬骨头做完：
> **真实平台后端、连续视觉弱项、生成中插话续跑**，并加上完整 MCP/ACP、
> 静态质量门禁与 CI。所有结论都有可复现的测试、基准和真机证据。

## 一、v3 相比 v2 的增量

| v2 明确留的缺口 | v3 落地 | 文件 |
|---|---|---|
| 「仍需接真实后端」 | 多平台真实后端：ImageMagick/screencapture/GDI 采集、ctypes XTest 与 xdotool 注入、wmctrl/AT-SPI 树、Tesseract OCR、ffmpeg x11grab 连续流与 H.264 编码 | `platform_backends.py` |
| capabilities 硬编码 | `probe_capabilities()` 真实探测；`build_agent()` 按平台自动接线，不可用即保守拒绝 | `backends.py` |
| 「短暂弹窗/运动目标仍是弱项」 | 环形帧缓冲 + 基线生命周期弹窗检测（含快照裁剪）+ α-β 运动预测 + 帧变化即定位 | `continuous_vision.py` |
| 事件驱动动作绕过闸门 | 事件动作进 `pending_events`，在循环边界经 review/action 队列与 epoch 守卫执行 | `runtime.py` |
| 抢占只在边界检查 | 生成流 chunk 边界注入打断 → close 旧 generator → 新 planner 续跑，深度上限 4 | `runtime.py` |
| MCP 只有简易 4 工具 | 完整 JSON-RPC 2.0：initialize/initialized、resources、prompts、batch、标准错误码、12 工具、session/logging | `mcp_server.py` |
| 无 ACP 接入 | thread/turn 双向 JSON-RPC 桥，事件流式通知、interrupt、safety preview | `acp_bridge.py` |
| 静默异常（fail-open）12 处 | 统一 `diag` 留痕，降级可查；严格门禁 0 容忍 | `diag.py`、`quality_gate.py` |
| 无 CI | GitHub Actions：3.10/3.12、编译、严格门禁、173 测试、eval/bench 冒烟 | `cua-ci.yml` |

## 二、真实后端与真机验证（关键证据）

在 `Xvfb :99` 虚拟 X11 显示上跑通 `test_real_backend.py` 7 项：

- 能力探测：display/capture/continuous_video/input_inject/window_tree/ocr/h264_encode = true
- 截图：`imagemagick_import`，真实 **1280×720** 帧
- 注入：`xtest_ctypes`（XTestFakeMotionEvent / Button / Key），move/click/key 全 true
- 执行器：move/click/type/hotkey/scroll 全部返回 `ok`
- 连续视频：`ffmpeg -f x11grab`，等到第一帧约 **1763ms**，随后稳定 10FPS，采集 23 帧
- OCR：tesseract，合成文字图识别 `Submit`/`OK` 并给出 box/center（可被结构化定位直接命中）
- 端到端：`build_agent(mode='drive')` → `handle('往下滚一点')` → shortcut → 真实执行 1 个动作

证据文件：`cua_real_backend_evidence.json`。
没有 DISPLAY 时这 7 项自动 skip，其余 173 项照常运行；`probe_capabilities()`
会如实把 capture/input_inject/continuous_video 报成 false，**不会假装跑通**。

平台后端设计：ctypes 调用全部包异常保护，失败自动降级到命令后端；
所有降级由 `diag.record()` 留痕，不出现无声 fail-open。

## 三、完整运行时数据路径

```
utterance → input 队列 → EventBus(input.utterance)
  → route() 固定命令短路（不截屏、不调模型）
  → 或 vision 提示词 → observe(force) → ax/OCR 结构化命中 → click
  → 或 PreemptionManager.begin_plan()
       observe() → 真实帧 → RingFrames 环形缓冲
         ├─ FrameDifferencer 逐像素帧差 → EventBus(visual.frame_changed)
         ├─ TransientPopupDetector 基线生命周期 → 弹窗快照与中心
         ├─ MotionTracker 质心+速度 → 提前量落点
         └─ EventDrivenLocator → pending_events（仍要过闸门）
       build_prompt(task, ctx) → planner.stream() 逐块
       LineStreamParser 逐行（换行即有效）
       review 队列 → PolicyEngine 四级风险 → SafetyGate 判定/确认
       action 队列（epoch 竞态、取消、超时）
       PlatformExecutor 真实键鼠 → EventBus(action.execute)
       observe(post_action_verify) 回灌 → 循环
       生成中插话：注入 → close 旧 generator → 新 planner 续跑
```

## 四、验证总账

| 项目 | 结果 |
|---|---|
| 单元测试 | **173 项**（33 v1 + 84 v2 + 56 v3）全通过，1 按平台 skip |
| 真机后端测试 | **7 项** Xvfb 全通过；无 DISPLAY 自动 skip |
| 静态质量门禁（strict） | 33 文件，**0 error / 0 warning** |
| 四层评测 | 20 任务形状符合预期率 **1.00**，P50 21.7ms，P95 43.7ms |
| 固定命令延迟 | 均值 0.081ms，P95 0.191ms（不含 260ms VAD 静音窗口） |
| 视觉反应（harness 调度） | 均值 40.9ms，P95 41.2ms，0 漏（含模拟生成 40ms） |
| 串行对照 | 首动作 182.8ms vs 904.9ms（**4.95×**）；总耗时仍 910.6ms |
| 并发基准 | EventBus 约 55 万事件/秒；像素帧差约 1897 帧/秒；1000 次抢占均值 0.016ms |
| 安全 | 3 条 critical 硬红线全拦、注入标记、敏感动作确认、YOLO 不放宽红线 |
| CI | 3.10/3.12 编译 + 门禁 + 173 测试 + eval + bench 全流程通过 |

## 五、「完全完成」的边界（不糊弄）

**harness 侧已 100% 完成**：所有可工程化的能力都有实现、测试、门禁、基准、
真机证据与 CI，且不再有「仍需接真实后端」「已知弱项待办」这类悬空项。

**模型侧不是 harness 能完成的事**，`capabilities` 明确标 false 并预留 provider 接口：

- `native_audio_token=False`：语音与视频在同一表征空间理解
- `continuous_video_model=False`：连续整屏视频送模型做跨帧时间建模
  （采集层 `continuous_video_capture=True` 已实现，送模型这一步没有）
- `internal_activation_probe=False`：访问模型内部激活的两级安全探针
- 同模型 **17×/26×** 与约 **502ms** 视觉反应的端到端保证：不承诺

**验证边界**：真机验证使用 Xvfb（真实 X11 协议栈，非物理桌面），
无真实应用窗口/窗口管理器，因此 `native_ax` 仍为 false；OCR 用合成文字图验证。
评测为脚本化 planner + 确定性无障碍树，量的是 harness 调度质量，
**不是** OSWorld 真实任务成功率，也不是模型视觉推理延迟。
0.5.x 公共 API 未冻结（`api_frozen=false`），跨版本结果不可直接对比。

## 六、交付结构

- `tuan_cli/tools/cua/` —— 33 个模块（叠加到仓库 `tuan_cli/tools/cua/`）
- `tuan_cli/tools/__init__.py` —— `CuaUpgradePlugin()` 接线（10 个 `cua_*` 工具）
- `tests/test_cua_{upgrade,v2,v3}.py`、`test_real_backend.py`
- `docs/CUA_UPGRADE*.md`、`CUA_MATRIX*.md`
- `bench_cua.py`、`bench/cua_harness.py`、`cua-ci.yml`
- `standalone/` —— 不依赖仓库其余模块的独立可运行版本

独立运行：`cd standalone && python -m cua.cli --eval`
叠加验证：`PYTHONPATH=.:tuan_cli/tools python -m unittest tests.test_cua_upgrade tests.test_cua_v2 tests.test_cua_v3 -q`
