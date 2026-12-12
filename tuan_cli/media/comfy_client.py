# -*- coding: utf-8 -*-
"""本地 ComfyUI 后端客户端 —— 让本工作台直接驱动用户本机已安装的 ComfyUI。

## 为什么需要这一层

本仓的 ComfyUI 式节点族 (``web/comfy_nodes.py``) 后端一直是**远端扩散 API**
(together / stability / openai), 只能用到厂商开放的那几个模型。而 ComfyUI 真正
的护城河在**本地生态**: Wan2.2 / AnimateDiff / SVD / ControlNet / LoRA / 自定义
节点, 以及社区海量 workflow。

要让本工作台成为 ComfyUI 的平替/前端, 关键一步是: **不重造本地推理, 而是把
ComfyUI 当作后端接进来**。用户在 ComfyUI 里装好的模型与节点照常使用, Tuan 负责
编排、批处理、缓存、团队协作与统一工作台体验。

## 对接的官方 HTTP API

  * ``POST /prompt``                提交 workflow (API 格式) → ``{"prompt_id": ...}``
  * ``GET  /history/{prompt_id}``   查询执行结果 → ``{prompt_id: {outputs, status}}``
  * ``GET  /view?filename=&subfolder=&type=``  下载输出文件
  * ``POST /interrupt``             中断当前执行
  * ``GET  /system_stats``          健康检查 (版本 / 设备)

## 诚实边界 (与全仓 fail-closed 语义一致)

  * 只接受 ComfyUI **API 格式** workflow (节点 id → ``{class_type, inputs}``)。
    浏览器里"保存"的 UI 格式 (含 ``nodes`` 数组) 会被明确拒绝, 并提示用
    ComfyUI 开发模式里的 "Save (API Format)" 导出 —— 绝不猜测/猜测性转换。
  * 连接失败 / 提交被拒 / 执行失败 / 轮询超时 一律抛 :class:`ComfyUIError`
    (``ValueError`` 子类), 不返回假产物。
  * 输出按文件真实落盘到 ``<workspace>/media/``; 找不到任何可下载输出也抛错。
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple, cast

from .. import _http as http

__all__ = [
    "ComfyUIError",
    "ComfyUIClient",
    "DEFAULT_COMFYUI_URL",
    "detect_comfyui_url",
    "load_api_workflow",
    "substitute_placeholders",
]

#: 默认本地 ComfyUI 服务地址 (ComfyUI 官方默认端口)。
DEFAULT_COMFYUI_URL = "http://127.0.0.1:8188"

#: 可作为主产物的扩展名 (顺序即优先级: 视频 > GIF > 音频 > 图像)。
_VIDEO_EXTS = (".mp4", ".webm", ".mov", ".mkv", ".avi")
_ANIM_EXTS = (".gif", ".webp")
_AUDIO_EXTS = (".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac")
_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff")

#: 输出 dict 里可能承载文件列表的键 (不同节点/自定义节点命名不一)。
_OUTPUT_KEYS = ("videos", "gifs", "images", "audio", "files", "video", "image")

#: 这些顶层键不是节点 (部分 workflow 会带元数据), 校验时跳过。
_NON_NODE_KEYS = ("extra", "client_id", "version")


class ComfyUIError(ValueError):
    """ComfyUI 后端调用失败 (fail-closed)。"""


def detect_comfyui_url(explicit: str = "") -> str:
    """解析 ComfyUI 服务地址: 显式参数 > TUAN_COMFYUI_URL > COMFYUI_URL > 默认。"""
    for cand in (explicit, os.environ.get("TUAN_COMFYUI_URL", ""),
                 os.environ.get("COMFYUI_URL", "")):
        if cand and str(cand).strip():
            return str(cand).strip().rstrip("/")
    return DEFAULT_COMFYUI_URL


# ---------------------------------------------------------------------------
# workflow 解析 / 占位符注入
# ---------------------------------------------------------------------------

def _looks_like_ui_workflow(data: Any) -> bool:
    """判断是否为 ComfyUI 浏览器端 UI 格式 (``{"nodes": [...]}``)。"""
    return isinstance(data, dict) and isinstance(data.get("nodes"), list)


def load_api_workflow(value: Any, workspace: str = ".") -> Dict[str, Any]:
    """把 dict / JSON 字符串 / 文件路径解析成 API 格式 workflow。

    fail-closed:
      * UI 格式 (含 ``nodes`` 数组) → 明确拒绝并提示导出 API 格式;
      * 空 workflow / 非法 JSON / 节点缺 ``class_type`` → 抛 ComfyUIError。
    """
    if isinstance(value, dict):
        data: Any = value
    elif isinstance(value, str) and value.strip():
        text = value.strip()
        if text.startswith("{"):
            try:
                data = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ComfyUIError(f"workflow JSON 解析失败: {exc}") from exc
        else:
            path = Path(text)
            if not path.is_absolute():
                path = Path(workspace) / path
            if not path.is_file():
                raise ComfyUIError(f"workflow 文件不存在: {path}")
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ComfyUIError(f"workflow 文件读取/解析失败: {path}: {exc}") from exc
    else:
        raise ComfyUIError("缺少 workflow (需 API 格式 dict / JSON / 文件路径) (fail-closed)")

    if _looks_like_ui_workflow(data):
        raise ComfyUIError(
            "这是 ComfyUI 浏览器端的 UI 格式 workflow (含 nodes 数组), 不是 API 格式。"
            "请在 ComfyUI 设置中开启开发模式, 用「Save (API Format)」导出后再提交 "
            "(fail-closed, 不做猜测性转换)")
    if not isinstance(data, dict) or not data:
        raise ComfyUIError("workflow 为空 (fail-closed)")

    nodes = {k: v for k, v in data.items() if k not in _NON_NODE_KEYS}
    if not nodes:
        raise ComfyUIError("workflow 不含任何节点 (fail-closed)")
    for node_id, node in nodes.items():
        if not isinstance(node, dict) or not isinstance(node.get("class_type"), str):
            raise ComfyUIError(
                f"workflow 节点 {node_id!r} 缺 class_type (不是 API 格式, fail-closed)")
    return {str(k): v for k, v in nodes.items()}


_PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}")


def substitute_placeholders(workflow: Dict[str, Any], values: Dict[str, Any]) -> Dict[str, Any]:
    """递归替换 workflow 字符串里的 ``{{key}}`` 占位符 (返回新对象, 不改原图)。

    只替换 ``values`` 中存在的键; 未知占位符原样保留, 由 ComfyUI 侧报错暴露,
    而不是被静默清空。非字符串/列表/字典值原样保留。
    """
    clean = {k: str(v) for k, v in values.items() if v is not None and str(v) != ""}
    if not clean:
        return cast(Dict[str, Any],
                    json.loads(json.dumps(workflow, ensure_ascii=False)))

    def _walk(node: Any) -> Any:
        if isinstance(node, str):
            def _sub(match: "re.Match[str]") -> str:
                key = match.group(1)
                return clean.get(key, match.group(0))
            return _PLACEHOLDER_RE.sub(_sub, node)
        if isinstance(node, list):
            return [_walk(v) for v in node]
        if isinstance(node, dict):
            return {k: _walk(v) for k, v in node.items()}
        return node

    return cast(Dict[str, Any], _walk(workflow))


# ---------------------------------------------------------------------------
# 客户端
# ---------------------------------------------------------------------------

class ComfyUIClient:
    """本地 ComfyUI HTTP 客户端 (同步, stdlib, fail-closed)。"""

    def __init__(self, base_url: str = "", *, timeout: float = 180.0,
                 poll_interval: float = 1.0, client_id: str = "") -> None:
        self.base_url = detect_comfyui_url(base_url)
        self.timeout = float(timeout)
        self.poll_interval = max(0.01, float(poll_interval))
        self.client_id = client_id or f"tuan-{os.getpid()}-{int(time.time())}"

    # -- 基础请求 ---------------------------------------------------------

    def _url(self, path: str) -> str:
        return self.base_url.rstrip("/") + path

    def _request(self, method: str, path: str, *, json_body: Any = None,
                 timeout: Optional[float] = None) -> "http.Response":
        try:
            with http.Client(timeout=timeout or self.timeout) as client:
                if method.upper() == "POST":
                    return client.post(self._url(path), json=json_body)
                return client.get(self._url(path))
        except Exception as exc:  # noqa: BLE001 —— 连接层异常统一转可读错误
            raise ComfyUIError(
                f"无法连接 ComfyUI 服务 {self.base_url} ({exc})。请确认 ComfyUI 已启动, "
                f"或设置 TUAN_COMFYUI_URL 指向正确地址") from exc

    @staticmethod
    def _json_or_error(resp: "http.Response", action: str) -> Any:
        if resp.status_code >= 300:
            raise ComfyUIError(f"ComfyUI {action} 失败 {resp.status_code}: {resp.text[:500]}")
        try:
            return resp.json()
        except Exception as exc:  # noqa: BLE001
            raise ComfyUIError(f"ComfyUI {action} 响应不是合法 JSON: {resp.text[:300]}") from exc

    # -- 健康检查 ---------------------------------------------------------

    def available(self) -> Tuple[bool, str]:
        """探测服务是否可用; 返回 ``(ok, 描述)``, 永不抛异常 (供 UI 状态显示)。"""
        try:
            resp = self._request("GET", "/system_stats", timeout=min(5.0, self.timeout))
        except ComfyUIError as exc:
            return False, str(exc)
        if resp.status_code >= 300:
            # 旧版 ComfyUI 可能没有 /system_stats, 用 /queue 兜底探活
            try:
                q = self._request("GET", "/queue", timeout=min(3.0, self.timeout))
                if q.status_code < 300:
                    return True, "ComfyUI 在线 (无 system_stats)"
            except ComfyUIError:
                pass
            return False, f"ComfyUI 返回 {resp.status_code}"
        try:
            data = resp.json()
        except Exception:  # noqa: BLE001
            return True, "ComfyUI 在线 (无法解析 system_stats)"
        system = data.get("system") if isinstance(data, dict) else {}
        version = ""
        if isinstance(system, dict):
            version = str(system.get("comfyui_version") or system.get("version") or "")
        devices = data.get("devices") if isinstance(data, dict) else None
        device = ""
        if isinstance(devices, list) and devices:
            first = devices[0]
            if isinstance(first, dict):
                device = str(first.get("name") or first.get("type") or "")
        desc = "ComfyUI 在线"
        if version:
            desc += f" v{version}"
        if device:
            desc += f" · {device}"
        return True, desc

    # -- 提交 / 查询 -------------------------------------------------------

    def submit(self, workflow: Dict[str, Any]) -> str:
        """提交 API 格式 workflow, 返回 ``prompt_id`` (被拒/无 id 则抛错)。"""
        payload = {"prompt": workflow, "client_id": self.client_id}
        resp = self._request("POST", "/prompt", json_body=payload)
        data = self._json_or_error(resp, "提交")
        if not isinstance(data, dict):
            raise ComfyUIError(f"ComfyUI /prompt 响应格式异常: {data!r}")
        node_errors = data.get("node_errors")
        if node_errors:
            raise ComfyUIError(f"ComfyUI 拒绝 workflow (node_errors): {node_errors}")
        prompt_id = data.get("prompt_id") or data.get("id")
        if not prompt_id:
            raise ComfyUIError(f"ComfyUI 未返回 prompt_id: {data}")
        return str(prompt_id)

    def history(self, prompt_id: str) -> Optional[Dict[str, Any]]:
        """查询历史; 任务未完成/不存在时返回 None。"""
        resp = self._request("GET", f"/history/{urllib.parse.quote(prompt_id)}")
        data = self._json_or_error(resp, "查询 history")
        if not isinstance(data, dict):
            return None
        entry = data.get(prompt_id)
        return entry if isinstance(entry, dict) else None

    def wait(self, prompt_id: str, *, timeout: float = 1800.0) -> Dict[str, Any]:
        """轮询直到任务完成, 返回 history entry; 失败/超时抛错。"""
        deadline = time.time() + max(1.0, float(timeout))
        while time.time() < deadline:
            entry = self.history(prompt_id)
            if entry is not None:
                status = entry.get("status") or {}
                status_str = str(status.get("status_str") or "").lower()
                if status_str in ("error", "failed"):
                    raise ComfyUIError(
                        f"ComfyUI 执行失败 ({prompt_id}): {self._status_message(status)}")
                outputs = entry.get("outputs") or {}
                completed = bool(status.get("completed")) or bool(outputs)
                if completed:
                    return entry
            time.sleep(self.poll_interval)
        raise ComfyUIError(
            f"ComfyUI 执行超时 ({timeout:.0f}s, prompt_id={prompt_id})")

    @staticmethod
    def _status_message(status: Dict[str, Any]) -> str:
        messages = status.get("messages")
        if isinstance(messages, list) and messages:
            return json.dumps(messages, ensure_ascii=False)[:800]
        return str(status or "未知错误")

    def interrupt(self) -> bool:
        """中断 ComfyUI 当前执行 (best-effort)。"""
        try:
            resp = self._request("POST", "/interrupt", json_body={})
            return resp.status_code < 300
        except ComfyUIError:
            return False

    def cancel(self, prompt_id: str) -> bool:
        """取消任务: 先删队列中的 pending, 再中断正在跑的 (best-effort)。"""
        ok = False
        try:
            resp = self._request("POST", "/queue", json_body={"delete": [prompt_id]})
            ok = resp.status_code < 300
        except ComfyUIError:
            ok = False
        return self.interrupt() or ok

    # -- 输出下载 ---------------------------------------------------------

    def download_outputs(self, entry: Dict[str, Any], workspace: str,
                         *, prefix: str = "comfy",
                         only_nodes: Optional[Iterable[str]] = None) -> Dict[str, Any]:
        """把 history entry 里的输出文件全部下载到 ``<workspace>/media/``。

        返回 ``{files, out_path, media_rel, kind, video?, image?, audio?}``。
        一个可下载输出都没有 → 抛错 (绝不返回空成功)。
        """
        outputs = entry.get("outputs")
        if not isinstance(outputs, dict) or not outputs:
            raise ComfyUIError(
                f"ComfyUI 执行完成但无 outputs (prompt_id={entry.get('prompt_id', '?')})")
        media_dir = Path(workspace) / "media"
        media_dir.mkdir(parents=True, exist_ok=True)
        stamp = int(time.time() * 1000)
        allowed = {str(x) for x in only_nodes} if only_nodes else None
        files: List[Dict[str, Any]] = []
        for node_id, node_out in outputs.items():
            if allowed is not None and str(node_id) not in allowed:
                continue
            if not isinstance(node_out, dict):
                continue
            for key in _OUTPUT_KEYS:
                items = node_out.get(key)
                if items is None:
                    continue
                if isinstance(items, dict):
                    items = [items]
                if not isinstance(items, list):
                    continue
                for item in items:
                    if not isinstance(item, dict) or not item.get("filename"):
                        continue
                    saved = self._download_one(item, media_dir, prefix, stamp,
                                               len(files), str(node_id))
                    if saved is not None:
                        files.append(saved)
        if not files:
            raise ComfyUIError(
                "ComfyUI 执行完成但 outputs 中没有任何可下载文件 "
                "(检查 workflow 是否含 SaveImage / VHS_VideoCombine 等输出节点)")
        primary = _pick_primary(files)
        result: Dict[str, Any] = {
            "files": files,
            "out_path": primary["path"],
            "media_rel": primary["media_rel"],
            "kind": primary["kind"],
            "count": len(files),
        }
        if primary["kind"] in ("video", "gif"):
            result["video"] = primary["path"]
        elif primary["kind"] == "image":
            result["image"] = primary["path"]
        elif primary["kind"] == "audio":
            result["audio"] = primary["path"]
        return result

    def _download_one(self, item: Dict[str, Any], media_dir: Path, prefix: str,
                      stamp: int, index: int, node_id: str) -> Optional[Dict[str, Any]]:
        filename = Path(str(item.get("filename"))).name
        if not filename:
            return None
        query = urllib.parse.urlencode({
            "filename": filename,
            "subfolder": str(item.get("subfolder") or ""),
            "type": str(item.get("type") or "output"),
        })
        resp = self._request("GET", f"/view?{query}")
        if resp.status_code >= 300:
            raise ComfyUIError(
                f"下载 ComfyUI 输出失败 {resp.status_code}: {filename}")
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", filename)
        out = media_dir / f"{prefix}_{stamp}_{index}_{safe}"
        try:
            out.write_bytes(resp.content)
        except OSError as exc:
            raise ComfyUIError(f"写入 ComfyUI 输出失败: {out}: {exc}") from exc
        return {
            "path": str(out),
            "media_rel": _media_rel(str(media_dir.parent), str(out)),
            "filename": filename,
            "node_id": node_id,
            "kind": _kind_of(filename),
            "size": len(resp.content),
        }

    # -- 端到端 -----------------------------------------------------------

    def run(self, workflow: Dict[str, Any], workspace: str, *,
            timeout: float = 1800.0, prefix: str = "comfy",
            only_nodes: Optional[Iterable[str]] = None) -> Dict[str, Any]:
        """提交 → 等待 → 下载输出, 一步到位。"""
        prompt_id = self.submit(workflow)
        entry = self.wait(prompt_id, timeout=timeout)
        result = self.download_outputs(entry, workspace, prefix=prefix,
                                       only_nodes=only_nodes)
        result["prompt_id"] = prompt_id
        result["status"] = entry.get("status")
        return result


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------

def _kind_of(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext in _VIDEO_EXTS:
        return "video"
    if ext in _ANIM_EXTS:
        return "gif"
    if ext in _AUDIO_EXTS:
        return "audio"
    if ext in _IMAGE_EXTS:
        return "image"
    return "file"


def _pick_primary(files: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """按 视频 > GIF > 音频 > 图像 > 其他 选主产物。"""
    order = {"video": 0, "gif": 1, "audio": 2, "image": 3, "file": 4}
    return min(files, key=lambda f: order.get(str(f.get("kind")), 9))


def _media_rel(workspace: str, out_path: str) -> str:
    """把绝对路径映射成相对 ``<workspace>/media`` 的子路径 (与 graph_api 一致)。"""
    try:
        base = (Path(workspace) / "media").resolve()
        target = Path(out_path).resolve()
        return str(target.relative_to(base)).replace("\\", "/")
    except (ValueError, OSError):
        return Path(out_path).name


def encode_data_url(raw: bytes, content_type: str = "image/png") -> str:
    """把字节编码成 data URL (供测试/调试复用)。"""
    return f"data:{content_type};base64,{base64.b64encode(raw).decode('ascii')}"
