"""CUA 升级包 v2：分流 + 逐行流式 + 四队列 + 可打断 + 事务回滚。

五层：本地输入 → 路由分流 → 状态与视觉 → 安全闸门 → 执行与呈现
骨干：EventBus / QueueSet / Timeline / PreemptionManager / Runtime
侧挂：MCP、CLI、Tuan-CLI 插件、配置、评测框架、真实后端桥接
"""
from .protocol import Command, parse_line, parse_stream, LineStreamParser
from .router import route, Route, is_fixed_intent
from .interrupt import InterruptController, InterruptState
from .bus import EventBus, Event
from .queues import QueueSet, BoundedQueue, DropPolicy
from .timeline import Timeline
from .override import PreemptionManager, State
from .frame_diff import FrameDifferencer, DiffResult
from .vad import EnergyVAD, VadEvent
from .input_hooks import InputHooks
from .perception import Perception, Frame, Observation
from .vision_fallback import VisionFallback, LocateResult, OpenAICompatibleBackend
from .policy import PolicyEngine, Assessment, Risk, safe_alternative
from .ledger import UndoLedger, Mutation
from .safety_gate import SafetyGate, Decision
from .executor import Executor, MODES
from .overlay import Overlay
from .planner_providers import (ScriptedPlanner, OpenAICompatibleStreamPlanner,
                                 OllamaPlanner, CodexCLIPlanner, PlannerRouter,
                                 build_prompt)
from .runtime import Runtime, RuntimeReport
from .agent import CuaAgent, HandleResult
from .config import CuaConfig, from_config
from .eval_harness import EvalHarness, EvalReport, TASKS
from .mcp_server import MCPServer, TOOLS
from .backends import build_agent, computer_use_available

__all__ = [n for n in dir() if not n.startswith("_")]
