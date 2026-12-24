# -*- coding: utf-8 -*-
"""Tuan-CLI 集成 v2：注册为 Plugin，真接 ToolContext.confirm 与 ledger。

不改动原有 computer_use.py；以共存方式提供 cua_* 工具族。
YOLO 只影响「确认」这一环，硬红线（critical）在任何模式下都不放宽。
"""
from __future__ import annotations

import json
from typing import Any

try:
    from ...core.kernel import Kernel, Plugin
    from ..base import Tool, ToolContext, string_prop
except ImportError:
    Kernel = Any  # type: ignore[misc, assignment]
    Plugin = object  # type: ignore[misc, assignment]
    Tool = None  # type: ignore[misc, assignment]
    ToolContext = Any  # type: ignore[misc, assignment]
    def string_prop(desc):
        return {"type": "string", "description": desc}

from .config import CuaConfig, from_config
from .eval_harness import EvalHarness
from . import diag

def _j(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)

class CuaUpgradePlugin(Plugin):
    """分流 + 逐行流式 + 硬红线 + 可打断 + 事务回滚的 computer use 升级层。"""
    name = "deep_integration.cua_upgrade"
    # v51: 补齐 Plugin 契约 —— 此前 __init__ 没调 super().__init__(), 也没有
    # provides 类属性, kernel._unsatisfied_requires 访问 plugin.provides 直接
    # AttributeError, 只要该插件被装载就让整条 agent 链路崩 (全仓 pytest
    # 首个失败即此项)。声明自身提供的能力组, 并走基类初始化。
    provides = ["cua_upgrade"]
    requires = ["tool_registry"]

    def __init__(self, config: CuaConfig | None = None) -> None:
        super().__init__()
        self.config = config or CuaConfig.load()
        self.agent, self.config = from_config(self.config)
        self._ctx: Any = None

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        ag, cfg = self.agent, self.config

        def bind(ctx: ToolContext) -> None:
            """把 Tuan-CLI 的确认回调接到 gate；yolo 只跳过确认，不放宽硬红线。"""
            self._ctx = ctx
            outer = getattr(ctx, "confirm", None)
            yolo = bool(getattr(ctx, "yolo", False))
            def confirm(cmd, reason):
                if outer is not None:
                    try:
                        return bool(outer(f"{reason}: {cmd.to_line()}"))
                    except Exception:
                        return False
                return yolo
            ag.gate.confirm = confirm
            ag.auto_confirm = yolo

        def _run(ctx: ToolContext, text: str = "", mode: str = "") -> str:
            bind(ctx)
            if mode:
                try:
                    ag.set_mode(mode)
                except ValueError as ex:
                    diag.record("plugin.set_mode", ex, mode)
            r = ag.handle(text)
            return _j({"path": r.path, "latency_ms": round(r.latency_ms, 2),
                       "detail": r.detail,
                       "report": r.report.__dict__ if r.report else None,
                       "posture": cfg.posture()})

        def _observe(ctx: ToolContext) -> str:
            bind(ctx); return _j(ag.observe())

        def _act(ctx: ToolContext, line: str = "") -> str:
            bind(ctx); return _j(ag.act(line))

        def _stop(ctx: ToolContext) -> str:
            bind(ctx); return _j(ag.stop("tuan_stop"))

        def _impact(ctx: ToolContext, text: str = "") -> str:
            bind(ctx); return _j(ag.impact(text))

        def _override(ctx: ToolContext, text: str = "") -> str:
            bind(ctx); return _j(ag.override(text))

        def _undo(ctx: ToolContext, epoch: str = "") -> str:
            bind(ctx)
            e = int(epoch) if str(epoch).isdigit() else None
            return _j(ag.undo(e))

        def _status(ctx: ToolContext) -> str:
            bind(ctx); return _j(ag.status())

        def _audit(ctx: ToolContext) -> str:
            bind(ctx); return _j(ag.audit())

        def _eval(ctx: ToolContext) -> str:
            return _j(EvalHarness().run().__dict__)

        specs = [
            ("cua_run", _run, "执行语音/文字指令：固定命令短路，复杂任务逐行流式",
             {"text": "指令文本", "mode": "dry-run/background/drive/guide"}, True),
            ("cua_observe", _observe, "观察屏幕：结构化优先、像素级帧差门控", {}, False),
            ("cua_act", _act, "直接发送一条逐行命令", {"line": "命令如 click 412 88"}, True),
            ("cua_stop", _stop, "立即停止并作废在途动作", {}, False),
            ("cua_impact", _impact, "blast-radius 预览：只画位置不执行", {"text": "指令文本或命令串"}, False),
            ("cua_override", _override, "中途插话改需求：抢占、撤销在途动作、不继承敏感确认",
             {"text": "新指令"}, False),
            ("cua_undo", _undo, "回滚最近一次结构化写入（shell 副作用不可回滚）",
             {"epoch": "可选 epoch"}, True),
            ("cua_status", _status, "查看四队列、总线、抢占状态机与差分统计", {}, False),
            ("cua_audit", _audit, "导出安全审计记录", {}, False),
            ("cua_eval", _eval, "跑四层评测框架并输出可复现报告", {}, False),
        ]
        for name, handler, desc, props, dangerous in specs:
            registry.register(Tool(
                name=name, description=desc,
                parameters={"type": "object",
                            "properties": {k: string_prop(v) for k, v in props.items()},
                            "required": [k for k in props if k not in ("mode", "epoch")]},
                handler=handler, group="cua_upgrade",
                dangerous=dangerous,
                read_only=not dangerous,
            ))

__all__ = ["CuaUpgradePlugin"]
