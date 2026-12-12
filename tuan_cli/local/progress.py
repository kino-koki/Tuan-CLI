# -*- coding: utf-8 -*-
"""本地推理执行进度注册表 —— ComfyUI 式节点/采样步进度。

ComfyUI 通过 websocket 推送 ``progress`` 事件; 本仓零 websocket 依赖, 用
**轮询注册表** 达到同样效果:

  * 图执行器在每个节点开始前写 ``node_id + 节点序号/总数``;
  * 本地采样器在每一步回调写 ``step/总步数``;
  * 前端异步运行时轮询 ``/api/local/progress?key=<run_id>`` 显示进度条。

注册表是进程内、线程安全的轻量 dict; 完成后保留最后状态 (供前端读到 done),
超过 ``_MAX_KEYS`` 时清理最旧条目。
"""

from __future__ import annotations

import threading
import time
from typing import Any, Dict, List, Optional

__all__ = ["set_progress", "get_progress", "list_progress", "clear_progress"]

_LOCK = threading.Lock()
_PROGRESS: Dict[str, Dict[str, Any]] = {}
_MAX_KEYS = 200


def set_progress(key: str, current: int, total: int, *,
                 node_id: str = "", message: str = "") -> None:
    """写入一条进度 (current/total 自动裁剪到合法范围)。"""
    if not key:
        return
    total_i = max(1, int(total))
    current_i = max(0, min(int(current), total_i))
    with _LOCK:
        _PROGRESS[key] = {
            "key": key,
            "current": current_i,
            "total": total_i,
            "percent": round(current_i * 100.0 / total_i, 1),
            "node_id": str(node_id or ""),
            "message": str(message or ""),
            "updated": time.time(),
        }
        if len(_PROGRESS) > _MAX_KEYS:
            oldest = sorted(_PROGRESS.items(), key=lambda kv: kv[1].get("updated", 0))
            for old_key, _ in oldest[: len(_PROGRESS) - _MAX_KEYS]:
                _PROGRESS.pop(old_key, None)


def get_progress(key: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        item = _PROGRESS.get(str(key))
        return dict(item) if item else None


def list_progress(limit: int = 50) -> List[Dict[str, Any]]:
    with _LOCK:
        items = [dict(v) for v in _PROGRESS.values()]
    items.sort(key=lambda x: x.get("updated", 0), reverse=True)
    return items[: max(1, int(limit))]


def clear_progress(key: Optional[str] = None) -> int:
    """清空单个 key 或全部; 返回清理数量。"""
    with _LOCK:
        if key is None:
            n = len(_PROGRESS)
            _PROGRESS.clear()
            return n
        return 1 if _PROGRESS.pop(str(key), None) is not None else 0
