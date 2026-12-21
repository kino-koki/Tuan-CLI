#!/usr/bin/env python3
"""v50 CI 门禁: 真机演练的环境可移植性 + 显示栈自洽。

v49 的第 23 步演练在「CI 自起裸 Xvfb(无 xfwm4)」下假红: 硬编码按钮坐标
(328,355) 只在带 WM 装饰偏移时成立, 且把上一次 job 残留当成 restorative
证据。本门禁把这些降级点变成静态哨兵, 防止演练再被环境耦合反噬。

    python scripts/cua_drill_portability_check.py
"""
from __future__ import annotations
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main() -> int:
    ci = (ROOT / "scripts/cua_ci.sh").read_text(encoding="utf-8")
    drill = (ROOT / "scripts/cua_web_pointer_drill.py").read_text(encoding="utf-8")
    boot = (ROOT / "scripts/cua_gui_boot.sh").read_text(encoding="utf-8")
    checks = {
        # CI 自起显示栈必须带 WM (真实窗口生命周期)
        "ci_starts_xfwm4": "xfwm4 --display" in ci and "CUA_WM_PID" in ci,
        "ci_trap_kills_wm": 'kill "${CUA_WM_PID:-}"' in ci,
        "gui_boot_has_wm": "xfwm4" in boot and "GUI_READY" in boot,
        # 演练动态定位按钮, 不再硬编码带 WM 装饰偏移的坐标
        "drill_uses_button_center": "_button_center" in drill,
        "no_hardcoded_button_xy": "328" not in drill and "355" not in drill,
        # 定位不到按钮时明确 skipped, 不伪造旧 job 证据
        "drill_honest_skip": '"skipped": True' in drill and "reason" in drill,
        "drill_reports_center": '"button_center"' in drill,
        # 装饰排除只是报告字段, 不再断言 >0 (无 WM 时 0 合法)
        "decorations_not_asserted_positive": "decorations_excluded" in drill
                                             and ">= 0" in drill,
    }
    out = {"ok": all(checks.values()), "checks": checks}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
