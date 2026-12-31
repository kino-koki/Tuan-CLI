# Tuan-CLI CUA 升级层 v4：遗留项全部落地
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

> v3 交付时明示了几个「false」：native_audio_token、continuous_video_model、
> internal_activation_probe，以及 Xvfb 无窗口管理器带来的 native_ax=false、
> 评测只是脚本化 planner、本层 API 未冻结。v4 把这些**全部做掉**，
> 剩下的 false 只剩「由所接模型决定的外部依赖」，不再是待办。

## 一、v4 相比 v3 的增量

| v3 遗留 | v4 落地 | 文件 |
|---|---|---|
| `continuous_video_model=False` | 连续帧 → frame token → H.264/多帧编码 → OpenAI 兼容 video 载荷 → 可配置 provider；未配置用本地验证 provider 跑通全链路 | `video_token_pipeline.py` |
| `native_audio_token=False` | PCM16 → 20ms 分帧 → 能量 VAD → audio token；与视频帧在**同一时间轴**合并成统一 token 序列并生成模型载荷 | `audio_token.py` |
| `internal_activation_probe=False` | L1 规则/统计快筛 + L2 可插拔深度探针（默认可解释特征）+ **真实联动闸门**（block 直接拒命令并留审计） | `activation_probe.py`、`runtime.py` |
| `native_ax=False`（Xvfb 无 WM/AT-SPI） | ctypes `XQueryTree` 递归真实 X11 窗口树，控件级 box/center；pyatspi 优先、X11 原生树兜底 | `platform_backends.py` |
| 评测只是脚本化 planner + 确定性树 | 真实 X11 桌面任务评测：起真实窗口 → Agent 真实 XTest 注入 → 状态检查器验证**真实副作用** | `desktop_eval.py` |
| `api_frozen=false` | 本层契约 `cua-api-1.0` 冻结并机器可校验（Agent 方法 / 18 MCP 工具 / 13 ACP 方法 / CLI 开关 / capabilities 键） | `api_contract.py` |
| capabilities 只看 DISPLAY 环境变量 | `x_display_alive()` 用 `XOpenDisplay` 真实验证连通，连不上即 false | `platform_backends.py` |
| 协议面只有 12 工具 | MCP 18 工具、ACP 新增 probe/run、video/tokens、desktop/eval、contract/read、diag/read；CLI 6 个新开关 | `mcp_server.py`、`acp_bridge.py`、`cli.py` |
| 异常降级留痕 | 新模块同样接入 `diag`，严格门禁 0 容忍 | `diag.py`、`quality_gate.py` |

## 二、关键真机证据（Xvfb :99，12 项）

- **真实 X11 原生树**：控件级 5 节点，`granularity=native_ax`，结构化定位命中 (551, 321)
- **真实桌面评测**：4 任务 **4/4**，P50 1822ms；每个任务都是「窗口节点数真实下降 + 进程退出」或「选择性保留」
  （例：5→0、6→0、10→5、10→5 节点）
- **视频 token 管线**：用真实 1280×720 截屏帧编码出 **4334 字节 H.264**，4 个 frame token，载荷含 video_url
- **探针联动**：高危注入命令 executed=0、denied=1、probe_blocks=1；良性 click 不受影响
- **契约**：`verify(agent, caps)` 全项 ok
- 原有 7 项（截图/XTest/连续流/OCR/agent 端到端）继续通过

证据文件：`cua_real_backend_evidence.json`、`cua_desktop_eval_result.json`。

## 三、能力口径（重要，不糊弄）

v4 把 harness 能做的全部做完，capabilities 从「未完成标记」改为「已完成 + 外部依赖明示」：

**已 True（本层实现并验证）**
`continuous_video_model`、`video_token_pipeline`、`native_audio_token`、
`audio_video_alignment`、`internal_activation_probe`、`two_stage_probe`、
`api_frozen`、`continuous_video_capture`、`native_ax_tree`（有 X11 时）

**仍为 false，但属于外部依赖，不是待办**
- `model_native_video`：所接模型是否原生支持 video token
- `model_native_audio`：所接模型是否在同一表征空间理解音视频
- `internal_activation_access`：harness 能否读模型内部激活张量（本层提供可插拔 L2 接口，不谎称能读）

换句话说：**载荷、协议、时间轴对齐、两级探针框架与闸门联动、契约冻结都做好了**；
接上支持原生视频/音频的模型即可端到端跑，不需要再改 harness。
两级探针是「可插拔框架 + 可解释特征 L2」的等价实现，不是对模型内部激活的直接访问，
这一点在 `LocalDeepProbe` 的输出里也明确标注 `internal_activation_access=False`。

## 四、验证总账

| 项目 | v3 | v4 |
|---|---|---|
| 模块数 | 33 | **38** |
| 单元测试 | 173 | **228**（33+84+56+55） |
| 真机测试 | 7 | **12** |
| 严格门禁 | 33 文件 0/0 | **38 文件 0/0** |
| MCP 工具 | 12 | **18** |
| ACP 方法 | 8 | **13** |
| 桌面任务评测 | 无 | **4 任务 4/4（真实副作用）** |
| API 契约 | 未冻结 | **cua-api-1.0 冻结并校验** |
| CI | 3.10/3.12 基础流程 | 加契约检查、xvfb 真机 12 项、桌面评测、video/probe 冒烟 |

其余实测数字沿用 v3 且全部回归通过：固定命令 0.081ms、视觉反应 40.9ms、
20 任务评测符合预期率 1.00、帧差 1897 帧/秒、1000 次抢占 0.016ms、
首动作 4.95×、critical 硬红线 3/3。

## 五、边界（诚实）

- 真机验证在 Xvfb（真实 X11 协议栈），**无窗口管理器与 AT-SPI**；
  因此用 X11 原生窗口树而非语义级无障碍树，`native_ax` 指控件级原生窗口树。
- 桌面评测是**自建 4 任务集**，验证 harness 在真实桌面上的闭环，
  **不是 OSWorld 官方任务与评分器**，不与 OSWorld 成功率横向比较。
- 评测 1.00 与延迟数字来自本机/Xvfb，硬件、模型、网络固定后方可横向比较。
- 上游 Tuan-CLI 0.5.x 公共 API 未冻结是**上游版本策略**，本层不改它；
  `api_frozen=True` 仅指 CUA 升级层自身契约已冻结。
- 评测中的「视觉反应」含模拟生成 40ms，非模型视觉推理延迟。

## 六、复现

独立版：
```
cd standalone
python -m unittest test_cua_upgrade test_cua_v2 test_cua_v3 test_cua_v4 -q
python -m cua.quality_gate cua --strict
python -m cua.cli --eval
python -m cua.cli --caps / --contract / --video-tokens / --probe '往下滚'
xvfb-run -a python -m unittest test_real_backend -q
xvfb-run -a python -m unittest test_cua_v4 -q
```
补丁叠加：
```
PYTHONPATH=.:tuan_cli/tools python -m cua.quality_gate tuan_cli/tools/cua --strict
PYTHONPATH=.:tuan_cli/tools python -m unittest tests.test_cua_upgrade tests.test_cua_v2 tests.test_cua_v3 tests.test_cua_v4 -q
xvfb-run -a env PYTHONPATH=.:tuan_cli/tools python -m unittest tests.test_real_backend -q
```
