# 文档索引

根目录只保留**对外入口**文档；本目录收录按主题整理的说明与历史归档。
本索引由 `scripts/check_doc_inventory.py --check` 守护：对 `docs/` 下每份
`.md` 零遗漏、相对链接零失效，生成清单 `DOC_INVENTORY.md` 与现场一致。

## 上手

| 文档 | 用途 |
|---|---|
| [QUICKSTART.md](QUICKSTART.md) | 三步上手、决策树、常见问题 |
| [API_ENDPOINTS.md](API_ENDPOINTS.md) | Web API 端点清单（由契约脚本生成，勿手改） |
| [API_FREEZE.md](API_FREEZE.md) | 公共契约冻结范围与 deprecation 流程 |
| [NAMING.md](NAMING.md) | 旧名 → 现名权威映射表（命令 / 包名 / 配置目录 / 仓库） |
| [effects.md](effects.md) | 按后果判定的效应层 |
| [DOC_ALIGNMENT.md](DOC_ALIGNMENT.md) | **文档 ↔ 代码对齐报告**（由 `scripts/check_doc_alignment.py --emit` 生成） |
| [pytest-baseline-gate.md](pytest-baseline-gate.md) | **pytest 单调基线门禁**：棘轮判据、历史债真值与「绿≠零债」边界 |
| [wallclock-assertion-inventory.md](wallclock-assertion-inventory.md) | **绝对墙钟断言清单**：AST 登记、flaky 风险分类与同机比值判据准则（由脚本生成，勿手改） |
| [DOC_ALIGNMENT_FIXES.md](DOC_ALIGNMENT_FIXES.md) | 全量 MD 文档盘点与对齐修正记录（史料，含旧值，不判红） |
| [DOC_INVENTORY.md](DOC_INVENTORY.md) | **全仓文档清单**（由 `scripts/check_doc_inventory.py --emit` 生成，勿手改） |
| [WEB_FRONTEND_FIXES.md](WEB_FRONTEND_FIXES.md) | 官方默认 Web 前端窄屏视口撑破与未定义变量修复（与预览原型分开） |
| [preview/](preview/README.md) | 可选 Web 工作台预览前端与新增子系统说明（含 [TEAM_SANDBOX.md](preview/TEAM_SANDBOX.md)、[OFFICE.md](preview/OFFICE.md)、[UI_REVIEW.md](preview/UI_REVIEW.md)） |
| [kernel-guard.md](kernel-guard.md) | L4 内核强制层：namespaces / seccomp-bpf / Landlock / caps 与逐层自检 |
| [fused-sandbox.md](fused-sandbox.md) | Claude Code × Codex 融合内核沙箱：双轴编译、密钥遮蔽、审计闭环与逃逸对抗矩阵 |
| [parity-sandbox.md](parity-sandbox.md) | OS 沙箱对标矩阵：与 Claude Code / Codex 的逐项状态与剩余差距路线图 |
| [skills-split.md](skills-split.md) | 内置技能拆分：系统必要提示词与运行时引擎保留清单、95 个可选技能迁入独立仓库的依据 |
| [depth-hardening.md](depth-hardening.md) | 从广度到深度：浅层实现 AST 诊断口径、OTLP 重放 / 本地模型旁听 / CDP 导航历史三处真实实现与证据 |
| [perf-cold-start.md](perf-cold-start.md) | 冷启动/加载性能：2.65s→0.33s（`--version`）的导入链优化、静态命令注册表、`--version` 极速通道、共享 parser 与防退化门禁 |
| [hardening-guide-round.md](hardening-guide-round.md) | 技术性错误清单 → 本轮完善对照：出厂默认禁网、版本/历史/命名口径、BLE001 预算门禁，及明确未做项与原因 |
| [data-drive-storage.md](data-drive-storage.md) | 数据盘专用目录（下载/工作区）、一键与自动清理、系统盘隐私边界 |
| [first-run-security-setup.md](first-run-security-setup.md) | 首次启动/升级安全姿态自选、全平台 OS 强制探测、零编译方案 |
| [child-egress-guard.md](child-egress-guard.md) | 子进程 OS 级出网强制（bwrap netns / Seatbelt）、A/B 对照证据与诚实边界 |
| [regret-pill.md](regret-pill.md) | **后悔药**：命令级文件前像快照 / 原子还原 / 漂移检测 / EXTERNALLY_IRREVERSIBLE 边界与补偿 |
| [whole-process-sandbox.md](whole-process-sandbox.md) | **整进程 OS 边界**：bwrap mount/pid/ipc/uts ns 与 Seatbelt 重执行主解释器、A/B 证据、网络面诚实边界与变异门禁 |
| [subprocess_guard.md](subprocess_guard.md) | 子进程出网强制层覆盖门禁：接线校验、低层出口冻结白名单与 subprocess 出口覆盖量化（由脚本生成，勿手改） |
| [public-posture.md](public-posture.md) | 对外姿态声明门禁：出厂默认值与十语种 README / CHANGELOG / CI 注释双向漂移校验（由脚本生成，勿手改） |
| [shell_true_whitelist.md](shell_true_whitelist.md) | `shell=True` 白名单公开说明（由脚本生成，勿手改） |
| [capability_wiring.md](capability_wiring.md) | Agent 工具面能力接线对照表（由脚本生成，勿手改） |
| [intent-effect-contract.md](intent-effect-contract.md) | **意图-效果契约 (IEC)**：第 5 层差分裁决、越界自动收回、可离线复核的决策证据包 |
| [agent-novelty.md](agent-novelty.md) | **Agent 独特能力层 (v61)**：能力租约衰减 / 委托链单调收窄 / 批准前反事实彩排 / 姿态降级预算 |
| [execution-gate.md](execution-gate.md) | **执行决策闸门 (v62)**：把独特能力层真正接进 ToolExecutor 主链 + 会话决策证明包的时序因果复核 |
| [runtime-bridge.md](runtime-bridge.md) | **运行姿态信号桥 (v63)**：真实审计失败/隔离降级自动收紧执行边界 + 云端 CI 类型债归零 |
| [cua-experience.md](cua-experience.md) | **CUA 体验闭环 (v75)**：运行结果卡 / 可执行恢复手册 / 卡住自诊断 / 可续跑检查点 |

## 对标矩阵 / 差距分析

| 文档 | 用途 |
|---|---|
| [parity/HEXAGON_PARITY.md](parity/HEXAGON_PARITY.md) | **六边形融合矩阵**：Hermes / OpenCode / Codex 最新版锚点、六面判据、真补超越点与等价融合边界 |
| [parity/CLAUDE_PARITY.md](parity/CLAUDE_PARITY.md) | 青小团 × Claude Code v2.1.319：全模块超越计划 |
| [parity/CAPABILITY-MATRIX.md](parity/CAPABILITY-MATRIX.md) | 青小团 × Claude Code 核心能力对照矩阵 |
| [parity/TUI_PARITY.md](parity/TUI_PARITY.md) | TUI 与 OpenAI Codex CLI 的对齐矩阵 |
| [GAP-ANALYSIS-vs-ClaudeCode.md](GAP-ANALYSIS-vs-ClaudeCode.md) | Tuan-CLI ↔ Claude Code v2.1.289 能力差距分析 |

## 架构 / 路线 / 契约

| 文档 | 用途 |
|---|---|
| [ROADMAP.md](ROADMAP.md) | 发布路线图：从 0.5.0 到 1.0 |
| [AGENT-EVOLUTION-ROADMAP.md](AGENT-EVOLUTION-ROADMAP.md) | 最强多理念融合 Agent 系统完善路线图 |
| [API_FREEZE_REVIEW.md](API_FREEZE_REVIEW.md) | API 正式冻结 · 评审清单 |
| [TUAN-CHAT-NATIVE-ARCHITECTURE.md](TUAN-CHAT-NATIVE-ARCHITECTURE.md) | Tuan-Chat Native 架构（手机远程调度桌面 Agent-of-Agents） |
| [TUAN-DISPATCH-PROTOCOL.md](TUAN-DISPATCH-PROTOCOL.md) | Tuan Dispatch Protocol v1.0 |
| [ECS_STRONGBOX.md](ECS_STRONGBOX.md) | ECS 强隔离执行器（Strongbox） |
| [FAST-IO.md](FAST-IO.md) | 青小团文件读写极速化 |
| [modes_contract_20261023.md](modes_contract_20261023.md) | 五模式开发 · 共享接口契约 |
| [refactor_plan.md](refactor_plan.md) | 巨型文件拆分与单一真源同步 — 重构方案 |
| [quality_inventory.md](quality_inventory.md) | 生产代码占位与质量信号清单 |
| [b3xvi_replay_assessment.md](b3xvi_replay_assessment.md) | B3 XVI 备份分支重放评估（已核实 · 无需移植） |
| [command_consolidation_proposal.md](command_consolidation_proposal.md) | 顶级子命令精简提案（待决策 · 未实施） |
| [VIDEO_WORKBENCH.md](VIDEO_WORKBENCH.md) | **自研原生视频工作台**：六能力面 / 声明式编辑链 / 真容器核验 / 诚实边界（不套壳 ComfyUI） |
| [LOCAL-BACKEND.md](LOCAL-BACKEND.md) | 自研本地推理后端（ComfyUI 式，不依赖 ComfyUI）：模块分层 / ONNX Runtime / clean-room 实现 |

## 安全 / 沙箱 / 深度实现

| 文档 | 用途 |
|---|---|
| [threat_model.md](threat_model.md) | Tuan-CLI 威胁模型：P1/P2 攻击面现状 |
| [guard-inheritance.md](guard-inheritance.md) | 安全继承：子 agent 的每条命令都回 Tuan 审批 |
| [security-learning.md](security-learning.md) | 安全学习机 (Security Learner v2.3) |
| [security_remediation_20261118.md](security_remediation_20261118.md) | 安全审计修复报告 (2026-11-18) |
| [deep_integration_report.md](deep_integration_report.md) | 深度融入完整报告 — ZCode / Coze / CodeArts Agent → Tuan-CLI |
| [ecosystem_bridge.md](ecosystem_bridge.md) | 生态互操作层（Ecosystem Bridge） |
| [skill_distillation_guide.md](skill_distillation_guide.md) | 技能蒸馏闭环使用指南 (SkillDistiller Distill Loop) |

## Web 工作台预览子系统

| 文档 | 用途 |
|---|---|
| [preview/AGENT_SYSTEM.md](preview/AGENT_SYSTEM.md) | 协作空间：Agent 系统完善落地说明 |
| [preview/BACKENDS.md](preview/BACKENDS.md) | 全后端完善落地说明 |
| [preview/COMPLETION.md](preview/COMPLETION.md) | 交付收口：判红门禁与可执行装置 |
| [preview/ECS.md](preview/ECS.md) | 效应契约沙箱（ECS）落地说明 |
| [preview/FREEHAND.md](preview/FREEHAND.md) | 借鉴 FreeHand：模型可见面做减法，宿主强制面不减防 |
| [preview/OTHER_PLACES.md](preview/OTHER_PLACES.md) | 完善其他地方：组织层、Office 区域定位、原生适配器 |

## 标语 / 运行时事件

| 文档 | 用途 |
|---|---|
| [slogans/RUNTIME_SLOGANS.md](slogans/RUNTIME_SLOGANS.md) | 运行时标语（Spinner Verbs）与 TUI 缺陷修复 |
| [slogans/SLOGAN_MAPPING.md](slogans/SLOGAN_MAPPING.md) | 标语 ↔ 真实运行时事件：一一对应表 |

## 对外入口（十语种 README + 根级文档）

| 文档 | 用途 |
|---|---|
| [README.md](../README.md) | 英文主 README（对外权威） |
| [README_zh-CN.md](../README_zh-CN.md) | 简体中文 |
| [README_zh-GAT.md](../README_zh-GAT.md) | 繁體中文 |
| [README_ja.md](../README_ja.md) | 日本語 |
| [README_ko.md](../README_ko.md) | 한국어 |
| [README_de.md](../README_de.md) | Deutsch |
| [README_es.md](../README_es.md) | Español |
| [README_fr.md](../README_fr.md) | Français |
| [README_pt-BR.md](../README_pt-BR.md) | Português (Brasil) |
| [README_ru.md](../README_ru.md) | Русский |
| [ARCHITECTURE.md](../ARCHITECTURE.md) | 架构说明（中文） |
| [ARCHITECTURE_EN.md](../ARCHITECTURE_EN.md) | Architecture (EN) |
| [CHANGELOG.md](../CHANGELOG.md) | 功能演进记录 |
| [CODE_OF_CONDUCT.md](../CODE_OF_CONDUCT.md) | 行为准则 |
| [SECURITY.md](../SECURITY.md) | 安全子系统说明（架构 / 决策树 / 审计） |
| [SECURITY_EN.md](../SECURITY_EN.md) | Security subsystem (EN) |
| [TUAN.md](../TUAN.md) | 项目总纲 / AI 协作声明 |
| [VERSION_FAQ.md](../VERSION_FAQ.md) | 版本号常见问答 |
| [VERSION_POLICY.md](../VERSION_POLICY.md) | SemVer 版本政策 |

## 治理 / 可信度

| 文档 | 用途 |
|---|---|
| [../.github/SECURITY.md](../.github/SECURITY.md) | **漏洞报告政策**（渠道 / SLA / 范围） |
| [../SECURITY.md](../SECURITY.md) | 安全子系统说明（架构 / 决策树 / 审计） |
| [../CONTRIBUTING.md](../CONTRIBUTING.md) | 提交规范与 AI 辅助声明要求 |
| [../TODO-2026-12-08.md](../TODO-2026-12-08.md) | 一日整治清单 + 实跑核实记录 |
| [../PROVENANCE.md](../PROVENANCE.md) | Git 历史重建与署名说明 |
| [API_FREEZE.md](API_FREEZE.md) | 公共契约冻结范围、9 面快照与 deprecation 流程 |
| [API_ENDPOINTS.md](API_ENDPOINTS.md) | Web API 端点清单（契约脚本生成，勿手改） |
| [../NAMING_POLICY.md](../NAMING_POLICY.md) | **命名规范（必读 / 推送前必读）**：禁止字母+数字迭代名、精确豁免、推送闸门 |
| [../ENGINEERING_RECORD.md](../ENGINEERING_RECORD.md) | **工程执行档案**：结构收敛、可维护性与性能调度的完整执行记录 |
| [NAMING_MIGRATION.md](NAMING_MIGRATION.md) | 命名收敛映射档案（147 条旧名 → 现名 / 移除 / 豁免） |
| [MAINTENANCE.md](MAINTENANCE.md) | **可维护性手册**：目录职责、门禁矩阵、新增文件流程 |
| [PERFORMANCE_SCHEDULING.md](PERFORMANCE_SCHEDULING.md) | **性能需求与调度**：多线程 / GPU 加速 / RAM 深度优化契约 |

## TUI / Web 工作台整改记录

| 文档 | 内容 |
|---|---|
| [CLAUDE_TUI_INTEGRATION.md](CLAUDE_TUI_INTEGRATION.md) | Claude Code TUI 融入：操作逻辑 / 动画 / 模块化分区 |
| [HERMES_MOUSE_MAPPING.md](HERMES_MOUSE_MAPPING.md) | 键鼠映射替换为 Hermes Agent TUI 映射（行为契约移植） |
| [TUI_ICONS_AND_LAYOUT.md](TUI_ICONS_AND_LAYOUT.md) | TUI 布局 / 操作逻辑 / 动画 / 四类独立动态图标 |
| [TUI_ICONS_LIVE.md](TUI_ICONS_LIVE.md) | 四类纯色动态图标在 PowerShell / Linux Shell / macOS 终端独立运行 |
| [SECURITY_AUDIT_FIXES.md](SECURITY_AUDIT_FIXES.md) | 安全审计修复（红队验收缺口落地） |
| [WEB_UI_AUDIT_FIXES.md](WEB_UI_AUDIT_FIXES.md) | Web 工作台界面审计修复（截图硬清单、设计令牌冻结） |
| [preview/WEB_WORKBENCH_DSH_LAYOUT.md](preview/WEB_WORKBENCH_DSH_LAYOUT.md) | Web 工作台自有形态（撤销 dsh 对齐） |

## 归档（历史内容原样保留，不再维护）

| 文档 | 内容 |
|---|---|
| [CHANGELOG-archive.md](CHANGELOG-archive.md) | 0.3.3 及更早的 CHANGELOG |
| [CHANGELOG-archive-0.5.md](CHANGELOG-archive-0.5.md) | 0.3.4 ~ 0.5.2 的 CHANGELOG |
| [CHANGELOG-archive-web.md](CHANGELOG-archive-web.md) | Web 工作台迭代长篇（从 `[Unreleased]` 移入，原文保留） |
| [archive/](archive/) | 过程产物与构建基线（见下） |
| [archive/README.md](archive/README.md) | 过程产物归档说明 |
| [archive/cua/README.md](archive/cua/README.md) | CUA 史料单一归档区说明（只读保留、不新增同类） |
| [archive/ANDROID_ROADMAP.md](archive/ANDROID_ROADMAP.md) | Tuan-CLI Android 原生运行方案 |
| [archive/CAPABILITY-MATRIX.md](archive/CAPABILITY-MATRIX.md) | 青小团 × Claude Code 核心能力对照矩阵（归档版） |
| [archive/CLAUDE_PARITY.md](archive/CLAUDE_PARITY.md) | Claude Code 对齐文档（已迁移） |
| [archive/HARDENING.md](archive/HARDENING.md) | 青小团安全加固指南 |
| [archive/KERNEL_PATCH_LAYER.md](archive/KERNEL_PATCH_LAYER.md) | 内核补丁层（扩展增强模块层设计） |
| [archive/RUNTIME_SLOGANS.md](archive/RUNTIME_SLOGANS.md) | 运行时标语与 TUI 缺陷修复（归档版） |
| [archive/SECURITY_BASELINE.md](archive/SECURITY_BASELINE.md) | 安全基线（部署者必读） |
| [archive/SLOGAN_MAPPING.md](archive/SLOGAN_MAPPING.md) | 标语 ↔ 运行时事件对应表（归档版） |
| [archive/SUPPORTED_MODELS.md](archive/SUPPORTED_MODELS.md) | 支持的 Provider / 模型（实测兼容性） |
| [archive/TUI_PARITY.md](archive/TUI_PARITY.md) | TUI 与 Codex CLI 对齐矩阵（归档版） |

`archive/` 内是从根目录移入的**过程产物**（能力矩阵、对标清单、加固记录、
slogan 映射、`.baseline_failures.txt` / `.final.txt` 等）。它们记录的是当时
的状态，不是当前基线；当前全量测试为 0 failed，请以 `pytest tests/ -q` 为准。

## 安全扫荡（独立提交）

[SECURITY_FAILOPEN_SWEEP.md](SECURITY_FAILOPEN_SWEEP.md) — 「异常即放行」全局扫荡：8 处新修 fail-closed、15 条专项回归、`scripts/scan_failopen.py --check` 门禁（532 处候选 / 34 处判据模块 / 0 未解释命中），以及仍未完成的五项「上新档次」待办。

## 发行包精简（sdist / wheel）

`MANIFEST.in` 的 `prune` 规则把 `tests/ docs/ scripts/ bench/ ide/ wiki/
.github` 与字节码排除在分发包外：这些目录不参与 `import` 链，删掉不影响
启动，只缩小 tarball。仓库本身仍完整保留。`scripts/release_check.py`
新增 "sdist 不含测试/文档/脚本" 门禁，每次发版构建都会校验。

本机实测：`SOURCES.txt` 由 3133 行（其中 571 个 `tests/` 条目）降到
**2632 行**，`tuan_cli/` 2621 条 + 6 个 egg-info + 6 个根级元文件，
7 个非运行时目录均为 0 条。完整 tar 打包在本沙箱因文件系统
`Operation not permitted`（与 `tar` 的 utime 限制同源）中断，故以上为
`egg_info` 生成的权威清单证据，不是对成品 tarball 的测量。

## CUA 历史归档

历史能力矩阵与升级记录，连同 14 份无编号 CUA 史料，全部收敛在
[`archive/cua/`](archive/cua/) 单一归档区；
文件名一律说职责、不带轮次号，旧名 → 现名见 [NAMING_MIGRATION.md](NAMING_MIGRATION.md)。
均为史料文档（含旧值不判红），只读保留、不再新增同类；下表供索引门禁逐份核验。

| 文档 | 用途 |
|---|---|
| [CUA_CAPABILITY_MATRIX.md](archive/cua/CUA_CAPABILITY_MATRIX.md) | 方案 → 实现逐项对照 |
| [matrix_implementation.md](archive/cua/matrix_implementation.md) | 方案 → v2 实现逐项对照 |
| [matrix_final_check.md](archive/cua/matrix_final_check.md) | 方案 → v3 最终逐项对照 |
| [matrix_no_open_items.md](archive/cua/matrix_no_open_items.md) | 方案 → v4 最终逐项对照（无悬空待办） |
| [matrix_integration.md](archive/cua/matrix_integration.md) | 方案 → v5 最终逐项对照 |
| [matrix_hybrid.md](archive/cua/matrix_hybrid.md) | 方案 → v6 混合版本最终对照 |
| [CUA_MATRIX_HYBRID.md](archive/cua/CUA_MATRIX_HYBRID.md) | CUA 升级层混合运行时能力矩阵 |
| [CUA_MATRIX_TEXT_OBSERVATION.md](archive/cua/CUA_MATRIX_TEXT_OBSERVATION.md) | CUA 升级层文本观测矩阵 |
| [matrix_hybrid_late.md](archive/cua/matrix_hybrid_late.md) | CUA 升级层能力矩阵 v7–v9 |
| [CUA_UPGRADE.md](archive/cua/CUA_UPGRADE.md) | CUA 升级层：把截图—思考—动作串行回路换成「分流 + 逐行流式 + 可打断」 |
| [CUA_UPGRADE_ACTION_LEDGER.md](archive/cua/CUA_UPGRADE_ACTION_LEDGER.md) | CUA v22–v24：HandleResult.commands 完整化与事后动作账本 |
| [CUA_UPGRADE_HYBRID_RUNTIME.md](archive/cua/CUA_UPGRADE_HYBRID_RUNTIME.md) | CUA v10–v12：从「挂对象」到真接线 |
| [CUA_UPGRADE_MODEL_SWITCH.md](archive/cua/CUA_UPGRADE_MODEL_SWITCH.md) | CUA v13–v15：模型热切换的 6 个真实缺陷修正 |
| [CUA_UPGRADE_PARALLEL_MAIN.md](archive/cua/CUA_UPGRADE_PARALLEL_MAIN.md) | CUA v36–v38：并行主链路真接线 |
| [CUA_UPGRADE_README_CONTRACT.md](archive/cua/CUA_UPGRADE_README_CONTRACT.md) | CUA v28–v30：README 落地与宣称校验 |
| [CUA_UPGRADE_REALTIME_PARITY.md](archive/cua/CUA_UPGRADE_REALTIME_PARITY.md) | CUA v25–v27：实时链路与对标口径，音频栈假接线收口 |
| [CUA_UPGRADE_RUNTIME_WIRING.md](archive/cua/CUA_UPGRADE_RUNTIME_WIRING.md) | CUA v6：按所选模型自动适配的混合运行时 |
| [CUA_UPGRADE_STRUCTURE_PARITY.md](archive/cua/CUA_UPGRADE_STRUCTURE_PARITY.md) | CUA v31–v35：结构契约、跨帧/效果/并行完善与云端分支合并 |
| [upgrade_hybrid.md](archive/cua/upgrade_hybrid.md) | CUA 升级层 v10–v12 完善记录 |
| [upgrade_model_switch.md](archive/cua/upgrade_model_switch.md) | CUA 升级层 v13–v15 完善记录 |
| [upgrade_vision_budget.md](archive/cua/upgrade_vision_budget.md) | CUA 升级层 v16–v18 完善记录 |
| [upgrade_runtime.md](archive/cua/upgrade_runtime.md) | CUA 升级层 v2：从「五层空壳」到真正跑通的 Agent 运行时 |
| [upgrade_consistency.md](archive/cua/upgrade_consistency.md) | CUA 升级层 v19–v21 完善记录 |
| [upgrade_action_ledger.md](archive/cua/upgrade_action_ledger.md) | CUA v24：HandleResult.commands 完整化、事后动作账本与 trace 交叉核验 |
| [CUA_UPGRADE_VIEW_CONSISTENCY.md](archive/cua/CUA_UPGRADE_VIEW_CONSISTENCY.md) | CUA v19–v21：视图一致性两处真实缺陷修正 |
| [CUA_UPGRADE_VISION_BUDGET.md](archive/cua/CUA_UPGRADE_VISION_BUDGET.md) | CUA v16–v18：vision_tool 假接线与视觉预算 |
| [upgrade_final_check.md](archive/cua/upgrade_final_check.md) | Tuan-CLI CUA 升级层 v3：harness 侧完整交付 |
| [upgrade_final_legacy.md](archive/cua/upgrade_final_legacy.md) | Tuan-CLI CUA 升级层 v4：遗留项全部落地 |
| [upgrade_final_integration.md](archive/cua/upgrade_final_integration.md) | Tuan-CLI CUA 升级层 v5：从「能跑」到「能集成、能接模型」 |
| [upgrade_hybrid_runtime.md](archive/cua/upgrade_hybrid_runtime.md) | CUA 升级层 v6 · 混合版本：按所选模型自动适配 |
| [upgrade_runtime_wiring.md](archive/cua/upgrade_runtime_wiring.md) | CUA 升级层 v7–v9 完善记录 |
| [upgrade_main_menu_tui.md](archive/cua/upgrade_main_menu_tui.md) | CUA 升级层 v42：Tuan 分模块一级菜单接进 TUI 交互 |
| [upgrade_web_background.md](archive/cua/upgrade_web_background.md) | CUA 升级层 v43：Web 工作台可视操作 + 后台 CUA + 回归修复 |
| [upgrade_web_cua_routing.md](archive/cua/upgrade_web_cua_routing.md) | CUA 升级层 v44：编号直达真路由 + 后台点击不抢鼠标 + 队列/能力/审计 |
| [upgrade_web_cua_clickable.md](archive/cua/upgrade_web_cua_clickable.md) | CUA 升级层 v45：可视操作真正可点 + 契约零漂移 + 生产形态修复 |
| [upgrade_ci_green.md](archive/cua/upgrade_ci_green.md) | CUA 升级层 v46：完整 22 步 CI 收口 + 带窗口管理器真机评测 |
| [upgrade_pointer_safe_background.md](archive/cua/upgrade_pointer_safe_background.md) | CUA 升级层 v47：后台 CUA 指针安全 + restorative 副作用还原 |
| [upgrade_main_cli_entry.md](archive/cua/upgrade_main_cli_entry.md) | CUA 升级层 v48：主 CLI /cua 真接线 + 后台任务 fail-closed |
| [upgrade_upstream_regression.md](archive/cua/upgrade_upstream_regression.md) | CUA 升级层 v49：全仓上游降级回归修复 + CLI 命令面一致性 |
| [upgrade_drill_portability.md](archive/cua/upgrade_drill_portability.md) | CUA 升级层 v50：CI 显示栈自洽 + 真机演练环境无关 |
| [upgrade_full_repo_hardening.md](archive/cua/upgrade_full_repo_hardening.md) | CUA 升级层 v51：全仓体检收口 + Web 后台策略服务端强制确认 |
| [upgrade_truth_sweep.md](archive/cua/upgrade_truth_sweep.md) | CUA 升级层 v52：全仓失败清单逐项清扫（真缺陷 / 假红 / 文档缺口 / 基线） |
| [upgrade_remaining_sweep.md](archive/cua/upgrade_remaining_sweep.md) | CUA 升级层 v53：剩余失败清单清扫（4 真缺陷 / 安全红线回归 / 历史快照） |
| [upgrade_session_branch_memory.md](archive/cua/upgrade_session_branch_memory.md) | CUA 升级层 v54：对话分支与长期/短期记忆真接线 |
| [upgrade_ci_posture.md](archive/cua/upgrade_ci_posture.md) | CUA 升级层 v55：CI 门禁与 workflow scope 权限边界收口 |
| [upgrade_working_memory_sdk_wiring.md](archive/cua/upgrade_working_memory_sdk_wiring.md) | CUA 升级层 v56：短期记忆主链路真接线 + 三方合并后 SDK 断裂修复 |
| [upgrade_mitnc_relicense.md](archive/cua/upgrade_mitnc_relicense.md) | CUA 升级层 v57：换证 MITNC-1.0 + 权威正文哈希门禁 + 旗下仓库统一 |
---

## 当前仓库状态（2027-01-01 核对）

- 版本 `0.5.6`；`main` HEAD `ddf15e5`；分支 6 个。
- `attic/recovered/` 存有 23 份从 git 历史恢复的优质模块（职责化命名，不进 `testpaths`）。
- 数量口径真值见 `README.md` 生成数字块与 `docs/DOC_ALIGNMENT.md`；基准数字见
  `bench/README.md` 与 `bench/security-bench.json`。
- 归档区文档均为历史时点快照，描述当时状态，不作当前基线。
