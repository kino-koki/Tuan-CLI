# 技术性错误清单 → 本轮完善对照

输入是《Tuan-CLI：技术性错误清单 · 公司主体全仓溯源 · 修改完善指南》
（基准 `kino-koki/Tuan-CLI` main 源码包，核验 2026-12-15）。
本仓在合入该 main（`00ef804`）后已有多轮改造，因此**先逐项核对本地现状，
再决定动什么**，避免把已经修好的地方重复改坏。

## 一、核对结论：清单里的多项已被上游/本仓前序轮次修好

| 项 | 清单基准状态 | 本地现状 | 证据 |
|---|---|---|---|
| B1 后台 `! cmd` 侧门 | `Popen` 不传 env | `Popen(..., env=env)` 已脱敏；`is_bg_command` 走同一护栏 | `core/background_shell.py:289-292`、`tests/test_b2se_background_side_door.py` |
| B2 MCP 唯一 `shell=True` 入口 | 仅文本红线、`str(exc)` 回显 | 已接 `SandboxManager.assess_command` + `plan_egress` 脱敏 env + `safe_exception_text`；需隔离/确认的命令 fail-closed | `ecosystem/mcp_server.py:690-811` |
| B8 `local` 分支禁网静默失效 | `block_net` 算出未接线 | `_execute_backend_raw` 统一走 `plan_egress`，`plan.allowed=False` 直接 `terminal_refusal` | `sandbox/manager.py:596-640` |
| E5 OS 级沙箱"没有" | 调研方误读 | `sandbox/backends.py` 后端链 + 本仓融合内核层已实现 | 见 `docs/fused-sandbox.md` |
| B13 `tuan safety check` | 旧文档残留 | `SECURITY.md:657` 是**显式标注「该命令不存在」并给替代命令**的纠偏记录，属正确留痕，不删 | `SECURITY.md:657` |

清单第 0 节关于「Git 历史丢失不是减分项」的撤回与本仓无关（本仓未做过
相关负面定性），但按指南 P1-2 补了中性的历史重建说明。

## 二、本轮实际改动

### P0-3 / B9：出厂默认拒绝出网（核心姿态）

- 新增包外零依赖单一真源 `tuan_cli/_policy_defaults.py`：
  `DEFAULT_DENY_NETWORK_BY_DEFAULT=True`、`LEGACY_NETWORK_ALLOW_KEY`。
- `config/defaults.py` 的 `sandbox.resource.deny_network_by_default` 翻 `true`，
  并新增 `legacy_network_allow: false` 迁移开关键。
- `config/loader.py::Config.__init__` 处理迁移开关：旧用户显式置 true 时把
  deny 翻回 false，但**必须**打 `DEPRECATED` 警告；处理异常时沿用出厂禁网。
- 消除第二真源：`sandbox/filters.py`（`ResourceFilter` 默认参数改 `None`→常量、
  `build_chain` 兜底）、`core/runtime_posture.py` 兜底、`cli/cmd_harden.py` 兜底
  全部引用同一常量。包外放置是为了不破坏 `docs/perf-cold-start.md` 的轻路径。
- 对外口径同步：`README.md`、`.github/SECURITY.md`、`SECURITY.md` /
  `SECURITY_EN.md` 的**当前状态章节**、`config/security_schema.py` 警告文案、
  `cli/cmd_onboarding.py` 首屏边界提示、`parity_claude/catalog.py` 的 B2 note、
  `sandbox/egress.py` docstring。历史轮次记录（"仍 false 未翻"）按项目诚实
  纪律**原样保留**，不改写当时状态。
- 新增 `tests/test_default_deny_network.py`（10 项）：出厂值、无参实例化、
  `build_chain` 空 resource、显式 false 生效、本地命令不误伤、posture、
  迁移开关生效且带警告、无开关保持禁网、schema 警告文案。

### P1-4 / B15 B16：版本政策口径

`CHANGELOG.md` 顶部删日历驱动的「一月 +0.1 / 每周 +0.0.1」，改为指向
`VERSION_POLICY.md` 并写明「不设数值上限」；`ci.yml` 版本门禁注释同步。
`check_version_policy.py` 的 SemVer 实现本就正确，未改。

### P1-2 / B24：`PROVENANCE.md` 补历史重建说明

新增 `## History reconstruction (2026)` + 中文小节，中性写明硬件损坏、
源码盘完好、首提交日期指重建后历史起点、`created_at` 是另一对象、
不构成矛盾，以及 NOTICE / CHANGELOG 的职责划分。

### P1-3：`docs/NAMING.md` 权威映射表

固定 `qxt` / `qingxiaotuan` / `Qingxiaotuan-Agent-CLI` /
`Qingnai-Technology-kino-koki` / `~/.qingxiaotuan/` / `v0.2.018` → 现名，
写明「不做静默迁移」、归档与历史测试不批量替换；README 与文档索引指向它。

### P2-1 / B19：BLE001 预算冻结门禁

新增 `scripts/check_ble001_budget.py` + `scripts/ble001_budget.json` 基线
（本仓实算 `1639` 处 `noqa: BLE001`，与清单基准 1723 不同源于本地合入/拆分）。
`--check` 只许降不许升，`--emit` 显式推进基线；实测追加 1 处即退出 1。
不做一把梭收敛，符合指南"先冻结存量、再按风险分层"的要求。

### 其他

- `tests/test_fail_closed_regressions.py` 的后端白名单补 `bwrap-hardened` /
  `claude-codex-fused`（云端合入后旧 6 项白名单会让本机误报，非放宽门禁）。
- 新增 `tests/test_hardening_guide_alignment.py`（8 项）覆盖上述口径对齐。

## 三、明确未做（及原因）

| 项 | 原因 |
|---|---|
| P1-1 / B22 权属主体统一 | 方案 A（以 `kino-koki` 为唯一 Copyright holder、删公司名）与方案 B（保留公司、补全 `authors`/SBOM/CODEOWNERS 关系）需**维护者拍板**；改 LICENSE 的 Copyright 行影响下游再分发合规，不擅自动 |
| P0-5 / B12 强制 `cryptography` | 把 C 扩展提为核心依赖会与 README「pure-Python AI agent CLI / Python 3.10+」定位冲突；`ext/crypto_engine.py` 已有一次性显著警告。需产品定位决策 |
| P0-4 / B4 B5 B10 写边界事务化、TOCTOU `dir_fd` | 属破坏性执行边界改造，需独立轮次 + 真机矩阵验证，不塞进本轮 |
| P3-1 `os_sandbox` gap→aligned | 项目自己规定「状态只在探针通过后改」。本仓有融合内核后端，但 `parity_claude` 的 gap 状态需要注册模块级探针并按 `gap_queue()` wave 推进，不能手改矩阵计数 |
| P3-2~P3-5、P4、P5 | 域名级代理、ledger 命名空间、Hook 事件面、独立复现基准、外部红队、远端历史镜像 / `git bundle` 归档等属长期或需要外部资源（远端/对象存储/签名 tag），本轮不具备落地条件 |
| P1-5 十语种数字生成块、P1-6 `check_doc_commands.py`、P2-2~P2-4 | 需新增跨语种生成链与门禁聚合，属下一轮范围 |

## 四、验证

- 门禁：`gen_command_registry --check`、`scan_failopen --emit --check`、
  `check_doc_alignment --emit`、`readme_numbers --check`、`api_contract --check`、
  `check_shell_true`、`check_locales`、`check_licenses_sbom`、
  `check_ble001_budget --check`、`check_version_policy` 全绿。
- 回归：`tests/test_default_deny_network.py` 10 passed、
  `tests/test_hardening_guide_alignment.py` 8 passed；跨体系全量回归见交付回执。
- 生成物 `docs/DOC_ALIGNMENT.md` / `scripts/failopen_inventory.txt` 已按
  `--emit` 同步，未手改。
