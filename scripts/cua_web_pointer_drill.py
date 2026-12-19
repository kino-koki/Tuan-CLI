#!/usr/bin/env python3
"""v47 CI 演练: 后台 CUA 指针安全 + restorative 真副作用还原 (真实 X11)。

输出确定性 JSON 供 CI 断言; 无 DISPLAY 时明确 skipped, 不假装通过。
    python scripts/cua_web_pointer_drill.py
"""
from __future__ import annotations
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _loc() -> str:
    return subprocess.run(["xdotool", "getmouselocation"],
                          capture_output=True, text=True).stdout.strip()


def main() -> int:
    if not os.environ.get("DISPLAY"):
        print(json.dumps({"ok": True, "skipped": True,
                          "reason": "需要 DISPLAY (真机演练)"},
                         ensure_ascii=False))
        return 0
    try:
        from tuan_cli.web.cua_bridge import BackgroundCuaService
        from tuan_cli.tools.cua import desktop_eval as de
        from tuan_cli.tools.cua import platform_backends as pb
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": repr(exc)}, ensure_ascii=False))
        return 1

    svc = BackgroundCuaService(str(ROOT), quiet_seconds=0.1, wait_timeout=0.5)
    out: dict = {"ok": False, "image_to_model": False,
                 "display": os.environ["DISPLAY"]}
    try:
        # ---- 1) 默认 window_click: XSendEvent 不动指针
        de._cleanup_stray(); time.sleep(0.3)
        p = de._spawn_xmessage("EvalTarget", 300, 200); time.sleep(0.8)
        try:
            o = svc.observe()
            out["decorations_excluded"] = o.get("decorations_excluded", 0)
            out["numbered_items"] = len(o["items"])
            subprocess.run(["xdotool", "mousemove", "811", "522"],
                           capture_output=True); time.sleep(0.2)
            before = _loc()
            svc.act("# 1"); time.sleep(1.0)
            after = _loc()
            j = svc.status()["job"]
            out["pointer_unchanged"] = (before == after)
            out["window_click_state"] = j["state"]
            out["window_click_detail"] = str(j.get("detail", ""))[:220]
            out["no_mousemove_in_detail"] = "mousemove" not in str(j.get("detail", ""))
        finally:
            try: p.terminate(); p.wait(timeout=2)
            except Exception: pass

        # ---- 2) restorative: 真 XTest 关窗 + 还原指针/焦点
        de._cleanup_stray(); time.sleep(0.3)
        p = de._spawn_xmessage("EvalTarget", 300, 200); time.sleep(0.8)
        try:
            o = svc.observe()
            btn = next((it for it in o["items"]
                        if it["x"] == 328 and it["y"] == 355), None)
            out["button_numbered"] = bool(btn)
            nodes_before = len(pb.x11_native_tree())
            subprocess.run(["xdotool", "mousemove", "811", "522"],
                           capture_output=True); time.sleep(0.2)
            before = _loc()
            svc.set_policy("restorative")
            if btn:
                svc.act("# " + str(btn["n"])); time.sleep(1.4)
            j = svc.status()["job"]
            after = _loc()
            out["restorative"] = {
                "state": j["state"],
                "closed": p.poll() == 0,
                "nodes": f"{nodes_before}→{len(pb.x11_native_tree())}",
                "pointer_restored": before == after,
                "detail": str(j.get("detail", ""))[:220],
            }
        finally:
            try: p.terminate(); p.wait(timeout=2)
            except Exception: pass

        r = out.get("restorative", {})
        out["ok"] = bool(
            out.get("pointer_unchanged") and out.get("no_mousemove_in_detail")
            and out.get("decorations_excluded", 0) > 0
            and r.get("closed") and r.get("pointer_restored")
            and out.get("window_click_state") == "done"
            and "XSendEvent" in out.get("window_click_detail", ""))
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out["ok"] else 1
    except Exception as exc:  # noqa: BLE001
        out["error"] = repr(exc)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 1
    finally:
        svc.close()


if __name__ == "__main__":
    raise SystemExit(main())
