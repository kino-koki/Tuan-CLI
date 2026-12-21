"""本地小模型 / 云 VLM 视觉兜底：provider 无关，只在必须「看屏定位」时调用。

对齐方案的量级：本地 Qwen3-VL 2B 定位 7 控件约 1.14s；
公开实时视频 API 约 1.16–1.31s 且常被锁 1FPS。
本层不假装能提供 Skydive 级连续视频闭环，只做「按需单帧定位」。
"""
from __future__ import annotations

import json
import re
import time
import urllib.request
from dataclasses import dataclass
from typing import Callable, Optional, Protocol

from .perception import Frame, Observation

class VisionBackend(Protocol):
    def locate(self, frame: Frame, hint: str) -> tuple[int, int, float]: ...

@dataclass
class LocateResult:
    x: int
    y: int
    confidence: float
    latency_ms: float
    backend: str

class CallableBackend:
    """测试/注入用：callable(frame, hint) -> (x, y, conf)"""
    def __init__(self, fn: Callable[[Frame, str], tuple[int, int, float]], name: str = "callable"):
        self.fn, self.name = fn, name
    def locate(self, frame: Frame, hint: str) -> tuple[int, int, float]:
        return self.fn(frame, hint)

class OpenAICompatibleBackend:
    """Ollama / LM Studio / vLLM / OpenRouter 等 OpenAI 兼容端点。"""
    def __init__(self, base_url: str, model: str, api_key: str = "",
                 timeout: float = 10.0, name: str = "openai_compatible") -> None:
        self.base_url = base_url.rstrip("/")
        self.model, self.api_key, self.timeout, self.name = model, api_key, timeout, name

    def locate(self, frame: Frame, hint: str) -> tuple[int, int, float]:
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text":
                 f'Locate "{hint}" in this screenshot. Reply ONLY JSON: '
                 f'{{"x": <pixel>, "y": <pixel>, "conf": <0..1>}}'},
                {"type": "image_url", "image_url": {"url": _as_data_url(frame)}},
            ]}],
            "stream": False,
        }
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json",
                     **({"Authorization": f"Bearer {self.api_key}"} if self.api_key else {})})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            body = json.load(r)
        text = body["choices"][0]["message"]["content"]
        m = re.search(r'\{[^{}]+\}', text, re.S)
        if not m:
            raise ValueError("no coordinate JSON in vision reply")
        obj = json.loads(m.group(0))
        return int(obj["x"]), int(obj["y"]), float(obj.get("conf", 0.5))

def _as_data_url(frame: Frame) -> str:
    import base64
    raw = frame.data
    if isinstance(raw, (bytes, bytearray)):
        return "data:image/png;base64," + base64.b64encode(bytes(raw)).decode()
    return str(raw or "")

class VisionFallback:
    """带缓存、超时与降级的结构化解析入口。"""
    def __init__(self, backend: Optional[VisionBackend] = None) -> None:
        self.backend = backend
        self.calls = 0
        self.last_latency_ms = 0.0

    def locate(self, obs: Observation, hint: str) -> Optional[LocateResult]:
        # 结构化信息优先：即使没有像素帧也能命中，不调模型
        hit = _match_structured(obs, hint)
        if hit:
            x, y, conf = hit
            return LocateResult(x, y, conf, 0.0, "structured")
        if self.backend is None or obs.frame is None:
            return None
        t0 = time.monotonic()
        try:
            x, y, conf = self.backend.locate(obs.frame, hint)
        except Exception:
            return None
        self.calls += 1
        self.last_latency_ms = (time.monotonic() - t0) * 1000
        return LocateResult(int(x), int(y), float(conf), self.last_latency_ms,
                            getattr(self.backend, "name", "backend"))

    def click_command(self, obs: Observation, hint: str):
        from .protocol import Command
        r = self.locate(obs, hint)
        if not r or r.confidence < 0.3:
            return None
        return Command("click", {"x": r.x, "y": r.y})

def _match_structured(obs: Observation, hint: str) -> Optional[tuple[int, int, float]]:
    key = hint.strip().lower()
    for item in [*obs.ax_tree, *obs.ocr]:
        label = str(item.get("name") or item.get("text") or item.get("label") or "").lower()
        if key and (key in label or label in key):
            box = item.get("box") or item.get("rect") or {}
            if isinstance(box, dict) and "x" in box and "y" in box:
                return int(box["x"] + box.get("w", 0) / 2), int(box["y"] + box.get("h", 0) / 2), 0.95
            if "center" in item:
                return int(item["center"][0]), int(item["center"][1]), 0.9
    return None
