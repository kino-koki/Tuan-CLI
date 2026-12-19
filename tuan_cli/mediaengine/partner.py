"""合作节点 (API partner nodes) 的可插拔后端协议 + 本地确定性适配器。

对标 ComfyUI 的 API partner nodes 分区 (图像/视频/编辑/口型/音效/LLM 等),
但**实现完全自有**:
  * ``PartnerBackend``: 8 类能力的抽象协议, 注册真实云端/自托管端点即可替换
  * ``LocalPartnerAdapter``: 默认适配器, 用本引擎的真数学/PCM/像素能力产出
    确定性结果, 明确标注 ``source="local-deterministic"``, 不冒充外部 API 调用
  * ``PartnerRegistry``: 注册 / 切换 / 注销; 无后端时抛 BackendError (fail-closed)

诚实边界: 本地适配器让工作流链路可以完整跑通并产出真实文件, 但不是
Bria / ElevenLabs / OmniHuman / 云 LLM 的服务调用。
"""
from __future__ import annotations

import hashlib
import threading
from abc import ABC, abstractmethod
from typing import Any, Dict, List

from . import audio_codec, diffusion, pixels
from .pixels import Frame
from .types import BackendError


class PartnerBackend(ABC):
    """合作节点后端协议 (自研, 与任何外部服务 SDK 无关)。"""
    name = "abstract"

    @abstractmethod
    def text_to_image(self, prompt: str, *, size: str = "1K",
                      quality: str = "standard") -> Frame: ...

    @abstractmethod
    def text_to_video(self, prompt: str, *, duration: float = 5.0,
                      resolution: str = "1080p") -> List[Frame]: ...

    @abstractmethod
    def image_edit(self, image: Frame, prompt: str) -> Frame: ...

    @abstractmethod
    def talking_avatar(self, image: Frame, duration: float) -> List[Frame]: ...

    @abstractmethod
    def video_remix(self, frames: List[Frame], image: Frame) -> List[Frame]: ...

    @abstractmethod
    def llm_text(self, prompt: str, model: str) -> str: ...

    @abstractmethod
    def upscale_exact(self, image: Frame, factor: int) -> Frame: ...

    @abstractmethod
    def sound_effects(self, text: str, duration: float) -> audio_codec.PCMAudio: ...

    def describe(self) -> Dict[str, Any]:
        return {"name": self.name, "local": False, "caps": [
            "text_to_image", "text_to_video", "image_edit", "talking_avatar",
            "video_remix", "llm_text", "upscale_exact", "sound_effects"]}


def _seed(text: str) -> int:
    return int(hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:8], 16)


class LocalPartnerAdapter(PartnerBackend):
    """默认本地适配器: 所有输出由 prompt/seed 确定性生成, 真像素/真帧/真 PCM。"""
    name = "local-deterministic"

    def describe(self) -> Dict[str, Any]:
        d = super().describe()
        d["local"] = True
        d["source"] = "local-deterministic"
        d["note"] = "本地确定性适配器, 不是外部 API 调用"
        return d

    def text_to_image(self, prompt: str, *, size: str = "1K",
                      quality: str = "standard") -> Frame:
        side = {"1K": 64, "2K": 96, "4K": 128}.get(size, 64)
        steps = 8 if quality == "standard" else 16
        g, _ = diffusion.guided_denoise(width=side, height=side, seed=_seed(prompt),
                                        positive=prompt, steps=steps, cfg=7.0)
        gw = max(8, min(96, side // 8)); gh = gw
        return diffusion.grid_to_frame(g, gw, gh, side, side, prompt=prompt)

    def text_to_video(self, prompt: str, *, duration: float = 5.0,
                      resolution: str = "1080p") -> List[Frame]:
        n = max(2, min(16, int(duration * 2)))
        side = 48
        out: List[Frame] = []
        for i in range(n):
            g, _ = diffusion.guided_denoise(
                width=side, height=side, seed=_seed(prompt) + i,
                positive=prompt + "|frame:%d" % i, steps=3, cfg=7.0)
            gw = max(8, min(96, side // 8))
            out.append(diffusion.grid_to_frame(g, gw, gw, side, side,
                                               seed=i, prompt=prompt))
        return out

    def image_edit(self, image: Frame, prompt: str) -> Frame:
        g, _ = diffusion.guided_denoise(width=image.width, height=image.height,
                                        seed=_seed(prompt), positive=prompt,
                                        steps=4, cfg=7.0)
        gw = max(8, min(96, image.width // 8)); gh = max(8, min(96, image.height // 8))
        d = diffusion.grid_to_frame(g, gw, gh, image.width, image.height, prompt=prompt)
        return pixels.blend(image, d, 0.45)

    def talking_avatar(self, image: Frame, duration: float) -> List[Frame]:
        n = max(2, min(12, int(duration * 2)))
        out: List[Frame] = []
        for i in range(n):
            shifted = pixels.blend(image, pixels.synth_frame(
                image.width, image.height, seed=i, phase=i / max(1, n),
                prompt="avatar", style="video"), 0.12 + 0.08 * (i % 3))
            out.append(pixels.resize(shifted, image.width, image.height))
        return out

    def video_remix(self, frames: List[Frame], image: Frame) -> List[Frame]:
        if not frames:
            return []
        ref = pixels.resize(image, frames[0].width, frames[0].height)
        return [pixels.blend(f, ref, 0.3) for f in frames]

    def llm_text(self, prompt: str, model: str) -> str:
        # 结构化回显而非伪造模型生成: 明确标注为本地适配器响应
        return "[local-deterministic|%s] %s" % (model, prompt[:256])

    def upscale_exact(self, image: Frame, factor: int) -> Frame:
        f = max(1, min(4, int(factor)))
        return pixels.resize(image, image.width * f, image.height * f)

    def sound_effects(self, text: str, duration: float) -> audio_codec.PCMAudio:
        return audio_codec.synth_pcm(duration=min(10.0, max(0.1, duration)),
                                     sample_rate=16000, seed=_seed(text),
                                     text=text, mood="sfx")


class PartnerRegistry:
    """合作节点后端注册表 (线程安全, 注销后 fail-closed)。"""
    def __init__(self) -> None:
        self._backends: Dict[str, PartnerBackend] = {}
        self._active = ""
        self._lock = threading.RLock()
        self.register(LocalPartnerAdapter(), activate=True)

    def register(self, backend: PartnerBackend, *, activate: bool = False) -> Dict[str, Any]:
        if not isinstance(backend, PartnerBackend):
            raise BackendError("合作后端必须实现 PartnerBackend 协议")
        with self._lock:
            self._backends[backend.name] = backend
            if activate or not self._active:
                self._active = backend.name
        return backend.describe()

    def unregister(self, name: str) -> bool:
        with self._lock:
            had = self._backends.pop(name, None) is not None
            if had and self._active == name:
                self._active = ""
            return had

    def activate(self, name: str) -> Dict[str, Any]:
        with self._lock:
            if name not in self._backends:
                raise BackendError("未注册合作后端: " + name)
            self._active = name
            return self._backends[name].describe()

    def current(self) -> PartnerBackend:
        with self._lock:
            b = self._backends.get(self._active)
        if b is None:
            raise BackendError("需本地权重后端 (未注册合作节点后端 / API 端点)")
        return b

    def list(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [b.describe() for b in self._backends.values()]

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {"registered": list(self._backends), "active": self._active,
                    "count": len(self._backends)}
