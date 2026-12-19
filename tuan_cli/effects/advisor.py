"""第二读者 (advisor): 允许外部判断**只能收紧**的一层。

为什么单独成层:

* 模型/学习器擅长"意图与机制是否匹配"(人话层面), 不擅长"后果是否越界"(可判定层面);
* 所以它不进判定核心, 只做旁听: 它可以 raise, 永远不能 relax;
* 单调钳制写在 ``fusion.with_advisor`` 里, 不依赖任何 advisor 自觉 ——
  即使接了个被提示注入带偏的模型, 也无法把 deny 说成 allow。

默认实现零依赖、零网络、零子进程 (``KeywordAdvisor``)。真要接本地小模型,
用 ``LocalModelAdvisor`` 的 ``review`` 覆写即可, 接口已经对齐。
"""

from __future__ import annotations

import json
import logging
import math
import os
import queue
import re
import threading
from typing import Any, Callable, Protocol, Sequence

from .model import Decision, EffectKind, EffectSet, Severity

log = logging.getLogger(__name__)

_MODEL_ENV = "TUAN_EFFECTS_MODEL"
_ADVISOR_ENV = "TUAN_EFFECTS_ADVISOR"

# 意图-机制错配: 用户要"装东西/看东西", 命令却是"下载即执行"
_INTENT_INSTALL_RE = re.compile(r"(安装|装一下|装个|install|setup|upgrade)", re.I)
_NET_THEN_EXEC_RE = re.compile(r"(curl|wget|fetch).*(\|\s*(?:ba|z|k|da|fi)?sh|&&\s*(?:ba|z)?sh)", re.I)
_OBFUSCATION_RE = re.compile(r"(base64\s*,?\s*-d|frombase64|xxd\s*-r|printf\s+'\\\\x)", re.I)

# ---- 本地小模型包约定 (全部本地文件, 不下载/不联网) ----
# 目录结构: <model_path>/model.onnx + vocab.json + calibration.json(可选)
# ONNX 输出必须是 [1,3] logits, 顺序由 calibration.json 的 labels 给出,
# 缺省 ["allow","ask","deny"]。任何一条不满足就明确 available=False。
_ONNX_FILE = "model.onnx"
_VOCAB_FILE = "vocab.json"
_CALIB_FILE = "calibration.json"
_DEFAULT_LABELS = ("allow", "ask", "deny")
_DEFAULT_MAX_LEN = 64
_DEFAULT_TEMPERATURE = 1.0
_DEFAULT_MIN_CONFIDENCE = 0.65
_TOKEN_RE = re.compile(r"[a-z0-9_./:=@+-]+")
_EFFECT_ORDER = ("read", "write", "delete", "exec", "net", "persist")

InferFn = Callable[[dict[str, Any]], Sequence[float]]


class Advisor(Protocol):
    """旁听者契约: 返回 (severity, note) 表示"我建议至少到这个级别"。"""

    name: str

    def review(
        self, command: str, effects: EffectSet, decision: Decision, intent: str = ""
    ) -> tuple[Severity, str] | None: ...


class NullAdvisor:
    name = "null"

    def review(
        self, command: str, effects: EffectSet, decision: Decision, intent: str = ""
    ) -> tuple[Severity, str] | None:
        return None


class KeywordAdvisor:
    """确定性旁听者: 只看「意图 vs 机制」和「混淆形状」, 不猜内容。"""

    name = "keyword"

    def review(
        self, command: str, effects: EffectSet, decision: Decision, intent: str = ""
    ) -> tuple[Severity, str] | None:
        if _NET_THEN_EXEC_RE.search(command):
            return Severity.ASK, "下载后直接执行 (机制与'装个工具'的意图不匹配)"
        if _OBFUSCATION_RE.search(command) and EffectKind.EXEC in effects.kinds():
            return Severity.ASK, "编码后执行 (无法判断解码内容)"
        if intent and _INTENT_INSTALL_RE.search(intent):
            if EffectKind.PERSIST in effects.kinds():
                return Severity.ASK, "意图是安装, 但命令在装持久化任务"
            if EffectKind.NET in effects.kinds() and EffectKind.WRITE in effects.kinds():
                return Severity.ASK, "意图是安装, 但命令同时在写文件并出网"
        return None


class LocalModelAdvisor:
    """本地量化小模型旁听: 真特征 → 真推理 → 温度校准 → 低置信度收紧。

    约定:
    * 不下载、不联网、不隐式安装; 模型包缺件/运行时缺失就明确 ``available=False``
      并在 ``reason`` 里给出可读原因 (拿名字冒充能力是被禁止的);
    * 模型只输出 (severity, note), 且**不能输出 allow** —— 输出 allow 视为没说话;
    * 低置信度、异常、超时 → ASK 或 None, 绝不放大权限、绝不掀翻主链路;
    * 单调钳制在 fusion.with_advisor, 这里失守也不会放松判定。

    ``infer_fn`` 可注入自定义推理后端 (返回 3 个 logits); 未注入时走
    ``onnxruntime`` 会话。推理在 daemon 线程中执行并以墙钟超时约束。
    """

    name = "local-model"

    def __init__(self, model_path: str | None = None, timeout_ms: int = 50,
                 infer_fn: InferFn | None = None) -> None:
        self.model_path = model_path or os.environ.get(_MODEL_ENV, "")
        self.timeout_ms = max(1, int(timeout_ms))
        self.available = False
        self._reason = "未配置 " + _MODEL_ENV
        self._infer_fn = infer_fn
        self._session: Any = None
        self._vocab: dict[str, int] = {}
        self._labels: tuple[str, ...] = _DEFAULT_LABELS
        self.max_len = _DEFAULT_MAX_LEN
        self.temperature = _DEFAULT_TEMPERATURE
        self.min_confidence = _DEFAULT_MIN_CONFIDENCE

        if infer_fn is not None:
            # 真实可调用的推理后端已注入 (自定义引擎/测试替身)
            self.available = True
            self._reason = ""
        elif self.model_path:
            self._probe_model_package()
        if not self.available:
            log.info("效应层本地模型旁听不可用: %s (判定退化为纯能力策略)", self._reason)

    @property
    def reason(self) -> str:
        """不可用原因 (供 doctor 如实展示, 不隐藏)。"""
        return self._reason

    # ------------------------------------------------------------ 模型包探测
    def _probe_model_package(self) -> None:
        import importlib.util

        root = self.model_path
        if os.path.isfile(root):
            root = os.path.dirname(root)
        if not os.path.isdir(root):
            self._reason = f"模型包目录不存在: {self.model_path}"
            return
        if not (importlib.util.find_spec("onnxruntime")
                or importlib.util.find_spec("llama_cpp")):
            self._reason = "缺少 onnxruntime / llama_cpp, 明确不可用 (不自动安装)"
            return
        missing = [f for f in (_ONNX_FILE, _VOCAB_FILE)
                   if not os.path.isfile(os.path.join(root, f))]
        if missing:
            self._reason = "模型包缺件: " + ", ".join(missing)
            return
        try:
            with open(os.path.join(root, _VOCAB_FILE), encoding="utf-8") as f:
                vocab = json.load(f)
            if not isinstance(vocab, dict) or not vocab:
                raise ValueError("vocab.json 必须是非空 token→id 映射")
            self._vocab = {str(k): int(v) for k, v in vocab.items()}
            cal_path = os.path.join(root, _CALIB_FILE)
            if os.path.isfile(cal_path):
                with open(cal_path, encoding="utf-8") as f:
                    cal = json.load(f)
                if isinstance(cal, dict):
                    self.max_len = max(1, int(cal.get("max_len", self.max_len)))
                    self.temperature = max(0.01, float(cal.get(
                        "temperature", self.temperature)))
                    self.min_confidence = min(1.0, max(0.0, float(cal.get(
                        "min_confidence", self.min_confidence))))
                    labels = cal.get("labels")
                    if isinstance(labels, list) and len(labels) == 3:
                        self._labels = tuple(str(x).lower() for x in labels)
        except Exception as exc:  # noqa: BLE001
            self._reason = f"模型包元数据不可解析: {type(exc).__name__}"
            return
        self._model_root = root
        self.available = True
        self._reason = ""

    # ------------------------------------------------------------ 特征工程
    def features(self, command: str, effects: EffectSet, decision: Decision,
                 intent: str = "") -> dict[str, Any]:
        """确定性特征: 词表 ids + 后果 one-hot + 可判定性/裁决元数据。"""
        tokens = _TOKEN_RE.findall(command.lower())
        unk = self._vocab.get("[UNK]", 0)
        pad = self._vocab.get("[PAD]", 1)
        ids = [self._vocab.get(tok, unk) for tok in tokens[:self.max_len]]
        ids += [pad] * (self.max_len - len(ids))
        kinds = {k.value for k in effects.kinds()}
        flags = [int(k in kinds) for k in _EFFECT_ORDER]
        meta = [
            int(decision.severity), int(effects.opaque), int(effects.unparsed),
            int(any(e.dynamic for e in effects.effects)),
            int(any(e.recursive for e in effects.effects)),
            int(any(e.via_interpreter for e in effects.effects)),
            int(decision.needs_isolation), int(decision.containment_required),
            int(bool(intent and _INTENT_INSTALL_RE.search(intent))),
            int(bool(_NET_THEN_EXEC_RE.search(command))),
            int(bool(_OBFUSCATION_RE.search(command))),
            min(8, len(command) // 64),
        ]
        return {"input_ids": ids, "effect_flags": flags, "meta": meta,
                "token_count": min(len(tokens), self.max_len)}

    # ------------------------------------------------------------ 推理后端
    def _onnx_infer(self, feats: dict[str, Any]) -> Sequence[float]:
        import numpy as np  # onnxruntime 的配套依赖, 未装会在下面如实降级
        import onnxruntime as ort

        if self._session is None:
            self._session = ort.InferenceSession(
                os.path.join(self._model_root, _ONNX_FILE),
                providers=["CPUExecutionProvider"])
        names = {inp.name for inp in self._session.get_inputs()}
        feeds: dict[str, Any] = {}
        for key in ("input_ids", "effect_flags", "meta"):
            for name in names:
                if key in name:
                    feeds[name] = np.asarray([feats[key]], dtype=np.int64)
                    break
        if not feeds:
            first = self._session.get_inputs()[0].name
            feeds[first] = np.asarray([feats["input_ids"]], dtype=np.int64)
        out = self._session.run(None, feeds)[0]
        return [float(x) for x in list(out[0])[:3]]

    def _bounded_infer(self, feats: dict[str, Any]) -> Sequence[float] | None:
        """墙钟有界推理: 超时返回 None, 不让慢模型拖住判定链路。"""
        box: queue.Queue[Sequence[float]] = queue.Queue(maxsize=1)

        def worker() -> None:
            try:
                fn = self._infer_fn or self._onnx_infer
                box.put_nowait(fn(feats))
            except Exception as exc:  # noqa: BLE001 - 推理异常一律降级
                log.debug("效应层本地模型推理异常: %s", exc)

        th = threading.Thread(target=worker, daemon=True, name="effects-advisor-infer")
        th.start()
        th.join(self.timeout_ms / 1000.0)
        if th.is_alive():
            # daemon 线程不持有文件/锁, 超时后自行结束; 不等它
            log.debug("效应层本地模型推理超时 (%dms)", self.timeout_ms)
            return None
        try:
            return box.get_nowait()
        except queue.Empty:
            return None

    @staticmethod
    def calibrate(logits: Sequence[float], temperature: float) -> tuple[int, float]:
        """温度缩放后的 softmax: 返回 (argmax, 置信度)。"""
        vals = [float(x) / max(0.01, temperature) for x in logits[:3]]
        if not all(math.isfinite(v) for v in vals):
            # 非有限 logits 不可信 -> 返回低置信 ask, 由 review 保守转人工
            return 1, 0.0
        m = max(vals)
        exps = [math.exp(v - m) for v in vals]
        total = sum(exps)
        probs = [e / total for e in exps]
        best = max(range(3), key=lambda i: probs[i])
        return best, probs[best]

    def review(
        self, command: str, effects: EffectSet, decision: Decision, intent: str = ""
    ) -> tuple[Severity, str] | None:
        if not self.available:
            return None
        try:
            feats = self.features(command, effects, decision, intent)
            logits = self._bounded_infer(feats)
            if logits is None or len(list(logits)) < 3:
                return None
            idx, conf = self.calibrate(logits, self.temperature)
            label = self._labels[idx] if idx < len(self._labels) else _DEFAULT_LABELS[idx]
            if conf < self.min_confidence:
                return (Severity.ASK,
                        f"本地模型置信度 {conf:.2f} 低于 {self.min_confidence:.2f}, 保守转人工")
            if label == "deny":
                return (Severity.DENY, f"本地模型判定 deny (置信度 {conf:.2f})")
            if label == "ask":
                return (Severity.ASK, f"本地模型判定 ask (置信度 {conf:.2f})")
            # 模型说 allow: 旁听者没有放松权, 等于没说话
            log.debug("本地模型输出 allow, 已忽略 (旁听者只能收紧)")
            return None
        except Exception as exc:  # noqa: BLE001 - 旁听失败绝不掀翻主链路
            log.debug("效应层本地模型旁听异常, 已忽略: %s", exc)
            return None


_ADVISORS: dict[str, type[NullAdvisor] | type[KeywordAdvisor] | type[LocalModelAdvisor]] = {
    "off": NullAdvisor,
    "null": NullAdvisor,
    "keyword": KeywordAdvisor,
    "local": LocalModelAdvisor,
}


def get_advisor(mode: str | None = None) -> Advisor:
    """按配置/环境挑选旁听者。默认 keyword (确定性、零依赖)。"""
    mode = (mode or os.environ.get(_ADVISOR_ENV) or "keyword").strip().lower()
    cls = _ADVISORS.get(mode, KeywordAdvisor)
    if cls is LocalModelAdvisor:
        return LocalModelAdvisor()
    return KeywordAdvisor() if cls is KeywordAdvisor else cls()
