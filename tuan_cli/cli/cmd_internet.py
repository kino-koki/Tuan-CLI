"""``tuan Internet`` —— 对「供应商以外地址」出网的总开关。

出厂姿态: **关闭**。关闭时, 进程级出网总闸 (``tuan_cli/net_gate.py``)
在 ``socket.getaddrinfo`` / ``socket.connect`` 层拒绝所有非供应商、非回环的
出站连接; 子进程由 ``plan_egress`` / ``egress_proxy`` / 融合沙箱 netns 承担。
只有模型供应商地址 (63 个 preset 的 base_url 主机) 恒可用。

  tuan Internet            # 开启 (等同于 on)
  tuan Internet on         # 开启
  tuan Internet off        # 关闭
  tuan Internet status     # 查看姿态 (--json)
  tuan Internet on --for 600   # 临时开启 10 分钟
  tuan Internet on --session   # 只影响当前进程, 不落盘

对应 TUI 里的 ``/Internet`` (同一实现, 见 cmd_slash.py)。
"""
from __future__ import annotations

import json
from typing import Any

from ._ui_singleton import console
from .parser import _register_command


def _status_text(st: dict[str, Any]) -> str:
    on = bool(st.get("enabled"))
    lines = [
        ("[bold]Internet 出网总闸[/bold]: "
         + ("[green]ON[/green]  允许对供应商以外的地址联网"
            if on else "[yellow]OFF[/yellow]  仅供应商地址 + 本机回环可出网")),
        f"  来源        : {st.get('source')}",
        f"  状态文件    : {st.get('state_path')}",
        f"  供应商主机  : {st.get('provider_host_count')} 个 (由 provider_catalog 代码生成)",
        f"  进程钩子    : {'已安装' if st.get('installed') else '未安装'}",
        f"  环境变量    : {st.get('env_switch') or '(未设置)'} ({'TUAN_INTERNET'})",
    ]
    exp = st.get("expires_at")
    if exp:
        lines.append(f"  到期时间    : {exp}")
    stats = st.get("stats") or {}
    lines.append(
        "  本进程计数  : 供应商 {} / 回环 {} / Internet {} / 拒绝 {}".format(
            stats.get("allowed_provider", 0), stats.get("allowed_local", 0),
            stats.get("allowed_internet", 0), stats.get("denied", 0)))
    return "\n".join(lines)


def cmd_internet(args: Any) -> int:
    from .. import net_gate as g

    action = (getattr(args, "internet_cmd", None) or "on").strip().lower()
    if action not in ("on", "off", "status"):
        console.print("[red]用法: tuan Internet [on|off|status][/red]")
        return 2

    if action == "status":
        st = g.status()
        if getattr(args, "json", False):
            console.print(json.dumps(st, ensure_ascii=False, indent=2))
        else:
            console.print(_status_text(st))
        return 0

    enabled = action == "on"
    persist = not bool(getattr(args, "session", False))
    ttl = float(getattr(args, "for_seconds", 0) or 0)
    try:
        state = g.write_state(enabled, source="cli/tuan Internet",
                              reason="explicit operator action",
                              ttl_seconds=ttl, persist=persist)
    except RuntimeError as exc:
        console.print(f"[red]{exc}[/red]")
        return 1

    st = g.status()
    if not getattr(args, "json", False):
        if enabled:
            console.print("[green]Internet 已开启[/green]" +
                          (" (仅本次进程, 未落盘)" if not persist else "") +
                          (f", {int(ttl)} 秒后自动到期" if ttl > 0 else ""))
        else:
            console.print("[yellow]Internet 已关闭[/yellow] —— "
                          "供应商以外的出站连接由进程级总闸拒绝。")
        if enabled and not persist:
            console.print("[dim]注意: --session 只影响当前进程; 新起的 tuan 进程仍为出厂 OFF。[/dim]")
        if not enabled and st.get("env_switch", "").strip().lower() in ("1", "true", "on", "yes"):
            console.print("[yellow]警告: TUAN_INTERNET 环境变量仍为开启, "
                          "新进程会按显式开启处理; 请 unset 后再复核。[/yellow]")
        console.print(_status_text(st))
    else:
        console.print(json.dumps({"action": action, "state": state,
                                  "status": st}, ensure_ascii=False, indent=2))
    return 0


_register_command("cmd_internet", ".cmd_internet")
