# -*- coding: utf-8 -*-
"""本地 OpenAI 兼容 mock 服务：让「接上模型即可跑」变成可复现事实。

不依赖外网，用 stdlib http.server 起真实 HTTP 服务，验证 v4 的三条模型侧
链路确实能跑通：
  ① OpenAICompatibleVideoProvider（video token 载荷）
  ② OpenAICompatibleStreamPlanner（SSE 逐块流式）
  ③ OpenAICompatibleBackend（单帧视觉定位）
以及 ④ video_token_pipeline.make_video_pipeline(config) 的配置接线。
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

SSE_LINES = ["click 10 20\n", "type \"hello\"\n", "done\n"]

class _SmokeHTTPServer(ThreadingHTTPServer):
    """mock 服务: requests 是正式字段, 不再事后挂到基类实例上。"""
    def __init__(self, *a: Any, **kw: Any) -> None:
        super().__init__(*a, **kw)
        self.requests: list[tuple[str, Any]] = []

class _Handler(BaseHTTPRequestHandler):
    server: _SmokeHTTPServer  # v70: 覆盖基类的 BaseServer 标注
    def log_message(self, *a): pass
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        self.server.requests.append((self.path, body))
        content = body.get("messages", [{}])[-1].get("content", [])
        has_img = any(isinstance(c, dict) and
                      c.get("type") in ("image_url", "video_url") for c in content)
        if body.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for line in SSE_LINES:
                chunk = {"choices": [{"delta": {"content": line}}]}
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n"); self.wfile.flush()
            return
        if has_img:
            # 视觉定位端点：返回坐标 JSON
            text = '{"x": 123, "y": 45, "conf": 0.9}'
        else:
            text = '{"video_parts": %d}' % sum(
                1 for c in content if isinstance(c, dict) and
                c.get("type") in ("image_url", "video_url"))
        out = {"choices": [{"message": {"content": text}}]}
        raw = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers(); self.wfile.write(raw)

class MockOpenAIServer:
    """真实监听 127.0.0.1 随机端口的 mock 服务。"""
    def __init__(self) -> None:
        self.httpd = _SmokeHTTPServer(("127.0.0.1", 0), _Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
    @property
    def base_url(self) -> str:
        host, port = self.httpd.server_address[:2]
        return f"http://{str(host)}:{port}/v1"
    def start(self) -> "MockOpenAIServer":
        self.thread.start(); return self
    def stop(self) -> None:
        self.httpd.shutdown(); self.httpd.server_close()
        self.thread.join(timeout=2)

def run_all() -> dict:
    """端到端跑通四条链路，返回可断言的结果摘要。"""
    import io
    import numpy as np
    from PIL import Image
    from .perception import Frame, Observation
    from .video_token_pipeline import (VideoTokenPipeline,
                                       OpenAICompatibleVideoProvider,
                                       make_video_pipeline)
    from .planner_providers import OpenAICompatibleStreamPlanner
    from .vision_fallback import OpenAICompatibleBackend, VisionFallback

    srv = MockOpenAIServer().start()
    try:
        out: dict[str, Any] = {"base_url": srv.base_url}
        # ① video token provider
        vp = VideoTokenPipeline(OpenAICompatibleVideoProvider(srv.base_url, "mock-v"),
                                max_frames=4, mode="h264")
        fs = []
        for i in range(4):
            a: Any = np.full((240, 320, 3), 20+i*8, dtype=np.uint8)
            b = io.BytesIO(); Image.fromarray(a).save(b, format="PNG")
            fs.append(Frame(b.getvalue(), 320, 240, ts=i*0.1))
        r = vp.run(fs, "描述屏幕变化")
        out["video"] = {"codec": r.codec, "encoded_bytes": r.encoded_bytes,
                        "provider": r.provider, "native": r.native_model_called,
                        "reply": r.reply, "tokens": len(r.tokens)}
        # ② 配置接线
        class C: video_model="mock-v"; video_base_url=srv.base_url; api_key=""
        p2 = make_video_pipeline(C())
        out["config_wiring"] = isinstance(p2.provider, OpenAICompatibleVideoProvider)
        # ③ SSE 流式 planner
        pl = OpenAICompatibleStreamPlanner(srv.base_url, "mock-p")
        chunks = list(pl.stream("做一个任务"))
        out["planner"] = {"chunks": chunks, "count": len(chunks)}
        # ④ 视觉定位
        vb = OpenAICompatibleBackend(srv.base_url, "mock-v")
        f = Frame(fs[0].data, 320, 240)
        loc = VisionFallback(vb).locate(Observation(f), "按钮")
        out["vision"] = {"x": loc.x, "y": loc.y, "conf": loc.confidence,
                         "backend": loc.backend} if loc else None
        # 服务确实收到了模型载荷
        out["server_requests"] = len(srv.httpd.requests)
        out["saw_video_part"] = any(
            any(isinstance(c, dict) and c.get("type") == "video_url"
                for c in b.get("messages", [{}])[-1].get("content", []))
            for _, b in srv.httpd.requests)
        return out
    finally:
        srv.stop()
