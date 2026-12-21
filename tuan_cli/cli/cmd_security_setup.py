"""``tuan security-setup`` —— 首次启动 / 升级后的安全姿态选择向导。

用户诉求原话: "干脆在首次启动配置里面自己做一套选项, 让用户自己选得了
(已经从旧版本升级的话也是弹一个, 不要让人家迷迷糊糊的。)"

因此本向导有两个入口, 共用同一套选项与同一份配置真源:

- **全新安装**: 主入口 ``tuan`` 在进工作区之前弹一次 (交互 TTY);
- **从旧版本升级**: 检测到旧 onboarding 标记 / 旧状态目录但没有
  ``security_setup.json`` 时, 先把「新增了哪些边界」讲清楚再弹, 不静默
  套用新默认、也不静默沿用旧行为;
- **非交互 / 只读子命令**: 不阻塞, 按最严格档落盘并打印可操作提示;
- **随时重跑**: ``tuan security-setup`` / ``--show`` / ``--preset strict``。

越简单越好: 默认只问「选哪一档」(回车即严格档), 想精细调才进逐项自定义。
不要求提前装任何东西、不编译、不需要管理员授权; Windows 的 ACL 脚本
只生成不自动执行, 在提示里写清"想更强就跑一次"。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Optional

from ._ui_singleton import console
from .parser import _register_command

# 只读/诊断类子命令不弹向导 (仍按最严格档落盘, 不阻塞)
_NO_PROMPT_SUBCOMMANDS = frozenset({
    "--help", "-h", "--version", "doctor", "status", "security-setup",
    "Internet", "storage", "posture", "sandbox", "safe", "config", "help",
    "models", "models", "version", "onboarding",
})


def _interactive() -> bool:
    try:
        return bool(sys.stdin.isatty() and sys.stdout.isatty())
    except (OSError, ValueError, AttributeError):
        return False


def should_prompt(argv: Optional[list[str]] = None) -> bool:
    """是否该在**本次启动**弹向导 (交互 + 不是纯诊断/只读命令)。"""
    if not _interactive():
        return False
    tokens = list(sys.argv[1:]) if argv is None else list(argv)
    if not tokens:
        return True
    head = tokens[0].lstrip("-").lower()
    return head not in {s.lstrip("-").lower() for s in _NO_PROMPT_SUBCOMMANDS}


def _ask(prompt: str, default: str = "") -> str:
    try:
        raw = input(f"  {prompt}" + (f" [{default}]" if default else "") + ": ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return default
    return raw or default


def _ask_choice(prompt: str, choices: dict[str, str], default: str) -> str:
    """数字/名称选择; 非法输入回落到 default (不静默放宽到更弱档)。"""
    print(f"  {prompt}")
    keys = list(choices)
    for i, k in enumerate(keys, 1):
        print(f"    [{i}] {choices[k]}")
    raw = _ask("输入序号或名称", "1")
    if raw in choices:
        return raw
    try:
        idx = int(raw)
        if 1 <= idx <= len(keys):
            return keys[idx - 1]
    except ValueError:
        pass
    print(f"    未识别的选择, 按默认 [{default}]")
    return default


def _print_intro(phase: str) -> None:
    from .. import platform_guard, security_setup as ss

    print()
    if phase == "upgrade":
        print("  ── 从旧版本升级: 安全姿态需要你确认 ──────────────")
        print("  检测到旧的 tuan 状态, 但还没有本轮新增的安全姿态配置。")
        print("  为避免「迷迷糊糊被换默认」, 下面把新增边界逐条列出, 由你选:")
        print("    · 出网总闸: 默认 OFF, 只有模型供应商地址可联网")
        print("    · 数据落点: 下载与工作区可迁往数据盘专用目录")
        print("    · 隐私边界: 系统盘用户文档 / 凭据目录不再被读写")
        print("    · OS 级强制: 用平台自带隔离机制 (bwrap/Seatbelt/受限 token)")
        print("  选「沿用旧版」才会回到允许出网 + 当前目录 + 无隐私边界。")
    else:
        print("  ── 首次启动: 选一套安全姿态 ──────────────────────")
        print("  只需选一档, 回车即最严格档; 之后可随时 `tuan security-setup` 改。")
    print(f"  当前环境: {platform_guard.capability_summary()}")
    print("  说明: 不需要安装额外运行时, 不需要编译; Windows 更强档可选跑一次授权脚本。")
    p = ss.posture()
    if not p["configured"]:
        print("  未选择前按最严格档临时运行 (fail-closed)。")
    print()


def _wizard_choices(phase: str) -> dict[str, Any]:
    from .. import security_setup as ss

    profile = _ask_choice("选一档 (回车 = 严格)", ss.PROFILE_LABELS,
                          ss.PROFILE_STRICT)
    cfg = ss.default_profile(profile)
    custom = _ask("逐项自定义? (y/N)", "n").strip().lower() in ("y", "yes", "是")
    if custom:
        cfg["internet_enabled"] = _ask(
            "Internet 总闸默认开启? (y/N)", "n").strip().lower() in ("y", "yes", "是")
        cfg["data_location"] = _ask_choice(
            "数据落点", {
                ss.DATA_AUTO: "自动: 数据盘专用目录 (D:\\tuan downloads / tuan workspace)",
                ss.DATA_CURRENT: "保持现状: 尊重当前目录, 不改落点",
                ss.DATA_CUSTOM: "自定义数据盘路径",
            }, ss.DATA_AUTO)
        if cfg["data_location"] == ss.DATA_CUSTOM:
            cfg["data_drive"] = _ask("数据盘根目录 (如 D:\\ 或 /mnt/data)", "D:\\")
            cfg["data_location"] = ss.DATA_CUSTOM
        cfg["privacy_scope"] = _ask_choice(
            "隐私边界", {
                ss.PRIVACY_DOCS_CREDS: "全挡: 用户文档 + 凭据/配置目录",
                ss.PRIVACY_CREDS: "只挡凭据/配置目录 (.ssh/.aws/AppData...)",
                ss.PRIVACY_OFF: "关闭 (doctor 会标 DEGRADED)",
            }, ss.PRIVACY_DOCS_CREDS)
        cfg["os_enforcement"] = _ask_choice(
            "OS 级强制", {
                ss.OS_AUTO: "自动: 用平台自带隔离机制 (推荐)",
                ss.OS_PYTHON_ONLY: "仅 Python 闸门 (无 OS 强制, 不健康)",
            }, ss.OS_AUTO)
        raw_days = _ask("下载物保留天数", "7")
        try:
            cfg["retention_days"] = max(0.0, float(raw_days))
        except ValueError:
            pass
        raw_mb = _ask("下载物总体积上限 MB", "512")
        try:
            cfg["max_mb"] = max(0.0, float(raw_mb))
        except ValueError:
            pass
        cfg["auto_clean"] = _ask(
            "启用自动清理? (删除不可逆, 默认 N; 手动 `tuan storage clean` 随时可用)",
            "n").strip().lower() in ("y", "yes", "是")
    cfg["phase"] = phase
    return cfg


def _print_result(cfg: dict[str, Any], roots: dict[str, Any]) -> None:
    from .. import platform_guard, security_setup as ss

    print()
    print(f"  已选定: {ss.PROFILE_LABELS.get(cfg['profile'], cfg['profile'])}")
    print(f"    Internet 默认    : {'ON' if cfg['internet_enabled'] else 'OFF'}")
    print(f"    数据落点         : {cfg['data_location']}"
          + (f" ({cfg.get('data_drive')})" if cfg.get("data_drive") else ""))
    print(f"    隐私边界         : {cfg['privacy_scope']}")
    print(f"    OS 强制          : {cfg['os_enforcement']}")
    print(f"    自动清理         : {'ON' if cfg['auto_clean'] else 'OFF (不擅删)'}")
    for w in roots.get("written", []):
        print(f"    已生成平台配置   : {w}")
    for a in roots.get("pending_user_action", []):
        print(f"    [可选, 更强]     : {a}")
    if cfg["os_enforcement"] == ss.OS_AUTO:
        try:
            gen = platform_guard.ensure_generated_config()
            for w in gen.get("written", []):
                print(f"    已生成平台配置   : {w}")
            for a in gen.get("pending_user_action", []):
                print(f"    [可选, 更强]     : {a}")
        except Exception as exc:  # 宽异常兜底 (fail-closed): 配置生成不阻断向导
            print(f"    平台配置生成失败 (如实记录): {type(exc).__name__}")
    p = ss.posture()
    print(f"  健康度: {'OK' if p['healthy'] else 'DEGRADED — ' + '; '.join(p['downgrade_reasons'])}")
    print("  随时重跑: `tuan security-setup`; 查看: `tuan security-setup --show`")
    print()


def run_security_setup(*, interactive: Optional[bool] = None,
                       force: bool = False) -> int:
    """执行首次/升级向导。返回 0 (失败也只是不阻塞, 但会如实报错)。

    ``force=False`` 且已完成过配置时直接返回; 非交互按最严格档落盘。
    """
    from .. import security_setup as ss

    if not force and ss.detect_phase() == "done":
        return 0
    phase = ss.detect_phase()
    if phase == "disabled":
        return 0
    inter = _interactive() if interactive is None else interactive
    if inter:
        _print_intro(phase)
        cfg = _wizard_choices(phase)
        source = "wizard"
    else:
        # 非交互**不落盘完成标记**: 否则一次 CI/管道调用就把"首次启动向导"
        # 消费掉, 用户真正交互启动时反而不弹了。各子系统在读不到配置时本来
        # 就按最严格档 fail-closed, 无需写任何状态。
        if phase == "upgrade":
            print("  [tuan] 检测到从旧版本升级: 未交互, 按最严格档临时运行;",
                  file=sys.stderr)
        else:
            print("  [tuan] 非交互首次启动: 按最严格档临时运行 (不阻塞);",
                  file=sys.stderr)
        print("         `tuan security-setup` 可查看并自己选一套姿态。",
              file=sys.stderr)
        return 0
    try:
        saved = ss.apply_setup(cfg, source=source)
    except (OSError, ValueError, TypeError) as exc:
        print(f"  [tuan] 安全姿态落盘失败 (不谎称已配置): {exc}")
        return 1
    roots = saved.get("_roots") or {}
    if inter:
        _print_result(dict(saved), roots)
    return 0


def maybe_run_security_setup(argv: Optional[list[str]] = None) -> int:
    """主入口钩子: 首次/升级弹一次; 非交互或只读命令只落最严格档, 不阻塞。"""
    from .. import security_setup as ss

    phase = ss.detect_phase()
    if phase in ("done", "disabled"):
        return 0
    if should_prompt(argv):
        return run_security_setup(interactive=True)
    # 不弹但也不"迷迷糊糊": 只读提示 + 按最严格档临时运行, 不写完成标记
    return run_security_setup(interactive=False)


def cmd_security_setup(args: Any) -> int:
    """``tuan security-setup`` CLI 入口。"""
    from .. import security_setup as ss

    if getattr(args, "show", False):
        p = ss.posture()
        if getattr(args, "json", False):
            print(json.dumps(p, ensure_ascii=False, indent=2))
        else:
            for line in ss.posture_lines():
                print(line)
            print(f"  配置: {p['setup_path']}")
            print("  随时重跑: `tuan security-setup` (交互选档/逐项自定义)")
        return 0
    preset = getattr(args, "preset", None)
    if preset:
        if preset not in ss.PROFILES:
            console.print(f"[red]未知档位: {preset}[/red] 可选: {', '.join(ss.PROFILES)}")
            return 2
        cfg = ss.default_profile(preset)
        cfg["phase"] = ss.detect_phase()
        try:
            saved = ss.apply_setup(cfg, source=f"preset:{preset}")
        except (OSError, ValueError) as exc:
            console.print(f"[red]落盘失败: {exc}[/red]")
            return 1
        if getattr(args, "json", False):
            print(json.dumps({k: v for k, v in saved.items() if k != "_roots"},
                             ensure_ascii=False, indent=2))
        else:
            console.print(f"[green]已应用档位 {preset}[/green]")
            for line in ss.posture_lines():
                print(line)
        return 0
    return run_security_setup(force=True)


_register_command("cmd_security_setup", ".cmd_security_setup")
