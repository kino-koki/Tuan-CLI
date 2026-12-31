"""斜杠命令处理器 —— REPL 内 /xxx 命令。

拆分自 commands.py。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from ..i18n import t
from ._ui_singleton import ui
from .cmd_slash_blast import _cmd_blast
from .cmd_slash_goal import _cmd_goal
from .cmd_slash_mcp import _cmd_audit, _cmd_mcp
from .cmd_slash_offline import _cmd_offline
from .cmd_slash_sandbox import _cmd_sandbox
from .cmd_slash_boundary import (
    _cmd_rewind as _boundary_rewind,
    _cmd_handoff as _boundary_handoff,
    _cmd_worktree as _boundary_worktree,
    _cmd_subagent_enhanced,
)
from .cmd_slash_image import _cmd_image
from .cmd_slash_memory import _cmd_memory
from .cmd_slash_provider import _cmd_provider
from .cmd_slash_session import _cmd_export, _cmd_import
from .cmd_slash_superagent import _cmd_superagent
from .cmd_drive import cmd_drive
from .cmd_slash_claude import (
    cmd_fork,
    cmd_branch,
    cmd_cd,
    cmd_btw,
    cmd_copy,
    cmd_tasks,
    cmd_background,
    cmd_theme,
    cmd_color,
    cmd_loop,
    cmd_review,
    cmd_simplify,
    cmd_debug,
    cmd_config_slash,
    cmd_batch,
    cmd_dataviz,
    cmd_design,
    cmd_artifacts,
    cmd_auto_mode_setup,
)

import logging
log = logging.getLogger(__name__)


_HELP = """
可用斜杠命令 (Slash Commands)

── 核心层 (Core, / 弹出菜单默认展示) ──
  /help      显示帮助
  /model     切换/查看模型
  /mode      切换运行模式 (chat/sync/auto/yolo; 旧名 standard/plan/collaboration/gantong/lingma/boundless 可用)
  /memory    查看记忆
  /clear     清空对话上下文 (OpenCode /new 别名)
  /compact   手动压缩上下文 (折叠旧历史)
  /context   上下文占用
  /cost      成本估算 (token + 缓存命中率 + 费用)
  /usage     本次会话 token 用量
  /undo      精细回滚 (事务化账本: /undo /undo N /undo <file> /undo all /undo --safe)
  /diff      工作区变更摘要 (支持 /diff <file> / /diff --full)
  /export    导出会话为 Markdown 文件 ( /export [文件名] )
  /exit      退出
  /status    会话状态摘要 (模型/模式/上下文/用量/韧性)
  /tools     列出可用工具
  /skills    列出技能
  /mcp       MCP 管理 (list/tools/audit/security)
  /permissions  展示当前生效的权限策略 (只读)
  /web       启动本地 Web 工作台 (无参数) 或快捷联网 ( /web <URL> 或  /web search <关键词> )
  /webphone 启动竖屏手机 Web 工作台 (终端等价命令: tuan webphone)
  /plan      切换 Plan 模式 (只读分析, 修改类工具被拦截)

── 专家层 (Expert, 折叠; 输入 /<首字母> 前缀或 /help 可查全部) ──
  [...]/add-dir   把工作区外目录纳入本会话可读上下文 ( /add-dir <路径>; 无参列出 )
  [...]/agents    会话/Agent 管理面板 ( /agents [view|watch|kill <id>]; 同 tuan agents )
  [...]/approvals 审批三档切换 (Codex 同款): read-only / auto / full-access
  [...]/audit     审计报告 (统计/查看/导出合规报告)
  [...]/blast     Blast Radius 交互式可视化 (影响半径/安全风险/工具统计)
  [...]/budget    查看/设置成本预算上限 ( /budget <USD> )
  [...]/checkpoint  会话检查点 ( /checkpoint save 保存;  restore [id] 回滚; list 查看 )
  [...]/clear-images  清除待发送的图片
  [...]/commands  热插拔命令管理: list / reload / enable <名> / disable <名>
  [...]/code      代码感知问答: ContextForge 检索工作区后带上下文执行 ( /code <任务> )
  [...]/effort    切换推理投入 low/medium/high
  [...]/gh-borrow GitHub 参考借力 ( /gh-borrow <关键词> 检索公开代码作参考 )
  [...]/goal      Goal 模式 (/goal <目标描述>, 循环直到条件满足)
  [...]/handoff   会话交接 ( /handoff 生成摘要 -> 开新会话继续 )
  [...]/hooks     用户级 Hooks ( /hooks 列出已配置脚本; /hooks test 触发一次)
  [...]/image     图片管理 + AI 生成 ( /image <路径|URL> · /image generate <描述> · /image list )
  [...]/images    列出当前待发送的图片
  [...]/impact    展示操作账本与影响半径 (哪些文件被改、改了几步)
  [...]/import    导入 Markdown 对话 ( /import <文件路径> )
  [...]/init      扫描工作区生成 TUAN.md 项目规则
  [...]/log       最近工具调用历史 ( /log [N] 默认 15 条 )
  [...]/mcp-tools MCP Tool Search 上下文占用 (report/on/off/search)
  [...]/keybindings 查看/编辑键位与和弦序列 ( ~/.tuan/keybindings.json )
  [...]/statusline 设置自定义底栏命令 ( /statusline <命令>; off 清除 )
  [...]/output-style 切换输出风格 (default/concise/explanatory/learning)
  [...]/vim      切换 vi 编辑模式 ( /vim on|off )
  [...]/more      展开上一条被折叠的长输出
  [...]/offline   离线模式 (Ollama 本地模型管理)
  [...]/personality 人设管理 ( /personality [list|show|set <人设名>|auto] )
  [...]/provider  查看/设置/清除 API Key 与供应商 ( /provider set <ENV> <KEY> · /provider clear [ENV] )
  [...]/quit      退出
  [...]/reach     多平台联网读取能力层 (/reach <URL> | /reach doctor | /reach channels)
  [...]/resume    恢复历史会话 (编号/会话id/latest)
  [...]/session   会话管理 (无参列出; /session <编号|会话id|latest> 恢复)
  [...]/route     智能模型路由建议 (咨询式, 输入 /route <任务>)
  [...]/rewind    会话时间线回溯 ( /rewind 回退一步; /rewind list 列快照; /rewind to <N> )
  [...]/sandbox   沙箱执行 (在 Docker 容器中隔离执行危险命令)
  [...]/stats     Agent 可观测性面板 (trace/span/延迟/错误率, 需开启 telemetry)
  [...]/subagent  派发隔离子代理 (独立上下文) 执行任务并回收摘要
  [...]/superagent  Super-Agent: DeepSeek 双层架构 (start/stop/status/panel/ingest/speculate)
  [...]/swarm     多 Agent 协作 (强模型规划 -> 弱模型并发执行 -> 强模型验收)
  [...]/verify    编码验证闭环 (自动跑 test/typecheck/lint, 失败自修复)
  [...]/watch     观看视频: 字幕优先转写 + 档位抽帧 (/watch <路径|URL> [问题] [--detail 档位])
  [...]/worktree  git worktree 并行实验 ( create/list/remove/switch )
  [...]/workflow  动态并行工作流管理 ( list/status <wf>/result <wf>/cancel <wf>/retry <wf> )
  [...]/workflow-authoring  工作流编排模式 ( /workflow-authoring <主题>; /workflow authoring 别名 )
  [...]/deep-research  深度研究模式 ( /deep-research <主题>; /workflow deep-research 别名 )
  [...]/background  后台任务管理 ( create <任务>/list/status <id>/result <id>/cancel <id>; /bg 别名 )
  [...]/bg          后台任务管理 ( 同 /background; /bg create|list|status|result|cancel )
  [...]/branch    git 分支管理 ( create <名>/switch <名>/list/delete <名> )
  [...]/btw       发送前提醒 ( 在下次回复前附加一条提示 )
  [...]/cd        切换工作目录 ( /cd <路径>; 无参查看当前 )
  [...]/color     切换 UI 配色主题 ( /color [名]; 无参列出 )
  [...]/config    查看/编辑配置 ( /config get <key> / set <key> <val> / list )
  [...]/copy      复制最后输出到剪贴板 ( /copy [all] )
  [...]/debug     调试开关 ( /debug on|off; 查看日志/跟踪 )
  [...]/doctor    环境健康诊断 ( 检查 Python/Node/git/网络, 可 --fix 修复 )
  [...]/distill   知识蒸馏 ( 提炼会话洞察/经验; 需 self_improve 内核 )
  [...]/drive    长程自主驱动 ( /drive start|status|stop; 错误循环检测+自动纠偏 )
  [...]/fork      分叉当前会话 ( /fork; 生成新会话副本继续 )
  [...]/loop      循环执行直到条件满足 ( /loop <目标> <条件> )
  [...]/drive     长程驱动 ( /drive start [--hours N] [--cost N] <目标> · status [id] · stop <id> )
  [...]/review    代码审查 ( AI 审查工作区未提交变更 )
  [...]/code-review  代码审查 ( 同 /review; 显式代码评审别名 )
  [...]/security-review  安全审查 ( 扫描依赖/路径/注入风险 )
  [...]/simplify  简化重构 ( 对指定文件做去重/去死代码 )
  [...]/tasks     任务管理 ( 后台任务列表/状态/取消 )
  [...]/theme     切换主题 ( /theme [名]; 无参列出可用主题 )
  [...]/batch     批量后台任务 ( /batch <任务1> | <任务2> | ... )
  [...]/dataviz   数据可视化生成 ( /dataviz <数据描述> )
  [...]/design    前端设计生成 ( /design <界面描述> )
  [...]/artifacts Artifact 生成 ( /artifacts <工件描述> )
  [...]/auto-mode-setup  Auto 模式分类器展示与测试 ( /auto-mode-setup [test <tool> '<json>'] )
  [...]/language   切换界面语言 ( /language [代码]; 无参列出可用 )
  [...]/teamlead   外部专家团: 调度本机已安装的 CLI agent 组成开发团 ( /teamlead discover|plan|run )
  [...]/team       团组管理: 查看/审计本地团组状态 ( /team [show|audit] )
  [...]/keybindings  查看/编辑键位与和弦序列 ( ~/.tuan/keybindings.json; /keybindings edit 打开 )
  [...]/mouse       鼠标跟踪分级 ( off|wheel|buttons|all; wheel=滚轮, all=+悬停 )
  [...]/statusline  设置自定义底栏命令 ( /statusline <命令>; off 清除 )
  [...]/output-style 切换输出风格 ( default/concise/explanatory/learning 或自定义文件 )
  [...]/vim       切换 vi 编辑模式 ( /vim on|off; NORMAL/INSERT 双态, Esc/i/hjkl/% 等 )

提示: Enter 发送 · Esc+Enter 换行 · 多行可用三引号
TUI 中: 输入 / 或 +/ 即会弹出命令补全菜单 (Tab 切换, 回车执行; 仅列核心层, 输入首字母可展开专家层)"""


# 权威命令清单: 与 _handle_slash 的 elif 分支一一对应。
# 供 TUI / REPL 的补全词表、命令发现、ACP/IDE 能力清单共用, 避免多处维护漂移。
SLASH_COMMAND_NAMES: tuple = (
    "/add-dir", "/agents", "/audit", "/background", "/bg", "/blast", "/branch", "/btw", "/budget", "/cd", "/checkpoint", "/cua",
    "/clear", "/new", "/clear-images", "/color", "/commands", "/compact", "/config",
    "/context", "/copy", "/cost", "/debug", "/diff", "/distill", "/doctor",
    "/effort", "/exit", "/export", "/fork", "/gh-borrow", "/goal",
    "/help", "/hooks", "/image", "/init", "/images", "/impact", "/import", "/log",
    "/loop", "/drive", "/mcp", "/mcp-tools", "/memory", "/mode", "/auto-mode-setup", "/model", "/more", "/offline", "/permissions", "/plan", "/provider", "/quit", "/resume", "/review", "/code-review", "/route", "/sandbox", "/security-review", "/session", "/simplify", "/skills", "/stats",
    "/keybindings", "/statusline", "/output-style", "/vim", "/mouse", "/icons",
    "/status", "/subagent", "/superagent", "/swarm", "/tasks", "/theme", "/tools", "/undo", "/usage", "/verify",
    "/rewind", "/handoff", "/worktree",
    "/web", "/webphone", "/workflow", "/workflow-authoring", "/deep-research", "/code",
    "/watch", "/reach", "/approvals",
    "/personality",
    "/batch", "/dataviz", "/design", "/artifacts",
    "/language",
    "/teamlead",
    "/team",
    "/internet",
)


# 核心层命令: TUI "/" 面板默认展示 ≤ 20 项; 其余归入专家层。
# 分层只影响 TUI 补全菜单显示, 不改变 list_slash_commands() 的全集 (供 ACP/IDE 协商)。
# 权威分层定义已移至 slash_tier.py (§2.3), 此处保留兼容副本供 _handle_slash 与
# cmd_chat.py 的 slash_command_tiers() 使用; TUI 补全菜单应导入 slash_tier.slash_command_tier。
CORE_SLASH_COMMANDS: frozenset = frozenset({
    "/help", "/model", "/mode", "/memory", "/clear", "/new", "/compact",
    "/context", "/cost", "/usage", "/undo", "/diff", "/export",
    "/exit", "/status", "/tools", "/skills", "/mcp",
    "/web", "/plan",
})


def slash_command_tier(name: str) -> str:
    """返回命令层级: 'core' | 'expert' | 'hidden'。

    - core: 核心层, TUI "/" 面板默认展开即可见 (≤ 20 项)
    - expert: 专家层, 需输入首字母前缀才在补全菜单中出现
    - hidden: 隐藏层, 不进补全, 仅 /help 全量列出 (当前未使用)

    不认识的命令 (用户自定义热插拔命令) 归入 expert, 保证可见性。
    """
    if name in CORE_SLASH_COMMANDS:
        return "core"
    return "expert"


def slash_command_tiers() -> dict[str, str]:
    """枚举内置命令 -> tier 的映射表 (供 TUI 补全过滤器使用)。"""
    return {n: slash_command_tier(n) for n in SLASH_COMMAND_NAMES}


# 命令一句话描述 (补全菜单 display_meta / /help 用); 未收录的命令回退通用提示。
_CMD_META: dict[str, str] = {
    "/cua": "Computer Use 升级层: /cua status|caps|contract|check|menu|drills",
    "/add-dir": "把工作区外目录纳入本会话可读上下文 (/add-dir [路径])",
    "/help": "显示帮助",
    "/keybindings": "查看/编辑键位与和弦序列 (~/.tuan/keybindings.json)",
    "/mouse": "鼠标跟踪分级切换 (off|wheel|buttons|all, 对齐 Hermes /mouse)",
    "/icons": "活动图标档位 (dynamic|static|off|toggle; 输出/思考/工具/联网)",
    "/statusline": "设置自定义底栏命令 (/statusline <命令>; off 清除)",
    "/output-style": "切换输出风格 (default/concise/explanatory/learning 或自定义文件)",
    "/vim": "切换 vi 编辑模式 (/vim on|off; NORMAL/INSERT 双态, Esc/i/hjkl/% 等)",
    "/tools": "列出可用工具",
    "/skills": "列出技能",
    "/memory": "查看记忆",
    "/model": "切换模型",
    "/provider": "查看/设置/清除 API Key",
    "/usage": "本次会话 token 用量",
    "/cost": "本次会话花费",
    "/mode": "切换运行模式 (chat/sync/auto/yolo; 旧名 standard/plan/collaboration/gantong/lingma/boundless 可用)",
    "/effort": "切换推理档位",
    "/plan": "进入/退出只读规划模式",
    "/permissions": "权限模式设置",
    "/clear": "清空对话上下文 (OpenCode /new 别名)",
    "/new": "清空对话上下文 (OpenCode 别名)",
    "/compact": "压缩上下文",
    "/context": "查看上下文占用",
    "/undo": "撤销最近一次文件改动",
    "/diff": "查看最近改动 diff",
    "/impact": "分析改动影响面",
    "/export": "导出会话为 Markdown",
    "/import": "导入 Markdown 对话",
    "/resume": "恢复历史会话",
    "/session": "会话管理 (无参列出; /session <编号|会话id|latest> 恢复)",
    "/checkpoint": "会话检查点 (save/restore/list)",
    "/web": "启动本地 Web 工作台 (也可在终端直接敲 tuan web 一步呼出) 或快捷联网",
    "/webphone": "启动竖屏手机 Web 工作台 (也可在终端直接敲 tuan webphone)",
    "/watch": "观看视频: 字幕优先转写 + 档位抽帧 (/watch <路径|URL> [问题] [--detail 档位])",
    "/reach": "多平台联网读取能力层 (/reach <URL> | /reach doctor | /reach channels)",
    "/approvals": "审批三档切换 (Codex 同款): read-only / auto / full-access",
    "/code": "代码感知问答: 检索工作区后带上下文执行",
    "/commands": "热插拔命令管理: list/reload/enable/disable",
    "/verify": "编码验证闭环 (test/typecheck/lint 失败自修复)",
    "/agents": "会话/Agent 管理面板 (view/watch/kill <id>; 同 tuan agents)",
    "/subagent": "派发隔离子代理执行任务 (run/status)",
    "/superagent": "Super-Agent: DeepSeek 双层架构 (Router/Worker/事件驱动/Watchdog)",
    "/teamlead": "外部专家团: 调度本机已安装的 CLI agent 组成开发团 (discover/plan/run)",
    "/team": "团组管理: 查看/审计本地团组状态 (show/audit)",
    "/personality": "人设管理 (list/show/set/auto)",
    "/rewind": "会话时间线回溯 (快照回退)",
    "/handoff": "会话交接: 摘要压缩后开新会话",
    "/worktree": "git worktree 并行实验",
    "/workflow": "动态并行工作流管理",
    "/swarm": "多 Agent 协作",
    "/route": "智能模型路由建议",
    "/sandbox": "沙箱策略",
    "/offline": "离线模式",
    "/audit": "审计日志",
    "/blast": "多步骤批量执行",
    "/budget": "预算设置",
    "/goal": "目标分解执行",
    "/hooks": "钩子管理",
    "/init": "扫描工作区生成 TUAN.md 项目规则",
    "/image": "图片管理 + AI 生成 (多模态)",
    "/images": "列出待发送图片",
    "/clear-images": "清除待发送的图片",
    "/log": "最近工具调用历史 (/log [N] 默认 15 条)",
    "/mcp": "MCP 服务器管理",
    "/mcp-tools": "MCP 工具列表",
    "/gh-borrow": "GitHub 参考借力",
    "/stats": "统计信息",
    "/status": "运行状态",
    "/exit": "退出",
    "/quit": "退出",
    "/more": "展开上一条被折叠的长输出",
    # ---- Claude Code 对齐 (v2.1.289) ----
    "/fork": "复制当前对话到新后台会话 (/fork [at_message N] [note 备注])",
    "/branch": "会话分叉树查看/切换",
    "/cd": "会话内切换工作目录",
    "/btw": "旁问: 主任务不中断的 side question",
    "/copy": "复制最近响应到剪贴板",
    "/tasks": "后台任务列表 (list/logs/cancel/wait)",
    "/background": "分离为后台 agent (/bg 别名)",
    "/theme": "切换 UI 主题 (dark/light)",
    "/color": "配色方案 (brand/blue/green)",
    "/loop": "进入/切换自主开发循环",
    "/drive": "长程自主驱动 (最长24h, 错误循环检测+自动纠偏): /drive start|status|stop",
    "/review": "自动代码评审 (/code-review 别名)",
    "/security-review": "安全审查",
    "/simplify": "简化冗余代码",
    "/debug": "调试诊断 (配置/日志/内核)",
    "/config": "会话内配置 (key=value / get / dump)",
    "/doctor": "修复型 setup checkup (诊断 + 可修复)",
    "/batch": "批量后台任务 (用 | 分隔多任务, 并行执行)",
    "/dataviz": "数据可视化任务 (图表生成)",
    "/design": "设计工作流 (前端设计产出)",
    "/artifacts": "生成 artifact (自包含 HTML 产物)",
    "/language": "切换界面语言 (/language [代码]; 无参列出可用语言)",
    "/internet": "供应商以外地址的出网总闸 (/Internet [on|off|status]; 出厂 OFF)",
    # v49: 权威清单里此前 6 条没有一句话描述, /help <命令> 与补全菜单
    # 只能回退通用提示。补齐后 meta 覆盖 99/99。
    "/auto-mode-setup": "自动模式初始化配置 (/auto-mode-setup)",
    "/bg": "后台任务简写 (/bg; 同 /background)",
    "/code-review": "代码评审 (/code-review [范围])",
    "/deep-research": "深度联网调研 (/deep-research <主题>)",
    "/distill": "蒸馏/压缩上下文产出 (/distill)",
    "/workflow-authoring": "工作流编排 (/workflow-authoring)",
}


def slash_command_meta() -> dict[str, str]:
    """命令描述表 (补全菜单 meta / 帮助展示)。"""
    return dict(_CMD_META)


def list_slash_commands() -> list:
    """枚举支持的斜杠命令名 (供补全词表 / ACP/IDE 能力清单)。

    内置命令 + 热插拔命令 (用户命令表), 保持补全词表与实际可执行命令一致。
    """
    names = list(SLASH_COMMAND_NAMES)
    try:
        from . import user_commands as _uc
        for item in _uc.describe_commands():
            n = f"/{item['name']}"
            if n not in names:
                names.append(n)
    except Exception as exc:  # noqa: BLE001
        log.warning("list_slash_commands(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
    return names


class _CfgStub:
    """最小配置桩: 仅供 /permissions test 把 rules 喂给 PermissionPolicy。"""

    def __init__(self, rules: Any) -> None:
        self._rules = rules

    def get(self, key: Any, default: Any = None) -> Any:
        return self._rules if key == "permissions.rules" else default


def _cmd_permissions(config: Any, arg: str = "") -> None:
    """/permissions — 展示当前生效的权限策略; /permissions test <tool> <json> 测试命中。"""
    rules = config.get("permissions.rules", [])
    # /permissions test <tool> <json参数> — 只读测试某次调用会命中哪条规则
    if arg.strip().lower().startswith("test"):
        parts = arg.strip().split(maxsplit=2)
        if len(parts) < 2:
            ui.info("  用法: /permissions test run_shell {\"command\":\"rm -rf /\"}")
            return
        tool = parts[1]
        try:
            call_args = json.loads(parts[2]) if len(parts) > 2 else {}
        except Exception as exc:  # noqa: BLE001
            ui.error(f"  参数 JSON 解析失败: {exc}")
            return
        from ..tools.permissions import PermissionPolicy
        policy = PermissionPolicy(_CfgStub(rules))
        result = policy.inspect(tool, call_args)
        ui.info(f"  测试调用: {tool}({parts[2] if len(parts) > 2 else '{}'})")
        if not result["hits"]:
            ui.info("  无规则命中 → 走默认决策")
            return
        ui.info(f"  命中 {len(result['hits'])} 条, 最终动作: {result['action']}")
        for hit in result["hits"]:
            r = hit["rule"]
            detail = (f"{r.get('tool')}({r.get('param')}={r.get('value', '*')})"
                      if r.get("param") else str(r.get("tool")))
            ui.info(f"    #{hit['index']}  {r.get('action')}  {detail}")
        return
    deny = config.get("permissions.shell.deny_patterns", [])
    net = config.get("permissions.network.allow_domains", [])
    red = config.get("mode.yolo_require_confirm", [])
    ui.info(f"  权限规则 (permissions.rules): {len(rules)} 条")
    for r in rules:
        if isinstance(r, dict):
            if r.get("param"):
                detail = f"{r.get('tool')}({r.get('param')}={r.get('value', '*')})"
            else:
                p = f" {r.get('pattern')}" if r.get("pattern") else ""
                detail = f"{r.get('tool')}{p}"
            ui.info(f"    {r.get('action')}  {detail}")
    ui.info("  Shell 拒绝规则: " + (", ".join(deny) if deny else "(无)"))
    ui.info("  网络域名白名单: " + (", ".join(net) if net else "(不限制)"))
    ui.info("  YOLO 仍需确认的工具: " + (", ".join(sorted(red)) if red else "(无)"))
    ui.info("  生效说明: 内置加固 > deny > ask > allow > 默认决策 (危险工具默认需确认)。")
    ui.info("  精确粒度示例: tuan config set permissions.rules "
            "'[{\"tool\":\"run_shell\",\"param\":\"command\",\"value\":\"rm -rf*\",\"action\":\"deny\"}]'")


def _cmd_status(agent: Any, config: Any) -> None:
    """/status — 会话状态摘要。"""
    ui.info(f"  模型: {config.get('model.provider')}/{config.get('model.model')}")
    mode = str(config.mode)
    if agent.yolo:
        mode += " (YOLO)"
    if agent.plan_mode:
        mode += " · PLAN 只读"
    ui.info(f"  模式: {mode}")
    ui.info(f"  推理投入: {config.get('agent.effort', 'high')}")
    # 人设 (Personality): 大上下文模型专属行为风格
    try:
        from ..core.personality import resolve_personality, get_personality_info
        memory_store = agent.kernel.get("memory_store")
        persona = resolve_personality(config, memory_store)
        info = get_personality_info(persona)
        ui.info(f"  人设: {info['name']} ({info['key']}) — {info['tagline']}")
    except Exception as exc:
        log.warning("_cmd_status(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
        # 人设模块不可用不影响状态显示
    ui.info(f"  会话消息: {len(agent.messages)} 条")
    st = agent.context_stats()
    ui.info(f"  上下文: {st.get('estimated_tokens', '?')} / {st.get('budget_tokens', '?')} tokens")
    usage = agent.total_usage
    ui.usage(usage)
    rs = agent.resilience_status()
    ui.info("  韧性:")
    br = rs["circuit_breaker"]
    if br.get("enabled"):
        state = br.get("state", "closed")
        if state == "closed":
            ui.success(f"    熔断: 已启用 · 正常 (closed, 阈值 {br.get('failure_threshold')} / 冷却 {br.get('cooldown')}s)")
        elif state == "half_open":
            ui.info(f"    熔断: 已启用 · 探测中 (half_open, 阈值 {br.get('failure_threshold')} / 冷却 {br.get('cooldown')}s)")
        else:
            ui.error(f"    熔断: 已启用 · 已熔断 (open, 冷却 {br.get('cooldown')}s, 连续失败 {br.get('failures', 0)})")
    else:
        ui.info("    熔断: 未启用 (agent.circuit_breaker.enabled=false)")
    rl = rs["rate_limiter"]
    if rl["active"]:
        conc = f" / 并发<={rl['max_concurrent']}" if rl["max_concurrent"] else ""
        ui.info(f"    限流: 已启用 (<={rl['max_rpm']} req/min{conc})")
    else:
        ui.info("    限流: 未启用 (model.rate_limit.enabled=false)")
    rt = rs["retry"]
    ui.info(f"    重试: <={rt['max_retries']} 次 · 退避 {rt['backoff']}s · 重试图谱 {rt['retry_on']}")


def _cmd_stats(agent: Any, config: Any) -> None:
    """/stats — Agent 可观测性面板。"""
    tc = getattr(agent, "_telemetry", None)
    if tc is None:
        ui.info("可观测性(telemetry)未启用。设置 observability.telemetry.enabled: true 后, "
                "本面板展示 Agent 循环的 trace/span 与延迟/错误率等指标。")
        return
    s = tc.get_stats()
    ui.info("=== Agent 可观测性 (telemetry) ===")
    ui.info(f"  trace/spans: {s['total_traces']}/{s['total_spans']}  ·  活跃 span: {s['active_spans']}")
    ui.info(f"  错误: {s['total_errors']}  ·  错误率: {s['error_rate']}%")
    ui.info(f"  模型调用: 平均 {s['avg_model_latency_ms']} ms  ·  累计 tokens: {s['total_tokens']:,}")
    ui.info(f"  工具调用: {s['total_tool_calls']} 次  ·  平均 {s['avg_tool_latency_ms']} ms")
    if s["recent_model_calls"]:
        last = s["recent_model_calls"][-1]
        ui.info(f"  最近模型调用: {last['latency_ms']:.0f} ms · {last['tokens']} tokens · "
                f"{'成功' if last['success'] else '失败'}")


def _cmd_budget(agent: Any, config: Any, arg: str) -> None:
    """/budget [USD] — 查看或设置成本预算上限。"""
    if arg:
        try:
            amount = float(arg.strip())
        except ValueError:
            ui.error("用法: /budget <USD 金额>  (无参 = 查看当前预算)")
            return
        config.set_user("router.budget_limit", amount)
        ui.success(f"成本预算上限已设: ${amount:.2f}" + ("" if amount > 0 else " (0 = 不限制)"))
        return
    cur = float(config.get("router.budget_limit", 0.0) or 0.0)
    ui.info(f"  成本预算上限: ${cur:.2f}" + (" (到达自动停止)" if cur > 0 else " (不限制)"))
    try:
        spent = agent._estimate_total_cost()
        ui.info(f"  本会话估算已花费: ${spent:.4f}")
    except Exception as exc:  # noqa: BLE001
        log.warning("_cmd_budget(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)


def _cmd_checkpoint(agent: Any, arg: str) -> None:
    """/checkpoint [save|list|restore [id]] — 会话检查点。"""
    from ..tools.checkpoint import checkpoint_save, checkpoint_list, checkpoint_restore
    sp = arg.split()
    action = sp[0].lower() if sp else "list"
    if action in ("save", "s"):
        ui.success(checkpoint_save(agent.ctx, " ".join(sp[1:])))
    elif action in ("restore", "r"):
        cid = sp[1] if len(sp) > 1 else ""
        label = cid or "最近一个"
        if agent.ctx.confirm and not agent.ctx.confirm(f"恢复检查点 {label}? 将回滚其后的全部文件变更并把对话截回当时。"):
            ui.info("已取消恢复。")
            return
        ui.success(checkpoint_restore(agent.ctx, cid))
    else:
        ui.info(checkpoint_list(agent.ctx) or "没有已保存的检查点。")


def _cmd_add_dir(agent: Any, arg: str) -> None:
    """/add-dir [路径] — 把工作区外目录纳入本会话可读上下文。

    无参: 列出当前已授权目录。带路径: 显式授权该目录 (仅读; 写仍走既有守卫)。
    授权为 per-session 内存态, 不落盘。
    """
    from ..tools.filesystem import authorize_extra_dir, list_extra_dirs
    if not arg:
        dirs = list_extra_dirs(agent.ctx)
        if not dirs:
            ui.info("当前没有额外授权目录。用法: /add-dir <绝对路径>")
            return
        ui.info("已授权的额外可读目录 (本会话, 内存态, 不落盘):")
        for d in dirs:
            ui.info(f"  - {d}")
        return
    from pathlib import Path as _P
    parts = arg.strip().split()
    writable = "--writable" in parts
    path_str = " ".join(p for p in parts if p != "--writable")
    if not path_str:
        ui.info("用法: /add-dir <绝对路径> [--writable]")
        return
    resolved = _P(path_str).expanduser()
    if not resolved.is_absolute():
        resolved = _P(agent.ctx.workspace).resolve() / resolved
    try:
        resolved = resolved.resolve()
    except OSError:
        ui.info(f"[错误] 无法解析路径 {path_str}")
        return
    if not resolved.exists() or not resolved.is_dir():
        ui.info(f"[错误] 目录不存在: {resolved}")
        return
    ui.success(authorize_extra_dir(agent.ctx, path_str, writable=writable))
    hooks = getattr(getattr(agent, "ctx", None), "hooks", None)
    if hooks is not None:
        try:
            hooks.run_notify("DirectoryAdded", {
                "hook_event_name": "DirectoryAdded",
                "path": str(resolved),
                "writable": writable,
                "session_only": True,
            })
        except Exception as exc:
            log.warning("_cmd_add_dir(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)


def _cmd_cua(agent: Any, arg: str) -> None:
    """/cua [status|caps|contract|check|menu|drills|help] — CUA 升级层主 CLI 入口。

    v48 真接线: 此前 computer use 升级层只能从 ``python -m cua.cli`` 或 Web
    工作台访问, 主 ``tuan`` 命令完全够不着。这里只暴露**只读/自检**子命令,
    不在这里触发真实桌面动作 (避免 slash 命令绕过 Web 后台的让位策略)。
    """
    import json as _json
    parts = (arg or "").strip().split()
    what = parts[0] if parts else "status"
    try:
        from ..tools import cua as _cua_pkg  # noqa: F401
        from ..tools.cua import api_contract as _ac
        from ..tools.cua.backends import build_agent as _ba
        from ..tui import main_menu as _mm
    except Exception as exc:  # noqa: BLE001
        ui.error(f"[cua] 升级层不可用: {exc}")
        return
    try:
        if what == "status":
            a, caps = _ba()
            out = {"contract": _ac.CONTRACT_VERSION,
                   "mode": a.executor.mode,
                   "capabilities": len(caps),
                   "model_side_false": [k for k in
                       ("model_native_video", "model_native_audio",
                        "internal_activation_access") if caps.get(k) is False]}
        elif what == "caps":
            _, caps = _ba()
            out = caps
        elif what == "contract":
            out = {"snapshot": _ac.snapshot(),
                   "verify": _ac.verify(),
                   "history": _ac.verify_history()}
        elif what == "check":
            out = {"contract": _ac.verify()["ok"],
                   "history": _ac.verify_history()["ok"],
                   "menu": _mm.cross_check()}
            if not all(v if isinstance(v, bool) else v.get("ok")
                       for v in out.values()):
                ui.error("[cua] 自检有失败项 (见 JSON)")
        elif what == "menu":
            ui.info(_mm.render())
            return
        elif what == "drills":
            out = {"ci": "bash scripts/cua_ci.sh",
                   "pointer": "python scripts/cua_web_pointer_drill.py",
                   "cli": "python -m cua.cli --status / --contract / --readme-check"}
        else:
            ui.info("用法: /cua [status|caps|contract|check|menu|drills]")
            return
        ui.info(_json.dumps(out, ensure_ascii=False, indent=2))
    except Exception as exc:  # noqa: BLE001
        ui.error(f"[cua] {what} 失败: {exc}")

def _cmd_web(agent: Any, arg: str) -> None:
    """/web 启动本地 Web 工作台; /web <URL> 或 /web search <关键词> 快捷联网。"""
    if not arg:
        _launch_web_workbench(agent)
        return
    from ..tools.web import web_search, web_fetch
    parts = arg.strip().split(None, 1)
    if parts and parts[0].lower() == "search" and len(parts) > 1:
        ui.answer_md(web_search(agent.ctx, parts[1]))
    else:
        ui.answer_md(web_fetch(agent.ctx, arg.strip()))


def _cmd_webphone(agent: Any, arg: str) -> None:
    """/webphone 启动竖屏手机 Web 工作台 (与 /web 互不复用)。"""
    if arg.strip():
        ui.info("/webphone 不带参数; 联网请用 /web <URL> 或 /web search <关键词>")
        return
    _launch_web_workbench(agent, phone=True)


def _launch_web_workbench(agent: Any, phone: bool = False) -> None:
    """在后台线程启动本地 Web 工作台 (不阻塞 TUI), 打印访问地址。

    phone=True 时起竖屏手机页 (frontend=phone, 默认端口 8091),
    与 /web 的横屏页 (frontend=desktop, 8090) 各自独立。

    端口避让与 ``tuan web`` 共用 ``web.launcher.pick_port``, 不再各写一份。
    想在终端空窗口一步呼出工作台, 用 ``tuan web`` (会自动开浏览器)。
    """
    import threading

    from ..app import build_kernel
    from ..web import WebServer
    from ..web.launcher import pick_port

    try:
        kernel = getattr(agent, "kernel", None)
        own_kernel = False
        if kernel is None:
            kernel = build_kernel()
            own_kernel = True
        workspace = getattr(getattr(agent, "ctx", None), "workspace", "") or "."
        config = getattr(agent, "config", None)
        provider = config.get("model.provider", "unknown") if config is not None else "unknown"
        model = config.get("model.model", "unknown") if config is not None else "unknown"
        try:
            port = pick_port("127.0.0.1", 8091 if phone else 8090)
        except OSError:
            port = 0  # 8090~8109 全占用 -> 交给内核分配, 不让 TUI 报错
        server = WebServer(kernel, workspace, port=port,
                           model_label=f"{provider}/{model}",
                           engine_label="tuan_cli (TUI 内嵌)",
                           frontend="phone" if phone else "desktop")
        server.set_agent_factory(lambda: agent)
        # 注意: 不要在 f-string 里嵌套同型引号 (PEP 701 仅 3.12+ 支持);
        # 运行期最低支持 3.10, CI 3.11 语法门禁会因那写法直接 SyntaxError。
        layout_label = "竖屏手机" if phone else "横屏/桌面"
        ui.success(f"{layout_label} Web 工作台启动中: "
                  f"http://127.0.0.1:{port}")
        ui.info(f"工作区: {workspace}  ·  会话将复用当前 Agent")

        def _banner(url: str, ws: str, mdl: str) -> None:
            # TUI 内桥接后进入界面; 独立 CLI (tuan web) 不受影响
            ui.success(f"Web 工作台已启动: {url}")
            ui.info(f"工作区: {ws}  ·  模型: {mdl}")
            ui.info("在浏览器打开上面的地址; 下次可直接敲 "
                  + ("tuan webphone" if phone else "tuan web") + " 一步呼出")

        threading.Thread(
            target=lambda: server.serve_forever(banner=_banner), daemon=True
        ).start()
    except Exception as exc:  # noqa: BLE001
        ui.error(f"Web 工作台启动失败: {exc}")


def _cmd_watch(agent: Any, arg: str) -> None:
    """/watch <路径|URL> [问题] [--detail transcript|swift|balanced|deep]
    [--start 秒] [--end 秒] [--no-dedup] — 观看视频 (tuan-watch 能力)。"""
    if not arg.strip():
        ui.info("用法: /watch <视频路径或URL> [问题] [--detail transcript|swift|balanced|deep]"
                " [--start 秒] [--end 秒] [--no-dedup]")
        ui.info("  示例: /watch demo.mp4 重点讲了什么   ·   /watch https://youtu.be/xxx --detail transcript")
        return
    from ..videowatch import summarize, watch_video

    # 轻量参数解析: 位置参数 = 源 + 可选问题; --flag 走选项
    tokens = arg.strip().split()
    flags: dict = {}
    positional: list = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t == "--detail" and i + 1 < len(tokens):
            flags["detail"] = tokens[i + 1]
            i += 2
        elif t == "--start" and i + 1 < len(tokens):
            flags["start"] = float(tokens[i + 1])
            i += 2
        elif t == "--end" and i + 1 < len(tokens):
            flags["end"] = float(tokens[i + 1])
            i += 2
        elif t == "--no-dedup":
            flags["no_dedup"] = True
            i += 1
        else:
            positional.append(t)
            i += 1
    if not positional:
        ui.error("缺少视频源 (路径或 URL)")
        return
    source = positional[0]
    question = " ".join(positional[1:]) if len(positional) > 1 else ""
    ws = getattr(getattr(agent, "ctx", None), "workspace", "") or "."
    ui.info(f"[tuan-watch] 正在观看: {source}")
    try:
        result = watch_video(source, workspace=ws, question=question or None, **flags)
        ui.answer_md(summarize(result))
    except ValueError as exc:
        ui.error(f"观看失败: {exc}")
    except Exception as exc:  # noqa: BLE001 - 工具层契约: 不炸 Agent 循环
        ui.error(f"观看异常: {type(exc).__name__}: {exc}")


def _cmd_reach(agent: Any, arg: str) -> None:
    """/reach <URL> | /reach doctor | /reach channels — 多平台联网读取 (tuan-reach 能力层)。"""
    from ..reach import doctor as _doctor
    from ..reach import fetch as _fetch
    from ..reach import list_channels as _channels
    from ..reach import render as _render

    sub = arg.strip()
    if not sub:
        ui.info("用法: /reach <URL>  读取目标 (自动路由 GitHub/YouTube/B站/RSS/网页)")
        ui.info("     /reach doctor    全频道健康自检")
        ui.info("     /reach channels  列出频道与后端回退链")
        return
    if sub.lower() == "doctor":
        ui.info(_render(_doctor()))
        return
    if sub.lower() == "channels":
        for c in _channels():
            ui.info(f"  {c['name']:10} {c['description']}  [{' -> '.join(c['backends'])}]")
        return
    ui.info(f"[tuan-reach] 读取: {sub}")
    res = _fetch(sub)
    if res.ok:
        ui.answer_md(res.summary())
    else:
        ui.error(res.summary())


def _cmd_approvals(agent: Any, arg: str) -> None:
    """/approvals [read-only|auto|full-access] — Codex 同款审批三档切换。

    会话级生效, 映射到内部闸门:
      read-only    → Plan 只读 (修改类工具拦截)
      auto         → 标准: 写操作按风险分级确认 (默认)
      full-access  → YOLO: 危险操作自动批准 (红线工具仍强制确认)
    """
    plan = bool(getattr(agent, "plan_mode", False))
    yolo = bool(getattr(agent, "yolo", False))
    current = "read-only" if plan else ("full-access" if yolo else "auto")

    arg_l = arg.strip().lower()
    aliases = {"readonly": "read-only", "ro": "read-only",
               "标准": "auto", "自动": "auto",
               "完全": "full-access", "全部": "full-access", "fa": "full-access",
               "只读": "read-only"}
    target = aliases.get(arg_l, arg_l)

    if not target:
        ui.info(f"  当前审批档: {current}")
        ui.info("  可选: /approvals read-only   只读分析 (修改类工具拦截)")
        ui.info("        /approvals auto        标准确认 (默认; 按风险分级确认)")
        ui.info("        /approvals full-access 全自动批准 (YOLO; 红线工具仍强制确认)")
        return

    def _sync(p: bool, y: bool) -> None:
        # agent 与 ctx 双写: 工具执行器读 ctx.yolo / ctx.plan_mode,
        # TUI/审计读 agent.yolo / agent.plan_mode, 两侧必须一致。
        agent.plan_mode = p
        agent.yolo = y
        agent.ctx.plan_mode = p
        agent.ctx.yolo = y

    if target == "read-only":
        _sync(True, False)
        ui.success("审批档 → read-only: 只读分析, 修改类工具将被拦截。")
    elif target == "auto":
        _sync(False, False)
        ui.success("审批档 → auto: 写操作按风险分级确认 (标准档)。")
    elif target in ("full-access", "fullaccess"):
        _sync(False, True)
        ui.success("审批档 → full-access: 危险操作自动批准 (YOLO; 红线工具仍强制确认)。")
    else:
        ui.error(f"未知审批档: {arg.strip()!r} (可选 read-only / auto / full-access)")


def _cmd_code(agent: Any, arg: str, config: Any, workspace: str) -> None:
    """/code <任务> — 代码感知问答: ContextForge 检索工作区后带上下文执行。"""
    from ..codedev import CodeDevEngine

    if not arg:
        ui.info("用法: /code <任务> — 例如  /code 给检索模块加缓存")
        return
    ui.info("[代码检索] 正在扫描工作区符号…")
    try:
        engine = CodeDevEngine(workspace=workspace or ".")
        res = engine.forge_context(arg, top_k=8)
    except Exception as exc:  # noqa: BLE001
        ui.error(f"代码检索失败: {exc}")
        return
    if not res.hits:
        ui.info("(未命中相关符号, 直接执行)")
        from . import commands as _cmds
        _cmds._run_turn(agent, arg, config)
        return
    ui.info(f"命中 {len(res.hits)} 个符号 ({res.files_scanned} 文件 / {res.symbols_indexed} 符号, "
            f"{res.elapsed_ms:.0f}ms):")
    for i, h in enumerate(res.hits, 1):
        ui.info(f"  [{i}] {h.symbol.kind} {h.symbol.name}  @ {h.symbol.file}:{h.symbol.start}  "
                f"(score {h.score:.1f})")
    prompt = (res.pack()
              + "\n\n用户任务: " + arg
              + "\n请优先依据以上代码上下文完成任务; 涉及修改时先读文件再改。")
    from . import commands as _cmds
    _cmds._run_turn(agent, prompt, config)


def _cmd_commands(agent: Any, arg: str, config: Any, workspace: str) -> None:
    """/commands — 热插拔命令管理: list / reload / enable <名> / disable <名>。"""
    from . import user_commands as uc

    parts = arg.strip().split(None, 1)
    sub = parts[0].lower() if parts else "list"
    rest = parts[1] if len(parts) > 1 else ""

    if sub == "list":
        items = uc.describe_commands()
        if not items:
            ui.info("(当前无自定义命令; 在 <TUAN_HOME>/commands 或 <工作区>/.tuan/commands 放 .md/.py 即可热插拔)")
            return
        ui.info(f"自定义命令 {len(items)} 条 (运行期可热插拔):")
        for it in items:
            flag = "开" if it["enabled"] else "停"
            kind = "py" if it["kind"] == "py" else "md"
            hint = f" [{it['argument_hint']}]" if it["argument_hint"] else ""
            ui.info(f"  /{it['name']:<16} [{flag}/{kind}]{hint}  {it['description']}")
        return

    if sub == "reload":
        n = uc.reload_user_commands(config, workspace)
        ui.success(f"命令表已重载, 当前 {n} 条 (新增/修改立即生效)")
        return

    if sub in ("enable", "disable") and rest:
        name = rest.strip()
        prev = uc.describe_commands()
        if not any(c["name"] == name for c in prev):
            ui.error(f"命令 /{name} 不存在 (先 /commands list)")
            return
        state = uc.set_command_enabled(name, sub == "enable")
        if state is None:
            ui.error(f"命令 /{name} 不存在 (先 /commands list)")
            return
        ui.success(f"/{name} 已{'启用' if state else '停用'} (不重启 TUI, 立即生效)")
        return

    ui.info("用法: /commands list | reload | enable <名> | disable <名>")


def _cmd_agents(agent: Any, arg: str) -> None:
    """/agents [view|kill <id>] — 会话/Agent 管理面板（复用 tuan agents CLI）。"""
    from types import SimpleNamespace
    from .cmd_agents_view import cmd_agents_view, cmd_agents_kill
    parts = (arg or "").split()
    cmd = parts[0] if parts else "view"
    try:
        if cmd == "kill" and len(parts) > 1:
            ns = SimpleNamespace(session_id=parts[1])
            code = cmd_agents_kill(ns)
        else:
            # view 默认: 一次一屏表格 (不支持 --watch 长驻, 由 TUI 会话自行驱动)。
            watch = cmd in ("watch", "monitor")
            ns = SimpleNamespace(watch=watch)
            code = cmd_agents_view(ns)
        if code != 0:
            ui.warning(f"/agents {cmd} 退出码 {code}")
    except Exception as exc:  # noqa: BLE001
        ui.error(f"/agents 失败: {exc}")


def _cmd_subagent(agent: Any, arg: str) -> None:
    """/subagent <目标> — 派发隔离子代理执行任务。"""
    from ..tools.subagent_tool import _run_subagent
    if not arg:
        ui.info("用法: /subagent <目标> — 派发隔离子代理执行并回收摘要")
        return
    ui.info("[子代理] 已派出, 独立上下文执行中…")
    ui.answer_md(_run_subagent(agent.ctx, arg.strip()))


def _cmd_team(agent: Any, arg: str) -> None:
    """/team [show|audit] — 本地团组只读查询。

    show:  团组概览（名称/成员/供应商）；
    audit: 最近审计事件。

    写操作（create/issue/rotate/...）请用 `tuan team <sub>` CLI，需明确参数解析和确认。
    """
    from ..config import home_dir
    from ..core.team_group import load_team_group

    ws = getattr(getattr(agent, "ctx", None), "workspace", "") or str(home_dir())
    sub = (arg or "").strip().lower() or "show"
    store = load_team_group(ws)

    if sub in ("show", "status"):
        snap = store.export_public()
        if not snap.get("created"):
            ui.info("团组未创建（用 `tuan team create <name> <owner>` 创建）。")
            return
        ui.info(f"[团组] {snap['name']} ({snap['group_id']})")
        ui.info(f"  团主: {snap['owner']}")
        ui.info(f"  成员 ({snap['member_count']}): "
                + (", ".join(m.get('id', '?') for m in store.list_members())
                   or "(无)"))
        provs = store.list_providers()
        if provs:
            ui.info(f"  供应商 ({len(provs)}): "
                    + ", ".join(p.get('name', '?') for p in provs))
        grants = store.list_grants()
        if grants:
            ui.info(f"  有效授权: {len(grants)} 条")
        else:
            ui.info("  有效授权: 0 条（用 `tuan team issue <member> <provider> [days]` 签发）")
        return

    if sub == "audit":
        audit_path = Path(ws) / ".tuan" / "team_audit.jsonl"
        evts = []
        if audit_path.exists():
            try:
                lines = audit_path.read_text(encoding="utf-8").splitlines()
                evts = [json.loads(l) for l in lines[-30:] if l.strip()]
            except Exception as exc:  # noqa: BLE001
                log.warning("_cmd_team(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
        if not evts:
            ui.info("  审计链为空。")
            return
        ui.info(f"[团组审计] 最近 {len(evts)} 条事件:")
        for e in evts:
            ts = e.get("ts", "?")
            kind = e.get("kind", e.get("event", "?"))
            actor = e.get("actor", "")
            ui.info(f"  {ts}  {kind:30s} {actor}")
        return

    ui.info("用法: /team [show|audit] — 只读查询；写操作请用 `tuan team <sub>` CLI")


def _cmd_teamlead(agent: Any, arg: str) -> None:
    """/teamlead [run <目标> | plan | status] — 外部专家团编排。

    调度本机已安装的外部 CLI Agent (Claude Code / Codex / Gemini / Aider /
    Qwen Code / Doubao / Hermes / DeepSeek / Kimi Code) 组成开发团
    (架构师/实现者/审查者/测试者)，并行派发一个开发目标。

    无参数或 status: 探测本机外部 agent；
    plan:            显示 角色->agent 分配；
    run <目标>:      组团并并行执行 (结果进团组审计链，若团组已创建)。
    """
    import asyncio

    from ..config import home_dir

    parts = (arg or "").strip().split(None, 1)
    sub = parts[0].lower() if parts else "status"
    rest = parts[1] if len(parts) > 1 else ""

    from ..core.team_lead import make_audited_team_lead

    ws = getattr(getattr(agent, "ctx", None), "workspace", "") or str(home_dir())
    store = None
    try:
        from ..core.team_group import load_team_group
        s = load_team_group(ws)
        if s.group is not None:
            store = s
    except Exception:  # noqa: BLE001 - 无团组则纯 TeamLead，不写审计
        store = None

    lead = make_audited_team_lead(store, cwd=ws)

    def _run(coro: Any) -> Any:
        return asyncio.new_event_loop().run_until_complete(coro)

    if sub in ("status", "discover"):
        infos = _run(lead.discover())
        from ..agents.discovery import summarize
        summary = summarize(infos)
        ui.info(f"[专家团] 本机外部 Agent ({summary['line']}, {summary['verified']} 校验通过)")
        for i in infos:
            mark = "●" if i.healthy else "○"
            ver = f" v{i.version}" if i.version else ""
            reason = f" ({i.reason})" if (i.reason and not i.healthy) else ""
            ui.info(f"  {mark} {i.name} [{i.id}]{ver}{reason}")
        if summary["online"] == 0:
            ui.info("  未检测到外部 agent。请安装 claude / codex / gemini /"
                    " aider / qwen-code / doubao / hermes / dsh / kimi-code 之一。")
        return

    if sub == "plan":
        _run(lead.discover())
        plan = lead.plan()
        ui.info("[专家团] 分配计划")
        for r in lead.lead.roles:
            agent_id = plan.get(r.key)
            shown = agent_id if agent_id else "缺位"
            ui.info(f"  {r.title} ({r.key}) -> {shown}  偏好: {', '.join(r.preferred) or '-'}")
        return

    if sub in ("run", "goal"):
        if not rest:
            ui.info("用法: /teamlead run <开发目标> — 例如 /teamlead run 给检索模块加缓存")
            return
        _run(lead.discover())
        online = len(lead.healthy_agents())
        if online == 0:
            ui.error("本机无可用外部 agent，无法组团。用 /teamlead status 查看探测结果。")
            return
        ui.info(f"[专家团] 已派出 {online} 家外部 agent 并行执行中… (可能耗时数分钟)")
        report = _run(lead.run(rest, actor="repl"))
        ui.info(f"[专家团] 报告: 在线 {online} | 角色 {report.total} | "
                f"成功 {report.ok} | 失败 {report.failed} | 缺位 {report.missing} | "
                f"耗时 {report.duration_ms}ms")
        for r in report.roles:
            icon = {"ok": "✓", "failed": "✗", "missing": "○"}.get(r.status, "○")
            ui.info(f"  [{icon}] {r.title} ({r.role}) via {r.agent_id} — {r.status}")
            if r.error:
                ui.info(f"    错误: {r.error}")
            if r.text:
                lines = r.text.splitlines()
                ui.answer_md("\n".join(lines[:80]) +
                             (f"\n… (共 {len(lines)} 行)" if len(lines) > 80 else ""))
        return

    ui.info("用法: /teamlead [status|plan|run <目标>] — 外部专家团编排")


def _cmd_workflow(agent: Any, arg: str) -> None:
    """/workflow — 动态并行工作流管理 (list/status <wf> /result <wf> /cancel <wf> /retry <wf>)。"""
    from ..core.dynamic_workflow import get_engine, close_engines
    from ..config import home_dir

    eng = get_engine(home_dir())
    # getattr 默认 None 会推出 Any | None, 与 configure 的具体参数类型不兼容;
    # 先落到 Any 变量再传参, 语义不变。
    kernel_arg: Any = getattr(agent, "kernel", None)
    config_arg: Any = agent.config if hasattr(agent, "config") else None
    eng.configure(
        kernel=kernel_arg,
        config=config_arg,
        workspace=getattr(getattr(agent, "ctx", None), "workspace", "") or "",
        main_agent=agent,
    )
    parts = arg.strip().split(None, 1)
    sub = parts[0].lower() if parts else "list"
    rest = parts[1] if len(parts) > 1 else ""

    # 编排模式: authoring (文档/PRD 编写) 与 deep-research (深度研究)。
    # 对齐 Claude Code /workflow-authoring 与 /deep-research 的编排语义。
    if sub in ("authoring", "write", "doc"):
        if not rest:
            ui.info("用法: /workflow authoring <主题>  — 编排文档/PRD 编写工作流")
            return
        _workflow_authoring(agent, eng, rest)
        return
    if sub in ("deep-research", "research", "dr"):
        if not rest:
            ui.info("用法: /workflow deep-research <主题>  — 编排深度研究工作流")
            return
        _workflow_deep_research(agent, eng, rest)
        return

    if sub == "list":
        items = eng.list()
        if not items:
            ui.info("(暂无工作流)")
            return
        ui.info(f"工作流共 {len(items)} 个 (最新在前):")
        for it in items[:20]:
            ui.info(f"  {it['workflow_id']:<16} {it['status']:<9} 步骤={it['n_steps']}  {it['name']}")
        return

    if sub in ("status", "result", "cancel", "retry", "retry_failed"):
        wf_id = rest.strip()
        if not wf_id:
            ui.info(f"用法: /workflow {sub} <wf_id>")
            return
        try:
            if sub == "status":
                st = eng.status(wf_id)
                lines = [f"工作流 {st['name']} [{st['workflow_id']}] · 状态={st['status']}"
                         f" · {st['n_steps']} 步 · 并行={st['parallel']}"]
                for s in st["steps"]:
                    lines.append(f"  步骤 {s['step'] + 1}: {s['status']}"
                                 f" ({s['done_tasks']}/{s['n_tasks']})")
                ui.info("\n".join(lines))
            elif sub == "result":
                r = eng.result(wf_id)
                preview = r["summary"][:2000]
                ui.info(f"工作流 {r['name']} [{wf_id}] · 状态={r['status']} · "
                        f"成功 {r['ok_tasks']}/{r['total_done']}")
                ui.answer_md(preview or "(无输出)")
            elif sub == "cancel":
                ok = eng.cancel(wf_id)
                ui.info(f"已请求取消 {wf_id}" if ok else f"工作流 {wf_id} 已结束/正在取消")
            else:
                ok = eng.retry_failed(wf_id)
                ui.info(f"已重置失败任务并重新编排 {wf_id}" if ok
                        else f"{wf_id} 无失败任务可重试")
        except KeyError:
            ui.info(f"找不到工作流 {wf_id}")
        return

    ui.info("用法: /workflow [list|status <wf>|result <wf>|cancel <wf>|retry <wf>"
            "|authoring <主题>|deep-research <主题>]")


def _workflow_authoring(agent: Any, eng: Any, topic: str) -> None:
    """/workflow authoring <主题> —— 编排"文档/PRD 编写"工作流 (多步草稿→评审→定稿)。"""
    steps = [
        [{"title": "大纲", "role": "general-purpose",
          "prompt": f"为「{topic}」撰写结构化大纲。列出章节、每章要点与目标读者。输出纯大纲。"}],
        [{"title": "草稿", "role": "general-purpose",
          "prompt": f"基于大纲, 为「{topic}」撰写完整初稿。内容详实、结构清晰, 用 Markdown。"}],
        [{"title": "评审", "role": "general-purpose",
          "prompt": f"评审「{topic}」初稿: 找逻辑漏洞、信息缺口、表述问题, 给出改进建议清单。"}],
        [{"title": "定稿", "role": "general-purpose",
          "prompt": f"依据评审建议修订「{topic}」, 产出最终版本。保留 Markdown 结构。"}],
    ]
    wf_id = eng.create(f"authoring:{topic[:30]}", steps, parallel=False,
                       note="workflow-authoring: 草稿→评审→定稿")
    ui.success(f"编排写作工作流已启动: {wf_id}")
    ui.info(f"  主题: {topic[:60]}")
    ui.info("  步骤: 大纲 → 草稿 → 评审 → 定稿 (串行)")
    ui.info(f"  用 /workflow status {wf_id} 查看进度; /workflow result {wf_id} 取结果。")


def _workflow_deep_research(agent: Any, eng: Any, topic: str) -> None:
    """/workflow deep-research <主题> —— 编排"深度研究"工作流 (检索→分析→综合报告)。"""
    steps = [
        [{"title": "检索源A", "role": "general-purpose",
          "prompt": f"针对「{topic}」做第一轮资料检索: 找权威来源、关键数据、核心论点。列出来源链接与摘要。"},
         {"title": "检索源B", "role": "general-purpose",
          "prompt": f"针对「{topic}」做第二轮补充检索: 覆盖竞品、对比、反方观点、最新进展。"}],
        [{"title": "分析", "role": "general-purpose",
          "prompt": f"整合「{topic}」的检索材料: 交叉验证、去重、提炼关键发现与数据。输出结构化分析。"}],
        [{"title": "综合报告", "role": "general-purpose",
          "prompt": f"基于分析, 为「{topic}」产出完整研究报告: 摘要、背景、核心发现、数据图表、结论与建议。"}],
    ]
    wf_id = eng.create(f"deep-research:{topic[:30]}", steps, parallel=True,
                       note="deep-research: 双源检索→分析→综合报告")
    ui.success(f"深度研究工作流已启动: {wf_id}")
    ui.info(f"  主题: {topic[:60]}")
    ui.info("  步骤: [检索A∥检索B] → 分析 → 综合报告 (检索并行)")
    ui.info(f"  用 /workflow status {wf_id} 查看进度; /workflow result {wf_id} 取结果。")


def _cmd_verify(workspace: str, arg: str, agent: Any, config: Any) -> None:
    """/verify — 编码验证闭环。"""
    from ..core.verify_loop import (
        VerifyConfig, VerifyReport, verify_once, verify_with_heal,
    )
    cfg = VerifyConfig.from_dict({"verify": config.get("verify", {})})
    mode = "heal"
    argl = arg.strip().lower()
    # 支持 --fix/-f 标志 (自修复增强) 与 check/heal 子命令。
    if argl in ("check", "once", "run"):
        mode = "check"
    elif argl in ("heal", "fix", "--fix", "-f"):
        mode = "heal"
    ui.info(f"  模式: {mode} | 项目类型: {_detect_project_type(workspace)}")
    ui.info("")
    if mode == "check":
        rnd = verify_once(
            workspace, cfg,
            kernel=getattr(agent, "kernel", None),
            confirm=getattr(getattr(agent, "ctx", None), "confirm", None),
        )
        rnd.round_num = 1
        ui.info(rnd.summary())
    else:
        def _heal_fn(error_text: str) -> str:
            ui.info("  [自修复] 正在分析错误并修复…")
            prompt = (
                f"编码验证失败, 请分析以下错误并修复代码。只修复报错的文件, 不要改其他东西。\n\n"
                f"{error_text}\n\n修复后不要跑测试, 我会自动再验证。"
            )
            result = agent.run(prompt, stream=False)
            return result or ""
        report = verify_with_heal(
            workspace, cfg, heal_fn=_heal_fn,
            kernel=getattr(agent, "kernel", None),
            confirm=getattr(getattr(agent, "ctx", None), "confirm", None),
        )
        ui.info(report.summary())


def _cmd_personality(agent: Any, config: Any, arg: str) -> None:
    """/personality — 人设管理 (list/show/set/auto)。"""
    from ..core.personality import (
        PERSONALITY_NAMES, list_personalities, get_personality_info,
        render_personality_block, resolve_personality, _validate_or_default,
    )
    sub = arg.strip().lower()
    memory_store = agent.kernel.get("memory_store")

    if sub in ("", "list"):
        current = resolve_personality(config, memory_store)
        ui.info("── 人设列表 ──")
        ui.info(f"  当前: {current}")
        for p in list_personalities():
            marker = " ★" if p["name"] == current else ""
            ui.info(f"  {p['name']:<6} ({p['key']:<14}) {p['tagline']}{marker}")
        ui.info("")
        ui.info("  用法: /personality set <人设名> | /personality show | /personality auto")
        return

    if sub == "show":
        current = resolve_personality(config, memory_store)
        info = get_personality_info(current)
        ui.info(f"── 当前人设: {info['name']} ({info['key']}) ──")
        ui.info(f"  定位: {info['tagline']}")
        ui.info(f"  语气: {', '.join(info['tone'])}")
        ui.info(f"  行为: {'; '.join(info['behaviors'])}")
        ui.info(f"  口头禅: {'; '.join(info['catchphrases'])}")
        return

    if sub.startswith("set "):
        name = arg.strip()[4:].strip()
        if not name:
            ui.info("用法: /personality set <人设名>")
            ui.info(f"可选值: {'/'.join(PERSONALITY_NAMES)}")
            return
        validated = _validate_or_default(name)
        if validated != name:
            ui.info(f"⚠ 已映射为: {validated}")
        if memory_store is None:
            ui.info("✗ 无法获取记忆存储")
            return
        memory_store.update_user("人设", validated)
        ui.info(f"✓ 人设已设置为: {validated}")
        ui.info("  下次会话生效 (提示词将在新对话中重建)")
        return

    if sub == "auto":
        if memory_store is None:
            ui.info("✗ 无法获取记忆存储")
            return
        memory_store.update_user("人设", "")
        current = resolve_personality(config, memory_store)
        ui.info(f"✓ 已恢复自动分配, 当前人设: {current}")
        return

    ui.info("用法: /personality [list|show|set <人设名>|auto]")


def _detect_project_type(workspace: str) -> str:
    from ..core.verify_loop import detect_project_type
    project_type: str = detect_project_type(workspace)
    return project_type


def _cmd_log(agent: Any, arg: str) -> None:
    """/log [N] — 展示最近 N 条工具调用历史。"""
    from datetime import datetime
    n = 15
    if arg.strip():
        try:
            n = int(arg.strip())
        except ValueError:
            n = 15
    session = agent.session
    if session is None or not session.file.exists():
        ui.info("  暂无工具调用记录。")
        return
    tool_events = []
    try:
        with open(session.file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception as exc:  # noqa: BLE001
                    log.debug("_cmd_log(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
                    continue
                if rec.get("type") == "tool_call":
                    tool_events.append(rec)
    except Exception:  # noqa: BLE001
        ui.info("  暂无工具调用记录。")
        return
    if not tool_events:
        ui.info("  暂无工具调用记录。")
        return
    recent = tool_events[-n:]
    ui.info("")
    ui.info(f"  === 最近 {len(recent)} 条工具调用 ===")
    ui.info("")
    for ev in recent:
        ts = datetime.fromtimestamp(ev.get("ts", 0)).strftime("%H:%M:%S")
        name = ev.get("name", "?")
        args_str = ev.get("arguments", "")
        if len(args_str) > 120:
            args_str = args_str[:117] + "..."
        ui.info(f"    {ts} {name}")
        if args_str:
            ui.info(f"           {args_str}")


def _cmd_mcp_tools(agent: Any, arg: str) -> None:
    """/mcp-tools — MCP Tool Search 上下文降耗 (报告 / on / off / search)。

    支持:
      /mcp-tools            查看上下文占用报告
      /mcp-tools on|off     强制启用/禁用搜索模式 (运行时热切换)
      /mcp-tools search <q> 在当前 MCP 工具目录里检索并回显命中 schema
    """
    engine = None
    try:
        engine = agent.kernel.get("mcp_tool_search") if agent.kernel else None
    except Exception:  # noqa: BLE001
        engine = None
    if engine is None:
        ui.warn("MCP Tool Search 引擎未启用 (无 MCP 工具接入, 或 mcp.tool_search.enabled=false)")
        return
    head, _, rest = arg.strip().partition(" ")
    if arg and head in ("on", "enable"):
        engine.enabled = True
        ui.success("MCP Tool Search 已强制启用 (下一轮生效)")
        return
    if arg and head in ("off", "disable"):
        engine.enabled = False
        ui.success("MCP Tool Search 已禁用 (下一轮生效)")
        return
    if head == "search":
        q = rest or "list tools"
        hits = engine.search(q)
        if not hits:
            ui.info("未命中任何 MCP 工具。")
            return
        ui.info(f" 关键词 '{q}' 命中 {len(hits)} 个工具:")
        for s in hits:
            fn = s["function"]
            ui.info(f"  - {fn['name']}: {fn.get('description', '')[:70]}")
        return
    rep = engine.context_report()
    ui.info("MCP Tool Search 上下文占用:")
    ui.info(f"  模式: {rep['mode']} (搜索降耗 vs 全量内联)")
    ui.info(f"  已接入 MCP 工具: {rep['mcp_tools']} 个")
    ui.info(f"  MCP schema 占用: {rep['mcp_tokens']:,} tokens 约 {rep['utilization']:.1%}")
    ui.info(f"  上下文窗口: {rep['context_window']:,} · 阈值: {rep['threshold']:.0%}")
    ui.info(f"  累计检索 {rep['search_calls']} 次")
    ui.info("  切换: /mcp-tools on|off · 检索: /mcp-tools search <关键词>")


def _cmd_language(agent: Any, config: Any, arg: str) -> None:
    """/language: 查看或切换界面语言 (运行时生效, 写入 config)。

    无参列出可用语言; 传代码 (如 /language en) 立即切换并持久化。
    依赖 i18n 的运行时 set_language, 不重启即可让后续取词用新语言。
    """
    from ..i18n import (
        available_languages, get_language, normalize_language, set_language,
    )

    codes = list(available_languages())
    current = get_language()
    target = arg.strip()
    if not target:
        ui.info(f"  当前语言: {current} ({available_languages().get(current, {}).get('native', '')})")
        ui.info("  可用语言:")
        for code in codes:
            info = available_languages().get(code, {})
            marker = " ✓" if code == current else ""
            ui.info(f"    {code:<8} {info.get('native', ''):<20} ({info.get('english', '')}){marker}")
        ui.info("  用法: /language <代码> 立即切换并写入配置")
        return
    normalized = normalize_language(target)
    if not normalized:
        ui.error(f"无法识别语言: {target} (可用: {', '.join(codes)})")
        return
    applied = set_language(normalized)
    # 持久化: config 有 set_user 就写 (测试/桩可能没有)
    try:
        if config is not None and hasattr(config, "set_user"):
            config.set_user("language", applied)
    except Exception as exc:  # noqa: BLE001
        log.warning("_cmd_language(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
    info = available_languages().get(applied, {})
    ui.success(f"界面语言已切换为: {applied} ({info.get('native', '')})")


def _handle_slash(cmd: str, agent: Any, config: Any, workspace: str) -> bool:
    """处理斜杠命令。返回 True 表示已处理。"""
    parts = cmd.strip().split(None, 1)
    head = parts[0].lower() if parts else ""
    arg = parts[1] if len(parts) > 1 else ""

    if head == "/help":
        # 增强帮助: /help 分类列出; /help <命令> 详细用法; /help keyboard 快捷键
        try:
            from .cmd_help import categorized_help_text, help_for_command
            if arg.strip():
                ui.info(help_for_command(arg.strip()))
            else:
                ui.info(categorized_help_text())
        except Exception:  # noqa: BLE001 - 回退到静态帮助文本
            ui.info(_HELP)
    elif head == "/mouse":
        # Hermes Agent TUI 同款运行时分级跟踪 (见 tui/inputkit/hermes_mouse.py)。
        # 持久化到 config.yaml 的 ui.mouse_tracking, 会话内即时下发 DECSET/DECRST。
        from ..tui.inputkit.hermes_mouse import describe_mouse_tracking
        sub = arg.strip().lower()
        cur = ""
        try:
            cur = str(ui.current_mouse_tracking() or "")
        except Exception:  # noqa: BLE001 - REPL UI 无此钩子
            cur = ""
        if not cur:
            cur = str(config.get("ui.mouse_tracking", "all") or "all")
        if sub in ("", "status"):
            ui.info(f"当前鼠标跟踪: {cur} — {describe_mouse_tracking(cur)}")
            ui.info("用法: /mouse [on|off|toggle|wheel|buttons|all] (对齐 Hermes /mouse)")
            ui.info("  wheel=1000+1006 滚轮 (无悬停); buttons=+1002 拖拽; all=+1003 悬停")
        else:
            if sub == "toggle":
                sub = "off" if cur == "all" else "all"
            elif sub == "on":
                sub = "all"
            if sub not in ("off", "wheel", "buttons", "all"):
                ui.info(f"无效档位: {sub} (可用 off|wheel|buttons|all)")
            else:
                applied = ""
                try:
                    applied = str(ui.set_mouse_tracking(sub) or "")
                except Exception:  # noqa: BLE001 - REPL / 无 TUI 时仅落配置
                    applied = ""
                persisted = False
                if hasattr(config, "set_user"):
                    try:
                        config.set_user("ui.mouse_tracking", sub)
                        persisted = bool(getattr(config, "last_write_persisted", True))
                    except Exception as exc:  # noqa: BLE001
                        log.warning("_handle_slash(/mouse): 配置持久化失败: %s", exc)
                desc = describe_mouse_tracking(sub)
                if applied:
                    ui.info(f"鼠标跟踪已切换为: {applied} — {desc}")
                elif persisted:
                    # REPL / --print 等无 TUI 会话: 没有可切换的渲染层, 只落盘。
                    # 旧提示"已切换为"会让用户以为当前会话立即生效, 属于误导。
                    ui.info(f"已写入配置: {sub} (当前非 TUI 会话, 下次启动 TUI 生效) — {desc}")
                else:
                    ui.info(f"请求档位: {sub} — {desc}; 但配置落盘失败, 重启后不会保留")
    elif head == "/icons":
        # 活动图标档位 (output/thinking/tool/search 四类独立动态图标)。
        # 终端显示的是与 svg/ 同源的 Braille 帧序列 (终端不渲染 SVG)。
        sub = arg.strip().lower()
        try:
            from ..tui.icons import describe_icons
            from ..ui import prefs as _ip
            cur = _ip.activity_icons()
            motion = _ip.motion_preset()
            if sub.startswith("motion"):
                # /icons motion [dsh|claude|codex|hermes|opencode|minimal|cycle|status]
                parts = sub.split()
                want = parts[1].strip().lower() if len(parts) > 1 else "status"
                if want in ("", "status", "list"):
                    ui.info(f"当前可见动画预设: {motion}")
                    ui.info("  " + " | ".join(_ip.MOTION_PRESETS))
                    ui.info("  来源: DSH StateDot / Claude Code SpinnerGlyph / "
                            "Codex shimmer / OpenCode work_spinner / Hermes braille")
                    ui.info("  /icons motion <预设名> 或 /icons motion cycle")
                elif want == "cycle":
                    got = _ip.cycle_motion_preset()
                    ui.info(f"可见动画预设已循环为: {got}")
                elif want not in _ip.MOTION_PRESETS:
                    ui.info(f"无效预设: {want} (可用 " + "|".join(_ip.MOTION_PRESETS) + "|cycle)")
                else:
                    got = _ip.set_motion_preset(want)
                    ui.info(f"可见动画预设已切换为: {got}")
                    if hasattr(config, "set_user"):
                        try:
                            config.set_user("ui.motion_preset", got)
                        except Exception as exc:  # noqa: BLE001 - 落盘失败仅本次会话生效
                            log.warning("_handle_slash(/icons motion): 配置持久化失败: %s", exc)
            elif sub in ("", "status", "list"):
                ui.info(f"当前活动图标: {cur} (dynamic/static/off; /icons toggle 循环)")
                ui.info(f"当前可见动画预设: {motion} (/icons motion <名称> 切换)")
                for line in describe_icons(cur, motion):
                    ui.info(f"  {line}")
                ui.info("SVG 设计源: tuan_cli/tui/icons/svg/ (四类 SMIL 动态图标)")
                ui.info("独立动态预览 (PowerShell/Linux/macOS): "
                        "python -m tuan_cli.tui.icons.live "
                        "· scripts/icons-live.ps1 · scripts/icons-live.sh")
            else:
                want = _ip.cycle_activity_icons() if sub == "toggle" else sub.strip().lower()
                if sub != "toggle" and want not in ("dynamic", "static", "off"):
                    ui.info(f"无效档位: {sub} (可用 dynamic|static|off|toggle|motion)")
                else:
                    got = _ip.set_activity_icons(want) if sub != "toggle" else want
                    ui.info(f"活动图标已切换为: {got}")
                    if hasattr(config, "set_user"):
                        try:
                            config.set_user("ui.activity_icons", got)
                        except Exception as exc:  # noqa: BLE001 - 落盘失败仅本次会话生效
                            log.warning("_handle_slash(/icons): 配置持久化失败: %s", exc)
        except Exception as exc:  # noqa: BLE001 - 图标模块异常不阻断命令
            ui.info(f"图标档位读取失败: {exc}")
    elif head == "/keybindings":
        # 用户可编辑键位与和弦序列 (Claude Code 同款): 列出当前生效键位表。
        # 编辑 ~/.tuan/keybindings.json 后由动画心跳热加载, 无需重启;
        # 支持旧格式 (动作 → 键序列) 与上下文化格式
        # {"bindings": {...}, "contexts": {动作: Chat/Transcript/...}}。
        try:
            from ..tui.keybindings import format_bindings, load_user_bindings
            user = load_user_bindings()
            ui.info(f"当前键位表 (用户覆盖 {len(user)} 项, 文件: ~/.tuan/keybindings.json)")
            for line in format_bindings(user):
                ui.info(f"  {line}")
        except Exception as exc:  # noqa: BLE001 - 键位模块异常不阻断命令
            ui.info(f"键位读取失败: {exc}")
    elif head == "/statusline":
        # 自定义状态行 (Claude Code statusline 同款): 无参显示当前命令,
        # 带参设置 (后台执行输出到底栏, 刷新间隔可配), 空串清除。持久化到 config.yaml。
        try:
            from ..ui import prefs as _sp
            _tail = arg.strip()
            if _tail == "":
                cur = _sp.statusline_command()
                if cur:
                    ui.info(f"当前状态行命令: {cur}")
                    ui.info(f"padding: {_sp.statusline_padding()}, refresh: {_sp.statusline_refresh()}s")
                    ui.info("清除: /statusline off; 调 padding: /statusline padding <N>; 调刷新: /statusline refresh <N>")
                else:
                    ui.info("未设置自定义状态行 (内置状态栏生效)")
                    ui.info("设置: /statusline <shell命令>, 清除: /statusline off")
            elif _tail.lower() == "off":
                _sp.set_statusline_command("")
                ui.info("已清除自定义状态行, 恢复内置状态栏")
            elif _tail.lower().startswith("padding "):
                _v = _tail.split(maxsplit=1)[1].strip()
                try:
                    _n = int(_v)
                    _sp.set_statusline_padding(_n)
                    ui.info(f"状态行 padding 已设为 {max(0, _n)} (左右各留列数, 对齐 CC statusLine.padding)")
                except ValueError:
                    ui.info(f"padding 需要整数, 收到: {_v!r}")
            elif _tail.lower().startswith("refresh "):
                _v = _tail.split(maxsplit=1)[1].strip()
                try:
                    _n = int(_v)
                    _sp.set_statusline_refresh(_n)
                    ui.info(f"状态行刷新间隔已设为 {max(1, _n)}s (对齐 CC statusLine.refreshInterval, 最小 1s)")
                except ValueError:
                    ui.info(f"refresh 需要整数(秒), 收到: {_v!r}")
            else:
                _sp.set_statusline_command(_tail)
                ui.info(f"状态行命令已设置: {_tail} (输出显示在底栏, 刷新 {_sp.statusline_refresh()}s)")
                ui.info("清除: /statusline off")
        except Exception as exc:  # noqa: BLE001 - 状态行异常不阻断命令
            ui.info(f"状态行设置失败: {exc}")
    elif head == "/output-style":
        # 输出风格 (Claude Code /output-style 同款): 无参显示当前+列出可用,
        # 带参切换 (default/concise/explanatory/learning 或自定义风格名/文件路径)。
        # 持久化 config.yaml 的 ui.output_style, agent 下次构建 prompt 即生效。
        try:
            from ..core.prompts import (
                available_output_styles, global_output_style_path,
                validate_output_style_name,
            )

            _STYLES = ("default", "concise", "explanatory", "learning")
            target = arg.strip()
            cur = str(config.get("ui.output_style", "default") or "default")
            if target == "":
                ui.info(f"当前输出风格: {cur}")
                builtin, glob = available_output_styles()
                ui.info("内置: " + " / ".join(builtin))
                if glob:
                    ui.info("全局(跨工作区): " + " / ".join(glob))
                else:
                    ui.info("全局(跨工作区): 无 (放 <name>.md 到 ~/.tuan/output-styles/ 即可跨工作区复用)")
                ui.info("也可用 <workspace>/<文件> 或 <workspace>/.tuan/output-style.md 自定义风格文件路径")
                ui.info("设置: /output-style <风格>; 恢复默认: /output-style default")
            elif target.lower() in _STYLES:
                config.set_user("ui.output_style", target.lower())
                ui.info(f"输出风格已设为: {target.lower()}")
                if target.lower() == "default":
                    ui.info("已恢复默认 (不注入风格提示词)")
                elif target.lower() == "explanatory":
                    ui.info("教学式说明: 回答穿插设计取舍与原理")
                elif target.lower() == "learning":
                    ui.info("协作学习: 留 TODO(human) 步骤让用户亲手补全")
                else:
                    ui.info("简洁直给: 结论优先, 不铺垫")
            elif validate_output_style_name(target):
                # 命名风格: 优先全局目录 (~/.tuan/output-styles/<name>.md),
                # 其次工作区文件路径; 两者皆无才落为「已设置但尚未落盘」。
                config.set_user("ui.output_style", target)
                global_path = global_output_style_path(target)
                if global_path is not None and global_path.is_file():
                    ui.info(f"输出风格已设为全局风格: {target} (~/.tuan/output-styles/{target}.md)")
                else:
                    ui.info(f"输出风格已设为自定义: {target} (需 ~/.tuan/output-styles/{target}.md 或 <workspace>/{target})")
            else:
                # 自定义风格文件路径 (含 / 或 .md 后缀, 不是合法命名风格)
                config.set_user("ui.output_style", target)
                ui.info(f"输出风格已设为自定义: {target} (需 <workspace>/{target} 或 .tuan/output-style.md)")
        except Exception as exc:  # noqa: BLE001 - 输出风格异常不阻断命令
            ui.info(f"输出风格设置失败: {exc}")
    elif head == "/vim":
        # vi 编辑模式 (Claude Code /vim 同款): 无参显示当前状态, on|off 切换。
        # 开启后输入框为 NORMAL/INSERT 双态: Esc 回 NORMAL (hjkl/w/b/0/$/^ 移动,
        # % 括号配对, i/a/o 回 INSERT 编辑), 持久化 config.yaml 的 ui.vim_mode。
        try:
            from ..ui import prefs as _sp
            arg_str = arg.strip().lower()
            if arg_str in ("on", "off"):
                _sp.set_vim_mode_persist(arg_str == "on")
                if arg_str == "on":
                    ui.info("已启用 vi 编辑模式 (NORMAL/INSERT 双态)")
                    ui.info("  Esc 回 NORMAL · i/a/o 进 INSERT · hjkl/w/b/0/$/^ 移动 · % 括号配对")
                else:
                    ui.info("已关闭 vi 编辑模式, 恢复默认 (emacs) 编辑")
            else:
                vim_on = bool(_sp.vim_mode())
                ui.info(f"vi 编辑模式: {'已启用' if vim_on else '未启用'}")
                ui.info("切换: /vim on · /vim off")
        except Exception as exc:  # noqa: BLE001 - vi 模式异常不阻断命令
            ui.info(f"vi 模式设置失败: {exc}")
    elif head == "/tools":
        tools = agent.registry.tools
        for tool in tools:
            ui.info(f"  {tool.name}: {tool.description[:60]}")
    elif head == "/skills":
        manager = agent.kernel.get("skill_manager")
        if manager:
            sub = arg.strip().lower()
            if sub in ("audit", ""):
                from ..skills.governance import audit
                rows = audit(manager)
                ui.info(f"技能审计: 共 {len(rows)} 个")
                for r in rows:
                    flags = []
                    if r.is_zombie:
                        flags.append("僵尸")
                    if r.incomplete:
                        flags.append("元数据不全")
                    tag = f" [{','.join(flags)}]" if flags else ""
                    ui.info(f"  {r.slug} ({r.origin}) use={r.use_count}"
                            f" 闲置{r.days_idle:.0f}天{tag}")
            elif sub == "consolidate":
                from ..skills.governance import consolidate
                props = consolidate(manager, dry_run=True)
                if not props:
                    ui.info("未发现相似技能对 (dry-run)")
                for pr in props:
                    ui.info(f"  相似度{pr.score}: 保留 {pr.keeper.slug} <- 并入 {pr.loser.slug}")
            else:
                for s in manager.list_all():
                    ui.info(f"  {s.ui_name} ({s.origin}): {(s.short_description or s.description)[:50]}")
    elif head == "/distill":
        svc = agent.kernel.get("self_improve")
        if svc is not None and hasattr(svc, "distill"):
            ui.info(f"蒸馏完成: {svc.distill()}")
        else:
            ui.info("蒸馏服务不可用 (self_improve 未启用)")
    elif head == "/memory":
        _cmd_memory(agent, config, arg)
    elif head == "/usage":
        ui.usage(agent.total_usage)
    elif head == "/cost":
        usage = agent.total_usage
        prompt = usage.get("prompt_tokens", 0)
        completion = usage.get("completion_tokens", 0)
        hit = usage.get("prompt_cache_hit_tokens", 0)
        miss = usage.get("prompt_cache_miss_tokens", 0)
        ui.info(f"  prompt: {prompt:,} tokens")
        ui.info(f"  completion: {completion:,} tokens")
        if hit or miss:
            ui.info(f"  缓存: 命中 {hit:,} / 未命中 {miss:,}")
            rate = agent.cache_hit_rate()
            if rate is not None:
                ui.info(f"  缓存命中率: {rate:.1%}")
        from ..models.router import estimate_cost
        cost = estimate_cost(config.get("model.provider", ""),
                             config.get("model.model", ""), prompt, completion)
        ui.info(f"  估算成本: ${cost:.4f}")
    elif head == "/compact":
        before = agent.context_stats()["estimated_tokens"]
        dropped = agent.compact()
        after = agent.context_stats()["estimated_tokens"]
        ui.success(f"已压缩: 折叠 {dropped} 条历史, {before:,} -> {after:,} tokens")
    elif head == "/context":
        st = agent.context_stats()
        ui.context_bar(st)
        ui.info(f"  预算: {st.get('budget_tokens', '?')} tokens")
        ui.info(f"  已用: {st.get('estimated_tokens', '?')} tokens")
    elif head in ("/clear", "/new"):
        # OpenCode: /new 是 /clear 的别名 (开新会话, 清空上下文)
        agent.messages.clear()
        ui.info("上下文已清空。")
    elif head == "/more":
        ui.show_more()
    elif head == "/model":
        if arg:
            parts2 = arg.split()
            if parts2 and parts2[0] == "switch":
                from ..models.plugin import ModelPlugin
                ModelPlugin.switch_model(agent.kernel, {
                    k: v for k, v in zip(
                        ["provider", "model", "base_url", "api_key_env"],
                        parts2[1:]
                    )
                })
                config.set_user("router.auto_switch", False)
                ui.success("模型已切换 (自动路由本会话已暂停, 尊重你的选择)。")
            elif parts2 and parts2[0] == "auto":
                on = (parts2[1] in ("on", "1", "true", "yes")) if len(parts2) > 1 else True
                config.set_user("router.auto_switch", bool(on))
                ui.success(f"自动路由: {'开启' if on else '关闭'}")
            else:
                ui.info(f"  provider: {config.get('model.provider')}")
                ui.info(f"  model: {config.get('model.model')}")
                ui.info(f"  自动路由: {'开启' if config.get('router.auto_switch', True) else '关闭'}")
        else:
            ui.info(f"  provider: {config.get('model.provider')}")
            ui.info(f"  model: {config.get('model.model')}")
            ui.info(f"  自动路由: {'开启' if config.get('router.auto_switch', True) else '关闭'}")
    elif head == "/effort":
        if arg:
            from .cmd_chat import clamp_effort
            clamped = clamp_effort(config, arg.strip())
            if clamped is None:
                ui.error(f"非法档位: {arg.strip()} (可选 low/medium/high/xhigh/max)")
            elif clamped != arg.strip().lower():
                ui.warn(f"档位 {arg.strip()} 超过上限 {clamped}, 已截断")
                config.set_user("agent.effort", clamped)
                ui.success(f"推理投入: {clamped} (受 maxEffortLevel 上限)")
            else:
                config.set_user("agent.effort", arg.strip())
                ui.success(f"推理投入: {arg.strip()}")
        else:
            ui.info(f"  当前: {config.get('agent.effort', 'high')}"
                    f" (上限: {config.get('agent.max_effort_level', 'max')})")
    elif head == "/mode":
        from ..modes.switcher import switch_mode, current_mode
        from ..modes.registry import MODE_IDS, MODE_NAMES, MODE_LEVELS, MODE_RISK, get_mode_meta
        from ..modes.policy import get_mode_policy

        cur = current_mode()
        if not arg:
            meta = get_mode_meta(cur)
            policy = get_mode_policy(cur)
            ui.info(f"  当前: {meta['name']} ({cur}) · {meta['level']} · 风险: {meta['risk']}")
            ui.info("  可用: /mode <id> 切换 | /mode list 列出全部 | /mode show 查看详情")
            for mid in MODE_IDS:
                m = get_mode_meta(mid)
                marker = " ✓" if mid == cur else ""
                ui.info(f"    {m['name']:　<4} ({mid:15}) {m['level']:2} 风险:{m['risk']}{marker}")
        elif arg.lower() == "list":
            for mid in MODE_IDS:
                m = get_mode_meta(mid)
                marker = " ✓" if mid == cur else ""
                ui.info(f"  {m['name']:　<4} ({mid:15}) {m['level']:2} 风险:{m['risk']}{marker}")
        elif arg.lower() == "show":
            meta = get_mode_meta(cur)
            policy = get_mode_policy(cur)
            ui.info(f"  模式: {meta['name']} ({cur})")
            ui.info(f"  权限: {meta['level']} · 风险: {meta['risk']}")
            ui.info(f"  描述: {meta.get('description', '')}")
            ui.info(f"  Shell:  {'允许' if policy.shell_allowed() else '禁用'}")
            ui.info(f"  MCP:    {'允许' if policy.mcp_allowed() else '禁用'}")
            ui.info(f"  网络:   {'允许' if policy.network_allowed() else '禁用'}")
            ui.info(f"  文件:   {'允许' if policy.file_write_allowed() else '禁用'}")
            ui.info(f"  记忆:   {'允许' if policy.memory_write_allowed() else '禁用'}")
            ui.info(f"  TTS:    {'允许' if policy.tts_allowed() else '禁用'}")
            ui.info(f"  工具白名单: {len(policy.tool_allowlist())} 个工具")
        else:
            ok, reason = switch_mode(arg, force=True)
            if ok:
                new_id = current_mode()
                new_meta = get_mode_meta(new_id)
                ui.success(f"已切换到: {new_meta['name']} ({new_id})")
                # 旧三档别名提示: 用户敲 standard/yolo/plan 时明确告知映射到哪一档,
                # 否则「我明明输了 standard, 怎么显示的是协作模式」会让人以为切错了。
                try:
                    from ..modes.registry import MODE_ALIASES
                    canonical = MODE_ALIASES.get(arg.strip().lower())
                except Exception:  # noqa: BLE001
                    canonical = None
                if canonical:
                    ui.info(f"  「{arg.strip()}」是旧档别名, 对应新档「{canonical}」")
                ui.info(f"  {reason}")
            else:
                ui.warning(f"切换失败: {reason}")
    elif head == "/plan":
        arg_l = arg.strip().lower()
        if arg_l in ("on", "1", "true", "yes"):
            agent.plan_mode = True
            agent.ctx.plan_mode = True
            ui.success("Plan 模式已开启: 只读分析, 修改类工具将被拦截。")
        elif arg_l in ("off", "0", "false", "no"):
            agent.plan_mode = False
            agent.ctx.plan_mode = False
            ui.success("Plan 模式已关闭: 可以正常执行修改操作。")
        else:
            agent.plan_mode = not agent.plan_mode
            agent.ctx.plan_mode = agent.plan_mode
            if agent.plan_mode:
                ui.success("Plan 模式已开启: 只读分析, 修改类工具将被拦截。")
            else:
                ui.success("Plan 模式已关闭: 可以正常执行修改操作。")
    elif head == "/provider":
        _cmd_provider(agent, config, head, arg)
    elif head == "/language":
        _cmd_language(agent, config, arg)
    elif head == "/goal":
        _cmd_goal(agent, arg)
    elif head == "/blast":
        _cmd_blast(agent, arg)
    elif head == "/sandbox":
        _cmd_sandbox(agent, arg)
    elif head == "/offline":
        _cmd_offline(agent, arg)
    elif head == "/audit":
        _cmd_audit(agent, arg)
    elif head == "/resume":
        if arg:
            from .cmd_chat import _resume_session
            name = _resume_session(agent, arg)
            if name:
                ui.success(t("chat.resumed", path=name, count=len(agent.messages)))
        else:
            from .cmd_chat import _list_sessions
            _list_sessions(agent)
    elif head == "/session":
        # CodeX 风格会话管理: 无参列出历史会话, 带参恢复 (复用 /resume 语义)。
        if arg:
            from .cmd_chat import _resume_session
            name = _resume_session(agent, arg)
            if name:
                ui.success(t("chat.resumed", path=name, count=len(agent.messages)))
        else:
            from .cmd_chat import _list_sessions
            _list_sessions(agent)
    elif head == "/swarm":
        if not arg:
            ui.info("用法: /swarm <目标>  — 多 Agent 协作 (强模型规划 -> 弱模型并发执行 -> 强模型验收)")
            return True
        from ..core.swarm import Swarm
        ui.info("[多 Agent 协作] 强模型规划中…")
        swarm = Swarm(
            kernel=agent.kernel, config=config, workspace=workspace,
            main_agent=agent, confirm=agent.ctx.confirm,
        )
        collab = swarm.run(arg)
        ui.answer_md(collab.to_report())
        agent.messages.append({
            "role": "user",
            "content": f"(多 Agent 协作已完成, 目标: {arg[:60]})\n{collab.accepted[:1200]}",
        })
    elif head == "/route":
        from ..models.router import ModelRouter
        router = ModelRouter(
            default_provider=config.get("model.provider", "deepseek"),
            default_model=config.get("model.model", ""),
            budget_limit=config.get("router.budget_limit", 0.0),
        )
        auto = bool(config.get("router.enabled", False)) and bool(config.get("router.auto_switch", True))
        if not arg:
            ui.info("  用法: /route <任务描述> — 估算难度并建议/自动路由模型")
            ui.info(f"  自动路由: {'已开启 (本回合按难度自动切换)' if auto else '未开启 (仅咨询建议)'}")
        else:
            d = router.decide(
                arg,
                current_provider=config.get("model.provider"),
                current_model=config.get("model.model"),
                available_providers=ModelRouter.available_provider_names(),
            )
            ui.info(f"  难度评估: {d['difficulty']}/10")
            ui.info(f"  建议模型: {d['provider']}/{d['model']}")
            ui.info(f"  理由: {d['reason']}")
            if auto:
                ui.info(f"  自动路由: {'本回合将切换' if d['switch'] else '本回合保持当前模型'}")
            else:
                ui.info("  自动路由未开启, 仅建议不切换 (用 /model auto on 开启)")
    elif head == "/diff":
        from .cmd_agents import _cmd_diff
        _cmd_diff(workspace, arg)
    elif head == "/undo":
        from .cmd_agents import _cmd_undo
        _cmd_undo(workspace, arg, agent)
    elif head == "/log":
        _cmd_log(agent, arg)
    elif head == "/impact":
        from .cmd_agents import _cmd_impact
        _cmd_impact(workspace, arg, agent)
    elif head == "/mcp":
        _cmd_mcp(agent, arg)
    elif head == "/mcp-tools":
        _cmd_mcp_tools(agent, arg)
    elif head == "/hooks":
        from .cmd_services import _cmd_hooks
        _cmd_hooks(agent, arg)
    elif head in ("/image", "/images", "/clear-images"):
        _cmd_image(agent, head, arg)
    elif head == "/permissions":
        _cmd_permissions(config, arg)
    elif head == "/status":
        _cmd_status(agent, config)
    elif head == "/stats":
        _cmd_stats(agent, config)
    elif head == "/budget":
        _cmd_budget(agent, config, arg)
    elif head == "/checkpoint":
        _cmd_checkpoint(agent, arg)
    elif head == "/add-dir":
        _cmd_add_dir(agent, arg)
    elif head == "/cua":
        _cmd_cua(agent, arg)
    elif head == "/web":
        _cmd_web(agent, arg)
    elif head == "/webphone":
        _cmd_webphone(agent, arg)
    elif head == "/watch":
        _cmd_watch(agent, arg)
    elif head == "/reach":
        _cmd_reach(agent, arg)
    elif head == "/approvals":
        _cmd_approvals(agent, arg)
    elif head == "/commands":
        _cmd_commands(agent, arg, config, workspace)
    elif head == "/code":
        _cmd_code(agent, arg, config, workspace)
    elif head == "/rewind":
        _boundary_rewind(agent, arg, workspace)
    elif head == "/handoff":
        _boundary_handoff(agent, config, workspace)
    elif head == "/worktree":
        _boundary_worktree(agent, arg, workspace)
    elif head == "/agents":
        _cmd_agents(agent, arg)
    elif head == "/subagent":
        _cmd_subagent_enhanced(agent, arg)
    elif head == "/superagent":
        _cmd_superagent(agent, arg)
    elif head == "/teamlead":
        _cmd_teamlead(agent, arg)
    elif head == "/team":
        _cmd_team(agent, arg)
    elif head in ("/workflow", "/workflow-authoring", "/deep-research"):
        # /workflow-authoring <主题> 与 /deep-research <主题> 是 /workflow 编排模式的别名。
        if head == "/workflow-authoring":
            arg = f"authoring {arg}".strip()
        elif head == "/deep-research":
            arg = f"deep-research {arg}".strip()
        _cmd_workflow(agent, arg)
    elif head == "/verify":
        _cmd_verify(workspace, arg, agent, config)
    elif head == "/export":
        _cmd_export(agent, arg)
    elif head == "/import":
        _cmd_import(agent, arg)
    elif head == "/gh-borrow":
        from .cmd_gh import run_borrow_for_slash
        out = run_borrow_for_slash(arg or "", mode="code", limit=5)
        ui.info(out)
    elif head == "/init":
        from .cmd_slash_init import _cmd_init
        _cmd_init(agent, arg, config, workspace)
    elif head == "/personality":
        _cmd_personality(agent, config, arg)
    elif head == "/fork":
        cmd_fork(agent, arg)
    elif head == "/branch":
        cmd_branch(agent, arg)
    elif head == "/cd":
        cmd_cd(agent, arg)
    elif head == "/btw":
        cmd_btw(agent, arg)
    elif head == "/copy":
        cmd_copy(agent, arg)
    elif head == "/tasks":
        cmd_tasks(agent, arg)
    elif head in ("/background", "/bg"):
        cmd_background(agent, arg)
    elif head == "/theme":
        cmd_theme(agent, arg)
    elif head == "/color":
        cmd_color(agent, arg)
    elif head == "/loop":
        cmd_loop(agent, arg)
    elif head == "/drive":
        cmd_drive(agent, arg)
    elif head == "/review":
        cmd_review(agent, arg)
    elif head == "/code-review":
        cmd_review(agent, arg)
    elif head == "/security-review":
        cmd_review(agent, arg, security=True)
    elif head == "/simplify":
        cmd_simplify(agent, arg)
    elif head == "/debug":
        cmd_debug(agent, arg)
    elif head == "/doctor":
        # /doctor [--fix] — 修复型 setup checkup (对齐 Claude Code doctor)
        from .cmd_doctor import run_checks, _render_rich
        from pathlib import Path as _Path
        fix = "--fix" in arg.split() or "-f" in arg.split()
        network = "--network" in arg.split() or "-n" in arg.split()
        ws = getattr(getattr(agent, "ctx", None), "workspace", "") or workspace or ""
        ui.info(f"[doctor] 诊断中 (fix={fix})…")
        findings = run_checks(_Path(ws) if ws else None, fix=fix, network=network)
        _render_rich(findings)
        if fix:
            ui.info("  (--fix: 已尝试自动修复可修复项, 请用 /undo 回滚或手动复核。)")
    elif head == "/batch":
        cmd_batch(agent, arg)
    elif head == "/dataviz":
        cmd_dataviz(agent, arg)
    elif head == "/design":
        cmd_design(agent, arg)
    elif head == "/artifacts":
        cmd_artifacts(agent, arg)
    elif head == "/auto-mode-setup":
        cmd_auto_mode_setup(agent, arg)
    elif head == "/config":
        cmd_config_slash(agent, arg)
    elif head == "/internet":
        # TUI 的 /Internet (大小写不敏感: head 已 lower)。与 `tuan Internet`
        # 共用 net_gate 单一开关, 立即作用于当前 TUI 进程并落盘给后续进程。
        try:
            from .. import net_gate as _ng
            from .cmd_internet import _status_text
            words = arg.strip().lower().split()
            action = words[0] if words else "on"
            if action not in ("on", "off", "status"):
                ui.info("用法: /Internet [on|off|status]  (出厂 OFF)")
            elif action == "status":
                ui.info(_status_text(_ng.status()))
            else:
                enabled = action == "on"
                session_only = "--session" in words
                ttl = 0.0
                if "--for" in words:
                    try:
                        ttl = max(0.0, float(words[words.index("--for") + 1]))
                    except (ValueError, IndexError):
                        ui.info("--for 需要一个秒数, 已按 0 (不过期) 处理")
                _ng.write_state(enabled, source="tui/Internet",
                                reason="explicit operator action in TUI",
                                ttl_seconds=ttl, persist=not session_only)
                ui.info(("[green]Internet 已开启[/green]" if enabled else
                         "[yellow]Internet 已关闭[/yellow]") +
                        ("" if not session_only else " (仅本进程, 未落盘)") +
                        (f"; {int(ttl)} 秒后自动到期" if ttl > 0 else ""))
                ui.info(_status_text(_ng.status()))
        except Exception as exc:  # 宽异常兜底 (fail-closed): 开关失败必须显式报错, 不谎称已开
            ui.info(f"[red]Internet 开关操作失败: {exc}[/red]")
    elif head in ("/exit", "/quit"):
        return False
    else:
        ui.info(f"未知命令: {head} (输入 /help 查看可用命令)")
    return True


def render_main_menu(commands=None, table=False, width=100):
    """Tuan 多语言分模块一级菜单(委托 tui.main_menu)。"""
    from ..tui import main_menu as _mm
    cmds = commands if commands is not None else list(SLASH_COMMAND_NAMES)
    return _mm.render_table(cmds, width=width) if table else _mm.render(cmds)

def main_menu_cross_check():
    from ..tui import main_menu as _mm
    return _mm.cross_check(known_commands=list(SLASH_COMMAND_NAMES))
