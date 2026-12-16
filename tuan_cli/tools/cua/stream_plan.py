"""核心：逐行流式规划—校验—执行—验证循环。

模型每输出一行就立即 parse → safety_gate → executor，不等整段回复结束；
第一行点击可以落在视觉模型还在生成余下回答的时候。感知新鲜帧回灌，
直到模型吐出 done 或用户打断。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Optional

from .protocol import Command, LineStreamParser
from .executor import ExecResult
from .interrupt import InterruptController

@dataclass
class RunReport:
    commands: int = 0
    executed: int = 0
    skipped: int = 0
    denied: int = 0
    first_action_ms: float = 0.0
    total_ms: float = 0.0
    reason: str = ""
    trace: list[dict] = field(default_factory=list)

class StreamEngine:
    def __init__(self, gate: Any, executor: Any, controller: InterruptController,
                 perception: Any = None, verbose: bool = False) -> None:
        self.gate = gate
        self.executor = executor
        self.controller = controller
        self.perception = perception
        self.verbose = verbose

    def run_text(self, text: str, epoch: Optional[int] = None) -> RunReport:
        return self.run(lambda: iter(text.splitlines(keepends=True)), epoch=epoch)

    def run(self, chunks_factory: Callable[[], Iterable[str]],
            epoch: Optional[int] = None) -> RunReport:
        """chunks_factory 返回模型流式输出的 token 块迭代器。"""
        t0 = time.monotonic()
        ep = self.controller.epoch() if epoch is None else epoch
        rep = RunReport()
        parser = LineStreamParser()
        first = True
        for chunk in chunks_factory():
            if not self.controller.is_valid(ep):
                rep.reason = "interrupted"
                break
            for cmd in parser.feed(chunk):
                done = self._step(cmd, ep, rep, t0, first)
                first = False
                if done:
                    rep.reason = "done"
                    break
            if rep.reason:
                break
        else:
            for cmd in parser.flush():
                if self._step(cmd, ep, rep, t0, first):
                    rep.reason = "done"
                    break
        if not rep.reason:
            rep.reason = "stream_ended"
        rep.total_ms = (time.monotonic() - t0) * 1000
        return rep

    def _step(self, cmd: Command, ep: int, rep: RunReport, t0: float, first: bool) -> bool:
        rep.commands += 1
        if cmd.name == "stop":
            self.controller.stop("model_stop")
            rep.reason = "stop"
            return True
        if cmd.name == "done":
            rep.trace.append({"cmd": "done", "decision": "done"})
            return True
        # 逐条过闸门，不等整段回复
        d = self.gate.check(cmd, ep, self.executor.mode)
        if not d.allowed:
            rep.denied += 1
            rep.trace.append({"cmd": cmd.to_line(), "decision": "deny", "reason": d.reason})
            return False
        if d.pause_seconds and not self.controller.wait(d.pause_seconds):
            rep.reason = "interrupted_during_confirm_pause"
            return True
        if not self.controller.is_valid(ep):
            rep.skipped += 1
            rep.trace.append({"cmd": cmd.to_line(), "decision": "stale"})
            return False
        r: ExecResult = self.executor.execute(cmd, ep, self.controller)
        if r.ok and not r.skipped:
            self.gate.note_executed()
            rep.executed += 1
            if first:
                rep.first_action_ms = (time.monotonic() - t0) * 1000
        else:
            rep.skipped += 1
        rep.trace.append({"cmd": cmd.to_line(), "decision": "allow" if r.ok else "fail",
                          "mode": r.mode, "detail": r.detail})
        # 新画面回灌：只有变化帧才进入下一轮上下文
        if self.perception is not None:
            self.perception.observe(reason="post_action_verify")
        return False
