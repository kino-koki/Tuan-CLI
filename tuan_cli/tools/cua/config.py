# -*- coding: utf-8 -*-
"""~/.tuan 配置读取：版本策略、网络姿态、模式默认值。

与 Tuan-CLI 口径一致：出网默认允许，strict baseline 才收紧；
0.5.x 公共 API 未冻结，因此配置也带 schema 版本与迁移提示。
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, asdict
from typing import Any
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("TUAN_HOME", str(Path.home() / ".tuan")))
CONFIG_FILE = CONFIG_DIR / "cua.json"
SCHEMA_VERSION = 1

@dataclass
class CuaConfig:
    schema: int = SCHEMA_VERSION
    mode: str = "dry-run"
    deny_network_by_default: bool = False
    strict_egress: bool = False
    threshold_px: int = 6
    pause_seconds: float = 3.0
    max_actions: int = 300
    ledger_capacity: int = 200
    planner: str = "none"          # none | ollama | openai | codex_cli
    model: str = ""
    base_url: str = ""
    api_key: str = ""
    vision_model: str = ""
    vision_base_url: str = ""
    video_model: str = ""
    video_base_url: str = ""
    probe_escalate: float = 0.35
    probe_block: float = 0.75
    cua_api_frozen: bool = True   # 本层契约冻结，非上游 0.5.x 版本策略
    # 混合版本：按所选模型自动适配（auto | vision | text_only）
    adaptive_mode: str = "auto"
    vision_probe_enabled: bool = True
    vision_probe_timeout: float = 8.0
    vision_probe_question: str = "这是什么？请描述图中形状、颜色和背景颜色。"
    vision_probe_cache: bool = True
    vision_probe_rounds: int = 2
    vision_probe_failure_cache_ttl: float = 60.0
    token_budget: int = 20000
    api_frozen: bool = False       # 0.5.x 语义：未冻结

    @classmethod
    def load(cls, path: Path | None = None) -> "CuaConfig":
        p = Path(path) if path else CONFIG_FILE
        if not p.exists():
            return cls()
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
            c = cls(**known)
            if c.schema != SCHEMA_VERSION:
                c.schema = SCHEMA_VERSION
            return c
        except Exception:
            return cls()

    def save(self, path: Path | None = None) -> Path:
        p = Path(path) if path else CONFIG_FILE
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
        return p

    def posture(self) -> dict:
        return {"network": "deny" if (self.deny_network_by_default or self.strict_egress) else "allow",
                "strict_egress": self.strict_egress,
                "mode": self.mode, "api_frozen": self.api_frozen,
                "planner": self.planner, "model": self.model}

    def build_planner(self):
        from .planner_providers import (OllamaPlanner, OpenAICompatibleStreamPlanner,
                                  CodexCLIPlanner)
        if self.planner == "ollama" and self.model:
            return OllamaPlanner(self.model, self.base_url or "http://127.0.0.1:11434/v1",
                                 token_budget=self.token_budget)
        if self.planner == "openai" and self.model:
            return OpenAICompatibleStreamPlanner(
                self.base_url or "https://api.openai.com/v1", self.model,
                api_key=self.api_key, token_budget=self.token_budget)
        if self.planner == "codex_cli":
            return CodexCLIPlanner()
        return None

def from_config(cfg: CuaConfig | None = None, **kw):
    """按配置组装带真实 planner 的 CuaAgent。"""
    from .agent import CuaAgent
    c = cfg or CuaConfig.load()
    # v69: kw 为任意关键字, 不注解时 params 被推成 dict[str, object],
    # **params 展开到 CuaAgent 的 5 个具名参数全部报 arg-type。
    params: dict[str, Any] = dict(mode=c.mode, threshold_px=c.threshold_px,
                  pause_seconds=c.pause_seconds, max_actions=c.max_actions,
                  strict_egress=c.strict_egress, ledger_capacity=c.ledger_capacity)
    params.update(kw)
    a = CuaAgent(**params)
    a.planner = c.build_planner()
    return a, c
