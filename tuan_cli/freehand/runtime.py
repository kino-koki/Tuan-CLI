# -*- coding: utf-8 -*-
"""A1 策略面: 约 200 词的**描述性**运行时说明 (借鉴 FreeHand)。

FreeHand 的第一处减法是: 把数千词的工作流/行为规则/运行时提醒换成
~200 词、~0.35K token 的纯描述性说明, 只讲环境怎么运转, 不讲怎么解题。

本模块提供文本 + 两道门禁:
  * 词数 <= 220 (README 口径 ~200 词)
  * 规则词检测: must / should / always / never / workflow / step 1 ... 出现即判红
    —— 否则「减法」会被悄悄写回成「加法」。

不写进 tuan_cli.i18n.LANGUAGES: 十语种 key 零漂移门禁是项目最值钱的资产之一,
本模块用独立资源文件, 不动既有 key。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

RUNTIME_DESCRIPTION = """\
You are running inside the Tuan harness. There is a working directory that
contains the project, a shell reachable through the bash tool, and a transcript
file that holds this conversation in your provider's native message format.

The bash tool takes a command, an optional timeout in seconds, and a short
description of what the command does. Commands run in a process group; output
is written to a log file and read back from disk. A background mode exists for
work that outlasts one call. The transcript file is yours to inspect, prune,
merge, and reorganize with the same shell. When it changes, the next request
uses the edited array. A last-known-good copy is kept for recovery.

After each turn a single status line reports the turn number, context size,
accumulated input and output tokens including cached hits, accumulated cost,
and elapsed time. The host enforces permissions, isolation, and resource
budgets. How you approach the task, which commands you compose, how long you
wait, and what remains in your context are decided here, at runtime, by you.

Files, logs, and the transcript live under the session directory. The tool
list, the runtime description, and the status line are the entire interface
between the model and this environment. Everything else is left to you.
"""

# 规则/工作流词: 出现即说明提示词又变成了「替模型做决定」
RULE_WORDS = (
    "must", "should", "always", "never", "workflow", "step 1", "step 2",
    "first,", "then,", "you are required", "make sure to", "do not",
    "best practice", "follow these", "before you", "after you",
)
# 允许出现在描述性句子里的词(上面词表的例外), 用于避免误判
_ALLOW = ("you must",)  # 无例外; 保留结构便于门禁扩展


@dataclass(frozen=True)
class PromptAudit:
    words: int
    est_tokens: int
    rule_hits: list[str]
    descriptive: bool

    def to_dict(self) -> dict[str, str | int | bool | list[str]]:
        return {"words": self.words, "est_tokens": self.est_tokens,
                "rule_hits": self.rule_hits, "descriptive": self.descriptive}


class ThinRuntimePrompt:
    """模型可见的静态前缀: 只有描述, 没有规则。"""

    name = "thin-runtime-description"

    def __init__(self, text: str = RUNTIME_DESCRIPTION) -> None:
        self.text = text.strip() + "\n"

    def audit(self) -> PromptAudit:
        words = len(re.findall(r"[A-Za-z0-9_'-]+", self.text))
        # 粗估: 英文 ~1.33 token/词; FreeHand 口径 0.35K token 含工具说明与环境信息
        est = int(words * 1.33)
        low = self.text.lower()
        hits = [w for w in RULE_WORDS if w in low]
        return PromptAudit(words=words, est_tokens=est, rule_hits=hits,
                           descriptive=words <= 220 and not hits)

    def to_dict(self) -> dict[str, object]:
        a = self.audit()
        return {"name": self.name, "text": self.text, **a.to_dict(),
                "source": "FreeHand A1 (arXiv:2612.02442), 理念借鉴, 非代码移植"}

    def messages(self) -> list[dict[str, str]]:
        return [{"role": "system", "content": self.text}]
