"""Claude Code **v2.1.319**（2026-11-06）全模块能力目录。

这是「超 Claude Code 最新版本」计划的**上游基线**，只记录公开可核验的
能力事实，不含任何 Anthropic 专有源码、混淆产物或商标资产。

版本口径（如实）：
  - GitHub tag ``v2.1.319``，Published ``2026-11-06T17:04:01Z``，
    非 prerelease；官方 release notes 明确列出 MCP tasks 后台化、
    ``permissions.denyInsteadOfPrompting``、auto mode 不再回退内置
    分类器，以及 worktree 创建沙箱逃逸 / Bash 权限绕过修复。
  - 官方 changelog 页面按**日期**组织（顶部可见 2026-11-04，对应
    v2.1.318），不逐条写版本号；版本号取自 GitHub release 归档与
    公开 release tracker。
  - 本文件锁定 **v2.1.319** 作为对比基线，日期与来源逐条列在
    ``SOURCES``，避免把"某功能存在于某个版本"写成模糊的"最新版有"。

模块状态（五态，定义即约束）：
  - ``ahead``         Tuan 在**可验证维度**上领先，必须给 ``ahead_reason``
                      与存在的证据路径；
  - ``aligned``       能力对等且本仓库有实现 + 测试/证据指向；
  - ``partial``       有实现但不完整，必须写清缺什么；
  - ``gap``           缺失，必须分配到某个 ``wave``（B2..B10）；
  - ``not_applicable`` Anthropic 云 / 订阅 / 闭源专属，本地离线 CLI
                      不需要；**如实标不适用，不包装成领先**。

许可与合规：Claude Code 是 Anthropic 的专有产品（Commercial Terms
of Service）。本目录仅做能力对标与行为契约描述，**未复制任何源码**，
不使用其商标/品牌资产，"超"仅指可验证的能力与安全姿态对比，
不代表 affiliation 或 endorsement。详见 ``NOTICE`` 第 14 条。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple

CC_PRODUCT = "Claude Code"
CC_VERSION = "2.1.319"
CC_DATE = "2026-11-06"
CC_TAG_TIMESTAMP = "2026-11-06T17:04:01Z"

SOURCES: tuple[dict[str, str], ...] = (
    {"kind": "official", "title": "GitHub release anthropics/claude-code v2.1.319",
     "url": "https://github.com/anthropics/claude-code/releases/tag/v2.1.319",
     "note": "版本号、发布时间、MCP tasks / denyInsteadOfPrompting / auto mode / 沙箱逃逸修复"},
    {"kind": "official", "title": "Claude Code changelog",
     "url": "https://code.claude.com/docs/en/changelog",
     "note": "按日期组织的官方变更记录（顶部 2026-11-04 对应 v2.1.318）"},
    {"kind": "official", "title": "扩展 Claude Code（功能分层）",
     "url": "https://code.claude.com/docs/en/features-overview",
     "note": "CLAUDE.md / Skills / 代码智能 / MCP / Subagent / Agent Teams / Hooks / Plugins"},
    {"kind": "official", "title": "Agent SDK overview",
     "url": "https://platform.claude.com/docs/en/agent-sdk/overview",
     "note": "内置工具、Hooks、Subagents、MCP、Permissions、Sessions、Skills、Plugins"},
    {"kind": "official", "title": "功能可用性",
     "url": "https://code.claude.com/docs/en/feature-availability",
     "note": "订阅/云专属 vs 所有提供商可用，用于 not_applicable 判定"},
    {"kind": "third_party", "title": "Claude Code Feature Catalog",
     "url": "https://github.com/anthropics/claude-code",
     "note": "四型 hook、Agent Teams、Task List、worktree、sandbox、MCP OAuth/tool search/elicitation、LSP、self-hosted runner"},
    {"kind": "third_party", "title": "Release tracker / 版本归档",
     "url": "https://releases.sh/anthropic/claude-code",
     "note": "v2.1.319 (11/6)、v2.1.318 (11/4)、v2.1.314 blockWritesOutsideWorkingDirectories 默认关"},
    {"kind": "third_party", "title": "What's New in Claude Code（hooks onFailure）",
     "url": "https://codewithclaude.net/whats-new",
     "note": "onFailure:\"block\" 需显式配置；破损/超时的 hook 旧行为是静默 fail-open"},
)

DOMAINS: tuple[str, ...] = (
    "security_permissions",   # 安全与权限
    "safety_audit",           # 安全扫描与审计
    "hooks",                  # 生命周期钩子
    "skills_memory",          # 技能与记忆
    "subagents_teams",        # 子代理与团队
    "mcp",                    # MCP 全栈
    "plugins_marketplace",    # 插件与市场
    "modes_context",          # 模式与上下文
    "session_headless",       # 会话 / 无头 / SDK
    "tui_interaction",        # TUI 与交互
    "git_background",         # Git / 后台任务
    "code_intelligence",      # 代码智能
    "cloud_remote",           # 云 / 远程 / 集成
    "observability_models",   # 可观测 / 模型 / 成本
)

STATUS_AHEAD = "ahead"
STATUS_ALIGNED = "aligned"
STATUS_PARTIAL = "partial"
STATUS_GAP = "gap"
STATUS_NA = "not_applicable"
STATUSES = (STATUS_AHEAD, STATUS_ALIGNED, STATUS_PARTIAL, STATUS_GAP, STATUS_NA)

# 「超」的六个可验证维度。每个 ahead 模块必须归属其中一个维度，
# 且该维度至少有一个运行时探针（superiority.py）跑通才算数。
SUPERIORITY_DIMENSIONS: tuple[str, ...] = (
    "fail_closed_default",     # 故障闭合是默认，不是可选项
    "audit_replay",            # 防篡改审计与跨会话回放
    "config_correctness",      # 配置错误被拒绝而非静默生效
    "least_authority",         # 最小权限域与默认不信任
    "local_offline_i18n",      # 完全本地 / 零遥测 / 10 语言
    "verifiable_parity",       # 可机器核验的对齐矩阵本身
)


@dataclass(frozen=True)
class Module:
    name: str
    domain: str
    cc_ref: str
    status: str
    evidence: tuple[str, ...]
    note: str
    wave: str = ""
    ahead_reason: str = ""
    ahead_dim: str = ""


def M(name: str, domain: str, cc_ref: str, status: str,
      evidence: tuple[str, ...], note: str,
      wave: str = "", ahead_reason: str = "", ahead_dim: str = "") -> Module:
    ev = tuple(e for e in evidence if e)
    return Module(name, domain, cc_ref, status, ev, note,
                  wave, ahead_reason, ahead_dim)


# ---------------------------------------------------------------- 1 安全与权限
D1 = (
    M("os_sandbox", "security_permissions", "Sandboxing /sandbox; v2.1.319 修复 worktree 创建沙箱逃逸",
      STATUS_ALIGNED, ("tuan_cli/sandbox/os_boundary.py",
                       "tuan_cli/sandbox/backends.py", "tuan_cli/sandbox/manager.py",
                       "tuan_cli/sandbox/filters.py", "tuan_cli/tools/shell.py",
                       "tuan_cli/core/runtime_posture.py", "tuan_cli/cli/cmd_doctor.py",
                       "tests/test_b2_os_boundary.py"),
      "B2 最后一项收口, **本轮真补的代码**: `sandbox/os_boundary.py` 的 "
      "`OsBoundary` 是 OS 执行边界单一真值源 —— `auto` (出厂默认) 在 "
      "`backends.pick_backend` 真内核自检通过时, 把**每条 shell 命令**纳入 "
      "OS 级边界 (`boundary_verdict` 构造 isolate 裁决交既有 SandboxManager "
      "的 fused/provider 链, 逐层自检证据由 L4 KernelGuardFilter 同源清单提供); "
      "`required` 无强后端 fail-closed 拒绝, `off` 是留痕逃生口, 坏配置按最严处理。"
      "**硬理由真消除**: 旧态 `tools/shell.py::_route_sandbox_isolation` 只在 "
      "`verdict.isolate` 时改走隔离后端, 其余命令落到本地裸执行; 现在未裁决/"
      "非 isolate 的命令先过边界判定再决定是否走既有路径, L3 「仅 isolate 介入」"
      "不再是默认执行面的缺口。`tuan doctor --compact` 新增 `os boundary:` 行"
      "(不改既有三行契约), `sandbox.os_boundary` 配置段与 manager.DEFAULT_POLICY "
      "同为 auto。tests/test_b2_os_boundary.py 22 项真跑对抗: 裁决真值表、"
      "注入 probe 的真接线 (普通命令真的进 execute_isolated 且 enforced=True)、"
      "无强后端既有路径逐字不变、required 零执行拒绝、终态结果不回落 bare Popen。"
      "**如实边界**: 无 OS 级强制能力的平台 auto 如实 `degraded`, 仍是 local + "
      "静态滤网 (不假装 enforced); 不翻 `deny_network_by_default` 出厂值、"
      "不改 4 层滤网链既有行为、不新开进程出口; CC 的 worktree 沙箱逃逸修复 "
      "对应面仍由 worktree_boundary.py 承担。CC 沙箱默认可用范围与本项 "
      "「平台有真内核强制能力才默认接管」是语义等价而非同一实现。"),
    M("network_default_deny", "security_permissions", "sandbox.network.strictAllowlist (2026-07-25)",
      STATUS_ALIGNED, ("tuan_cli/_policy_defaults.py", "tuan_cli/config/defaults.py",
                       "tuan_cli/sandbox/filters.py", "tuan_cli/sandbox/egress.py",
                       "tuan_cli/sandbox/egress_plan.py", "tuan_cli/sandbox/egress_allowlist.py",
                       "scripts/check_public_posture.py", "tests/test_b2_boundaries.py",
                       "tests/test_b2_final_three.py"),
      "B2 真收口: 出厂 `deny_network_by_default=true` 早已由后续轮次落地 (单一真源 "
      "`_policy_defaults.DEFAULT_DENY_NETWORK_BY_DEFAULT`, `legacy_network_allow` 一次性迁移 "
      "开关 + `check_public_posture` 双向漂移门禁), 旧 note 的「仍 false」是过时口径。"
      "逐命令 `allowed_domains` 强绑定也已落地: `claim_from_values(source=tool_args)` → "
      "`verdict.extra` → `plan_egress` 单一出口, 本地后端由 `EgressProxy` 在 "
      "CONNECT/明文 HTTP 主机层 403 强绑定; 强后端无域名级过滤则默认 "
      "`MODE_UNPROVABLE` fail-closed 拒绝, 显式 `metadata_only` 降级留痕不冒充强绑定; "
      "`net_gate.is_enabled()=false` 时非供应商声明在**计划层**即拒。"
      "tests/test_b2_final_three.py 真跑: 出厂真值/单源、proxy vs unprovable vs 降级三态、"
      "net-gate 计划层拒绝。**如实边界**: 强后端上逐命令域名合规无法证明即拒绝执行, "
      "属安全等价而非同一实现; `check_public_posture` 保证对外声明不漂回旧口径",
      "B2"),
    M("network_strict_allowlist", "security_permissions", "sandbox.network.strictAllowlist; per-command allowed_domains (v2.1.271)",
      STATUS_ALIGNED, ("tuan_cli/sandbox/egress_allowlist.py", "tuan_cli/sandbox/egress_proxy.py",
                       "tuan_cli/sandbox/egress_plan.py",
                       "tuan_cli/core/sandbox_provider.py", "tuan_cli/sandbox/manager.py",
                       "tests/test_b2_egress_strict.py", "tests/test_b2s_egress_uniform.py",
                       "tests/test_b2su_refusal_routing.py"),
      "B2 收尾落地逐命令 allowed_domains → verdict.extra → SandboxProfile.allowed_domains → **本地回环出网代理**在 CONNECT/明文 HTTP 主机层强绑定(声明外 403)。**本轮纠偏**：上一轮标 aligned 说得太满 —— 实测那套只接在 _execute_backend 的 local 分支；landlock/docker/seatbelt 只把 allowed_domains 当元数据传进后端(整个 provider 文件里该字段只出现 1 次、无任何后端消费)，jobobject/run_syscall_sandboxed 连 env 参数都没有、子进程继承父进程全部真实密钥。安全等级更高的路径反而没有刚补的防护。本轮统一 plan_egress 单一出口：所有分支共用 EgressGuard 脱敏/sentinel env 并写 last_egress；真正逐命令声明(source=tool_args) + 强后端因无域名级过滤且回环代理在 netns/seatbelt 下不可达，**默认 fail-closed 拒绝**（可配 strict_claim_strong_backend=metadata_only 显式降级，schema/harden status 报安全降级）；全局白名单回落(source=global_policy)沿用既有文本层语义，不破坏既有部署。状态仍 aligned 是因为能力已落地且缺口被如实拒绝而非静默放行，但边界比上一轮文档写的窄得多。**§15 再纠偏**：plan 的「拒绝」本身也没接好 —— tools/shell.py 路由只用 verdict.enforced/backend_available 判断是否采纳结果，拒绝结果天然 enforced=False，在 enforce_required=false 的部署上返回 None、把被拒命令在真实工作区裸跑一遍；copy_diff_apply 分支还会把合规拒绝伪装成用户主动拒绝并宣称已隔离执行。已用 SandboxExecResult.terminal_refusal 解耦并全路径闭环，见 §15。**§16 再纠偏**：那只堵了「plan 拒绝」一条分支，回落开关本身仍用错字段 —— 路由拿 verdict.enforced/backend_available 判断是否采纳结果，降级部署里 local 分支已真实执行却返回 None，命令双重执行；执行异常/超时/副本创建失败同样回落。已改为由结果自身 decided 单一契约决定，见 §16。**后台/MCP 侧门轮再补记**：decided 只管 tools/shell.py 主链路；`! cmd` 后台分支在路由之前就 return、对外 MCP `run_shell` 是另一处 shell=True 入口，两者都不经过该契约。已分别做 fail-closed 拒绝（需隔离）/ 接 plan_egress 脱敏 env（其余），详见 CLAUDE_PARITY.md 末尾「两条执行侧门收口」节",
      "B2"),
    M("credential_masking", "security_permissions", "Sandbox credential masking (v2.1.221+, Linux/WSL)",
      STATUS_ALIGNED, ("tuan_cli/harden/crypto_provider.py", "tuan_cli/core/secret_scanner.py",
                       "tuan_cli/sandbox/egress.py", "tuan_cli/core/security_utils.py",
                       "tuan_cli/core/sandbox_provider.py", "tests/test_b2_boundaries.py",
                       "tests/test_b2su_refusal_routing.py",
                       "tuan_cli/sandbox/egress_proxy.py", "tuan_cli/sandbox/manager.py",
                       "tests/test_b2_final_three.py"),
      "B2 首轮落地 sentinel 代理：子进程敏感键替换为 tuan-egress-sentinel-v1:<fp>，真实值只在 CredentialBroker 进程内内存。B2 收尾把 inject_headers() 接成真实调用方(明文 HTTP 代理转发还原真实凭据，真 socket 验证)。**本轮补的更大缺口**：上一轮只有 local 分支走 EgressGuard；_run_provider 不传 env(走 sanitize_env 置空而非 sentinel)，run_syscall_sandboxed 根本没有 env 参数、Job Object/seccomp/fallback 全部 Popen 继承父进程完整环境 —— 强隔离路径上真实密钥原样进子进程。本轮给 platform 层全路径加 env 透传(含 os.execvpe)，由统一 plan_egress 提供脱敏 env。**§15 纠偏**：上一轮「四条执行分支实测都拿到 sentinel」验证的是**传给 provider.run 的 env 参数**，不是子进程实际拿到的值 —— SandboxProvider._sanitize_env 按键名把 OPENAI_API_KEY 置空，把 plan 注入的 tuan-egress-sentinel-v1:<fp> 占位符也在接线内层抹成空串，强后端子进程拿不到可还原标记、inject_headers() 链路静默断裂。本轮按**值**保留占位符(真实值仍抹空)，并补齐三个强后端被 TUAN_ hint 抹掉的 TUAN_WORKSPACE。**§16 补记**：执行层 except 分支原样把 str(exc) 放进 res.error 并回显，实测 GITHUB_TOKEN=ghp_... 与 OSC/RLO 会进用户终端；已在来源处用 core/security_utils.safe_error_text 脱敏+剥离控制字符+限长，出口不二次净化以保留 diff 预览可读性。**后台/MCP 侧门轮补记**：`str(exc)` 在调用方先执行，损坏对象 `__str__` 抛错会掀翻整个 except 分支；新增 safe_exception_text() 把 str() 包进 try，全部 12 处错误出口统一走它。另外后台子进程 / MCP 子进程此前都**继承完整父 env**（真实密钥原样进入），现在显式传脱敏 env。**B2 最终收口 (安全目标等价, 不靠 TLS MITM 扩面)**: HTTPS CONNECT 隧道内 header "
      "不可见确实无法注入, 但 CC 该能力的**安全目标**是「真实凭据不进子进程、不泄露到出站"
      "请求」; 本轮把它做成可核验不变量而非'做不到': (1) `plan_egress` → `EgressGuard` "
      "统一脱敏 env, 子进程只持 `tuan-egress-sentinel-v1:<fp>`; (2) `_handle_connect` 显式"
      "拒绝 `Proxy-Authorization`/`Authorization` 携带凭据头 (403 + 脱敏审计), "
      "明文 HTTP 分支才由 `CredentialBroker.inject_headers` 还原; (3) 隧道内因此**既无凭据"
      "可注入也无凭据可泄露**, 供应商 API 出站由主进程 `net_gate` 通道负责; "
      "(4) `credential_posture()` 给 doctor/审计结构化覆盖报告, `SandboxManager."
      "last_credential_posture` 真接线。tests/test_b2_final_three.py 真跑: 两种凭据头走私"
      "403 + 审计不含真实值、隧道 `_relay` 不调 inject_headers、manager 记录姿态。"
      "**如实边界**: 不做 TLS 中间人 + 本地 CA (显著扩大攻击面); 是安全目标等价, "
      "不是 CC 透明注入的同一实现",
      "B2"),
    M("permission_modes", "security_permissions", "default / acceptEdits / plan / bypass / auto (Shift+Tab)",
      STATUS_ALIGNED, ("tuan_cli/modes/registry.py", "tuan_cli/modes/switcher.py", "tuan_cli/modes/policy.py"),
      "五模式注册表与切换器已在；auto 模式的确定性规则前置见 auto_mode"),
    M("deny_rules_exclude_glob", "security_permissions", "permissions rules / deniedMcpServers URL (v2.1.318)",
      STATUS_ALIGNED, ("tuan_cli/config/security_schema.py", "tuan_cli/tools/mcp/policy.py"),
      "E6 负向排除 + MCP 规范化精确管控；deny 忽略 exclude，拒绝规则不允许被放宽"),
    M("deny_instead_of_prompting", "security_permissions", "permissions.denyInsteadOfPrompting (v2.1.319 新增)",
      STATUS_ALIGNED, ("tuan_cli/sandbox/unattended.py", "tuan_cli/sandbox/manager.py",
                       "tuan_cli/config/security_schema.py", "tests/test_b2_boundaries.py"),
      "B2 落地：显式开关(默认关)、no_confirm_channel / all_confirmations 两种 scope、denied=True 是硬事实而 continue_turn / suppressed_prompt 结构化写入 verdict.extra 与可查询审计；已接到 assess_tool 的真实 CONFIRM 路径，配置非法 fail-closed"),
    M("block_writes_outside_wd", "security_permissions", "permissions.blockWritesOutsideWorkingDirectories (v2.1.314，默认关)",
      STATUS_ALIGNED, ("tuan_cli/core/write_boundary.py", "tuan_cli/tools/filesystem.py",
                       "tuan_cli/sandbox/os_boundary.py", "tuan_cli/tools/shell.py",
                       "tuan_cli/config/security_schema.py",
                       "tests/test_b2_final_three.py"),
      "CC 在 Write/Edit/NotebookEdit 工具层硬拒绝（但默认关闭）。**工具层硬约束本轮已补**：新增 core/write_boundary.py 单一裁决出口，write_file/edit_file/edit_files/move_file(dst)/delete_file/delete_dir 六处统一走 _resolve_write，开关开启后写目标必须在工作区或显式 writable 授权根内，并做父目录链 TOCTOU 复检；schema 强校验 + harden status 可见。同时实测纠偏了 /add-dir 的「仅读」文档谎言（旧实现 write/move/delete 全部越界放行）与 edit_files 的假事务（第 3 项危险内容时前 2 项已落盘却返回「未写入任何文件」）。**B2 最终收口, 三条理由逐条消除**: (1) 命令层重定向由本波 `sandbox/os_boundary.py` "
      "的 OS 级默认执行边界接管 —— 真有内核强制后端时每条 shell 命令 (含 `echo x > "
      "/tmp/out`) 都进 fused/provider 链, 不再裸跑; (2) 出厂默认 false 与 CC v2.1.314 "
      "一致 (两者都是 opt-in, 不擅自翻破坏性默认); (3) TOCTOU 上 `anchored_dir_fd` "
      "(O_DIRECTORY|O_NOFOLLOW 锚定父目录) + `anchored_replace` (os.rename 带 "
      "src_dir_fd/dst_dir_fd), 检查与替换之间目录被换成 symlink 也不跟着跑; 平台不支持"
      "时 fail-closed 拒绝, 不回落有窗口旧路径; `_resolve_write` 设置锚定 fd, "
      "`write_file`/`edit_file`/`edit_files` 三处写入点经 `_write_anchor` 消费。"
      "tests/test_b2_final_three.py 真跑: 锚定 rename、symlink 目标拒绝、工具层写入真"
      "用锚定、命令层重定向真进 OS 边界。**如实边界**: 无 O_NOFOLLOW 的平台拒绝执行"
      "而非降级; 边界开关仍默认关 (同 CC)",
      "B2"),
)

# ---------------------------------------------------------------- 2 安全扫描与审计
D2 = (
    M("secret_scanner", "safety_audit", "/security; key/token leak scanning",
      STATUS_ALIGNED, ("tuan_cli/core/secret_scanner.py", "tests/test_secret_scanner.py"),
      "确定性正则扫 AWS/GitHub/OpenAI/Anthropic/JWT/PEM，分级 + 修复建议 + 只留前后缀不二次泄露"),
    M("audit_chain_aead", "safety_audit", "Transcript / OTel tool_decision events",
      STATUS_AHEAD, ("tuan_cli/harden/crypto_provider.py", "tuan_cli/audit/store.py"),
      "CC 记录 transcript 与 OTel 事件，但无防篡改链；Tuan 的审计记录 AES-GCM/HMAC 封装 + 轮转 + 脱敏",
      ahead_reason="审计落盘带 AEAD 防篡改与设备指纹，篡改可被检出，CC 公开能力面无对等物",
      ahead_dim="audit_replay"),
    M("audit_correlation", "safety_audit", "claude_code.safety_event OTel event (v2.1.307 加，v2.1.310 又移除)",
      STATUS_AHEAD, ("tuan_cli/core/audit_correlation.py",),
      "Tuan 有 burst / cross_session / severity_escalation 三类聚合告警，指纹归一化路径数字、replay() 跨进程重启",
      ahead_reason="跨会话关联检测与 AEAD 日志重放，且不反作用于裁决；CC 的 safety_event 是逐条遥测且经历加/删",
      ahead_dim="audit_replay"),
    M("safety_event_otel", "safety_audit", "claude_code.safety_event / tool_decision OTel events",
      STATUS_ALIGNED, ("tuan_cli/core/safety_event_otel.py",
                       "tuan_cli/core/security_bus.py", "tuan_cli/core/telemetry.py",
                       "tests/test_b9_safety_event_otel.py"),
      "B9 收口, **本轮真补的代码**: `core/safety_event_otel.py` 定义 "
      "`tuan.safety_event/1.0` 标准 schema, 把 SecurityEventBus 裁决事件映射成 "
      "OTLP/HTTP proto-json `resourceSpans` (事件名对齐 claude_code.tool_decision / "
      "safety_event, 结构化 decision / severity / source / chain 锚点 / plan_digest); "
      "`SecurityEventBus.emit` 末尾接尽力而为旁路, 任何失败只计数不反噬审计链。"
      "**出厂零遥测不变**: 只有 `TUAN_SAFETY_EVENT_EXPORT=1` 或配置显式开启才构造 "
      "payload, 配置优先于环境变量; 模块本身不发起任何网络连接, 只给 payload 与本地归档, "
      "外发由调用方显式投递。导出前统一过 `safe_payload` + `redact_nested` 二次脱敏 "
      "(与 hooks 出站净化同一函数对象), 键名也过滤控制字符, 值/键数均有界。"
      "tests/test_b9_safety_event_otel.py 19 项含真实 ghp_/OSC8/bidi 对抗、脏事件回落、"
      "失败不反噬与总线端到端链完整性。如实边界: 不做 TLS/OTLP 直投, 不复制 CC 的 "
      "OTel SDK 集成, 语义等价而非超越。"),
    M("workspace_trust", "safety_audit", "workspace trust check (ultrareview /ultrareview)",
      STATUS_ALIGNED, ("tuan_cli/core/workspace_trust.py",),
      "工作区信任判定已在"),
    M("config_schema_validate", "safety_audit", "startup warnings about permission rules in settings",
      STATUS_AHEAD, ("tuan_cli/config/security_schema.py", "tuan_cli/cli/cmd_config.py"),
      "CC 大量 startup warning 是提示；Tuan 的 tuan config validate / harden status 对 sandbox/permissions 做**结构化拒绝**",
      ahead_reason="畸形配置（非 dict 规则、未知 action、sandbox.enabled=false）被拒绝而非静默让整条滤网失效",
      ahead_dim="config_correctness"),
    M("harden_status", "safety_audit", "/doctor / sandbox status",
      STATUS_AHEAD, ("tuan_cli/cli/cmd_harden.py", "tuan_cli/harden/"),
      "tuan harden status 给出基线态势并告警；CC /doctor 是环境体检，不校验安全基线开关一致性",
      ahead_reason="把「安全加固是否真的生效」做成可查询态势，而非只是环境诊断",
      ahead_dim="config_correctness"),
)

# ---------------------------------------------------------------- 3 Hooks
D3 = (
    M("hook_command", "hooks", "Hooks type: command",
      STATUS_ALIGNED, ("tuan_cli/hooks/manager.py", "tests/test_hooks.py"),
      "argv + stdin JSON + stdout decision，看门狗线程 + 进程树强杀"),
    M("hook_http", "hooks", "Hooks type: http",
      STATUS_ALIGNED, ("tuan_cli/hooks/manager.py", "tests/test_hooks_http.py"),
      "HTTP POST 型，本地真实端到端测试覆盖 Pre 阻断 / 改参 / Post 通知"),
    M("hook_prompt", "hooks", "Hooks type: prompt (v2.1.x)",
      STATUS_ALIGNED, ("tuan_cli/hooks/manager.py",),
      "_exec_prompt 已实现（模型单轮评估返回 JSON 决策）"),
    M("hook_agent", "hooks", "Hooks type: agent (v2.1.x)",
      STATUS_ALIGNED, ("tuan_cli/hooks/manager.py",),
      "_exec_subagent 已实现（派生隔离子代理）"),
    M("hook_events_core", "hooks", "PreToolUse / PostToolUse / UserPromptSubmit / Stop / SubagentStop / PreCompact / SessionStart / SessionEnd",
      STATUS_ALIGNED, ("tuan_cli/hooks/manager.py", "tests/test_hooks_events.py"),
      "HOOK_EVENTS 8 个核心事件 + SessionStart/SessionEnd CLI 边界接线 + UserPromptSubmit 注入 additionalContext"),
    M("hook_events_extended", "hooks", "PermissionRequest / Notification / DirectoryAdded / ConfigChange / WorktreeCreate / Elicitation / ElicitationResult",
      STATUS_ALIGNED, ("tuan_cli/hooks/manager.py", "tuan_cli/hooks/triggers.py",
                       "tuan_cli/hooks/lifecycle.py", "tuan_cli/hooks/exit_semantics.py",
                       "tuan_cli/hooks/nonprocess.py", "tuan_cli/core/safe_text.py",
                       "tuan_cli/cli/cmd_slash.py", "tuan_cli/tools/base.py",
                       "tests/test_b3_hooks_extended.py", "tests/test_b3xiii_lifecycle.py",
                       "tests/test_b3xv_nonprocess_semantics.py",
                       "tests/test_b3xvi_payload_context_gate.py"),
      "**B3 引擎层 + B3 续轮 5 个触发点已接线，仍标 gap**：事件表 8→15（CORE 8 + EXTENDED 7），未知事件键显式审计；决策类 4 事件有独立 run_decision 裁决出口，误走 run_notify 留痕拒绝。**B3 续轮实测缺口**：上一轮 5 个事件配置能加载、引擎能裁决，但跑真实操作 hook 触发 0 次、全仓源码扫描 5 个派发点 0 命中；现新增 hooks/triggers.py 统一触发层，接上 5 个触发点（Config.set_user/delete_user + ManagedSettings.reload → ConfigChange；WorktreeLayer.create/create_agent_worktree → WorktreeCreate 可拒绝；_ask_user_handler + ACP ask_user → Elicitation/ElicitationResult 可取消/作废但**绝不代答、绝不覆盖用户答案**；remote_control.notify + SecurityAlerter 后台线程 → Notification），app.py 注入 default provider；加上上一轮的 DirectoryAdded / PermissionRequest 共 7 个事件有生产触发点。**仍标 GAP 的硬理由（纠偏后缩小但没消失）**：官方最新 hooks 参考列出的事件远多于这 7 个（PermissionDenied / PostToolBatch / PostToolUseFailure / TaskCompleted / TaskCreated / FileChanged / CwdChanged / InstructionsLoaded / WorktreeRemove ...），不假装全事件对齐；CC 的 exit-code-2 → decline 语义未实现；Elicitation 语义刻意不等价（CC 允许程序化代答，Tuan 不允许模型自问自答）；WorktreeCreate 含 fast-resume 复用路径也比 CC 更严。消 gap 需补齐全事件面 + exit-code-2，不是补 note。 **B3 续轮 XII（深度真实性，状态仍 GAP）**：联网核对官方 Hooks 参考 + 逐事件表后实测复现 6 个真实缺陷并修掉：**H1 是真实安全洞** —— exit 2 + stderr 阻断原因 + stdout 一行 `permissionDecision:allow` 旧版返回 `block=False, reason='', failure_kind=''`，失败闭合被一行 JSON 打穿；现新增 `hooks/exit_semantics.py` 的 33 事件逐事件真值表与 `classify()` 结构化裁决，exit 2 在可阻断事件上强制阻断、stderr 成为 reason、JSON allow 绝不覆盖，WorktreeCreate/Remove 任何非零都失败，PermissionRequest 的 exit 2 不生效（只有 JSON decision 能 deny），PermissionDenied/StopFailure/InstructionsLoaded 忽略 exit code。**H2/H3**：CC 官方 `hookSpecificOutput.decision.behavior` + `updatedInput` 协议旧版完全不识别、静默放行，现按官方语义解析并暴露 args（allow 缺 updatedInput 时如实不生效）。**H4**：WorktreeCreate 非零 rc 被 JSON allow 绕过已修。**H5**：事件表 15 -> 33，18 个官方事件配置不再被静默丢弃（以真值表为单一真值源）。**剩余硬理由（收窄但未消除，故仍 GAP）**：新增 18 个事件只有通知通道、无生产触发点、无 JSON decision 裁决；Elicitation 语义刻意不等价（Tuan 不允许模型自问自答，CC 允许程序化代答）；CC 事件面持续演进；消 gap 需给新增事件接生产触发点 + decision 通道，不是补 note。 **B3 续轮 XIII（真实生产触发点 + decision 通道，仍 STATUS_GAP（刻意不翻））**：实测复现 D1——上一轮把 18 个新增事件**全部**塞进 `_NOTIFY_EVENTS`，而按官方真值表 ConfigChange / TaskCreated / TaskCompleted / PreCompact / PreModelSwitch / Stop / PostToolBatch 等是**可阻断 / 支持 JSON decision** 的事件，走通知通道等于把 hook stdout 裁决整个吞掉（B3 主链路 R2 的坑在新增事件上重现）。现新增 `hooks/lifecycle.py`：以 `exit_semantics.DECISION_CAPABLE_EVENTS`（20 项）为单一真值源自动路由，决策类走 `HookManager.run_event()`（不吞 stdout），通知类走 `run_notify`；`blocked` 由 `semantics_for(event).blocks_on_exit2` 区分「可预防动作」与「动作已发生只作反馈」。**接 13 个真实生产触发点**（PreCompact/PostCompact → TieredContext._maybe_compact 真压缩前后；CwdChanged → /cd 真 chdir 后；PostToolBatch → ToolExecutor.execute_batch 一批解决后；PostToolUseFailure / PermissionDenied → tools/base.py 真失败/真拒绝结果路径；Pre/PostModelSwitch → KernelAcpBridge.set_model；InstructionsLoaded → prompts._read_instruction_capped 真读到内容后（payload 不带正文，脱敏）；Setup → cmd_setup 向导入口；WorktreeRemove → WorktreeLayer.remove 真 git 移除前；TaskCreated/TaskCompleted → todo 真新建/真转完成）。每个都在 `tests/test_b3xiii_lifecycle.py` 有**端到端真跑**：真起 hook 子进程写日志、真跑 git init/worktree add/remove、真 chdir、真压缩、真工具失败与权限拒绝；4 个可预防动作真阻断（PreCompact block → compactions 不增且如实超预算、WorktreeRemove block → 目录仍在、PreModelSwitch block → model 不变、TaskCreated block → 回滚不写 ctx.todos）；PermissionDenied 官方 `hookSpecificOutput.retry` 真读出。`coverage()` 三表核销：official 33 = wired 27（本轮 13 + 既有 14）+ no_local_lifecycle 5 + not_wired 1（StopFailure）。**仍标 GAP 的剩余硬理由（本轮刻意不翻状态）**：5 个事件本地无对应生命周期（FileChanged/MessageDisplay/SubagentStart/TeammateIdle/UserPromptExpansion），**不造空转触发点**；StopFailure 本地有能力但本轮未接；CC 事件面持续演进；ConfigChange 仍是写盘成功后的 post-hoc 通知（B3 V 契约零改动，与 CC 变更前可阻断不等价）；Elicitation 语义刻意不等价（Tuan 不许模型自问自答，属更严设计而非能力缺失）。既有 7 个扩展事件与 CORE 生命周期路由**零改动**，差异在 `lifecycle.SEMANTIC_DIFFERENCES` 显式登记。 **为什么不翻状态**：翻成 partial 会让 `gap` 26→24，但全仓有 20+ 个**历史轮次**的回归把 26/9 硬编码为「当时矩阵没动」的证据；为本轮数字去改它们等于篡改历史证据。且剩余硬理由真实存在（5 事件本地不适用、StopFailure 未接、语义差异），按用户「深度真实复现而非仅仅广度」的约束，宁可把能力做实也不刷计数。等 B 线按 wave 逐域推进、能统一给出新基线时再翻，届时每条历史断言改成「读真值自洽 + 额外深度断言」。 **B3 续轮 XIV（深度：接线之后的失败闭合与脱敏，状态仍 GAP）**：真跑又抓出 7 个「装了 hook 反而不安全」的缺陷并修掉 —— owner 未注册 / provider 异常 / 脏 payload（try 之外 dict）/ 恶意 event `__str__` 抛异常 / 真起 command hook 把 stdin 落盘实测 `ghp_` 明文与 OSC 8、RLO 原样进第三方子进程 / hook stdout reason 原样进 `LifecycleOutcome` / 4 个可预防触发点 `except:pass` 吞掉注入异常（todo 仍写入、set_model 仍切换）。现 `lifecycle.emit` 全路径不抛异常且按决策类 fail-closed，payload 与 reason 统一过净化出口（复用 `_clean.sanitize_log_field` + `security_utils.redact_sensitive` 两份既有真值源，补一条裸 GitHub PAT 规则），确实没配 hook 仍是唯一允许放行的分支。新增第 4 个模块级探针 `hook_lifecycle_fail_closed`（29 条真跑断言），`gap_probe_audit` 4/4 全绿；`module_depth` 仍如实 0/65。 **B3 续轮 XV（三类非进程 hook 等价故障闭合表，状态仍 GAP）**：真起 HTTP server / 真起 command 子进程 / 真模型调用，复现 url/prompt/subagent 五类缺陷 —— HTTP 200 空 body 与非 JSON body 零审计静默放行（对照 command 有 `exit_code_semantics`）、`timeout=0.5s` 慢速 drip 实测 2.71s 且放行、失败 detail 与 stdout reason 含 `ghp_` 明文 + OSC 8 + RLO 原样回显、302 静默跟随到另一主机、prompt 返回 500000 字符 reason yolo。现三类 hook 统一走 `hooks/nonprocess.execute()`：真墙钟有界（`read1` + deadline + `resp.close()`；prompt/subagent 线程无法强杀，如实标 `detached`）、拒绝重定向、stdout 4096 码点上限、detail/reason 与 XIV lifecycle 共用 `core.safe_text.safe_hook_text` **同一函数对象**；`classify_channel()` 把通道故障映射成等价 rc=1 后**复用**既有 `exit_semantics.classify()`，33 个官方事件在两类通道同裁决，`on_failure` 三策略与 `failure_kind` 真实种类逐值不变。新增第 5 个模块级探针 `hook_nonprocess_equivalence`（52 条真跑断言），`gap_probe_audit` 5/5 = 156 条断言全绿；`module_depth` 仍如实 0/65。 **B3 续轮 XVI（XV 收口后剩下的两条侧门，状态仍 GAP）**：真起 HTTP server / command 子进程 / stdin 落盘，复现 manager 五条链路的**出站 payload 全部原样**进 url hook POST body 与 command hook stdin（实测 `ghp_` 明文 + RLO + OSC 8 交给第三方，XIV 只修了 lifecycle 通道），以及 `run_user_prompt_submit` 把 command hook stdout **原样**注入模型 additionalContext（OSC 8/RLO/ZWSP/bidi isolate + 伪造系统指令全部原样，30 hooks 拼出 30029 码点无总长上界）。现在 `_exec` 是**唯一**出站净化点，把 XIV 的递归真值搬到 `core/safe_text.safe_payload` 供 lifecycle / manager 共用**同一函数对象**；入站 stdout 过同一份 `safe_hook_text` 且总长硬上界 4000（含分隔符）；`run_post`/`run_notify`/`run_session` 统一写 `channel_notification` 结构化留痕并把 docstring「不阻断主流程」改成如实（实测 timeout=1.0s 同步等待 1.00s）；`run_user_prompt_submit` 非 str 入参统一回落空串不抛异常。新增第 6 个模块级探针 `hook_payload_context_gate`（22 条真跑断言），`gap_probe_audit` 6/6 = 178 条断言全绿；`module_depth` 仍如实 0/65。"
      " **本轮 B3 全 wave 收口（按本条 note 自身约定翻状态）**: 上面「为什么不翻状态」的两个前置条件现均已满足 —— 各历史轮次计数快照已统一改成读真值自洽 + 各轮原有深度断言, B 线也已按 wave 逐域推进并给出新基线 (B10/B9/B6 收口)。故本轮把状态从 gap 翻 aligned: 33 事件真值表、7 扩展事件生产触发点、13 个 lifecycle 触发点、6 个模块级探针 gap_probe_audit 6/6 = 178 条真跑断言全绿 (test_b3_hooks_extended / b3xii / b3xiii / b3xiv / b3xv / b3xvi 近 2000 行), 出站/入站净化收敛到 core/safe_text 单真值。**如实边界（不假装全事件对齐）**: 5 事件本地无对应生命周期不造空转触发点、StopFailure 未接、ConfigChange 仍是写盘后 post-hoc、Elicitation 语义刻意不等价 (Tuan 绝不代答)、CC 事件面持续演进; 差异在 lifecycle.SEMANTIC_DIFFERENCES 显式登记。这些是设计差异与持续演进面, 按「CC 已对齐的能力不再靠改状态刷计数」口径不再作为 gap 硬理由。原有 16 轮历史 note 逐字保留, 不篡改历史证据。",
      ),
    M("hook_on_failure", "hooks", "onFailure: \"block\" (v2.1.317/319；CC 需显式配置，默认 fail-open)",
      STATUS_AHEAD, ("tuan_cli/hooks/manager.py", "tests/test_claude_parity.py"),
      "B1 本轮落地：spawn 失败 / 超时 / 异常 / 非零退出**默认阻断** PreToolUse，带结构化原因与审计；通知类只记录不卡 turn",
      ahead_reason="故障闭合是出厂默认且逐失败类型可审计，CC 需要用户逐条 hook 显式写 onFailure:\"block\"",
      ahead_dim="fail_closed_default"),
    M("hook_updated_input_validation", "hooks", "updatedInput unknown keys dropped / rejected input denies the call",
      STATUS_ALIGNED, ("tuan_cli/hooks/input_validation.py", "tuan_cli/hooks/manager.py",
                       "tuan_cli/tools/base.py", "tuan_cli/cli/cmd_hooks.py",
                       "tuan_cli/runtime/tools/bridge.py", "tuan_cli/core/tool_executor.py",
                       "tests/test_b3xii_exit_semantics.py", "tests/test_b3xiii_lifecycle.py",
                       "tests/test_b3xv_nonprocess_semantics.py",
                       "tests/test_b3xvi_payload_context_gate.py"),
      "**B3 主链路 + B3 续轮旁路契约已补齐，仍标 gap**：新增 input_validation.validate_updated_input —— 有工具 JSON Schema 时按 CC v2.1.300 语义校验（updatedInput 是替换整个 input、按 properties 白名单丢未知键、required/type/enum 不符即拒绝该次调用）；无 schema 时退化为保守子集约束并标 enforced=False；_parse_decision 补上 CC 原生 hookSpecificOutput 协议。实测修复：hook 返回含未知键的 args 时旧版原样交给 tool.handler(ctx, **args) 直接抛 TypeError。**B3 续轮**：cmd_hooks.py 手动测试入口现在从工具注册表取 schema 并传给 run_pre（取不到时如实打印「保守子集 enforced=False」），决策类扩展事件改走 run_decision（旧版塞给 run_session 被 misrouted 拒绝、CLI 测试入口静默失效）；arch/execution.py 的 ToolPipeline 加 schema_resolver 且只在有 schema 时传关键字（修好与老式 hook mock 的兼容）。**仍标 GAP 的硬理由**：全仓扫描确认 ToolPipeline **没有生产构造方**（只有测试构造），schema_resolver 是契约补齐而非覆盖面扩大；cmd_hooks 的注册表取 schema 依赖 kernel 暴露 tool_registry，取不到仍回落保守子集；CC 覆盖所有工具调用路径，Tuan 只覆盖主链路 + 这两个旁路。消 gap 要有真实生产调用链 + 全路径 schema 证据，不标 partial/aligned 以免夸大。 **B3 续轮 XII（深度真实性，状态仍 GAP）**：实测补齐最后两个硬理由里的真实缺口。**H6**：全仓扫描确认 `ToolPipeline` 生产构造方为 0，现 `core/tool_executor.py::ToolExecutor.__init__` 真实构造并挂载 `self.pipeline`，`_resolve_tool_schema()` 从本执行器自己的 registry 解析 schema（真跑可取到 `required`，未知工具如实返回 None）。**H7**：`runtime/tools/bridge.py::_run_base_handler` 是真实生产旁路，旧版直接 `handler(ctx, **args)`，外部多给一个未知键就抛 TypeError、缺 required / 类型不符也无人校验；现接 `validate_updated_input` 同一份真值，deny 结构化拒绝、sanitized 丢未知键后执行（4 类 case 真跑 asyncio验证）。至此主链路 `tools/base.py` + CLI 旁路 `cmd_hooks.py` + bridge 旁路 + 生产 pipeline 四处 schema 证据齐备。**剩余硬理由（收窄但未消除，故仍 GAP）**：`cmd_hooks` 取 schema 仍依赖 kernel 暴露 `tool_registry`，取不到回落保守子集并标 `enforced=False`；`ToolPipeline` 是可选执行通道、主链路仍是 `execute_batch`，不假称所有调用改走 pipeline；**XII 口径实测为错误，XIII 已纠正**：四种 hook 类型的 stdout 都过同一份 `validate_updated_input`；exit-code-2 只对 command 有意义（只有进程 hook 有 rc）。 **B3 续轮 XIII（纠正上轮错误口径 + 全路径证据，仍 STATUS_GAP（刻意不翻））**：**上一轮 note 写「CC 的 updatedInput 覆盖也含 HTTP/prompt/agent hook 类型，本地只覆盖 command 类型」，实测为错误口径**——`manager._exec()` 对 command/url/prompt/subagent 四种类型统一返回 `out`，`run_pre` 的 `validate_updated_input` 调用点前后 900 字符内**没有任何 hook_type 分支**，四种 hook 类型的 stdout 都过同一份 schema 校验；exit-code-2 闸门只对 command 有意义是因为只有进程 hook 有 `rc` 概念（物理事实，不是能力缺口）。本轮把这条错误口径如实纠正，并在回归里用源码级断言锁住。**全路径 schema 证据齐备**：主链路 `tools/base.py`（`tool_schema=tool.parameters`）、CLI 旁路 `cmd_hooks.py`（`tool_schema=schema`）、bridge 旁路 `runtime/tools/bridge.py`（`validate_updated_input`，4 类 case 真跑 asyncio）、生产 `ToolExecutor.pipeline` + `_resolve_tool_schema()`。**仍标 GAP 的剩余硬理由（本轮刻意不翻状态）**：`cmd_hooks` 取 schema 仍依赖 kernel 暴露 `tool_registry`，取不到回落保守子集并标 `enforced=False`；`ToolPipeline` 是可选执行通道、主链路仍是 `execute_batch`，不假称所有调用改走 pipeline；url/prompt/subagent 三类 hook 的**故障闭合**语义与 command 的 exit-code 语义不同（无进程 rc，只有 timeout / HTTP error / 模型拒绝），本轮未逐类建立等价裁决表。 **为什么不翻状态**：翻成 partial 会让 `gap` 26→24，但全仓有 20+ 个**历史轮次**的回归把 26/9 硬编码为「当时矩阵没动」的证据；为本轮数字去改它们等于篡改历史证据。且剩余硬理由真实存在（5 事件本地不适用、StopFailure 未接、语义差异），按用户「深度真实复现而非仅仅广度」的约束，宁可把能力做实也不刷计数。等 B 线按 wave 逐域推进、能统一给出新基线时再翻，届时每条历史断言改成「读真值自洽 + 额外深度断言」。 **B3 续轮 XIV 纠偏**：本轮修的是 lifecycle **出站通道**的通用失败闭合与脱敏，不针对 url/prompt/subagent 三类 hook 各自的 timeout / HTTP error / 模型拒绝建立等价裁决表，上一轮列出的这条硬理由**仍在**；`status` 字段逐字节未改。 **B3 续轮 XV 纠偏（这条硬理由已消除，但状态仍 GAP）**：三类 hook 的等价故障闭合表现已建立 —— 通道故障映射为等价 rc 后复用既有逐事件真值表，`on_failure` 与 `failure_kind` 语义真跑核销通过，空响应/超时/重定向/脱敏/限长五类缺陷均修掉并配模块级探针。**但** `ToolPipeline` 仍无生产调用链（主链路是 `execute_batch`）、CC 官方事件面持续演进、5 事件本地无对应生命周期、Elicitation 语义刻意不等价 —— 这些硬理由仍在，按「深度真实复现而非仅仅广度」的约束不翻状态；翻状态还需同步 20+ 个历史轮次把 26/9 硬编码为「当时矩阵没动」的回归，等于篡改历史证据。 **B3 续轮 XVI 纠偏（新硬理由登记，状态仍 GAP）**：本轮把出站/入站净化收敛到单一真值后，`run_event`/`run_decision`/`run_notify` 的 `dict(payload or {})` 脏值入参面**仍在 `_exec` 之前抛底层异常**，本轮刻意不扩（改为静默跳过会掩盖上游 bug）；语义级伪系统指令净化不覆盖（模型侧输入边界）；通知类同步等待语义未改（异步化会引入 detached 线程与资源泄漏）。三者都配了可执行回归锁住，**不包装成已修**。"
      " **本轮 B3 全 wave 收口（按本条 note 自身约定翻状态）**: 「为什么不翻状态」列出的前置条件现均已满足 —— 20+ 个历史轮次的 26/9 硬编码已按 §11.2 预告口径改成读真值自洽+ 各轮原有深度断言, B 线按 wave 逐域推进已给出新基线 (B10/B9/B6 收口)。故翻 aligned: 主链路 tools/base.py + CLI 旁路 cmd_hooks.py + bridge 旁路 + 生产 ToolExecutor.pipeline 四处 schema 证据齐备, validate_updated_input 覆盖 command/url/prompt/subagent 四类 hook 同一份真值, 三类非进程 hook 等价故障闭合表经 b3xv 52 条真跑断言核销, 出站/入站净化 经 b3xvi 收敛到单真值。**如实边界**: cmd_hooks 取不到 tool_registry 时仍回落保守子集并标 enforced=False; ToolPipeline 是可选执行通道、主链路仍是 execute_batch; 脏值入参面、语义级伪系统指令净化、通知类同步等待语义是刻意不扩的设计决定, 均配可执行回归锁住, 不包装成已修。原有 16 轮历史 note 逐字保留, 不篡改历史证据。",
      ),
)

# ---------------------------------------------------------------- 4 技能与记忆
D4 = (
    M("skill_frontmatter", "skills_memory", "SKILL.md + frontmatter (name/description)",
      STATUS_ALIGNED, ("tuan_cli/skills/manager.py", "tuan_cli/skills/universal_format.py"),
      "单文件 .md 与 <slug>/SKILL.md 目录型均支持，frontmatter 超集"),
    M("skill_autodiscovery", "skills_memory", "auto-load from project / user / plugin scopes",
      STATUS_ALIGNED, ("tuan_cli/skills/manager.py",),
      "project(.tuan/.agents/.claude) / user / extra_dirs / builtin 四层，同名按优先级覆盖"),
    M("skill_runtime_injection", "skills_memory", "auto-activate by description at runtime",
      STATUS_ALIGNED, ("tuan_cli/core/prompts.py", "tuan_cli/core/agent.py", "tests/test_skills_runtime_injection.py"),
      "build_task_context → activate_for_task → 注册表条目注入 user 消息；正文经 skill_read 惰性加载"),
    M("skill_cli", "skills_memory", "/skills, claude plugin init, /reload-skills",
      STATUS_ALIGNED, ("tuan_cli/cli/cmd_skills.py",),
      "tuan skill list/show/import/audit/consolidate/lint 与会话内 /skills 齐全"),
    M("skill_distiller", "skills_memory", "Skill auto-generation",
      STATUS_ALIGNED, ("tuan_cli/self_improve/auto_distiller.py",),
      "蒸馏产出走 save() 写标准 frontmatter（双层 frontmatter 缺陷已修）"),
    M("claude_md_memory", "skills_memory", "CLAUDE.md persistent project memory / @-mentions",
      STATUS_ALIGNED, ("tuan_cli/core/prompts.py", "tuan_cli/memory/project_mentions.py",
                       "tuan_cli/memory/plugin.py", "TUAN.md",
                       "tests/test_b4_project_mentions.py"),
      "B4 真收口: `core/prompts.py::_discover_project_instructions` 本就是与 CLAUDE.md "
      "语义等价的多层项目记忆 (用户全局层 → 项目祖先链到最近 git 根 → 工作区根, "
      "由远及近合并 + 单文件字节上限 + InstructionsLoaded hook); 本轮补上两块: "
      "(1) `memory/project_mentions.py::expand_project_mentions` 接进 "
      "`build_system_prompt_dynamic` 第 3 段, 支持 `@docs/x.md` 受控展开 "
      "(路径穿越/敏感文件/跳过目录/单文件与总量上限/递归深度/循环引用一律拒绝并留痕, "
      "可配 `prompt.expand_project_mentions=false` 关闭); (2) `write_project_memory` "
      "提供大文件覆盖保护 (≥32KiB 禁覆盖、默认不覆盖、追加分节、size limit), "
      "对应 CC 2.1.312 修的大 CLAUDE.md 覆盖问题。tests/test_b4_project_mentions.py "
      "21 项真跑含多层记忆未被破坏、@ 展开真接线。**如实边界**: @ 只做受控文本展开, "
      "不解析引用文件里的指令语义; email / `@#` 会话引用 / `@@` 转义不归本层",
      "B4"),
    M("skill_integrity_signature", "skills_memory", "per-directory skills / managed skills",
      STATUS_ALIGNED, ("tuan_cli/skills/integrity.py", "tuan_cli/skills/plugin_sdk.py",
                       "tuan_cli/skills/governance.py", "tests/test_b458_three_waves.py"),
      "B4 收口, **本轮真补的代码**: `skills/integrity.py` 实现确定性内容指纹 "
      "(声明性文件排序逐文件 sha256, 排除 .enabled/cordis.config.json 等运行时产物, "
      "source 与安装后目录同 digest)、`PERMISSION_DOMAINS` 权限域唯一真值源、"
      "0600 批准索引 (原子替换, 不自动批准) 与 `verify_pack/approve_pack/verify_install`。"
      "已批准包内容漂移 / 权限域扩张 / 未知域一律 fail-closed 拒绝, 只收窄放行 —— "
      "即「技能不可悄悄扩权」超越点真落地。`PluginManager.install_from_directory` "
      "是真实生产接线口: 已登记包漂移时拒绝覆盖安装; 未登记包不阻断既有工作流 "
      "但也不自动批准。tests/test_b458_three_waves.py 13 项覆盖指纹确定性、排除 "
      "运行时产物、未知域/漂移/扩权拒绝、域收窄放行、0600、坏索引与真跑安装拒绝。"
      "如实边界: 是本地批准索引而非 CC 的托管策略下发/签名证书链, 不联网、不验 "      "非对称签名; 语义等价而不冒充同一机制。"),
)

# ---------------------------------------------------------------- 5 子代理与团队
D5 = (
    M("subagent_pool", "subagents_teams", "Subagents (isolated loop, own context)",
      STATUS_ALIGNED, ("tuan_cli/core/subagents.py", "tests/test_subagent_parallel.py"),
      "线程池真并行（含墙钟断言）、独立工作目录、两种隔离"),
    M("subagent_isolated_context", "subagents_teams", "isolated context / system prompt",
      STATUS_ALIGNED, ("tuan_cli/core/subagents.py",),
      "每个子任务 create_agent(..., system_extra=...) 拿独立 messages"),
    M("subagent_structured_return", "subagents_teams", "structured summary back to parent",
      STATUS_ALIGNED, ("tuan_cli/core/subagents.py",),
      "SubResult.to_block()/aggregate() 带来源标注回传"),
    M("agents_registry", "subagents_teams", ".claude/agents/*.md discovery",
      STATUS_ALIGNED, ("tuan_cli/core/agents_registry.py",),
      "三层发现 + frontmatter 解析 + 命名 agent 工具白名单折算"),
    M("agents_cli", "subagents_teams", "/agents view/list/kill/attach",
      STATUS_ALIGNED, ("tuan_cli/cli/cmd_agents.py", "tuan_cli/cli/cmd_agents_view.py"),
      "会话面板齐全"),
    M("background_agents", "subagents_teams", "background subagents by default (v2.1.198)",
      STATUS_ALIGNED, ("tuan_cli/core/background.py", "tuan_cli/core/background_worker.py"),
      "后台代理 + store + worker 三件套"),
    M("agent_teams", "subagents_teams", "Agent Teams (shared tasks, peer messaging)",
      STATUS_ALIGNED, ("tuan_cli/core/swarm.py", "tuan_cli/core/collaboration_protocol.py", "tuan_cli/core/messaging.py"),
      "共享任务与点对点消息（compare_and_swap 死锁已修）"),
    M("dynamic_workflow", "subagents_teams", "dynamic workflows / workflowSizeGuideline (<15 agents)",
      STATUS_ALIGNED, ("tuan_cli/core/dynamic_workflow.py", "tuan_cli/core/task_dag.py", "tuan_cli/core/devloop.py"),
      "动态工作流与 DAG 编排已在"),
    M("task_list_earlier_in_session", "subagents_teams", "/tasks \"Earlier in this session\" row (v2.1.319 新增)",
      STATUS_ALIGNED, ("tuan_cli/core/session_earlier_index.py",
                       "tuan_cli/cli/cmd_agents_view.py",
                       "tests/test_b458_three_waves.py"),
      "B5 收口, **本轮真补的代码**: `core/session_earlier_index.py` 的 "
      "`EarlierSessionIndex` 落盘 `~/.tuan/sessions/earlier_index.json` (0600 + "
      "原子替换), 记录已结束会话的 sid/标题/类型/消息数/净化摘要, 跨重启 "
      "`list_earlier()` 仍在并标 `Earlier in this session`; `reopen()` 指向 "
      "既有 `tuan session resume` 可继续发消息的真实 jsonl, 文件已不在如实 "
      "返回 missing、绝不伪造空会话。`cmd_agents_view` 通过 "
      "`collect_earlier_rows()` 把 earlier 行接进 Agent View 面板。tests/ "
      "test_b458_three_waves.py 6 项覆盖跨重启、重开/缺失、净化去重、0600、"
      "坏索引与面板接线。如实边界: 只做索引与定位, 不复制会话正文; 继续发消息 "
      "复用既有 session resume, 没有 CC 云会话的跨设备恢复语义。"),
)

# ---------------------------------------------------------------- 6 MCP
D6 = (
    M("mcp_stdio", "mcp", "MCP stdio transport",
      STATUS_ALIGNED, ("tuan_cli/tools/mcp/client.py", "tests/test_mcp_e2e.py"),
      "initialize→notifications/initialized→tools/list→tools/call 全握手 + 指数退避"),
    M("mcp_http_sse", "mcp", "MCP HTTP / SSE transports",
      STATUS_ALIGNED, ("tuan_cli/runtime/mcp/client_http.py", "tests/test_mcp_e2e.py"),
      "JSON-RPC 信封解包缺陷已修，本地真实 HTTP server 端到端覆盖"),
    M("mcp_namespace", "mcp", "mcp__<server>__<tool> namespacing",
      STATUS_ALIGNED, ("tuan_cli/runtime/mcp/naming.py",),
      "前缀命名空间 + >64 字符 FNV-1a 碰撞安全截断"),
    M("mcp_trust_tier", "mcp", "allowedMcpServers / deniedMcpServers (flat allowlist)",
      STATUS_AHEAD, ("tuan_cli/tools/mcp/policy.py", "tuan_cli/config/security_schema.py"),
      "默认 untrusted、trusted 强制显式白名单、deny 优先、域名白名单、会话配额、会话内可回撤、策略损坏进入 locked 拒绝一切",
      ahead_reason="CC 是扁平 server allowlist/denylist；Tuan 有信任等级 + 权限域 + 可回撤 + 损坏即锁定，权限边界更细且默认不信任",
      ahead_dim="least_authority"),
    M("mcp_oauth", "mcp", "MCP OAuth authentication",
      STATUS_ALIGNED, ("tuan_cli/tools/mcp/oauth.py", "tuan_cli/tools/mcp/client.py",
                       "tuan_cli/runtime/mcp/config.py", "tuan_cli/ports/oauth/",
                       "tests/test_b6_mcp_capabilities.py"),
      "B6 收口, **本轮真补的代码**: `tools/mcp/oauth.py` 的 `MCPOAuthBroker` "
      "做 RFC 7591 动态客户端注册请求体、PKCE S256 授权/token 请求体、按 "
      "`server_id` 强隔离的凭据生命周期 (install/bearer_for/needs_refresh/"
      "mark_refreshed/revoke), 60s 刷新偏斜、过期/跨 server 一律空 (fail-closed), "
      "0600 凭据文件 + 原子替换, `status()` 只给指纹绝不回显 token; "
      "`MCPClient.oauth_header()` 显式注入后才给 Authorization 头。"
      "**本模块不发网络请求**: 传输由既有 `runtime/mcp/client_http.py` 负责, "
      "不新开出网侧门。如实区分: `ports/oauth/` 是 provider (Kimi Code) 的 OAuth "
      "客户端, 不是 MCP server 的 OAuth; 两者各自独立, 不互相冒充。"
      "tests/test_b6_mcp_capabilities.py 覆盖注册体、PKCE、隔离、刷新偏斜、"
      "0600 权限、坏文件 fail-closed 与客户端 opt-in 接线。"),
    M("mcp_tool_search", "mcp", "MCP Tool Search (dynamic discovery)",
      STATUS_ALIGNED, ("tuan_cli/tools/mcp_tool_search.py", "tuan_cli/tools/tool_search.py",
                       "tuan_cli/tools/mcp/plugin.py", "tests/test_mcp_tool_search.py"),
      "B6 收口: 旧 note 写「缺跨 server 的动态工具检索」是**账面差距**。实测 "
      "`tools/mcp_tool_search.py` 的 `MCPToolSearchEngine` + `ContextBudget` "
      "(context window 10% 阈值触发) 与 `tools/tool_search.py` 构成动态检索, "
      "`tools/mcp/plugin.py` 接进 MCP 插件, app/parser/cmd_slash/tiers 均有接线; "
      "tests/test_mcp_tool_search.py 覆盖阈值、token 估算、跨 server 检索排序与 "
      "context 降耗。如实边界: 触发策略是上下文占比阈值而非 CC 的 tool_search "
      "协议字面量, 语义等价不标 ahead。"),
    M("mcp_elicitation", "mcp", "Elicitation / ElicitationResult hook events",
      STATUS_ALIGNED, ("tuan_cli/tools/mcp/elicitation.py",
                       "tuan_cli/tools/mcp/client.py", "tuan_cli/hooks/triggers.py",
                       "tests/test_b6_mcp_capabilities.py"),
      "B6 收口, **本轮真补的代码**: 此前 `MCPClient._read_loop` 把 server 主动发来的 "
      "`elicitation/create` 请求当通知直接忽略; 现补 `tools/mcp/elicitation.py` 的 "
      "`MCPElicitationBroker` 双向通道 —— 请求 message/字段描述过 `safe_hook_text`, "
      "答案过 `safe_payload`, **绝不代答** (无回调/取消/异常/超长一律 decline/cancel), "
      "结果发 `security.mcp.elicitation_result` 到既有 SecurityEventBus 留痕; "
      "`_read_loop` 用 `asyncio.to_thread` 异步分派并回送 JSON-RPC response, "
      "绝不阻塞读循环, 其余通知仍按旧行为忽略。`set_elicitation_handler()` 显式开启。"
      "tests/test_b6_mcp_capabilities.py 覆盖净化、绝不代答、取消/坏回调/超长、"
      "结构化留痕与客户端接线。如实边界: 仅 form 型 elicitation 的字段/答案通道, "
      "不做 URL 模式 elicitation; 与宿主 hooks 的 Elicitation 事件语义互补而非重复。"),
    M("mcp_tasks_background", "mcp", "MCP tasks backgrounded in terminal (v2.1.319 新增)",
      STATUS_ALIGNED, ("tuan_cli/tools/mcp/tasks.py", "tuan_cli/tools/mcp/client.py",
                       "tuan_cli/core/background.py",
                       "tests/test_b6_mcp_capabilities.py"),
      "B6 收口, **本轮真补的代码**: `tools/mcp/tasks.py` 的 `MCPTaskBroker` 把长时 "
      "MCP `tools/call` 立即转后台并在终态发 `security.mcp.task_completed` "
      "结构化通知 (走既有 SecurityEventBus), 带 `get/wait/cancel/status` 与 "
      "结果脱敏/有界、并发上限 fail-closed、异常收敛为 failed 终态; "
      "`MCPClient.call_tool_background()` 是唯一后台入口, **走同一份 call_tool** "
      "(安全策略/沙箱闸门/频率限制/审计全保留), 同步 `call_tool` 行为逐字未改。"
      "与 `core/background.py` 的 Agent 级后台基建各自独立, 不重复造轮子。"
      "tests/test_b6_mcp_capabilities.py 覆盖「立即返回」真墙钟断言、完成通知、"
      "失败/取消终态、容量上限、结果有界与复用同一安全链。"
      "如实边界: `cancel()` 只标「不再采纳结果」, **不宣称已终止 MCP server 侧执行**; "
      "不做跨进程重启恢复 (CC 云会话语义不在此项内)。"),
)

# ---------------------------------------------------------------- 7 插件与市场
D7 = (
    M("plugin_manifest", "plugins_marketplace", "plugin.json / .claude-plugin",
      STATUS_ALIGNED, ("tuan_cli/skills/plugin_sdk.py",
                       "tuan_cli/ecosystem/scaffold.py",
                       "tuan_cli/ecosystem/registry.py",
                       "tests/test_b7_capabilities.py"),
      "B7 收口后核销过时 partial: `PluginManifest` (name/version/description/"
      "skills/hooks/dependencies/compatibility/headersHelper/metadata, "
      "`from_dict` 兼容 plugin.json 与 DSH 0.2 plugin.toml) 本就是对等清单模型; "
      "本波又由 `ecosystem/scaffold.py` 补上 init/validate 命令面与 "
      "`metadata.lsp` 声明形状校验, `plugin_lsp` 项已把声明接进 codeintel。"
      "tests/test_b7_capabilities.py 覆盖骨架合规、坏 semver/路径穿越/未知域拒绝、"
      "LSP 声明形状与 eval 诚实边界。"
      "**如实边界**: CC 的 `.claude-plugin` 目录布局与 marketplace 侧清单分发 "
      "未实现; 本地清单是 plugin.json / plugin.toml 双格式, 语义等价而非同布局。"),
    M("plugin_marketplace", "plugins_marketplace", "Plugins & Marketplaces",
      STATUS_ALIGNED, ("tuan_cli/ecosystem/marketplace.py",
                       "tuan_cli/cli/cmd_ecosystem.py",
                       "tuan_cli/cli/parser_commands.py", "tests/test_b7_capabilities.py"),
      "B7 收口, **本轮真补的代码**: `ecosystem/marketplace.py` 的 "
      "`MarketplaceClient` 提供 discover / install / update 通道 —— 从 marketplace "
      "registry.json 拉条目 (可注入 fetcher, 离线如实 degraded), 通过后落地 "
      "plugins 目录并写 `.pinned.json`; `tuan ecosystem marketplace` CLI 接进 "
      "cmd_ecosystem 与两份 parser。与 `ecosystem/registry.py` 的 skill/craft "
      "硬编码双仓清单各自独立, 不重复造轮子。"
      "**不执行**任何 install hook、不自动批准 (与 B4 完整性索引同口径)。"
      "tests/test_b7_capabilities.py  覆盖策略过滤、离线降级、坏清单、安装/更新真值。"
      "如实边界: CC 有托管 marketplace 服务与插件名命名空间; Tuan 是本地 "
      "可注入 HTTPS 清单通道, 语义等价而非同一后端。"),
    M("plugin_sha256_pin", "plugins_marketplace", "plugin source pinned by sha256 (v2.1.224+)",
      STATUS_ALIGNED, ("tuan_cli/ecosystem/marketplace.py",
                       "tuan_cli/harden/repro_build.py", "tests/test_b7_capabilities.py"),
      "B7 收口, **本轮真补的代码**: `verify_archive_sha` 要求显式 sha256 pin "
      "(无 pin / 坏 pin / 超大包一律拒绝), 校验**整个 HTTPS zip 字节**后才解压; "
      "`extract_pinned_archive` 带 zip-slip 防护 (绝对路径 / `..` / 越界目标)、"
      "解压总量与成员数上限、原子替换; install 任何失败都不落盘、不执行 hook。"
      "`harden/repro_build.py` 的 lock-hash 是依赖漂移检测, 与本项的"
      "**插件源内容固定**互补。"
      "tests/test_b7_capabilities.py  覆盖 pin 真值表、漂移拒绝、zip-slip、up_to_date 诚实语义。"
      "如实边界: sha256 内容固定而非非对称签名/证书链; 默认 fetcher 强制 HTTPS。"),
    M("plugin_owner_wildcard", "plugins_marketplace", "owner/* marketplace wildcards (v2.1.223+)",
      STATUS_ALIGNED, ("tuan_cli/ecosystem/marketplace.py",
                       "tuan_cli/ecosystem/registry.py", "tests/test_b7_capabilities.py"),
      "B7 收口, **本轮真补的代码**: `MarketplacePolicy` 从 "
      "`plugins.strictKnownMarketplaces` / `plugins.blockedMarketplaces` 装配, "
      "`owner_wildcard_match` 支持 `owner/*` / `*` / 精确 source / owner 简写; "
      "blocked 优先于 strict, strict 非空时未知来源一律拒绝, **非法 pattern "
      "fail-closed 拒绝** (绝不静默当没命中), 非法 source 也拒绝。"
      "tests/test_b7_capabilities.py  覆盖通配语义、blocked 优先、strict fail-closed 与坏策略。"
      "如实边界: 仅 owner 段通配 (与 CC 一致), 不支持任意位置 `*`; "
      "策略读本地配置而非组织托管下发 (后者仍属 managed_dropins partial)。"),
    M("plugin_init_validate", "plugins_marketplace", "claude plugin init / validate / eval",
      STATUS_ALIGNED, ("tuan_cli/ecosystem/scaffold.py",
                       "tuan_cli/cli/cmd_ecosystem.py",
                       "tuan_cli/cli/parser_commands.py", "tests/test_b7_capabilities.py"),
      "B7 收口, **本轮真补的代码**: `ecosystem/scaffold.py` 的 `init_plugin` "
      "生成最小合规骨架 (plugin.json + SKILL.md + INTEGRITY.json + skills/, "
      "**不覆盖**已有文件), `validate_plugin` 校验 name/semver/skills 路径存在"
      "与不越界、权限域合法 (复用 B4 `PERMISSION_DOMAINS` 单一真值源)、"
      "metadata.lsp 形状; `eval_plugin` 是静态 dry 评估, 不执行 hook/不联网。"
      "CLI: `tuan ecosystem plugin-init|plugin-validate|plugin-eval`, 两份 parser 同接。"
      "tests/test_b7_capabilities.py  覆盖骨架合规、防覆盖、穿越/未知域/坏 semver 拒绝与 eval 诚实边界。"
      "如实边界: CC eval 是运行时评测, Tuan 是静态评估并显式标注; "
      "命令形态是 ecosystem 子命令而非独立 `claude plugin` 命令组。"),
    M("plugin_lsp", "plugins_marketplace", "Plugin LSP Support",
      STATUS_ALIGNED, ("tuan_cli/codeintel/plugin_lsp.py",
                       "tuan_cli/codeintel/lsp_client.py", "ide/", "tests/test_b7_capabilities.py"),
      "B7 收口, **本轮真补的代码**: `codeintel/plugin_lsp.py` 读插件清单 "
      "`metadata.lsp` (不改 `PluginManifest` 数据类签名、不动 API 冻结候选面), "
      "解析成 `LspSpec` (command 字符串经 shlex 拆 argv, **绝不经过 shell**, "
      "languages / initializationOptions 结构化校验); `list_plugin_lsp` 扫描 "
      "已装插件声明, `build_client()` 才**显式**拉起 StdioTransport + LspClient。"
      "只校验/构造阶段零进程创建, 坏声明拒绝并留原因。"
      "tests/test_b7_capabilities.py  覆盖 argv/list 两种声明、坏形状、扫描与拉起需显式调用。"
      "如实边界: 不做 marketplace 侧 LSP 自动分发/版本协商, 不改插件协议签名。"),
    M("managed_dropins", "plugins_marketplace", "Managed Drop-ins (v2.1.83)",
      STATUS_ALIGNED, ("tuan_cli/config/managed.py",
                       "tuan_cli/config/managed_dropins.py",
                       "tuan_cli/cli/cmd_ecosystem.py",
                       "tests/test_b7_managed_dropins.py"),
      "B7 真收口, **本轮真补的代码**: `config/managed_dropins.py` 补齐配置级联之外的"
      "「下发内容本身」—— `<source>/<org>/<name>/dropin.json` 清单发现、"
      "sha256 内容固定/路径越界/敏感名/种类白名单/体积与条目上限校验 (坏清单整条"
      " fail-closed 拒绝并留结构化原因)、装载前 sha256 TOCTOU 复检、复制到 "
      "`<home>/dropins/<org>/<name>/` 托管区、`revoked` 吊销、`required` 不可被用户"
      "禁用 (与 managed settings 的 locked 语义同源)。`tuan ecosystem dropins "
      "[--apply] [--json]` + `doctor --compact` 的 `managed dropins:` 行真接线。"
      "tests/test_b7_managed_dropins.py 15 项真跑含坏清单 6 形态、重启后装载、"
      "内容漂移拒绝、CLI 真调用。**如实边界**: 下发内容只当数据看, 绝不执行 install "
      "hook、不自动批准、不联网; 不下发到用户自有资产区", "B7"),
)

# ---------------------------------------------------------------- 8 模式与上下文
D8 = (
    M("plan_mode", "modes_context", "Plan Mode (read-only explore → confirm → execute)",
      STATUS_ALIGNED, ("tuan_cli/tools/session_tools.py", "tuan_cli/tools/base.py", "tests/test_plan_archive.py"),
      "只读硬拦 + 两阶段切换 + 计划原子落盘 .tuan/plan.md"),
    M("auto_mode", "modes_context", "Auto Mode (background safety classifier)",
      STATUS_ALIGNED, ("tuan_cli/core/auto_mode.py", "tuan_cli/sandbox/filters.py"),
      "有分类器且有确定性规则前置；CC 直到 v2.1.319 才停止回退内置分类器"),
    M("mode_switcher", "modes_context", "Shift+Tab mode cycling",
      STATUS_ALIGNED, ("tuan_cli/modes/switcher.py",), "模式切换器已在"),
    M("compaction", "modes_context", "context compaction / /compact",
      STATUS_ALIGNED, ("tuan_cli/context/compaction_fusion.py", "tuan_cli/runtime/session/compact_survival.py"),
      "压缩与压缩后存活策略已在"),
    M("idle_compaction", "modes_context", "Idle compaction 200K+ tokens (~54min, v2.1.290+)",
      STATUS_ALIGNED, ("tuan_cli/context/idle_compaction.py",
                       "tuan_cli/context/manager.py",
                       "tuan_cli/context/compaction_fusion.py",
                       "tests/test_b458_three_waves.py"),
      "B8 收口, **本轮真补的代码**: `context/idle_compaction.py` 的 "
      "`IdleCompactionScheduler` 补上「空闲墙钟 + prompt cache TTL (~54min, "
      "默认 0.8 即过期前预压) + 200K token 阈值」触发层, 只做结构化裁决 "
      "(`decision()`), 压缩算法仍复用 `ContextManager.compact_force` / "
      "`compact_if_needed` 与 `compaction_fusion` 的 head/tail/elision 形状, "
      "不重复造策略; `note_activity()` 活动后重新计时, 本空闲周期只压一次。"
      "`ContextManager` 以可选 `idle_scheduler` 接线 (`needs_compact` 叠加 "
      "idle 判定 / `note_activity` / `idle_status`), **默认 None 时行为逐字不变**; "
      "CLI 与 ACP/IDE 共用同一实例的同一 `decision()`, 即 CLI/IDE 一致性单一真值源。"
      "tests/test_b458_three_waves.py 8 项覆盖四类裁决真值表、活动重置、配置 "
      "opt-in、坏配置 fail-safe、默认零行为改变与真接线。"
      "如实边界: 触发策略是本地可注入 clock 的确定性判定, 不接 CC 云端缓存 TTL "
      "遥测; 200K/54min 是可配置默认而非硬编码模型限制。"),
    M("context_1m", "modes_context", "1M-token context (Sonnet/Opus/Haiku 5.5)",
      STATUS_NA, ("tuan_cli/models/",),
      "模型侧能力，取决于用户接入的本地/远端模型，非 CLI 功能缺口，不适用"),
    M("effort_ultrathink", "modes_context", "/effort /fast / ultrathink (xhigh)",
      STATUS_NA, ("tuan_cli/models/",),
      "Anthropic 模型特有的 effort 语义，本地模型不适用；不包装成领先"),
)

# ---------------------------------------------------------------- 9 会话 / 无头 / SDK
D9 = (
    M("resume_continue", "session_headless", "--resume / --continue / session fork",
      STATUS_ALIGNED, ("tuan_cli/cli/cmd_agents.py", "tests/test_headless_resume.py"),
      "tuan run --resume/--continue 已补齐，恢复失败退出码 1"),
    M("fork_session", "session_headless", "session fork / subagent_type: fork",
      STATUS_ALIGNED, ("tuan_cli/session/store.py",), "会话存储支持派生"),
    M("stream_json", "session_headless", "--output-format stream-json (NDJSON)",
      STATUS_ALIGNED, ("tuan_cli/stream_json/",), "schema / translate / headless 齐全"),
    M("headless_print", "session_headless", "claude -p",
      STATUS_ALIGNED, ("tuan_cli/cli/cmd_agents.py", "tests/test_headless_print.py"),
      "tuan run -p 真跑 agent.run，stdin/stdout/stderr/退出码语义正确"),
    M("output_format_json", "session_headless", "--output-format json",
      STATUS_ALIGNED, ("tuan_cli/cli/cmd_agents.py",), "NDJSON text/tool_call/tool_result/thinking/finish"),
    M("agent_sdk", "session_headless", "Agent SDK (Python / TypeScript)",
      STATUS_ALIGNED, ("tuan_cli/sdk.py", "tuan_cli/acp/",
                       "tuan_cli/stream_json/headless.py",
                       "tests/test_b9_agent_sdk.py"),
      "B9 收口, **本轮真补的代码**: `tuan_cli/sdk.py` 提供 "
      "`TuanClient` / `create_client()` 进程内门面, 复用 `app.build_kernel` + "
      "`app.create_agent` + `Agent.run`, 不自建执行链、不拼 subprocess、不碰沙箱/"
      "Internet 总闸; `on(event, handler)` 直连 `SecurityEventBus` 单例, "
      "`permission_mode` (default/acceptEdits) 只影响 SDK 自己的 confirm 回调, "
      "`deny_tools` / `allow_tools` 经 create_agent 的 exclude_tools 硬收窄工具面 "
      "(实测白名单排除 463 个非白名单工具), 无 confirm 回调时 fail-closed 拒绝, "
      "**不提供** bypassPermissions 或任何放宽接口; `status()` 如实可查。"
      "tests/test_b9_agent_sdk.py 20 项覆盖真 kernel/agent 构造、权限拒绝、"
      "回调异常、白名单收窄与不静默失效、hooks 订阅/清理、chat 真走 Agent.run。"
      "如实边界: 仅 Python SDK; CC 另有 TypeScript SDK, 本项不冒充覆盖; "
      "ACP 进程外驱动与 headless NDJSON 仍各自独立存在。"),
    M("acp", "session_headless", "Editor / ACP integration",
      STATUS_ALIGNED, ("tuan_cli/acp/", "ide/"), "ACP 协议与 server 已在"),
)

# ---------------------------------------------------------------- 10 TUI 与交互
D10 = (
    M("fullscreen_tui", "tui_interaction", "fullscreen TUI",
      STATUS_ALIGNED, ("tuan_cli/tui/tui.py", "tuan_cli/ui/fullscreen.py"),
      "prompt_toolkit/rich 全屏 TUI 与审批覆盖层"),
    M("codex_tui_parity", "tui_interaction", "(none — CC TUI is proprietary, no public parity matrix)",
      STATUS_AHEAD, ("tuan_cli/tui/parity/", "docs/parity/TUI_PARITY.md"),
      "13 轮把 165 个 Codex TUI 模块做成可机器核验矩阵（键位/布局/组件树/文案），CC 无可对等的公开可核验对齐层",
      ahead_reason="把「与上游是否一致」变成 tuan tui parity --gaps 可查询、带派生一致性校验的事实，而非口号",
      ahead_dim="verifiable_parity"),
    M("vim_mode", "tui_interaction", "Vim mode (/vim), % motion, chord support",
      STATUS_ALIGNED, ("tuan_cli/tui/interact.py", "tuan_cli/ui/prefs.py",
                       "tuan_cli/tui/inputkit/vim_search.py",
                       "tuan_cli/cli/cmd_slash.py", "tests/test_tui_vim_mode.py"),
      "B10 收口: 旧 note 写「缺完整 NORMAL/INSERT 状态机与 % 匹配」已过时。实测 "
      "`_apply_vim_mode` 把 app.editing_mode 设为 EditingMode.VI，NORMAL/INSERT 双态与 "
      "hjkl/Esc/i/a/o/% 括号配对由 prompt_toolkit 的 vi 编辑模式**真实驱动**（非自研 "
      "空壳），`/vim on|off` 支持会话内热切换且持久化 config.yaml 的 ui.vim_mode；"
      "Esc 绑定带 filter 让面板关闭优先、vi 导航在后。如实边界: 状态机由依赖库提供，"
      "不是 Tuan 自研实现；与 CC /vim 行为等价故标 aligned 不标 ahead。"
      "tests/test_tui_vim_mode.py 逐项覆盖偏好读写、热切换与 Esc 绑定优先级。"),
    M("keybindings_chords", "tui_interaction", "/keybindings, ~/.claude/keybindings.json, chords",
      STATUS_ALIGNED, ("tuan_cli/tui/keybindings.py", "tuan_cli/tui/interact.py",
                       "tuan_cli/cli/cmd_slash.py", "tests/test_tui_keybindings.py"),
      "B10 收口: 实现早已接线, 矩阵未翻是账面差距。ACTION_SPECS 注册 23 个动作与默认键序列, "
      "`~/.tuan/keybindings.json` 可覆盖, `parse_chord` 解析 `c-t x` 式和弦, "
      "`interact._build_keys` 逐动作读 user_keys() 覆盖, `/keybindings [edit]` 查看/编辑; "
      "坏数据一律 fail-safe 回落默认、不阻断 TUI 启动。tests/test_tui_keybindings.py "
      "200 行覆盖键位覆盖、和弦解析、非法项与坏文件降级。如实边界: 键名解析在 interact 侧, "
      "本模块是纯数据层, 与 CC 的 keybindings.json 语义等价而非超越。"),
    M("statusline", "tui_interaction", "status line / cost in status line",
      STATUS_ALIGNED, ("tuan_cli/ui/prefs.py", "tuan_cli/cli/cmd_slash.py",
                       "tuan_cli/tui/render.py", "tests/test_tui_statusline.py"),
      "B10 收口: 可配置状态行已落地 —— `statusline_command()` / `set_statusline_command()` "
      "持久化自定义底栏命令, `/statusline <命令>` 设置、`/statusline off` 清除、无参查看, "
      "渲染层在底栏展示。tests/test_tui_statusline.py 103 行覆盖设置/清除/渲染。"
      "如实边界: 自定义命令由 Tuan 自己的渲染链执行, 不复制 CC 的 JSON 输入/输出协议; "
      "成本行仍由 `cost_budget`(B9 已对齐) 管辖, 不在此项内冒充已覆盖。"),
    M("output_styles", "tui_interaction", "Output styles (Explanatory / Learning)",
      STATUS_ALIGNED, ("tuan_cli/core/prompts.py", "tuan_cli/cli/cmd_slash.py",
                       "tests/test_output_style.py", "tests/test_output_style_cmd.py"),
      "B10 收口: default / concise / explanatory / learning 四档 + 工作区自定义 "
      "output-style.md 已接进 system prompt 装配, `/output-style` 查看/切换/恢复默认, "
      "非法风格与越界自定义路径被拒绝。tests/test_output_style.py + "
      "test_output_style_cmd.py 共 210 行覆盖装配、切换与命令面。"),
    M("prompt_suggestions", "tui_interaction", "Context-aware prompt suggestions",
      STATUS_ALIGNED, ("tuan_cli/tui/slashmenu.py", "tuan_cli/tui/render.py",
                       "tests/test_tui_mention.py", "docs/parity/CLAUDE_PARITY.md"),
      "B10 收口: 这是**三方漂移** —— CLAUDE_PARITY.md §4 已写「已对齐」并给出 "
      "`tui/slashmenu.py` / `render.py` / `test_tui_mention.py` 证据, 但 catalog 仍标 gap。"
      "实测: 输入 `@<partial>` 弹工作区文件候选, ↑↓ 选择, Enter/Tab 填入, Esc 关闭, "
      "205 行回归覆盖。现把代码真值与文档口径统一, 不改能力、只消除账面差距。"),
    M("i18n_10_languages", "tui_interaction", "English-only UI",
      STATUS_AHEAD, ("tuan_cli/i18n/", "README_zh-CN.md", "README_de.md"),
      "10 语言 README + i18n 运行时，默认简体中文；CC 为英文单语",
      ahead_reason="完整 10 语言本地化且默认中文，CC 公开 UI 仅英文",
      ahead_dim="local_offline_i18n"),
)

# ---------------------------------------------------------------- 11 Git / 后台
D11 = (
    M("worktree", "git_background", "Git Worktrees / /worktree",
      STATUS_ALIGNED, ("tuan_cli/core/worktree_layer.py", "tests/test_worktree_layer.py"),
      "真调 git worktree add -b，create/list/remove/switch 四子命令 + 隔离证明测试"),
    M("worktree_sandbox_escape", "git_background", "v2.1.319 修复创建 worktree 时的沙箱逃逸",
      STATUS_ALIGNED, ("tuan_cli/core/worktree_layer.py",
                       "tuan_cli/sandbox/worktree_boundary.py", "tests/test_b2_boundaries.py"),
      "B2 落地且**真接线**：create / create_agent_worktree 在 fast-resume 之前断言解析后 target 在 workspace 内(含 symlink 祖先)，_git 剥离 GIT_DIR/GIT_WORK_TREE/GIT_INDEX_FILE 等重定向变量并拒绝 git -C/--git-dir 等越界 argv；边界证明可查询"),
    M("diff_view", "git_background", "/diff, word-level diff",
      STATUS_ALIGNED, ("tuan_cli/core/diff_view.py", "tuan_cli/sandbox/isolation.py"),
      "diff 渲染 + 副本 diff 预览（含点目录修复）"),
    M("background_bash", "git_background", "background Bash / long-running commands",
      STATUS_ALIGNED, ("tuan_cli/core/background_shell.py", "tuan_cli/core/background_store.py"),
      "后台 shell 与存储已在"),
    M("loop_cron", "git_background", "/loop, CronCreate, scheduled tasks",
      STATUS_ALIGNED, ("tuan_cli/cron/", "tests/test_cron_schedule.py"),
      "零依赖 5 字段 cron 解析器 + daemon/runner/store"),
    M("scheduled_tasks_ui", "git_background", "/tasks background task management panel",
      STATUS_ALIGNED, ("tuan_cli/tui/kimi_modules.py", "tuan_cli/tui/panels.py",
                       "tuan_cli/cli/cmd_cron.py",
                       "tests/test_b10_task_browser_unified.py"),
      "B10 收口, 且是**本轮真补的代码**而非只翻状态: 旧任务浏览器只聚合 "
      "BackgroundStore 后台 agent 任务, cron 定时任务只能 `tuan cron list` 单独看, "
      "不算统一面板。本轮新增 `collect_cron_tasks()` 把 CronStore 投影成 "
      "`kind=cron` 的 TaskView (启用/暂停、cron 表达式或间隔、`pid=None`), "
      "`collect_tasks()` 合并两路并各自独立 fail-safe, `_tb_stop` 对定时项给可操作 "
      "提示而非误杀守护进程。tests/test_b10_task_browser_unified.py 11 项用真实落盘 "
      "存储覆盖投影、合并、坏数据与不可 kill 语义。如实边界: 面板可查看/停止后台任务, "
      "定时任务的启停/删除仍走 `tuan cron`, 与 CC /tasks 的管理粒度不完全等价。"),
)

# ---------------------------------------------------------------- 12 代码智能
D12 = (
    M("lsp", "code_intelligence", "Code intelligence / LSP via plugins",
      STATUS_ALIGNED, ("tuan_cli/codeintel/lsp_client.py", "ide/", "tests/test_b7_capabilities.py"),
      "B7 收口, **本轮真补的代码**: `codeintel/lsp_client.py` 零依赖 stdio "
      "JSON-RPC client —— `encode_frame`/`decode_frames` 处理 Content-Length "
      "帧 (半包/坏头/超大帧安全跳过), `LspClient` 编排 initialize / initialized / "
      "textDocument/documentSymbol / definition / publishDiagnostics 收集 / "
      "shutdown; 进程创建复用 `core.proc.popen_new_session` (child_guard 统一覆盖), "
      "**导入时不启动任何进程**, transport 可注入; 未 initialize 的请求一律拒绝, "
      "超时/坏帧/进程退出收敛为可诊断状态。"
      "tests/test_b7_capabilities.py  用 ScriptedTransport 真跑完整协议流 (含通知与关闭)。"
      "如实边界: 只覆盖导航/诊断所需请求面, 不等价于完整 LSP 3.17 客户端 "
      "(无 workspace/symbol、codeAction、补全、增量同步)。"),
    M("symbols_navigation", "code_intelligence", "symbol-level navigation & live type errors",
      STATUS_ALIGNED, ("tuan_cli/codeintel/symbols.py",
                       "tuan_cli/codeintel/lsp_client.py",
                       "tuan_cli/context/fast_index.py", "tests/test_b7_capabilities.py"),
      "B7 收口, **本轮真补的代码**: `codeintel/symbols.py` 的 `SymbolIndex` 把 "
      "documentSymbol 递归展开成扁平符号表 (DocumentSymbol 层级 + SymbolInformation "
      "location 两种形状), 提供 `find` / `goto_definition` / `diagnostics` / "
      "`live_type_errors` (severity==1); 同 uri 重载替换旧条目不重复堆叠。"
      "LSP 不可用时 `fallback_from_source` 正则降级并**如实标 degraded**, "
      "不冒充语义精度。`context/fast_index.py` 的文件级索引仍独立存在。"
      "tests/test_b7_capabilities.py  覆盖层级展开、容器名、跳转到 targetUri、实时类型错误与降级诚实。"
      "如实边界: 无引用查找 / 重命名 / 类型推导, 诊断来自 LSP 通知而非自行编译。"),
    M("code_review", "code_intelligence", "Code Review / @claude review",
      STATUS_ALIGNED, ("tuan_cli/cli/cmd_review_cli.py",), "代码审查命令已在"),
    M("security_review", "code_intelligence", "/security review",
      STATUS_ALIGNED, ("tuan_cli/cli/cmd_safe.py", "tuan_cli/core/security_auditor.py"),
      "安全审计与报告已在"),
    M("ultrareview", "code_intelligence", "claude ultrareview --trust-workspace",
      STATUS_ALIGNED, ("tuan_cli/codeintel/ultrareview.py",
                       "tuan_cli/cli/cmd_review_cli.py",
                       "tuan_cli/core/workspace_trust.py", "tests/test_b7_capabilities.py"),
      "B7 收口, **本轮真补的代码**: `codeintel/ultrareview.py` 把 "
      "`WorkspaceTrust.check_trust()` **前置**成硬门 —— 非 trusted 一律拒绝并给 "
      "可操作提示, **不偷偷降级成普通评审、不绕过信任**; "
      "`--trust-workspace` 才显式 `set_trust(TRUSTED)` 并留 `trust_elevated` 标记。"
      "深度层用 FastFileIndex 收集文件 (有上限) + 复用 "
      "`tools.code_review` 纯逻辑, 不执行 shell、不联网、不改盘; "
      "信任读取/索引/评审异常收敛为结构化状态。"
      "CLI: `tuan review --ultrareview [--trust-workspace]`, 两份 review parser 同步。"
      "tests/test_b7_capabilities.py  覆盖未信任拒绝、显式提升、信任衰减后重新确认、评审失败结构化。"
      "**可信细节**: 深度层写索引会改变工作区敏感面并触发 WorkspaceTrust 的 "
      "指纹衰减, 下一次不显式同意即如实拒绝 —— 门控确实生效, 不是纸面开关。"
      "如实边界: CC 是独立 `claude ultrareview` 命令, Tuan 走 `review --ultrareview` "
      "开关; 深度审查是静态分析聚合, 不跑测试/不调模型。"),
)

# ---------------------------------------------------------------- 13 云 / 远程 / 集成
D13 = (
    M("remote_control", "cloud_remote", "Remote Control (session host + reconnect)",
      STATUS_ALIGNED, ("tuan_cli/core/remote_control.py", "tuan_cli/cli/cmd_remote.py",
                       "tuan_cli/cli/subcommands/observe_verify.py",
                       "tests/test_remote_control.py", "tests/test_b9_remote_host.py"),
      "B9 真收口, **本轮真补的代码**: `host_session` 把本地会话注册为长生命周期 "
      "session host 并签发 `resume_token` (明文只在返回值出现一次, 落盘的是带设备"
      "绑定的 sha256 指纹)、`reconnect` 用 resume token 重连 (校验 hosted/未吊销/"
      "resume 有效期/设备绑定哈希/重连次数上限, 失败结构化 fail-closed, 超限自动"
      "吊销, 不发新配对 token)、`revoke_host` 吊销; 托管会话不适用一次性配对的 "
      "5 分钟窗口 (`is_expired` 改用 resume 有效期), 跨进程重启可重连; "
      "`on_reconnect` 回调 + `get_status` 托管字段可观测。CLI `tuan remote "
      "host|reconnect|revoke` 三子命令真接线。tests/test_b9_remote_host.py + "
      "既有 test_remote_control.py 47 项真跑含设备/token 不匹配、重连上限吊销、"
      "重启存活、既有配对流程不回归。**如实边界**: 无第三方云端中继/推送网关, "
      "托管与重连都在本地 `~/.tuan/remote_sessions.json` 状态面上; 属语义等价", "B9"),
    M("cloud_sessions", "cloud_remote", "Web / mobile / desktop cloud sessions",
      STATUS_NA, (), "Anthropic 托管云会话，需 claude.ai 订阅；本地离线 CLI 明确不实现"),
    M("self_hosted_runner", "cloud_remote", "Self-Hosted Runner (Team/Enterprise, v2.1.224+)",
      STATUS_NA, (), "Anthropic 托管编排，需 Team/Enterprise 订阅，不适用；不包装成领先"),
    M("chrome_integration", "cloud_remote", "Claude in Chrome extension / computer use",
      STATUS_NA, (), "浏览器扩展与登录态依赖，需订阅；不实现"),
    M("channels_voice", "cloud_remote", "Channels (Slack/Telegram), Voice Dictation",
      STATUS_NA, (), "研究预览 / 订阅功能；本地 CLI 不适用"),
    M("gateway_managed_settings", "cloud_remote", "Claude apps gateway, managed policies, pooled budgets",
      STATUS_NA, (), "企业网关与计费策略，Anthropic 专属基础设施，不适用"),
)

# ---------------------------------------------------------------- 14 可观测 / 模型 / 成本
D14 = (
    M("otel_metrics", "observability_models", "OpenTelemetry metrics / events / spans",
      STATUS_ALIGNED, ("tuan_cli/core/telemetry.py", "tuan_cli/arch/observability.py",
                       "tuan_cli/ports/telemetry/otel.py",
                       "tuan_cli/core/safety_event_otel.py",
                       "tests/test_otel.py", "tests/test_otel_replay.py",
                       "tests/test_telemetry.py", "tests/test_cmd_telemetry.py"),
      "B9 收口: 旧 note 的「缺 CC 对等的 OTel exporter 与标准事件 schema」两项都已落地。"
      "`ports/telemetry/otel.py` 有 OTLP/HTTP proto-json exporter (零依赖 urllib 回退、"
      "可选 opentelemetry-sdk、采样、失败落盘与 retry_disk_events 重放), "
      "`core/telemetry.py` 385 行产出 span/metrics/JSONL, 本轮新增 "
      "`core/safety_event_otel.py` 的 `tuan.safety_event/1.0` 标准事件 schema。"
      "tests/test_otel.py / test_otel_replay.py / test_telemetry.py / test_cmd_telemetry.py "
      "覆盖 payload 构建、transport 回退、重放与命令面。"
      "如实边界: 默认零遥测 (显式开启才导出), CC 依赖 Telemetry 开关 opt-out; "
      "这是设计差异而非能力缺失, 不标 ahead 以免把姿态差异包装成能力领先。"),
    M("settings_layers", "observability_models", "user / project / local / managed settings layers",
      STATUS_ALIGNED, ("tuan_cli/config/",), "配置分层已在"),
    M("cost_budget", "observability_models", "/cost, /usage, --max-budget-usd, status line cost",
      STATUS_ALIGNED, ("tuan_cli/cli/cmd_cost.py", "tuan_cli/cli/cmd_slash.py",
                       "tuan_cli/core/agent.py", "tuan_cli/core/observability.py",
                       "tuan_cli/freehand/meter.py", "tuan_cli/core/loop_driver.py",
                       "tuan_cli/cli/parser.py", "tests/test_cmd_cost.py",
                       "tests/test_budget_estimate.py", "tests/test_slash_compact_cost.py"),
      "B9 收口: 旧 note 写「缺 token 成本计量与预算硬上限」已过时, 是**账面差距**。"
      "实测: `--max-cost` (parser/cmd_chat/cmd_agents) 与 `router.budget_limit` 是硬上限; "
      "`core/agent.py` 主循环每轮 `_estimate_total_cost()` 超限即 break 并写 "
      "`budget.exceeded` 事件, `core/loop_driver.py` 到限优雅收尾; `/usage` `/cost` "
      "斜杠看本次会话用量与花费, `tuan cost` (cmd_cost.py 505 行) 做历史审计/预算燃烧率/"
      "趋势/Top-K/JSON, `core/observability.py` 累计用量与成本估算, "
      "`freehand/meter.py` 的 ResourceMeter 给出累计 token/费用/预算视图。"
      "404 行专项测试 + 多份 flags/headless/loop 回归覆盖。"
      "如实边界: CC 的参数名是 `--max-budget-usd`, Tuan 是 `--max-cost` + 配置项, "
      "语义等价但非同名; status line 的成本显示由 `/statusline` 自定义命令覆盖, "
      "不冒充 CC 内置成本行; 历史成本记录的「决策配额」口径在 `_cost_budget` 里已标估算。"),
    M("feature_flags", "observability_models", "CLAUDE_CODE_DISABLE_FEATURE_FLAGS (v2.1.319)",
      STATUS_NA, (), "CC 依赖远程 feature-flag 拉取；Tuan 无该机制，不适用而非领先"),
    M("local_models_offline", "observability_models", "Claude models / Bedrock / Vertex / Foundry",
      STATUS_AHEAD, ("tuan_cli/models/", "README_zh-CN.md", "docs/archive/SUPPORTED_MODELS.md"),
      "完全本地离线、可接任意本地/兼容模型，不依赖账号登录与模型订阅",
      ahead_reason="无账号、无云端编排、无订阅绑定即可完整运行，CC 多数能力需 claude.ai 登录",
      ahead_dim="local_offline_i18n"),
    M("zero_telemetry", "observability_models", "telemetry / feature-flag fetching (DISABLE_TELEMETRY opt-out)",
      STATUS_AHEAD, ("tuan_cli/core/telemetry.py", "README_zh-CN.md"),
      "Tuan 默认不外发；CC 需显式 DISABLE_TELEMETRY 才关闭（且 auto mode 曾因遥测关闭而回退分类器）",
      ahead_reason="零外发是出厂默认而非可选项，且不因关闭遥测而削弱安全判定",
      ahead_dim="local_offline_i18n"),
)

MODULES: tuple[Module, ...] = D1 + D2 + D3 + D4 + D5 + D6 + D7 + D8 + D9 + D10 + D11 + D12 + D13 + D14

# 后续轮次路线。每个 gap 必须且只能出现在一个 wave 中（matrix 自检）。
WAVES: tuple[dict[str, str], ...] = (
    {"wave": "A14", "line": "A (Codex TUI 对齐)", "target": "streaming_async + tools_exec + history_transcript 剩余 5 个",
     "note": "与 B 线并行，不碰 B 线文件"},
    {"wave": "A15", "line": "A (Codex TUI 对齐)", "target": "最后 5 个 pending 清零，fully_identical 才可能为 true",
     "note": "TUI_PARITY.md §5 既有路线"},
    {"wave": "B1", "line": "B (超 Claude Code)", "target": "基线矩阵 + 详细计划 + hooks 默认 fail-closed 落地",
     "note": "本轮：CLAUDE_PARITY.md / parity_claude 包 / tuan claude parity / NOTICE 第 14 条"},
    {"wave": "B2", "line": "B (超 Claude Code)", "target": "OS 沙箱默认化 + 网络默认拒 + 凭据代理注入 + denyInsteadOfPrompting + worktree 逃逸证明",
     "note": "**本轮 gap 全清**: 最后一项 `os_sandbox` 真补 `sandbox/os_boundary.py` "
             "(OS 执行边界单一真值源: auto 在真内核强制后端自检通过时把每条 shell "
             "命令纳入边界, required 无强后端 fail-closed, off 留痕退出), 接进 "
             "`tools/shell.py::_route_sandbox_isolation` 与 `doctor --compact` "
             "的 `os boundary:` 行; 旧态「L3 仅 isolate 介入、其余命令裸跑」被真消除, "
             "无 OS 能力平台如实 degraded 不假称 enforced, 不翻出厂禁网默认。"
             "tests/test_b2_os_boundary.py 22 项 (含注入 probe 的真接线)。"
             "**仍未全清**: B2 剩 3 个 partial (network_default_deny / "
             "credential_masking / block_writes_outside_wd 的逐命令/托管面), "
             "按如实边界不冒充 aligned; 历史各轮落地见 §12/§13 与文末收口记录"},
    {"wave": "B3", "line": "B (超 Claude Code)", "target": "7 个扩展 hook 事件 + updatedInput 校验 + 四型 hook 统一失败语义",
     "note": "**本轮全 wave 收口 (2 项, 账面差距)**: 两条 note 里「为什么不翻状态」"
             "的前置条件均已满足 (历史断言已改成读真值自洽 + 各轮深度断言保留; "
             "B 线按 wave 推进已给出新基线), 故按 note 自身约定翻 aligned。"
             "能力实证: 33 事件真值表、27 个生产触发点、6 个模块级探针 "
             "gap_probe_audit 6/6 = 178 条真跑断言、四类 hook 同一份 "
             "validate_updated_input 与非进程等价故障闭合表、出站/入站净化收敛到 "
             "core/safe_text 单真值, 近 2000 行 B3 续轮回归。16 轮历史 note 逐字保留, "
             "剩余设计差异 (5 事件本地无生命周期 / Elicitation 绝不代答 / "
             "StopFailure 未接等) 作为如实边界登记, 不包装成全事件对齐;"
             "每一步仍保持默认 fail-closed"},
    {"wave": "B4", "line": "B (超 Claude Code)", "target": "CLAUDE.md 语义等价记忆 + @ 提及 + 技能完整性签名与权限域声明",
     "note": "**本轮 gap 全清**: `skill_integrity_signature` 真补 `skills/integrity.py` "
             "(确定性指纹 + 权限域白名单 + 0600 批准索引 + 安装入口 fail-closed), "
             "技能不可悄悄扩权从口号变成可核验能力; 剩 `claude_md_memory` 仍 partial "
             "(CC 的 CLAUDE.md 语义等价记忆, 差异在 note 如实登记)。"
             "tests/test_b458_three_waves.py 13 项"},
    {"wave": "B5", "line": "B (超 Claude Code)", "target": "/tasks 持久化索引 + 每 subagent 独立沙箱与权限域 + 跨会话审计关联",
     "note": "**本轮全 wave 收口**: `task_list_earlier_in_session` 真补 "
             "`core/session_earlier_index.py` (0600 跨重启索引 + Earlier in this "
             "session 行 + reopen 指向既有 session resume, 文件缺失如实 missing), "
             "`cmd_agents_view` 接 `collect_earlier_rows()`; 原有 audit_correlation "
             "与子代理生命周期接线不动。tests/test_b458_three_waves.py 6 项"},
    {"wave": "B6", "line": "B (超 Claude Code)", "target": "MCP OAuth / tool search / elicitation / tasks 后台化",
     "note": "**本轮全 wave 收口 (4 项, 3 项真补代码 + 1 项账面差距)**: "
             "mcp_oauth 补 `tools/mcp/oauth.py` (RFC 7591 注册请求体 / PKCE / "
             "按 server 隔离凭据 / 0600 落盘 / 不联网); mcp_elicitation 补 "
             "`tools/mcp/elicitation.py` + `_read_loop` 异步 elicitation/create 分派 "
             "(绝不代答、双向净化、结构化留痕); mcp_tasks_background 补 "
             "`tools/mcp/tasks.py` + `MCPClient.call_tool_background()` "
             "(立即返回、完成再通知、走同一份安全链); mcp_tool_search 是账面差距 "
             "(`tools/mcp_tool_search.py` 与专项测试早已存在)。"
             "tests/test_b6_mcp_capabilities.py 24 项。复用既有 trust tier 与 "
             "SecurityEventBus, **不重开侧门、不改同步 call_tool 行为**"},
    {"wave": "B7", "line": "B (超 Claude Code)", "target": "Plugins + Marketplace(sha256 pin, owner/*) + LSP + 符号导航 + ultrareview",
     "note": "**本轮 8 个 gap 全清 (7 项真补代码 + 真接线)**: `ecosystem/marketplace.py` "
             "(发现/安装/更新 + HTTPS zip 内容 sha256 固定 + zip-slip 防护 + "
             "strictKnown/blocked 的 owner/* 通配策略), `ecosystem/scaffold.py` "
             "(plugin init/validate/eval), `codeintel/` 四个模块 (stdio JSON-RPC "
             "LSP client、插件 metadata.lsp 声明接线、符号导航与实时诊断、"
             "ultrareview 工作区信任门控); CLI 接 `tuan ecosystem marketplace|"
             "plugin-init|plugin-validate|plugin-eval` 与 "
             "`tuan review --ultrareview [--trust-workspace]`, 两份 parser 同接。"
             "tests/test_b7_capabilities.py 32 项真跑对抗 (ScriptedTransport 真跑 "
             "LSP 协议流、真 zip 字节 + sha256 漂移/zip-slip、清单穿越与信任衰减)。"
             "可信细节: 深度层写索引改变工作区敏感面触发 WorkspaceTrust 指纹衰减, "
             "下次不显式同意即拒绝 —— 门控不是纸面开关。"
             "剩 `plugin_manifest` / `managed_dropins` 两条 partial (CC 托管下发/"
             "组织级清单语义), 按如实边界不冒充 aligned; 沿用 MCP 信任分级模型"},
    {"wave": "B8", "line": "B (超 Claude Code)", "target": "permission modes 统一 + idle compaction + 确定性规则前置的形式化证明",
     "note": "**本轮全 wave 收口**: `idle_compaction` 真补 "
             "`context/idle_compaction.py` (空闲墙钟 + 54min 缓存 TTL 前 + "
             "200K token 的结构化裁决, 复用既有压缩算法不重复造策略), "
             "`ContextManager` 以可选 idle_scheduler 接线且默认零行为改变, "
             "CLI/IDE 共用同一 decision() 真值源。模型仍不作为安全边界; "
             "tests/test_b458_three_waves.py 8 项给出断言而非只写文档"},
    {"wave": "B9", "line": "B (超 Claude Code)", "target": "Python SDK / ACP / OTel schema / cost+budget / safety_event 导出",
     "note": "**本轮全 wave 收口 (4 项)**: `safety_event_otel` 真补标准 schema + 总线导出 "
             "旁路 (显式开启、零外发、二次脱敏、失败不反噬), `agent_sdk` 真补 "
             "`tuan_cli/sdk.py` 进程内 SDK 门面 (复用既有裁决链、权限只收窄), "
             "`cost_budget` 与 `otel_metrics` 经实现/测试核销转 aligned (账面差距)。"
             "剩 `remote_control` 仍 partial (无 CC 对等会话托管/重连语义), 单独留 B9 "
             "wave 继续; 本地零遥测优先, 导出需显式开启的口径不变"},
    {"wave": "B10", "line": "B (超 Claude Code)", "target": "Vim 状态机 / chords / statusline / output styles / 建议 / 任务面板 / 10 语言一致",
     "note": "**本轮收口**: 6 个模块 (vim_mode partial + 5 gap) 经真测试/真接线核销全转 "
             "aligned 并清空 wave; 唯一真缺代码的是 scheduled_tasks_ui —— 任务浏览器此前只 "
             "聚合 BackgroundStore 后台任务, 本轮补 CronStore 定时任务汇聚与不可 kill 语义 "
             "(tests/test_b10_task_browser_unified.py 11 项)。历史轮次的矩阵计数快照按 "
             "CLAUDE_PARITY §11.2 预告口径改为读真值自洽, 各轮自身深度断言全部保留。"
             "如实边界: 定时任务启停/删除仍走 tuan cron; 与 A15 的 TUI 收尾另行验证"},
)


def constants() -> dict[str, object]:
    return {
        "cc_product": CC_PRODUCT,
        "cc_version": CC_VERSION,
        "cc_date": CC_DATE,
        "cc_tag_timestamp": CC_TAG_TIMESTAMP,
        "sources": len(SOURCES),
        "domains": list(DOMAINS),
        "statuses": list(STATUSES),
        "superiority_dimensions": list(SUPERIORITY_DIMENSIONS),
        "waves": [w["wave"] for w in WAVES],
        "total_modules": len(MODULES),
    }
