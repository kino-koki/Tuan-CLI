"""转写导出通道 —— Claude Code transcript ``>`` / ``c`` 语义的 Tuan 落地。

CC 在全屏渲染下把整段对话 ``>`` 刷进终端原生 scrollback (供 tmux copy-mode /
Cmd+F 搜索), ``c`` 复制原始 Markdown (避开鼠标选区抓到的硬换行)。但 Tuan 的
prompt_toolkit 全屏由自管 DECSET/DECRST + 双缓冲 diff 驱动, 临时退出备用屏再
重进会触发 ``Renderer.reset()`` 连带禁用 bracketed paste、且与 Hermes 鼠标契约
打架 (见 docs/HERMES_MOUSE_MAPPING.md)。因此这里**只借语义、不照搬实现**:

- ``c`` 复用既有 ``_copy_last_answer`` (剪贴板写原始 Markdown, 无渲染硬换行);
- ``>`` 把转写纯文本落成临时文件 + 同步系统剪贴板, 并在 toast 给出路径;
  文本同样可被 tmux/编辑器搜索, 但不触碰备用屏与渲染状态机。

纯数据函数, 不 import prompt_toolkit, 便于单测注入 fake clipboard。
"""
from __future__ import annotations

import logging
import tempfile
import time
from pathlib import Path
from typing import Any, Iterable, List, Optional

log = logging.getLogger(__name__)

__all__ = ["flatten_lines", "export_transcript", "EXPORT_MAX_LINES"]

EXPORT_MAX_LINES = 5000


def flatten_lines(lines: Iterable[Any]) -> List[str]:
    """把任意事件行归一为可导出的单行纯文本 (跳过 None / 空 / 非标量)。"""
    out: List[str] = []
    for raw in lines:
        if isinstance(raw, str):
            text = raw
        elif isinstance(raw, tuple) and len(raw) == 2:
            text = str(raw[1])
        else:
            continue
        # 先处理 CRLF, 避免 \r 与 \n 各替换一次产生双空格。
        text = text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
        if text.strip():
            out.append(text.rstrip())
    return out[:EXPORT_MAX_LINES]


def export_transcript(lines: Iterable[Any], *,
                      clipboard: Optional[Any] = None) -> dict:
    """导出转写: 写临时 .txt + 可选复制系统剪贴板, 返回结果描述。

    任何异常都降级为 ``{"ok": False, "reason": ...}``, 绝不抛给渲染帧。
    """
    flat = flatten_lines(lines)
    try:
        fd, name = tempfile.mkstemp(prefix="tuan-transcript-", suffix=".txt")
        import os as _os
        with _os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("# Tuan transcript · " + time.strftime("%Y-%m-%d %H:%M:%S") + "\n")
            for line in flat:
                fh.write(line + "\n")
        path = str(Path(name))
    except Exception as exc:  # noqa: BLE001
        log.warning("transcript_export.export_transcript(): 写临时文件失败: %s", exc)
        return {"ok": False, "reason": str(exc), "lines": len(flat),
                "path": "", "copied": False}
    copied = False
    if clipboard is not None and hasattr(clipboard, "set_text"):
        try:
            clipboard.set_text("\n".join(flat))
            copied = True
        except Exception as exc:  # noqa: BLE001 - 无剪贴板环境 (伪终端) 不影响导出
            log.debug("transcript_export.export_transcript(): 剪贴板不可用: %s", exc)
    return {"ok": True, "lines": len(flat), "path": path, "copied": copied}
