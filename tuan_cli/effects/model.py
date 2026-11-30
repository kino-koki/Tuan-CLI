"""效应模型: 一条命令对世界造成的可枚举后果。"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, IntEnum


class Severity(IntEnum):
    """裁决强度。数值可比, 便于「只升不降」的单调合并。"""

    ALLOW = 0
    ASK = 1
    DENY = 2

    @property
    def label(self) -> str:
        return {0: "allow", 1: "ask", 2: "deny"}[int(self)]


class EffectKind(str, Enum):
    READ = "read"
    WRITE = "write"
    DELETE = "delete"
    EXEC = "exec"
    NET = "net"
    PERSIST = "persist"


@dataclass(frozen=True)
class Effect:
    """一个后果。``kind`` 说做什么, ``target`` 说对谁做。"""

    kind: EffectKind
    target: str = ""
    recursive: bool = False
    # 目标含变量/通配/命令替换, 静态不可确定 —— 保守处理, 不当成"工作区内"
    dynamic: bool = False
    # 该效果来自解释器内联载荷 (bash -c / python -c), 用于提示"隔着解释器"
    via_interpreter: bool = False
    note: str = ""

    def describe(self) -> str:
        flag = " (递归)" if self.recursive else ""
        dyn = " (动态目标)" if self.dynamic else ""
        tgt = self.target or "-"
        return f"{self.kind.value}{flag}: {tgt}{dyn}"


@dataclass
class EffectSet:
    """一条命令展开后的全部后果 + 是否可静态判定。"""

    command: str = ""
    effects: list[Effect] = field(default_factory=list)
    opaque: bool = False
    # 连分词都失败了 (引号/转义不闭合) —— 与"解释器内联代码不可静态分析"分开:
    # 前者说明我们根本没读懂这条命令, 不能当良性; 后者只是有一层看不见。
    unparsed: bool = False
    notes: list[str] = field(default_factory=list)
    # 解析阶段认为"这条命令自己写了再执行"的路径, 由 policy 用作 RCE 判据
    written_paths: set[str] = field(default_factory=set)

    def add(self, effect: Effect) -> None:
        if effect.kind in (EffectKind.WRITE, EffectKind.PERSIST) and effect.target:
            self.written_paths.add(effect.target)
        self.effects.append(effect)

    def by_kind(self, kind: EffectKind) -> list[Effect]:
        return [e for e in self.effects if e.kind is kind]

    def kinds(self) -> set[EffectKind]:
        return {e.kind for e in self.effects}

    def summary(self) -> str:
        if not self.effects:
            return "无副作用" if not self.opaque else "无法静态确定"
        return "; ".join(e.describe() for e in self.effects[:6]) + (
            f"; …共 {len(self.effects)} 项" if len(self.effects) > 6 else ""
        )


@dataclass
class Decision:
    """效应层裁决。``rule`` 是稳定的规则号, 进审计日志便于事后追责。"""

    severity: Severity = Severity.ALLOW
    reasons: list[tuple[str, str]] = field(default_factory=list)
    effects: EffectSet = field(default_factory=EffectSet)
    advisor_note: str = ""
    needs_isolation: bool = False
    # 这条后果**不能裸跑**: 要有"人点头"或"真隔离兜住"其中之一。
    # 与 needs_isolation 的区别: 后者只是"隔离会更安全", 前者是"不满足就拒绝执行"
    containment_required: bool = False


    @property
    def allowed(self) -> bool:
        return self.severity is Severity.ALLOW

    def explain(self) -> str:
        lines = [f"[{self.severity.label}] {self.effects.summary()}"]
        for rule, text in self.reasons:
            lines.append(f"  - {rule}: {text}")
        if self.advisor_note:
            lines.append(f"  - advisor: {self.advisor_note}")
        return "\n".join(lines)

    def require_containment(self) -> "Decision":
        """标记: 该后果需人点头或被真隔离兜住, 两者都没有就不能执行。"""
        self.containment_required = True
        return self

    def raise_to(self, severity: Severity, rule: str, text: str) -> "Decision":
        """只升不降地合并。任何来源 (含学习器/模型) 都不能把结论放松。"""
        if severity > self.severity:
            self.severity = severity
        self.reasons.append((rule, text))
        return self
