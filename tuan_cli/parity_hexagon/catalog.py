"""六边形能力目录：把三上游最新版融成 6 个面 × 30 个可核验模块。

状态（互斥，且必须能指向真实证据）::

    ahead     真实现 + 探针，且在某一点上比任一上游更强（写清超越点）
    aligned   与上游能力对齐，代码/测试/证据真实存在
    adapted   等价融合但有如实边界（本地化替代 / 不追平专属基础设施）；
             把边界逐条登记在 note 与 ``adapted_boundaries`` 里，不算短板
    gap       尚未落地（六边形判据要求必须为 0）

「六边形」不是「逐字复制三个上游」，而是**六个能力面都没有短板且彼此均衡**。
所以 ``adapted`` 是诚实的一等状态：能说清「等价在哪、边界在哪」比把
边界藏进 aligned 更可信。所有 evidence 路径由 ``validate()`` 逐个 stat。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Tuple

STATUS_AHEAD = "ahead"
STATUS_ALIGNED = "aligned"
STATUS_ADAPTED = "adapted"
STATUS_GAP = "gap"
STATUSES = (STATUS_AHEAD, STATUS_ALIGNED, STATUS_ADAPTED, STATUS_GAP)

# 六个面 = 六边形的六条边。顺序即雷达图顺序。
FACES: Tuple[Tuple[str, str, str], ...] = (
    ("session_continuity", "会话与网关", "Hermes 单 gateway / Codex 切换保状态 / opencode 断线自愈"),
    ("parallel_delegation", "并行与委派", "Codex /agents + worktree fork / Hermes delegate_task"),
    ("ecosystem_plugins", "插件与生态", "Hermes 1050+ 插件 / Codex /plugins / opencode MCP pool"),
    ("context_memory", "上下文与记忆", "Hermes @ 引用+MEMORY.md / opencode CLAUDE.md / Codex AGENTS.md"),
    ("cost_governance", "成本与治理", "Hermes spend limits / opencode Copilot Auto / Codex /usage"),
    ("terminal_experience", "终端与交互", "Hermes 内联图+/rewind / Codex /voice /theme / opencode Question UI"),
)
FACE_KEYS: Tuple[str, ...] = tuple(f[0] for f in FACES)


@dataclass(frozen=True)
class HModule:
    name: str
    face: str
    upstream: str                  # hermes | opencode | codex | 多源用 "+" 连接
    status: str
    evidence: Tuple[str, ...]
    note: str

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "face": self.face,
                "upstream": self.upstream, "status": self.status,
                "evidence": list(self.evidence), "note": self.note}


def M(name: str, face: str, upstream: str, status: str,
      evidence: Tuple[str, ...], note: str) -> HModule:
    return HModule(name, face, upstream, status, evidence, note)


TEST_HEX = "tests/test_parity_hexagon.py"

MODULES: Tuple[HModule, ...] = (
    # ------------------------------------------------ 1 会话与网关
    M("single_gateway_ownership", "session_continuity", "hermes+codex",
      STATUS_AHEAD,
      ("tuan_cli/core/remote_control.py", "tuan_cli/core/conversation_rewind.py",
       "tuan_cli/cli/cmd_remote.py", "tests/test_b9_remote_host.py", TEST_HEX),
      "会话托管 + resume 重连 + 重连上限/设备绑定哈希，一份持久状态面由 CLI/Web/通知"
      "共用；超越点：resume 明文不落盘、重连次数硬上限自动吊销，上游未给可核验上限"),
    M("conversation_rewind", "session_continuity", "hermes+opencode",
      STATUS_AHEAD,
      ("tuan_cli/core/conversation_rewind.py", TEST_HEX),
      "/rewind N 编辑重发与 fork N 独立分支，原会话逐字不变；分支从边界指令态起步"
      "以保住 prompt cache（opencode v2.5.0）；超越点：边界内容指纹 + 派生一致性"
      "校验，且只存哈希不存正文"),
    M("session_resume_reconnect", "session_continuity", "hermes+codex",
      STATUS_ALIGNED,
      ("tuan_cli/core/remote_control.py", "tests/test_b9_remote_host.py"),
      "host_session / reconnect / revoke_host 三子命令真接线，跨进程重启可重连"),
    M("checkpoint_rollback", "session_continuity", "hermes",
      STATUS_ALIGNED,
      ("tuan_cli/cli/cmd_checkpoint.py", "tuan_cli/app.py"),
      "检查点快照 + /rollback 与账本式 /undo 同一纪律面（结构化写入可回滚）"),
    M("cron_automation", "session_continuity", "hermes+opencode",
      STATUS_ALIGNED,
      ("tuan_cli/cli/cmd_cron.py", "tuan_cli/app.py"),
      "自然语言/cron 表达式调度、暂停恢复与结果推送；opencode Run now 语义由"
      "既有 cron 汇聚覆盖"),
    # ------------------------------------------------ 2 并行与委派
    M("delegation_schema_cost", "parallel_delegation", "hermes",
      STATUS_AHEAD,
      ("tuan_cli/core/spend_guard.py", TEST_HEX),
      "子 Agent 输出在交给下一工具前做 stdlib 最小 JSON Schema 校验，每次委派"
      "成本单独入账并进结果；超越点：校验器异常 fail-closed + 委派成本与硬上限"
      "同一账本（上游是「可选」校验与独立价格标签）"),
    M("background_subagents", "parallel_delegation", "opencode+codex",
      STATUS_ALIGNED,
      ("tuan_cli/cli/cmd_agents.py", "tuan_cli/org/governance.py",
       "tuan_cli/org/schema.py"),
      "后台子代理 / 团队编排与治理面；opencode v2.3.x 后台子代理默认开"),
    M("worktree_fork", "parallel_delegation", "codex",
      STATUS_ALIGNED,
      ("tuan_cli/arch/orchestration.py", "tuan_cli/backends/execution.py"),
      "git worktree 隔离与并行执行面，对应 Codex /fork 接托管 worktree"),
    M("agent_command_center", "parallel_delegation", "codex",
      STATUS_ADAPTED,
      ("tuan_cli/cli/cmd_agents.py", "tuan_cli/tui/parity/matrix.py"),
      "等价：命令面聚合运行任务与进度；边界：Codex 0.169.0 的全屏 multi-side-chat"
      "标签与指挥中心搜索是 Rust TUI 专属渲染，Tuan 以 A 线 165 模块对齐矩阵 + "
      "命令面替代，不追平其专属 UI"),
    M("retry_backoff", "parallel_delegation", "opencode",
      STATUS_ALIGNED,
      ("tuan_cli/core/retry.py", "tuan_cli/core/loop_driver.py"),
      "自动会话重试设上限并加抖动（opencode v1.18.17 抑制重试风暴语义）"),
    # ------------------------------------------------ 3 插件与生态
    M("mcp_connection_pool", "ecosystem_plugins", "opencode+codex",
      STATUS_AHEAD,
      ("tuan_cli/ecosystem/mcp_pool.py", TEST_HEX),
      "远程 MCP 跨目录共享单连接、pool:false 逐目录隔离、断线工具表保留 + "
      "下次调用受控重连；超越点：描述指纹漂移即 fail-closed 拒绝复用、重连上限"
      "自动吊销（opencode v2.5.0 / v2.4.5 + Codex 0.173.0 的合流）"),
    M("plugin_use_policy", "ecosystem_plugins", "opencode",
      STATUS_AHEAD,
      ("tuan_cli/config/plugin_use_policy.py", TEST_HEX),
      "plugin.use 对 npm 实际安装源（aliases / .. 路径 / Git 源）规范化后逐一比对；"
      "超越点：未知形态与路径逃逸 fail-closed、策略项本身非法也拒绝，且校验器"
      "绝不执行 npm/git 子进程"),
    M("managed_dropins", "ecosystem_plugins", "hermes+opencode",
      STATUS_ALIGNED,
      ("tuan_cli/config/managed_dropins.py", "tests/test_b7_managed_dropins.py"),
      "组织下发清单 sha256 固定、装载前漂移复检、吊销与 required 锁定"),
    M("plugin_catalog_governance", "ecosystem_plugins", "hermes+codex",
      STATUS_ALIGNED,
      ("tuan_cli/cli/cmd_ecosystem.py", "tuan_cli/config/managed.py",
       "tuan_cli/skills/integrity.py"),
      "插件目录 / 完整性指纹 / 权限域唯一真值源；Codex 0.177.0 /plugins 提及面"
      "由 ecosystem 命令面覆盖"),
    M("acp_editor_integration", "ecosystem_plugins", "hermes+codex",
      STATUS_ADAPTED,
      ("tuan_cli/acp/protocol.py", "tuan_cli/acp/version.py",
       "tuan_cli/ecosystem/detect.py"),
      "等价：ACP 协议版本面 + 多生态桥接探测；边界：Hermes 单 gateway 直接服务"
      "ACP 编辑器客户端的实时会话所有权，Tuan 以协议层 + 本地会话状态面替代，"
      "不引入常驻 gateway 守护进程"),
    # ------------------------------------------------ 4 上下文与记忆
    M("project_mentions", "context_memory", "hermes",
      STATUS_AHEAD,
      ("tuan_cli/memory/project_mentions.py", "tests/test_b4_project_mentions.py"),
      "@ 文件提及受控展开 + 大文件覆盖保护；超越点：路径穿越/敏感名/总量/递归/"
      "循环五重硬约束与结构化拒绝留痕，且只做文本展开不解析引用文件里的指令语义"),
    M("layered_project_instructions", "context_memory", "hermes+opencode+codex",
      STATUS_ALIGNED,
      ("tuan_cli/core/prompts.py", "tuan_cli/config/defaults.py"),
      "用户全局→项目祖先→工作区根三层指令合并，兼容 AGENTS.md / CLAUDE.md / "
      "TUAN.md，单文件字节上限与 InstructionsLoaded hook"),
    M("persistent_memory", "context_memory", "hermes",
      STATUS_ALIGNED,
      ("tuan_cli/memory/store.py", "tuan_cli/memory/memory_notes.py"),
      "MEMORY.md / USER.md 型有界持久记忆 + FTS5 结构化长期记忆注入上限"),
    M("context_file_discovery", "context_memory", "hermes+opencode",
      STATUS_ALIGNED,
      ("tuan_cli/ecosystem/detect.py", "tuan_cli/cli/cmd_doctor.py"),
      "项目上下文文件发现与可读性/体积/编码体检（doctor project 检查项）"),
    M("knowledge_graph", "context_memory", "codex",
      STATUS_ADAPTED,
      ("tuan_cli/context/knowledge_graph.py", "tuan_cli/cli/cmd_prompt.py"),
      "等价：代码库地图/知识图谱注入预算面；边界：Codex 0.177.0 的 5 分钟项目"
      "指令加载超时与托管元数据保护属其运行时实现细节，Tuan 用分层预算 + "
      "prompt tier 替代，如实登记不冒充同一实现"),
    # ------------------------------------------------ 5 成本与治理
    M("paid_tool_spend_limit", "cost_governance", "hermes+opencode",
      STATUS_AHEAD,
      ("tuan_cli/core/spend_guard.py", TEST_HEX),
      "付费工具标价 + 每会话硬支出上限、审批提示可读到已花费/上限/剩余；"
      "超越点：YOLO 仍不绕过且委派成本与工具成本共用同一账本 + 结构化审计"),
    M("budget_cost_observability", "cost_governance", "codex+opencode",
      STATUS_ALIGNED,
      ("tuan_cli/cli/cmd_cost.py", "tuan_cli/cli/cmd_config.py"),
      "/usage 型用量活动与成本可观测；opencode Copilot Auto 三级档位由既有"
      "模型/供应商选择器与配置层承载"),
    M("managed_remote_access_policy", "cost_governance", "opencode",
      STATUS_ALIGNED,
      ("tuan_cli/config/plugin_use_policy.py", "tuan_cli/config/managed.py"),
      "deny.experimental.server.pair(*) 等价企业策略：禁远程配对但保留本地访问，"
      "managed config 从机器而非启动环境解析"),
    M("fail_closed_default", "cost_governance", "opencode+codex",
      STATUS_ALIGNED,
      ("tuan_cli/core/write_boundary.py", "tuan_cli/sandbox/egress_plan.py",
       "tuan_cli/config/security_schema.py"),
      "坏配置 / 无法证明合规 / 后端异常一律结构化拒绝，不静默降级放行"),
    M("audit_chain_aead", "cost_governance", "codex+hermes",
      STATUS_ALIGNED,
      ("tuan_cli/harden/crypto_provider.py", "tuan_cli/audit/store.py",
       "tuan_cli/parity_claude/external_attestation.py"),
      "HMAC 篡改检出 + AEAD 原始 blob round-trip；托管凭据导出 OTel 信号由"
      "既有审计/通知面覆盖，第三方红队证据入口不可自封"),
    # ------------------------------------------------ 6 终端与交互
    M("terminal_image_capability", "terminal_experience", "hermes",
      STATUS_ADAPTED,
      ("tuan_cli/tui/inputkit/custom_terminal.py",
       "tuan_cli/tui/inputkit/terminal_program_status.py"),
      "等价：终端图像协议能力探测与降级面；边界：Hermes v0.23.0 的 kitty/"
      "Ghostty/iTerm2/WezTerm/Konsole 全协议内联像素渲染属展示层，Tuan 以"
      "安全/离线优先保留协议探测与降级，不追平全协议渲染"),
    M("slash_command_completion", "terminal_experience", "codex+opencode",
      STATUS_AHEAD,
      ("tuan_cli/cli/cmd_slash.py", "tuan_cli/tui/slashmenu.py",
       "scripts/gen_command_registry.py", "tests/test_parity_hexagon.py"),
      "98 项斜杠命令注册表与 Tab 补全面（Codex 0.172.0 参数补全 / opencode "
      "命令面板）；超越点：gen_command_registry.py --check 把注册表与 "
      "_handle_slash 分派做 1:1 自动一致性门禁，命令面漂移直接判红，"
      "上游 Tab 补全没有同款可核验一致性锁"),
    M("theme_and_layout", "terminal_experience", "codex+opencode",
      STATUS_ALIGNED,
      ("tuan_cli/tui/parity/keymap.py", "tuan_cli/tui/parity/i18n.py",
       "tuan_cli/tui/parity/upstream_spec.py"),
      "主题/键位/布局常量与本地化提示；A 线 165 模块 Codex TUI 对齐矩阵"),
    M("diff_collapse_and_render", "terminal_experience", "codex",
      STATUS_ADAPTED,
      ("tuan_cli/cli/cmd_diff.py", "tuan_cli/ext/risk_vector.py",
       "tuan_cli/ext/safety_score.py"),
      "等价：diff 预览、影响面/爆炸半径可读呈现；边界：Codex 全屏 TUI 内"
      "Mermaid/LaTeX 渲染与可折叠工具输出属其 Rust 渲染栈，Tuan 以 CLI diff + "
      "impact 结构化输出替代，如实登记"),
    M("voice_and_question_ui", "terminal_experience", "codex+opencode",
      STATUS_ADAPTED,
      ("tuan_cli/ecosystem/mcp_server.py", "tuan_cli/core/expert_agents.py",
       "tuan_cli/cli/cmd_help.py"),
      "等价：语音能力模型发现面 + 帮助/交互确认面；边界：Codex /voice 双向语音"
      "与 opencode v2.4.5 Desktop Question UI 依赖音频运行时/桌面前端，Tuan 本地"
      "离线 CLI 不引入这些运行时，不冒充已对齐"),
)


def adapted_boundaries() -> Tuple[Dict[str, str], ...]:
    """逐条列出「等价融合但不追平」的边界（报告里显式呈现，不藏）。"""
    return tuple({"module": m.name, "face": m.face, "note": m.note}
                 for m in MODULES if m.status == STATUS_ADAPTED)


def by_face() -> Dict[str, Tuple[HModule, ...]]:
    return {k: tuple(m for m in MODULES if m.face == k) for k in FACE_KEYS}


def validate_paths(repo_root: Any) -> list[str]:
    """每个 evidence 路径必须真实存在（不许指向想象中的文件）。"""
    from pathlib import Path
    root = Path(repo_root)
    problems: list[str] = []
    for m in MODULES:
        if m.face not in FACE_KEYS:
            problems.append(f"{m.name} 的 face 不在六面内")
        if m.status not in STATUSES:
            problems.append(f"{m.name} 的状态非法")
        if not m.evidence:
            problems.append(f"{m.name} 没有证据路径")
        for p in m.evidence:
            if not (root / p).exists():
                problems.append(f"{m.name} 证据不存在: {p}")
    for m in MODULES:
        for src in str(m.upstream).split("+"):
            if src not in ("hermes", "opencode", "codex"):
                problems.append(f"{m.name} 上游标记非法: {src}")
    return problems


__all__ = ["FACES", "FACE_KEYS", "HModule", "MODULES", "STATUSES",
           "STATUS_AHEAD", "STATUS_ALIGNED", "STATUS_ADAPTED", "STATUS_GAP",
           "adapted_boundaries", "by_face", "validate_paths"]
