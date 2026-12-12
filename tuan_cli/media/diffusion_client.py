# -*- coding: utf-8 -*-
"""扩散模型统一客户端 —— 零依赖 HTTP 封装 (复用 tuan_cli._http)。

支持 3 个 provider (按 model_lists.py 现有 catalog):
  * together.ai  (TOGETHER_API_KEY)  — FLUX / SD3 / Qwen-Image / Seedream /
                                       Wan2.2-T2V / Wan2.2-I2V / Seedance
  * stability.ai (STABILITY_API_KEY) — SDXL / SD3
  * openai       (OPENAI_API_KEY)    — gpt-image-1 / sora-2

设计要点:
  * 所有调用返回 dict: 成功 `{"data": bytes, "content_type": str, "provider": str}`;
    失败 `{"error": str}`。绝不抛异常到调用方 (fail-closed)。
  * 长轮询视频任务 (together / openai 视频) 走 `_poll_until_done`, 超时 fail-closed。
  * 网络层复用 ``tuan_cli._http.Client`` (stdlib, 零第三方依赖)。
"""
from __future__ import annotations

import base64
import json
import logging
import os
import time
from typing import Any, Optional, cast

from .. import _http as http

log = logging.getLogger(__name__)

__all__ = [
    "DiffusionClient",
    "detect_provider",
    "IMAGE_MODELS",
    "VIDEO_MODELS",
]

# ---------------------------------------------------------------------------
# 模型目录 (provider -> {model_id: {kind, notes}})
#
# 注: 内层 dict 显式标注后经 helper (返回类型显式) 组装。直接写嵌套 dict
# 字面量会触发 mypy 的推断限制 (内层 value type 被塌缩成 str), 经显式返回
# 类型的 helper 中转可在 1.x / 2.x 各版本稳定通过。
# ---------------------------------------------------------------------------

_together_img: dict[str, dict[str, str]] = {
    "black-forest-labs/FLUX.1-schnell": {"kind": "t2i"},
    "black-forest-labs/FLUX.1.1-pro": {"kind": "t2i"},
    "black-forest-labs/FLUX.1-kontext-pro": {"kind": "t2i"},
    "black-forest-labs/FLUX.2-pro": {"kind": "t2i"},
    "stabilityai/stable-diffusion-3-medium": {"kind": "t2i"},
    "Qwen/Qwen-Image": {"kind": "t2i"},
    "ByteDance/Seedream-3.0": {"kind": "t2i"},
    "ByteDance/Seedream-4.0": {"kind": "t2i"},
}
_stability_img: dict[str, dict[str, str]] = {
    "stable-diffusion-xl-1024-v1-0": {"kind": "t2i"},
    "stable-diffusion-3-medium": {"kind": "t2i"},
}
_openai_img: dict[str, dict[str, str]] = {
    "gpt-image-1": {"kind": "t2i"},
    "dall-e-3": {"kind": "t2i"},
}
_together_vid: dict[str, dict[str, str]] = {
    "Wan-AI/Wan2.2-T2V-A14B": {"kind": "t2v"},
    "Wan-AI/Wan2.2-I2V-A14B": {"kind": "i2v"},
    "ByteDance/Seedance-1.0-lite": {"kind": "t2v,i2v"},
    "ByteDance/Seedance-1.0-pro": {"kind": "t2v,i2v"},
}
_openai_vid: dict[str, dict[str, str]] = {
    "sora-2": {"kind": "t2v,i2v"},
    "sora-2-pro": {"kind": "t2v,i2v"},
}


def _catalog(*providers: tuple[str, dict[str, dict[str, str]]]) -> dict[str, dict[str, str]]:
    """把 (provider, 内层目录) 序列组装成外层目录。

    注: mypy 对嵌套 dict 有推断限制 (内层 value type 被塌缩成 str), 故用
    ``cast`` 显式声明外层结构, 保证 1.x / 2.x 各版本类型门禁稳定通过。
    """
    raw: dict[str, Any] = {}
    for name, models in providers:
        raw[name] = models
    return cast(dict[str, dict[str, str]], raw)


IMAGE_MODELS: dict[str, dict[str, str]] = _catalog(
    ("together", _together_img),
    ("stability", _stability_img),
    ("openai", _openai_img),
)
VIDEO_MODELS: dict[str, dict[str, str]] = _catalog(
    ("together", _together_vid),
    ("openai", _openai_vid),
)


def detect_provider(prefer: str = "auto") -> str:
    """按环境变量自动探测 provider; 无 key 时返回空字符串。"""
    if prefer != "auto":
        return prefer
    if os.environ.get("TOGETHER_API_KEY"):
        return "together"
    if os.environ.get("STABILITY_API_KEY"):
        return "stability"
    if os.environ.get("OPENAI_API_KEY"):
        return "openai"
    return ""


# ---------------------------------------------------------------------------
# 客户端
# ---------------------------------------------------------------------------


class DiffusionClient:
    """扩散模型统一客户端。每个方法返回 dict, 不抛异常。"""

    def __init__(self, timeout: float = 180.0) -> None:
        self.timeout = timeout

    # ------------------------------------------------------------------ T2I

    def text_to_image(
        self,
        provider: str,
        model: str,
        prompt: str,
        *,
        width: int = 1024,
        height: int = 1024,
        steps: int = 30,
        seed: Optional[int] = None,
        api_key: str = "",
        base_url: str = "",
    ) -> dict[str, Any]:
        """文生图。成功返回 ``{"data": png_bytes, "content_type": "image/png", ...}``。"""
        provider = provider or detect_provider()
        if not provider:
            return {"error": "未检测到 provider (设置 TOGETHER_API_KEY / "
                             "STABILITY_API_KEY / OPENAI_API_KEY 之一)"}
        if not api_key:
            api_key = self._api_key_for(provider)
        if not api_key:
            return {"error": f"缺少 {provider.upper()}_API_KEY"}
        try:
            if provider == "together":
                return self._together_t2i(api_key, model, prompt, width, height,
                                          steps, seed, base_url)
            if provider == "stability":
                return self._stability_t2i(api_key, model, prompt, width, height,
                                           steps, seed, base_url)
            if provider == "openai":
                return self._openai_t2i(api_key, model, prompt, width, height,
                                        base_url)
            return {"error": f"不支持的 provider: {provider}"}
        except Exception as exc:  # noqa: BLE001
            log.debug("text_to_image(): 异常: %s", exc)
            return {"error": f"text_to_image 失败: {type(exc).__name__}: {exc}"}

    # ------------------------------------------------------------------ I2V

    def image_to_video(
        self,
        provider: str,
        model: str,
        image_path: str,
        prompt: str = "",
        *,
        duration: float = 5.0,
        aspect_ratio: str = "16:9",
        api_key: str = "",
        base_url: str = "",
        poll_timeout: float = 600.0,
    ) -> dict[str, Any]:
        """图生视频。成功返回 ``{"data": mp4_bytes, "content_type": "video/mp4", ...}``。"""
        provider = provider or detect_provider()
        if not provider:
            return {"error": "未检测到 provider"}
        if not api_key:
            api_key = self._api_key_for(provider)
        if not api_key:
            return {"error": f"缺少 {provider.upper()}_API_KEY"}
        if not os.path.isfile(image_path):
            return {"error": f"image_path 不存在: {image_path}"}
        try:
            if provider == "together":
                return self._together_video(api_key, model, prompt,
                                            image_path=image_path,
                                            duration=duration,
                                            aspect_ratio=aspect_ratio,
                                            base_url=base_url,
                                            poll_timeout=poll_timeout)
            if provider == "openai":
                return self._openai_video(api_key, model, prompt,
                                          image_path=image_path,
                                          duration=duration,
                                          base_url=base_url,
                                          poll_timeout=poll_timeout)
            return {"error": f"provider {provider} 暂不支持图生视频"}
        except Exception as exc:  # noqa: BLE001
            log.debug("image_to_video(): 异常: %s", exc)
            return {"error": f"image_to_video 失败: {type(exc).__name__}: {exc}"}

    # ------------------------------------------------------------------ T2V

    def text_to_video(
        self,
        provider: str,
        model: str,
        prompt: str,
        *,
        duration: float = 5.0,
        aspect_ratio: str = "16:9",
        api_key: str = "",
        base_url: str = "",
        poll_timeout: float = 600.0,
    ) -> dict[str, Any]:
        """文生视频。成功返回 ``{"data": mp4_bytes, ...}``。"""
        provider = provider or detect_provider()
        if not provider:
            return {"error": "未检测到 provider"}
        if not api_key:
            api_key = self._api_key_for(provider)
        if not api_key:
            return {"error": f"缺少 {provider.upper()}_API_KEY"}
        try:
            if provider == "together":
                return self._together_video(api_key, model, prompt,
                                            duration=duration,
                                            aspect_ratio=aspect_ratio,
                                            base_url=base_url,
                                            poll_timeout=poll_timeout)
            if provider == "openai":
                return self._openai_video(api_key, model, prompt,
                                          duration=duration,
                                          base_url=base_url,
                                          poll_timeout=poll_timeout)
            return {"error": f"provider {provider} 暂不支持文生视频"}
        except Exception as exc:  # noqa: BLE001
            log.debug("text_to_video(): 异常: %s", exc)
            return {"error": f"text_to_video 失败: {type(exc).__name__}: {exc}"}

    # ------------------------------------------------------------------ 内部

    @staticmethod
    def _api_key_for(provider: str) -> str:
        env_map = {
            "together": "TOGETHER_API_KEY",
            "stability": "STABILITY_API_KEY",
            "openai": "OPENAI_API_KEY",
        }
        return os.environ.get(env_map.get(provider, ""), "")

    # ---------------- together.ai ----------------

    def _together_t2i(self, api_key: str, model: str, prompt: str,
                      width: int, height: int, steps: int,
                      seed: Optional[int], base_url: str) -> dict[str, Any]:
        url = (base_url or "https://api.together.xyz").rstrip("/") + "/v1/images/generations"
        body: dict[str, Any] = {
            "model": model or "black-forest-labs/FLUX.1-schnell",
            "prompt": prompt,
            "width": width,
            "height": height,
            "steps": steps,
            "n": 1,
            "response_format": "b64_json",
        }
        if seed is not None:
            body["seed"] = seed
        return self._post_b64(url, api_key, body, provider="together")

    def _together_video(self, api_key: str, model: str, prompt: str, *,
                        image_path: str = "", duration: float = 5.0,
                        aspect_ratio: str = "16:9", base_url: str = "",
                        poll_timeout: float = 600.0) -> dict[str, Any]:
        # together.ai 视频走 async job: POST 创建 → GET 轮询 → 下载 mp4
        url = (base_url or "https://api.together.xyz").rstrip("/") + "/v1/videos/generations"
        body: dict[str, Any] = {
            "model": model or "Wan-AI/Wan2.2-T2V-A14B",
            "prompt": prompt,
            "duration": duration,
            "aspect_ratio": aspect_ratio,
        }
        if image_path:
            with open(image_path, "rb") as fh:
                b64 = base64.b64encode(fh.read()).decode()
            body["image"] = f"data:image/png;base64,{b64}"
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        try:
            with http.Client(timeout=self.timeout) as client:
                resp = client.post(url, json=body, headers=headers)
                if resp.status_code >= 300:
                    return {"error": f"together video 创建失败 {resp.status_code}: "
                                     f"{resp.text[:500]}"}
                job = resp.json()
        except Exception as exc:  # noqa: BLE001
            return {"error": f"together video 请求失败: {exc}"}

        job_id = job.get("id") or job.get("job_id")
        if not job_id:
            # 同步返回结果 (部分 model 直接返回 data)
            if "data" in job and job["data"]:
                item = job["data"][0]
                video_url = item.get("url") or item.get("video_url")
                if video_url:
                    return self._download(video_url, "together")
            return {"error": f"together video 未返回 job id: {job}"}

        return self._poll_together_video(api_key, job_id, url, base_url, poll_timeout)

    def _poll_together_video(self, api_key: str, job_id: str, url: str,
                             base_url: str, poll_timeout: float) -> dict[str, Any]:
        poll_url = (base_url or "https://api.together.xyz").rstrip("/") + f"/v1/videos/generations/{job_id}"
        headers = {"Authorization": f"Bearer {api_key}"}
        deadline = time.time() + poll_timeout
        with http.Client(timeout=self.timeout) as client:
            while time.time() < deadline:
                time.sleep(3.0)
                try:
                    resp = client.get(poll_url, headers=headers)
                except Exception as exc:  # noqa: BLE001
                    return {"error": f"together video 轮询失败: {exc}"}
                if resp.status_code >= 300:
                    return {"error": f"together video 轮询 {resp.status_code}: {resp.text[:300]}"}
                job = resp.json()
                status = (job.get("status") or "").lower()
                if status in ("completed", "succeeded", "done"):
                    video_url = (job.get("output") or job.get("url")
                                 or job.get("video_url"))
                    if not video_url and isinstance(job.get("data"), list):
                        video_url = job["data"][0].get("url")
                    if not video_url:
                        return {"error": f"together video 完成但无 url: {job}"}
                    return self._download(video_url, "together")
                if status in ("failed", "error", "cancelled"):
                    err = job.get("error") or job.get("message") or status
                    return {"error": f"together video 失败: {err}"}
        return {"error": f"together video 轮询超时 ({poll_timeout:.0f}s)"}

    # ---------------- stability.ai ----------------

    def _stability_t2i(self, api_key: str, model: str, prompt: str,
                       width: int, height: int, steps: int,
                       seed: Optional[int], base_url: str) -> dict[str, Any]:
        url = (base_url or "https://api.stability.ai").rstrip("/") + \
              f"/v2beta/stable-image/generate/{model or 'core'}"
        form = {
            "prompt": prompt,
            "width": str(width),
            "height": str(height),
            "steps": str(steps),
            "output_format": "png",
        }
        if seed is not None:
            form["seed"] = str(seed)
        body = "&".join(f"{k}={_urlenc(v)}" for k, v in form.items()).encode()
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "image/png",
        }
        try:
            with http.Client(timeout=self.timeout) as client:
                resp = client.post(url, content=body, headers=headers)
        except Exception as exc:  # noqa: BLE001
            return {"error": f"stability 请求失败: {exc}"}
        if resp.status_code >= 300:
            return {"error": f"stability {resp.status_code}: {resp.text[:500]}"}
        return {"data": resp.content, "content_type": "image/png", "provider": "stability"}

    # ---------------- openai ----------------

    def _openai_t2i(self, api_key: str, model: str, prompt: str,
                    width: int, height: int, base_url: str) -> dict[str, Any]:
        url = (base_url or "https://api.openai.com").rstrip("/") + "/v1/images/generations"
        model = model or "gpt-image-1"
        body: dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "n": 1,
            "size": _nearest_openai_size(width, height),
        }
        if model.startswith("dall-e"):
            body["response_format"] = "b64_json"
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        try:
            with http.Client(timeout=self.timeout) as client:
                resp = client.post(url, json=body, headers=headers)
        except Exception as exc:  # noqa: BLE001
            return {"error": f"openai 请求失败: {exc}"}
        if resp.status_code >= 300:
            return {"error": f"openai {resp.status_code}: {resp.text[:500]}"}
        try:
            payload = json.loads(resp.text)
        except Exception as exc:  # noqa: BLE001
            return {"error": f"openai 响应解析失败: {exc}"}
        item = (payload.get("data") or [{}])[0]
        if item.get("b64_json"):
            return {"data": base64.b64decode(item["b64_json"]),
                    "content_type": "image/png", "provider": "openai"}
        if item.get("url"):
            return self._download(item["url"], "openai")
        return {"error": f"openai 响应无图像: {payload}"}

    def _openai_video(self, api_key: str, model: str, prompt: str, *,
                      image_path: str = "", duration: float = 5.0,
                      base_url: str = "",
                      poll_timeout: float = 600.0) -> dict[str, Any]:
        # sora-2 走 /v1/videos 端点 (multipart 上传可选 image)
        url = (base_url or "https://api.openai.com").rstrip("/") + "/v1/videos"
        image_bytes: Optional[bytes] = None
        if image_path:
            try:
                with open(image_path, "rb") as fh:
                    image_bytes = fh.read()
            except OSError as exc:
                return {"error": f"读 image 失败: {exc}"}
        if image_bytes is not None:
            body_bytes, ctype = _build_multipart(
                fields={"model": model or "sora-2", "prompt": prompt,
                        "seconds": str(int(duration))},
                file_field="input_reference",
                file_name="input.png",
                file_bytes=image_bytes,
                file_ctype="image/png",
            )
            headers = {"Authorization": f"Bearer {api_key}", "Content-Type": ctype}
            kwargs: dict[str, Any] = {"content": body_bytes, "headers": headers}
        else:
            fields = {"model": model or "sora-2", "prompt": prompt,
                      "seconds": str(int(duration))}
            headers = {"Authorization": f"Bearer {api_key}",
                       "Content-Type": "application/json"}
            kwargs = {"json": fields, "headers": headers}
        try:
            with http.Client(timeout=self.timeout) as client:
                resp = client.post(url, **kwargs)
        except Exception as exc:  # noqa: BLE001
            return {"error": f"openai video 请求失败: {exc}"}
        if resp.status_code >= 300:
            return {"error": f"openai video {resp.status_code}: {resp.text[:500]}"}
        try:
            job = json.loads(resp.text)
        except Exception as exc:  # noqa: BLE001
            return {"error": f"openai video 解析失败: {exc}"}
        job_id = job.get("id")
        if not job_id:
            return {"error": f"openai video 无 id: {job}"}
        return self._poll_openai_video(api_key, job_id, url, base_url, poll_timeout)

    def _poll_openai_video(self, api_key: str, job_id: str, url: str,
                           base_url: str, poll_timeout: float) -> dict[str, Any]:
        poll_url = (base_url or "https://api.openai.com").rstrip("/") + f"/v1/videos/{job_id}"
        dl_url = poll_url + "/content"
        headers = {"Authorization": f"Bearer {api_key}"}
        deadline = time.time() + poll_timeout
        with http.Client(timeout=self.timeout) as client:
            while time.time() < deadline:
                time.sleep(3.0)
                try:
                    resp = client.get(poll_url, headers=headers)
                except Exception as exc:  # noqa: BLE001
                    return {"error": f"openai video 轮询失败: {exc}"}
                if resp.status_code >= 300:
                    return {"error": f"openai video 轮询 {resp.status_code}"}
                job = resp.json()
                status = (job.get("status") or "").lower()
                if status in ("completed", "succeeded"):
                    return self._download(dl_url, "openai", headers=headers)
                if status in ("failed", "error"):
                    return {"error": f"openai video 失败: {job.get('error') or status}"}
        return {"error": f"openai video 轮询超时 ({poll_timeout:.0f}s)"}

    # ---------------- 工具 ----------------

    def _download(self, url: str, provider: str,
                  headers: Optional[dict] = None) -> dict[str, Any]:
        try:
            with http.Client(timeout=self.timeout) as client:
                resp = client.get(url, headers=headers or {})
        except Exception as exc:  # noqa: BLE001
            return {"error": f"下载失败: {exc}"}
        if resp.status_code >= 300:
            return {"error": f"下载 {resp.status_code}: {resp.text[:300]}"}
        ctype = resp.headers.get("content-type", "application/octet-stream")
        return {"data": resp.content, "content_type": ctype, "provider": provider}

    def _post_b64(self, url: str, api_key: str, body: dict[str, Any],
                  provider: str) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        try:
            with http.Client(timeout=self.timeout) as client:
                resp = client.post(url, json=body, headers=headers)
        except Exception as exc:  # noqa: BLE001
            return {"error": f"{provider} 请求失败: {exc}"}
        if resp.status_code >= 300:
            return {"error": f"{provider} {resp.status_code}: {resp.text[:500]}"}
        try:
            payload = json.loads(resp.text)
        except Exception as exc:  # noqa: BLE001
            return {"error": f"{provider} 解析失败: {exc}"}
        item = (payload.get("data") or [{}])[0]
        b64 = item.get("b64_json") or item.get("image") or ""
        if not b64:
            return {"error": f"{provider} 无图像数据: {payload}"}
        return {"data": base64.b64decode(b64),
                "content_type": "image/png", "provider": provider}


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------


def _urlenc(v: str) -> str:
    from urllib.parse import quote
    return quote(str(v), safe="")


_OPENAI_SIZES = [
    (1024, 1024), (1536, 1024), (1024, 1536), (1792, 1024), (1024, 1792),
]


def _nearest_openai_size(width: int, height: int) -> str:
    best = min(_OPENAI_SIZES,
               key=lambda wh: abs(wh[0] - width) + abs(wh[1] - height))
    return f"{best[0]}x{best[1]}"


def _build_multipart(fields: dict[str, str], file_field: str, file_name: str,
                     file_bytes: bytes, file_ctype: str) -> tuple[bytes, str]:
    """构造 multipart/form-data body (零依赖)。返回 (body, content_type)。"""
    import uuid
    boundary = uuid.uuid4().hex
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n".encode()
        )
    parts.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{file_field}"; filename="{file_name}"\r\n'
        f"Content-Type: {file_ctype}\r\n\r\n".encode()
    )
    parts.append(file_bytes + b"\r\n")
    # 结束分隔符必须紧跟最后一个 part 的 CRLF: 旧实现多拼了一个 "\r\n",
    # 生成 `file\r\n\r\n--boundary--`, 严格解析器会看到一个空 part。
    parts.append(f"--{boundary}--\r\n".encode())
    body = b"".join(parts)
    return body, f"multipart/form-data; boundary={boundary}"
