"""工具系统入口: 注册表服务插件 + 全部内置工具插件。"""

from ..core.kernel import Kernel, Plugin
from typing import Any
from .base import Tool, ToolContext, ToolRegistry
from .cache import ToolResultCache
from .checkpoint import CheckpointPlugin
from .filesystem import FilesystemPlugin
from .memory_tool import MemoryToolPlugin
from .shell import ShellPlugin
from .skill_tool import SkillToolPlugin
from .web import WebPlugin
from .code import CodeToolPlugin
from .dispatch import DispatchPlugin
from .task_tool import TaskToolPlugin
from .monitor_tool import MonitorToolPlugin
from .session_tools import SessionToolsPlugin
from .todo_tool import TodoToolPlugin
from .team_tool import TeamToolPlugin
from .mcp.plugin import MCPPlugin
from .pipeline import PipelinePlugin
from .code_review import CodeReviewPlugin
from .external import ExternalToolsPlugin
from .languages import LanguagePlugin
from .permissions import PermissionPolicy
from .permission_fusion import FusionPermissionPolicy, build_permission_policy
from .code_graph import CodeGraphPlugin
from .backend_dev import BackendDevPlugin
from .sandbox import SandboxPlugin
from .dynamic_workflow_tool import DynamicWorkflowPlugin
from .image_gen import ImageGenPlugin
from .picker import PickerPlugin
from .tool_search import ToolSearchPlugin
from .consolidate import ConsolidatePlugin
from .browser import BrowserPlugin
from .notebook import NotebookPlugin
from .artifact_tool import ArtifactPlugin
from .messaging_tool import MessagingPlugin
from .subagent_tool import SubagentPlugin
from .workflow_tool import WorkflowPlugin
from .cron_tool import CronToolPlugin
from .gh_tool import GhToolPlugin
from .ecosystem_tool import EcosystemToolPlugin
from .audit_tool import AuditToolPlugin
from .dispatch_tool import DispatchToolPlugin
# 深度融入: ZCode / Coze / CodeArts Agent 能力 (Python 重写)
from .documents import DocumentsPlugin
# 深度融入: ZCode / WorkBuddy 参考纯 Python 办公引擎直调 (xlsx QA / pdf 处理 / 可视化渲染 / 学术排版)
from .office_engines import OfficeEnginesPlugin
# 深度融入: WorkBuddy sheetagent 电子表格引擎 (Python 重写: 结构/区域/公式填充/搜索/求值)
from .office_sheet import OfficeSheetPlugin
from .trae_python import TraePythonPlugin
# 深度融入: ZCode documents-plugin 文档读取/搜索/校验引擎 (Python 重写)
from .office_document import OfficeDocumentPlugin
# 深度融入: ZCode presentations-plugin 演示文稿引擎 (Python 重写: 图表/表格/文本)
from .office_pptx import OfficePptxPlugin
from .computer_use import ComputerUsePlugin
from .cua.plugin import CuaUpgradePlugin
from .node_repl import NodeReplPlugin
from .visualize import VisualizePlugin
from .design import DesignPlugin
from .image_search import ImageSearchPlugin
from .skill_creator import SkillCreatorPlugin
from .code_analysis import CodeAnalysisPlugin
from .file_sync import FileSyncPlugin
from .simulator import SimulatorPlugin
from .web_gui import WebGuiPlugin
# 深度融入: Coze 工作流引擎 + 知识库/RAG (Python 重写)
from .workflow_engine_tool import WorkflowEnginePlugin
from .knowledge_tool import KnowledgePlugin
# 深度融入: Trae record-replay 记录回放 (Python 重写)
from .record_replay import RecordReplayPlugin
# 深度融入: Coze 浏览器自动化 CDP (Python 重写)
from .browser_cdp import BrowserCdpPlugin
# 深度融入: CodeArts 代码智能任务 (Python 重写)
from .code_intel import CodeIntelPlugin
# 深度融入: Trae macOS 连接器 (Calendar/Contacts/Mail/Notes/Reminders)
from .connectors import ConnectorsPlugin
# 深度融入: Coze OpenAPI 客户端 (chat/workflow/knowledge/plugin)
from .coze_tool import CozeApiPlugin
# 深度融入: CodeArts 代码图生成器 (class/sequence/architecture/flow)
from .code_diagram import CodeDiagramPlugin
# 深度融入: CodeArts RemoteDev 远程开发 (SSH/Docker/WSL)
from .remotedev_tool import RemoteDevPlugin
# 深度融入: Coze coze-daemon 守护进程控制 (Python 重写)
from .coze_daemon import CozeDaemonPlugin
# 深度融入: Coze MCP Server 配置适配 (Python 重写)
from .coze_mcp_config import CozeMcpConfigPlugin
# 深度融入: ZCode 原生 Windows CUA 助手检测 (Python 重写)
from .zcode_cua import ZCodeCuaHelperPlugin
# 深度融入: ZCode 内置插件注册表 (Python 重写)
from .zcode_plugins import ZCodePluginsPlugin
# 深度融入: Coze 能力目录 (Python 重写)
from .coze_capability import CozeCapabilityPlugin
# 深度融入: CodeArts Agent 云端 API (Python 重写)
from .codearts_api import CodeArtsApiPlugin
from .coze_sandbox import CozeSandboxPlugin
from .coze_browser import CozeBrowserPlugin
from .coze_eval import CozeEvalPlugin
from .coze_infra import CozeInfraPlugin
from .zcode_cua_backend import ZCodeCuaBackendPlugin
from .trae_chronicle import TraeChroniclePlugin
# 深度融入第四轮: 四个 Agent 应用的原生运行时委派层 (真实进程委派, Python 桥接)
from .native_runtime import NativeRuntimePlugin
# CodeX-CLI 原生工具融入 (开源 github.com/openai/codex; 能力直接暴露给 agent, 非仅委派桥)
from .codex_native import CodexNativePlugin
# 任务编排工具 (唤醒休眠的 Orchestrator: DAG + 故障恢复 + checkpoint)
from .orchestrate_tool import OrchestratePlugin
# 深度融入第四轮: CodeArts codebot 按语言 .gitignore 模板注册表 (纯文本导入)
from .gitignore_templates import GitignoreTemplatesPlugin
# 深度融入第四轮: CodeArts Agent MCP 市场目录 + MCP 服务器管理 (参考 codebot 扩展)
from .codearts_mcp_market import CodeArtsMcpMarketPlugin
# 深度融入第四轮: Coze 浏览器语义运行时协议面 (RPC v3.0.0 + aria + recorder)
from .coze_browser_protocol import CozeBrowserProtocolPlugin
# 深度融入第四轮: Coze 设备命令协议 + tree-sitter 原生 shell 语法绑定
from .coze_device_protocol import CozeDeviceProtocolPlugin
# 深度融入第四轮: ZCode 模型能力描述符目录 (参考 zcode-builtin.json)
from .zcode_model_catalog import ZCodeModelCatalogPlugin
# 深度融入第四轮: Trae 原生沙箱执行器 (参考 modules/sandbox trae-sandbox.exe)
from .trae_sandbox import TraeSandboxPlugin
# 深度融入第四轮: Trae git-ai 运行时 CLI + 控制套接字协议 (参考 git-ai.git-ai-vscode)
from .trae_git_ai import TraeGitAiPlugin
# 深度融入第四轮: ZCode 跨 Agent 生态同步引擎 (参考 host/index.js settings-sync)
from .zcode_settings_sync import ZCodeSettingsSyncPlugin
# 深度融入第四轮: ZCode 模拟器 MCP 全工具面 (参考 android/ios-simulator-plugin)
from .zcode_emulator_catalog import ZCodeEmulatorCatalogPlugin
# 深度融入第四轮: Trae integrations-extended 外部服务面 (参考 Supabase/Stripe/Figma d2c/Lark)
from .trae_integrations import TraeIntegrationsPlugin
# 深度融入第四轮: Trae 原生浏览器控制桥 (参考 modules/browser-bridge)
from .trae_browser_bridge import TraeBrowserBridgePlugin
# 深度融入第四轮: Trae 飞书/微信 IM 机器人桥 (参考 cloudide.icube-im-bridge)
from .trae_im_bridge import TraeImBridgePlugin
# 深度融入第四轮: ZCode Sites 静态站点托管 (参考 zcode-site-plugin)
from .zcode_sites import ZCodeSitesPlugin
# 深度融入第四轮: ZCode CLI 非 run/serve 子命令面 (参考 zcode.cjs)
from .zcode_cli_ext import ZCodeCliExtPlugin
# 深度融入第五轮: CodeArts Agent 文件格式约定 (参考 prompt-basics 扩展)
from .prompt_formats import PromptFormatsPlugin
# 深度融入第五轮: CodeArts Agent 认证/计费 (参考 codearts-auth / codearts-billing)
from .codearts_auth import CodeArtsAuthPlugin
from .codearts_billing import CodeArtsBillingPlugin
# 深度融入第五轮: Trae git-stash 暂存工作流 (参考 git-stash 扩展)
from .gitstash import GitstashPlugin
# 深度融入第五轮: 多平台读取 / 视频生成渲染观看 (0.5.0 能力层工具面)
from .reach_tool import ReachPlugin
from .video_gen_tool import VideoGenPlugin
from .video_render_tool import VideoRenderPlugin
from .video_watch_tool import VideoWatchPlugin
# 深度融入第五轮: ZCode browser-use / host RPC (参考 zcode 扩展)
from .zcode_browser_use import ZCodeBrowserUsePlugin
from .zcode_host_rpc import ZCodeHostRpcPlugin
# 深度融入第五轮: Coze plugin-drive / Trae computer-use / ZCode gen-ui (参考扩展)
from .coze_plugin_drive import CozePluginDrivePlugin
from .trae_computer_use import TraeComputerUsePlugin
from .zcode_gen_ui import ZCodeGenUiPlugin
from .trae_skill_materialize import TraeSkillMaterializePlugin

__all__ = [
    "Tool", "ToolContext", "ToolRegistry",
    "PermissionPolicy", "FusionPermissionPolicy", "build_permission_policy",
    "ToolRegistryPlugin", "builtin_tool_plugins",
]


class ToolRegistryPlugin(Plugin):
    """最底层的工具注册表服务, 其他工具插件都依赖它。"""

    name = "tools.registry"
    provides = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        # 只读工具结果缓存 (TTL 60s, 上限 200 条), 减少多轮循环里的重复 IO/摘要
        cfg = kernel.get("config")
        ttl = cfg.get("tools.cache_ttl", 60.0) if cfg is not None else 60.0
        cache = ToolResultCache(ttl=ttl)
        kernel.provide("tool_cache", cache, owner=self.name)
        kernel.provide("tool_registry", ToolRegistry(cache=cache), owner=self.name)


def builtin_tool_plugins() -> list[Any]:
    return [
        FilesystemPlugin(), ShellPlugin(), WebPlugin(),
        MemoryToolPlugin(), SkillToolPlugin(), CodeToolPlugin(),
        DispatchPlugin(), PipelinePlugin(), CodeReviewPlugin(),
        ExternalToolsPlugin(), LanguagePlugin(), CheckpointPlugin(),
        TaskToolPlugin(), SessionToolsPlugin(), TodoToolPlugin(), CodeGraphPlugin(), BackendDevPlugin(), SandboxPlugin(), DynamicWorkflowPlugin(),
        TeamToolPlugin(),
        ImageGenPlugin(),
        PickerPlugin(),
        ToolSearchPlugin(),
        BrowserPlugin(),
        MonitorToolPlugin(),
        NotebookPlugin(),
        # 审计「真实接入」轮: 以下 4 个插件早已实现 (各自有对应 CLI 命令)，
        # 但从未接入 builtin_tool_plugins() —— Agent 侧工具面缺失。现补齐接线。
        ArtifactPlugin(),
        MessagingPlugin(),
        SubagentPlugin(),
        WorkflowPlugin(),
        # cron 子系统此前仅 CLI 可用 (cmd_cron.py); 现接入 Agent 工具面。
        CronToolPlugin(),
        # gh 子系统 (gh_borrow + REST 回退) 接入 Agent 工具面。
        GhToolPlugin(),
        # ecosystem 互操作 (Claude Code / Hermes 资产盘点与导入导出) 接入 Agent 工具面。
        EcosystemToolPlugin(),
        # 内核审计归档只读查询接入 Agent 工具面。
        AuditToolPlugin(),
        # external_dispatch: tuan dispatch (Agent-of-Agents) 调度层接入 Agent 工具面。
        # 注意插件名是 tools.external_dispatch —— tools.dispatch 已被 DispatchPlugin 占用。
        DispatchToolPlugin(),
        # 必须最后: 在全部工具注册完之后做合并 (成员降级为隐藏别名)
        # 深度融入: ZCode 文档生成 / Coze CUA / ZCode node-repl (Python 重写)
        DocumentsPlugin(),
        # 深度融入: ZCode / WorkBuddy 参考纯 Python 办公引擎直调
        OfficeEnginesPlugin(),
        # 深度融入: WorkBuddy sheetagent 电子表格引擎 (Python 重写)
        OfficeSheetPlugin(),
        # 深度融入: ZCode documents-plugin 文档读取/搜索/校验引擎 (Python 重写)
        OfficeDocumentPlugin(),
        # 深度融入: ZCode presentations-plugin 演示文稿引擎 (Python 重写)
        OfficePptxPlugin(),
        ComputerUsePlugin(),
        # CUA 升级层: 分流 + 逐行流式 + 硬红线 + 可打断 (与 computer_use 共存)
        CuaUpgradePlugin(),
        NodeReplPlugin(),
        # 深度融入第二轮: ZCode visualize/design/image-search/skill-creator +
        # Coze code-analysis/file-sync + CodeArts web-gui + 模拟器 (Python 重写)
        VisualizePlugin(),
        DesignPlugin(),
        ImageSearchPlugin(),
        SkillCreatorPlugin(),
        CodeAnalysisPlugin(),
        FileSyncPlugin(),
        SimulatorPlugin(),
        WebGuiPlugin(),
        ConsolidatePlugin(),
        # 深度融入: Coze 工作流引擎 + 知识库/RAG (Python 重写)
        WorkflowEnginePlugin(),
        KnowledgePlugin(),
        # 深度融入: Trae record-replay 记录回放 (Python 重写)
        RecordReplayPlugin(),
        # 深度融入: Coze 浏览器自动化 CDP (Python 重写)
        BrowserCdpPlugin(),
        # 深度融入: CodeArts 代码智能任务 (Python 重写)
        CodeIntelPlugin(),
        # 深度融入: Trae macOS 连接器 (Calendar/Contacts/Mail/Notes/Reminders)
        ConnectorsPlugin(),
        # 深度融入: Coze OpenAPI 客户端 (chat/workflow/knowledge/plugin)
        CozeApiPlugin(),
        # 深度融入: CodeArts 代码图生成器 (class/sequence/architecture/flow)
        CodeDiagramPlugin(),
        # 深度融入: CodeArts RemoteDev 远程开发 (SSH/Docker/WSL)
        RemoteDevPlugin(),
        # 深度融入: Trae CN python-enhance 工具集 (lint/test/venv, Python 重写)
        TraePythonPlugin(),
        # 深度融入: Coze coze-daemon 守护进程控制 (Python 重写)
        CozeDaemonPlugin(),
        # 深度融入: Coze MCP Server 配置适配 (Python 重写)
        CozeMcpConfigPlugin(),
        # 深度融入: ZCode 原生 Windows CUA 助手检测 (Python 重写)
        ZCodeCuaHelperPlugin(),
        # 深度融入: ZCode 内置插件注册表 (Python 重写)
        ZCodePluginsPlugin(),
        # 深度融入: Coze 能力目录 (Python 重写)
        CozeCapabilityPlugin(),
        # 深度融入: CodeArts Agent 云端 API (Python 重写)
        CodeArtsApiPlugin(),
        # 深度融入第三轮: Coze sandbox-exec 沙箱策略引擎 (Python 重写)
        CozeSandboxPlugin(),
        # 深度融入第三轮: Coze 浏览器语义引擎协议 (Python 重写)
        CozeBrowserPlugin(),
        # 深度融入第三轮: Coze eval 任务目录 (Python 重写)
        CozeEvalPlugin(),
        # 深度融入第三轮: Coze 基础设施适配 (Python 重写)
        CozeInfraPlugin(),
        # 深度融入第三轮: ZCode 原生 Windows CUA 后端操作目录 (Python 重写)
        ZCodeCuaBackendPlugin(),
        # 深度融入第三轮: Trae chronicle 记忆仓库模型 (Python 重写)
        TraeChroniclePlugin(),
        # 深度融入第四轮: 四个 Agent 应用的原生运行时委派层 (真实进程委派)
        NativeRuntimePlugin(),
        # CodeX-CLI 原生工具融入 (开源 github.com/openai/codex; 能力直接暴露给 agent)
        CodexNativePlugin(),
        # 任务编排工具 (唤醒休眠的 Orchestrator: DAG + 故障恢复 + checkpoint)
        OrchestratePlugin(),
        # 深度融入第四轮: CodeArts codebot 按语言 .gitignore 模板注册表
        GitignoreTemplatesPlugin(),
        # 深度融入第四轮: CodeArts Agent MCP 市场目录 + MCP 服务器管理
        CodeArtsMcpMarketPlugin(),
        # 深度融入第四轮: Coze 浏览器语义运行时协议面
        CozeBrowserProtocolPlugin(),
        # 深度融入第四轮: Coze 设备命令协议 + tree-sitter 原生 shell 绑定
        CozeDeviceProtocolPlugin(),
        # 深度融入第四轮: ZCode 模型能力描述符目录
        ZCodeModelCatalogPlugin(),
        # 深度融入第四轮: Trae 原生沙箱执行器
        TraeSandboxPlugin(),
        # 深度融入第四轮: Trae git-ai 运行时 CLI
        TraeGitAiPlugin(),
        # 深度融入第四轮: ZCode 跨 Agent 生态同步引擎
        ZCodeSettingsSyncPlugin(),
        # 深度融入第四轮: ZCode 模拟器 MCP 全工具面
        ZCodeEmulatorCatalogPlugin(),
        # 深度融入第四轮: Trae integrations-extended
        TraeIntegrationsPlugin(),
        # 深度融入第四轮: Trae 原生浏览器控制桥
        TraeBrowserBridgePlugin(),
        # 深度融入第四轮: Trae 飞书/微信 IM 机器人桥
        TraeImBridgePlugin(),
        # 深度融入第四轮: ZCode Sites 静态站点托管
        ZCodeSitesPlugin(),
        # 深度融入第四轮: ZCode CLI 非 run/serve 子命令面
        ZCodeCliExtPlugin(),
        # 深度融入第五轮: CodeArts Agent 文件格式约定 (prompt/instructions/chatagent/skill
        # 分类 + 编辑器约定 + 折叠 region)。此前模块已实现但从未接入
        # builtin_tool_plugins() —— 属「有代码、无接线」, 现补齐。
        PromptFormatsPlugin(),
        # 深度融入第五轮: 以下 9 个插件同样「有代码、无接线」(定义但从未注册进
        # builtin_tool_plugins(), Agent 工具面取不到), 逐一实测在最小内核上可激活。
        CodeArtsAuthPlugin(),
        CodeArtsBillingPlugin(),
        GitstashPlugin(),
        ReachPlugin(),
        VideoGenPlugin(),
        VideoRenderPlugin(),
        VideoWatchPlugin(),
        ZCodeBrowserUsePlugin(),
        ZCodeHostRpcPlugin(),
        CozePluginDrivePlugin(),
        TraeComputerUsePlugin(),
        ZCodeGenUiPlugin(),
        TraeSkillMaterializePlugin(),
    ]

