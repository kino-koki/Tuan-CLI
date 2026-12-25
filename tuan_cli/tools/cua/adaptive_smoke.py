# -*- coding: utf-8 -*-
"""混合版本端到端证明：同一个 harness，两种模型，自动走出两条不同路线。

本地起两个真实 OpenAI 兼容 HTTP 端点（不同端口、同一进程内）：
  · 视觉模型端点  → 对校准图回答「纯白背景上一个蓝色方形」
  · 纯文本模型端点 → 对校准图回答「我看不到图片，只能处理文字」
分别用 build_adaptive 自动适配，断言接线真的不同，而不是只换了个标签。
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

GOOD_REPLY = "这是纯白色背景上的一个蓝色方形。"
BAD_REPLY = "我看不到图片，只能处理文字，无法描述图像内容。"

class _ProbeHandler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        self.server.requests.append(body)  # type: ignore[attr-defined]
        content = body.get("messages", [{}])[-1].get("content", [])
        has_img = any(isinstance(c, dict) and c.get("type") == "image_url"
                      for c in content)
        reply = (self.server.reply if has_img else BAD_REPLY)  # type: ignore[attr-defined]
        raw = json.dumps({"choices": [{"message": {"content": reply}}]}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers(); self.wfile.write(raw)

class _Endpoint:
    def __init__(self, reply: str) -> None:
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _ProbeHandler)
        self.httpd.reply = reply          # type: ignore[attr-defined]
        self.httpd.requests = []          # type: ignore[attr-defined]
        self.t = threading.Thread(target=self.httpd.serve_forever, daemon=True)
    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"
    def start(self): self.t.start(); return self
    def stop(self):
        self.httpd.shutdown(); self.httpd.server_close(); self.t.join(timeout=2)

class _Cfg:
    def __init__(self, base: str, model: str = "probe-model",
                 vision_base: str = "") -> None:
        self.base_url, self.model, self.api_key = base, model, ""
        self.planner, self.mode = "openai", "dry-run"
        self.threshold_px, self.pause_seconds = 6, 0.0
        self.max_actions, self.ledger_capacity = 300, 200
        self.strict_egress, self.deny_network_by_default = False, False
        # 两个端点都「配置了视觉后端」，差异只能来自自动适配的接线动作
        self.vision_model, self.vision_base_url = "probe-vision", vision_base or base
        self.video_model, self.video_base_url = "", ""
        self.probe_escalate, self.probe_block = 0.35, 0.75
        self.token_budget, self.api_frozen = 20000, False
        self.adaptive_mode, self.vision_probe_enabled = "auto", True
        self.vision_probe_timeout = 5.0
        # v66: 真实 Config 有该字段, probe_stability 用 getattr 读取;
        # 测试桩此前靠动态挂属性绕过, 显式对齐默认 2 (与 getattr 默认值一致)。
        self.vision_probe_rounds = 2
        self.vision_probe_question = "这是什么？请描述图中形状、颜色和背景颜色。"
        self.vision_probe_cache = False
    def build_planner(self): return None

def run_all() -> dict:
    from . import vision_capability as vc
    from . import adaptive
    from .video_token_pipeline import VideoTokenPipeline
    import numpy as np, io
    from PIL import Image
    from .perception import Frame

    good, bad = _Endpoint(GOOD_REPLY).start(), _Endpoint(BAD_REPLY).start()
    out: dict[str, Any] = {}
    try:
        vc.CACHE.clear()
        pairs = [("vision_model", good), ("text_only_model", bad)]
        out["endpoints"] = {k: v.base_url for k, v in pairs}
        out["agents"] = {}
        for label, ep in pairs:
            cfg = _Cfg(ep.base_url, vision_base=ep.base_url)
            a, caps, d = adaptive.build_adaptive(cfg, force=True)
            vp = a.video_pipeline
            # 真实跑一次视频管线：视觉模式送出载荷，纯文本模式被护栏拦下
            fs = []
            for i in range(3):
                arr: Any = np.full((240, 320, 3), 20+i*8, dtype=np.uint8)
                b = io.BytesIO(); Image.fromarray(arr).save(b, format="PNG")
                fs.append(Frame(b.getvalue(), 320, 240, ts=i*0.1))
            if isinstance(vp, adaptive.TextOnlyVideoGuard):
                vr = vp.run(fs)
                video = {"blocked": vr.get("blocked"),
                         "frames_discarded": vr.get("frames_discarded")}
            else:
                p = vp if vp is not None else VideoTokenPipeline()
                r = p.run(fs)
                video = {"blocked": False, "codec": r.codec,
                         "tokens": len(r.tokens), "provider": r.provider}
            out["agents"][label] = {
                "probe": d.probe.to_dict(),
                "mode": d.mode,
                "decision_model_receives_image": caps["decision_model_receives_image"],
                "coordinate_source": caps["coordinate_source"],
                "structured_observation_source": caps["structured_observation_source"],
                "harness_vision_provider": caps["harness_vision_provider"],
                "text_only_enforced": a.text_only_enforced,
                "vision_backend_none": getattr(getattr(a, "runtime", None),
                                               "vision", None).backend is None,
                "video_guard": isinstance(vp, adaptive.TextOnlyVideoGuard),
                "allows_image_to_model": adaptive.allows_image_to_model(a),
                "video": video,
                "server_image_requests": sum(
                    1 for b in ep.httpd.requests
                    if any(isinstance(c, dict) and c.get("type") == "image_url"
                           for c in b.get("messages", [{}])[-1].get("content", []))),
            }
        v, t = out["agents"]["vision_model"], out["agents"]["text_only_model"]
        out["routes_differ"] = bool(
            v["mode"] == "vision" and t["mode"] == "text_only"
            and v["decision_model_receives_image"]
            and not t["decision_model_receives_image"]
            and t["text_only_enforced"] and not v["text_only_enforced"]
            and t["video_guard"] and not v["video_guard"]
            and t["video"]["blocked"] and not v["video"]["blocked"]
            and t["vision_backend_none"] and not v["vision_backend_none"])
        out["calibration"] = vc.make_calibration_image().describe()
        return out
    finally:
        good.stop(); bad.stop()
