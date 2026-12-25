# -*- coding: utf-8 -*-
"""自然语言任务 → 屏幕完成条件的可解释编译（不调模型、不瞎猜）。

v76 的 ``TaskContract`` 要求调用方手写 ``Criterion`` 列表，这在体验上是
一个真实断点：用户说"导出报表，看到导出成功"，还得自己把它翻译成
``Criterion("ocr_contains", "导出成功")``。本模块把这一步做成**纯规则、
可解释、诚实标注置信度**的编译，绝不假装懂语义：

- 引号 / 书名号里的文案 → ``ocr_contains``，``confidence=high``
- "出现/显示/看到/提示/直到 X" → ``ocr_contains``，``confidence=medium``
- "打开/启动/切换到 X" → ``ax_contains``，``confidence=medium``
- **没有任何屏幕证据线索** → ``confidence=unknown``、``criteria=()``，
  assumptions 明写原因并请人显式给完成条件；不推断、不静默套
  ``frame_changed`` 蒙混过关

编译结果带 ``source`` 与 ``assumptions``，每次都可复核"为什么推出这条"。
显式 ``set_contract()`` 永远优先于自动编译。不存像素、不参与执行裁决。

用法::

    from tuan_cli.tools.cua.contract_compiler import ContractCompiler
    c = ContractCompiler().compile('导出报表，直到显示"导出成功"')
    c.confidence, c.criteria, c.assumptions
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .task_contract import Criterion

#: 引号类证据：置信度高，因为用户明确圈出了要看到的文字
_QUOTED = (
    re.compile(r"「([^」]{1,40})」"),
    re.compile(r"“([^”]{1,40})”"),
    re.compile(r"《([^》]{1,40})》"),
    re.compile(r'"([^"\n]{1,40})"'),
    re.compile(r"'([^'\n]{1,40})'"),
)
#: 证据从句：用户描述了"屏幕上会出现什么"
_EVIDENCE = re.compile(
    r"(?:直到|等到|出现|显示出|显示|看到|提示|弹出|展示|"
    r"shows?|displays?|appears?|until)\s*([^\s，。,.！!？?；;]{1,30})",
    re.I)
#: 切换/打开类：目标是一个窗口或控件名，用 ax_contains 更贴切
_SWITCH = re.compile(
    r"(?:打开|启动|切换到|切到|open|launch|switch\s+to)\s*"
    r"([^\s，。,.！!？?；;]{1,30})", re.I)

#: 明显的标点/虚词尾部，避免把"直到成功，"收进 value
_TAIL = re.compile(r"[，。,.！!？?；;：:\s]+$")
_MAX_CRITERIA = 3


def _clean(s: str) -> str:
    return _TAIL.sub("", (s or "").strip())


@dataclass(frozen=True)
class Compilation:
    """一次编译的可复核结果。"""
    goal: str = ""
    criteria: tuple[Criterion, ...] = ()
    confidence: str = "unknown"   # high | medium | unknown
    source: str = "no_evidence"   # quoted | evidence_clause | switch_clause | no_evidence
    assumptions: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"goal": self.goal,
                "criteria": [c.to_dict() for c in self.criteria],
                "confidence": self.confidence, "source": self.source,
                "assumptions": list(self.assumptions),
                "compilable": bool(self.criteria)}

    def criteria_list(self) -> list[Criterion]:
        return list(self.criteria)


class ContractCompiler:
    """纯规则编译器；无网络、无模型、无随机性，同输入必同输出。"""
    name = "contract_compiler"

    def compile(self, text: str) -> Compilation:
        goal = str(text or "").strip()
        if not goal:
            return Compilation(goal, (), "unknown", "no_evidence",
                               ("空任务文本，无法编译完成条件",))
        base = ("自动编译是启发式：只按文本线索推断屏幕断言，不保证语义正确；"
                "显式 set_contract() 优先")

        # ① 引号证据优先：用户明确圈出的文案最可信
        quoted: list[str] = []
        for pat in _QUOTED:
            for m in pat.finditer(goal):
                v = _clean(m.group(1))
                if v and v not in quoted:
                    quoted.append(v)
        if quoted:
            criteria = tuple(Criterion("ocr_contains", v)
                             for v in quoted[:_MAX_CRITERIA])
            return Compilation(goal, criteria, "high", "quoted",
                               (base, "引号/书名号内文案视为应在屏幕上出现的文本",
                                "最多取 %d 条，超出部分不静默忽略" % _MAX_CRITERIA
                                if len(quoted) > _MAX_CRITERIA
                                else "共 %d 条引号线索" % len(quoted)))

        # ② 证据从句
        m_ev = _EVIDENCE.search(goal)
        if m_ev:
            v = _clean(m_ev.group(1))
            if v:
                return Compilation(
                    goal, (Criterion("ocr_contains", v),), "medium",
                    "evidence_clause",
                    (base, "把 '出现/显示/直到' 的宾语视为 OCR 应包含的文本",
                     "这是文本启发式，可能命中非界面文字，需屏幕证据核实"))

        # ③ 打开/切换类
        m_sw = _SWITCH.search(goal)
        if m_sw:
            v = _clean(m_sw.group(1))
            if v:
                return Compilation(
                    goal, (Criterion("ax_contains", v),), "medium",
                    "switch_clause",
                    (base, "把 '打开/切换到' 的宾语视为应出现在控件树/窗口名中",
                     "若该应用不使用结构化控件树，请显式改用 ocr_contains"))

        # ④ 无线索：诚实 unknown，不套 frame_changed 蒙混
        return Compilation(
            goal, (), "unknown", "no_evidence",
            (base,
             "任务里没有可核实的屏幕证据线索（引号文案 / 出现·显示·直到 / 打开·切换）",
             "不推断完成条件：请显式 set_contract()，或把完成标志写进任务文本"))
