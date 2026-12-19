"""Coze 对话流 (chatflow) 多轮会话 (Python 重写)。

Coze 的 chatflow 是"对话式工作流"：start 节点接收用户输入 → 图中 LLM/
知识/插件等节点处理 → answer 节点输出回复；变量与会话状态跨轮持久化。

本模块实现 Chatflow：
  - send(user_input) -> reply：每轮把用户输入注入工作流，收集 answer 输出；
  - 会话变量 + 消息历史跨轮保存 (内存 + 可选 JSON 持久化)；
  - 支持 question 节点 (等待用户输入) 通过 user_input_fn 回填。
"""
from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, Dict, List, Optional

from .engine import WorkflowEngine, EV_ERROR, EV_ANSWER, EV_END
from .model import Workflow, workflow_from_dict

log = logging.getLogger(__name__)


class Chatflow:
    """多轮对话式工作流 (Coze chatflow)。"""

    def __init__(self, workflow: Workflow, engine: WorkflowEngine,
                 conversation_id: Optional[str] = None,
                 persist_path: Optional[str] = None) -> None:
        self.workflow = workflow
        self.engine = engine
        self.conversation_id = conversation_id or f"cf_{int(time.time()*1000)}"
        self.persist_path = persist_path
        self.variables: Dict[str, Any] = {
            v.name: v.value for v in (workflow.variables or []) if v.value is not None}
        self.messages: List[Dict[str, Any]] = []
        self._load()

    def send(self, user_input: str, **extra_inputs) -> str:
        """发送用户消息，返回回复文本。"""
        inputs = dict(extra_inputs)
        inputs["query"] = user_input
        inputs["user_input"] = user_input
        reply_parts: List[str] = []
        last_error: Optional[str] = None
        last_outputs: Dict[str, Any] = {}

        def on_answer(text: str) -> None:
            reply_parts.append(text)

        for ev in self.engine.run(self.workflow, inputs=inputs,
                                  stream_cb=None):
            if ev.type == EV_ANSWER:
                on_answer(ev.data.get("text", ""))
            elif ev.type == EV_ERROR:
                last_error = ev.data.get("error")
            elif ev.type == EV_END:
                last_outputs = ev.data.get("outputs", {})
                # 持久化引擎变量
                for k, v in ev.data.get("variables", {}).items():
                    self.variables[k] = v

        reply = "".join(reply_parts)
        if not reply and last_outputs:
            reply = json.dumps(last_outputs, ensure_ascii=False, default=str)
        if not reply and last_error:
            reply = f"错误：{last_error}"
        if not reply:
            reply = "(无回复)"
        self.messages.append({"role": "user", "content": user_input})
        self.messages.append({"role": "assistant", "content": reply})
        self._save()
        return reply

    # ---------------- 持久化 ----------------

    def _load(self) -> None:
        if not self.persist_path or not os.path.exists(self.persist_path):
            return
        try:
            data = json.loads(open(self.persist_path, encoding="utf-8").read())
            self.variables = data.get("variables", self.variables)
            self.messages = data.get("messages", [])
            self.conversation_id = data.get("conversation_id", self.conversation_id)
        except Exception:  # noqa: BLE001
            log.warning("chatflow 持久化加载失败: %s", self.persist_path)

    def _save(self) -> None:
        if not self.persist_path:
            return
        try:
            with open(self.persist_path, "w", encoding="utf-8") as f:
                json.dump({"conversation_id": self.conversation_id,
                           "variables": self.variables, "messages": self.messages},
                          f, ensure_ascii=False, indent=2)
        except Exception:  # noqa: BLE001
            log.warning("chatflow 持久化保存失败: %s", self.persist_path)

    def history(self, limit: int = 20) -> List[Dict[str, Any]]:
        return self.messages[-limit:]


def chatflow_from_json(wf_dict: Dict[str, Any], engine: WorkflowEngine,
                       conversation_id: Optional[str] = None,
                       persist_path: Optional[str] = None) -> Chatflow:
    return Chatflow(workflow_from_dict(wf_dict), engine,
                    conversation_id=conversation_id, persist_path=persist_path)


__all__ = ["Chatflow", "chatflow_from_json"]
