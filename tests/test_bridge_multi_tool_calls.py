# -*- coding: utf-8 -*-
"""LoopProviderBridge 多 tool_calls 的真实回归。

旧实现: `有 tool_calls -> 执行第一个 (简化: arch Loop 单工具/步)`,
一轮里其余并行工具调用被静默丢弃; 且 _execute 自造 `bridge-xxxx` id,
与 assistant.tool_calls 的原始 id 不匹配 (违反 OpenAI 工具协议)。

本测试用带 _execute_tools 的 mock agent 锁定: 全部调用逐步消费、顺序、
id 对齐、模型调用次数、畸形/超限项如实计数。
"""
from __future__ import annotations

from typing import Any

from tuan_cli.arch.execution import BaseAgentLoop, LoopContext, LoopProviderBridge, LoopResult


class _TC:
    def __init__(self, id: str, name: str, args: str = "{}"):
        self.id, self.name, self.arguments = id, name, args


class _Result:
    def __init__(self, content: str = "", tool_calls=None):
        self.content, self.tool_calls = content, tool_calls


class _Config:
    def __init__(self):
        self._data: dict[str, Any] = {"agent.max_iterations": 20}

    def get(self, key, default=None):
        return self._data.get(key, default)


class _Registry:
    def schemas(self, **kw):
        return []


class _Agent:
    """能返回多个 tool_calls、且真正执行 _execute_tools 的 mock。"""

    def __init__(self, rounds):
        # rounds: list[list[_TC] | str]; str 表示 finish 的 answer
        self.rounds = rounds
        self.messages: list[dict[str, Any]] = []
        self.config = _Config()
        self.registry = _Registry()
        self.exclude_tools = set()
        self.chat_calls = 0
        self.executed: list[dict[str, str]] = []

    def effective_tool_set(self):
        return set()

    def _chat_with_retry(self, messages, tools=None, stream=True,
                         on_token=None, on_reason=None):
        i = self.chat_calls
        self.chat_calls += 1
        if i >= len(self.rounds):
            return _Result(content="done")
        r = self.rounds[i]
        if isinstance(r, str):
            return _Result(content=r)
        return _Result(tool_calls=r)

    def _session_append(self, kind, **kw):
        pass

    def _execute_tools(self, calls, on_tool=None, on_tool_result=None):
        for c in calls:
            fid = c["id"]
            name = c["function"]["name"]
            args = c["function"].get("arguments", "{}")
            self.executed.append({"id": fid, "name": name, "args": args})
            self.messages.append({"role": "tool", "tool_call_id": fid,
                                  "content": f"result-of-{name}"})


class _StepLoop(BaseAgentLoop):
    """与 arch.ReActLoop 同构的最小驱动: decide -> execute -> observe。"""
    name = "step"

    def run(self, ctx: LoopContext) -> LoopResult:
        answer = ""
        n = 0
        for _ in range(ctx.max_steps):
            d = ctx.decide_fn([])
            if d.get("action") == "finish" or d.get("finish"):
                answer = d.get("answer", "")
                break
            ctx.execute_fn(d.get("tool", ""), d.get("args", {}))
            n += 1
        return LoopResult(success=True, steps=n, final_answer=answer)


def _run(rounds, max_iterations=30):
    agent = _Agent(rounds)
    bridge = LoopProviderBridge(_StepLoop())
    answer = bridge.run_loop(agent, "go", stream=False,
                             max_iterations=max_iterations)
    return agent, bridge, answer


def _calls(prefix, n):
    return [_TC(f"call-{prefix}-{i}", f"tool_{prefix}_{i}",
                '{"n":%d}' % i) for i in range(n)]


def test_all_tool_calls_executed_in_order():
    rounds = [_calls("a", 3), "done"]
    agent, bridge, answer = _run(rounds)
    assert [e["name"] for e in agent.executed] == [
        "tool_a_0", "tool_a_1", "tool_a_2"]
    assert answer == "done"
    assert agent.chat_calls == 2   # pending 消费不重新调模型
    s = bridge.stats()
    assert s["executed_tool_calls"] == 3 and s["dropped_tool_calls"] == 0
    assert s["error_count"] == 0


def test_tool_call_ids_match_assistant_message():
    rounds = [_calls("b", 2), "done"]
    agent, _, _ = _run(rounds)
    # finish 轮也会追加一条 assistant 消息; 只取带 tool_calls 的那条
    assistant = [m for m in agent.messages
                 if m.get("role") == "assistant" and m.get("tool_calls")]
    assert len(assistant) == 1
    ids = [tc["id"] for tc in assistant[0]["tool_calls"]]
    tool_msgs = [m for m in agent.messages if m.get("role") == "tool"]
    assert ids == ["call-b-0", "call-b-1"]
    assert [m["tool_call_id"] for m in tool_msgs] == ids
    assert [m["content"] for m in tool_msgs] == [
        "result-of-tool_b_0", "result-of-tool_b_1"]


def test_multiple_rounds_of_multi_calls():
    rounds = [_calls("c", 2), _calls("d", 3), "all done"]
    agent, bridge, answer = _run(rounds)
    assert len(agent.executed) == 5
    assert [e["name"] for e in agent.executed] == [
        "tool_c_0", "tool_c_1", "tool_d_0", "tool_d_1", "tool_d_2"]
    assert agent.chat_calls == 3
    assert answer == "all done"
    assert bridge.stats()["executed_tool_calls"] == 5


def test_malformed_items_counted_not_executed():
    good = _calls("e", 1)
    rounds = [[{"function": {"name": ""}},
               {"no_function": 1},
               good[0],
               "not-a-dict"], "done"]
    agent, bridge, _ = _run(rounds)
    assert [e["id"] for e in agent.executed] == ["call-e-0"]
    assert bridge.stats()["dropped_tool_calls"] == 3


def test_over_limit_is_bounded_and_counted():
    rounds = [_calls("f", 20), "done"]
    agent, bridge, _ = _run(rounds, max_iterations=40)
    assert len(agent.executed) == 16
    assert [e["name"] for e in agent.executed][:2] == ["tool_f_0", "tool_f_1"]
    assert bridge.stats()["dropped_tool_calls"] == 4
    assert bridge.stats()["executed_tool_calls"] == 16


def test_no_tool_calls_finishes_immediately():
    rounds = ["plain answer"]
    agent, bridge, answer = _run(rounds)
    assert answer == "plain answer"
    assert agent.executed == []
    assert bridge.stats()["executed_tool_calls"] == 0


def test_all_malformed_finishes_without_error():
    # 整轮 tool_calls 都畸形: 保守终止 (不猜、不循环重问), 但如实计丢弃数
    rounds = [[{"function": {"name": ""}}, 42], "ok"]
    agent, bridge, answer = _run(rounds)
    assert answer == ""
    assert agent.executed == []
    assert agent.chat_calls == 1
    assert bridge.stats()["dropped_tool_calls"] == 2
    assert bridge.stats()["error_count"] == 0
