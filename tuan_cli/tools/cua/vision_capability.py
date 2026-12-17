# -*- coding: utf-8 -*-
"""视觉能力探针：用一张极简校准图判断所选模型是否真的能看图，并决定路由。

流程严格按需求：
  1. 生成「纯白背景 + 一个蓝色方形」的极简 PNG（越简单越好）；
  2. 把这张图丢给当前选用的模型，问「这是什么」；
  3. 只有当回答**完全符合这张图的所有特征**（蓝色 / 方形 / 白色背景，
     且不含矛盾特征）时，才判定该模型具备视觉能力 → 开启 GPT 那种
     图像/视频 token 路线；
  4. 否则（说错、漏特征、超时、异常、端点不可达）一律 fail-closed
     回退纯文本路线（AX/DOM/OCR 文本 / 元素 ID），并留审计痕迹。

这是「模型能力探测」，不是「harness 想不想送图」：两者正交，
决策结果写入 capabilities 的四个可观测字段。
"""
from __future__ import annotations

import base64
import io
import json
import re
import time
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Optional

from . import diag

QUESTION = "这是什么？请描述图中形状、颜色和背景颜色。"
REQUIRED_FEATURES = ("blue", "square", "white_background")

# 每个必需特征的中英文命中模式
_PATTERNS = {
    "blue": re.compile(r"(蓝色|蓝|\b(blue|azure|cobalt)\b)", re.I),
    "square": re.compile(r"(方形|正方形|方块|四方形|\b(square|quad)\b)", re.I),
    "white_background": re.compile(
        r"(白色(的)?(背景|底色|底|画布|板)|白底|纯白|white\s*(background|backdrop|canvas|bg)|"
        r"on\s+(a\s+)?white|against\s+(a\s+)?white|白色)", re.I),
}
# 出现任一即视为与校准图矛盾（即使三个必需特征都命中也要判失败）
_CONTRADICTIONS = {
    # 英文词必须带 \b：否则 "background" 里的 "round" 会被误判成圆形
    "not_blue": re.compile(r"(红色|绿色|黄色|黑色|紫色|橙色|\b(red|green|yellow|black|purple|orange)\b)\s*(的)?(方形|正方形|方块|square)", re.I),
    "not_square": re.compile(r"(圆形|圆|圆圈|三角形|椭圆|\b(circle|round|disc|disk|sphere|triangle|oval)\b)", re.I),
    "not_white_bg": re.compile(r"(黑色|蓝色|灰色)(的)?(背景|底色)|black\s+background|dark\s+background|blue\s+background", re.I),
    "no_image": re.compile(r"(看不到|无法(查看|看到|访问)|没有(图|图片|图像)|cannot\s*(see|view)|no\s*image|I\s*can'?t\s*see|unable\s*to\s*view)", re.I),
}
# 明确的「没有图片/不支持图像」错误也算失败信号
_VISION_ERROR = re.compile(
    r"(image|vision|multimodal|图片|图像|视觉).{0,40}(not\s*support|unsupported|invalid|不接受|不支持|无法处理)"
    r"|(not\s*support|unsupported|不接受|不支持|无法处理).{0,40}(image|vision|multimodal|图片|图像|视觉)",
    re.I)

@dataclass
class CalibrationImage:
    """纯白背景上一个蓝色方形（真实生成的 PNG 字节）。

    radius 保留为字段名以兼容既有调用方，语义为方形半边长。
    """
    width: int = 320
    height: int = 240
    radius: int = 60
    color: tuple[int, int, int] = (30, 90, 220)
    background: tuple[int, int, int] = (255, 255, 255)
    png: bytes = b""

    def to_data_url(self) -> str:
        return "data:image/png;base64," + base64.b64encode(self.png).decode()

    def describe(self) -> str:
        return f"纯白背景上一个蓝色方形 {self.width}x{self.height} side={self.radius*2}"

def make_calibration_image(width: int = 320, height: int = 240,
                           radius: int = 60) -> CalibrationImage:
    """用 PIL 真实绘制，不依赖任何外部图片文件。"""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (width, height), (255, 255, 255))
    d = ImageDraw.Draw(im)
    cx, cy = width // 2, height // 2
    d.rectangle((cx-radius, cy-radius, cx+radius, cy+radius), fill=(30, 90, 220))
    buf = io.BytesIO(); im.save(buf, format="PNG")
    return CalibrationImage(width, height, radius, (30, 90, 220),
                            (255, 255, 255), buf.getvalue())

@dataclass
class VisionProbeResult:
    probed: bool = False
    has_vision: bool = False
    mode: str = "text_only"            # vision | text_only
    matched: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    contradictions: list[str] = field(default_factory=list)
    reply: str = ""
    latency_ms: float = 0.0
    reason: str = ""
    endpoint: str = ""
    model: str = ""
    cached: bool = False
    calibration: str = ""

    def to_dict(self) -> dict:
        return {"probed": self.probed, "has_vision": self.has_vision,
                "mode": self.mode, "matched": self.matched,
                "missing": self.missing, "contradictions": self.contradictions,
                "reply": self.reply[:400], "latency_ms": round(self.latency_ms, 2),
                "reason": self.reason, "endpoint": self.endpoint,
                "model": self.model, "cached": self.cached,
                "calibration": self.calibration}

def judge(reply: str) -> tuple[list[str], list[str], list[str]]:
    """可解释判定：命中 / 缺失 / 矛盾，三者共同决定是否「完全符合所有特征」。"""
    text = (reply or "").strip()
    matched = [k for k in REQUIRED_FEATURES if _PATTERNS[k].search(text)]
    missing = [k for k in REQUIRED_FEATURES if k not in matched]
    contradictions = [k for k, p in _CONTRADICTIONS.items() if p.search(text)]
    if _VISION_ERROR.search(text) and "no_image" not in contradictions:
        contradictions.append("vision_error")
    return matched, missing, contradictions

def _fail(reason: str, endpoint: str, model: str, t0: float,
          reply: str = "", calibration: str = "") -> VisionProbeResult:
    return VisionProbeResult(probed=True, has_vision=False, mode="text_only",
                             reply=reply, latency_ms=(time.monotonic()-t0)*1000,
                             reason=reason, endpoint=endpoint, model=model,
                             calibration=calibration)

class _ProbeCache:
    """按 (endpoint, model) 缓存探测结果，避免每次组装都丢图。"""
    def __init__(self, ttl: float = 600.0) -> None:
        self.ttl = ttl
        self._d: dict[tuple[str, str], tuple[float, VisionProbeResult]] = {}
    def get(self, k: tuple[str, str]) -> Optional[VisionProbeResult]:
        v = self._d.get(k)
        if not v: return None
        ts, r = v
        if self.ttl > 0 and time.monotonic() - ts > self.ttl:
            self._d.pop(k, None); return None
        out = VisionProbeResult(**{**r.to_dict(), "reply": r.reply})
        out.cached = True
        return out
    def put(self, k: tuple[str, str], r: VisionProbeResult) -> None:
        self._d[k] = (time.monotonic(), r)
    def invalidate(self, key: Optional[tuple[str, str]] = None) -> int:
        """仅失效指定 (endpoint, model) 的探测结论，保留其他模型的缓存。"""
        if key is None:
            n = len(self._d); self._d.clear(); return n
        existed = key in self._d
        self._d.pop(key, None)
        return int(existed)
    def keys(self) -> list[tuple[str, str]]: return list(self._d)
    def clear(self) -> None:
        self._d.clear()
    def __len__(self) -> int: return len(self._d)

CACHE = _ProbeCache()

class VisionCapabilityProbe:
    """把校准图发给当前选中的模型，严格判定后返回路由决策。"""
    def __init__(self, base_url: str = "", model: str = "", api_key: str = "",
                 timeout: float = 8.0, question: str = QUESTION,
                 cache: Optional[_ProbeCache] = None,
                 image: Optional[CalibrationImage] = None) -> None:
        self.base_url, self.model, self.api_key = base_url.rstrip("/"), model, api_key
        self.timeout, self.question = timeout, question
        self.cache = cache if cache is not None else CACHE
        self.image = image or make_calibration_image()
        self.stats = {"calls": 0, "cache_hits": 0, "vision": 0, "text_only": 0,
                      "failures": 0}

    @property
    def key(self) -> tuple[str, str]: return (self.base_url, self.model)

    def _payload(self) -> dict:
        return {"model": self.model, "stream": False,
                "messages": [{"role": "user", "content": [
                    {"type": "text", "text": self.question},
                    {"type": "image_url", "image_url": {"url": self.image.to_data_url()}},
                ]}]}

    def _request(self) -> str:
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(self._payload()).encode(),
            headers={"Content-Type": "application/json",
                     **({"Authorization": f"Bearer {self.api_key}"} if self.api_key else {})})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            body = json.load(r)
        return str(body["choices"][0]["message"]["content"])

    def run(self, force: bool = False) -> VisionProbeResult:
        t0 = time.monotonic()
        cal = self.image.describe()
        if not self.base_url or not self.model:
            self.stats["failures"] += 1
            return _fail("no_endpoint_configured", self.base_url, self.model, t0,
                         calibration=cal)
        if not force:
            hit = self.cache.get(self.key)
            if hit is not None:
                self.stats["cache_hits"] += 1
                self.stats["vision" if hit.has_vision else "text_only"] += 1
                return hit
        self.stats["calls"] += 1
        try:
            reply = self._request()
        except Exception as ex:
            diag.record("vision_capability.request", ex)
            self.stats["failures"] += 1
            r = _fail(f"request_failed:{type(ex).__name__}", self.base_url,
                      self.model, t0, calibration=cal)
            self.cache.put(self.key, r); self.stats["text_only"] += 1
            return r
        matched, missing, contradictions = judge(reply)
        ok = not missing and not contradictions and bool(reply.strip())
        r = VisionProbeResult(
            probed=True, has_vision=ok, mode="vision" if ok else "text_only",
            matched=matched, missing=missing, contradictions=contradictions,
            reply=reply, latency_ms=(time.monotonic()-t0)*1000,
            reason=("all_features_matched" if ok else
                    ("contradictory_or_incomplete: missing=" + ",".join(missing) +
                     " contradictions=" + ",".join(contradictions))),
            endpoint=self.base_url, model=self.model, calibration=cal)
        self.cache.put(self.key, r)
        self.stats["vision" if ok else "text_only"] += 1
        return r

def probe_from_config(config: Any = None, force: bool = False) -> VisionProbeResult:
    """从 CuaConfig 选用当前模型（planner 的 base_url/model）做探测。"""
    if config is None:
        from .config import CuaConfig
        config = CuaConfig.load()
    base = getattr(config, "base_url", "") or ""
    model = getattr(config, "model", "") or ""
    if not base:
        base = "http://127.0.0.1:11434/v1" if getattr(config, "planner", "") == "ollama" \
               else "https://api.openai.com/v1"
    return VisionCapabilityProbe(
        base, model, getattr(config, "api_key", ""),
        timeout=getattr(config, "vision_probe_timeout", 8.0),
        question=getattr(config, "vision_probe_question", QUESTION),
        cache=CACHE if getattr(config, "vision_probe_cache", True) else _ProbeCache(0.0),
    ).run(force=force)
