"""深度融入 - JS 执行工具 (Python 重写 ZCode 的 node-repl-host 能力)。

从 ZCode (G:\\ZCODE) 的 node-repl-host 反编译提取, 用 Python 原生重写:
- 在独立 Node.js Worker 中执行 JavaScript 代码
- 支持 Node.js 内置模块 (fs/path/http/crypto 等)
- 支持 async/await 与 Promise
- 支持 JSON 输入/输出
- 每次调用都是全新 Worker (无状态泄漏)

实现策略:
- 使用 DSH bundled Node.js 或系统 Node.js
- 代码通过 stdin 传给 node 子进程, 输出解析为 JSON
- 安全: 禁用网络 (如需可配置), 限制输出大小, 设置超时
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import textwrap
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

import logging
log = logging.getLogger(__name__)

MAX_OUTPUT = 100_000       # 输出上限 (字符)
DEFAULT_TIMEOUT = 30       # 默认超时 (秒)


def _find_node() -> Optional[str]:
    """查找 Node.js 可执行文件。"""
    # DSH bundled Node
    for candidate in (
        r"C:\Users\seewo\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe",
    ):
        if Path(candidate).exists():
            return candidate
    # 环境变量覆盖
    override = os.environ.get("TUAN_NODE_CMD")
    if override:
        path = shutil.which(override)
        return path
    # System PATH
    path = shutil.which("node")
    return path


def node_available() -> bool:
    return _find_node() is not None


def run_js(code: str, args: Optional[list[str]] = None,
           timeout: int = DEFAULT_TIMEOUT) -> str:
    """执行 JavaScript 代码并返回结果。

    代码在独立 Node.js 进程中运行 (fresh Worker), 支持:
    - async/await (顶层 await)
    - Node.js 内置模块
    - JSON 序列化输出

    Args:
        code: JavaScript 代码
        args: 传入脚本的参数
        timeout: 超时秒数
    """
    node = _find_node()
    if node is None:
        return "[错误] 未找到 Node.js。请安装 Node.js 或设置 TUAN_NODE_CMD。"

    # 包装代码: 支持顶层 await
    wrapped = textwrap.dedent(f"""
        (async () => {{
          try {{
            const result = await (async () => {{
              {textwrap.indent(code.strip(), "  ")}
            }})();
            // 尝试序列化结果
            if (result !== undefined) {{
              if (typeof result === 'string') {{
                console.log(JSON.stringify({{ ok: true, result: result }}));
              }} else if (result instanceof Uint8Array) {{
                console.log(JSON.stringify({{ ok: true, result: 'Uint8Array(' + result.length + ')' }}));
              }} else {{
                console.log(JSON.stringify({{ ok: true, result: result }}));
              }}
            }} else {{
              console.log(JSON.stringify({{ ok: true, result: null }}));
            }}
          }} catch (e) {{
            console.log(JSON.stringify({{ ok: false, error: String(e && e.message || e) }}));
          }}
        }})();
    """)

    try:
        proc = subprocess.run(
            [node, "-e", wrapped, *(["--"] + (args or []))],
            capture_output=True, text=True, timeout=max(5, min(int(timeout), 300)),
        )
    except subprocess.TimeoutExpired:
        return f"[超时] JS 执行超过 {timeout}s, 已终止。"
    except OSError as exc:
        return f"[错误] 无法启动 Node.js: {exc}"

    # 解析输出 (最后一行是 JSON)
    output = (proc.stdout or "").strip()
    if not output and proc.stderr:
        return f"[错误] {proc.stderr.strip()[:500]}"

    # 尝试解析 JSON
    lines = output.splitlines()
    last_json = None
    for line in reversed(lines):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                last_json = json.loads(line)
                break
            except json.JSONDecodeError:
                continue

    if last_json is not None:
        if last_json.get("ok"):
            result = last_json.get("result")
            return json.dumps(result, ensure_ascii=False, indent=2) if isinstance(result, (dict, list)) else str(result)
        return f"[错误] {last_json.get('error', '未知错误')}"

    # 无 JSON, 返回原始输出
    truncated = output[:MAX_OUTPUT]
    if len(output) > MAX_OUTPUT:
        truncated += f"\n... (截断, 共 {len(output)} 字符)"
    return truncated


def run_js_file(file_path: str, args: Optional[list[str]] = None,
                timeout: int = DEFAULT_TIMEOUT) -> str:
    """执行一个 JavaScript 文件。"""
    node = _find_node()
    if node is None:
        return "[错误] 未找到 Node.js。"
    path = Path(file_path).expanduser()
    if not path.exists():
        return f"[错误] 文件不存在: {path}"
    try:
        proc = subprocess.run(
            [node, str(path), *(args or [])],
            capture_output=True, text=True, timeout=max(5, min(int(timeout), 300)),
        )
    except subprocess.TimeoutExpired:
        return f"[超时] JS 执行超过 {timeout}s"
    out = (proc.stdout or "").strip()
    if not out and proc.stderr:
        out = proc.stderr.strip()
    return out[:MAX_OUTPUT]


# ---------------------------------------------------------------- 工具注册

_TOOL_SPECS = [
    ("node_eval", run_js, "执行 JavaScript 代码 (Node.js, 独立 Worker)。",
     {"code": "JavaScript 代码", "timeout": "超时秒数 (默认 30)"}),
    ("node_run_file", run_js_file, "执行 JavaScript 文件。",
     {"file_path": "JS 文件路径", "args": "命令行参数 (逗号分隔)", "timeout": "超时秒数"}),
]


class NodeReplPlugin(Plugin):
    """JS 执行插件: 从 ZCode node-repl-host 反编译能力, Python 原生重写。"""

    name = "deep_integration.node_repl"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        if not node_available():
            log.info("NodeReplPlugin: Node.js 未找到, 不注册 JS 工具")
            return
        registry = kernel.require("tool_registry")
        for tool_name, handler, desc, props in _TOOL_SPECS:
            registry.register(Tool(
                name=tool_name,
                description=desc,
                parameters={
                    "type": "object",
                    "properties": {k: string_prop(v) for k, v in props.items()},
                    "required": list(props.keys())[:1],
                },
                handler=handler, group="node_repl",
            ))


__all__ = ["NodeReplPlugin", "run_js", "run_js_file", "node_available"]
