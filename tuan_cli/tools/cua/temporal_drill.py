# -*- coding: utf-8 -*-
"""跨帧时间推理演练：纯文本模型靠结构化时间线做跨帧判断（零像素）。"""
from __future__ import annotations

from typing import Any
import io
from dataclasses import dataclass, field
from . import diag
from .backends import build_agent
from .perception import Frame
from .temporal_reasoner import TemporalReasoner

@dataclass
class TemporalDrillReport:
    all_ok: bool = False
    checks: dict = field(default_factory=dict)
    state: dict = field(default_factory=dict)
    text: str = ""
    def to_dict(self) -> dict:
        return {"all_ok": self.all_ok, "checks": self.checks,
                "state": self.state, "text": self.text}

def _frame(color, patch=None):
    import numpy as np
    from PIL import Image
    arr: Any = np.full((240, 320, 3), color, dtype=np.uint8)
    if patch is not None:
        x, y, w, h = patch
        arr[y:y+h, x:x+w] = 240
    b = io.BytesIO(); Image.fromarray(arr).save(b, format="PNG")
    return Frame(b.getvalue(), 320, 240)

class TemporalDrill:
    def run(self) -> TemporalDrillReport:
        out = TemporalDrillReport()
        try:
            a, caps = build_agent()
            ring = a.runtime.ring
            t = 0.0
            for color, patch in ((20, None), (20, None),
                                 (20, (100, 80, 48, 48)),
                                 (20, (120, 80, 48, 48)),
                                 (20, (140, 80, 48, 48)),
                                 (20, None)):
                t += 0.1
                ring.push(_frame(color, patch), t=t)
            tr = TemporalReasoner(ring=ring, bus=a.bus, window_s=2.0)
            tr.attach(a)
            st = tr.update()
            text = tr.render_text()
            out.state, out.text = st.to_dict(), text
            # 模拟"纯文本模型"：只从文本里读结论，不接触任何像素
            model_says_changing = "仍在变化" in text and "变化区域" in text
            model_has_prediction = "预测落点" in text
            model_gets_advice = "建议：" in text
            original = "任务：点一下目标\n"
            injected = tr.inject_prompt(original)
            out.checks = {
                "frames_consumed": st.frames >= 5,
                "change_events": any(e["kind"] == "change" for e in st.timeline),
                "velocity_estimated": any(abs(v) > 0 for v in st.velocity)
                    or any(e.get("velocity") and any(e["velocity"])
                           for e in st.timeline if e["kind"] == "change"),
                "prediction_present": bool(st.prediction),
                "timeline_is_text": isinstance(text, str) and len(text) > 50,
                "no_pixel_payload": ("image_url" not in text
                                     and "base64" not in text
                                     and not caps["decision_model_receives_image"]),
                "text_model_reads_change": model_says_changing,
                "text_model_reads_prediction": model_has_prediction,
                "text_model_gets_advice": model_gets_advice,
                "prompt_hook_wired": injected != original and "跨帧时间状态" in injected,
                "hook_registered": len(a.runtime.prompt_hooks) >= 2,
                "audit_emitted": any(e.kind == "temporal_state"
                                     for e in a.bus.by_topic("audit")),
            }
            out.all_ok = all(out.checks.values())
            return out
        except Exception as ex:
            diag.record("temporal_drill", ex)
            out.checks = {"exception": type(ex).__name__}
            return out
