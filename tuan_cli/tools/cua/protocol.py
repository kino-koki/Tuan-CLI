"""面向行的流式命令协议（Line-oriented Command Language）。

设计要点（对齐 Skydive 复刻方案）：
  - 规划模型不输出 JSON tool call，而是一行一条命令；
  - 一行在换行符处即可用，无需等整段回复结束；
  - 因此任何能吐文本的普通模型都能驱动本 Agent，不要求 function-calling。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

# 命令名 -> 参数名列表；None 表示变长参数
_SPEC: dict[str, list[str] | None] = {
    "move": ["x", "y"],
    "click": ["x", "y"],
    "dblclick": ["x", "y"],
    "rightclick": ["x", "y"],
    "drag": ["x1", "y1", "x2", "y2"],
    "scroll": ["delta"],
    "type": None,          # 其余整段作为文本
    "press": ["key"],
    "hotkey": ["combo"],
    "open": None,          # 应用名 / URL
    "say": None,           # 只播报/标注，不产生副作用
    "mark": ["x", "y", "label"],
    "wait": ["ms"],
    "observe": [],
    "stop": [],
    "done": [],
}

SIDE_EFFECT = {"move", "click", "dblclick", "rightclick", "drag", "scroll",
               "type", "press", "hotkey", "open", "wait"}
# 高风险：必须经二次确认，且执行前暂停数秒
SENSITIVE = {"press"} & {"press"}  # 由 safety_gate 按参数细分（enter 发送、delete 删除）

@dataclass(frozen=True)
class Command:
    name: str
    args: dict[str, Any] = field(default_factory=dict)
    raw: str = ""

    @property
    def has_side_effect(self) -> bool:
        return self.name in SIDE_EFFECT

    def to_line(self) -> str:
        if self.name in ("type", "open", "say"):
            v = str(self.args.get("text", ""))
            return f'{self.name} "{v}"'
        if not self.args:
            return self.name
        return self.name + " " + " ".join(str(v) for v in self.args.values())

def _split(line: str) -> list[str]:
    """支持双引号包裹含空格文本的最小分词器。"""
    out, cur, quoted = [], "", False
    for ch in line.strip():
        if ch == '"':
            quoted = not quoted
        elif ch.isspace() and not quoted:
            if cur:
                out.append(cur); cur = ""
        else:
            cur += ch
    if cur:
        out.append(cur)
    return out

def parse_line(line: str) -> Optional[Command]:
    """解析单行命令；返回 None 表示空行/注释/不可解析（流式执行时安全跳过）。"""
    s = line.strip()
    if not s or s.startswith("#") or s.startswith("//"):
        return None
    parts = _split(s)
    name = parts[0].lower()
    if name not in _SPEC:
        return None
    spec = _SPEC[name]
    rest = parts[1:]
    if spec is None:
        text = " ".join(rest).strip().strip('"')
        return Command(name, {"text": text}, s)
    args: dict[str, Any] = {}
    for i, key in enumerate(spec):
        if i >= len(rest):
            return None
        val: Any = rest[i]
        if key in ("x", "y", "x1", "y1", "x2", "y2", "delta", "ms"):
            try:
                val = int(float(val))
            except ValueError:
                return None
        args[key] = val
    return Command(name, args, s)

def parse_stream(text: str) -> list[Command]:
    out = []
    for ln in text.splitlines():
        c = parse_line(ln)
        if c:
            out.append(c)
    return out

class LineStreamParser:
    """增量解析器：模型 token 逐块到达，遇到换行就吐出一条完整命令。"""
    def __init__(self) -> None:
        self._buf = ""

    def feed(self, chunk: str):
        self._buf += chunk
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            c = parse_line(line)
            if c:
                yield c

    def flush(self):
        if self._buf.strip():
            c = parse_line(self._buf)
            if c:
                yield c
        self._buf = ""
