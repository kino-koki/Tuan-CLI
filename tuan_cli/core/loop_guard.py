"""loop_guard —— 「错误循环 vs 正确 loop」判别器 (长程驱动的心智核心)。

长程自主驱动 (见 :mod:`tuan_cli.core.loop_driver`, 最长 24h) 最大的风险不是
"跑得久", 而是"在原地打转还以为在推进": 模型反复输出同一段话、反复调同一个
工具、或 A→B→A→B 振荡, 白烧几十轮预算却零进展。人类的"看一眼就知道卡了"
在这里被拆成可计算的启发式。

设计原则 (与全仓安全语义一致):
  * **判别, 不武断终止** —— 检出错误循环时, 默认产出「纠偏指令」让驱动器把
    模型拉回正轨 (自动纠错), 而非直接杀掉; 只有连续多次纠偏仍无效才升级。
  * **区分"重复"与"收敛"** —— 正确的 loop (迭代逼近) 每轮输出/工具参数/产物
    都在演进; 错误的循环则是**状态不再变化**。判据是"变化量", 不是"轮数"。
  * **可观测 + 可测试** —— 每个 verdict 带命中信号与证据, 便于单测与日志审计。

判据分三层 (任一命中即判错误循环, 但置信度/纠偏力度不同):
  1. **输出停滞** —— 最近 K 轮归一化输出签名几乎不变 (收敛 vs 复读)。
  2. **动作停滞** —— 工具调用指纹 (工具名+参数) 连续重复 / 在小集合里打转。
  3. **振荡** —— 签名序列呈 A→B→A→B 或 A→B→C→A→B→C 周期 (用周期检测)。
排除项 (不算错误循环, 避免误杀正确 loop):
  * 显式完成标记 (markers.is_done) → 任务真完成, 非循环。
  * 产物在增长 (新文件/新 artifacts) → 即使文本相似也是在推进。
  * 工具参数在单调推进 (如行号递增、路径推进) → 有方向的努力。
"""

from __future__ import annotations

import enum
import re
import zlib
from dataclasses import dataclass, field
from typing import Any, List, Optional, Sequence, Tuple

from .markers import is_done


# ---------------------------------------------------------------------------
# 判别结果
# ---------------------------------------------------------------------------

class LoopVerdict(str, enum.Enum):
    """单次体检的结论。"""

    OK = "ok"                  # 正常推进 (或信息不足, 不下判断)
    STUCK = "stuck"            # 错误循环 (原地打转), 需纠偏
    OSCILLATING = "oscillating"  # 振荡 (A→B→A→B), 需纠偏
    PROGRESS = "progress"      # 明确在推进 (产物/参数演进), 鼓励继续
    DONE = "done"              # 模型显式声明完成 (非循环)


@dataclass
class LoopCheck:
    """一次体检的完整结论 (供驱动器决策 + 日志审计)。"""

    verdict: LoopVerdict
    confidence: float = 0.0          # 0~1, 越高越确信"卡住"
    signals: List[str] = field(default_factory=list)   # 命中的信号名
    evidence: str = ""               # 人可读证据 (如"最近 4 轮输出签名相同")
    correction_hint: str = ""        # 纠偏指令 (STUCK/OSCILLATING 时给出)

    @property
    def needs_correction(self) -> bool:
        return self.verdict in (LoopVerdict.STUCK, LoopVerdict.OSCILLATING)

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict.value,
            "confidence": round(self.confidence, 3),
            "signals": self.signals,
            "evidence": self.evidence,
            "correction_hint": self.correction_hint,
        }


# ---------------------------------------------------------------------------
# 单轮观测
# ---------------------------------------------------------------------------

_WS_RE = re.compile(r"\s+")
_PUNCT_RE = re.compile(r"[^\w\u4e00-\u9fff]+", re.UNICODE)


def output_signature(text: str) -> str:
    """归一化输出的稳定签名。

    归一化: 去首尾空白、去标点、压缩空白后**去掉所有空格**、转小写 —— 让"措辞微调
    (标点/空格/分段不同) 但语义重复"的两轮落到同一签名 (复读检测的关键), 而真正
    的新内容不会。对 CJK 尤其重要: 中文无词边界, 逗号/空格的有无纯属噪声。
    用 crc32 而非完整串, 控制长程驱动的内存占用 (24h 可能数千轮)。
    """
    if not text:
        return ""
    norm = _PUNCT_RE.sub(" ", text.strip().lower())
    norm = _WS_RE.sub("", norm)  # 去掉全部空白 (复读检测只看内容, 不看词边界)
    return f"{zlib.crc32(norm.encode('utf-8', 'ignore')):08x}"


def action_signature(tool_name: str, tool_args: Any) -> str:
    """工具调用指纹 = 工具名 + 稳定化的参数签名。

    参数做键排序 + 归一化, 让"同工具同参"的两轮落到同一指纹 (动作停滞的
    关键信号)。dict/list 都按稳定序展开。
    """
    name = (tool_name or "").strip().lower()
    body = _stable_repr(tool_args)
    return f"{name}:{zlib.crc32(body.encode('utf-8', 'ignore')):08x}"


def _stable_repr(value: Any) -> str:
    """稳定序列化 (键排序), 供指纹用。"""
    try:
        return repr(_sort_json(value))
    except Exception:  # noqa: BLE001
        return repr(value)


def _sort_json(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _sort_json(value[k]) for k in sorted(value)}
    if isinstance(value, (list, tuple)):
        return [_sort_json(v) for v in value]
    if isinstance(value, str):
        return value.strip().lower()
    return value


@dataclass
class TurnObservation:
    """一轮的观测数据 (驱动器每轮采集一条喂给 LoopGuard)。"""

    output: str = ""                      # 模型本轮最终文本输出
    tool_calls: Sequence[Tuple[str, Any]] = ()  # [(工具名, 参数)]
    new_artifacts: int = 0                # 本轮新增产物数 (文件/媒体/图表…)
    progress_metric: Optional[float] = None  # 可选: 单调进度指标 (越大越好)


# ---------------------------------------------------------------------------
# 判别器
# ---------------------------------------------------------------------------

class LoopGuard:
    """错误循环判别器 —— 维护滑动窗口, 每轮给一个 :class:`LoopCheck`。

    用法::

        guard = LoopGuard()
        for turn in driver:
            check = guard.observe(TurnObservation(output=..., tool_calls=...))
            if check.needs_correction:
                prompt = inject_correction(check)
            elif check.verdict is LoopVerdict.DONE:
                break
    """

    def __init__(
        self,
        *,
        window: int = 6,
        identical_output_threshold: int = 3,
        identical_action_threshold: int = 3,
        oscillation_period: int = 2,
        artifact_grace: int = 1,
        no_action_threshold: int = 4,
    ) -> None:
        """配置阈值。

        Args:
            window: 滑动窗口大小 (回看多少轮)。
            identical_output_threshold: 连续多少轮输出签名相同判 STUCK。
            identical_action_threshold: 连续多少轮工具指纹相同判 STUCK。
            oscillation_period: 振荡检测的最小周期 (2=A→B→A→B)。
            artifact_grace: 最近多少轮内有新产物即豁免 STUCK (产物在长=在推进)。
            no_action_threshold: 连续多少轮「既不调工具也不产产物」判 STUCK
                (抓"光说不做": 措辞递变骗过输出停滞检测, 但从不实际动手)。
        """
        self.window = max(3, int(window))
        self.identical_output_threshold = max(2, int(identical_output_threshold))
        self.identical_action_threshold = max(2, int(identical_action_threshold))
        self.oscillation_period = max(2, int(oscillation_period))
        self.artifact_grace = max(0, int(artifact_grace))
        self.no_action_threshold = max(2, int(no_action_threshold))
        self._outputs: List[str] = []      # 输出签名序列
        self._actions: List[Tuple[str, ...]] = []  # 每轮工具指纹集合
        self._artifacts: List[int] = []    # 每轮新增产物数
        self._metrics: List[Optional[float]] = []

    # -- 采集 --

    def observe(self, obs: TurnObservation) -> LoopCheck:
        """喂入一轮观测, 返回该轮的判别结论。"""
        # 完成标记优先: 模型显式收尾, 不是循环。
        if is_done(obs.output):
            return LoopCheck(verdict=LoopVerdict.DONE, confidence=1.0,
                             signals=["done_marker"],
                             evidence="输出含显式完成标记")

        self._outputs.append(output_signature(obs.output))
        self._actions.append(tuple(sorted({
            action_signature(n, a) for n, a in (obs.tool_calls or ())
        })))
        self._artifacts.append(int(obs.new_artifacts or 0))
        self._metrics.append(obs.progress_metric)

        # 只保留滑动窗口
        self._trim()

        # 顺序判别: 先排除"在推进", 再判"卡住/振荡"。
        check = self._check_progress()
        if check is not None:
            return check
        check = self._check_output_stall()
        if check is not None:
            return check
        check = self._check_action_stall()
        if check is not None:
            return check
        check = self._check_oscillation()
        if check is not None:
            return check
        check = self._check_no_action()
        if check is not None:
            return check
        return LoopCheck(verdict=LoopVerdict.OK,
                         evidence="无停滞/振荡信号 (或样本不足)")

    def _check_no_action(self) -> Optional[LoopCheck]:
        """无动作停滞: 连续 N 轮既不调工具也不产产物 → STUCK (光说不做)。

        抓的是输出停滞/振荡检测的盲区: 模型每轮措辞递变 (签名不同, 骗过复读
        检测) 却从不实际调工具/产出, 只在"描述要做什么"。对"驱动模型工作"而言,
        连续多轮零动作 = 没真推进, 应纠偏让它动手 (或承认无法完成)。
        """
        tail_n = self._artifacts[-self.no_action_threshold:]
        if len(tail_n) < self.no_action_threshold:
            return None
        # 连续 N 轮: 无任何工具调用 且 无任何产物
        no_tool = all(not a for a in self._actions[-self.no_action_threshold:])
        no_artifact = all(n == 0 for n in tail_n)
        if no_tool and no_artifact:
            n = self.no_action_threshold
            return LoopCheck(
                verdict=LoopVerdict.STUCK,
                confidence=0.7,
                signals=["no_action"],
                evidence=f"连续 {n} 轮既未调用任何工具也未产出任何文件",
                correction_hint=(
                    f"检测到连续 {n} 轮你只在描述计划, 却没有实际调用任何工具、"
                    f"也没有产出任何文件 —— 这是「光说不做」, 不是有效推进。请: "
                    f"(1) 立即动手做一件具体的、可验证的小事 (读一个文件 / 跑一条"
                    f"命令 / 写一段代码), 而不是继续描述; (2) 若目标确实无法推进, "
                    f"明确说明阻塞原因, 不要用泛泛的计划填充回合。"),
            )
        return None

    def _trim(self) -> None:
        if len(self._outputs) > self.window:
            self._outputs = self._outputs[-self.window:]
            self._actions = self._actions[-self.window:]
            self._artifacts = self._artifacts[-self.window:]
            self._metrics = self._metrics[-self.window:]

    # -- 排除: 在推进 --

    def _recent_artifacts(self) -> int:
        return sum(self._artifacts[-self.artifact_grace:]) if self.artifact_grace else 0

    def _check_progress(self) -> Optional[LoopCheck]:
        # 产物在增长 → 即使文本相似也是在推进 (正确 loop)。
        if self._recent_artifacts() > 0:
            return LoopCheck(verdict=LoopVerdict.PROGRESS, confidence=0.6,
                             signals=["artifacts_growing"],
                             evidence=f"最近 {self.artifact_grace} 轮新增 "
                                      f"{self._recent_artifacts()} 个产物")
        # 单调进度指标在涨 → 在推进。
        m = [x for x in self._metrics if x is not None]
        if len(m) >= 3 and m[-1] > m[0]:
            return LoopCheck(verdict=LoopVerdict.PROGRESS, confidence=0.5,
                             signals=["metric_advancing"],
                             evidence=f"进度指标 {m[0]}→{m[-1]} 单调上升")
        return None

    # -- 判卡住 --

    def _check_output_stall(self) -> Optional[LoopCheck]:
        """输出签名连续相同 → STUCK (复读机)。"""
        tail = self._outputs[-self.identical_output_threshold:]
        if len(tail) < self.identical_output_threshold:
            return None
        if len(set(tail)) == 1 and tail[0] != "":
            n = self.identical_output_threshold
            return LoopCheck(
                verdict=LoopVerdict.STUCK,
                confidence=min(0.95, 0.6 + 0.1 * n),
                signals=["output_identical"],
                evidence=f"最近 {n} 轮归一化输出签名相同 ({tail[0]})",
                correction_hint=(
                    "检测到连续多轮输出几乎完全相同 —— 这通常意味着陷入了原地打转的"
                    "错误循环, 而不是有效的迭代。请: (1) 停下重复同样的做法; "
                    "(2) 明确指出上一轮卡在哪一步 / 缺什么; (3) 换一个明显不同的"
                    "策略或分解出更小的下一步; (4) 若确实已完成, 请输出完成标记。"),
            )
        return None

    def _check_action_stall(self) -> Optional[LoopCheck]:
        """工具指纹连续相同 → STUCK (反复调同一工具同参数)。"""
        tail = self._actions[-self.identical_action_threshold:]
        if len(tail) < self.identical_action_threshold:
            return None
        # 每轮都有工具调用, 且指纹集合完全一致
        if all(tail) and len(set(tail)) == 1:
            n = self.identical_action_threshold
            return LoopCheck(
                verdict=LoopVerdict.STUCK,
                confidence=min(0.9, 0.55 + 0.1 * n),
                signals=["action_identical"],
                evidence=f"最近 {n} 轮工具调用指纹完全相同",
                correction_hint=(
                    "检测到连续多轮调用完全相同的工具与参数 —— 典型的原地打转。"
                    "请: (1) 停止重复同一调用; (2) 检查该调用返回了什么 / 为何没推进; "
                    "(3) 改参数、换工具, 或先把问题拆小再试。"),
            )
        return None

    def _check_oscillation(self) -> Optional[LoopCheck]:
        """签名序列呈周期 → OSCILLATING (A→B→A→B…)。"""
        seq = self._outputs
        for p in range(self.oscillation_period, min(4, len(seq) // 2) + 1):
            if len(seq) < p * 2:
                continue
            tail = seq[-p * 2:]
            if tail[:p] == tail[p:] and len(set(tail[:p])) > 1:
                return LoopCheck(
                    verdict=LoopVerdict.OSCILLATING,
                    confidence=0.75,
                    signals=["oscillation"],
                    evidence=f"输出呈周期 {p} 振荡 ({'→'.join(tail[:p])}→…)",
                    correction_hint=(
                        "检测到输出在少数几种状态间来回振荡, 没有净进展。请: "
                        "(1) 识别是在哪两个/几个方案间反复横跳; (2) 明确选定其中一个"
                        "并贯彻到底, 或提出全新路线; (3) 不要再回到已否决的方案。"),
                )
        return None

    # -- 纠偏指令 --

    def correction_prompt(self, check: LoopCheck, goal: str) -> str:
        """把纠偏结论渲染成可注入下一轮的提示 (自动纠错的落点)。"""
        head = (f"[驱动守卫 · 自动纠偏] 目标: {goal}\n"
                f"检出的循环信号: {', '.join(check.signals)} "
                f"(置信度 {check.confidence:.0%})\n{check.evidence}\n")
        return head + (check.correction_hint or "请改变策略, 避免重复上一轮的做法。")
