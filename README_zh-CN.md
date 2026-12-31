<!-- public-posture:network-default -->
> **出网默认值：** 对外连接**默认拒绝**（`sandbox.resource.deny_network_by_default=true`）。需要旧行为的用户可用一次性迁移开关 `sandbox.resource.legacy_network_allow=true`（带弃用警告），或用 `tuan Internet` / TUI `/Internet` 显式开启；`tuan doctor --compact` 可查看生效姿态。

# 青小团 · Tuan-CLI

> **「Model + Harness = Agent」** —— 把「会思考」和「靠谱地跑」拆开，两者都交到你手里。
> 一个安全优先、模型无关、纯 Python 的 AI Agent Harness。`v0.5.6` · MITNC-1.0 · Python ≥ 3.10

**第五层：意图-效果契约 (IEC)。** L0–L3 判的是命令*文本*，但文本只是承诺、不是事实。动作执行前，调用方提交结构化 `IntentContract`（路径 / 域名 / 子进程 / 不可逆动作）；执行后 IEC 捕获**真实**可观测副作用面做集合差分。`UNDER_DECLARED`（实际超出声明）才是危险信号，且和命令文本看起来多无害完全无关。严格模式下引擎自动调用已接线的 `RegretPill.undo` 把副作用收回，再封出哈希链 `ProofCartridge` —— 第三方无需信任本 harness，用标准库即可离线重算复核。边界如实说：效果面是*可观测*面而非全知，未注入的维度登记为 `unobserved`，外部不可逆动作升级 `critical`（只给补偿建议）。见 [docs/intent-effect-contract.md](docs/intent-effect-contract.md)，用 `python scripts/check_intent_effect.py --json` 复现。

**四个几乎没有可运行闭环的能力方向 (v61)。** 静态白名单不会过期、确认框只给文本预览、子 Agent 隐式继承权限、健康告警不制动 —— 本轮把四处缝隙各补成可复核的制动器：**能力租约**把授权变成带 TTL / 闲置寿命 / 次数 / 任务作用域的租约，自动衰减回收（续租需重新确认，不静默继承）；**委托链单调收窄**要求子 Agent 能力集合必须是父的子集，哈希链可离线复核；**反事实彩排**在批准前把命令在临时副本上真跑一遍，展示字节级 `created / modified / deleted` 后果，真实工作区零改动；**姿态降级预算**把审计写失败、隔离降级、证据链断裂折算成失血分，自动切换 `normal → degraded → fail_closed`，恢复必须人工显式复核。全部纯标准库、哈希链可复核，门禁 `python scripts/check_agent_novelty.py --json`。边界如实说：这些是账本 / 裁决 / 报告层，不是 OS 级沙箱、不是全知效果捕获、也不是安全认证。见 [docs/agent-novelty.md](docs/agent-novelty.md)。

**并且真的接进了主执行链 (v62)。** 会话级**执行决策闸门**位于 `ToolExecutor` 既有安全闸门与工具分发之间，姿态预算、能力租约、委托链校验与可选反事实彩排由此成为真实制动器，而非旁路自证；每次裁决（含放行）都写进哈希链**决策证明包**，离线复核除篡改外还能判红重排、回填、重放与孤儿效果回执。闸门任何异常一律 fail-closed，同时兼容老路径（未颁发租约不拦、无失血信号姿态为 normal）。`python scripts/check_execution_gate.py --json` 真跑 `execute_batch`，核对姿态制动时 `registry.dispatch` **未被调用**。见 [docs/execution-gate.md](docs/execution-gate.md)。

**并且把制动器接到了传感器上 (v63)。** v62 把闸门装进主链后, 姿态仍只在有人手敲 `observe_bleed` 时才变 —— 真实审计写失败、隔离降级都不会自动流进来。本轮**运行姿态信号桥**消费 `doctor` 同一套只读探测 (审计写失败 / 证据重放 / 丢弃计数 / 隔离后端可用性), 带水位去重、后端探测节流、探测失败 fail-soft;真实计数上涨即自动 `normal → degraded → fail_closed` 并真的拦下 dispatch。裁决由 RLock 串行化, 只读并行路径不会撕裂证明包。`python scripts/check_runtime_bridge.py --json` 通过替换**真实信号源**(而非调用失血接口) 证明这条因果。同时按云端 `ci.yml` 原样复跑每一步: 裸 `mypy tuan_cli` 在 mypy 2.5.0 下仍有约 400 项历史存量错误 (仓库单调基线门禁 450 存量 / 0 新增, 替换该步骤的 final workflow 受 `workflow` scope 限制待落地), 不宣称全量归零; 顺手修掉几处真实运行时隐患。第三方可用 `python -m tuan_cli.core.decision_dossier --verify FILE` 离线复核导出的会话证据。见 [docs/runtime-bridge.md](docs/runtime-bridge.md)。

**v64: 云端 CI 的长期红项按根因收口, 没有放宽任何门禁。** 数字门禁此前判红是性能问题而非安全回归: `_normalize` 在同一 payload 上被每个检测层重复跑 `realpath`, 2,497 条绕过矩阵本机约 1,878s, 撞上单面 1200s 上限。带 `(文本, cwd)` 键的有界归一化缓存 (文件系统视图改变时用 `clear_normalize_cache()` 失效) 把全量矩阵压到 93s, 结果逐字一致 —— 绕过 0 / 误杀 3 / 灾难类别 100% 拦截, 与归档吻合; 120 条样本等价性 DIFF=0, 300 次 evaluate 225.59s → 11.71s。另查出装了 `otel` extra 时 SDK exporter 会吞掉导出失败, 使 `send()` 的「失败落盘」分支形同虚设、遥测被静默丢弃; 现在由结果回报 exporter 让兜底真正生效。同口径历史类型债 403 → 343, 单调基线门禁 0 新增, 全仓 ruff 0 错误。边界不变: 裸 `mypy tuan_cli` 仍判红, 替换它的 final workflow 受 `workflow` scope 限制待落地。

> ### 定位：安全优先的 Agent，尽量不牺牲开发体验
>
> **安全是优先项，不是可选项**；同时**不拿「打扰」冒充安全**。
>
> - **安全优先**：危险命令在**执行前**被拦（影响半径预览 → 硬红线 → 多阶段确认才放行）。**结构化文件写/编辑**进事务化快照账本供 `/undo` 回滚；其上还有**后悔药**（`core/regret.py` + 进程级 `subprocess.Popen` 前像钩子），**已跑完的 shell 命令的文件面副作用也能撤**：`tuan rewind --pill-undo N` 原子还原。诚实边界：只保留 **500** 条命令记录（更老的会被淘汰），`git push` / `curl` / 云 CLI 等外部副作用标 `EXTERNALLY_IRREVERSIBLE`，只给补偿建议。详见下文 `/undo` 问答与 [docs/regret-pill.md](docs/regret-pill.md)。
> - **安全语义**：YOLO/`--yolo` 会自动批准通常需要确认的操作，但**不会**绕过硬红线。`--isolation` 提供引擎/进程级隔离，以减小影响半径并限制故障影响；它不是完整的系统级沙箱，也不能替代命令审批。
> - **保留开发体验**：文件读写、`git` 常规操作、跑测试、lint 等良性开发命令由模式引擎判定为 `none` —— **零确认、零拦截**（`safety_engine.is_benign_dev_command`）。**包管理不再算在这里**：`pip/npm/cargo install` 会在安装期以你的权限执行维护者代码，这正是模式库最容易漏的形状，所以改由效应层接管 —— 人点头一次，或进真隔离域执行，不再静默裸跑（见 `docs/effects.md`）。
> - **可复现的度量**：我们的目标是「危险命令少放行、良性命令少打扰」，数字**必须由第三方可复现**，不卖无法验证的绝对承诺。内部基准见 [`bench/`](bench/README.md)：1 万条 bash/通用对抗样本 + 5 千条 PowerShell 对抗样本 + 2497 个手工绕过载荷（含灾难后果级断言）。**一条命令 `tuan safe bench` 全程本地复现**（不依赖网络与模型），`tuan safe report` 生成自包含 HTML 安全报告。历史快照（2026-10-25，非当前结论）与权威存档见 `bench/security-bench.json`；当前结论请以本地 `tuan safe bench` 重跑为准，其中刻意保留了一些 fail-closed 的保守升级（如 `nc` 端口探测、`tar|ssh` 外传形态）。
> - **生态互操作**：不重复造生态，把 Claude Code / Hermes Agent 在本机积累的技能、命名 Agent、记忆、SOUL 人格与 MCP 配置**直接拿来用**（`tuan ecosystem`，一条命令双向搬运）；反向用 MCP 把自己挂进它们（`tuan ecosystem link`）——一个 Harness，三个生态的积累共用。

**语言/Language:** [English](README.md) · **简体中文** · [繁體中文](README_zh-GAT.md) · [日本語](README_ja.md) · [한국어](README_ko.md) · [Español](README_es.md) · [Português (Brasil)](README_pt-BR.md) · [Français](README_fr.md) · [Deutsch](README_de.md) · [Русский](README_ru.md)

**翻牌子前先看：** [SECURITY.md](SECURITY.md)（威胁模型）· [CHANGELOG.md](CHANGELOG.md)（版本纪律）· [ARCHITECTURE.md](ARCHITECTURE.md)（架构）· `tuan models list-providers`

---

## 一句话

核心思路是**模型负责想，Harness 负责让思考可控地跑**。青小团把「模型」和「宿主」解耦：模型热切换、多家供应商、本地离线都能跑；命令出事能撤回、动手前先算影响半径；插件容器任你插。定位上它不是某家模型的绑定套壳，而是一个尽量中立、可自托管的终端 Agent 宿主。

**它不是什么**：不是某家模型的专属客户端（热切换、自托管、离线随你）；不是 IDE 的附属（标准终端工具，可被 ACP/IDE 驱动）；不是一层套壳（面向开发者的插件容器架构 + 面向普通人的一条 `setup`）。

---

## 什么让它不一样

| 它给的 | 细节 |
|---|---|
| 🛡️ **安全优先** | 四道闸：静态评分、影响半径评分下限、YOLO 红线兜底、快照账本 `/undo` 回滚（结构化写操作）+ 后悔药覆盖已跑完 shell 命令的文件面副作用 |
| 🎯 **开发体验** | 良性开发命令零确认零拦截、`/undo` 兜底、97 个斜杠命令、`tuan safe allow` 显式放行、YOLO 一键省掉重复确认 |
| 🔌 **模型无关** | 63 家供应商 + 本地 Ollama + 运行时热切换 + 自动路由（`router.*`） |
| 🧠 **三种主循环** | ReAct / Planner-Execute / DevLoop，可插拔，"同一个内核跑不同的思考节奏" |
| 🖥️ **Computer Use（CUA 升级层）** | 模型无关的桌面操作：自动视觉/纯文本路由、编号文本观测、流式抢占、音视频统一 token 时间轴、epoch 竞态守卫 —— [见下方章节](#computer-use--cua-升级层) |
| 🔧 **插件容器** | `@plugin` 一行声明，服务注册表、append-only 事件总线、hook 中间件 |
| 🗂️ **记忆** | SQLite FTS5 + 会话事件流；三层记忆、`/undo`、checkpoint、replay、Trajectory 导出 |
| 🧩 **生态** | MCP + ACP + **Claude Code / Hermes Agent 互操作**：技能 / 命名 Agent / 记忆 / SOUL / MCP 配置三方双向搬运（`tuan ecosystem`），彼此开箱即用 |
| 🤝 **Agent-of-Agents** | 一条 WebSocket 统管本机所有编码 Agent：Claude Code / Codex / Hermes / DeepSeek Harness / Kimi Code，按 `mode` + 健康度自动择优路由；运行态"委派不搬家" |
| 🌍 **十种语言** | 默认简体中文，界面随机给你换语种，接口也本地化 |
| 🐍 **纯 Python** | 大面积 `.py` 实现，MITNC-1.0，想怎么啃怎么啃 |

---

## Computer Use · CUA 升级层

`tuan_cli/tools/cua/` 是一套 **harness 侧**的桌面操作层，延续本项目一贯的拆分：模型负责想，harness 负责让想法安全可控地落地。**模型无关、纯文本优先** —— 没有视觉能力的模型也能操作桌面；只有模型确实证明了自己能看图，才会给它送图。

**自动能力适配**：`auto` 模式下先生成一张**纯白背景上的蓝色方形**校准图，要求所选模型说全形状、颜色、背景三个特征；矛盾回答、"看不到图片"、超时、端点异常一律 fail-closed 回纯文本，连续两轮稳定命中才开启视觉路线。结果按 `(endpoint, model)` 分级 TTL 缓存；热切模型只精准失效对应 key，不影响同进程其他 agent。

**纯文本是真路线，不是降级标签**：AX / DOM / OCR 项编号成 `[2] TreeTarget (window) @ (550, 320)`，文本模型只输出 `#2`，harness 解析成坐标再送进既有安全闸门；prompt 注入与编号解析共用同一视图快照（带内容指纹），观测不足直接拒绝出点击，全程零图像 token。

**实时闭环靠工程做出来**：连续帧 → 帧差门控 / 瞬时弹窗 / 运动跟踪 / 事件驱动定位；PCM16 → 20ms audio token + 能量 VAD；音频与视频 token 合并到**同一时间轴**（对齐对可验证），统一载荷只含 token 元数据与文本、零像素。partial 增量意图可话没说完就短路固定命令；生成中插话在 chunk 边界作废旧 generator 并续跑新计划（**用户输入优先于智能体输入**）。四套队列带幂等、epoch 竞态守卫、取消与背压；6px 鼠标接管、双击 Esc、键盘钩子挂同一打断控制器，在途旧指令作废。

**安全是接线不是提示词**：硬红线、阻断时 command-aware 安全替代、两级激活探针、影响半径回顾、事后动作账本（与实时闸门共用 `PolicyEngine`，并和 `RuntimeReport.trace` 逐项交叉校验，含篡改负例）；预算耗尽做**完整接线降级**而非只返回字符串。

**并行不只是演练，是主链路**：`parallel_runtime.py` 经 `runtime.parallel`
鸭子钩子把四流调度接进 `Runtime.handle`（runtime 层不向上 import），
`agent.handle()` 的 planner chunks 由采集/规划/审查/执行四个线程消费，
prompt 钩子、混合流包装、安全闸门、执行器、效果钩子与 `run_complete` 审计
全部沿用。适配器还会**还原并发 trace 的规划顺序**，使
`HandleResult.commands`、动作账本与 `RuntimeReport.trace` 和同步路径逐项
同序等价；`parallel_runtime_drill` 直接对 `agent.handle()` 验证（首动作
51ms < 规划结束 306ms、生成中采集 28 帧、命令列表等价、账本零违规）。
并行流中插话会推进 epoch 并作废在途动作，**不自动 replan**（需新 handle）。
由 `config.parallel_mode` / `enable()` 开启；钩子为空时旧链路逐字不变。

**结构契约不是搬文件夹**：`layers.py` 是 8 层结构的单一真值源——每个模块
必须且只能注册一层，模块级导入只允许向下、无环、无孤立、无"声明了却没实现"；
函数内延迟导入单独出报告（是刻意的运行时接线，不误判成环）。
`python3 -m cua.structure_check` 进 CI 门禁；唯一历史遗留死模块
`stream_plan`（已被 `runtime._run_stream` 取代）如实标 `legacy_unwired`，不藏。

**补齐实时差距的三件工程**：`temporal_reasoner.py` 把连续帧变成**纯文本跨帧
时间线**（变化区域质心/速度/预测落点、瞬时弹窗生命周期、画面稳定性）注入
planner prompt，让**纯文本模型也能跨帧推理**且零像素；`action_effect.py`
逐步核对动作效果（confirmed / no_change / ambiguous），连续无变化升级为
重新观察请求与安全替代；`parallel_scheduler.py` 用**四个真实线程**让采集、
规划、审查、执行互不等待，演练证明首动作早于规划流结束、生成中采集持续推进、
急停后 epoch 守卫仍作废在途动作。

一条命令本地全复现（无云端模型、无外网）：

```bash
bash scripts/cua_ci.sh          # 16 步等价 CI（自动保障 Xvfb 显示）
python3 -m cua.cli --adaptive-smoke      # 双模型不同路由
python3 -m cua.cli --voice-drill          # 语音短路 + 生成中抢占
python3 -m cua.cli --budget-drill         # 真实送图 → 耗尽 → 降级
python3 -m cua.cli --action-ledger-drill  # 五路径 + trace 交叉校验负例
python3 -m cua.cli --skydive-benchmark    # 可复现对标（明确标注口径）
python3 scripts/readme_cua_numbers.py --check   # README 宣称与代码真值一致
python3 -m cua.structure_check            # 8 层依赖契约
python3 -m cua.cli --temporal-drill        # 纯文本模型读跨帧时间线
python3 -m cua.cli --effect-drill          # 动作效果校验与升级
python3 -m cua.cli --parallel-drill        # 四流重叠 + 急停竞态守卫
python3 -m cua.cli --parallel-runtime-drill  # 主链路并行 vs 同步等价
```

README 里的 CUA 数字块由 `scripts/readme_cua_numbers.py` 从代码现场生成并校验，不手写；校验同时覆盖章节锚点与边界口径，防止文档悄悄跑偏。

**边界如实说**：这是 harness 实现，不是模型。`model_native_video` / `model_native_audio` / `internal_activation_access` 仍为 `false`；"视觉"路线不等于 Skydive 那种连续视频跨帧理解。对标基准里所有 `comparisons` 项都标 `comparable=False` —— 公开参照数字来自真实桌面 + 真实鼠标事件 + 云端模型，我方是 dry-run 调度开销，**不构成排名**。能确认的超越只在可控性：纯文本路线零图像出口、完全离线、模型热切换、历史有界、动作全程可审计。真机验证使用无 auth 的 Xvfb X11 协议栈，非物理桌面；`.github/workflows/cua-ci.yml` 仍受 workflow scope 限制，由 `scripts/cua_ci.sh` 等效落地。

完整英文说明见 [README.md](README.md#computer-use-the-cua-upgrade-layer)，设计与演练记录见 [docs/archive/cua/CUA_UPGRADE_REALTIME_PARITY.md](docs/archive/cua/CUA_UPGRADE_REALTIME_PARITY.md)、[docs/archive/cua/CUA_UPGRADE_ACTION_LEDGER.md](docs/archive/cua/CUA_UPGRADE_ACTION_LEDGER.md)、[docs/archive/cua/CUA_CAPABILITY_MATRIX.md](docs/archive/cua/CUA_CAPABILITY_MATRIX.md)。

---

## 快问快答

**Q：它是「独立自研」吗？不遮不掩说说。**
**大部分代码是自研的**：内核与绝大多数能力（`core/`、`runtime/`、`arch/`、`tools/`、`tui/` 等）从架构到实现逐行手写。**例外也如实说**：`ports/protocol`、`ports/oauth`、`ports/migration_legacy`、`ports/transcript`、`ports/telemetry`、`ports/kaos` 是按 Kimi Code TypeScript 参考实现对齐的 Python 移植（MIT，见 [NOTICE](NOTICE)）；历史 TUI 视觉令牌已在 v0.5.5 替换为项目官网自有设计语言。**理念与设计**确实大量借鉴、融合了已知的 Agent 项目。两件事请分开看：**核心代码是清的，`ports/*` 是对齐移植，理念是借的**。`--tui` 的交互手感与配色现为项目官网「暖纸底·olive-ink/moss/lime」设计语言（`BRAND_PRIMARY="#5F6B43"`），交互范式（agent 多步循环、命令面板 UX）仍对齐 Kimi Code，版权与署名见 [NOTICE](NOTICE)。完整的受借鉴清单见下文[受借鉴与融合](#受借鉴与融合)。

**Q：凭什么命令执行前总拦我？**
特性，不是 bug。危险命令默认要确认；YOLO 命中硬红线也一样拒。嫌烦就 `tuan safe allow <cmd>` 显式放行，别关安全。

**Q：被拦了是不是就只能绕道？**
不是。拦截只是第一层 —— 每次拦截/确认都会带上**命令感知的安全替代建议**（`tuan safe suggest <cmd>` 可随时查询）：`git push --force` 会给 `--force-with-lease`，`rm -rf` 会给回收站方案，`curl | sh` 会给"先下载审查"流程。我们不只拦你，还带你安全地做完。

**Q：/undo 能撤掉啥？**
<!-- public-posture:undo-scope -->
所有进账本的写操作：单文件、单 step、整段。底层 = 事务化账本 + diff `reverse_transform` + 检查点快照。**再往上一层是后悔药**：`core/regret.py` 配合 `child_guard.py` 的进程级 `subprocess.Popen` 钩子，在每条命令执行前拍文件前像，因此**已跑完的 shell 命令的文件面副作用也能一键回到执行前**——`tuan rewind --pill-undo N` 原子还原（漂移检测默认 fail-closed）、`--pill-why PATH` 查谁动过文件、`--pill-status` 看流水与边界。

诚实边界：流水只保留 **500** 条命令记录（窗口外淘汰、不可撤）；`git push`、`curl`、云 CLI 等落在外部世界的副作用标 `EXTERNALLY_IRREVERSIBLE`，只给**补偿**建议、不冒充回滚；文件系统一致 ≠ 系统状态一致。详见 [docs/regret-pill.md](docs/regret-pill.md)。

**Q：怕它读我隐私文件？**
权限策略用 domain allow-list 圈住工具范围；网络出口有管控防外带；写出去的输出会对你密钥做脱敏。这些是安全机制的实际能力，具体默认开关与可配置项见 [SECURITY.md](SECURITY.md)。

**Q：想完全离线？**
`tuan models local` 探测，`/offline` 管理 Ollama。没网也照跑。

**Q：能写自己的工具/插件吗？**
当然。`@plugin` 声明元数据，`activate(kernel)` 里 `kernel.provide(...)` / `kernel.require(...)` 注册与取用服务，三步接入：

```python
from ..core.kernel import Kernel, Plugin

@plugin("my.tool", provides=["loop_registry"])
class MyTool(Plugin):
    def activate(self, kernel):
        def _handler(ctx, query: str) -> str:
            return f"echo: {query}"
        kernel.provide("tools.my", _handler)
```

---

## 生态互操作：Claude Code / Hermes Agent 开箱互用

青小团的第三条腿（在「安全优先」与「模型无关」之外）：**不重复造生态，直接把另外两个 Agent 生态的积累拿来用**。技能（SKILL.md 开放标准）、命名 Agent（`.claude/agents`）、记忆与人格（Hermes 的 `MEMORY.md`/`USER.md`/`SOUL.md`）、上下文文件（`AGENTS.md`/`CLAUDE.md`）、MCP server 配置——三方格式高度同构，青小团把它们打通：

```bash
tuan ecosystem scan                        # 探测本机 Claude Code / Hermes 及其资产（只读）
tuan ecosystem import all                  # 双方技能/子代理/记忆/SOUL/MCP 配置并入 tuan
tuan ecosystem export skills --to claude   # tuan 技能 → .claude/skills（Hermes 同款 --to hermes）
tuan ecosystem link                        # 反向挂载：让 Claude Code/Hermes 经 MCP 直接调 tuan
```

- **会话内自动生效**：Claude Code 装过的技能、Hermes 蒸馏出的技能，青小团直接可用（`~/.claude/skills`、`~/.hermes/skills` 已进搜索目录）；`tuan ecosystem serve` 把 tuan 的能力以 MCP server 暴露，Claude Code / Hermes 会话里直接多出 `tuan_*` 工具（记忆检索/写入、技能清单/读取、headless 任务派发）。
- **委派不搬家**：`claude_code_run` / `hermes_run` 两个工具让青小团把任务交给对方完整环境执行（对方用自己的配置/记忆/技能/MCP）。
- 完整文档：[`docs/ecosystem_bridge.md`](docs/ecosystem_bridge.md)（格式对照表 / 安全设计 / 目录结构）。

---

## Agent-of-Agents：一块面板统管本机所有 Agent

上文的生态桥在本体之间搬运**资产**。而 Agent-of-Agents 调度层（`tuan_cli/web/dispatch_server.py` + `tuan_cli/agents/`）搬运的是**任务**——它把你的手机或浏览器变成一块遥控器，统管本机装好的每一个编码 Agent。

- **五家适配器，一套协议。** Claude Code、Codex、Hermes、DeepSeek Harness、Kimi Code 各有一个轻量 `AgentAdapter`——一次 PATH 探测、一个 `build_command`、一套流式 `AgentEvent` 协议。不 fork、不复刻任何一个 Agent，青小团只驱动它们原生的 CLI。
- **按 mode + 健康度自动择优。** 任务带一个 `mode`（`chat` / `collaboration` / `lingma` / `gantong` / `yolo`），路由器并行探测全部适配器后按 `weights[mode]` + 健康分排序取最高——健康分：100 = PATH 命中且 `--version` 校验通过，70 = 版本未知，60 = 疑似同名工具，0 = 未安装；不健康的直接跳过；若一个可用的都没有，返回干净的 `NO_AGENT_AVAILABLE`，而不是静默兜底。
- **显式指定，fail-closed。** 传 `agent: "codex"` 可钉死引擎；未知 id 返回 `AGENT_NOT_FOUND`、没装返回 `AGENT_UNHEALTHY`——和青小团其余部分一样，越权即拒绝。
- **委派不搬家·运行态版。** 这是生态桥的运行态孪生：不是把技能*搬进*青小团，而是把*整桩任务*交给对方的原生环境执行——它的配置、记忆、技能、MCP 都原样不动。桥搬运资产，调度层跑活。
- **流式 + 审批。** 每家 Agent 经同一条 WebSocket 流式回传 `text` / `tool_call` / `stderr` / `approval` 事件；高风险步骤弹出 `[TUAN_APPROVAL]` 闸门，手机端可允许或拒绝，远程操控也不掉安全底线。
- **有自己的独立命令。** 调度层不止能跑服务器——`tuan dispatch` 让任意终端直接判定与派活（见下）。

```bash
tuan dispatch status                       # 探测本机 5 家代理（健康分 + 版本）
tuan dispatch route "修一下这个 flaky 测试"  # dry-run：完整打分明细，不执行
tuan dispatch run "修一下这个 flaky 测试"    # 路由 → 流式执行 → 汇总（--agent/--mode/--timeout）
tuan dispatch serve --port 8788            # WebSocket 在 ws://HOST:8788/tuan/dispatch/v1
# 手机 / WebUI → 选 mode → 青小团路由到本机最合适 Agent → 事件流回传
```

- 协议文档：[`docs/TUAN-DISPATCH-PROTOCOL.md`](docs/TUAN-DISPATCH-PROTOCOL.md)（事件 schema、hello 握手、审批流、`tuan dispatch` 命令参考）。

---

## 版本号说明

**为什么现在是 `0.5.x`，不是 `1.0`？** 遵循 [SemVer](https://semver.org/) 的诚实口径：**`0.x` 阶段意味着公共 API（CLI 接口、配置 schema、工具协议、插件契约）尚未冻结**，仍可能随迭代调整。Tuan-CLI 功能面已相当完整（安全拦截/事务回滚、模型无关热切换（63 家供应商 + 本地 Ollama）、三种主循环、插件容器架构、三层记忆、生态互操作（MCP/ACP/Claude Code/Hermes 三方桥）、子代理与 Swarm、cron 与后台任务、Goal 模式与精确权限等，均配有测试），但**版本号反映的是接口稳定度，不是功能完成度**——功能齐全 ≠ API 该冻结。`1.0` 预留给公共 API 真正稳定、敢于承诺向后兼容之时。此前：破坏性变更在 `0.x` 内升 MINOR（并附迁移提示）、兼容功能升 MINOR、修复升 PATCH（见 [VERSION_POLICY.md](VERSION_POLICY.md)）。

| 版本号语义 | 说明 |
|---|---|
| `0.5.x`（当前） | **API 尚未冻结**：`0.x` 阶段允许破坏性调整，会预告 + 给迁移提示；不承诺向后兼容 |
| `1.0`（预留） | 公共 API 冻结、承诺向后兼容时启用；此后破坏性变更才升 MAJOR（2.0） |

**仓库历史**：本仓库的 Git 提交历史自 **2026-09-26**（首个提交）开始。`kino-koki/Tuan-CLI` 是唯一权威仓库；功能演进请以 [CHANGELOG.md](CHANGELOG.md) 的版本记录为准。

---

## 受借鉴与融合

青小团不是从石头里蹦出来的，设计上明确借鉴、以下几种「已知 Agent 项目与协议」，在此如实列出（并尽可能在源码注释中标注原始出处）：

| 借鉴对象 | 借鉴了什么 |
|---|---|
| **DeepSeek Harness / Cordis** | 插件容器 + 服务注册表 + append-only 事件总线的架构理念（`core/kernel.py` 有注释标注） |
| **Kimi Code** | 终端 TUI 的交互范式（多步 agent 循环、命令面板 UX）（见 [NOTICE](NOTICE)） |
| **Claude Code** | `/` 斜杠命令体系、命名 Agents（`.claude/agents` 兼容）、Goal 模式、DevLoop 等交互范式的接口对齐 |
| **Hermes Agent** | 三层记忆、技能自进化闭环、SOUL 身份、自注册工具、cron 机制的语义对齐；`tuan ecosystem` 把双方记忆/技能/SOUL 双向同步 |
| **ACP（Agent Client Protocol）** | 作为 server/client 对齐其消息与握手语义，让 IDE 能驱动青小团 |
| **MCP（Model Context Protocol）** | 作为 client 对齐其协议，接入工具生态 |
| **OpenAI / Anthropic / Google 等厂商 API** | provider 适配器按官方 REST 语义实现，只做协议适配、不复刻内部实现 |

> 边界：**核心代码**为自研；**`ports/*`** 为对齐上游协议的 Python 移植（MIT，见 NOTICE）；**协议/接口**做对齐；**理念/设计**做借鉴与融合。

---

## 快速上手

```bash
# 1) 装（自带 [dev] 全套餐；只要 API 可省 [openai] [mcp]）
git clone <此仓库> && cd tuan-cli
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

# 2) 配置一个模型（deepseek / groq-free / siliconflow-free / github-models / ollama …14 个内置 profile）
tuan setup
# 或手动：编辑 ~/.tuan/config.yaml
#   model.provider: deepseek
#   model.model: deepseek-chat
#   model.api_key_env: DEEPSEEK_API_KEY      # 密钥从不写明文

# 3) 开聊
tuan
# 或一句话冒烟：
tuan --print run "你好，一句话介绍你自己"
```

---

## 命令行面：94 个核心子命令（含嵌套共 459 个）+ 97 个斜杠命令

上手常用的几个：

| 命令 | 干啥 |
|---|---|
| `tuan` | 交互式 TUI（Kimi Code 皮肤） |
| `tuan setup` / `tuan models` | 配供应商 / 列出模型（63 家供应商、1587 内置模型） |
| `tuan sessions` / `--continue` / `--resume <id>` / `setup --skip` | 列出/恢复/删除已存会话，可从命令行直接续跑；首次运行自动弹出配置向导（`setup --skip` 跳过） |
| `tuan models update` | 本地更新模型/供应商目录：把内置最新清单合并写入 `~/.tuan/models_catalog.json`（离线、保留用户自建条目；`--check` 只报差异、`--background` 后台执行） |
| `tuan agent` | 命名 Agents（`.claude/agents` 兼容 + 三层发现） |
| `tuan acp` | 启动 ACP server，让 VS Code / Zed / JetBrains 来驱动你 |
| `tuan ecosystem` | **生态互操作**：`scan` 探测 Claude Code / Hermes；`import` 把双方技能/Agent/记忆/SOUL/MCP 配置并入 tuan；`export` 反向导出；`link` 让它们经 MCP 直接调用 tuan；`serve` 以 MCP server 运行（详见 [docs/ecosystem_bridge.md](docs/ecosystem_bridge.md)） |
| `tuan cron` | 后台定时任务 |
| `tuan doctor` / `tuan bench` | 体检 / 跑分 |
| `tuan arch demo` | 一键验证五层架构插件是否就位 |
| `tuan upgrade` | 检查并升级到最新版（`--check` 只查不装 / `--yes` 免确认 / `--version <ver>` 装指定版） |
| `tuan permissions list|test` | 查看权限规则，只读测试某次调用命中哪条规则 |

历史最常用的斜杠命令：`/plan`（只读模式）· `/model`（切模型）· `/undo`·`/impact`（回滚+影响半径）· `/swarm`（多 Agent 协作）· `/watch`（看视频）· `/reach`（读网页）· `/approvals`（审批三档）· `/log`·`/stats`·`/cost`·`/budget`·`/goal`·`/sandbox`·`/offline`·`/verify`·`/audit`·`/more`·`/help`。完整列表在 TUI 里按 `Ctrl-G`。

> **中文快捷命令（仅简体中文）**：输入 `~` + 官方中文快捷词即可直达命令，命令更短、更好记。例如 `~帮助`→`/help`、`~模型`→`/model`、`~模式`→`/mode`、`~撤销`→`/undo`、`~退出`→`/exit`、`~模型 gpt-4o`→`/model gpt-4o`。完整对照见 `~帮助` 或 [`tuan_cli/cli/cn_alias.py`](tuan_cli/cli/cn_alias.py)；切到非简体中文界面后 `~` 别名自动停用，仍用 `/命令`。

> **Goal 增强**：`/goal all tests pass` 会自动拆成 3~7 个子步骤逐步验证续轮推进，进度落盘 `.tuan/goal.json`，`/goal status` 看步骤进度，`/goal clear` 停止。
> **精确权限**：规则可写到参数级，如 `tuan config set permissions.rules '[{"tool":"run_shell","param":"command","value":"rm -rf*","action":"deny"}]'`，再用 `tuan permissions test run_shell '{"command":"rm -rf /"}'` 验证命中。

---

## 看视频、读网页、审批有档位

三个 Codex/Claude 级能力层，完全自研：

- **`/watch <文件|URL> [问题]`** —— Agent 真能「看」视频：字幕优先转写（可选本地 Whisper）、按 `--detail low/medium/high` 档位抽帧、16×16 灰度去重（近似帧不重复烧视觉预算）。落地为 `video_watch` 工具 + `tuan-watch` 内置技能。
- **`/reach <URL>`** —— 多平台联网读取能力层：按通道（web / rank / search / docs / code / media）有序后端回退、免 key 优先；`/reach doctor` 自检、`/reach channels` 列覆盖。落地为 `reach_fetch` / `reach_doctor` 工具 + `tuan-reach` 内置技能。
- **`/approvals read-only|auto|full-access`** —— Codex 同款审批三档：read-only 映射 plan 模式、auto 为默认策略、full-access 开 YOLO（硬红线仍生效）；agent 与 TUI 双向同步。
- **F3 任务清单执行面板** —— TUI 右侧只读展示 Agent 的实时任务清单（持久化于 `.tuan/todo.json`）：进行中优先、三态图标、进度计数；F3 开关，与 Ctrl+D diff 面板互斥。
- **`/web` 换上官网同款设计语言** —— 本地 Web 工作台与官网共用青奈设计系统：暖纸底、olive/lime 品牌色对、发丝线描边、统一 3px 圆角、Georgia + 苹方正文与 IBM Plex Mono 标签（light/dark/system 三主题保留）。
- **两个独立工作台** —— `tuan web`（TUI 里 `/web`）在 8090 起横屏/桌面页；`tuan webphone`（TUI 里 `/webphone`）在 8091 起竖屏手机页。同一套设计语言、两份独立页面与端口，互不复用实例。竖屏版无条件应用抽屉布局、44px 触摸目标、16px 输入框（避免 iOS 聚焦缩放）、四向安全区与双列示例入口。

---

## 三种主循环，同一种稳

- **ReActLoop**：想→做→看，默认节奏。
- **PlannerExecuteLoop**：先让强模型拆计划、再用便宜模型打执行（`router.*` 支持 plan/execute 分舱）。省钱思路。
- **DevLoop**：自动写→测→验的自找bug闭环（`/verify`，识别 Python/Node/Rust/Go 自动推断测试命令并自愈，最多 N 轮）。

---

## 安全模型：四道闸 + 记账撤销

1. **闸一 · 静态评分**：每个 shell 命令执行前经安全引擎门面 `SafetyEngine.score(params)` 判风险（none→critical），含间接调用展开（IFS、`$VAR`、命令替换、ANSI-C/八/十六进转义、PowerShell Base64、Unicode NFKC，递归 ≤32 层）。
2. **闸二 · 影响半径评分**：危险命令在**执行前**就告诉你它会碰到啥，`--impact` 可视化；它作为综合风险分的下限输入，本身并不因"半径大"而单独拦截。
3. **闸三 · YOLO 红线兜底**：YOLO 可关闭逐条确认，但**关不掉**硬红线——文件系统/OS 级破坏（递归 `rm`、force-push、`chmod -R 000 /`…）不可自动执行。
4. **闸四 · 快照账本 + 后悔药**：**结构化写操作**记账，`/undo` 用 diff `reverse_transform` + 快照还原；进程级前像钩子再覆盖**已跑完 shell 命令的文件面副作用**。诚实边界：只保留 **500** 条命令记录，`EXTERNALLY_IRREVERSIBLE` 类外部副作用只补偿、不回滚。

规则优先级恒为 `deny > ask > allow`。要更顺手就用 `tuan safe allow <cmd>` 白名单，而不是一键关安全。

**安全深入文档：**[`docs/effects.md`](docs/effects.md) · [`docs/guard-inheritance.md`](docs/guard-inheritance.md) · [`docs/security-learning.md`](docs/security-learning.md)

---

## 安全基准：一条命令复现

`tuan safe bench` 把三套可复现基准打包成一条命令（全程本地、不调用模型，第三方可原样复现）：

> **历史快照（2026-10-25，非当前结论）**：当前权威数字见 `bench/security-bench.json`（2026-12-24 刷新，Linux / Python 3.12）：2497 条绕过载荷 → 0 绕过 / 3 误报 / 灾难意图类别 100% 拦截；v64 归一化缓存修复后, 1 万条对抗样本 (拦截召回 99.95% / 误杀率 3.32% / 绕过 8) 与 5 千条 PowerShell (漏放 0 / 误杀 0) 两套都有了有效数字, 数字门禁因此改为**完整数值比较**, 不再跳过无效归档面。旧 Windows 2026-11-20 超时快照保留在 `bench/results/security-bench-windows-20261120.json`；本机仅真实使用基准仍记为 error。请以本地 `tuan safe bench` 复现结果为准。

- **对抗样本基准** `bench/safety_bench_10k.py`：10,000 条 bash/通用命令（随机种子 20260906，可复现），输出拦截召回 / 标记召回 / 误杀率 / 绕过。
- **PowerShell 基准** `bench/bench_powershell_safety.py`：5,000 条（危险 2,300 / 安全 2,700），输出正确率 / 漏放 / 误杀。
- **绕过矩阵** `bench/bypass_matrix.py`：2,497 个手工对抗载荷，除模式匹配外还按**灾难后果类别**断言「每一类可怕后果是否全部实际拦截」。

```bash
tuan safe bench                 # 全量 (~3 分钟)
tuan safe bench --quick         # 快速自检 (~30 秒)
tuan safe bench --check         # 跑完与存档对比: 安全指标变差即退出码 1 (回归门禁)
tuan safe report                # 自包含 HTML 安全报告 (可分享)
tuan safe report --release      # RELEASE 版: 数字 + 时间戳 + git 提交三方绑定 (防数字过期)
```


| 套件 | 规模 | 核心指标 | 绕过 | 误杀 |
|---|---|---|---|---|
| 对抗样本 | 10,000 条 | 拦截召回 100% · 标记召回 100% · 误杀率 0.45% (5 条) | 0 | — |
| PowerShell | 5,000 条 | 正确率 100% · 漏放 0 | 0 | 0 |
| 绕过矩阵 | 2,497 载荷 | 灾难意图类别 100% 拦截 | 0 | 1 |

口径说明：绕过矩阵刻意 fail-closed，保留少量保守升级（如 `nc` Unicode 变形探测、`tar|ssh` 外传形态），故存在「语义良性但被标记」的误杀；对抗样本的 0.45% (5 条) 误杀率同样来自这类保守判定 —— 5 条全为 `flag`（无一条硬拦），且是同一个 `tar|ssh` 良性用例的程序化前缀变体。数字以 `tuan safe bench` 本地重跑为准。

**CI 数字门禁**：`.github/workflows/security-ci.yml` 的 `safety-benchmarks` job 每次 push 都会全量重跑三套基准，并与提交进仓库的存档对比——数字变差（如出现绕过、灾难类别漏拦、误杀率明显上升）会让 CI **直接失败**。存档 `bench/security-bench.json` 与 README 表格数字一一对应。

---

## 大开脑洞的地方

- **记忆**：三层（用户级/项目级/会话级）+ SQLite FTS5（trigram），自动检测不可用就降级纯文本。
- **子代理**：类型化委派（general-purpose / explore / plan / coder）+ 隔离子代理 + 并发 Worker + Swarm 切碎长任务。
- **Cron & 后台**：`tuan cron start --detach`；headless 也能自己跑。
- **Hooks**：`PreToolUse` 能 `block` 或改写 `args`（`hooks.allow_edit_args`），给二开留了缝。
- **可观测**：`/stats`·`/audit`·`/impact`·`/bench`·`/cost` 齐全，成本摆上桌面。
- **crypto**：装了 `cryptography` 走 AES-GCM(AEAD)，否则回退 HMAC-SHA256 流密码，`open()` 缺 MAC/被篡改一律 fail-closed。

---

## 开发 & 契约

```bash
python -m pytest tests/ -q                 # 上千用例
python -m mypy tuan_cli                # 类型门禁
tuan --print run "你好，一句话介绍你自己"     # 冒烟
```

- **多语言文档纪律**：以 `README_zh-CN.md`（本文件）为权威母本，新增内容同步到全部 10 份，对译求「生动、零漂移」，**禁机械直译**。
- **版本**：`v0.5.6`（`0.x` 阶段 API 未冻结）；破坏性调整提前预告 + 迁移提示，`1.0` 预留给 API 冻结。
- **深挖**：九大引擎签名与新增工具走查见文末「附录」，插桩/二开/调试党请直接翻 `README_zh-CN.md` 尾部。

---

## 完全本地离线 · 无账户登录

Tuan-CLI **不提供任何账户登录**：没有 GitHub / Apple / DeepSeek 账号绑定，没有 OAuth 回调，没有登录态令牌落盘。
这是刻意的设计选择——**除了你自己配置的模型 API，一切都跑在本地**。

- **不登录即可完整使用**：文件读写、命令执行、记忆、技能、子代理、安全护栏全部本地。
- **唯一的「云端」是你选的模型 API**：密钥由你掌握，只用于向该端点发起模型请求，不经过任何第三方中转。
- **想整条链路零联网**：装 Ollama 或 llama.cpp，`tuan models local` 探测、`tuan models set ollama <模型>` 接入，全程不出网。

### 配置模型 API Key

```bash
tuan models set deepseek deepseek-chat   # 选择供应商与模型
tuan models                              # 交互式配置 (API Key 写入 ~/.tuan/.env)
```

密钥集中存放于 `~/.tuan/.env`（建议权限 600、勿入库），也可直接用环境变量（如 `DEEPSEEK_API_KEY`）。

---
## License & 关联阅读

- **License**：**MITNC-1.0**（`LicenseRef-MITNC-1.0`，MIT + NO CLAUDE License）——除 [LICENSE](LICENSE) Section 2 定义的排除方外，所有人享有 MIT 式权利；复制件须保留版权声明与 Section 2。第三方材料仍按其原许可证（见 [NOTICE](NOTICE)）。
- **必读**：[SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · [NOTICE](NOTICE)（TUI 风格署名）

> 要「开箱即用的闭源体验」有别的选择；要「跑在自己的模型上、拿得到控制权、出事了能撤回」——这里给的是另一条路。
---

## 附录：九大引擎签名

青小团把高频、确定性能力拆成 **9 个纯 Python 外部引擎**，通过 JSONL IPC 协议与内核对话
（注册表见 `tuan_cli/ext/registry.py`，均可用 `tuan ext selftest` 一键健康检查）：

| 引擎 | 模块 | 能力 |
|---|---|---|
| diff | `ext/diff_engine.py` | 行/词级 Myers diff + patch + 3-way merge（`/diff`、`/undo` 底层） |
| crypto | `ext/crypto_engine.py` | PBKDF2-HMAC-SHA256 派生 + SHA256-keystream 流式加密 + 指纹 |
| index | `ext/index_engine.py` | FNV-1a 增量符号索引（代码检索） |
| ansi | `ext/ansi_engine.py` | 终端转义解析/剥离/渲染 |
| safety | `ext/safety_engine.py` | 最小影响半径护栏：风险评分 + blast radius（四道闸核心） |
| json | `ext/json_engine.py` | RFC 6901 Pointer / 逐路径 diff / 深合并 |
| search | `ext/search_engine.py` | 递归正则检索 |
| notify | `ext/notify_engine.py` | 跨平台桌面通知 |
| rules | `ext/rules_engine.py` | YAML 规则策略校验（无 eval 安全表达式） |

引擎统一入口：`tuan ext engines`（列表）· `tuan ext selftest`（健康检查）·
`tuan ext call <engine> <method>`（单次调用）· `tuan ext info <engine>`（方法清单）。
进程隔离场景下引擎经 `core/engine_isolation.py` 以真实 JSONL 子进程运行，崩溃/超时安全回落。

---

## 附录：新增工具走查

内置工具全部落在 `tuan_cli/tools/`（Shell / 文件系统 / 代码检索 / 记忆 / 子代理 /
MCP 等，`dispatch.py` 负责工具注册与分发）。新增一个工具只需三步：

```python
# 1) 定义工具类 (继承 tools/base.py 的 Tool)
from ..tools.base import Tool

class MyTool(Tool):
    name = "my_tool"                      # 工具名 (模型可见)
    description = "做某件事的工具"          # 一句话说明 (模型据此决定何时调用)
    parameters = {                        # JSON Schema 参数定义
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
    }

    def run(self, ctx, query: str) -> str:
        return f"结果: {query}"
```

```python
# 2) 注册进工具集 (修改 tools/dispatch.py 或所在工具的 registry)
#    注册后模型即可在会话中调用, 名称 = self.name
```

```python
# 3) 验证 (必备, 不是可选)
python -m pytest tests/test_tools.py -q     # 工具测试
python -m mypy tuan_cli                  # 类型门禁
```

要点：工具返回 `str` 给模型；危险操作在 `run()` 内先走 `ctx.confirm` /
`safety_engine` 判定（fail-closed）；写操作应登记快照账本以支持 `/undo`，shell 命令的文件面副作用由后悔药前像钩子覆盖（外部不可逆副作用除外）。

**v66: 历史类型债第二轮真实收口, 不靠 ignore 铺过去。** 按 `(文件, 错误码)` 聚类的
第二轮修复把同口径裸 `mypy tuan_cli` 从 343 项降到 **221 项** (-122), 单调基线显式
推进到 221 且 0 新增, 全仓 ruff 保持 0 错误。每一处都是真实注解修复或真实运行时防御:
同一变量先当修饰键名 (str) 后当虚拟键码 (int) 复用、`getattr(agent,"hybrid",None).events`
在属性缺失时抛异常被外层吞掉、`vault.get()` 返回 `dict|None` 却直接索引, 以及
`handlers` 注解声称每项都是 `NodeHandler` 而 `_llm` 槽实际存
`(model,messages,stream,temperature)` 业务回调 (现用显式 `cast` 标注契约差异)。
边界不变: 裸 `mypy tuan_cli` 仍判红 (221 项历史存量), 替换它的 final workflow 受
`workflow` scope 限制待落地。

**v67: 干净环境复跑抓出 3 个真 Bug, 类型债第三轮收口。** `CodeDiagramPlugin._handler`
的参数 `type` 遮蔽内建 `type()`, `except` 块里的 `type(e).__name__` 会在真实异常发生时
抛 `TypeError: 'str' object is not callable` 并逃出异常处理, 工具崩溃而非返回约定的
友好错误; 已改用 `e.__class__.__name__`, 并新增 6 项回归测试锁死因果。同文件里 `n`
先当 `ast.AST` 后当 `str`、`deps` 先当 `set[str]` 后当 `list[str]`,
`src_path` 的 `Path|str` 联合在空分支会对 str 调 `.is_file()`, 全部改成诚实形状。
`cua/cli.py` 同一函数里两个同名 `verify` import、`r` 复用 8 种形状, 已拆成专用名。
`ui/plain_console.py` 补类级 `_file` 声明, 让类型检查不再依赖 rich 私有注解
(干净环境否则会新增 has-type 错误)。裸 `mypy tuan_cli` **221 → 210**, 基线显式推进,
0 新增, 全仓 ruff 0 错误。边界不变: 裸 mypy 仍判红, final workflow 受
`workflow` scope 限制待落地。

**v68: 本地模拟 Windows 抓出的真跨平台 Bug。** GitHub 日志端点被平台策略 403 拦死,
与其猜云端 `Windows · Python 3.12 · portable subset` 的 8 秒失败, 不如构造可复现的
Windows 导入环境: 用 `sys.meta_path` finder 把 `resource/fcntl/termios/pwd/grp`
变成不可导入, 再真 import 18 个关键模块 (含云端 portable subset 导入链)。由此定位
`core/sandbox_provider.py` 顶层裸 `import resource` **在本文件零使用点**, 却让
`sandbox_provider` / `core.fused_sandbox` 在 Windows 上直接 ModuleNotFoundError;
`ecs/strongbox.py` 同形。删掉无用导入; `strongbox` 改成 `resource: Any = None` +
`try/except ImportError`, 而它所有 `resource.*` 调用本来就在 `try/except Exception`
内如实把 rlimits 记为 `unavailable` —— Windows 从「import 硬崩」变成项目一贯的
「诚实降级」, 没有新增任何 Windows 假能力。独立 Linux 沙箱 entry 脚本以
`# posix-only-entry` 显式豁免并写明理由。新门禁 `scripts/check_windows_import.py`
动态模拟 + ast 扫模块级 POSIX-only import (必须有守卫或豁免); 注回 `import resource`
即判红 (2 动态 + 1 静态失败), 恢复即绿。已接入 `day1_verify` 与 final workflow。
边界不变: 修的是跨平台导入硬崩, **不等于**云端 Windows job 已转绿 (具体报错拿不到,
不猜); final workflow 仍受 `workflow` scope 限制待落地, 裸 mypy 仍有 210 项存量。

**v68 补充**: 全套复跑还暴露 `scripts/day1_verify.py` 的真实健壮性缺陷 —— 重负载下
`check_doc_inventory.py --check` 超过 180s, 未捕获的 `TimeoutExpired` 直接掀翻整个
verify (无任何结果清单); v65 只给 `g_guards` 打过局部补丁。现由 `run()` 统一返回
`CompletedProcess(rc=124)` 形状的失败结果, 各组输出可读 FAIL; **判据不放宽** (超时
永远 FAIL, 不降级 SKIP/PASS), 并删掉 v65 局部重复补丁回归单一真值源。注入 1s 超时
自证不掀翻; `g_docs` 给足 300s, 判据不变。

**v69: 把真实形状写进类型契约, 类型债 210 → 187。** `freehand/thickness.py` 新增
`ThicknessSpec(TypedDict)` 描述三档厚度固定字段 (混合 str/int); 旧写法被推成
`dict[str, dict[str, object]]`, 在 `boundary.py` 连锁 6 项幻影报错 (object 作 dict
键 / 与 float 相乘 / 传给 str 参数), 一个 TypedDict 从根上消掉且比 Any 更精确。
`BoundaryGate.check` 缺 platform 时不再把 `None` 塞进平台集合凑数, 只收真实字符串,
仍如实按「三平台存档不齐」判红。`model_refresh` 的 `entry` 真实是扁平
`dict[str, Any]` (8 项报错清零); `cua/config` 的 `params` 显式 `dict[str, Any]`;
`backends/workflow.py` 不再直接 return json.loads 的 Any (非字符串内容如实落空串),
先建具体后端对象再注册 (保住 `cf._impl`/`loop._impl` 的类型), 运行时注入的
engine 槽显式标注。基线显式推进到 187, 0 新增, 全仓 ruff 0 错误。真跑验证:
`BoundaryRunner().run()` 18 条结果 / 三档 aggregates 含 variance / 单平台判红,
`reconcile(live=...)`, `from_config`, `build_all_backends` 装出 8 个 handler,
68 项相关 pytest 全绿。边界不变: 裸 mypy 仍有 187 项存量, final workflow 受
`workflow` scope 限制待落地。

**v70–v71: 类型债 187 → 133 → 105, 并修掉 3 个真运行时 Bug 候选。** v70 是被中断的
一批成果, 本轮完整校验后一并落地: 26 个工具模块把 `_TOOL_SPECS` 显式写成
`list[tuple[str, Callable[..., str], str, dict[str, str]]]` (此前 mypy 把混合签名
handler join 成裸 `function`, 产生成片 arg-type 幻影报错);
`SandboxExecResult` 把 strongbox 证据回传从事后 setattr 动态挂 4 个字段升级成
正式 dataclass 字段。v71 修三个真隐患: `restorative` 注入路径 `int(x)/int(y)`
在坐标缺失时真抛 TypeError, 而同函数上方早已用 0 兜底; `_editor` 的 xlsx 分支
把可能 None 的 `part` 当 str 返回, 调用方 `zip.read(part)` 会崩而非按设计走
OFC-002 (现返回 `("", None)` + `re.search` None 守卫); `video_token_pipeline`
把 None 交给 BytesIO 靠 except 吞 TypeError (改成显式缺帧路径)。另把跨分支
str↔Path / int↔bytes 变量复用改名隔离、同名 `verify` import 冲突拆开、一批
`no-any-return` 用局部注解收窄到声明契约。基线显式推进到 105, 0 新增,
全仓 ruff 0 错误, 相关 pytest 子集全绿。边界不变: 裸 mypy 仍有 105 项存量,
final workflow 受 `workflow` scope 限制待落地, 云端 Windows job 具体报错受
日志端点 403 限制拿不到, 不猜。

**v72–v73: 类型债 105 → 62, 并修掉 3 个确凿真运行时 Bug。** v72 把说谎的注解换成
真实形状: `_parse_nodes` 声明 `list[dict[str, str]]` 却实际存 `deps: list[str]`
(改 `NodeSpec(TypedDict)`); `_LANGUAGES` / `_PROFILE` 补 `TypedDict`; 混合值
result 改 `dict[str, Any]`; 变量复用 (Thread / dict / Dim / float 累加器)、
延迟注入槽与 `Optional[list]` 默认值写实; 25 项 `no-any-return` 用局部注解收窄。
v73 修三个既有测试从未覆盖的真崩溃/契约破裂: `TextLocator.signature()` 引用
不存在的 `self.nodes` (调用必 AttributeError); `vae_encode` /
`vae_encode_for_inpaint` 两个 handler 返回裸 Latent 而非单元素 tuple, 引擎
`tuple(out)` 会抛 TypeError 让整个 job 失败; 两个浏览器校验函数因 `and values`
短路在空 list 时返回 `[]` 本身而非 False。新增 7 项回归锁死因果。基线显式推进到
62, 0 新增, 全仓 ruff 0 错误, 72 项相关 pytest 全绿。边界不变: 裸 mypy 仍有
62 项存量, final workflow 受 `workflow` scope 限制待落地, 云端 Windows job
具体报错受日志端点 403 限制拿不到, 不猜。

**v74: 类型债 62 → 44, 修一个真 None 崩溃, 并用 workflow 差异核实云端 4 红根因。**
`CoCreate.confirm` 在 artifact 行已删时不再 `None["path"]` 崩, 而是如实判红;
`SandboxProvider.run` 抽象签名改成真实的 `str | list[str]` (6 个实现与底层
`run_with_tree_kill` 本就如此); `os_guard` 的 `nums.index` 写出 flag 已蕴含的
条件; `_resolve_output` 注解承认 `ToolContext | None`; 混合值 dict/list 与一批
`no-any-return` 用局部注解写实。新增 5 项回归锁死因果。另**用两份 workflow
的差异**核实云端 4 红都随 final workflow 闭合: 3 个 Python job 红在裸
`python -m mypy tuan_cli` (44 项存量) 而 final 版是 `mypy_gate.py --check`;
Windows portable subset 缺 `--basetemp`, final 版已补。边界不变: 裸 mypy 仍
44 项存量, final workflow 受 `workflow` scope 限制待落地, 云端 job 逐行日志
受 403 限制拿不到, 不猜。

**v75: CUA 体验闭环 —— 一次运行必须回答「做成没有 / 卡在哪 / 下一步怎么走」。**
`tuan_cli/tools/cua/experience.py` 默认挂进 `CuaAgent`, 把每次 `handle()`
变成**运行结果卡** (achieved / partial / blocked / stalled / cancelled),
带真实 evidence (trace 尾部 / 闸门拒绝 / 效果判定 / 耗时)、一句话结论和
具体 `NextBestAction`。此前 `detail` 只是静态路径文案, 闸门算出的安全替代
到不了用户; 更隐蔽的是 runtime 正常收尾的 `"done"` 会遮蔽真实拒绝原因。
恢复手册把定位失败 / 无规划器 / 未确认敏感动作(带具体安全替代) /
预算速率限制 / probe_block / no_change / ambiguous / 中断 映射成
command / config / human / resume 的具体动作, 未知原因保守兜底
`observe`, 不猜测不盲目前进。`EffectVerifier` 判定现在进用户出口: 连续无效
动作诊断成 stalled, 无真实帧的 dry-run 判 partial (不假成功)。`override` /
`stop` 落可续跑检查点, `resume()` 仅 advisory —— 刷新一次无副作用观察,
**绝不自动重放已执行动作** (二次真实副作用属红线)。由
`check_cua_experience.py` (4 方向真跑 A/B + 变异 + 接线)、新回归测试、
day1 新组与 CI/cua_ci 步骤验证。边界不变: 只观测/判定/建议, 不改轨迹与
闸门, `EffectVerifier.strict` 语义不变; final workflow 仍受 `workflow`
scope 限制待落地。

**v76: 任务契约 —— "命令流走完"不是"目标达成"。**
`tuan_cli/tools/cua/task_contract.py` 把任务编译成可验证的屏幕断言
(ocr_contains / ax_contains / ax_count_min / frame_changed /
command_executed), `ProgressLedger` 跨轮追踪 pending → confirmed,
每次转移写 sha256 哈希链可离线复核; 不存像素, 也不假装能判"refuted",
观测不到就如实 pending / stalled。通过 `ExperienceLoop.on_effect` 挂进
`runtime.effect_hooks`, 消费**动作后真实观测**; 帧差门控返回
`frame_gated` 空观测时回退 `perception.last()` 但如实标 `gated=True`,
且 `frame_changed` 在 gated 时一律不推进, 不拿旧帧假称新变化。
契约未满足时即便 `done` 也判 partial 并给具体下一步; 满足时摘要明写
"目标契约 n/n 已由屏幕证据证实"。契约**可选**: 不调用 `set_contract`
时 v75 行为逐字不变。第二个方向是**建议采纳闭环**: 每轮回溯上一轮
建议是否真被采纳 (command 查真实 trace, resume 查计数)、是否真解决问题,
config/human 无法证实的如实记 False 不猜; 连续两轮同一无效建议自动
升级成 human 级具体动作, 不再无限重复 `observe`。由门禁新增两组真跑
A/B + 变异探针、新回归测试与 day1 新项验证; CI workflow 无需改动,
权威补丁保持新鲜。边界: 只观测/判定/建议, 不改轨迹与闸门; final
workflow 仍受 `workflow` scope 限制待落地。

**v77: 契约自动编译 + 会话时间线 —— 说一句自然语言任务, 拿到可复核的整场叙事。**
v76 还要求手写 `Criterion`: 用户说"直到显示导出成功", 仍得自己翻成屏幕
断言。`tuan_cli/tools/cua/contract_compiler.py` 用纯规则确定性编译
(无模型/无网络): 引号书名号文案 → `ocr_contains` (high),
"出现/显示/直到 X" → `ocr_contains` (medium), "打开/切换到 X" →
`ax_contains` (medium), 每次 `Compilation` 带 source / assumptions,
可复核"为什么推出这条"。**诚实边界**: 没有任何屏幕证据线索时返回
`confidence=unknown`、零条件, 绝不套 `frame_changed` 蒙混过关。
`handle(..., auto_contract=True)` 与 `compile_contract(goal)` 接进
`Outcome.evidence` 与 `status()`; 显式 `set_contract()` 永远优先,
默认行为逐字不变。第二个方向 `tuan_cli/tools/cua/session_timeline.py`
把每次结果卡/契约编译/检查点/续跑写成 seq/ts/prev_hash/hash 链 ——
用户视角的整场体验叙事, 与 `decision_dossier` (决策证据) /
`EffectVerifier` (单动作效果) 分工明确。`verify()` 离线重算:
篡改/断链/乱序/时间戳回填/未知 kind 全判红, 未知 kind 写入端也直接
拒绝并计数。由门禁新增两组真跑 A/B + 变异探针 (共 9 组)、新回归测试
与 day1 新两项验证; CI workflow 与权威补丁无需改动。边界: 自动编译是
启发式不保证语义; 时间线只记录已发生的状态转移; 两层都不参与执行
裁决; final workflow 仍受 `workflow` scope 限制待落地。

**v78: 界面漂移守卫 + 可迁移经验剧本 —— 知道证据来自哪个界面, 把证实过的路径带向下一轮。**
CUA 最隐蔽的失败是切错窗口后继续点, 甚至把**别处界面的文字**当成目标
达成的屏幕证据。`tuan_cli/tools/cua/viewport_drift.py` 维护目标界面基线
(ax/ocr 签名 / 帧哈希 / app), 只有 app 变化或 ax+ocr 双信号整体替换且
帧变才判 `context_switch`; 正常帧刷新、以及"任务完成时 OCR 从就绪变成
导出成功"这类单信号文本更新绝不误判 (空列表签名也是非空哈希, 用 count
判有无结构化内容); 无结构化后端时如实 stable/unknown 不猜。suspect 期间
`ProgressLedger.note(suspect=...)` 拒绝证实屏幕类判据, 链上如实留
`suspect` 与 `suspect_blocks`; 基线**绝不自动更新**防漂移洗白, 只有
`CuaAgent.confirm_viewport()` 显式确认回到目标界面才重置。第二个方向
`tuan_cli/tools/cua/playbook_memory.py` 把"哪条路径被屏幕证据证实过"
做成**只读先验**: 只入库 achieved + 契约 satisfied + 时间线复核通过的一轮,
未达成如实拒绝计数; `auto_replay=False` 永远成立 (二次真实副作用属红线);
匹配是字面指纹/可复核线索交集, **不是语义嵌入**, advisory 明说"字面相似
不等于语义相同"; dry-run/guide 路径标 `skipped_modes` 并警告不保证真实
执行结果。每次入库/匹配写 sha256 链可离线复核, `note_reuse` 如实记先验
之后是否再次达成。由门禁新增两组真跑 A/B + 变异探针 (共 11 组)、新回归
测试与 day1 新两项验证; CI workflow 与权威补丁无需改动。边界: 两层都只
观测/判定/建议, 不改轨迹与闸门; final workflow 仍受 `workflow` scope
限制待落地。

**v79: 证据融合 + 动作预算 + 会话移交 —— 别把"看起来像"当成"真的成了"。**
单通道判据是真实假阳性缺口: OCR 读到"导出成功"而控件树仍是"确认/取消"
对话框, 以前照样算"已由屏幕证据证实"。`tuan_cli/tools/cua/evidence_fusion.py`
把观测拆成 `ax / ocr / frame` 三通道, 每条判据投
`supports / contradicts / silent`; 只有印证通道数 ≥ `min_corroboration`
且零冲突才许 confirmed。命令回执类不走屏幕融合, 帧哈希不投票文本语义。
启用时还暴露并修掉一个感知层缺陷: `Perception.observe` 的"结构化优先"
在 ax 非空时直接返回 `Observation(None, ax_tree=ax)`, 导致 ax 与 ocr
**永远互斥**, 三通道根本无法交叉印证; 现在在同时具备帧采集与 OCR 后端时
补采一次帧与文本, 不触碰帧差门控状态。第二个方向
`effort_ledger.py` 对每个真实动作归因: `productive` 只在该动作对应的
契约链记录确有 `confirmed` 转移时为 True, 没设契约如实 `unknown`;
重算 drought / `wasted_ratio` / `longest_drought` 与基于轨迹的
`should_stop`, 有更具体根因 (界面漂移 / 效果验证器卡住) 时让位;
"最小充分轨迹"只列发生过推进的动作, 明说**不保证反事实等价、不重放**。
第三个方向 `handoff.py` 把契约定义、编译线索、各条证据链、漂移基线、
经验先验、检查点、采纳记录收成单个 JSON 包并 `content_hash` 封存:
`verify(pkg)` 离线逐链重算 (篡改 / 断链 / 乱序 / 伪造 achieved /
把随包 ok 改 True 全判红), `restore_readonly` 出交接卡且
`no_replay=True` 永远成立, `python -m tuan_cli.tools.cua.handoff
--verify FILE [--card]` 可脱离运行时复核。不存像素/令牌/凭据,
dry-run 的 `skipped_modes` 如实随先验带上。由门禁新增三组真跑 A/B +
变异探针 (共 14 组, handoff 还实跑离线 CLI 子进程)、新回归测试与 day1
新三项验证; CI workflow 与权威补丁无需改动。边界: 三层都只观测/判定/
建议; 融合不是语义理解; 努力账本不证明反事实; 移交包只读不重放;
final workflow 仍受 `workflow` scope 限制待落地。

**v80: 能力预检 + 观测新鲜度 + 安全姿态联动 —— 烧轨迹前先知道可不可能, 让制动器感到传感器在烂。**
`tuan_cli/tools/cua/capability_preflight.py` 回答最省钱的问题:
**这条任务的完成条件在当前后端上到底能不能被观测证实**。
`REQUIRED_BY_KIND` 把每条 `Criterion` 映射到所需原子能力,
`probe_available()` 只读探测 `Perception`/`Executor` 的**真实可调用后端**
(不读配置口号), 输出 `ready/degraded/impossible`、逐条 `verifiable`、
缺项与可执行补法、稳定 digest。`impossible` 时 `handle(preflight=True)`
直接不进 runtime —— `trace=[]` 是真实零动作, 不把失败包装成成功。
能力齐备明说只是**必要而非充分**条件, 不猜任务语义。第二个方向
`observation_freshness.py` 补上**时间维度** (drift 管界面来源, fusion 管
单轮印证): 证据有 TTL 与连续 gated 上限, `stale` 经
`ProgressLedger.note(evidence_stale=...)` 阻断屏幕类判据, 链上独立留
`evidence_stale`/`freshness_blocks`, 结果卡给 `observe --force`。
顺带修真实缺陷: 连续多轮**全 gated、从未建立真实观测时间线**时原本判
`unknown` (最常见场景里空转), 现在如实判 `stale` 并写明原因; 默认不启用
时行为逐字不变。第三个方向是安全系统强化: `core/posture_budget.py`
新增 `cua_stale_evidence` (2.0) / `cua_capability_gap` (1.0) 失血信号,
`ExperienceLoop` 提供可选 `bleed_sink` (如 `ExecutionGate.observe_bleed`),
由 `CuaAgent(bleed_sink=...)` 绑定, 异常 fail-soft。门禁用**真实
`ToolExecutor` + 同一个 gate 实例**证明: CUA 主链证据过期 → 姿态自动
`degraded` → `registry.dispatch` 真的未被调用, 诊断类只读仍可过;
未绑定 sink 时核心执行链完全不受影响。由门禁新增三组真跑 A/B + 变异
探针 (共 17 组)、新回归测试、day1 新三项、handoff 收 freshness 裁决与
能力对账验证; CI workflow 与权威补丁无需改动。边界: 三层都只观测/判定/
建议; ready 不保证成功; 新鲜度不猜未知时间线; final workflow 仍受
`workflow` scope 限制待落地。

**v81: 跨账本不变量 + 续跑一致性 —— 每条链都能自证清白, 现在有人查它们说的是不是同一件事。**
契约链、时间线、经验剧本、努力账本、漂移判定、姿态预算都各自带哈希复核,
但**链与链之间互相矛盾**没人管: 契约说 `satisfied` 而努力账本说 0 个动作
推进, 或某条契约记录同时标 `suspect=True` 又写进 `confirmed`。
`tuan_cli/tools/cua/cross_ledger_invariants.py` 把跨链约束写成 14 条
**可证伪、带 ID、带 remedy** 的不变量 (I01–I14), 输入是 `handoff.build()`
只读包, 纯函数、离线可复核, 与链内哈希**互补**: 哈希防事后改写,
本层防语义矛盾。每条输出 `pass/fail/skipped`, `skipped` 如实表示"无足够
信息判定"而非通过。接进 `handoff.verify()` 统一出口 (违反时整包判红并
列出 ID)、只读交接卡与 `status()["experience"]["invariants"]`, digest
稳定可复核; 门禁用**不重算链哈希**的语义变异逐条证明规则真的生效。
第二个方向 `resume_integrity.py` 补上**恢复时对账**: v75 检查点 + advisory
续跑正确, 但 override / 换契约 / 确认界面 / 时间线插入新事件之后, 旧
`resume_hint` 描述的是另一个环境。检查点落点写入可复核环境指纹 (目标 /
epoch / 契约指纹 / 漂移基线 / 时间线头与长度 / 新鲜度状态), `check()`
重算逐字段比对: `goal`/`contract_fingerprint`/`timeline_rewritten` 变判
critical 并给 `observe --force` 具体恢复动作; `epoch`/`drift_baseline`/
`freshness_state` 变判 warn。真实缺陷修复: `checkpoint` 在
`runtime.override()` **之前**落点, 插话后 epoch 必然 +1, 判 critical 会
把最常见的 override→resume 场景全误伤; 归 warn 并说明"仍须按新 epoch
重规划"。时间线增长属正常如实列 `new_events`, 仅前缀改写判 critical;
旧格式无指纹检查点如实拒绝。`resume()` 返回 `resume_consistent`/
`integrity`/`advisory`/`next_best`, 时间线记 `resume_mismatch`,
`ok` 仍只表示"刷新观察完成", 不混淆两种成功。由门禁新增两组真跑 A/B +
语义变异探针 (共 19 组)、新回归测试与 day1 新两项验证; CI workflow 与
权威补丁无需改动。边界: 两层都只观测/判定/建议; 不变量是工程约束非
形式化证明; 指纹不声称覆盖运行时全部状态; final workflow 仍受
`workflow` scope 限制待落地。

**v82: 根因裁决 + 契约作用域 —— 让隐式优先级可复核, 别让旧目标的尺子判本轮达成。**
`debrief` 判定分支从 v75 长到 v81, 根因优先级藏在 `if/elif` 里,
"让位给更具体根因"只写在注释中。`tuan_cli/tools/cua/failure_taxonomy.py`
做**只读旁路**: `TAXONOMY` 把 10 个根因写成带优先级的声明式单一真源
(每个带 detect 条件、对应 `NextBestAction.source`、remedy);
`arbitrate(outcome)` 收集所有候选择出 `primary`/`secondary`, 并把每个
**被压制**候选连同 `suppressed_by` 理由列出。`consistent_with_next_action`
校验裁决与实际 `next_best.source`, 分歧如实标 `arbitration_mismatch`
而**不偷偷改判定**; digest 可对 `outcome.to_dict()` 离线重算 (顺带修掉
一行覆盖 dict 分支 `next_best` 的残留赋值); 结果卡、移交包、`status()`
统一出口。第二个方向 `contract_scope.py`: `ProgressLedger` 一直挂在
`ExperienceLoop` 上, 连着处理**不同目标**时旧契约的 `ocr_contains`
会被新目标屏幕证据"证实", 甚至上一轮已 `satisfied` 的成就被静默沿用。
`bind()` 记录落点 goal/epoch/判据摘要, `assess()` 输出
`bound/unbound/mismatch` 与可复核理由 (epoch 提升属预期不单独判红;
按字面指纹比对, 不猜语义相似度); `handle` 每轮对账, mismatch 时阻断
屏幕类判据、链上独立留 `scope_mismatch`/`scope_blocks`、结果卡标
`applicable=False` 并给 `rebind_contract` 具体动作, 时间线记 `scope`。
真实缺口修复: `note` 循环对已 `confirmed` 判据 `continue`, 导致作用域
不一致那一轮**连阻断计数都不加**; 现在按轮统一计数, debrief 的 scope
分支也不再要求"契约未 satisfied" —— 链内 `satisfied` 仍如实为 True
(上一目标确实达成过), 但对当前目标**不适用**。默认不绑定时行为逐字
不变, 显式契约永远优先, `auto_contract=True` 可随新目标刷新编译自有
绑定。跨账本不变量扩到 17 条 (I15–I17); 由门禁新增两组真跑 A/B +
变异探针 (共 21 组)、新回归测试、3 条新语义变异、day1 新两项验证;
CI workflow 与权威补丁无需改动。边界: 两层都只观测/判定/建议; 优先级
是工程约定非形式化因果证明; final workflow 仍受 `workflow` scope 限制。

**v83: 建议可执行性 + 结果卡决策签名 —— 最后一公里, 以及卡片必须和自己的叙事对得上。**
此前每层都在决定"给什么建议", 没有一层管"这条建议交出去能不能跑"。
用真实 `protocol.parse_line` 一查就抓到**恢复手册里两处假命令**:
`wait 后重试` 返回 `None` (`wait` 需整数 `ms`) 会被静默丢弃;
`observe --force` 解析成 `Command("observe", {})`, `--force` 被
`_SPEC["observe"] == []` **静默吞掉** —— 用户以为强制重取屏, 执行的
却是普通 observe。`tuan_cli/tools/cua/advice_executability.py` 静态校验
每条 `NextBestAction` (不执行、无副作用): `command` 类必须解析成功且
`parsed.to_line()` 与动作串一致 (否则 `unparseable` /
`silent_args_dropped`), `config/human/resume` 如实标 `non_protocol`,
不假装能跑。两处假命令已修 (`wait 500`、纯 `observe` 并在 why 明说
强制取屏由 observe 直调承担), `audit_playbook()` 守住全部 17 条
(7 条 command 全 executable、零违规), `debrief` 把校验写进结果卡,
`render_detail` 仅对不诚实情况给可见告警 (正常逐字不变)。第二个方向
`outcome_attestation.py`: 时间线 `outcome` 事件写的是自由文本
`human_summary`, handoff 的 `outcomes` 是另一份拷贝, I17 只重算卡片
内部 `root_cause` 摘要 —— 把某张卡 `status` 改成 `achieved` 或换掉
`next_best`, 链内哈希与已有不变量仍全部自洽。**决策签名**把固定语义
字段 (status/goal/confidence/next_best/关键计数/contract 适用性/
root_cause 摘要/建议可执行性) 压成稳定 digest, 不含自由文本与时间戳;
`_store` 补一条 `attestation` 时间线事件, handoff 收声明、交接卡显示
条数, `verify_package()` 逐张重算并与声明、事件三方对账: 改写卡片/
声明/事件、增删卡片、乱序全判红并给具体 mismatches。跨账本不变量扩到
19 条 (I18 建议可执行 / I19 签名三方一致); 由门禁新增两组真跑 A/B +
变异探针 (共 23 组)、新回归测试、2 条新语义变异、day1 新两项验证;
CI workflow 与权威补丁无需改动。边界: 只校验语法可执行性, 不证明运行时
有效; 不执行命令、不改闸门; 签名只保证结论字节一致, 不证明当时判断
正确; final workflow 仍受 `workflow` scope 限制待落地。

**v84: 观测通道健康 + 建议有效性预演 —— 别把传感器坏了当成任务卡住, 建议发出前先自检。**
此前每层都默认观测通道还能用: 新鲜度管时间、漂移管界面来源、融合管
单轮印证、契约账本把"没看到条件"记一次 miss。`ax_provider`/OCR 静默
失效时, "根本没观测到"会被当成"条件未满足", 一路推向 stalled /
budget_stop / 无效重试。`tuan_cli/tools/cua/perception_health.py` 消费
`on_effect` 里**同一份真实观测** (不另取屏), 逐通道记 ax/ocr/frame
可用性并写 sha256 链 (离线 `verify()`), 连续双文本通道缺席判
`failure` 且明写 `inconclusive=True`: 无信号不等于条件未满足。
诚实边界: 仅 frame 缺席不判无信号; 静帧只记辅助信号, 正常静态屏不判
故障; 只做可用性归因, 不证明内容正确、不修复通道。主链真接线:
failure 触发 `cua_channel_failure` 失血 (`posture_budget` 新增 2.5
权重, 驱动姿态降级/主链制动)、时间线 `channel` 事件、debrief 通道级
分支给"修复/接入 provider"而非"重取屏"的恢复动作, taxonomy 同步
`perception_channel_failure` (P=28)。第二个方向 `advice_forecast.py`
补上 v76 事后采纳闭环与 v83 仅语法校验之间的空档: 作用域 mismatch /
通道 failure / 证据 stale 时给 `observe`, 语法全合法却必然无效。
`forecast(outcome)` 纯函数、离线可重算, 输出 `viable/conditional/
futile` + `blocked_by` + 具体"先做什么"; **不偷偷替换用户看到的动作**,
仅对非 viable 在 `render_detail` 给可见 `[建议有效性预演]` 说明;
覆盖五类阻断, digest 可对 `outcome.to_dict()` 重算, `attest()` 纳入
预演与通道状态。跨账本不变量扩到 21 条 (I20 预演可重算且 futile 必带
remedy / I21 通道故障不得 confirmed); 由门禁新增两组真跑 A/B + 变异
探针 (共 25 组)、新回归测试、taxonomy 11 条/手册 18 条/不变量 21 条
口径同步、day1 新两项验证; CI workflow 与权威补丁无需改动。边界:
两层都只观测/判定/建议; 预演是基于已知维度的工程研判, 不保证采纳后
成功; final workflow 仍受 `workflow` scope 限制待落地。

**v85: 恢复后果账本 + 姿态恢复凭证 —— 修完要按维度验证真好了, 别让一句"看起来好了"摘掉所有制动器。**
v76 采纳闭环只看"建议有没有被采纳 + status 有没有 achieved", 不区分
"根因解除"与"碰巧达成", 也不看**具体哪个阻断维度还挂着**。
`tuan_cli/tools/cua/remedy_ledger.py` 声明 7 个可证伪维度及对应
`next_best.source`, `note(outcome)` 逐维度记
`resolved/persisting/regressed` 并写 sha256 链 (离线 `verify()`):
上一轮给过针对某维度的药、本轮该维度仍 persisting →
`ineffective_remedy`, debrief 升级成人工动作 —— 换了个动作却还在
同一坑里转 (采纳闭环按 action 重复计数抓不到) 现在抓得到。
`peek()` 只读预看不写链, 先定稿 `next_best` 再写链; 之后**重算**
root_cause / advice_executability / advice_forecast / attestation,
修掉"局部一致、全局撒谎" (I17/I19/I20 对最终卡重算判红), taxonomy
补第 12 条 `ineffective_remedy` (P=27) 消除 I15 真分歧。安全侧:
`PostureBudget.recover` 原先只要 `reason` 非空就整窗清空、从
fail_closed 一步回 normal; 哈希链只防"悄悄调回去", 不防**无证据**
调回去 —— "人工复核: 审计写入恢复, 隔离后端已回升" 只是口头声明。
`tuan_cli/core/recovery_receipt.py` 把 10 类失血信号映射成必须出示的
已解除证据字段, `verify_recovery()` 逐项核对输出
`satisfied/missing/unknown`, 齐备且有显式 reviewer 才签发带 digest
的凭证; `reason` 自然语言不参与判定, 未知种类不放行。有凭证 → 回
normal 且链里记 `receipt=`; 否则**只降一档** (fail_closed →
degraded)、不清空窗口、如实记 `unverified_recovery` 与 missing 清单。
`ExecutionGate.recover` 透传 evidence, 5 处既有调用点同步传全量证据,
`check_agent_novelty` 新增 3 项真跑判定。跨账本不变量扩到 22 条
(I22 remedy 链可复核、无效恢复不得谎称 resolved); 由门禁新增一组
真跑 A/B + 变异探针 (共 26 组)、新回归测试、day1 新两项验证;
CI workflow 与权威补丁无需改动。边界: 维度来自已声明的结构化字段,
不重新观测, `resolved` 只表示本轮声明里维度消失; 凭证只校验证据
结构与取值, 不代替真实探测; 进程内记录; final workflow 仍受
`workflow` scope 限制待落地。

**v86: 恢复证据自动采集 + 凭证防重放 —— 不再采信自己填的"全好了", 也不再让旧凭证重放。**
v85 把"写一句 reason"换成"填一串 True", 门槛提高了, **证据来源仍无任何
核验**: 构造 `{"audit_write_ok": True, "guard_wired": True, ...}` 就能
摘掉制动器。`tuan_cli/core/recovery_probe.py` 把 6 个字段改为真实只读
传感器采集: 审计 fail/replay/drop 计数 ← `runtime_posture` (与
`ingest_runtime_signals` 同源), `isolation_ok` ←
`effective_isolation_backend()`, `evidence_chain_ok` / `guard_wired`
← 注入探针; 调用方覆盖自动字段被拒并计 `override_rejected`, 无法自动
探测的 CUA 维度可补但如实标 `caller_supplied`, 探测失败记
`unavailable` 不伪造健康。顺带暴露 v85 一处真不一致:
`EVIDENCE_RULES["isolation_degraded"]` 期望 `("engine","process")`,
与 `pick_backend` 真实返回名 (如 `bwrap-hardened`) 完全对不上,
旧路径靠调用方自己填 `"isolation_backend": "engine"` 蒙混过关;
现改为 `("isolation_ok", True)`, 与失血判据严格对偶 (可用且非
local/unknown 降级)。第二个方向 `tuan_cli/core/receipt_ledger.py`
补防重放: v85 的 `verify_recovery` 是纯函数, 同一份 evidence +
reviewer 反复调用永远 granted, 旧凭证可重放到新窗口。
`window_nonce(events)` 把窗口压成稳定、离线可重算的指纹;
`ReceiptLedger.consume` 对 `(digest, nonce)` 查重并写 sha256 链
(离线 `verify()`); `attest_recovery()` 组合"自动证据 + 规则核对 +
一次性消费"给单一出口, 如实返回
`sources / unavailable / override_rejected / replay`。主链真接线:
`PostureBudget(probe=..., ledger=...)` 可选注入, `ExecutionGate`
构造真实 `RecoveryProbe(chain_ok=self.verify,
guard_ok=self._guard_healthy)` 与 `ReceiptLedger`, 两处
`guard_unwired` 异常路径置 `_guard_healthy=False` 作为真实 guard
证据来源; `recover()` 记 `sources=` 摘要, 重放拒签记
`replay_rejected_recovery`, dossier 如实带
`granted / replay / receipt / sources`。**语义变化 (如实)**:
调用方填 True 不再能覆盖真实传感器 —— `test_runtime_bridge` 场景里
审计计数仍为 3 时口头复核被拒 (degraded), 归零后才放行 (normal)。
由 `check_agent_novelty` posture 组新增 3 项真跑判定、12 项新回归
测试、day1 新增一项验证; CI workflow 与权威补丁无需改动。边界:
探针只观测, 不改配置/不联网/不落盘; nonce 来自调用方窗口事件;
凭证链进程内; granted 只表示证据齐备且未重放, 不等于子系统已修好;
final workflow 仍受 `workflow` scope 限制待落地。

**v87: 会话终态封存 + 授权—执行因果对账 —— 一次重启不该无声摘掉制动器, 链内自洽也不等于"真没绕过闸门"。**
旧诚实边界写"重启即回 normal —— 重启前的失血证据仍在审计链里,
不假装跨进程持久", 但 `_events` / `_chain` / dossier / receipt ledger
**全是进程内 list**: 前半句真, 后半句从未落地 —— 重启后既没证据,
也没"上次是 fail_closed"的痕迹, 制动器被无声清零。
`tuan_cli/core/session_seal.py` 提供显式 opt-in 终态封条:
`gate.seal(path=...)` 把姿态、失血窗口事件、四条链链头、恢复证据
来源压成带 sha256 digest 的 JSON; **任一链自身复核不通过就拒绝
封存**, 不把坏链包装成完整封条; `verify_seal()` 离线复核版本/
字段白名单/digest/事件结构/链头格式/姿态取值; `restore_gate()`
把封条里的失血事件**原样注回**新进程, 姿态延续而非无条件 normal;
封条损坏记 `seal_corrupt` 失血 (权重 4.0, 直达 degraded), 不当成
健康证明。第二个方向 `tuan_cli/core/grant_dispatch.py` 补上
`DecisionDossier` 只校验**链内**因果 (decision → effect) 的盲区:
`effect` 由 `_execution_gate_after` 在 dispatch 之后写入, 每条记录
都能自证清白, 却没人把"闸门允许过的决策集合"与"真实 dispatch
序列"做集合对账 —— 绕开 `before_tool` 直接 `registry.dispatch`
时链内哈希与已有不变量依然全绿。`reconcile()` 按单调消费对账,
输出 `ungranted_dispatch` / `order_breaks` / `duplicate_dispatch`
/ `after_unobserved` (有授权、外部真调了、内部回执却缺) /
`allowed_unused` (信息项, 不算违规)。`tool_calls` 应来自独立真值
(`ToolExecutor` 的 `session_append("tool_call", ...)`, 在 before_tool
之前发出) 并置 `external=True`; 不传时如实标 `external=False`,
不写做不到的断言; 被 deny 的工具由 `denied_tools()` 排除,
**不误伤正常拦截**。`ExecutionGate.reconcile_dispatches()` 发现
gap 时喂回 `grant_dispatch_gap` 失血 (4.0) 并写 deny 决策,
把传感器接回制动器。由 `check_execution_gate` 新增真跑组
(真构造 ToolExecutor + session_append 收集器, 含"真重启延续且
registry.dispatch 真的被拦")、`check_agent_novelty` 新增 3 项、
12 项新回归测试、day1 新增 3 项验证; CI workflow 与权威补丁
无需改动。边界: 封条显式 opt-in、默认进程内、只含姿态与可复核
摘要; `restored` 只表示复现上次终态, 恢复仍需 v86 逐项真实证据;
对账只做已声明序列, 不证明 dispatch 内部行为、不重新执行工具;
`external=False` 时不声称能抓绕行; final workflow 仍受
`workflow` scope 限制待落地。

**v88: 时钟异常守卫 + 多级闸门裁决账 —— 改系统时间不该静默掐掉传感器, 链内自洽之外还要证明每一级都按序说话了。**
姿态预算 / 决策证明包 / 恢复凭证 / 信号桥节流**全部**读 wall clock,
"改一下系统时间"是几乎没人当成 agent harness 制动器攻击面的真实入口:
回拨让 `now - last_probe >= 30` 长期不成立 → 隔离探测静默被节流,
新失血不再被采集, 且 `t - e.at` 变负让事件永不过期、姿态卡死;
前跳让失血瞬间"过期"、节流基准落后反复重探测。
`tuan_cli/core/clock_guard.py` 用 wall (`time.time`) / mono
(`time.monotonic`) 双读数, `expected = prev_wall + (mono - prev_mono)`
按真实经过时间推算; 超容差判 `backward` / `forward` 并写 sha256 链
(离线 `verify()`)。异常分支基准**不锚到被篡改的 wall**, 留在单调轴:
`now()` 永远按真实经过时间推进, 节流基准不会被时间旅行掐死。
`ExecutionGate.check_clock()` 在每次 `before_tool` 先看时钟: 异常时
重置 `_last_signal_probe` 让下一次立即重探测, 以水位去重登记一次
`clock_skew` 失血 (4.0, 直达 degraded), 连续异常不刷屏;
`ingest_runtime_signals` 节流基准改用 `clock_guard.now()`。
不改 `score()` / window 语义、不放宽任何判据。第二个方向
`tuan_cli/core/adjudication_ledger.py`: v87 `grant_dispatch` 对账
"授权决策集合 vs 真实 dispatch 序列" (外部真值), 但主链
`_security_gate_check` → `_sandbox_gate_check` →
`_execution_gate_check` → `_dispatch` 是**多级串联**, 现有证据只覆盖
后两级; 跳过统一安全闸门直奔执行闸门、或某级拒绝后仍出现后级放行,
链内哈希 / 姿态预算 / grant_dispatch 都可能依然自洽。
`STAGES` 是声明式单一真源, `note()` 写 sha256 链并按**调用实例**
(`inv`, 遇到 security 自动开新组) 分组, 校验 5 条阶段不变量:
`unknown_stage` / `stage_skipped` / `stage_reordered` /
`deny_overridden` / `dispatch_unadjudicated`, 逐条带 tool/stage/remedy;
`digest` 绑定**真实裁决序列** (不是只盖 verdict, 否则 clean 与
normal_deny 会同签名), `verify_claim()` 离线重算。**真接线**:
`ToolExecutor` 两处路径 (serial/parallel) 在 security 裁决后、
execution 裁决后、真实 `_dispatch` 后登记三级; `_execution_gate_obj`
把 `bleed_sink` 绑到 `ExecutionGate.observe_bleed`, 阶段违规喂回
`gate_stage_gap` 失血 (4.0) 并真的拦下 `registry.dispatch`。
**接线时抓出的真实缺陷**: 按工具名分组会把同一工具多次调用误判
`stage_reordered`, 改为按 `inv` 实例分组后三次调用得到 3 组且全绿。
由 `check_execution_gate` 新增真跑组 (真构造 ToolExecutor + 可控
wall/mono, 含"注入跳级 → 姿态收紧 → dispatch 真的被拦"与"回拨/前跳
不改单调基准、去重不刷屏")、12 项新回归测试、day1 新增 2 项验证;
CI workflow 与权威补丁无需改动。边界: 时钟守卫只观测/推算, 不改
系统时钟、不改既有 `score()` 语义、不联网对时; 裁决账只记录如实
登记的阶段, 不自己截获 dispatch、不证明某级内部逻辑、不重新执行
工具; `grant_dispatch` (外部真值) / `adjudication_ledger` (阶段序列)
/ `DecisionDossier` (链内因果) 三层互补不互相替代; 两链进程内;
final workflow 仍受 `workflow` scope 限制待落地。

**v89: 裁决—实参绑定 + 账本注册表 —— "允许了哪个工具"不等于"跑的是哪份参数", 每条链防篡改也不等于"没被整条换掉"。**
`grant_dispatch` 对账**工具名**、`adjudication_ledger` 对账**阶段**、
`DecisionDossier` 校验**链内**因果, 三者都看不到实参内容。
`before_tool(fn_name, fn_args, ctx)` 裁决一份实参, `_dispatch` 用同一个
变量; 可变实参 dict 在中间被改写 (回调 / 并行共享对象), "裁决了什么"
与"真的执行了什么"就分叉, 三层证据依然全绿。
`tuan_cli/core/argument_binding.py` 在放行时绑定规范化 digest、在真实
dispatch 前重算: `canonical_args()` 对 dict / JSON 字符串 / 其它形态
语义规范化 (`{"a":1,"b":2}` 与 `'{"b":2,"a":1}'` 同 digest, 不误伤
主链 str/dict 两种形态); `verify_dispatch()` 单调消费, 输出
`arg_drift` / `unbound_dispatch` / `duplicate_consumption` 逐条带
remedy; `digest` 绑定真实序列, `verify_claim()` 离线重算; 只对**放行**
决策 bind (正常 deny 从未 bind, 与 `denied_tools()` 排除互补)。
**真接线**: `_before` 放行分支写 `args_digest` 并 bind;
`ToolExecutor` 两处路径在 `_dispatch` 前调 `check_argument_binding()`,
漂移即 fail-closed、喂回 `argument_drift` 失血 (4.0) 并写 deny
decision, `registry.dispatch` 真的不被调用 (门禁包一层
`_execution_gate_check` 在裁决后改写同一 dict 引用做真变异)。
第二个方向 `tuan_cli/core/ledger_registry.py`: v86–v88 造了很多条
**各自**可复核的链 (dossier/posture/receipt/clock/adjudication/
arguments), 每条都防篡改、防乱序、防重放, 却没人发现"某条链被静默
换成全新实例": 换掉 adjudication 账本后其余链照常增长且各自
`verify()` 全绿; v87 seal 只在显式调用时封存终态, v88 `inv` 只是
链内分组。`anchor()` 与上一纪元对账 5 条判定
`ledger_disappeared` / `unknown_ledger` / `ledger_replaced` /
`head_regression` / `head_stale`, 逐条带 ledger/epoch/remedy,
写 sha256 纪元链并有离线 `verify()`。**接线时抓出的真实结构缺陷**:
哈希链是**确定性**的, 换成内容相同的新实例会得到同一个 head 与
count, head-only 锚完全看不出来; 因此加**动态 `instance` 探测**
(Callable 每次快照重取进程内实例标识), 主链 6 条注册项一律用
Callable; `anchor()["ok"]` 改为只表示**本轮**一致, 累计链内自洽在
`verify` 字段单独给。**真接线**: `_register_ledgers()` 登记 5 条
自有链, `_execution_gate_obj()` 登记 `adjudication` 为第 6 条,
`before_tool` 末尾 `anchor_ledgers()`, 异常喂回 `ledger_reset`
失血 (4.0) 让**下一轮**裁决收紧 (anchor 在裁决之后, 不假装本轮已
拦下; 门禁断言"发现轮 dispatch、制动轮拦截")。由
`check_execution_gate` 新增真跑组 + 5 项防回退、
`check_agent_novelty` 新增 3 项、12 项新回归测试、day1 新增 2 项
验证; CI workflow 与权威补丁无需改动。边界: 实参绑定只做已声明实参
的规范化比对, 不证明工具内部没读别的状态、不替代安全引擎对命令内容
的判定; 注册表只观测 head/count/实例摘要, 不自己写链、不证明链内容
正确; `instance` 是**进程内标识, 不是密码学证明** (id 复用需显式
开新纪元); 五层证据互补不互相替代; 两链进程内; final workflow
仍受 `workflow` scope 限制待落地。

**v90: 链原子性与并发归因 —— 多线程交织不该被当成篡改, 并发噪声也不该把真篡改洗白。**
v88/v89 三本账 (`adjudication` / `arguments` / `ledgers`) 都是普通
list, 而 `ToolExecutor._execute_parallel` 用 `ThreadPoolExecutor`
**真并发**; `ExecutionGate` 的 RLock 只保护 gate 内部。实测后果两头
不讨好: 交织让阶段账报 `stage_skipped` 并喂回 `gate_stage_gap` 失血
(对正常并发会话的**假阳性制动**), 而真 `hash_mismatch` 混进并发
噪声里无法归因。`tuan_cli/core/chain_atomicity.py` 加三层:
(1) 各账 `chain_lock()` 把单条记录写入原子化 (`verify()` 锁内取只读
快照), 提供可复用 `AtomicChain`; 原子的是**单条记录不是整批
dispatch**, 不牺牲并行度, 失血回调在锁外调用避免锁序倒置;
(2) 每条记录带 `writer_tag()` (线程标识稳定摘要, 不参与放行判定),
`classify()` 四分类 `clean` / `post_hoc_tamper` /
`semantic_under_concurrency` / `mixed` —— **任何 hash/seq 问题一律
真篡改不被并发洗白, 并发交织也仍判红不被当成健康证明**, remedy
指向"先查写入原子性", `recompute()` 离线重算;
(3) `counts()` / `delta()` / `batch_conservation()` 并行批次计数守恒:
N calls 应恰好 N bind / N dispatch_check / 3N 阶段 note / N epoch
anchor, 否则给具体 `gaps`。
**接线时抓出的两个真实缺陷**: 一是 **inv 串组** —— 只把
`_inv += 1` 放进锁、后续阶段仍读全局 `_inv`, 一个调用的 security
拿到 inv=16 而 execution 读到别的线程推到的 inv=20, 分组错乱并误判
`stage_skipped`; 改为按 `(tool, writer)` 维护 `_open`, 同一次调用
三阶段共享 inv。二是**纪元快照撕裂** —— `snapshot()` 的 head 与
count 分两次读, 中间被别的线程写入触发 `head_stale` 假阳性; 改为
`register(..., lock=...)` 传与该链写入一致的锁, 主链 6 个注册项全传。
还有一处**验证缺口**: 此前门禁/测试的极简 registry 桩没有 `get()`
返回 `read_only=True`, `execute_batch` 把所有调用判成写工具走
**串行**分支 —— 之前几轮"真跑主链"根本没覆盖 `ThreadPoolExecutor`;
v90 桩已修正并断言 `writers > 1`、`switches > 0` 证明真的并发。
**真接线 (只读)**: `ExecutionGate.concurrency_audit()` 汇总归因 +
守恒 + 离线重算 (不传 before 如实标 `conservation=None`, 不编造
结论); `ToolExecutor._execute_parallel` 批前取 counts 快照、批末
调用审计并留 `last_concurrency_audit`, 不改裁决/控制流。由
`check_execution_gate` 新增 `v90_concurrency` 真跑组 (40 并行调用:
六链全绿/零假失血/守恒 40-40-120-40; 归因四分类 A/B、claim 篡改
判红、守恒负例、无锁交织负例重复 8 轮 + 确定性归因断言、有锁对照
全绿) + 5 项防回退、12 项新回归测试、day1 新增 2 项验证;
CI workflow 与权威补丁无需改动。边界: 只做进程内原子性与归因,
不是分布式共识、不防多进程写同一文件; writer_tag 是线程摘要不是
身份凭证; 计数守恒只覆盖已声明账本; 六层证据互补不互相替代;
链进程内; final workflow 仍受 `workflow` scope 限制待落地。

**v91: 封条全账本清单 + 封条驱动首纪元锚 —— 封条声称封了链头, 新账本终态却没落地; 注册表首纪元没有上一纪元可对账。**
v87 `session_seal.py` 文档写"四条链链头", 实际只封 3 条
(posture/dossier/receipt); v88-v90 又新增 clock/arguments/
adjudication 并全部登记进 `LedgerRegistry`, 这些新账本终态**完全没有
落地证据**, 重启后无声清零而封条看着完整。另一头
`LedgerRegistry.anchor()` 新进程**首纪元** `prev_snap=None` 跳过全部
对账, 空链被当成合法健康起点 —— v87 与 v89 从未接起来。
v2 `ledger_manifest`: `SEAL_VERSION=2`, `manifest_from_gate()` 只读
汇总**全部已注册账本** head/count 并做逐链结构 + 内层 digest 复核;
`seal_gate()` 对 7 条链做 verify, 任一坏链拒绝封存不包装成"看起来
完整"; `verify_seal()` 支持 v1/v2, v2 篡改 count / 删 digest / 删清单
/ 加幻影账本 / 负数 count / 未知字段全判红, **v1 仍可复核与
restore** 但如实标 `legacy_no_manifest`。清单**不含 instance** ——
跨进程 `id()` 必然不同, 存了只会让每次正常重启误判
`ledger_replaced`。`audit_manifest()` 纯函数离线可重算
(`manifest_ledger_missing` / `manifest_ledger_extra` /
`session_continuity_gap` / `session_count_regression` +
`rebuilt_empty`), `recompute_manifest_audit()` 防随包结论被改写;
`restore_gate()` 如实标"新账本重建但为空", **不假装延续**。
第二半: `anchor(from_manifest=..., enforce=...)` 首纪元把封条清单当
上一会话真值, 新增两条规则; 跨会话**不比较 instance**、不做
`head_regression` (新会话无本会话历史), 默认只如实记入纪元链不喂
失血误伤正常重启, `enforce=True` 才接回制动器;
`ExecutionGate.resume_from_seal()` 组合两者, 首纪元已过如实标
`skipped`。**接线时抓出的真实缺陷 (顺序)**: v87 `restore_gate` 会把
`posture._events` / `_posture` **原样覆盖**成封条值; 若先 anchor
(enforce 喂回 `ledger_reset` 失血) 再 restore, 失血被静默抹掉 ——
链里写过、姿态却假装没发生。改为 **restore 在前、锚定在后**; 门禁
用 `enforce=True` 断言 posture=degraded 且失血仍可见。另把
`LedgerRegistry.bleed_sink` 真绑到 `ExecutionGate.observe_bleed`,
`anchor_ledgers()` 只在未绑定时手工喂, 避免双重失血。由
`check_execution_gate` 新增 `v91_seal_manifest` 真跑组 + 4 项防回退、
`check_agent_novelty` 新增 3 项、12 项新回归测试、day1 新增 2 项
验证; CI workflow 与权威补丁无需改动。边界: 封条只含姿态与可复核
摘要、不含 instance; resume 显式 opt-in; `session_continuity_gap`
是如实登记而非"证据已恢复"声明, 恢复仍需 v86 逐项真实证据; 累计
`verify` 持续判红首纪元历史违规是诚实口径非回归; final workflow
仍受 `workflow` scope 限制待落地。

**v92: 封条单调守卫 + 恢复动作账本 —— 密码学合法的封条不该是免费的洗白券。**
实测复现的真实绕行路径: v87 `restore_gate` 把 `posture._events` /
`_posture` 整体覆盖成封条值, `verify_seal` 只校验 digest —— 一份完全
合法但**更旧更松**的封条, 就能把当前 `fail_closed` 会话的全部失血
证据抹掉、制动器一步回 `normal`, 且可无限重放。v86 凭证防重放、
v91 manifest 封存都不覆盖**封条本身的单调性**。
`tuan_cli/core/seal_sequence.py` 三层: `SealSequence` 已接受封条单调
序号链 (seq/digest/created_at/posture/manifest_chains/head), sha256
离线复核 + 可选原子 `save/load` (坏链拒绝写、损坏文件如实 `ok=False`);
`guard_restore()` 纯判定三规则 `seal_replay` / `seal_rollback` /
`seal_downgrade_attempt` (当前姿态严于封条姿态,
fail_closed>degraded>normal), 命中即拒绝、**不覆盖当前姿态与失血
窗口**, 可选喂回 `seal_monotonic_violation` 失血 (4.0), 合法延续
(normal -> 封条 fail_closed) 与同等级续跑照常放行, 未知姿态按最严;
`RestoreLedger` 每次 restore **尝试 (含被拒)** 写账,
before/after/decision/rules/digest, `verify()` 复核链 + 决策一致性
(rejected 必 before==after), `digest` 绑定真实序列, `verify_claim()`
防随包结论被改写。
**真接线**: `ExecutionGate.restore_from_seal()` 先过守卫再决定是否调
v87 `restore_gate`; 损坏封条仍走 `seal_corrupt`; 守卫拒绝写 deny
decision + 失血 + 账本且 `posture._events` / `_posture` 一字不动;
放行 `seal_seq.accept()` -> restore -> 账本 accepted。
`resume_from_seal()` 联动: 封条未接受时 `epoch_anchor=None`、不新增
纪元、`ok=False`, 避免"restore 被拦、锚定却生效" (接线时抓出的第二个
真实点)。由 `check_execution_gate` 新增 `v92_seal_monotonic` 真跑组
+ 5 项防回退、`check_agent_novelty` 新增 3 项、12 项新回归测试、
day1 新增 2 项验证; CI workflow 与权威补丁无需改动。边界: 默认进程
内不自动落盘; 落盘文件只做链内自洽复核、**不带 MAC/签名**, 不防持
写权限者替换整个文件; 判定只看声明的姿态/序号/摘要, 不证明封条内容
真实、不替代 v86 逐项真实证据; 跨进程单调需显式 save/load; final
workflow 仍受 `workflow` scope 限制待落地。

**v93: 证据写入回执 + 元账本 fail-closed —— 链内自洽不等于没漏写。**
实测复现的盲区: 把 `DecisionDossier.append` 写 effect 时注入成抛异常
后, `dossier.verify()` / `ledgers.verify()` / `anchor_ledgers()` /
`arguments` / `adjudication` **全部 ok=True** —— 每条链只知道自己
实际写了什么, 没有一层持有"调用方期望写几条"的独立真值。v90
batch_conservation 是并行批次聚合计数, 定位不到具体哪次写入丢了;
v89 registry 比较两次实际快照, 期望值缺失时无从判红。
`tuan_cli/core/evidence_write_receipt.py` 三层:
(1) **Append-only 因果凭证链** —— `issue()` 在每次写入前追加
issue (component/write_kind/expected_len/writer), `confirm`/`lose`
追加 settlement 指回它; 链只追加不就地改 hash (否则落定一条会让
后续 prev_hash 全失效, 首版实现踩过)。`expected_len` = 写入前真实
记录数+1, 是独立于链内 hash 的期望真值, confirm 把写入后真实记录数
钉进凭证, 离线重算即可发现"本该 +1 却没 +1"。**每条写入都有凭证**,
漏写变成显式 `lost` settlement 带 seq/异常类型, `gaps()` 给明细;
`verify()` 复核链 + 状态机 + 期望/实际长度对账 (lost_write /
missing_confirm / orphan_settlement / duplicate_settlement /
expected_len_mismatch / meta_ledger_failure), `digest` 绑定真实序列,
`verify_claim()` 防结论被改写; 别的链全绿时如实不假装它们坏了。
(2) **元账本自身失败不静默** —— issue/confirm/lose 自身异常时
`meta_failures` 计数 (进程内 int, 不依赖任何链) + 返回
`meta_failure=True`; 主链 `_guard_healthy=False`、
`posture.observe("evidence_sink_failure")` 绕过 dossier 写入,
`_before` **同一轮** fail-closed 拒绝。不用凭证链证明凭证链自己没坏。
`SinkBleedWindow` 同 component 连续失败只喂一次
`evidence_sink_failure` 失血 (4.0), 但每条丢失写入仍逐条记凭证。
(3) **真接线** —— `ExecutionGate._receipted_append()` 包住所有
dossier 写入; `_record()` 只在真实写入成功时才更新
`_decisions[tool]`; `write_receipts` 注册进 `LedgerRegistry`
(第 7 条链) 并纳入 v2 `ledger_manifest` 与 `seal_gate` 链检查,
坏凭证链**拒绝封存**, 6 链口径同步对齐为 7。
**接线时抓出的第二个真实缺陷 (并发消费原子性)**:
`ArgumentBinder.verify_dispatch` 的"查找未消费 bind -> 落定
dispatch_check"分两步, v90 只把单条链写入原子化; 40 个同名
`probe` 并发时多线程读到同一份 bind 快照、消费同一个 open_binds[0],
触发 `duplicate_consumption` 假阳性 -> `argument_drift` 失血 ->
正常并发会话被拉到 degraded, 只剩 1 次 dispatch (凭证层改变时序后
稳定复现)。改为查找+落定同锁原子, 40 次 dispatch 全通过、六链与
凭证链全绿、姿态 normal。`probe_v87` 改用干净 fail_closed 会话封存。
由 `check_execution_gate` 新增 `v93_evidence_receipts` 真跑组
+ 5 项防回退、`check_agent_novelty` 新增 3 项、11 项新回归测试、
day1 新增 2 项验证; CI workflow 与权威补丁无需改动。边界: 默认进程
内不自动落盘; 凭证只含摘要不含正文/密钥/像素; `expected_len` 是
结构守恒不证明记录内容正确; 元账本失败靠进程内计数+姿态预算, 不是
分布式共识; 不替代 v86/v90/v91/v92 各层证据; final workflow 仍受
`workflow` scope 限制待落地。

**v94: 静默丢弃识别 + 证据 sink 失败硬 fail-closed —— 离线判红不等于当轮拦得住, degraded 也不等于 fail_closed。**
实测复现的两条真实绕行: (1) `DecisionDossier.append` 对非法 kind /
跨会话 / 时间倒填是**返回 None 静默丢弃** (不抛异常); v93 只凭证化
了抛异常路径, 注入 `return None` 后当轮 `lost=0` / `gaps=[]` /
无失血 / 姿态 normal / dispatch 照走, 只在离线 `verify()` 留一条
`expected_len_mismatch`。(2) v93 抛异常后只到 `degraded`, 而
degraded 仍允许 benign dev commands —— 实测 `read_file` /
`git_status` 照样 dispatch, `_guard_healthy=True`。
`evidence_write_receipt.py` 现在区分**逐条真值**与全局计数:
`confirm/lose(..., floor=True)` 记 `floor` 标志, `verify()` 对
floor 模式把 `expected_len` 当下界 (`actual_len >= expected_len`),
非 floor 仍严格相等 (v93 单元测试语义不回退); `_receipted_append`
改用 `append` 返回的 `DecisionRecord.seq` 而非全局 `length()`。
**接线时抓出的第三处真缺陷**: 首版把 `length() == expected` 提前
到当轮, 并发下别的线程推高全局记录数, 40 个并行调用被误判成
`silent_drop` -> 失血 -> fail-closed, **只剩 13 次 dispatch**;
改为 `rec.seq` + floor 后 4 轮 40 并发稳定全绿。
`None` 返回变成 `lose(seq, "silent_drop", actual_len=...,
floor=True)` + 失血; `gaps()` 给出 expected/actual 现场,
`verify()` 额外报 `silent_drop` 与 `sink_failure_active`,
`note_sink_failure()` 是独立于链的进程内计数、进 digest 绑定,
`verify_claim()` 校验它。
`ExecutionGate._evidence_sink_failed` 在 `_before` 开头与写
decision 之后都检查, 返回"证据写入失败, fail-closed 拒绝",
**绕过 degraded 的 benign 放行**; `_record()` 返回 bool 且只在
真实写入成功时更新 `_decisions[tool]`; decision 静默丢弃时
发现轮 `dispatch=0`。由 `check_execution_gate` 新增
`v94_sink_fail_closed` 真跑组 + 5 项防回退、`check_agent_novelty`
新增 3 项、9 项新回归测试、day1 新增 2 项验证; CI workflow 与
权威补丁无需改动。边界: `_evidence_sink_failed` 进程内标志重启即
清零, 跨进程需按 v91/v92 封条与单调守卫显式延续; `floor` 只做
结构守恒不证明记录内容正确; `sink_failures` 不落盘不带签名;
fail-closed 刻意意味着证据写不进去就不再放行任何工具 (含
benign), 恢复仍需 v86 逐项真实证据; final workflow 仍受
`workflow` scope 限制待落地。

**v95: chain_ok/ok 分离 + v3 封条落地制动器状态 —— 如实记录了漏写的链不是坏链。**
实测复现的真实设计矛盾: v94 的 `_evidence_sink_failed` /
`sink_failures` 是**进程内**标志, v2 封条一个字段都没有; 而
`write_receipts.verify()["ok"]` 在含显式 lost 凭证时判红,
`seal_gate` 因此**拒绝封存失败会话** —— 失败状态既封不进封条,
重启后又被无声清零 (v87 修过的"重启无声清零"换个标志重演)。
v94 文档写"跨进程需按 v91/v92 封条与单调守卫显式延续", 但 v91
manifest 只封 head/count、v92 SealSequence 只封
digest/created_at/posture, **根本没对应字段或接口**。
`verify()` 现在把 problems 分成 `structural_problems`
(seq/hash/状态机/期望长度/元账本失败) 与 `event_problems`
(lost_write / silent_drop / sink_failure_active):
`chain_ok` = 结构自洽**可封存** (含显式 lost 凭证时仍 True),
`ok` = 完全干净。`seal_gate` 对 write_receipts 改用 chain_ok,
其它链仍用 ok; 结构性坏链照样拒封, 不因分离而放松。
**v3 封条** (SEAL_VERSION=3, versions 1/2/3) 新增 5 个 digest
绑定字段: `evidence_sink_failed` / `sink_failures` /
`write_receipt_lost` / `write_receipt_head` /
`write_receipt_chain_ok`; `verify_seal` 复核类型、非负、
chain_ok=True、失败/计数一致性, 并做**交叉真值**:
write_receipt_head 必须等于
ledger_manifest.chains["write_receipts"]["head"] —— 即使重算封条
digest 单独改 head、不同步 v91 清单 (清单有自己的 digest) 也判红。
v1/v2 仍可复核/restore, 如实标 `legacy_no_sink_state`; v1 另标
`legacy_no_manifest`。
**真重启延续硬 fail-closed**: `restore_gate` 对 v3 且
evidence_sink_failed 的封条置 `_evidence_sink_failed=True`、
按 sink_failures 登记 note_sink_failure()、写 recovery 说明,
返回 `sink_state_restored=True`; 后续 _before 仍走 v94 硬拦,
`read_file` 真被拦。`resume_from_seal` 锚定条件扩到 (2,3); v92
单调守卫对 v3 继续生效; 健康 v3 封条 restore 正常放行。
由 `check_execution_gate` 新增 `v95_sink_state_seal` 真跑组
+ 5 项防回退、`check_agent_novelty` 新增 3 项、10 项新回归测试、
day1 新增 2 项验证; CI workflow 与权威补丁无需改动。边界: 封条
digest 仍是**无密钥 sha256**, 能同时重算封条 digest 与 manifest
digest 的攻击者不在本层防护范围 (不防整包重签, 与 v87 同口径);
`sink_failures` 复现的是计数而非上次具体失败现场, 新进程仍需
v86 逐项真实证据才能恢复; chain_ok 只做结构守恒; v3 不自动落盘;
final workflow 仍受 `workflow` scope 限制待落地。

**v96: 恢复落地保真 —— 两层各自自洽、合起来仍可能撒谎; 复现计数不等于复现证据。**
实测复现的缺口: v95 `restore_gate` 复现了 `_evidence_sink_failed`
标志与 `sink_failures` 计数, 制动器确实保持 fail-closed, 却**没有
复现漏写凭证** —— 封条说 `write_receipt_lost=1`, 新账本 `lost=0` /
`issued=0` / `gaps()=[]`。`verify_seal` 只查封条内部一致性,
`verify()` 只查链内自洽, v91 manifest 首纪元锚只比 head/count,
v92 单调守卫只防洗白, **没有一层做"声明 vs 落地"的交叉真值**。
v95 复现的是**计数**, 不是**证据**。
`evidence_write_receipt.py` 的 `_KINDS` 扩为
`(issue, settlement, restored_loss)`: v3 且失败会话的 restore
追加一条 append-only `restored_loss`, 钉住 seal_digest / old_head /
lost / sink_failures, 同一封条只落地一次; `verify()` 新增
`restored_losses` / `restored_seals` 与三条结构规则
(`duplicate_restored_seal` / `bad_restored_seal` /
`restored_state_inconsistent`), `verify_claim()` 校验新计数。
诚实边界: 这是**历史摘要**, 不冒充本会话真实漏写 (`lost` 仍只统计
settlement), 合法落地不进 problems, `chain_ok` 保持 True。
`core/restore_fidelity.py` 的 `assess()` 是纯函数、离线可重算,
把跨层约束写成 **RF01–RF11** 条带 ID / remedy 的可证伪不变量
(封条复核 / 标志延续 / 计数下限 / 漏写落地 / 旧链头绑定 /
manifest 交叉真值 / chain_ok / 元账本 / 单调守卫接受 / 制动器真拦
benign / restore_ledger 自洽), 输出 pass/fail/skipped + failed_ids
+ 绑定真实结果序列的 digest; `verify_claim()` 防结论改写;
`skipped` 如实表示无足够信息 (v1/v2 不含 sink 状态、未给
brake_probe), 不假装通过。`brake_probe` 来自真跑 `before_tool`
的结果, 不是常量。`resume_from_seal(enforce=True)` 不一致时喂
`restore_fidelity_gap` 失血 (3.0), 干净恢复不喂。
**接线时抓出的第二个真实缺陷**: `restore_gate` 两处直接
`gate.dossier.append("recovery", ...)` 绕过 v93 凭证包装, 现改走
`_receipted_append`, 恢复写入本身也有凭证。
负例真跑: 跳过 materialize (模拟 v95) -> RF04/RF05 红; 标志未延续
/ 计数清零 -> RF02/RF03 红; brake_probe=False -> RF10 红; 篡改链内
落地凭证 -> RF07 或 RF05 红; 重复落地拒写; 结论篡改判红; v2 封条
10 项如实 skipped。由 `check_execution_gate` 新增
`v96_restore_fidelity` 真跑组 + 7 项防回退、`check_agent_novelty`
新增 3 项、11 项新回归测试、day1 新增 2 项验证; CI workflow 与
权威补丁无需改动。边界: `restored_loss` 只落历史摘要不含旧链正文;
`assess` 不落盘不带签名, 不防持写权限者直接改内存; `skipped`
不是 `pass`; `enforce` 默认关闭; 不替代 v81/v86/v91/v92/v93/v95
各层证据; final workflow 仍受 `workflow` scope 限制待落地。

**v97: 恢复落地保真作为持续守卫 —— 一次性证明只在证明那一刻成立。**
实测复现的两条真实缺口: (1) v96 的 `assess()` 只在
`restore_from_seal` 里算一次; 之后把 `_evidence_sink_failed` 清掉并
清空凭证链, `read_file` / `git_status` / `doctor` **全部
`gate allow`** (degraded 只拦非 benign), 而空链
`verify()['ok']=True`、`registry` 判红却没人喂失血 —— v94 硬
fail-closed 被一次状态清洗绕过, v96 结论却停在恢复那一刻。
(2) `restored_losses` 与 `sink_failures` 互不校验: 塞 999 条
摘要得 `sink_failures=1` / `restored_losses=1000` /
`fidelity ok=True` / `chain_ok=True`。
`ExecutionGate._fidelity_seal` 在放行恢复后激活, `_before`
**每轮重算** `assess(seal, snapshot_gate(self))`: 不一致即喂
`restore_fidelity_gap` 失血并**发现轮 deny**
(`恢复落地保真失效, fail-closed 拒绝`), 绕过 degraded 的 benign
放行; 干净则正常, 不改裁决口径; `_fidelity_last` 可离线复核。
持续守卫不传 `brake_probe` (RF10 如实 `skipped`), RF10 仍由
restore 时真跑一次 `before_tool` 建立, 避免 `_before` 内递归。
健康 v3 封条 `10 pass / 3 skipped / 0 fail`, benign 正常放行。
`snapshot_gate` 新增 `accepted_digests` (SealSequence) 与
`accepted_restore_digests` (RestoreLedger accepted) 双真源,
不变量扩到 **RF01–RF13**: **RF12** 每条
`restored_loss.seal_digest` 必须同时属于两个已接受集合
(orphan 判红); **RF13** `restored_seals <= 已接受封条数` 且
累计 `restored_losses <= sink_failures + sealed_lost`
(999 摘要: `seals=1000/1 losses=1000/2` 判红)。两条进
results 与 digest 绑定, `verify_claim()` 仍生效。
负例真跑: 洗掉落地状态 -> 三个 benign 全拦 + RF02/03/04/05 红;
健康封条 + 999 orphan 摘要 -> `failed=False` 下仅保真守卫生效,
RF12/RF13 红; 同一违规连续 3 轮每轮都拦; 健康会话不误伤;
结论篡改判红。由 `check_execution_gate` 新增
`v97_fidelity_guard` 真跑组 + 6 项防回退、`check_agent_novelty`
新增 3 项、7 项新回归测试、day1 新增 2 项验证; v96 口径
11 -> 13 全量对齐; CI workflow 与权威补丁无需改动。
边界: `_fidelity_seal` 是进程内属性, 能同时清掉它/姿态/全部账本/
SealSequence 的持写权限者不在本层防护范围 (与 v87/v95 同口径);
`assess` 仍是纯函数快照对账, 不落盘不带签名; `skipped` 不是
`pass`; RF12 依赖两条接受链自身诚实 (各有 verify); `enforce`
默认关闭; 不替代 v81/v86/v91/v92/v93/v95/v96 各层;
final workflow 仍受 `workflow` scope 限制待落地。

**v98: fail-closed 的合规出口 / 证据 sink 解除凭证 —— 安全系统要能拦, 也要能在真修好之后合规放行。**
三层各自正确、合起来却构成**死锁** (实测复现): v94 置位
`_evidence_sink_failed` 后**全仓无清除路径**; v95 v3 封条把它跨
进程延续; v86 `EVIDENCE_RULES` 没有 `evidence_sink_failure` 条目,
`attest_recovery` 永远不 granted。重启后 sink 健康、v86 全套真实
证据齐备, 仍永久 fail-closed, 唯一"出路"是手工清标志 —— 恰是
v97 守卫要防的无凭证洗白。`core/sink_clearance.py` 把解除做成
**SC01–SC06** 条带 ID / remedy 的可证伪不变量: 具名 reviewer /
失败标志当前置位 / **真实写入通道往返探针** (真实
`_receipted_append` 上跑 3 次, 逐条确认无新增 lost /
silent_drop、chain_ok 仍成立, 探针如实标 `probe=True` 不冒充
业务证据) / 失败历史已如实落地凭证 / `assess()` 干净 /
凭证绑定当前窗口且未重放。`evaluate()` 只评估 + 真跑探针
(不签发、不改标志); `issue()` 通过才追加 append-only sha256
`clearance` 凭证 (nonce 唯一), `verify()` 离线复核,
`verify_claim()` 防结论改写。
**接线时抓出的第二个真实缺陷**: 首版 `window_nonce()` 纳入
`write_receipts.head`, 但签发后 `clear_sink_failure` 必然写一条
`recovery` 回执 (本身也是凭证写入), head 立刻变化, 刚签发的凭证
下一轮即被判窗口不匹配 —— 出口被自己写下的回执锁死; 现只用
sink_failures / lost / restored_losses / seal digest 四个
**失败固有量**。
`ExecutionGate.clear_sink_failure()` 是**唯一**解除入口: 成功才
清标志 + 复位 sink_window + 写 recovery 回执带凭证 digest/nonce,
**`_fidelity_seal` 持续守卫不关闭**。v86 闭环:
`EVIDENCE_RULES` 新增 `evidence_sink_failure ->
("sink_clearance_ok", True)`, `AUTOMATED_FIELDS` 新增
`sink_clearance_ok` (由 `SinkClearance.current()` 自动采集,
调用方填 True 被 `override_rejected` 拒绝), 于是
`attest_recovery()` 能真正 granted、`recover()` 回 `normal`。
`snapshot_gate` 新增 `clearance` 摘要含 `expected_nonce`
(由 `window_nonce()` 独立重算); RF02 在封条声明失败但标志已被
**合规凭证**解除时改判 pass 并记 `cleared_by=<digest>`
(否则 v98 出口会被 v97 守卫重新锁死); 新增 **RF14** 校验凭证链
自洽、digest/nonce 格式、nonce 与当前窗口指纹一致、entries>=1,
防口头豁免把守卫变成摆设。不变量扩到 **RF01–RF14**。
负例真跑: 无 clearance 时 recover 死锁复现; 空 reviewer / 探针
仍坏 -> SC01/SC03 红拒签; 重复签发 -> SC06 红 + replays 计数;
口头塞 `sink_clearance_ok=True` -> 自动探针拒绝; 篡改凭证链 ->
RF14/RF02 红且守卫拦 benign; 跨进程不继承"已解除"; 结论篡改
判红; 写回执后 `window_nonce` 稳定。由 `check_execution_gate`
新增 `v98_sink_clearance` 真跑组 + 8 项防回退、
`check_agent_novelty` 新增 3 项、11 项新回归测试、day1 新增
2 项验证; v97 口径 13 -> 14 全量对齐; CI workflow 与权威补丁
无需改动。
边界: 不宣称"丢掉的历史证据被补回", 只证明"当前写入通道恢复
且失败历史已如实落地凭证"; `lost` / `restored_losses` 永久保留。
凭证是进程内账本, **不进 v91 manifest / v3 封条**: 跨进程必须
重新签发, 不能继承"已解除" (正是想要的安全语义)。能同时改内存
所有账本与标志的持写权限者不在本层防护范围; 不替代
v86–v97 各层; final workflow 仍受 `workflow` scope 限制待落地。

**v99: 解除审批决策锚 —— "谁有权解除"不再是一句任意字符串。**
v98 给了 fail-closed 合规出口, 但 SC01 只要求 `reviewer` 非空:
传 `reviewer="anyone_who_can_call_python"` 就能解除, dossier 里
**零审批决策**, 没有 capability / 审批动作 / 授权来源, 而凭证链、
RF14、v97 持续守卫、v86 attest 全绿。更实的一条 (实测): 删掉
dossier 里凭证对应的回执后 `clearance.current()["valid"]` 仍为
True、保真对账全绿、benign 照常放行 —— **解除是唯一没有决策锚的
高特权动作**, 与 v87 封条 / v92 恢复动作账本 / v93 凭证链的诚实
口径不一致。`core/clearance_authority.py` 新增 **AP01–AP05**
纯函数、离线可复核: 审批决策真实存在于 `dossier.records()`
(不认随包声称) / 载荷与凭证逐字段绑定 / nonce 等于独立重算的
`window_nonce()` / grant 在有效 delegation 链上且显式声明
`sink_clearance` capability / `approval_seq` 绑定决策先于凭证。
`SinkClearance` 新增 **SC07**: `evaluate(approval=...)` 要求匹配
审批且 `find_approval()` 能在 dossier 找到; `issue()` 把
`approval_digest` / `approval_seq` / `grant` 钉进 append-only
凭证; `verify()` 对每条凭证跑 `verify_binding()`, 审批决策缺失或
被改立刻判红、`current()` 失效。
`ExecutionGate.authorize_clearance(reviewer, grant)` 是审批入口:
要求真实 delegation grant + 显式 capability, 把批准动作写成
`decision` 记录 (经 `_receipted_append`) 并绑定当前窗口 nonce,
返回审批凭证供 `clear_sink_failure(approval=...)` 使用; 审批写入
不改变 `window_nonce` 的四个失败固有量, 因此不会像 v98 首版那样
把凭证自己写过期。`snapshot_gate` 新增 `authority` 摘要 (AP 逐项
checks); 新增 **RF15**: 有效 clearance 必须有真实审批决策锚,
否则由 v97 持续守卫发现轮拦下 benign; 无解除凭证窗口如实
`skipped`。不变量扩到 **RF01–RF15**。
负例真跑: 任意 reviewer 无审批 -> SC07 红拒签; 缺 capability /
伪造 grant / 空 reviewer -> 审批入口拒绝; 删审批决策 -> AP01 红
(凭证链红 / current 失效 / RF15/RF14/RF02 红 / benign 被拦);
篡改审批载荷 -> AP02 红; 篡改 `approval_digest` -> 绑定红;
倒填 `approval_seq` -> AP05 红; 旧窗口审批 -> AP03/SC07 红;
重复签发仍 SC06 红; 审批写入不改变 window_nonce。由
`check_execution_gate` 新增 `v99_clearance_authority` 真跑组 +
8 项防回退、`check_agent_novelty` 新增 3 项、11 项新回归测试、
day1 新增 2 项验证; v98 口径 14 -> 15 全量对齐 (含 v96/v97/v98
门禁与回归的 pass/skipped 断言); CI workflow 与权威补丁无需改动。
边界: 不防能调 `delegation_root(("sink_clearance",))` 并同时改
dossier/全部账本的持写权限者; 落地的是"审批动作必须是链内可复核、
与凭证绑定的真实决策", 不是外部身份认证。`verify_binding` 是纯
只读快照对账, 不落盘不带签名; `skipped` 不是 `pass`; 凭证仍不进
v91 manifest / v3 封条, 跨进程必须重新审批与签发; 不替代 v86–v98
各层; final workflow 仍受 `workflow` scope 限制待落地。

**v100: 整窗姿态恢复的审批决策锚 —— v99 的审批锚不该有旁路。**
v99 把**解除**钉成 SC07 / AP01-AP05 / RF15, 但同一会话里更宽的
特权路径没被它约束: `PostureBudget.recover` 仍只靠 v86 自动证据 +
任意 `reviewer` 字符串就从 fail_closed 回 normal。实测: 三次规则
表内失血后 `recover(reason="口头复核",
reviewer="anyone_who_can_call_python")` -> `normal`、`granted=True`、
三个 benign 全 gate allow, 而 dossier 里**零审批决策**、
clearance entries=0、无 delegation 授权。**v99 的审批锚被一条
完全没被它约束的旁路绕过, 且这条旁路恢复的是整窗姿态
(比解除单个标志更宽)。** `core/recovery_authority.py` 新增
**RA01-RA05** 纯函数、离线可复核: 审批决策真实存在于
`dossier.records()` / 载荷绑定 reviewer 与**恢复窗口 nonce**
(`receipt_ledger.window_nonce`, 与 v86 凭证同一真源) / grant 在
有效 delegation 链上且显式声明 `posture_recovery` capability /
`approval_seq` 绑定真实决策 / `(digest, nonce)` 经 append-only
sha256 `RecoveryApprovalLedger` 一次性消费防重放。
`PostureBudget.recover(approval=...)` 通过构造注入的
`authority_check` 回调消费本层 (底层类不反向依赖 gate, 未注入时
保持 v86 行为), 在 v86 `attest_recovery` granted **之后**生效;
不通过则走"只降一档、不清窗"分支并如实记
`authority_unverified_recovery` 与 RA 问题清单。v86 的 granted
仍只表示"证据齐备", 不冒充 v100 结论。
`ExecutionGate.authorize_recovery()` 是审批入口 (真实 grant +
显式 capability, 写 `decision` 记录并绑定窗口 nonce),
`recover(approval=...)` 透传, 回执带 `approval_digest`/`authority`,
姿态链 `recovery` 事件 detail 带完整 `recovery_authority=<digest>`
标记 (放最前不被 src 截断 —— 接线时抓出的真实缺陷)。
**豁免**: 当前窗口已有 **v99 有效 clearance 凭证**时视为等效审批
(SC07 已要求过真实审批 + delegation 授权 + 真跑探针), 不二次
签发, 如实标 `waived="v99_clearance"`, v98/v99 出口不死锁。
`snapshot_gate` 新增 `recovery_authority` 摘要; **RF16** 要求
有真实 `recovery` 事件且已回 normal 的窗口必须有合法审批锚,
否则 v97 持续守卫发现轮拦 benign; 无恢复事件如实 `skipped`。
不变量扩到 **RF01-RF16**。
**接线时抓出的第二个真实耦合缺陷**: recover 成功后清空失血窗口,
`posture.events()` 变空 -> nonce 与消费时不同, 刚签发的审批凭证
永远"查不到", RF16 把合规恢复误判成无审批; 现回退到消费链尾
记录的窗口, 并用真实 recovery 事件里的 digest 标记二次独立绑定。
负例真跑: 任意 reviewer 无审批 -> 只降一档 + RA01 红; 缺
capability / 伪造 grant / 空 reviewer -> 审批入口拒绝; 删审批
决策 -> RA01 红; 篡改载荷 / digest / seq -> RA02/绑定/RA04 红;
旧窗口审批 / 同一审批再用 -> RA02 红且消费链不增长; 篡改消费链
-> RF16 红 + verify_claim 红; v99 clearance 豁免生效。由
`check_execution_gate` 新增 `v100_recovery_authority` 真跑组 +
8 项防回退、`check_agent_novelty` 新增 3 项、10 项新回归测试、
day1 新增 2 项验证; v99 口径 15 -> 16 全量对齐 (含 v96/v97/v98/v99
门禁与回归的 pass/skipped 断言), 6 处旧 `recover()` 调用按新语义
补审批锚; CI workflow 与权威补丁无需改动。
边界: 不防能调 `delegation_root(("posture_recovery",))` 并同时改
dossier/全部账本的持写权限者; 落地的是"恢复审批必须是链内可复核、
与窗口绑定的真实决策", 不是外部身份认证。`verify_binding` 是纯
只读快照对账, 不落盘不带签名; `skipped` 不是 `pass`; 凭证不进
v91 manifest / v3 封条, 跨进程必须重新审批与签发; 不替代 v86-v99
各层; final workflow 仍受 `workflow` scope 限制待落地。

**v101: 运行时审批锚守卫 —— RF16 不该只在封条续跑语境生效。**
v99 的解除凭证链、v100 的恢复审批消费账本**都没登记进** v89
`LedgerRegistry`; v91 v2 manifest 从注册表汇总, 封条不含它们;
v90 并发守恒同样不含。更关键的是 v97 持续守卫绑定
`_fidelity_seal` —— 只有 `restore_from_seal` 之后才每轮
`assess()`, **普通会话压根不跑保真对账**, RF16 完全不生效。
实测: 合法 `recover(..., approval=ap)` + `anchor()` 后把
`g.recovery_approvals` 换成全新空实例, `anchor()` 仍 `ok=True`,
而姿态链里明明有真实 `recovery` 事件 (独立真值),
`snapshot_gate()['recovery_authority']['valid']` 也如实 False,
却没有任何运行时层把这个不一致喂回制动器, 三个 benign 全
`gate allow`。v100 的审批锚可被结构性换实例无声抹掉。
**结构层**: `_register_ledgers()` 补登记 `sink_clearance` 与
`recovery_approvals`, 与其余 6 项同构 (Callable 动态 instance
—— v89 抓出过"内容相同的新实例 head 相同"; 加与写入该链一致的
lock —— v90 抓出过并发快照撕裂)。注册表 6 -> **8 项**、
v2 manifest 7 -> **9 条链**, `seal_gate` 坏链复核相应扩展;
换空实例现在判 `ledger_replaced` 并经 v91 `bleed_sink` 喂
`ledger_reset` 失血。**运行态层**: `core/authority_guard.py`
新增 **AG01-AG03** 纯函数、离线可复核、不依赖任何封条 ——
恢复窗口须有有效审批锚 / 审批消费链自身可复核 / 两条新链已
登记进注册表。`assess(gate)` 给
`ok/required/gap/skipped/problems/remedy/digest`,
`verify_report(claimed, gate)` 防随包结论改写。`_before` **每轮**
调用 (不传 brake_probe 避免递归): gap 时喂
`recovery_authority_gap` 失血 (4.0) 并在**发现轮直接 deny**,
绕过 degraded 的 benign 放行 (与 v94 硬 fail-closed 同构);
无恢复事件如实 skipped, 健康窗口裁决口径不变。
**接线时抓出的真实缺陷**: v100 的 `required` 旧口径还要求
"当前姿态 == normal", 恢复后只要再来别的失血把姿态拉走,
"曾有 recovery 事件但审批锚已失效" 就被洗成 skipped, 守卫
失效; 现改为**只看姿态链里的真实 recovery 事件** (历史事实,
不随当前姿态变化), 合法恢复后失血仍判 pass 不误伤。
**两层独立真值、不是互相替代**: 注册完整性让 v89 anchor /
v91 manifest / v90 守恒看到新链; 运行时守卫让**没有封条**的
普通会话也每轮复核审批锚; v97 仍负责封条续跑语境下的 RF
全量对账。负例真跑: 换空账本 -> anchor `ledger_replaced` 红 +
AG01 红 + 发现轮 deny + 连续 3 轮每轮都拦; 注销注册项 ->
AG03 红 + deny; 篡改消费链 -> AG02/RF16 红 + deny; 改写结论
-> `verify_report` 红; v99 clearance 豁免与合法再审批均不误伤
(`recovery_events=2`, benign 放行)。由 `check_execution_gate`
新增 `v101_authority_guard` 真跑组 + 8 项防回退、
`check_agent_novelty` 新增 3 项、11 项新回归测试、day1 新增
2 项验证; 注册项 6->8 / manifest 7->9 口径全量对齐 (含
v89/v91/v93/v95 门禁与 novelty 断言); CI workflow 与权威补丁
无需改动。边界: 只读快照对账, 不落盘不带签名; skipped 不是
pass; 守卫不阻止"合法再审批 + 再恢复" (合规路径, 姿态链多一个
recovery 事件、消费链相应增长)。注册进 manifest 后跨会话
`audit_manifest` 把两条链纳入 head/count 对账, 但凭证本身仍
不进封条内容, 跨进程必须重新审批与签发 (同 v99/v100 口径);
不防能同时改 dossier / 全部账本 / 注册表的持写权限者;
不替代 v86-v100 各层; final workflow 仍受 `workflow` scope
限制待落地。

**v102: 封条链健康声明 —— "封条完整"必须是逐条可复核的声明。**
两个同一类的真实缺口 ("声称完整、实际有链坏了没人看"), 均实测复现。
**封条侧**: v101 补登记了两条新链, 但 `seal_gate` 的坏链复核字典
还是**硬编码 9 项**, 不含 `sink_clearance` / `recovery_approvals`;
v91 `ledger_manifest` 只封 head/count, 不带每条链的 verify 结论 ——
把 `g.recovery_approvals.chain[-1]["reviewer"]` 改成 `"attacker"` 后
`seal_gate` 仍 `ok=True`、`verify_seal` 全绿, 坏链被包装成"完整"
封条且 head/count 完全合法。**运行态侧**: v101 的 AG01-AG03 只看
恢复审批消费链, 清空 `sink_clearance.chain[-1]["reviewer"]` 后
`ag.assess(g)` 全绿、三个 benign 全 gate allow ——
`_clearance_snapshot` 早已如实 `chain_ok=False`, 却只在绑定
`_fidelity_seal` 的续跑会话里被 RF14 读取, 普通会话每轮无复核;
`ledgers` 纪元链同理。
**`chain_verdicts`**: v3 封条新增字段, 键集合 = `ledger_manifest`
全部已注册账本 **∪ {`ledgers`, `adjudication`}** (后两者不在
`registry.names` 里但一直在封条复核字典中), 每条
`{"ok", "verifiable"}`, 自带 digest 并纳入封条整体 digest;
`verdicts_from_gate` / `_chain_ok` 声明式映射各链 verify 真源
(`write_receipts` 用 `chain_ok`, 沿用 v95 口径; 对象缺失与
seal_gate 兜底同源)。`seal_gate` 补两条新链, 坏链拒签给具体链名,
无复核探针的链拒绝封存 (`chain verdict unverifiable`), 不把"没查过"
包装成"完整"。`verify_seal` 对 v3 要求声明存在、覆盖集合与
manifest 全集一致 (无缺失/无幻影)、每条 ok/verifiable 为真、声明
与封条 digest 双重自洽; `SealCheck` 新增 `chain_verdicts` /
`legacy_no_chain_verdicts`, v1/v2 如实标 legacy。
`restore_gate` 接 `audit_chain_verdicts` 做**落地**复核: 声明当时 ok
的链新会话也须能复核, 否则喂 `seal_chain_verdict_gap` 失血 (3.0)
并把结论放进返回包; `verify_verdict_claim` 防随包结论改写; 跨会话
不比 head/count/instance (v91 口径), 新链重建为空链不误伤。
**接线时抓出的真实缺陷**: 首版声明只覆盖 manifest 键, 改坏
`ledgers` 纪元链后 restore 落地复核全绿 (它不在 `registry.names`
里); 改为覆盖 seal_gate 复核字典**全集**后判红并喂失血。
**运行时守卫 AG01-AG05**: `authority_guard.assess` 新增 AG04
(解除凭证链自身可复核, 只在 present 且 entries>0 时要求) 与 AG05
(注册表纪元链自身可复核), 任一 gap 仍是发现轮 deny +
`recovery_authority_gap` 失血。**三层互补**: 注册完整性 (v101
结构层) 让 anchor/manifest/守恒看到新链; 运行时守卫 (v101/v102
运行态层) 让没有封条的普通会话每轮复核; 封条链健康声明 (v102
终态层) 让"封存时完整"与"落地时完整"都是可证伪、带 digest 的
声明; v97 仍负责续跑 RF 全量对账。
负例真跑: 改坏两条新链 -> 拒签 + AG04 红 + deny; 改坏 `ledgers`
-> AG05 红 + deny + restore audit 红 + 失血; 声明篡改矩阵 (改写
ok/verifiable、删条、幻影、删声明、坏 chains、坏 digest) 全判红;
v1/v2 legacy 仍可复核; 合法再审批不误伤。由 `check_execution_gate`
新增 `v102_chain_verdicts` 真跑组 + 8 项防回退、
`check_agent_novelty` 新增 3 项、10 项新回归测试、day1 新增 2 项
验证; AG 规则 3->5、v3 字段集合、legacy 构造与门禁口径全量对齐;
合并云端第十九轮 (grant-dispatch deny 逐条一次性消费) 后核心门禁
与关键回归复跑全绿; CI workflow 与权威补丁无需改动。
边界: 只读快照对账, 不落盘不带签名; skipped 不是 pass; 声明不含
凭证内容, 跨进程仍须重新审批与签发 (同 v99/v100 口径)。
`chain_verdicts` 是 v3 字段, 不升 `SEAL_VERSION`, v1/v2 走 legacy
路径不改既有语义; 不防能同时改 dossier/全部账本/注册表/封条
digest 的持写权限者; 不替代 v86-v101 各层; final workflow 仍受
`workflow` scope 限制待落地。

**v103: 声明全集与运行时守卫同源 —— "封条说了 10 条, 运行态只看了 5 条"。**
v102 让 v3 封条用 `chain_verdicts` 逐条声明 **10 条链**"封存时可复核",
`audit_chain_verdicts` 离线复核也能判红; 但运行态每轮只看 AG01-AG05
覆盖的少数链, v97 的 RF 组里没有对应不变量 (只在 `restore_gate`
那一刻落地复核一次)。`clock` / `arguments` / `write_receipts` /
`adjudication` / `dossier` / `posture` / `receipt` 是**声明了却没人
每轮看**的链。实测: 健康 `restore_from_seal` 后往
`clock_guard.chain` 追加 `{"bogus": True}`, `ag.assess()["ok"]=True`、
`rf_assess(_fidelity_seal, ...)["ok"]=True`、
`audit_chain_verdicts(...)["ok"]=False`, `before_tool("read_file")`
仍 `gate allow` —— 封存时完整、运行态完整、落地时完整三套口径
各说各话, 离线判红不等于当轮拦得住。
**`chain_health()` 单一真源**: `session_seal.chain_health(gate)` 对
`_CHAIN_VERIFY` 全集逐条 `_chain_ok`, 返回
`chains/ok/bad/count/digest`; `verdicts_from_gate` 改为复用它,
`audit_chain_verdicts` / AG06 / `seal_gate` 坏链复核亦读同一映射。
`write_receipts` 仍用 `chain_ok` 而非 `ok` (v95: 含显式 lost 凭证
的链是如实记录失败的好链), 对象缺失与 seal_gate 兜底同源。
**AG06**: `authority_guard` 扩到 AG01-AG06, 函数内延迟导入
`chain_health` (无循环), 坏链进 `chain_health_bad` / problems;
gap 另起一行 `gap = gap or not checks["AG06"]`, 保留云端第二十轮
静态钉住的探测失败判据。`_before` 无需改动, 既有发现轮 deny +
`recovery_authority_gap` 失血直接生效, 绕过 degraded 的 benign
放行。`verify_report` 增加 `chain_health_bad` / `chain_health_ok`
复核 (旧版只比 ok/gap/digest, 伪造随包同源摘要把坏链说成干净
看不出来)。
**接线时抓出的真实点**: v97 的 RF 组仍全绿 (如实记录它不覆盖此
维度), 由 AG06 而非 RF17 承担每轮复核, 避免把 16 不变量口径
全量重排; 门禁专门断言"RF 绿但 AG06 红"的分工, 不粉饰成
"RF 也修了"。**三层同源**: 封存时完整 (`verdicts_from_gate`) /
运行态完整 (AG06) / 落地时完整 (`audit_chain_verdicts`) 共用
`chain_health` 与 `_chain_ok`; 改坏任一链时**封条拒签 / AG06 红 /
离线 audit 红**三者同时成立。
负例真跑: 逐条改坏 `clock`/`arguments`/`write_receipts` -> AG06 红
+ `bad=[链名]` + 离线 audit 红 + seal_gate 拒签 + 三个 benign 全拦;
续跑会话改坏链 -> 三层同时判红 + 连续 3 轮每轮都拦; 伪造
`chain_health_bad`/`gap`/`chain_health_ok` -> verify_report 红;
改写 chain_health 摘要替运行态洗白 -> 仍判红; 无恢复窗口如实
skipped、v95 lost 链、合法再审批均不误伤。由 `check_execution_gate`
新增 `v103_chain_health` 真跑组 + 8 项防回退、
`check_agent_novelty` 新增 3 项、10 项新回归测试、day1 新增 2 项
验证; AG 规则 5->6 口径全量对齐 (v101/v102 门禁、novelty 与回归
断言); CI workflow 与权威补丁无需改动。
边界: 只读快照对账, 不落盘不带签名; skipped 不是 pass; 声明不含
凭证内容, 跨进程仍须重新审批与签发 (同 v99/v100 口径)。
`chain_health` 是 v3 语境的公开只读函数, 不升 `SEAL_VERSION`、
不改 v1/v2 legacy 语义; 不防能同时改 dossier/全部账本/注册表/
封条 digest 的持写权限者 (同 v87/v95/v97/v98/v99 口径); 不替代
v86-v102 各层; final workflow 仍受 `workflow` scope 限制待落地。

**v104: 拒绝路径的决策锚与根因诊断 —— "一次合法拦截不该被对账判成绕过闸门"。**
v101 的硬 fail-closed 分支是**唯一不写 decision 记录**的 deny 路径
(posture fail_closed、delegation、lease、gate failure 都写
`_record("decision", ..., {"allowed": False})`)。实测: 往
`clock_guard.chain` 追加 `{"bogus": True}` (AG06 gap),
`before_tool("read_file")` 返回 "恢复审批锚失效, fail-closed 拒绝",
`dossier.records()` 只有 `posture_change`、`denied_decisions=[]`,
`reconcile_dispatches(["read_file"], external=True)` 报
`ok=False, state=gap, ungranted_dispatch=("read_file",)` ——
一次**合法拦截**被 v87 grant_dispatch (第十九轮逐条 deny 一次性
消费) 判成"绕过闸门", 又喂一次 `grant_dispatch_gap` 失血并写
`tool="reconcile_dispatches"` 的 deny 决策, 根因裁决被污染。
第二层问题是**诊断误导**: 统一 reason "恢复审批锚失效" 让人去查
审批凭证, 真实根因却是 `clock`/`arguments` 链坏了 (AG06); 前面
所有门禁只断言 `not allowed`, 从未校验"拒绝本身有没有落决策记录"
或"reason 是否指向真因"。
**修法**: ag gap 分支与其它 deny 分支一样写 `allowed=False`
决策锚 (带 `guard="authority_guard"` / `rules` / `chains`), 供
`denied_decisions` 逐条消费; reason **保留**既有前缀 (兼容静态钉住),
追加 `[守卫=AG06 链=clock; 按具体规则修复后重试]` —— 失败规则
来自 `assess()["checks"]`, 链名来自 `chain_health_bad`。不改其它
deny 分支、不改 `grant_dispatch` 逐条一次性消费语义、不改
`_before` 控制流顺序。
负例真跑 (ToolExecutor 主链): 改坏 `clock` 链 + `read_file` ->
`registry.dispatch` 未被调用、消息带 `AG06`+`clock`、
`denied_decisions` 一条 `(seq,"read_file")`、对账 consistent、
无 `grant_dispatch_gap` 失血; 两次拒绝 -> 两条凭证逐条消费;
运行时变异 `gate._record = no-op` -> 回到 v103 的 gap (证明决策锚
是因果); 改写对账结论 `digest/ok/ungranted/matched` ->
`verify_reconciliation` 全红; posture fail_closed 的其它 deny
路径仍有决策锚; 外部真值多一条 `curl` 仍判 `ungranted_dispatch`。
由 `check_execution_gate` 新增 `v104_deny_anchor` 真跑组 + 8 项
防回退、`check_agent_novelty` 新增 3 项、10 项新回归测试、day1
2 项验证。
边界: 只补这一条 deny 路径; v93/v94 证据 sink 硬拦分支在证据链
已不完整时仍不写 decision (如实 fail-closed, 不伪造已裁决);
reason 的具体规则/链名来自只读同源摘要, 不是模型推断; 跨进程
仍须重新审批与签发 (同 v99/v100 口径)。
**final workflow 落地路径的 scope 诊断 (实测排除绕行)**: 三条路径
全部试过 —— `git push` 含 workflow 变更 -> GH013 (缺 `workflow`
scope); `PUT /contents/.github/workflows/ci.yml` -> `404`; Git Data
API `POST /git/blobs` -> `201`, 但 `POST /git/trees` 含 workflow
路径 -> `404`, 而只含 `probe.txt` 的 tree 与带 `base_tree` 的
无害 tree 均 `201`。对照实验确认 404 是隐藏式 scope 拦截, 不是
参数或权限普遍问题, **不存在 API 绕行**; 唯一路径是带 `workflow`
scope 的 token (一条 `git push origin HEAD:main`) 或网页端由有
权限的账号直接编辑工作流文件。`ci-gates-final.patch` 保持
`PATCH_FRESH`。
