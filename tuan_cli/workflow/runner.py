"""Coze 式工作流 CLI 运行器（Python 重写）。

从 JSON 文件/字符串运行一个 Coze 风格 workflow，打印事件流与最终输出。
可用作 `python -m tuan_cli.workflow.runner <workflow.json> [--input k=v ...]`。

示例::

    python -m tuan_cli.workflow.runner demo.json --input topic=编程
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Dict, Optional

from .model import workflow_from_dict


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="tuan-workflow",
                                description="运行 Coze 风格工作流 JSON")
    p.add_argument("workflow", help="workflow JSON 文件路径或内联 JSON")
    p.add_argument("--input", action="append", default=[],
                   help="输入变量 k=v（可多次）")
    p.add_argument("--model", default="deepseek-chat", help="LLM 模型名")
    p.add_argument("--base", default=None, help="LLM base URL（默认读 TUAN_LLM_BASE）")
    p.add_argument("--key", default=None, help="LLM API Key（默认读 TUAN_LLM_KEY）")
    p.add_argument("--json-out", action="store_true", help="输出结构化 JSON 而非文本流")
    args = p.parse_args(argv)

    text = args.workflow
    if not text.lstrip().startswith("{"):
        try:
            with open(text, "r", encoding="utf-8") as f:
                text = f.read()
        except OSError as e:
            print(f"无法读取工作流文件: {e}", file=sys.stderr)
            return 2
    wf_dict = json.loads(text)
    wf = workflow_from_dict(wf_dict)

    inputs: Dict[str, Any] = {}
    for kv in args.input:
        if "=" in kv:
            k, v = kv.split("=", 1)
            inputs[k] = v

    def llm_fn(model, messages, stream, temperature):
        import os
        import urllib.request
        base = (args.base or os.environ.get("TUAN_LLM_BASE", "")).rstrip("/")
        key = args.key or os.environ.get("TUAN_LLM_KEY", "")
        if not base or not key:
            return "（未配置 LLM，请设置 TUAN_LLM_BASE/TUAN_LLM_KEY 或 --base/--key）"
        body = json.dumps({"model": model, "messages": messages,
                           "temperature": temperature, "stream": False}).encode("utf-8")
        req = urllib.request.Request(f"{base}/chat/completions", data=body,
                                     headers={"Content-Type": "application/json",
                                              "Authorization": f"Bearer {key}"},
                                     method="POST")
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError):
            return json.dumps(data, ensure_ascii=False)

    from . import build_default_engine
    engine = build_default_engine(
        llm_fn=llm_fn,
        knowledge_fn=lambda query, datasets, top_k: [],
        plugin_fn=lambda plugin_id, tool_name, parameters: {
            "status": "not_configured", "plugin_id": plugin_id, "tool_name": tool_name},
        code_fn=lambda code, language, inputs: {"result": "code 执行未接入（需注入沙箱）"},
        db_fn=lambda operation, table, query, params: {"rows": []},
        agent_fn=lambda agent_id, inputs, stream: {"result": "agent 未接入（需注入子智能体）"},
        chatflow_fn=lambda workflow_id, inputs: {"result": "chatflow 未接入（需注入子工作流）"},
        loop_fn=lambda body, count, state, node: {"results": []},
    )
    events = []
    for ev in engine.run(wf, inputs):
        events.append({"type": ev.type, "node_id": ev.node_id, "data": ev.data})
        if not args.json_out:
            if ev.type in ("node_start", "node_finish", "end", "error"):
                line = f"[{ev.type}] {ev.node_id}"
                if ev.type == "end":
                    line += f" -> {json.dumps(ev.data, ensure_ascii=False)}"
                if ev.type == "error":
                    line += f" -> {ev.data.get('error', '')}"
                print(line)
    if args.json_out:
        print(json.dumps({"events": events}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
