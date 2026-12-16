# 文档索引

根目录只保留**对外入口**文档；本目录收录按主题整理的说明与历史归档。

## 上手

| 文档 | 用途 |
|---|---|
| [QUICKSTART.md](QUICKSTART.md) | 三步上手、决策树、常见问题 |
| [API_ENDPOINTS.md](API_ENDPOINTS.md) | Web API 端点清单（由契约脚本生成，勿手改） |
| [API_FREEZE.md](API_FREEZE.md) | 公共契约冻结范围与 deprecation 流程 |
| [NAMING.md](NAMING.md) | 旧名 → 现名权威映射表（命令 / 包名 / 配置目录 / 仓库） |
| [effects.md](effects.md) | 按后果判定的效应层 |
| [DOC_ALIGNMENT.md](DOC_ALIGNMENT.md) | **文档 ↔ 代码对齐报告**（由 `scripts/check_doc_alignment.py --emit` 生成） |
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
| [subprocess_guard.md](subprocess_guard.md) | 子进程出网强制层覆盖门禁：接线校验、低层出口冻结白名单与 207 处出口覆盖量化（由脚本生成，勿手改） |
| [public-posture.md](public-posture.md) | 对外姿态声明门禁：出厂默认值与十语种 README / CHANGELOG / CI 注释双向漂移校验（由脚本生成，勿手改） |
| [parity/HEXAGON_PARITY.md](parity/HEXAGON_PARITY.md) | **六边形融合矩阵**：Hermes / OpenCode / Codex 最新版锚点、六面判据、真补超越点与等价融合边界 |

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

## 归档（历史内容原样保留，不再维护）

| 文档 | 内容 |
|---|---|
| [CHANGELOG-archive.md](CHANGELOG-archive.md) | 0.3.3 及更早的 CHANGELOG |
| [CHANGELOG-archive-0.5.md](CHANGELOG-archive-0.5.md) | 0.3.4 ~ 0.5.2 的 CHANGELOG |
| [archive/](archive/) | 过程产物与构建基线（见下） |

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
