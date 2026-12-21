#!/usr/bin/env python3
"""v48 CI 门禁: 主 CLI /cua 接线 + background fail-closed + 契约基线形状。

    python scripts/cua_entry_check.py        # JSON 报告
"""
from __future__ import annotations
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main() -> int:
    out: dict = {"ok": False}
    try:
        from tuan_cli.cli.cmd_slash import SLASH_COMMAND_NAMES, _CMD_META
        from tuan_cli.cli.slash_tier import slash_command_tier
        from tuan_cli.tui import main_menu as mm
        from tuan_cli.tools.cua import api_contract as ac
        from tuan_cli.tools.cua.executor import Executor
        from tuan_cli.tools.cua.protocol import Command
        import inspect

        names = list(SLASH_COMMAND_NAMES)
        src = inspect.getsource(sys.modules["tuan_cli.cli.cmd_slash"])
        checks = {
            "in_authoritative_list": "/cua" in names,
            "declared_once": names.count("/cua") == 1,
            "dispatch_branch": 'head == "/cua"' in src,
            "meta_documented": "/cua" in _CMD_META,
            "expert_tier": slash_command_tier("/cua") == "expert",
            "menu_cua_module": [m for m in mm.list_modules()
                                if m["id"] == "cua"][0]["commands"] == ["cua"],
            "menu_no_duplicates": mm.cross_check(
                known_commands=names)["error_count"] == 0,
            "baseline_shape": all(r["shape_ok"] for r in
                                  ac.verify_history()["results"].values()),
            "contract_version": ac.CONTRACT_VERSION,
        }
        # Executor: background 无钩子时副作用命令 fail-closed, 不调全局 backend
        calls = []
        e0 = Executor(mode="background", backend=lambda c: calls.append(c) or "GLOBAL")
        r0 = e0.execute(Command("scroll", {"delta": -3}))
        checks["fail_closed_no_backend"] = (not r0.ok and not calls
                                            and r0.skipped)
        hooked = []
        e1 = Executor(mode="background",
                      backend=lambda c: calls.append(c) or "GLOBAL",
                      background_action=lambda c: hooked.append(c.name) or "WINDOW")
        r1 = e1.execute(Command("hotkey", {"combo": "ctrl+s"}))
        checks["hook_used_no_backend"] = (
            r1.ok and hooked == ["hotkey"] and not calls
            and "WINDOW" in r1.detail)
        # 非副作用控制命令仍可走 backend, 不误伤
        e1.execute(Command("done", {}))
        checks["control_command_passthrough"] = any(
            c.name == "done" for c in calls)

        # Web 桥接接线 (不依赖 DISPLAY)
        from tuan_cli.web.cua_bridge import BackgroundCuaService
        svc = BackgroundCuaService(str(ROOT), quiet_seconds=0.1)
        svc._ensure()
        if svc.available:
            checks["web_hook_attached"] = (
                getattr(svc._agent.executor, "background_action", None)
                is not None)
            svc.close()
        else:
            checks["web_hook_attached"] = False
        out["checks"] = checks
        out["ok"] = all(v if isinstance(v, bool) else bool(v)
                        for k, v in checks.items() if k != "contract_version")
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out["ok"] else 1
    except Exception as exc:  # noqa: BLE001
        out["error"] = repr(exc)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
