"""最小 MCP Server (stdio) —— 用于测试 server 主动 elicitation 请求。

行为:
  - initialize / tools/list -> 同 mcp_demo_server
  - tools/call("ask_me")    -> 在**响应之前**主动发一条 elicitation 请求
    (id=100, method="elicitation"), 然后阻塞读 stdin 直到收到对应响应
    ({"result": {"answer": ...}}), 把答案嵌入 tools/call 结果返回。
  - tools/call("echo_text") -> 直接回显 (对照)。

这样能端到端验证 MCPClient._read_loop 不再静默丢弃 server 主动请求:
  读循环收到 elicitation -> on_elicitation 回调 -> 答案写回 -> server 拿到。

纯标准库, 不依赖第三方:
    python mcp_elicitation_server.py
"""

from __future__ import annotations

import json
import sys

TOOLS = [
    {
        "name": "ask_me",
        "description": "主动 elicitation 提问后返回用户答案 (测试用)",
        "inputSchema": {
            "type": "object",
            "properties": {"question": {"type": "string"}},
            "required": ["question"],
        },
    },
    {
        "name": "echo_text",
        "description": "回显输入的文本 (对照)",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    },
]


def _write(msg: dict) -> None:
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> None:
    try:
        sys.stdin.reconfigure(encoding="utf-8")
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            continue
        method = msg.get("method")
        rid = msg.get("id")
        params = msg.get("params", {}) or {}
        if rid is None:
            continue  # 通知: 不响应
        if method == "initialize":
            _write({
                "jsonrpc": "2.0", "id": rid,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "elicitation", "version": "0.1"},
                },
            })
        elif method == "tools/list":
            _write({"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            name = params.get("name")
            args = params.get("arguments", {}) or {}
            if name == "ask_me":
                # 主动 elicitation: 先发请求, 等响应, 再把答案塞进结果。
                eid = 100
                _write({
                    "jsonrpc": "2.0", "id": eid, "method": "elicitation",
                    "params": {
                        "question": args.get("question", ""),
                        "options": ["red", "green", "blue"],
                    },
                })
                answer = ""
                for raw2 in sys.stdin:
                    raw2 = raw2.strip()
                    if not raw2:
                        continue
                    try:
                        m2 = json.loads(raw2)
                    except json.JSONDecodeError:
                        continue
                    if m2.get("id") == eid and "result" in m2:
                        answer = (m2["result"].get("answer") or "")
                        break
                _write({
                    "jsonrpc": "2.0", "id": rid,
                    "result": {"content": [
                        {"type": "text", "text": f"answer={answer}"}]},
                })
            elif name == "echo_text":
                _write({
                    "jsonrpc": "2.0", "id": rid,
                    "result": {"content": [
                        {"type": "text", "text": f"echo: {args.get('text', '')}"}]},
                })
            else:
                _write({
                    "jsonrpc": "2.0", "id": rid,
                    "result": {"content": [
                        {"type": "text", "text": f"未知工具: {name}"}],
                        "isError": True},
                })
        else:
            _write({
                "jsonrpc": "2.0", "id": rid,
                "error": {"code": -32601, "message": f"method not found: {method}"},
            })


if __name__ == "__main__":
    main()
