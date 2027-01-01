# 全仓文档清单

> 由 `python scripts/check_doc_inventory.py --emit` 生成, 请勿手改。
> 门禁 `scripts/check_doc_inventory.py --check` 校验清单与现场一致、
> `docs/README.md` 索引对 `docs/` 下每份 `.md` 零遗漏、零失效链接。

现场共 **223** 份叙述性文档（`tuan_cli/resources/` 技能数据、缓存与包元数据按历史盘点口径不计入）。

| 分区 | 份数 |
|---|---:|
| Web 工作台预览 | 11 |
| docs/ 说明 | 68 |
| wiki 概念百科 | 33 |
| 包内说明 | 7 |
| 历史归档 | 61 |
| 对外入口（十语种 README） | 10 |
| 对标矩阵 | 4 |
| 标语 / 运行时事件 | 2 |
| 根级入口 | 15 |
| 治理 / 脚本 | 4 |
| 许可 / 基准 / 示例 / IDE | 8 |

## 生成物（随门禁更新，勿手改）

| 文档 | 生成器 |
|---|---|
| `docs/DOC_ALIGNMENT.md` | `scripts/check_doc_alignment.py --emit` |
| `docs/DOC_INVENTORY.md` | `scripts/check_doc_inventory.py --emit` |
| `docs/capability_wiring.md` | `scripts/check_capability_wiring.py --emit` |
| `docs/public-posture.md` | `scripts/check_public_posture.py --doc` |
| `docs/shell_true_whitelist.md` | `scripts/check_shell_true.py --doc` |
| `docs/subprocess_guard.md` | `scripts/check_subprocess_guard.py --doc` |
| `docs/wallclock-assertion-inventory.md` | `scripts/wallclock_inventory.py --emit` |

## 逐份清单

### Web 工作台预览（11）

- `docs/preview/AGENT_SYSTEM.md` — 协作空间：Agent 系统完善落地说明
- `docs/preview/BACKENDS.md` — 全后端完善落地说明
- `docs/preview/COMPLETION.md` — 交付收口：把 P0 三件事推进到可执行装置与判红门禁
- `docs/preview/ECS.md` — 效应契约沙箱（ECS）落地说明
- `docs/preview/FREEHAND.md` — 借鉴 FreeHand 完善 Tuan：模型可见面做减法，宿主强制面不减防
- `docs/preview/OFFICE.md` — Team Agent 本地实现（qwen_office 真模式）
- `docs/preview/OTHER_PLACES.md` — 完善其他地方：组织层、Office 区域定位、原生适配器
- `docs/preview/README.md` — Web 工作台原型（可选前端）
- `docs/preview/TEAM_SANDBOX.md` — 团队模式 × 安全沙箱完善
- `docs/preview/UI_REVIEW.md` — Web 工作台评审：回退记录与保留项
- `docs/preview/WEB_WORKBENCH_DSH_LAYOUT.md` — Tuan Web 工作台 · 自有形态（撤销 dsh 对齐）

### docs/ 说明（68）

- `docs/AGENT-EVOLUTION-ROADMAP.md` — 青小团 Tuan-CLI —— 最强多理念融合 Agent 系统完善路线图
- `docs/API_ENDPOINTS.md` — Web API 端点清单 (冻结候选面)
- `docs/API_FREEZE.md` — API 冻结声明 (API Freeze)
- `docs/API_FREEZE_REVIEW.md` — API 正式冻结 · 评审清单
- `docs/CHANGELOG-archive-0.5.md` — Changelog 归档（0.3.4 ~ 0.5.2）
- `docs/CHANGELOG-archive-web.md` — CHANGELOG 归档 · Web 工作台迭代（仅 CLI 侧）
- `docs/CHANGELOG-archive.md` — Changelog 归档（0.3.3 及更早）
- `docs/CLAUDE_TUI_INTEGRATION.md` — Claude Code TUI 融入轮（操作逻辑 / 动画 / 模块化分区）
- `docs/DOC_ALIGNMENT.md` · 生成物 — 文档 ↔ 代码 对齐报告
- `docs/DOC_ALIGNMENT_FIXES.md` — 全量 MD 文档盘点与对齐修正记录
- `docs/DOC_INVENTORY.md` · 生成物 — 全仓文档清单
- `docs/ECS_STRONGBOX.md` — ECS 强隔离执行器（Strongbox）
- `docs/FAST-IO.md` — ﻿# 青小团 文件读写极速化
- `docs/GAP-ANALYSIS-vs-ClaudeCode.md` — Tuan-CLI ↔ Claude Code v2.1.289 能力差距分析
- `docs/HERMES_MOUSE_MAPPING.md` — Tuan-CLI 键鼠映射：替换为 Hermes Agent TUI 映射
- `docs/LOCAL-BACKEND.md` — 自研本地推理后端（ComfyUI 式，不依赖 ComfyUI）
- `docs/MAINTENANCE.md` — 可维护性手册
- `docs/NAMING.md` — 命名与历史别名（权威映射表）
- `docs/NAMING_MIGRATION.md` — 命名收敛映射档案
- `docs/PERFORMANCE_SCHEDULING.md` — 性能需求与调度规范
- `docs/QUICKSTART.md` — ﻿# 青小团 CLI (Tuan-CLI) 快速上手指南
- `docs/README.md` — 文档索引
- `docs/ROADMAP.md` — 发布路线图：从 0.5.0 到 1.0
- `docs/SECURITY_AUDIT_FIXES.md` — 安全审计修复（security/audit-hardening 分支）
- `docs/SECURITY_FAILOPEN_SWEEP.md` — 「异常即放行」全局扫荡（独立提交 · 可独立 review / 回滚）
- `docs/TUAN-CHAT-NATIVE-ARCHITECTURE.md` — Tuan-Chat Native 架构（手机远程调度桌面 Agent-of-Agents）
- `docs/TUAN-DISPATCH-PROTOCOL.md` — Tuan Dispatch Protocol v1.0
- `docs/TUI_ICONS_AND_LAYOUT.md` — TUI 迭代轮：布局 / 操作逻辑 / 动画 / 四类独立动态图标
- `docs/TUI_ICONS_LIVE.md` — 四类纯色动态图标：在 PowerShell / Linux Shell / macOS 终端真正跑起来
- `docs/VIDEO_WORKBENCH.md` — 自研原生视频工作台（video workbench）
- `docs/WEB_FRONTEND_FIXES.md` — 官方默认 Web 前端：窄屏视口撑破与死变量修复
- `docs/WEB_UI_AUDIT_FIXES.md` — Web 工作台界面审计修复（截图硬清单）
- `docs/agent-novelty.md` — Agent 独特能力层（v61）：四个此前少有人做成闭环的方向
- `docs/b3xvi_replay_assessment.md` — B3 XVI 备份分支重放评估（已核实 · 结论：无需移植）
- `docs/capability_wiring.md` · 生成物 — Agent 工具面能力接线对照表
- `docs/child-egress-guard.md` — 子进程 OS 级出网强制层（把"没开启就连不出去"落到内核）
- `docs/command_consolidation_proposal.md` — 顶级子命令精简提案（待决策 · 未实施）
- `docs/cua-experience.md` — CUA 体验闭环层 (v75)
- `docs/data-drive-storage.md` — 数据盘专用目录、下载清理与系统盘隐私边界
- `docs/deep_integration_report.md` — 深度融入完整报告 — ZCode / Coze / CodeArts Agent → Tuan-CLI
- `docs/depth-hardening.md` — 从"广度"到"深度"：三处名义能力的真实实现
- `docs/ecosystem_bridge.md` — 生态互操作层（Ecosystem Bridge）
- `docs/effects.md` — 效应层（Effects Layer）：按后果判，而不是按写法猜
- `docs/execution-gate.md` — 执行决策闸门与会话决策证明包（v62）
- `docs/first-run-security-setup.md` — 首次启动 / 升级：安全姿态自选（全平台，零额外安装）
- `docs/fused-sandbox.md` — Claude Code × Codex 融合内核级沙箱
- `docs/guard-inheritance.md` — 安全继承: 子 agent 的每条命令都回 Tuan 审批
- `docs/hardening-guide-round.md` — 技术性错误清单 → 本轮完善对照
- `docs/intent-effect-contract.md` — 意图-效果契约 (Intent–Effect Contract, IEC)
- `docs/kernel-guard.md` — L4 内核强制层（Kernel Guard）
- `docs/modes_contract_20261023.md` — 五模式开发 · 共享接口契约（feat/modes-20261023）
- `docs/parity-sandbox.md` — OS 沙箱对标矩阵与剩余差距
- `docs/perf-cold-start.md` — 冷启动 / 加载性能：从 2.7s 到 0.6s
- `docs/public-posture.md` · 生成物 — 对外姿态声明门禁
- `docs/pytest-baseline-gate.md` — pytest 单调基线门禁
- `docs/quality_inventory.md` — 生产代码占位与质量信号清单
- `docs/refactor_plan.md` — 巨型文件拆分与单一真源同步 — 重构方案 (审计 #29 / #28)
- `docs/regret-pill.md` — 后悔药 (RegretPill)：比 git 更轻量的命令级还原
- `docs/runtime-bridge.md` — 运行姿态信号桥（v63）：让制动器真的接到传感器上
- `docs/security-learning.md` — 安全学习机 (Security Learner v2.3)
- `docs/security_remediation_20261118.md` — 安全审计修复报告 (2026-11-18)
- `docs/shell_true_whitelist.md` · 生成物 — `shell=True` 白名单公开说明
- `docs/skill_distillation_guide.md` — 技能蒸馏闭环使用指南 (SkillDistiller Distill Loop)
- `docs/skills-split.md` — 内置技能拆分：系统必要提示词 vs 独立技能仓库
- `docs/subprocess_guard.md` · 生成物 — 子进程出网强制层覆盖门禁
- `docs/threat_model.md` — Tuan-CLI 威胁模型：P1/P2 攻击面现状
- `docs/wallclock-assertion-inventory.md` · 生成物 — 绝对墙钟断言清单
- `docs/whole-process-sandbox.md` — 整进程 OS 边界 (Whole-Process Sandbox)

### wiki 概念百科（33）

- `wiki/acp.md` — ACP 接入
- `wiki/agents.md` — Agent-of-Agents 派发（agents）
- `wiki/approval.md` — 审批与策略（人机协同）
- `wiki/arch.md` — 分层抽象（arch）
- `wiki/architecture.md` — 架构与内核 Kernel
- `wiki/audit.md` — 可观测性与审计
- `wiki/cli.md` — CLI 命令面
- `wiki/collaboration.md` — 多 Agent 协作（Swarm / Collaboration）
- `wiki/context.md` — 上下文工程
- `wiki/core.md` — 核心运行时（core）
- `wiki/cron.md` — Cron 调度
- `wiki/devtools.md` — 开发者工具
- `wiki/ecosystem.md` — 生态与互操作（MCP / ACP / 多引擎）
- `wiki/goal.md` — Goal Mode（目标驱动执行）
- `wiki/harden.md` — 硬化与评审（/security-review）
- `wiki/i18n.md` — 国际化（10 语言）
- `wiki/index.md` — 青小团 Tuan-CLI 百科全解 (Wiki)
- `wiki/mcp.md` — MCP 接入
- `wiki/memory.md` — 三层记忆与上下文工程
- `wiki/models.md` — Provider 热切换与模型路由
- `wiki/orchestrator.md` — 多 Agent 编排与故障恢复
- `wiki/parity.md` — Parity 与差距分析（vs Claude Code）
- `wiki/remote-control.md` — 远程控制与通知
- `wiki/safety.md` — 四道安全闸门
- `wiki/sandbox.md` — 沙箱与出站管控
- `wiki/self-improve.md` — 反思性自我进化闭环
- `wiki/session.md` — 会话与快照
- `wiki/stream-io.md` — 流式 I/O（stream-json）
- `wiki/superagent.md` — SuperAgent 超级 Agent 架构
- `wiki/theme.md` — 主题系统
- `wiki/tui.md` — 人机交互：TUI / UI 双栈与主题
- `wiki/ui.md` — UI 权威渲染层
- `wiki/web.md` — Web / 桌面端

### 包内说明（7）

- `tuan_cli/ports/STATUS.md` — 青小团互操作层状态追踪（历史归档）
- `tuan_cli/ports/kaos/SKIPPED.md` — 本层自研实现范围：跳过/简化的部分（kaos 互操作层）
- `tuan_cli/ports/migration_legacy/SKIPPED.md` — 未实现模块（本层自研实现范围之外）
- `tuan_cli/ports/oauth/SKIPPED.md` — 本层自研实现范围：跳过部分（OAuth 互操作层）
- `tuan_cli/ports/protocol/SKIPPED.md` — 自研实现范围说明 (protocol 互操作层)
- `tuan_cli/ports/telemetry/SKIPPED.md` — 未实现模块
- `tuan_cli/ports/transcript/SKIPPED.md` — 覆盖范围说明

### 历史归档（61）

- `docs/archive/.baseline_failures.txt` — ﻿bringing up nodes...
- `docs/archive/.final.txt` — ﻿bringing up nodes...
- `docs/archive/ANDROID_ROADMAP.md` — Tuan-CLI Android 原生运行方案
- `docs/archive/CAPABILITY-MATRIX.md` — 青小团 × Claude Code 核心能力对照矩阵
- `docs/archive/CLAUDE_PARITY.md` — 青小团 × Claude Code 对齐文档 (已迁移)
- `docs/archive/HARDENING.md` — 青小团安全加固指南 (Hardening)
- `docs/archive/KERNEL_PATCH_LAYER.md` — 内核补丁层 (Kernel Patch Layer) —— 扩展增强模块层设计
- `docs/archive/README.md` — 过程产物归档
- `docs/archive/RUNTIME_SLOGANS.md` — 运行时标语（Spinner Verbs）与 TUI 缺陷修复
- `docs/archive/SECURITY_BASELINE.md` — 安全基线（部署者必读）
- `docs/archive/SLOGAN_MAPPING.md` — 标语 ↔ 真实运行时事件：一一对应表
- `docs/archive/SUPPORTED_MODELS.md` — 支持的 Provider / 模型（实测兼容性与验证方式）
- `docs/archive/TUI_PARITY.md` — TUI 与 OpenAI Codex CLI 的对齐矩阵
- `docs/archive/cua/CUA_CAPABILITY_MATRIX.md` — 方案 → 实现逐项对照
- `docs/archive/cua/CUA_MATRIX_HYBRID.md` — 方案 → v6 混合版本最终对照
- `docs/archive/cua/CUA_MATRIX_TEXT_OBSERVATION.md` — CUA 升级层能力矩阵 v7–v9
- `docs/archive/cua/CUA_UPGRADE.md` — CUA 升级层：把截图—思考—动作串行回路换成「分流 + 逐行流式 + 可打断」
- `docs/archive/cua/CUA_UPGRADE_ACTION_LEDGER.md` — CUA 升级层 v22–v24 完善记录
- `docs/archive/cua/CUA_UPGRADE_HYBRID_RUNTIME.md` — CUA 升级层 v10–v12 完善记录
- `docs/archive/cua/CUA_UPGRADE_MODEL_SWITCH.md` — CUA 升级层 v13–v15 完善记录
- `docs/archive/cua/CUA_UPGRADE_PARALLEL_MAIN.md` — CUA 升级层 v36–v38：并行主链路真接线
- `docs/archive/cua/CUA_UPGRADE_README_CONTRACT.md` — CUA 升级层 v28–v30：README 落地与宣称校验
- `docs/archive/cua/CUA_UPGRADE_REALTIME_PARITY.md` — CUA 升级层 v25–v27 完善记录（实时链路与对标口径）
- `docs/archive/cua/CUA_UPGRADE_RUNTIME_WIRING.md` — CUA 升级层 v6 · 混合版本：按所选模型自动适配
- `docs/archive/cua/CUA_UPGRADE_STRUCTURE_PARITY.md` — CUA 升级层 v31–v35：结构契约、跨帧/效果/并行完善与云端分支合并
- `docs/archive/cua/CUA_UPGRADE_VIEW_CONSISTENCY.md` — CUA 升级层 v19–v21 完善记录
- `docs/archive/cua/CUA_UPGRADE_VISION_BUDGET.md` — CUA 升级层 v16–v18 完善记录
- `docs/archive/cua/README.md` — CUA 史料归档区
- `docs/archive/cua/matrix_final_check.md` — 方案 → v3 最终逐项对照
- `docs/archive/cua/matrix_hybrid.md` — 方案 → v6 混合版本最终对照
- `docs/archive/cua/matrix_hybrid_late.md` — CUA 升级层能力矩阵 v7–v9
- `docs/archive/cua/matrix_implementation.md` — 方案 → v2 实现逐项对照
- `docs/archive/cua/matrix_integration.md` — 方案 → v5 最终逐项对照
- `docs/archive/cua/matrix_no_open_items.md` — 方案 → v4 最终逐项对照（无悬空待办）
- `docs/archive/cua/upgrade_action_ledger.md` — CUA 升级层 v22–v24 完善记录
- `docs/archive/cua/upgrade_ci_green.md` — v46: 完整 22 步 CI 收口 + 带窗口管理器的真机评测真修
- `docs/archive/cua/upgrade_ci_posture.md` — v55: CI 门禁与权限边界的收口（把所有已知红项归零）
- `docs/archive/cua/upgrade_consistency.md` — CUA 升级层 v19–v21 完善记录
- `docs/archive/cua/upgrade_drill_portability.md` — v50: CI 显示栈自洽 + 真机演练环境无关
- `docs/archive/cua/upgrade_final_check.md` — Tuan-CLI CUA 升级层 v3：harness 侧完整交付
- `docs/archive/cua/upgrade_final_integration.md` — Tuan-CLI CUA 升级层 v5：从「能跑」到「能集成、能接模型」
- `docs/archive/cua/upgrade_final_legacy.md` — Tuan-CLI CUA 升级层 v4：遗留项全部落地
- `docs/archive/cua/upgrade_full_repo_hardening.md` — v51: 全仓体检收口 + Web 后台策略服务端强制确认
- `docs/archive/cua/upgrade_hybrid.md` — CUA 升级层 v10–v12 完善记录
- `docs/archive/cua/upgrade_hybrid_runtime.md` — CUA 升级层 v6 · 混合版本：按所选模型自动适配
- `docs/archive/cua/upgrade_main_cli_entry.md` — v48: 主 CLI /cua 真接线 + 后台常规任务 fail-closed + 契约基线形状校验
- `docs/archive/cua/upgrade_main_menu_tui.md` — v42: Tuan 分模块一级菜单接进 TUI 交互
- `docs/archive/cua/upgrade_mitnc_relicense.md` — v57: 换证 MITNC-1.0 与「旗下所有仓库」许可证统一
- `docs/archive/cua/upgrade_model_switch.md` — CUA 升级层 v13–v15 完善记录
- `docs/archive/cua/upgrade_pointer_safe_background.md` — v47: 后台 CUA 指针安全真修 + 可验证副作用还原
- `docs/archive/cua/upgrade_remaining_sweep.md` — v53: 剩余失败清单清扫（4 个真缺陷 + 历史快照 + 安全红线回归）
- `docs/archive/cua/upgrade_runtime.md` — CUA 升级层 v2：从「五层空壳」到真正跑通的 Agent 运行时
- `docs/archive/cua/upgrade_runtime_wiring.md` — CUA 升级层 v7–v9 完善记录
- `docs/archive/cua/upgrade_session_branch_memory.md` — v54: 对话分支与长期/短期记忆真接线
- `docs/archive/cua/upgrade_truth_sweep.md` — v52: 全仓失败清单逐项清扫（真缺陷 / 假红 / 文档缺口 / 基线）
- `docs/archive/cua/upgrade_upstream_regression.md` — v49: 全仓上游降级回归修复 + CLI 命令面一致性门禁
- `docs/archive/cua/upgrade_vision_budget.md` — CUA 升级层 v16–v18 完善记录
- `docs/archive/cua/upgrade_web_background.md` — v43: Web 工作台的可视操作 + 后台 CUA（不打扰用户）
- `docs/archive/cua/upgrade_web_cua_clickable.md` — v45: 让可视操作真正可点 + 契约零漂移 + 生产形态修复
- `docs/archive/cua/upgrade_web_cua_routing.md` — v44: Web 后台 CUA 的编号直达 / 队列 / 不抢鼠标硬约束
- `docs/archive/cua/upgrade_working_memory_sdk_wiring.md` — v56: 主链路真接线 + 三方合并后的 SDK 断裂修复

### 对外入口（十语种 README）（10）

- `README.md` — Tuan-CLI
- `README_de.md` — <!-- public-posture:network-default -->
- `README_es.md` — <!-- public-posture:network-default -->
- `README_fr.md` — <!-- public-posture:network-default -->
- `README_ja.md` — <!-- public-posture:network-default -->
- `README_ko.md` — <!-- public-posture:network-default -->
- `README_pt-BR.md` — <!-- public-posture:network-default -->
- `README_ru.md` — <!-- public-posture:network-default -->
- `README_zh-CN.md` — <!-- public-posture:network-default -->
- `README_zh-GAT.md` — <!-- public-posture:network-default -->

### 对标矩阵（4）

- `docs/parity/CAPABILITY-MATRIX.md` — ﻿# 青小团 × Claude Code 核心能力对照矩阵
- `docs/parity/CLAUDE_PARITY.md` — 青小团 × Claude Code v2.1.319：全模块超越计划
- `docs/parity/HEXAGON_PARITY.md` — 六边形融合矩阵（Hermes / OpenCode / Codex 最新版）
- `docs/parity/TUI_PARITY.md` — TUI 与 OpenAI Codex CLI 的对齐矩阵

### 标语 / 运行时事件（2）

- `docs/slogans/RUNTIME_SLOGANS.md` — 运行时标语（Spinner Verbs）与 TUI 缺陷修复
- `docs/slogans/SLOGAN_MAPPING.md` — 标语 ↔ 真实运行时事件：一一对应表

### 根级入口（15）

- `.opencode/AGENTS.md` — Engineering Context
- `ARCHITECTURE.md` — 青小团 (tuan) 架构文档
- `ARCHITECTURE_EN.md` — Tuan-CLI (tuan) Architecture Documentation
- `CHANGELOG.md` — Changelog
- `CODE_OF_CONDUCT.md` — 行为准则 (Code of Conduct)
- `CONTRIBUTING.md` — 贡献指南 (Contributing)
- `ENGINEERING_RECORD.md` — 工程执行档案
- `NAMING_POLICY.md` — 命名规范（必读 / 推送前必读）
- `PROVENANCE.md` — Provenance
- `SECURITY.md` — 青小团 Agent 安全子系统
- `SECURITY_EN.md` — Tuan-CLI Safety Subsystem
- `TODO-2026-12-08.md` — Tuan-CLI 一日整治清单 · 2026-12-08
- `TUAN.md` — Tuan-CLI 项目规则（规则外置）
- `VERSION_FAQ.md` — 青小团 版本策略 FAQ（语义化版本说明，自 0.3.1 起）
- `VERSION_POLICY.md` — 版本迭代策略 / Version Iteration Policy

### 治理 / 脚本（4）

- `.github/SECURITY.md` — Security Policy · 漏洞报告与披露
- `.github/pull_request_template.md` — 这次改了什么
- `scripts/except_inventory.txt` — except Exception 盘点 (scripts/audit_except.py 生成)
- `scripts/failopen_inventory.txt` — 异常即放行 全局清单 (scan_failopen.py)

### 许可 / 基准 / 示例 / IDE（8）

- `THIRD_PARTY_LICENSES/Codex-LICENSE.txt` — Apache License
- `THIRD_PARTY_LICENSES/Codex-NOTICE.txt` — OpenAI Codex
- `THIRD_PARTY_LICENSES/Kimi-Code-LICENSE.txt` — MIT License
- `THIRD_PARTY_LICENSES/README.md` — THIRD_PARTY_LICENSES — index
- `bench/README.md` — 评测基准 (bench)
- `bench/results/README.md` — bench/results/ —— 安全基准时间序列存档
- `examples/README.md` — Examples（示例集）
- `ide/vscode/README.md` — Tuan — VS Code 扩展

## 零漂移自检

- 索引相对链接：170 个，失效 0 个
- `docs/` 下 `.md`：144 份，未索引 0 份
- 十语种 README 入口遗漏：0 份
- 根级对外文档遗漏：0 份
