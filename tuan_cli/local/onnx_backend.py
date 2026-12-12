# -*- coding: utf-8 -*-
"""ONNX 扩散推理内核 —— 自研 ComfyUI 式本地后端。

## 这是什么

ComfyUI 的后端核心是 "把 checkpoint 拆成 CLIP/UNet/VAE, 用采样器循环去噪,
再 VAE 解码"。本模块用 **ONNX Runtime** 独立实现同一套流程, 不调用 ComfyUI:

  * **模型清单** (``ModelManifest``): 一个 JSON 描述 text_encoder / unet /
    vae_decoder / vae_encoder / tokenizer / latent 格式 / 预测类型;
  * **文本编码**: CLIP tokenizer (transformers) 或内置 SimpleTokenizer;
  * **去噪**: 调 UNet ONNX, 把 epsilon / v_prediction / flow 统一转成 x0;
  * **采样**: 复用 :mod:`tuan_cli.local.samplers` 的 Euler/DDIM/DPM++ 等;
  * **VAE**: 解码 latent → PIL, 编码 PIL → latent (图生图/局部重绘);
  * **发现**: 扫描目录里的清单/标准三件套 ONNX 文件。

## 模型清单格式 (tuan-onnx-diffusion/v1)

```json
{
  "format": "tuan-onnx-diffusion/v1",
  "name": "my-sd15",
  "latent_format": "sd15",
  "prediction_type": "epsilon",
  "timestep_mode": "sigma",
  "components": {
    "text_encoder": "text_encoder.onnx",
    "unet": "unet.onnx",
    "vae_decoder": "vae_decoder.onnx",
    "vae_encoder": "vae_encoder.onnx"
  },
  "tokenizer": {"type": "clip", "path": "tokenizer"},
  "defaults": {"width": 512, "height": 512, "steps": 20, "cfg": 7.0,
               "sampler": "euler", "scheduler": "normal"},
  "sigma": {"min": 0.0292, "max": 14.6146, "shift": 0.0}
}
```

``timestep_mode``:
  * ``sigma``  —— UNet 直接吃 sigma (float);
  * ``index``  —— UNet 吃 timestep 索引, 按 ``sigma/sigma_max*999`` 映射;
  * ``zero``   —— 固定 0 (仅供极小测试模型)。

## 诚实边界

  * 本模块只支持**已导出为 ONNX** 的模型; 标准 ``.safetensors`` checkpoint
    需要先转 ONNX (后续版本会提供 PyTorch 原生加载器);
  * ONNX 文本编码器只输出最终 hidden state 时, ``clip_skip > 1`` 无法生效,
    会明确报错而不是静默忽略;
  * 缺 ORT/模型文件/tokenizer 一律 :class:`LocalBackendError` (fail-closed)。
"""

from __future__ import annotations

import json
import os
import re
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from .conditions import Conditioning
from .latent_formats import LatentFormat, detect_latent_format, get_latent_format
from .model_management import (
    LocalBackendError,
    default_ort_providers,
    make_session_options,
    require_numpy,
    require_pillow,
    soft_empty_cache,
)
from .samplers import cfg_model_fn, get_sigmas, sample

__all__ = [
    "ModelManifest",
    "OnnxDiffusionModel",
    "SimpleTokenizer",
    "load_manifest",
    "discover_models",
    "default_model_dirs",
]

_MANIFEST_NAMES = ("tuan_model.json", "manifest.json", "model_index.json")
_REQUIRED_COMPONENTS = ("text_encoder", "unet", "vae_decoder")


def _is_conding(value: Any) -> bool:
    """``value`` 是否为 ``Conditioning`` 容器 (而非裸张量)。"""
    return isinstance(value, Conditioning)


# ---------------------------------------------------------------------------
# 清单
# ---------------------------------------------------------------------------

@dataclass
class ModelManifest:
    """一个本地扩散模型的组件清单 (路径均已解析为绝对路径)。"""

    name: str
    root: Path
    text_encoder: Path
    unet: Path
    vae_decoder: Path
    vae_encoder: Optional[Path] = None
    tokenizer_path: Optional[Path] = None
    tokenizer_type: str = "clip"
    vocab_size: int = 49408
    max_length: int = 77
    latent_format: str = "sd15"
    prediction_type: str = "epsilon"
    timestep_mode: str = "sigma"
    timestep_max: int = 999
    clip_skip: int = 1
    sigma_min: float = 0.0292
    sigma_max: float = 14.6146
    shift: float = 0.0
    defaults: Dict[str, Any] = field(default_factory=dict)
    source: str = ""
    format: str = "tuan-onnx-diffusion/v1"

    # -- 派生属性 --------------------------------------------------------

    @property
    def latent(self) -> LatentFormat:
        return get_latent_format(self.latent_format)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "root": str(self.root),
            "format": self.format,
            "source": self.source,
            "components": {
                "text_encoder": str(self.text_encoder),
                "unet": str(self.unet),
                "vae_decoder": str(self.vae_decoder),
                "vae_encoder": str(self.vae_encoder) if self.vae_encoder else "",
            },
            "tokenizer": {"type": self.tokenizer_type,
                          "path": str(self.tokenizer_path) if self.tokenizer_path else ""},
            "latent_format": self.latent_format,
            "prediction_type": self.prediction_type,
            "timestep_mode": self.timestep_mode,
            "clip_skip": self.clip_skip,
            "sigma": {"min": self.sigma_min, "max": self.sigma_max,
                      "shift": self.shift},
            "defaults": dict(self.defaults),
        }

    def summary(self) -> Dict[str, Any]:
        """轻量摘要 (供 /api/local/models 列表, 不含大字段)。"""
        return {
            "name": self.name,
            "path": self.source,
            "format": self.format,
            "backend": "torchscript" if "torchscript" in self.format else "onnx",
            "latent_format": self.latent_format,
            "prediction_type": self.prediction_type,
            "has_vae_encoder": bool(self.vae_encoder),
            "defaults": dict(self.defaults),
        }


def _as_path(value: Any, root: Path) -> Optional[Path]:
    if value in (None, "", {}):
        return None
    if isinstance(value, dict):
        value = value.get("path") or value.get("file")
    if not value:
        return None
    p = Path(str(value))
    return (p if p.is_absolute() else root / p).resolve()


def _component_path(data: Dict[str, Any], key: str, root: Path) -> Optional[Path]:
    raw_comps = data.get("components")
    comps: Dict[str, Any] = raw_comps if isinstance(raw_comps, dict) else {}
    return _as_path(comps.get(key, data.get(key)), root)


def load_manifest(source: Any, *, check_files: bool = True) -> ModelManifest:
    """从 dict / JSON 文件 / 目录加载模型清单; 缺组件/文件 fail-closed。"""
    if isinstance(source, ModelManifest):
        return source
    source_path: Optional[Path] = None
    if isinstance(source, dict):
        data = dict(source)
        root = Path(str(data.get("root") or ".")).resolve()
    else:
        p = Path(str(source))
        if p.is_dir():
            source_path = next((p / n for n in _MANIFEST_NAMES if (p / n).is_file()), None)
            if source_path is None:
                # 目录里没有清单 → 尝试按标准三件套自动生成
                auto = _auto_manifest_from_dir(p)
                if auto is None:
                    raise LocalBackendError(
                        f"目录 {p} 下没有 {', '.join(_MANIFEST_NAMES)} 或标准 ONNX 三件套")
                return auto
            p = source_path
        if not p.is_file():
            raise LocalBackendError(f"模型清单不存在: {p}")
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise LocalBackendError(f"模型清单读取/解析失败: {p}: {exc}") from exc
        if not isinstance(data, dict):
            raise LocalBackendError(f"模型清单必须是 JSON 对象: {p}")
        source_path = p
        root = p.parent.resolve()

    comps = {k: _component_path(data, k, root) for k in
             ("text_encoder", "unet", "vae_decoder", "vae_encoder")}
    missing = [k for k in _REQUIRED_COMPONENTS if comps.get(k) is None]
    if missing:
        raise LocalBackendError(
            f"模型清单缺组件 {missing} (需要 text_encoder/unet/vae_decoder)")
    if check_files:
        for key in _REQUIRED_COMPONENTS:
            path = comps.get(key)
            if path is not None and not path.is_file():
                raise LocalBackendError(f"模型组件 {key} 文件不存在: {path}")

    tok_raw = data.get("tokenizer")
    tok_type = "clip"
    tok_path: Optional[Path] = None
    vocab_size = 49408
    max_length = 77
    if isinstance(tok_raw, dict):
        tok_type = str(tok_raw.get("type") or "clip").lower()
        tok_path = _as_path(tok_raw.get("path"), root)
        vocab_size = int(tok_raw.get("vocab_size") or vocab_size)
        max_length = int(tok_raw.get("max_length") or max_length)
    elif isinstance(tok_raw, str):
        tok_path = _as_path(tok_raw, root)
    if tok_path is None:
        for cand in ("tokenizer", "tokenizer.json", "vocab.json"):
            c = root / cand
            if c.exists():
                tok_path = c.resolve()
                break
    if tok_path is not None and tok_path.is_file() and tok_path.suffix == ".json":
        # 单文件 tokenizer.json → 用其所在目录交给 transformers
        tok_path = tok_path.parent

    latent_name = str(data.get("latent_format") or "")
    if not latent_name:
        channels = int(data.get("channels") or 4)
        vae_scale = float(data.get("vae_scale") or 0.0)
        latent_name = detect_latent_format(channels, vae_scale or None).name

    raw_sigma = data.get("sigma")
    sigma: Dict[str, Any] = raw_sigma if isinstance(raw_sigma, dict) else {}
    raw_defaults = data.get("defaults")
    defaults: Dict[str, Any] = raw_defaults if isinstance(raw_defaults, dict) else {}
    manifest = ModelManifest(
        name=str(data.get("name") or root.name or "local-model"),
        root=root,
        text_encoder=comps["text_encoder"],  # type: ignore[arg-type]
        unet=comps["unet"],                  # type: ignore[arg-type]
        vae_decoder=comps["vae_decoder"],    # type: ignore[arg-type]
        vae_encoder=comps.get("vae_encoder"),
        tokenizer_path=tok_path,
        tokenizer_type=tok_type,
        vocab_size=vocab_size,
        max_length=max_length,
        latent_format=latent_name,
        prediction_type=str(data.get("prediction_type") or "epsilon").lower(),
        timestep_mode=str(data.get("timestep_mode") or "sigma").lower(),
        timestep_max=int(data.get("timestep_max") or 999),
        clip_skip=max(1, int(data.get("clip_skip") or 1)),
        sigma_min=float(sigma.get("min") or data.get("sigma_min") or 0.0292),
        sigma_max=float(sigma.get("max") or data.get("sigma_max") or 14.6146),
        shift=float(sigma.get("shift") or data.get("shift") or 0.0),
        defaults={k: v for k, v in defaults.items()},
        source=str(source_path or ""),
        format=str(data.get("format") or "tuan-onnx-diffusion/v1"),
    )
    # 校验预测类型/时间步模式 (未知值 fail-closed, 不静默按 epsilon 跑)
    if manifest.prediction_type not in ("epsilon", "v_prediction", "v", "flow", "sample"):
        raise LocalBackendError(
            f"未知 prediction_type: {manifest.prediction_type!r} "
            f"(可用: epsilon/v_prediction/flow/sample)")
    if manifest.timestep_mode not in ("sigma", "index", "zero"):
        raise LocalBackendError(
            f"未知 timestep_mode: {manifest.timestep_mode!r} (可用: sigma/index/zero)")
    return manifest


#: 初始化清单时各组件的候选文件名 (ONNX 与 TorchScript)。
_COMPONENT_CANDIDATES: Dict[str, tuple[str, ...]] = {
    "text_encoder": ("text_encoder.onnx", "clip.onnx", "text_encoder.pt", "clip.pt"),
    "unet": ("unet.onnx", "diffusion_model.onnx", "unet.pt"),
    "vae_decoder": ("vae_decoder.onnx", "vae.onnx", "vae_decoder.pt"),
    "vae_encoder": ("vae_encoder.onnx", "vae_encoder.pt"),
}


def init_manifest(directory: Any, *, name: str = "", force: bool = False,
                  latent_format: str = "sd15", prediction_type: str = "epsilon",
                  timestep_mode: str = "sigma") -> Dict[str, Any]:
    """扫描目录里的标准组件并生成 ``tuan_model.json`` (ONNX 或 TorchScript)。

    这是给用户的"一键接入"入口: 把 ``text_encoder`` / ``unet`` / ``vae_decoder``
    (可选 ``vae_encoder``) 放进目录, 调用本函数即可得到可用清单。
    ``force=False`` 时已存在清单会 fail-closed, 避免误覆盖。
    """
    root = Path(str(directory)).expanduser().resolve()
    if not root.is_dir():
        raise LocalBackendError(f"模型目录不存在: {root}")
    manifest_path = root / "tuan_model.json"
    if manifest_path.exists() and not force:
        raise LocalBackendError(
            f"清单已存在: {manifest_path} (force=true 才覆盖)")
    found: Dict[str, str] = {}
    for key, candidates in _COMPONENT_CANDIDATES.items():
        for fname in candidates:
            path = root / fname
            if path.is_file():
                found[key] = fname
                break
    missing = [k for k in _REQUIRED_COMPONENTS if k not in found]
    if missing:
        raise LocalBackendError(
            f"目录缺组件 {missing}; 需要 {_REQUIRED_COMPONENTS} 对应的文件 "
            f"(候选: { {k: _COMPONENT_CANDIDATES[k] for k in missing} })")
    exts = {Path(v).suffix.lower() for v in found.values()}
    fmt = ("tuan-torchscript-diffusion/v1" if exts <= {".pt", ".pth"}
           else "tuan-onnx-diffusion/v1")
    tokenizer: Dict[str, Any]
    if (root / "tokenizer").is_dir() or (root / "vocab.json").is_file()             or (root / "tokenizer.json").is_file():
        tokenizer = {"type": "clip", "path": "tokenizer"}
    else:
        tokenizer = {"type": "simple", "vocab_size": 49408, "max_length": 77}
    data: Dict[str, Any] = {
        "format": fmt,
        "name": name or root.name,
        "latent_format": latent_format,
        "prediction_type": prediction_type,
        "timestep_mode": timestep_mode,
        "components": found,
        "tokenizer": tokenizer,
        "defaults": {"width": 512, "height": 512, "steps": 20, "cfg": 7.0,
                     "sampler": "euler", "scheduler": "normal"},
        "sigma": {"min": 0.0292, "max": 14.6146, "shift": 0.0},
    }
    try:
        manifest_path.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                 encoding="utf-8")
    except OSError as exc:
        raise LocalBackendError(f"写入清单失败: {manifest_path}: {exc}") from exc
    m = load_manifest(manifest_path)
    return m.to_dict()


def _auto_manifest_from_dir(root: Path) -> Optional[ModelManifest]:
    """标准三件套目录 (unet.onnx / vae_decoder.onnx / text_encoder.onnx) 自动清单。"""
    names = {
        "text_encoder": ("text_encoder.onnx", "clip.onnx"),
        "unet": ("unet.onnx", "diffusion_model.onnx"),
        "vae_decoder": ("vae_decoder.onnx", "vae.onnx"),
        "vae_encoder": ("vae_encoder.onnx",),
    }
    found: Dict[str, Path] = {}
    for key, candidates in names.items():
        for name in candidates:
            p = root / name
            if p.is_file():
                found[key] = p.resolve()
                break
    if not all(k in found for k in _REQUIRED_COMPONENTS):
        return None
    data: Dict[str, Any] = {
        "format": "tuan-onnx-diffusion/v1",
        "name": root.name,
        "latent_format": "sd15",
        "components": {k: str(v) for k, v in found.items()},
    }
    return load_manifest(data)


# ---------------------------------------------------------------------------
# 模型目录发现
# ---------------------------------------------------------------------------

def default_model_dirs(workspace: Optional[str] = None) -> List[Path]:
    """默认模型目录: 环境变量 > workspace/models > 用户目录。"""
    dirs: List[Path] = []
    raw = os.environ.get("TUAN_MODEL_DIR", "").strip()
    if raw:
        for part in re.split(r"[;:]", raw):
            if part.strip():
                dirs.append(Path(part.strip()).expanduser())
    if workspace:
        dirs.append(Path(workspace) / "models")
    dirs += [Path.home() / ".tuan" / "models",
             Path.home() / ".cache" / "tuan" / "models",
             Path.cwd() / "models"]
    out: List[Path] = []
    seen = set()
    for d in dirs:
        try:
            key = str(d.resolve())
        except OSError:
            continue
        if key not in seen:
            seen.add(key)
            out.append(d)
    return out


def discover_models(dirs: Optional[Iterable[str]] = None, *,
                    workspace: Optional[str] = None,
                    max_depth: int = 2) -> List[Dict[str, Any]]:
    """扫描目录里的模型清单, 返回摘要列表 (坏清单跳过, 不抛)。

    支持两种布局:
      1. 目录里有 ``tuan_model.json`` / ``manifest.json``;
      2. 目录里直接放 ``unet.onnx`` + ``vae_decoder.onnx`` + ``text_encoder.onnx``。
    """
    roots = [Path(d).expanduser() for d in dirs] if dirs else default_model_dirs(workspace)
    found: List[Dict[str, Any]] = []
    seen = set()
    for root in roots:
        if not root.is_dir():
            continue
        for manifest_path in _iter_manifest_files(root, max_depth=max_depth):
            try:
                m = load_manifest(manifest_path)
            except LocalBackendError:
                continue
            key = str(m.source or m.root)
            if key in seen:
                continue
            seen.add(key)
            item = m.summary()
            item["source"] = str(manifest_path)
            found.append(item)
        # 标准三件套目录
        try:
            auto = _auto_manifest_from_dir(root)
        except LocalBackendError:
            auto = None
        if auto is not None:
            key = str(auto.root)
            if key not in seen:
                seen.add(key)
                item = auto.summary()
                item["source"] = str(auto.root)
                found.append(item)
    found.sort(key=lambda x: str(x.get("name") or ""))
    return found


def _iter_manifest_files(root: Path, max_depth: int) -> Iterable[Path]:
    root = root.resolve()
    for cur, dirnames, filenames in os.walk(root):
        cur_path = Path(cur)
        try:
            depth = len(cur_path.relative_to(root).parts)
        except ValueError:
            continue
        if depth > max_depth:
            dirnames[:] = []
            continue
        for name in filenames:
            if name in _MANIFEST_NAMES:
                yield cur_path / name


# ---------------------------------------------------------------------------
# Tokenizer
# ---------------------------------------------------------------------------

class SimpleTokenizer:
    """零依赖 tokenizer (测试/极小模型用): 稳定 hash → id, 固定长度。"""

    def __init__(self, vocab_size: int = 49408, max_length: int = 77) -> None:
        self.vocab_size = max(8, int(vocab_size))
        self.max_length = max(2, int(max_length))
        self.bos = min(49406, self.vocab_size - 2)
        self.eos = min(49407, self.vocab_size - 1)

    def _ids(self, text: str) -> List[int]:
        tokens = re.findall(r"[a-z0-9]+|[^\sa-z0-9]", str(text).lower())
        ids = [self.bos]
        for tok in tokens:
            # zlib.crc32 跨进程稳定 (Python hash 有随机盐, 不能用)
            h = zlib.crc32(tok.encode("utf-8")) % max(1, self.vocab_size - 4)
            ids.append(int(h) + 3)
        ids.append(self.eos)
        return ids[: self.max_length]

    def __call__(self, text: str) -> Any:
        np = require_numpy()
        ids = self._ids(text)
        if len(ids) < self.max_length:
            ids += [self.eos] * (self.max_length - len(ids))
        return np.asarray([ids], dtype=np.int64)


class ClipTokenizer:
    """transformers CLIPTokenizer 包装 (真实模型用)。"""

    def __init__(self, path: Path, max_length: int = 77) -> None:
        try:
            from transformers import CLIPTokenizer
        except ImportError as exc:  # pragma: no cover - 环境相关
            raise LocalBackendError(
                "CLIP tokenizer 需要 transformers (pip install transformers)") from exc
        try:
            self._tok = CLIPTokenizer.from_pretrained(str(path))
        except Exception as exc:  # noqa: BLE001
            raise LocalBackendError(
                f"加载 CLIP tokenizer 失败: {path}: {exc}") from exc
        self.max_length = max_length

    def __call__(self, text: str) -> Any:
        np = require_numpy()
        enc = self._tok(str(text or ""), padding="max_length",
                        max_length=self.max_length, truncation=True,
                        return_tensors="np")
        return np.asarray(enc["input_ids"], dtype=np.int64)


def _load_tokenizer(manifest: ModelManifest) -> Callable[[str], Any]:
    if manifest.tokenizer_type == "simple":
        return SimpleTokenizer(manifest.vocab_size, manifest.max_length)
    if manifest.tokenizer_path is None:
        raise LocalBackendError(
            "模型清单缺 tokenizer (type=clip 时需要 tokenizer 目录; "
            "或设 tokenizer.type=simple)")
    return ClipTokenizer(manifest.tokenizer_path, manifest.max_length)


# ---------------------------------------------------------------------------
# ONNX 模型
# ---------------------------------------------------------------------------

def _pick_input(session: Any, candidates: Iterable[str], fallback_index: int) -> str:
    """按候选名匹配 ONNX 输入; 匹配不到时按位置兜底。"""
    inputs = list(session.get_inputs())
    names = [i.name.lower() for i in inputs]
    for cand in candidates:
        if cand.lower() in names:
            return str(inputs[names.index(cand.lower())].name)
    if fallback_index < len(inputs):
        return str(inputs[fallback_index].name)
    raise LocalBackendError(
        f"ONNX 模型输入不足: 期望包含 {list(candidates)}, 实际 {names}")


def _pick_output(session: Any, candidates: Iterable[str]) -> int:
    outputs = list(session.get_outputs())
    names = [o.name.lower() for o in outputs]
    for cand in candidates:
        if cand.lower() in names:
            return names.index(cand.lower())
    return 0


class OnnxDiffusionModel:
    """一个已加载的 ONNX 扩散模型 (CLIP + UNet + VAE)。"""

    def __init__(self, manifest: ModelManifest, *,
                 providers: Optional[Iterable[str]] = None,
                 threads: Optional[int] = None) -> None:
        self.manifest = manifest
        self._providers = list(providers) if providers else default_ort_providers()
        self._threads = threads
        self._sessions: Dict[str, Any] = {}
        self._tokenizer: Optional[Callable[[str], Any]] = None
        self._latent = manifest.latent
        self._unet_names: Optional[Tuple[str, str, str]] = None

    # -- ORT 会话 --------------------------------------------------------

    def _session(self, path: Path, label: str) -> Any:
        key = str(path)
        if key in self._sessions:
            return self._sessions[key]
        if not path.is_file():
            raise LocalBackendError(f"{label} ONNX 文件不存在: {path}")
        try:
            import onnxruntime as ort
        except ImportError as exc:  # pragma: no cover - 环境相关
            raise LocalBackendError(
                "本地 ONNX 后端需要 onnxruntime (pip install onnxruntime)") from exc
        try:
            sess = ort.InferenceSession(
                str(path), sess_options=make_session_options(threads=self._threads),
                providers=self._providers)
        except Exception as exc:  # noqa: BLE001
            raise LocalBackendError(
                f"加载 {label} ONNX 失败: {path}: {exc}") from exc
        self._sessions[key] = sess
        return sess

    def _tokenizer_fn(self) -> Callable[[str], Any]:
        if self._tokenizer is None:
            self._tokenizer = _load_tokenizer(self.manifest)
        return self._tokenizer

    # -- 文本编码 --------------------------------------------------------

    def text_encode(self, text: str) -> Any:
        """文本 → 条件 embedding (numpy, [B, seq, dim])。"""
        np = require_numpy()
        sess = self._session(self.manifest.text_encoder, "text_encoder")
        input_name = _pick_input(sess, ("input_ids", "tokens", "text_ids"), 0)
        ids = self._tokenizer_fn()(text)
        try:
            out = sess.run(None, {input_name: ids})[0]
        except Exception as exc:  # noqa: BLE001
            raise LocalBackendError(f"文本编码失败: {exc}") from exc
        emb = np.asarray(out, dtype=np.float32)
        skip_supported = False
        if emb.ndim == 4:
            # [B, layers, seq, dim] → CLIP skip 取倒数第 clip_skip 层
            skip = min(max(1, self.manifest.clip_skip), emb.shape[1])
            emb = emb[:, -skip]
            skip_supported = True
        elif emb.ndim == 2:
            # [B, dim] pooled → 扩成 1 个 token (仅适用于接受 pooled 的模型)
            emb = emb[:, None, :]
        elif emb.ndim != 3:
            raise LocalBackendError(
                f"文本编码输出形状不支持: {emb.shape} (期望 [B,seq,dim])")
        if self.manifest.clip_skip > 1 and not skip_supported:
            # 最终 hidden state 无法回溯中间层; 明确拒绝而不是静默忽略
            raise LocalBackendError(
                "clip_skip > 1 需要文本编码器输出全部层 (4D); 当前 ONNX 只输出最终层")
        return emb

    def encode_prompts(self, prompt: str, negative: str = "") -> Tuple[Any, Any]:
        cond = self.text_encode(prompt)
        uncond = self.text_encode(negative or "")
        return cond, uncond

    def encode_conditioning(self, prompt: str, **meta: Any) -> Conditioning:
        return Conditioning.from_tensor(self.text_encode(prompt), **meta)

    # -- UNet 去噪 -------------------------------------------------------

    def _unet_input_names(self, sess: Any) -> Tuple[str, str, str]:
        if self._unet_names is None:
            sample_name = _pick_input(
                sess, ("sample", "latent", "latents", "noisy_latents", "x"), 0)
            time_name = _pick_input(
                sess, ("timestep", "timesteps", "t", "sigma"), 1)
            cond_name = _pick_input(
                sess, ("encoder_hidden_states", "context", "cond",
                       "text_embeddings", "prompt_embeds"), 2)
            self._unet_names = (sample_name, time_name, cond_name)
        return self._unet_names

    def _timestep_value(self, sess: Any, name: str, sigma: float, batch: int) -> Any:
        np = require_numpy()
        arg = next((i for i in sess.get_inputs() if i.name == name), None)
        dtype = np.float32
        if arg is not None and "int" in str(arg.type).lower():
            dtype = np.int64
        value: Any
        if self.manifest.timestep_mode == "zero":
            value = 0
        elif self.manifest.timestep_mode == "index":
            smax = max(1e-6, self.manifest.sigma_max)
            value = int(round(self.manifest.timestep_max * sigma / smax))
            value = max(0, min(self.manifest.timestep_max, value))
        else:
            value = float(sigma)
        shape = [1] if arg is None else [int(x) if isinstance(x, int) else 1
                                         for x in (arg.shape or [])]
        if not shape:
            shape = [1]
        # 批维为 None → 按 batch 展开
        if len(shape) == 1 and shape[0] == 1 and batch > 1:
            shape = [batch]
        return np.full(shape, value, dtype=dtype)

    def denoise(self, x: Any, sigma: float, cond: Any = None, **_: Any) -> Any:
        """UNet 单步: 返回 x0 预测 (统一 epsilon/v/flow/sample)。"""
        np = require_numpy()
        sess = self._session(self.manifest.unet, "unet")
        sample_name, time_name, cond_name = self._unet_input_names(sess)
        batch = int(np.asarray(x).shape[0])
        if cond is None:
            raise LocalBackendError("UNet 去噪缺少 cond embedding (fail-closed)")
        feed = {
            sample_name: np.asarray(x, dtype=np.float32),
            time_name: self._timestep_value(sess, time_name, float(sigma), batch),
            cond_name: np.asarray(cond, dtype=np.float32),
        }
        try:
            out = sess.run(None, feed)
        except Exception as exc:  # noqa: BLE001
            raise LocalBackendError(f"UNet 推理失败: {exc}") from exc
        idx = _pick_output(sess, ("out", "output", "sample", "noise_pred"))
        pred = np.asarray(out[idx], dtype=np.float32)
        if pred.shape != np.asarray(x).shape:
            raise LocalBackendError(
                f"UNet 输出形状与输入不一致: {pred.shape} vs {np.asarray(x).shape}")
        ptype = self.manifest.prediction_type
        if ptype == "sample":
            return pred
        if ptype in ("v_prediction", "v"):
            alpha = 1.0 / float(np.sqrt(1.0 + float(sigma) ** 2))
            return alpha * np.asarray(x) - float(sigma) * pred
        if ptype == "flow":
            return np.asarray(x) - float(sigma) * pred
        # epsilon
        return np.asarray(x) - float(sigma) * pred

    # -- 采样 ------------------------------------------------------------

    def sample(self, prompt: str = "", negative: str = "", *,
               width: int = 512, height: int = 512, steps: int = 20,
               cfg: float = 7.0, seed: Optional[int] = None,
               sampler_name: str = "euler", scheduler: str = "normal",
               denoise: float = 1.0, batch_size: int = 1,
               latents: Any = None, cond: Any = None, uncond: Any = None,
               callback: Optional[Callable[..., None]] = None) -> Dict[str, Any]:
        """完整去噪循环: 文本编码 → CFG 采样 → 返回 latent。

        ``cond``/``uncond`` 可直接传入已编码的 embedding (节点图里由
        ``local_clip_encode`` 预先算好), 省掉重复文本编码。
        """
        np = require_numpy()
        # ComfyUI 惯例 seed=-1 表示"随机" (导入的 KSampler 常带 -1);
        # 负 seed 直接喂 np.random.default_rng 会抛 ValueError → 崩溃。
        # 统一把 None / 负数当随机, 正数才作确定性种子。
        rng = np.random.default_rng(None if seed is None else
                                    (int(seed) if int(seed) >= 0 else None))
        sigmas = get_sigmas(
            scheduler, int(steps), denoise=float(denoise),
            sigma_min=self.manifest.sigma_min,
            sigma_max=self.manifest.sigma_max,
            shift=self.manifest.shift)
        if latents is None:
            shape = self._latent.shape_for(width, height, batch_size)
            noise = rng.standard_normal(shape).astype(np.float32)
            x = noise * float(sigmas[0])
        else:
            base = np.asarray(latents, dtype=np.float32)
            noise = rng.standard_normal(base.shape).astype(np.float32)
            x = base + noise * float(sigmas[0])
        if cond is None:
            cond, uncond = self.encode_prompts(prompt, negative)
        elif uncond is None and float(cfg) > 1.0:
            uncond = self.text_encode(negative or "")
        # Conditioning 容器: 把时间窗分段交给 CFG 按进度选取, 不再整段丢弃。
        cond_cond = cond if _is_conding(cond) else None
        model_fn = cfg_model_fn(
            self.denoise,
            cond.tensor() if cond_cond is not None else cond,
            uncond.tensor() if _is_conding(uncond) else
            (uncond if float(cfg) > 1.0 else None),
            cfg,
            cond_conding=cond_cond,
            sigma_max=self.manifest.sigma_max)
        out = sample(model_fn, x, sigmas, sampler_name=sampler_name,
                     extra_args={"rng": rng}, callback=callback)
        return {"latent": out, "sigmas": sigmas, "seed": seed,
                "width": int(width), "height": int(height),
                "steps": int(steps), "cfg": float(cfg),
                "sampler": sampler_name, "scheduler": scheduler,
                "denoise": float(denoise)}

    # -- VAE -------------------------------------------------------------

    def decode(self, latent: Any) -> List[Any]:
        """latent → PIL 图像列表 (按批返回)。"""
        np = require_numpy()
        Image = require_pillow()
        sess = self._session(self.manifest.vae_decoder, "vae_decoder")
        input_name = _pick_input(sess, ("latent", "latents", "z", "sample"), 0)
        z = self._latent.process_out(np.asarray(latent, dtype=np.float32))
        try:
            out = sess.run(None, {input_name: z})[0]
        except Exception as exc:  # noqa: BLE001
            raise LocalBackendError(f"VAE 解码失败: {exc}") from exc
        arr = np.asarray(out, dtype=np.float32)
        if arr.ndim != 4:
            raise LocalBackendError(f"VAE 解码输出形状不支持: {arr.shape}")
        if arr.shape[1] == 3:
            arr = np.transpose(arr, (0, 2, 3, 1))  # NCHW → NHWC
        elif arr.shape[-1] != 3:
            raise LocalBackendError(f"VAE 解码输出不是 3 通道: {arr.shape}")
        lo, hi = float(arr.min()), float(arr.max())
        if lo < -0.05 and hi <= 1.05:
            arr = (arr + 1.0) * 0.5
        arr = np.clip(arr, 0.0, 1.0)
        imgs = []
        for i in range(arr.shape[0]):
            imgs.append(Image.fromarray((arr[i] * 255.0).astype(np.uint8), mode="RGB"))
        return imgs

    def encode_image(self, image: Any) -> Any:
        """PIL 图像 → latent (VAE 编码; 无 vae_encoder 时 fail-closed)。"""
        np = require_numpy()
        if self.manifest.vae_encoder is None:
            raise LocalBackendError(
                "模型清单没有 vae_encoder, 无法做图生图/局部重绘 (fail-closed)")
        sess = self._session(self.manifest.vae_encoder, "vae_encoder")
        input_name = _pick_input(sess, ("image", "images", "pixels", "x"), 0)
        arr = np.asarray(image.convert("RGB"), dtype=np.float32) / 127.5 - 1.0
        arr = np.transpose(arr, (2, 0, 1))[None, ...]  # HWC → 1CHW
        try:
            out = sess.run(None, {input_name: arr})[0]
        except Exception as exc:  # noqa: BLE001
            raise LocalBackendError(f"VAE 编码失败: {exc}") from exc
        z = np.asarray(out, dtype=np.float32)
        return self._latent.process_in(z)

    # -- 端到端 ----------------------------------------------------------

    def text_to_image(self, prompt: str, negative: str = "", *,
                      width: int = 512, height: int = 512, steps: int = 20,
                      cfg: float = 7.0, seed: Optional[int] = None,
                      sampler_name: str = "euler", scheduler: str = "normal",
                      callback: Optional[Callable[..., None]] = None) -> Dict[str, Any]:
        result = self.sample(prompt, negative, width=width, height=height,
                             steps=steps, cfg=cfg, seed=seed,
                             sampler_name=sampler_name, scheduler=scheduler,
                             callback=callback)
        result["images"] = self.decode(result["latent"])
        soft_empty_cache()
        return result

    def image_to_image(self, image: Any, prompt: str, negative: str = "", *,
                       width: Optional[int] = None, height: Optional[int] = None,
                       steps: int = 20, cfg: float = 7.0,
                       denoise: float = 0.75, seed: Optional[int] = None,
                       sampler_name: str = "euler", scheduler: str = "normal",
                       callback: Optional[Callable[..., None]] = None) -> Dict[str, Any]:
        if width is None:
            width = int(getattr(image, "width", 512))
        if height is None:
            height = int(getattr(image, "height", 512))
        latents = self.encode_image(image)
        result = self.sample(prompt, negative, width=width, height=height,
                             steps=steps, cfg=cfg, seed=seed,
                             sampler_name=sampler_name, scheduler=scheduler,
                             denoise=denoise, latents=latents,
                             callback=callback)
        result["images"] = self.decode(result["latent"])
        soft_empty_cache()
        return result

    # -- 状态 ------------------------------------------------------------

    def summary(self) -> Dict[str, Any]:
        return self.manifest.summary()

    def unload(self) -> None:
        self._sessions.clear()
        self._tokenizer = None
        soft_empty_cache()
