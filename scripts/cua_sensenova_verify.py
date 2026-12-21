#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SenseNova key 真实验证器（在本地有网环境运行，沙盒内会被网关 403）。

用途：拿到 SENSENOVA_API_KEY 后，一条命令校验三件事并顺带做模型表对账：
  1. GET  /v1/models                      —— 拉取真实模型清单，与我们的表对账
  2. POST /v1/chat/completions (6.9-flash) —— 纯文本对话链路
  3. POST /v1/chat/completions (6.9-flash) —— 视觉链路（image_url）
  4. POST /v1/chat/completions (6.9-flash) —— 工具调用链路（tool_calls）

安全：key 只从环境变量 SENSENOVA_API_KEY 读取；本脚本不打印完整 key、
不写入任何文件、不进 git。只打印脱敏前缀与验证结论。

用法：
  export SENSENOVA_API_KEY='sk-...'
  python scripts/cua_sensenova_verify.py            # 全跑
  python scripts/cua_sensenova_verify.py --models   # 只拉模型表对账
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
import urllib.error

BASE = os.environ.get("SENSENOVA_BASE_URL", "https://api.sensenova.cn/v1")
MODEL = os.environ.get("SENSENOVA_MODEL", "sensenova-6.9-flash")


def _key() -> str:
    k = os.environ.get("SENSENOVA_API_KEY", "").strip()
    if not k:
        sys.exit("缺少 SENSENOVA_API_KEY 环境变量")
    return k


def _mask(k: str) -> str:
    return (k[:6] + "***" + k[-4:]) if len(k) > 12 else "***"


def _req(path: str, body: dict | None = None, timeout: int = 30):
    url = BASE.rstrip("/") + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET")
    req.add_header("Authorization", "Bearer " + _key())
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:400]
    except Exception as e:  # noqa
        return 0, repr(e)


def check_models() -> bool:
    code, payload = _req("/models")
    print(f"[models] HTTP {code}")
    if code != 200 or not isinstance(payload, dict):
        print("  ✗ 拉取失败：", str(payload)[:200]); return False
    ids = [m.get("id") for m in payload.get("data", []) if m.get("id")]
    print(f"  ✓ 真实模型 {len(ids)} 条；含 6.9-flash: "
          f"{any('6.9-flash' in i for i in ids)}")
    # 与仓库表对账
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tuan_cli"))
        from models import hermes_sync  # type: ignore
        rep = hermes_sync.cross_check(ids) if hasattr(hermes_sync, "cross_check") else None
        if rep:
            print("  · 对账：", json.dumps(rep, ensure_ascii=False)[:300])
    except Exception as e:  # noqa
        print("  · 对账跳过（模块不可用）：", repr(e))
    return True


def _chat(body: dict, label: str) -> bool:
    code, payload = _req("/chat/completions", body)
    ok = code == 200 and isinstance(payload, dict)
    print(f"[{label}] HTTP {code} -> "
          + (str(payload.get("choices", [{}])[0].get("message", {}).get("content", ""))[:80]
             if ok else str(payload)[:200]))
    return ok


def check_text() -> bool:
    return _chat({"model": MODEL, "max_tokens": 32,
                  "messages": [{"role": "user", "content": "用一句话自我介绍"}]},
                 "chat/text")


def check_vision() -> bool:
    # 1x1 透明 PNG
    px = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
    return _chat({"model": MODEL, "max_tokens": 32, "messages": [{
        "role": "user", "content": [
            {"type": "text", "text": "这张图是什么颜色"},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{px}"}}]}]},
        "chat/vision")


def check_tools() -> bool:
    tool = {"type": "function", "function": {
        "name": "get_weather", "description": "查天气",
        "parameters": {"type": "object",
                       "properties": {"city": {"type": "string"}}}}}
    body = {"model": MODEL, "max_tokens": 64,
            "messages": [{"role": "user", "content": "北京现在天气如何"}],
            "tools": [tool]}
    return _chat(body, "chat/tools")


def main() -> int:
    k = _key()
    print(f"key={_mask(k)}  base={BASE}  model={MODEL}")
    only_models = "--models" in sys.argv
    results = {"models": check_models()}
    if not only_models:
        results["text"] = check_text()
        results["vision"] = check_vision()
        results["tools"] = check_tools()
    print("\n=== 结论 ===")
    for kk, vv in results.items():
        print(f"  {kk}: {'✓' if vv else '✗'}")
    print("提示：验证完请轮换 SENSENOVA_API_KEY。")
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
