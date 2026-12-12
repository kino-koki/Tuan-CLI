"""代理探测: 扫 PATH 找出本机装了哪几家代理。

对应协议 hello.agents[] 字段。每次 WebSocket 连接时重新探测 (不缓存),
保证用户在手机端看到的状态是实时的。

设计要点:
- 全部 5 家并行探测 (asyncio.gather), 总耗时 ≈ 单家耗时 (约 3s 上限)。
- 探测失败 (命令不存在 / --version 失败) 不影响其他代理, 各自返回 AgentInfo。
- 结果顺序按 ADAPTERS 注册顺序固定, 便于手机端稳定渲染。
"""
from __future__ import annotations

import asyncio
from typing import List

from .adapters import ADAPTERS, register_adapter
from .adapters.aider import AiderAdapter
from .adapters.antigravity import AntigravityAdapter
from .adapters.claude_code import ClaudeCodeAdapter
from .adapters.codex import CodeXAdapter
from .adapters.deepseek_harness import DeepSeekHarnessAdapter
from .adapters.doubao import DoubaoAdapter
from .adapters.gemini import GeminiAdapter
from .adapters.hermes import HermesAdapter
from .adapters.kimi_code import KimiCodeAdapter
from .adapters.qwen_code import QwenCodeAdapter
from .adapters.opencode import OpenCodeAdapter
from .adapters.goose import GooseAdapter
from .adapters.amp import AmpAdapter
from .adapters.crush import CrushAdapter
from .adapters.coze_desktop import CozeDesktopAdapter
from .base import AgentAdapter, AgentInfo

# 注册全部适配器 (v0.4.2 扩充至 9 家: 原 5 家 + gemini/aider/qwen-code/doubao;
# v0.4.x 再扩充 antigravity → 10 家; 本版再扩充 opencode/goose/amp/crush → 14 家;
# 并加入 coze-desktop 本地免费额度原生调用 → 15 家)
# 注: TRAE 不在此列 —— 它是 GUI IDE, 无 headless agent 委派命令面 (ctx-cli 是文件
# 工具非 agent), 不编造委派适配器; 其本地能力见 tools/trae_*.py。
for _cls in (ClaudeCodeAdapter, CodeXAdapter, HermesAdapter, DeepSeekHarnessAdapter,
             KimiCodeAdapter, GeminiAdapter, AiderAdapter, QwenCodeAdapter, DoubaoAdapter,
             AntigravityAdapter, OpenCodeAdapter, GooseAdapter, AmpAdapter, CrushAdapter,
             CozeDesktopAdapter):
    _inst = _cls()
    register_adapter(_inst)

# 探测顺序 (固定, 便于 UI 稳定)
DETECTION_ORDER = [
    "claude-code",
    "codex",
    "hermes",
    "deepseek-harness",
    "kimi-code",
    "gemini",
    "aider",
    "qwen-code",
    "doubao",
    "antigravity",
    "opencode",
    "goose",
    "amp",
    "crush",
    "coze-desktop",
]


async def discover_agents() -> list[AgentInfo]:
    """并行探测所有代理, 返回 AgentInfo 列表 (按 DETECTION_ORDER 排序)。"""
    tasks = []
    for adapter_id in DETECTION_ORDER:
        adapter = ADAPTERS.get(adapter_id)
        if adapter is not None:
            tasks.append(adapter.detect())
    infos = await asyncio.gather(*tasks, return_exceptions=True)
    result: list[AgentInfo] = []
    for i, info in enumerate(infos):
        if isinstance(info, AgentInfo):
            result.append(info)
        else:
            # 探测异常: 返回不健康的 AgentInfo
            adapter = ADAPTERS.get(DETECTION_ORDER[i])
            if adapter is not None:
                result.append(AgentInfo(
                    id=adapter.id,
                    name=adapter.display_name,
                    healthy=False,
                    reason=f"probe error: {info}",
                ))
    return result


async def probe_agent(adapter_id: str) -> AgentInfo:
    """探测单个代理 (供 `tuan dispatch status <id>` 精确查询)。"""
    adapter = ADAPTERS.get(adapter_id)
    if adapter is None:
        return AgentInfo(id=adapter_id, name=adapter_id, healthy=False, reason="AGENT_NOT_FOUND")
    return await adapter.detect()


def summarize(infos: list[AgentInfo]) -> dict:
    """把探测结果收敛成一行摘要 (供 UI / 状态栏 / 启动清单复用)。

    返回 {"online": n, "total": n, "verified": n, "line": "3/5 在线"}:
    online = healthy 数; verified = score==100 (版本校验通过) 数。
    """
    online = sum(1 for i in infos if i.healthy)
    verified = sum(1 for i in infos if i.healthy and i.score >= 100)
    return {
        "online": online,
        "total": len(infos),
        "verified": verified,
        "line": f"{online}/{len(infos)} 在线",
    }
