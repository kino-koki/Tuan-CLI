"""青小团装配器: 构建内核/Agent/内置技能。

延迟索引: 不在 create_agent 时同步扫描工作区, 避免启动被 KeyboardInterrupt 打断。
"""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from typing import Any, Optional

from .core.kernel import Kernel
from .config import Config
from .core.agent import Agent
from .config.plugin import ConfigPlugin
from .tools import (
    ToolRegistryPlugin,
    FilesystemPlugin,
    ShellPlugin,
    WebPlugin,
    CodeToolPlugin,
    MemoryToolPlugin,
    SkillToolPlugin,
    LanguagePlugin,
    ExternalToolsPlugin,
    DispatchPlugin,
    PipelinePlugin,
    CodeReviewPlugin,
    CheckpointPlugin,
    TaskToolPlugin,
    MonitorToolPlugin,
    SessionToolsPlugin,
    TodoToolPlugin,
    CodeGraphPlugin,
    BackendDevPlugin,
    SandboxPlugin,
    ImageGenPlugin,
)
from .memory.plugin import MemoryPlugin, SessionPlugin
from .skills import SkillManager
from .skills.plugin import SkillPlugin
from .context.plugin import IndexerPlugin
from .models.plugin import ModelPlugin
from .cron import CronPlugin
from .self_improve import SelfImprovePlugin
from .audit.plugin import AuditPlugin
from .codedev import CodeDevPlugin
from .tools.mcp import MCPPlugin
from .tools.subagent_tool import SubagentPlugin
from .tools.messaging_tool import MessagingPlugin
from .tools.workflow_tool import WorkflowPlugin
from .tools.artifact_tool import ArtifactPlugin
from .tools.cron_tool import CronToolPlugin
from .tools.gh_tool import GhToolPlugin
from .tools.ecosystem_tool import EcosystemToolPlugin
from .tools.audit_tool import AuditToolPlugin
from .tools.dispatch_tool import DispatchToolPlugin
from .tools.video_watch_tool import VideoWatchPlugin
from .tools.video_render_tool import VideoRenderPlugin
from .tools.video_gen_tool import VideoGenPlugin
from .tools.reach_tool import ReachPlugin
from .core.security_plugin import SecurityPlugin
from .core.collaboration_plugin import CollaborationPlugin
from .arch.plugin import ArchPlugin

logger = logging.getLogger(__name__)


def build_kernel(
    profile: str = "default",
    patch_file: Optional[str] = None,
    bare: bool = False,
    safe_mode: bool = False,
) -> Kernel:
    """构建插件容器, 注册所有插件。

    bare=True (CI/纯净模式): 仅用内置默认配置 + 内置工具, 跳过
    用户级 config.yaml / skills 自动播种 / MCP server / hooks / 记忆自动注入,
    保证 CI/评测环境可复现, 不受本机用户配置污染。

    safe_mode=True (安全模式, 对标 Claude Code --safe-mode): 禁用用户级 hooks /
    skills 自动注入 / personality, 只保留核心工具与内置默认配置; 与 bare 不同,
    不跳过用户配置叠加与 MCP (用户仍可配模型, 但定制人格/技能/钩子不生效)。
    """

    def _kernel_patch_plugin() -> Any:
        # 惰性: 仅在内核构建层面需要时才 import 补丁层, 避免拖累纯 CLI 冷启动
        from .kernel_patch.plugin import KernelPatchPlugin

        return KernelPatchPlugin()

    kernel = Kernel()
    setattr(kernel, "_bare", bare)
    setattr(kernel, "_safe_mode", safe_mode)

    # 核心插件: 配置 -> 工具 -> 模型 -> 记忆 -> 技能 -> 上下文 -> 定时 -> 审计 -> 自我改进
    # bare 模式下使用不带用户配置叠加的 Config (仅内置默认)。
    kernel.register(ConfigPlugin(Config(profile, patch_file, bare=bare)))
    kernel.register(ToolRegistryPlugin())
    kernel.register(FilesystemPlugin())
    kernel.register(ShellPlugin())
    kernel.register(WebPlugin())
    kernel.register(CodeToolPlugin())
    kernel.register(MemoryToolPlugin())
    kernel.register(SkillToolPlugin())
    kernel.register(LanguagePlugin())
    kernel.register(ExternalToolsPlugin())
    kernel.register(DispatchPlugin())
    kernel.register(PipelinePlugin())
    kernel.register(CodeReviewPlugin())
    kernel.register(CheckpointPlugin())
    kernel.register(TaskToolPlugin())
    kernel.register(MonitorToolPlugin())
    kernel.register(SessionToolsPlugin())
    kernel.register(TodoToolPlugin())
    kernel.register(MemoryPlugin())
    kernel.register(SessionPlugin())
    kernel.register(SkillPlugin())
    kernel.register(ModelPlugin())
    kernel.register(IndexerPlugin())
    kernel.register(CronPlugin())
    kernel.register(AuditPlugin())
    kernel.register(SelfImprovePlugin())
    # MCP server 桥接: bare 模式下跳过 (外部 server 不可复现)。
    if not bare:
        kernel.register(MCPPlugin())
    kernel.register(SubagentPlugin())
    kernel.register(MessagingPlugin())
    kernel.register(WorkflowPlugin())
    kernel.register(ArtifactPlugin())
    # cron 子系统接入 Agent 工具面 (此前仅 cmd_cron.py 可用)
    kernel.register(CronToolPlugin())
    # gh 子系统 (借力/搜索/只读 REST) 接入 Agent 工具面
    kernel.register(GhToolPlugin())
    # ecosystem 互操作 (Claude Code / Hermes 资产盘点/导入/导出) 接入 Agent 工具面
    kernel.register(EcosystemToolPlugin())
    # 内核审计归档只读查询接入 Agent 工具面
    kernel.register(AuditToolPlugin())
    # external_dispatch: tuan dispatch (Agent-of-Agents) 调度层接入 Agent 工具面
    # (插件名 tools.external_dispatch, 避开 DispatchPlugin 的 tools.dispatch)
    kernel.register(DispatchToolPlugin())
    # tuan-watch: 视频观看能力 (claude-video 理念自研) 接入 Agent 工具面
    kernel.register(VideoWatchPlugin())
    # 自研视频渲染能力 (claude-video + MotionHarness 融合, 纯 Python + ffmpeg)
    # 接入 Agent 工具面 —— agent 可直接从 prompt 生成短视频 (无需 Web 端点)
    kernel.register(VideoRenderPlugin())
    # AI 扩散视频生成 (远端 API: together Wan2.2 / openai sora-2)
    kernel.register(VideoGenPlugin())
    # tuan-reach: 多平台联网读取能力层 (Agent-Reach 理念自研) 接入 Agent 工具面
    kernel.register(ReachPlugin())
    # 代码开发工具集: 依赖图 / 后端模板生成 / 沙箱执行 (此前未注册, 模型拿不到)
    kernel.register(CodeGraphPlugin())
    kernel.register(BackendDevPlugin())
    kernel.register(SandboxPlugin())
    # AI 图片生成: DALL-E 3 / Stability AI 多后端
    kernel.register(ImageGenPlugin())
    # 代码开发子系统: 检索增强 + 验证闸门 + 规格分解编排（对标 Claude Code 的底层能力, 非 loop）
    kernel.register(CodeDevPlugin())
    # 安全子系统插件: 分类器/网络守卫/事件总线/MCP加固
    kernel.register(SecurityPlugin())
    # 多 Agent 协作子系统插件: 协作协议/角色注册/结果聚合
    kernel.register(CollaborationPlugin())
    # 生态互操作插件: 委派工具 claude_code_run / hermes_run (CLI 存在才注册),
    # 让青小团在会话里直接把任务委派给 Claude Code / Hermes Agent 原生环境。
    # bare (CI/纯净模式) 下不注册, 保证执行路径可复现。
    if not bare:
        try:
            from .ecosystem.invoke import EcosystemPlugin

            kernel.register(EcosystemPlugin())
        except Exception:  # noqa: BLE001 - 生态插件失败不影响核心启动
            logger.debug("EcosystemPlugin 注册失败", exc_info=True)
    # 五层架构插件: 安全/执行/编排/上下文/可观测 (可插拔, 一等公民服务)
    kernel.register(ArchPlugin())
    # 内核补丁层 (扩展增强模块层): 对现有实现注入可回滚/可审计补丁
    kernel.register(_kernel_patch_plugin())
    # 工具暴露治理 —— **必须最后注册**: 合并要在全部工具插件注册完之后执行。
    #   tool_search  : 让模型按关键词检索未直接暴露的长尾工具 (deferred);
    #   consolidate  : 把功能重叠的多个工具合并为单一入口 (成员降级为隐藏别名)。
    from .tools.tool_search import ToolSearchPlugin
    from .tools.consolidate import ConsolidatePlugin

    kernel.register(ToolSearchPlugin())
    kernel.register(ConsolidatePlugin())

    # 深度融入: 四个 Agent 应用 (CodeArts/Trae/Coze/ZCode) 参考能力。
    # builtin_tool_plugins() 是"全部能力"目录, 其中未在本函数显式注册的插件
    # (deep_integration.* 工具插件) 在此补齐接入 —— 使参考能力在生产内核可注册、
    # 可经 tool_search 按名检索/调用。工具分层为 deferred (不进默认 schema, 不膨胀上下文),
    # 仅按需经 tool_search 发现。已在上面显式注册的内核插件按名去重跳过。
    try:
        from .tools import builtin_tool_plugins as _full_tool_plugins

        _known = set(kernel.plugins)
        for _tp in _full_tool_plugins():
            if _tp.name and _tp.name not in _known:
                kernel.register(_tp)
                _known.add(_tp.name)
    except Exception:  # noqa: BLE001 - 深度融入插件失败不影响核心内核可用
        logger.debug("深度融入插件接线失败", exc_info=True)

    kernel.activate_all()
    # 工具合并: 必须在 activate_all 之后 (激活顺序不保证成员工具已注册)
    try:
        from .tools.consolidate import apply_consolidation

        apply_consolidation(kernel)
    except Exception:  # noqa: BLE001 - 合并失败不影响核心可用
        logger.debug("工具合并失败", exc_info=True)

    config: Config = kernel.require("config")
    if bare:
        # 关闭技能/记忆的自动注入 (内置工具仍在, 只是不把用户技能/记忆灌进提示词)。
        config.data.setdefault("skills", {})["auto_inject"] = False
        config.data.setdefault("memory", {})["auto_inject"] = False
    elif safe_mode:
        # 安全模式 (对标 Claude Code --safe-mode): 禁用技能/记忆自动注入 + personality,
        # 让 Agent 行为可预测、不受用户自定义人格/技能污染。用户配置/MCP 仍生效。
        config.data.setdefault("skills", {})["auto_inject"] = False
        config.data.setdefault("memory", {})["auto_inject"] = False
        config.data.setdefault("agent", {})["personality"] = ""
    else:
        # 首次启动播种内置技能 (幂等, 同名不覆盖)
        seed_builtin_skills(config)

    return kernel


def create_agent(
    kernel: Kernel,
    workspace: str,
    confirm: Any = None,
    exclude_tools: Any = None,
    indexer: Any = None,
    system_extra: str = "",
    user_mode: bool = False,
) -> Agent:
    """创建 Agent (索引延迟构建, 不阻塞启动)。"""
    config: Config = kernel.require("config")
    if indexer is None and config.get("context.auto_index", True):
        try:
            from .context.indexer import CodebaseIndexer

            indexer = CodebaseIndexer(
                workspace,
                max_files=config.get("context.index_max_files", 300),
                max_loc=config.get("context.index_max_loc", 200_000),
            )
            kernel.unprovide("codebase_indexer")
            kernel.provide("codebase_indexer", indexer, owner="app")
        except Exception:  # noqa: BLE001
            indexer = None
    agent = Agent(
        kernel=kernel,
        config=config,
        workspace=workspace,
        confirm=confirm,
        exclude_tools=exclude_tools,
        indexer=indexer,
        system_extra=system_extra,
        user_mode=user_mode,
    )
    # 事务化操作账本: 给 Agent 的 ToolContext 挂上 MutationLedger,
    # 写类工具执行前自动快照、异常自动回滚、支持精细 undo (最小影响半径的事后可逆闭环)。
    from .core.ledger import MutationLedger

    agent.ctx.ledger = MutationLedger(workspace, config)
    # 自动检查点存储: 每次写工具成功后自动建点 (30天TTL / 三恢复模式 / 摘要),
    # 依托账本快照, 跨会话持久化于 .tuan/checkpoints/。注册为内核服务供工具执行器勾取。
    try:
        from .core.checkpoint_store import CheckpointStore

        existing = kernel.get("checkpoint_store")
        if existing is None:
            _cps = CheckpointStore(workspace, agent.ctx.ledger, config)
            kernel.provide("checkpoint_store", _cps, owner="app")
        else:
            _cps = existing
        agent.ctx.checkpoint_store = _cps
    except Exception:  # noqa: BLE001
        agent.ctx.checkpoint_store = None
    # 用户级 Hooks: 让用户在工具执行前/后挂载脚本, 把 Agent 变成可编排的。
    # 安全: 命令强制 list(argv), 超时强杀, 阻断/改参权需显式声明 (fail-safe, 不阻断)。
    # bare (CI/纯净模式) 与 safe_mode (安全模式) 下都不挂用户级 hooks, 保证行为可预测。
    bare = getattr(kernel, "_bare", False)
    safe_mode = getattr(kernel, "_safe_mode", False)
    if bare or safe_mode:
        agent.ctx.hooks = None
    else:
        try:
            from .hooks.manager import HookManager
            from .hooks.triggers import activate_session, default_hooks_resolver
            from .hooks.triggers import set_default_hooks_provider

            agent.ctx.hooks = HookManager(config, workspace, kernel=kernel)
            # B3 续轮 IX: 事务化会话注册 —— 每次 create_agent 仅激活一次。
            # 此前这里**连续两次** activate_session (VIII 的旧调用 + IX 的事务化
            # 版本), 同一 owner 二次注册必计冲突: 70 次「建 agent -> 关闭」循环
            # 累积 70 个 conflict (test_sub_agent_hooks_not_accumulated 实测)。
            # 注册失败 fail-closed, 不掀翻会话; config._hooks 作为跨层传递点
            # 供安全插件 (classifier 等在 create_agent 阶段才取到 hooks) 读取。
            setattr(config, "_hooks", agent.ctx.hooks)
            _session_owner = "agent:%x" % id(agent)
            _handle = activate_session(
                owner=_session_owner,
                hooks=agent.ctx.hooks,
                provider=default_hooks_resolver,
                ctx=agent.ctx,
            )
            if not _handle.active:  # 注册失败可见，不静默
                logger.warning("会话 hooks 注册失败（owner=%s）: 上界或冲突",
                               _handle.owner)
        except Exception:  # noqa: BLE001
            agent.ctx.hooks = None
    # B3 续轮: 注入「当前会话 hooks」取值函数。remote_control /
    # SecurityAlerter 等模块级入口没有 agent.ctx 句柄，靠它拿 HookManager。
    # 传 lambda 而不是对象：这些模块构造早于此处，且 hooks 可在会话内
    # 被替换/置空。异常一律当 None（严格 no-op）。
    try:
        setattr(config, "_hooks", agent.ctx.hooks)
    except Exception as exc:  # noqa: BLE001
        logger.warning("create_agent(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
    # 自定义斜杠命令: 把 <home>/commands 与 <workspace>/.tuan/commands 挂进分发链
    # (运行期包装 _handle_slash, 幂等; 失败不影响主流程)。延迟导入避免 cli <-> app 环。
    # bare / safe_mode 模式下不安装用户自定义命令。
    if not (bare or safe_mode):
        try:
            from .cli.user_commands import install_user_commands

            install_user_commands(agent, config, workspace)
        except Exception as exc:  # noqa: BLE001
            logger.debug("自定义斜杠命令安装失败: %s", exc)
    return agent


def _builtin_skills_dir() -> Path:
    """内置技能单一权威源: resources/skills/builtin/ (打包后随 wheel 分发)。"""
    try:
        from importlib import resources

        # files() 返回 Traversable, 对于非 zip 安装可直接当 Path 用;
        # 仅 zip/eggs 场景才需要 as_file, 且此时返回的是临时路径;
        # 为安全起见, 优先尝试转为 Path, 失败则回退。
        pkg = resources.files("tuan_cli.resources") / "skills" / "builtin"
        return Path(str(pkg))
    except Exception:  # noqa: BLE001
        return Path(__file__).resolve().parent / "resources" / "skills" / "builtin"


def _skills_manifest_path(manager: SkillManager) -> Path:
    """内置技能播种清单 (记录每个 skill 播种时的内容指纹)。"""
    return Path(manager.dir) / ".builtin-skills.json"


def _sha256(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    try:
        h.update(path.read_bytes())
    except OSError:
        return ""
    return h.hexdigest()


def seed_builtin_skills(config_or_kernel: Any, force: bool = False) -> int:
    """把内置技能 seed 到用户技能目录。

    历史行为是「同名不覆盖, 尊重用户后续改进」—— 但这带来一个严重副作用:
    **内置技能的改进永远传不到已存在的用户目录**。用户在 ~/.tuan/skills/ 下的
    副本会永久遮蔽 builtin 层 (manager._discover 按目录优先级先到先得), 于是
    我们在仓库里修 bug / 加章节, 用户端毫无感知。

    改为**按指纹区分对待**:
    - 目标不存在 → 播种, 记录源文件指纹;
    - 目标存在且内容与「上次播种的指纹」一致 (即用户没动过) 而源文件已更新 →
      刷新到新版并更新指纹。这是让改进能落地的关键;
    - 目标存在但内容与上次指纹不同 → 判定为**用户自行修改**, 原样保留, 不覆盖、
      不动指纹 (用户改动永远优先);
    - 无清单记录的老安装 (首次引入本机制) → 把当前内容登记为基线, 从此之后
      才能正确区分「用户改过」与「内置升级」。

    ``force=True`` 时忽略上述区分, 用内置版本强制覆盖全部同名技能 (会先在
    skills/ 下留一份 ``.backup-<时间戳>/`` 备份), 供用户主动清理历史副本使用。

    因此「重复调用不再重复播种」的幂等性依然成立: 第二次调用时目标内容已与指纹
    一致且源也没变, 不会产生任何写操作。

    兼容两种入参: Config 直接使用, Kernel 则从中取出 config。
    """
    if hasattr(config_or_kernel, "require"):
        config = config_or_kernel.require("config")
    else:
        config = config_or_kernel
    manager = SkillManager(config.home)
    src = _builtin_skills_dir()
    if not src.is_dir():
        return 0

    manifest_path = _skills_manifest_path(manager)
    try:
        manifest: dict = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            manifest = {}
    except Exception:  # noqa: BLE001 - 清单缺失/损坏都当作空, 退化为只播种
        manifest = {}

    seeded = 0
    backup_dir: Optional[Path] = None
    if force:
        import time
        backup_dir = manager.dir / f".backup-{time.strftime('%Y%m%d-%H%M%S')}"
        backup_dir.mkdir(parents=True, exist_ok=True)

    for path in sorted(src.glob("*.md")):
        dest = manager.dir / path.name
        src_hash = _sha256(path)
        if dest.exists():
            if force:
                # 先备份既有文件再覆盖, 误操作可手工还原
                try:
                    shutil.copy2(dest, backup_dir / path.name)  # type: ignore[operator]  # 仅 force 分支进入, 此时 backup_dir 已赋值
                except OSError as exc:  # noqa: BLE001
                    logger.debug("备份内置技能副本失败 %s: %s", path.name, exc)
                shutil.copy(path, dest)
                manifest[path.name] = src_hash
                seeded += 1
                continue
            # 已存在: 仅当「用户未改动」且「源已更新」时才刷新
            last = manifest.get(path.name)
            cur = _sha256(dest)
            if last is None:
                # 老安装首次引入清单: 登记当前内容为基线, 从此能区分用户改动与内置升级
                manifest[path.name] = cur
            elif last == cur and last != src_hash:
                shutil.copy(path, dest)
                manifest[path.name] = src_hash
                seeded += 1
        else:
            shutil.copy(path, dest)
            manifest[path.name] = src_hash
            seeded += 1

    try:
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
    except OSError as exc:  # noqa: BLE001 - 清单写不进去只影响后续刷新, 不致命
        logger.debug("内置技能指纹清单写入失败: %s", exc)
    return seeded
