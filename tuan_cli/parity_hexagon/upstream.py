"""三上游最新版本锚点（事实层，不含任何上游源码）。

本轮把 Hermes Agent / OpenCode / Codex CLI 的**当前最新稳定版**抽成可核验的
能力面，融合进 Tuan 的「六边形」矩阵。版本与特性只记录可从上文公开
changelog / release notes 核验的事实，附来源 URL 与发布日期；不复制表达性内容。

锚点（2026-12-16 核实）::

    Hermes Agent   v0.23.0 "The Hearth Release"  2026-11-05
    OpenCode       v2.5.1                        2026-12-09
    Codex CLI      v0.177.4                      2026-12-12

许可与归属: 三项目分别 MIT / MIT / Apache-2.0；本仓库的归属记录见
根目录 ``NOTICE`` 与 ``THIRD_PARTY_LICENSES/``。本模块记录的是功能性事实
（版本号、日期、能力名），不移植上游实现代码。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class Upstream:
    key: str
    name: str
    version: str
    released: str
    license: str
    source: str
    highlights: Tuple[str, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {"key": self.key, "name": self.name, "version": self.version,
                "released": self.released, "license": self.license,
                "source": self.source, "highlights": list(self.highlights)}


HERMES = Upstream(
    "hermes", "Hermes Agent (Nous Research)", "v0.23.0", "2026-11-05", "MIT",
    "https://www.hermes-ai.net/changelog",
    ("单 gateway 拥有全部会话（CLI/TUI/Desktop/ACP/bots/cron 同一队列与历史）",
     "Webapp: 自有 gateway 在浏览器标签提供完整 Desktop 工作区（默认关）",
     "/rewind 编辑或 fork 历史 prompt，原会话不变；Esc Esc 快捷入口",
     "Group Chats 按发送者自动隔离会话，避免上下文与成本串味",
     "付费 MCP 工具标价 + 每会话硬支出上限，YOLO 模式同样生效",
     "子 Agent 委派支持可选 JSON Schema 校验与每次委派成本上报",
     "插件目录 1050+ / Verified 分级 / 自更新 / 可插拔委派后端",
     "上下文引用 @ 注入文件/目录/git diff/URL；MEMORY.md + USER.md 持久记忆",
     "检查点快照 /rollback、Cron 自然语言调度、Gateway/Plugin 双类 Hook",
     "CLI/TUI 内联图片（kitty/Ghostty/iTerm2/WezTerm/Konsole/VS Code）",
     "每机器一个 gateway；Desktop 同时保持所有 gateway 连接",
     "破坏性变更: browser_* 十工具移除→browser_exec；hermes mcp serve→mcp-serve"),
)

OPENCODE = Upstream(
    "opencode", "OpenCode (SST / Anomaly)", "v2.5.1", "2026-12-09", "MIT",
    "https://opencode.ai/changelog",
    ("v2.5.0 远程 MCP 服务器跨目录共享单连接（pool:false 可逐目录隔离）",
     "Copilot Auto 三级档位 Efficiency / Balance / Intelligence",
     "Desktop 全服会话标题搜索；模型/Agent 选择器跨客户端实时同步",
     "plugin.use 按 npm 实际安装源（aliases / .. 路径 / Git 源）校验策略",
     "v2.4.5 MCP 断线自愈：工具保持列出、下次调用重连、新会话用已存工具表",
     "v2.4.5 Desktop Question UI（点击/数字键/自答，Markdown，发送前检查）",
     "v2.4.5 Automations 的 Run now 立即运行且计划不移动",
     "v2.4.6 Gemini 原生音视频直读 + 媒体预算/超大载荷自动裁剪恢复",
     "v2.4.6 企业策略 denial: experimental.server.pair(*) 禁远程访问但保留本地",
     "v2.2.x /goal 目标模式、内置 Claude Agent、生图工具、Desktop 持久终端",
     "v2.3.x 后台子代理与后台压缩默认开启、超时 Shell 转后台、兼容 CLAUDE.md",
     "v2.4.4 session.http.request hook 自定义模型 HTTP 响应 / 网关拦截",
     "managed config 从机器而非启动环境解析（Windows ProgramData / macOS 账户名）",
     "无默认模型时沿用最近一次会话模型；1.x→2.0 手动升级且会话/设置保留"),
)

CODEX = Upstream(
    "codex", "Codex CLI (OpenAI)", "v0.177.4", "2026-12-12", "Apache-2.0",
    "https://www.codex-docs.com/en/docs/changelog",
    ("v0.177.0 Cloud 中 /plugins 搜索已装 ChatGPT 插件并自动补全提及",
     "切换对话 / side chat / Command Center 任务时保留实时输出与编辑状态",
     "Vim 模式数字计数 3w / 2dd 与 P/X/S 绑定；/theme、/usage、/voice",
     "v0.175.0 `codex exec --cloud` 从脚本跑 Cloud 任务、resume 线程、JSON 流",
     "/diff 展示整个 worktree 的 staged/unstaged/untracked（子目录亦可）",
     "v0.173.0 默认共享 MCP 连接；v0.172.0 斜杠命令参数 Tab 补全",
     "v0.169.0 终端工作区多 side-chat 标签；agent 指挥中心按名称/提示预览搜历史任务",
     "v0.168.0 Sessions→Model providers 浏览供应商并选默认；features.tuiworkspace",
     "全屏 TUI: 固定 composer、无限制滚动历史、可折叠 diff 与工具输出",
     "终端内 Mermaid 图与 LaTeX 渲染；/agents 管理并行任务；/fork 接托管 worktree",
     "AGENTS.md 项目指令（最长 5 分钟加载）、config profiles、exec 非交互",
     "托管网关用已有凭据导出 OpenTelemetry 信号；项目指令超时不再过早失败",
     "恢复 worker 时保留沙箱对工作区元数据的保护；hook 控制的 shell/patch 参数不进模型元数据"),
)

UPSTREAMS: Tuple[Upstream, ...] = (HERMES, OPENCODE, CODEX)
BY_KEY: Dict[str, Upstream] = {u.key: u for u in UPSTREAMS}


def anchors() -> Dict[str, Any]:
    """给报告 / doctor 的机读锚点。"""
    return {"verified_at": "2026-12-16",
            "upstreams": [u.to_dict() for u in UPSTREAMS],
            "highlight_count": sum(len(u.highlights) for u in UPSTREAMS),
            "network": False}


__all__ = ["Upstream", "HERMES", "OPENCODE", "CODEX", "UPSTREAMS",
           "BY_KEY", "anchors"]
