# 六边形融合矩阵（Hermes / OpenCode / Codex 最新版）

> 目标不是「逐字复制三个上游」，而是**六个能力面都没有短板、都有超越点、彼此均衡**。
> 本文件是 `tuan_cli/parity_hexagon/` 的可读镜像；机器真值以
> `tuan hexagon --json` 与 `scripts/check_hexagon.py --check` 为准。

## 1. 三上游锚点（2026-12-16 核实）

| 上游 | 最新稳定版 | 发布 | 许可 | 来源 |
|---|---|---|---|---|
| Hermes Agent (Nous Research) | v0.23.0 "The Hearth Release" | 2026-11-05 | MIT | [changelog](https://www.hermes-ai.net/changelog) |
| OpenCode | v2.5.1 | 2026-12-09 | MIT | [changelog](https://opencode.ai/changelog) |
| Codex CLI (OpenAI) | v0.177.4 | 2026-12-12 | Apache-2.0 | [release notes](https://www.codex-docs.com/en/docs/changelog) |

共 39 条可核验要点落在 `upstream.py`，每条都能追到公开 changelog / release notes。
记录的是功能性事实（版本号、日期、能力名），不移植上游源码；归属见根目录
`NOTICE` 与 `THIRD_PARTY_LICENSES/`。

## 2. 六个面 = 六条边

| 面 | 覆盖 | 模块 | ahead | 探针 |
|---|---|---:|---:|---|
| 会话与网关 `session_continuity` | Hermes 单 gateway / Codex 切换保状态 / opencode 断线自愈 | 5 | 2 | OK |
| 并行与委派 `parallel_delegation` | Codex /agents + worktree fork / Hermes delegate_task | 5 | 1 | OK |
| 插件与生态 `ecosystem_plugins` | Hermes 1050+ 插件 / Codex /plugins / opencode MCP pool | 5 | 2 | OK |
| 上下文与记忆 `context_memory` | Hermes @ 引用+MEMORY.md / opencode CLAUDE.md / Codex AGENTS.md | 5 | 1 | OK |
| 成本与治理 `cost_governance` | Hermes spend limits / opencode Copilot Auto / Codex /usage | 5 | 1 | OK |
| 终端与交互 `terminal_experience` | Hermes 内联图+/rewind / Codex /voice /theme / opencode Question UI | 5 | 1 | OK |

**30 个模块**：`ahead 8 / aligned 16 / adapted 6 / gap 0`。
上游覆盖：Hermes 16 模块、opencode 16、Codex 17（多源模块重复计数）。

### 状态语义（诚实优先）

- `ahead`：真实现 + 探针，且在某一点上比任一上游更强（note 里写明超越点）；
- `aligned`：与上游能力对齐，代码 / 测试 / 证据真实存在；
- `adapted`：**等价融合但有如实边界**，边界逐条登记在 `adapted_boundaries` 与
  `tuan hexagon` 输出里。把边界显式写出来，比藏进 `aligned` 更可信；
- `gap`：尚未落地，六边形判据要求必须为 0。

## 3. 本轮真补的 8 个超越点

| 模块 | 真补的代码 | 比上游更强的一点 |
|---|---|---|
| `conversation_rewind` | `core/conversation_rewind.py` | `/rewind N` / `fork N` 原会话逐字不变，分支从**边界指令态**起步保住 prompt cache；边界内容指纹 + 派生一致性校验，只存哈希不存正文 |
| `single_gateway_ownership` | `core/remote_control.py` 会话托管/重连 | resume 明文不落盘、重连次数硬上限自动吊销 |
| `delegation_schema_cost` | `core/spend_guard.py` | 委派输出 JSON Schema 校验器异常 fail-closed，委派成本与硬上限**共用同一账本** |
| `paid_tool_spend_limit` | 同上 | 每会话硬支出上限 + 审批提示已花费/上限/剩余，**YOLO 不绕过**且有结构化审计 |
| `mcp_connection_pool` | `ecosystem/mcp_pool.py` | 远程 MCP 跨目录单连接 + 断线工具表保留/下次调用重连；**描述指纹漂移即拒绝复用**、重连上限自动吊销 |
| `plugin_use_policy` | `config/plugin_use_policy.py` | 对 npm 实际安装源（alias / `..` / Git）规范化比对，未知形态与策略项本身非法都 fail-closed；**绝不执行 npm/git 子进程** |
| `project_mentions` | `memory/project_mentions.py` | @ 提及五重硬约束 + 结构化拒绝留痕，只做文本展开不解析引用文件里的指令语义 |
| `slash_command_completion` | `cli/cmd_slash.py` + `scripts/gen_command_registry.py` | 98 项命令注册表与分派 1:1 自动一致性门禁，命令面漂移直接判红 |

四个新模块（会话回溯、支出守卫、MCP 连接池、安装源策略）都是**纯 stdlib、
不联网、不执行子进程、不落盘用户状态**；异常一律收敛成结构化拒绝。

## 4. 六边形硬判据（写死在 `matrix.py`）

```
fully_hexagonal = (
    gaps_zero and all_probes_ok and every_face_has_ahead
    and min_face_modules and ahead_spread and balanced
    and upstream_coverage and evidence_paths_ok
)
```

- `all_probes_ok`：六面运行时探针（`probes.py`）真调仓库代码，任一失败即假；
- `every_face_has_ahead` / `ahead_spread`：每面至少 1 个、至多 3 个超越点，
  不许把料堆在一面造成「伪六边形」；
- `balanced`：面得分极差 ≤ 0.15。
  `face_score = 0.6×非 gap 占比 + 0.2×有 ahead + 0.2×探针通过`；
  当前六面均为 1.0，极差 **0.0**；
- `evidence_paths_ok`：`catalog.validate_paths()` 逐个 stat 30 个模块的全部
  证据路径，并核对探针注册表与六面一一对应；
- `upstream_coverage`：三锚点齐全且每个上游至少覆盖 4 个模块。

`tuan hexagon --json` 输出完整报告；`scripts/check_hexagon.py --check` 在
判据不达标或 `validate()` 非空时判红；`scripts/day1_verify.py` 的
`hexagon` 组消费同一门禁，不另立口径。

## 5. 等价融合的 6 条边界（不算短板，但如实呈现）

1. `agent_command_center`：Codex 全屏 multi-side-chat 标签与指挥中心搜索是
   Rust TUI 专属渲染，Tuan 以 A 线 165 模块对齐矩阵 + 命令面替代；
2. `acp_editor_integration`：Hermes 单 gateway 直接服务 ACP 客户端的实时
   会话所有权，Tuan 以 ACP 协议层 + 本地会话状态面替代，**不引入常驻
   gateway 守护进程**；
3. `knowledge_graph`：Codex 的 5 分钟项目指令加载超时与托管元数据保护属
   其运行时实现细节，Tuan 用分层预算 + prompt tier 替代；
4. `terminal_image_capability`：Hermes 的 kitty/Ghostty/iTerm2/WezTerm/
   Konsole 全协议内联像素渲染属展示层，Tuan 保留协议探测与降级；
5. `diff_collapse_and_render`：Codex 全屏 TUI 内 Mermaid/LaTeX 与可折叠
   工具输出属其 Rust 渲染栈，Tuan 用 CLI diff + 风险向量/安全评分结构化输出；
6. `voice_and_question_ui`：Codex `/voice` 与 opencode Desktop Question UI
   依赖音频运行时 / 桌面前端，本地离线 CLI 不引入这些运行时。

这 6 条不是「假装对齐」，而是**说清等价在哪、边界在哪**；它们各自仍有
真实代码与证据路径，并计入该面的完备度。

## 6. 与既有两条线的关系

- **B 线（Claude Code）**：`parity_claude/` 99 模块对照，5 项硬判据达成 4 项，
  只差真实第三方自适应红队这一外部条件；见 `CLAUDE_PARITY.md`。
- **A 线（Codex TUI）**：`tui/parity/` 165 模块对齐 + 深度探针；本轮
  `terminal_experience` 面直接消费它的 `summary()`。
- **六边形线（本文件）**：把三上游最新版融成 6 面 30 模块，判据是
  「无短板 + 每面有超越点 + 均衡」，与「超越某个单一上游」是不同维度。

三条线共用同一条纪律：**改状态不算数，真实现 + 真接线 + 真跑探针才算数**。
