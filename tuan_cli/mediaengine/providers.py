"""独立媒体生成供应商目录 (与 63 家 LLM provider 完全分开)。

设计要点:
  * ``tuan_cli.models.provider_catalog`` 是**语言模型**供应商目录, 本模块不读取、
    不修改、不混入它; 生成类任务在这里单开一层。
  * 供应商声明的是**后端能力**而非模型权重: 自研本地参考后端、自研本地权重
    后端接入位、自研 HTTP 协议自托管端点。没有任何 ComfyUI 桥接条目。
  * ``offline`` 优先: 离线模式只返回 ``offline_ok`` 的供应商; 无可用项抛错
    (fail-closed), 绝不静默回落到未配置端点。
  * 能力以 task 字符串声明 (t2i / i2i / t2v / i2v / v2v / interpolate /
    upscale / audio), 提交前可机器校验, 避免「宣称支持但执行时才发现」。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .types import BackendError

TASKS: Tuple[str, ...] = ("t2i", "i2i", "t2v", "i2v", "v2v",
                          "interpolate", "upscale", "audio")
KINDS: Tuple[str, ...] = ("image", "video")


@dataclass(frozen=True)
class MediaProvider:
    """一个媒体生成供应商/后端接入位。"""
    name: str
    label: str
    kind: str                       # image | video | both
    backend: str                    # 自研后端标识
    capabilities: Tuple[str, ...] = ()
    offline_ok: bool = True
    requires_config: bool = False
    base_url: str = ""
    api_key_env: str = ""
    cost_hint: str = "本地 / 无额外费用"
    models: Tuple[str, ...] = ()
    description: str = ""
    native_weights: bool = False
    available: bool = True

    def has(self, task: str) -> bool:
        return task in self.capabilities

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "label": self.label, "kind": self.kind,
                "backend": self.backend, "capabilities": list(self.capabilities),
                "offline_ok": self.offline_ok, "requires_config": self.requires_config,
                "base_url": self.base_url, "api_key_env": self.api_key_env,
                "cost_hint": self.cost_hint, "models": list(self.models),
                "native_weights": self.native_weights,
                "available": self.available,
                "description": self.description}


class ProviderRegistry:
    """媒体供应商注册表 (可选配置注入, 不落盘密钥)。"""
    def __init__(self) -> None:
        self._items: Dict[str, MediaProvider] = {}
        self._config: Dict[str, str] = {}

    def configure(self, name: str, *, base_url: str = "", api_key: str = "") -> None:
        """注入运行时配置; 密钥只在内存, 不写入配置目录或 URL。"""
        p = self.get(name)
        if p is None:
            raise BackendError("未注册的媒体供应商: " + name)
        if base_url:
            self._config[name + ".base_url"] = base_url
        if api_key:
            self._config[name + ".api_key"] = api_key

    def is_ready(self, p: MediaProvider) -> bool:
        if not p.requires_config:
            return True
        return (bool(self._config.get(p.name + ".base_url") or p.base_url)
                and (not p.api_key_env or bool(self._config.get(p.name + ".api_key"))))

    def register(self, *items: MediaProvider) -> None:
        for p in items:
            if p.kind not in KINDS + ("both",):
                raise BackendError("未知供应商种类: " + p.kind)
            bad = [t for t in p.capabilities if t not in TASKS]
            if bad:
                raise BackendError("未知任务能力: %s" % bad)
            if p.name in self._items:
                raise BackendError("供应商重名: " + p.name)
            self._items[p.name] = p

    def get(self, name: str) -> Optional[MediaProvider]:
        return self._items.get(name)

    def list(self, *, kind: str = "", task: str = "",
             offline_only: bool = False) -> List[MediaProvider]:
        out: List[MediaProvider] = []
        for p in self._items.values():
            if kind and p.kind not in (kind, "both"):
                continue
            if task and not p.has(task):
                continue
            if offline_only and not p.offline_ok:
                continue
            out.append(p)
        return sorted(out, key=lambda x: x.name)

    def select(self, task: str, *, offline: bool = False,
               preferred: str = "") -> MediaProvider:
        """为任务挑一个可用供应商; 无可用项 fail-closed 抛错。"""
        if task not in TASKS:
            raise BackendError("未知任务: " + task)
        if preferred:
            p = self.get(preferred)
            if p is None:
                raise BackendError("未注册的媒体供应商: " + preferred)
            if offline and not p.offline_ok:
                raise BackendError("供应商 %s 不支持离线" % preferred)
            if not p.has(task):
                raise BackendError("供应商 %s 不支持 %s" % (preferred, task))
            if not p.available:
                raise BackendError("供应商 %s 是未注册实现的接入位 (fail-closed)" % preferred)
            if not self.is_ready(p):
                raise BackendError("供应商 %s 未配置 (fail-closed)" % preferred)
            return p
        for p in self.list(task=task, offline_only=offline):
            if not p.available:
                continue
            if self.is_ready(p):
                return p
        raise BackendError("没有可用于 %s 的媒体供应商%s (fail-closed)" %
                           (task, " [离线模式]" if offline else ""))

    def catalog(self) -> List[Dict[str, Any]]:
        return [p.to_dict() for p in self.list()]

    def task_matrix(self) -> Dict[str, List[str]]:
        return {t: [p.name for p in self.list(task=t)] for t in TASKS}


def default_providers() -> ProviderRegistry:
    """内置媒体供应商目录 (自研后端, 无 ComfyUI 桥接条目)。"""
    r = ProviderRegistry()
    r.register(
        MediaProvider(
            name="local-reference", label="本地参考后端 (自研)", kind="both",
            backend="mediaengine.ReferenceBackend",
            capabilities=("t2i", "i2i", "t2v", "i2v", "v2v", "interpolate", "upscale"),
            offline_ok=True, requires_config=False,
            models=("reference-diffusion", "reference-video"),
            description="确定性 stdlib 合成后端, 真实产帧落盘, 离线可跑; 非扩散权重推理"),
        MediaProvider(
            name="local-native", label="本地权重后端接入位 (自研)", kind="both",
            backend="mediaengine.InferenceBackend",
            capabilities=("t2i", "i2i", "t2v", "i2v", "v2v", "interpolate",
                          "upscale", "audio"),
            offline_ok=True, requires_config=False, native_weights=True,
            available=False, models=(), description="真实权重推理的可插拔协议; 未注册实现时节点 fail-closed"),
        MediaProvider(
            name="selfhost-image", label="自托管图片端点 (自研协议)", kind="image",
            backend="mediaengine.HttpBackend",
            capabilities=("t2i", "i2i", "upscale"),
            offline_ok=False, requires_config=True,
            api_key_env="TUAN_MEDIA_IMAGE_KEY", cost_hint="自托管算力",
            description="需显式 configure(base_url, api_key); 非 ComfyUI 端口, 非远端扩散 API 包装"),
        MediaProvider(
            name="selfhost-video", label="自托管视频端点 (自研协议)", kind="video",
            backend="mediaengine.HttpBackend",
            capabilities=("t2v", "i2v", "v2v", "interpolate"),
            offline_ok=False, requires_config=True,
            api_key_env="TUAN_MEDIA_VIDEO_KEY", cost_hint="自托管算力",
            description="需显式 configure(base_url, api_key); 非 ComfyUI 端口"),
    )
    return r
