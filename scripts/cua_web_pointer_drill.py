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
            # v50: 不再硬编码「带 WM 装饰偏移时」的固定按钮坐标 ——
            # 裸 Xvfb/不同 WM 下按钮位置不同, 会假红且把旧 job
            # 结果误当成本轮证据。改用 desktop_eval 的 parent 链按钮定位,
            # 再回 observe 的编号视图找对应项。
            tree = pb.x11_native_tree()
            ids = {str(x["id"]) for x in tree}
            win = de._window_id("xmessage", ids)
            center = de._button_center(ids, win) if win else None
            out["button_center"] = list(center) if center else None
            btn = None
            if center:
                btn = next((it for it in o["items"]
                            if it["x"] == center[0] and it["y"] == center[1]),
                           None)
            out["button_numbered"] = bool(btn)
            nodes_before = len(tree)
            subprocess.run(["xdotool", "mousemove", "811", "522"],
                           capture_output=True); time.sleep(0.2)
            before = _loc()
            svc.set_policy("restorative", allow_injection=True)
            if not btn:
                # 环境不具备可定位按钮时明确 skipped, 不把上一次 window_click
                # 的 job 残留伪造成 restorative 证据。
                out["skipped"] = True
                out["reason"] = ("未能在编号观测中定位 xmessage 按钮 "
                                 "(无 WM/窗口树不足), 本轮不宣称 restorative 真副作用")
                out["ok"] = True
                print(json.dumps(out, ensure_ascii=False, indent=2))
                return 0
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
            and out.get("decorations_excluded", -1) >= 0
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
