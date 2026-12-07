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
# 深度融入: ZCode / WorkBuddy 反编译纯 Python 办公引擎直调 (xlsx QA / pdf 处理 / 可视化渲染 / 学术排版)
from .office_engines import OfficeEnginesPlugin
# 深度融入: WorkBuddy sheetagent 电子表格引擎 (Python 重写: 结构/区域/公式填充/搜索/求值)
from .office_sheet import OfficeSheetPlugin
from .trae_python import TraePythonPlugin
# 深度融入: ZCode documents-plugin 文档读取/搜索/校验引擎 (Python 重写)
from .office_document import OfficeDocumentPlugin
# 深度融入: ZCode presentations-plugin 演示文稿引擎 (Python 重写: 图表/表格/文本)
from .office_pptx import OfficePptxPlugin
from .computer_use import ComputerUsePlugin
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
        # 深度融入: ZCode / WorkBuddy 反编译纯 Python 办公引擎直调
        OfficeEnginesPlugin(),
        # 深度融入: WorkBuddy sheetagent 电子表格引擎 (Python 重写)
        OfficeSheetPlugin(),
        # 深度融入: ZCode documents-plugin 文档读取/搜索/校验引擎 (Python 重写)
        OfficeDocumentPlugin(),
        # 深度融入: ZCode presentations-plugin 演示文稿引擎 (Python 重写)
        OfficePptxPlugin(),
        ComputerUsePlugin(),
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
    ]

