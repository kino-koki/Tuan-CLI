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

import logging
import os
import re
from typing import Protocol

from .model import Decision, EffectKind, EffectSet, Severity

log = logging.getLogger(__name__)

_MODEL_ENV = "TUAN_EFFECTS_MODEL"
_ADVISOR_ENV = "TUAN_EFFECTS_ADVISOR"

# 意图-机制错配: 用户要"装东西/看东西", 命令却是"下载即执行"
_INTENT_INSTALL_RE = re.compile(r"(安装|装一下|装个|install|setup|upgrade)", re.I)
_NET_THEN_EXEC_RE = re.compile(r"(curl|wget|fetch).*(\|\s*(?:ba|z|k|da|fi)?sh|&&\s*(?:ba|z)?sh)", re.I)
_OBFUSCATION_RE = re.compile(r"(base64\s*,?\s*-d|frombase64|xxd\s*-r|printf\s+'\\\\x)", re.I)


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
    """本地小模型的接入位 (不下载、不联网; 没装就明确不可用)。

    约定:
    * 模型只输出 (severity, note), 不输出 allow;
    * 任何异常/超时 → 返回 None (不放大权限, 也不打断主链路);
    * 单调钳制在 fusion 层, 不在这里 —— 这里失守也不会放松判定。
    """

    name = "local-model"

    def __init__(self, model_path: str | None = None, timeout_ms: int = 50) -> None:
        self.model_path = model_path or os.environ.get(_MODEL_ENV, "")
        self.timeout_ms = timeout_ms
        self.available = False
        self._reason = "未配置 " + _MODEL_ENV
        if self.model_path:
            if not os.path.exists(self.model_path):
                self._reason = f"模型文件不存在: {self.model_path}"
            else:
                try:  # 只探测运行时是否装了推理依赖, 不做隐式安装
                    import importlib.util

                    if importlib.util.find_spec("onnxruntime") or importlib.util.find_spec("llama_cpp"):
                        self.available = True
                        self._reason = ""
                    else:
                        self._reason = "缺少 onnxruntime / llama_cpp, 明确不可用 (不自动安装)"
                except Exception as exc:  # noqa: BLE001
                    self._reason = f"探测失败: {exc}"
        if not self.available:
            log.info("效应层本地模型旁听不可用: %s (判定退化为纯能力策略)", self._reason)

    def review(
        self, command: str, effects: EffectSet, decision: Decision, intent: str = ""
    ) -> tuple[Severity, str] | None:
        # 真实实现应在此处做一次量化推理 (三分类 + 温度校准 + 低置信度→ask)。
        # 未接入时保持 None: 宁可没有第二意见, 也不要伪造一个。
        if not self.available:
            return None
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
