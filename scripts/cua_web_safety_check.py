#!/usr/bin/env python3
"""v51 CI 门禁: Web 后台 CUA 的安全边界在服务端, 不在浏览器 confirm()。

`/api/cua/policy` 切到 restorative 会真 XTest 注入 (短暂抢鼠标)。此前只有
前端 confirm() 挡着, 脚本直接 POST 即可绕过 —— 与「后台不打扰用户」硬约束
冲突。本门禁校验服务端强制、双实现等价、前端携带显式标志、演练不绕过。

    python scripts/cua_web_safety_check.py
"""
from __future__ import annotations
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _text(p: str) -> str:
    return (ROOT / p).read_text(encoding="utf-8")


def main() -> int:
    bridge = _text("tuan_cli/web/cua_bridge.py")
    server = _text("tuan_cli/web/server.py")
    handler = _text("tuan_cli/web/handler.py")
    front = _text("tuan_cli/web/_frontend_cua.py")
    drill = _text("scripts/cua_web_pointer_drill.py")

    def _cua_eps(src: str) -> set[str]:
        return set(re.findall(r'"(/api/cua/[a-z]+)"', src))

    checks = {
        # 服务端强制: set_policy 对 restorative 要求显式标志并拒绝时留审计
        "bridge_signature_has_allow_injection":
            "def set_policy(self, policy: str, *, allow_injection" in bridge,
        "bridge_refuses_without_flag":
            'policy == "restorative" and not allow_injection' in bridge
            and "set_policy_refused_injection" in bridge,
        "bridge_hint_present": "allow_injection=true" in bridge,
        # server.py 与 handler.py 两套实现都必须传递标志, 且端点集合一致
        "server_passes_flag": "allow_injection=bool((body or {}).get(\"allow_injection\"" in server,
        "handler_passes_flag": "allow_injection=bool((body or {}).get(\"allow_injection\"" in handler,
        "dual_impl_same_endpoints": _cua_eps(server) == _cua_eps(handler)
                                    and len(_cua_eps(server)) == 9,
        # 前端确认后携带标志 (confirm 不是安全边界, 但仍是 UX 层)
        "frontend_confirm_and_flag":
            "v==='restorative'&&!confirm(" in front
            and "allow_injection:(v==='restorative')" in front,
        # 演练显式带标志, 不靠默认放行
        "drill_explicit_flag":
            'set_policy("restorative", allow_injection=True)' in drill,
        # 拒绝也进审计
        "refusal_audited": "set_policy_refused_injection" in bridge,
    }
    out = {"ok": all(checks.values()), "checks": checks}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
