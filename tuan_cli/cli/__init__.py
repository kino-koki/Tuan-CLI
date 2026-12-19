"""命令行入口包。

tuan 主程序入口 (pyproject [project.scripts] tuan = "tuan_cli.cli:main")。
除透传 parser.main 外, 额外拦截 `tuan --desktop` 子命令:
任意目录一键启动桌面端 (claude-desktop-app 壳), 免 cd 免记忆路径。
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

# 顶层**不**导入 .parser: 它连带 parser_commands / 9 个 subcommands 分片 /
# 静态注册表, 是冷启动最重的一段。`--version` 快速通道与本文件 main()
# 的绝大多数轻量路径都不需要它, 推迟到真正分发那一刻。
import logging
log = logging.getLogger(__name__)

__all__ = ["main"]

# 更名前的旧命令名 —— **已彻底废弃**, 不再是入口点 (见 pyproject [project.scripts])。
# 保留此常量仅为兜底: 若机器上残留旧版安装的启动器 (shim 仍指向本模块),
# 直接明确报错并非零退出, 而不是静默当作 tuan 运行。
LEGACY_COMMAND_NAME = "qxt"
CURRENT_COMMAND_NAME = "tuan"


def _reject_legacy_command_name() -> None:
    """若以已废弃的旧命令名启动, 明确报错并退出 (兜底旧 shim)。

    正常安装下不会触发 —— `qxt` 已从 [project.scripts] 移除。
    """
    try:
        prog = os.path.basename(sys.argv[0] or "").lower()
    except Exception as exc:  # noqa: BLE001
        log.debug("_reject_legacy_command_name(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
        return
    if prog.endswith(".exe"):
        prog = prog[:-4]
    if prog == LEGACY_COMMAND_NAME:
        sys.stderr.write(
            f"[{CURRENT_COMMAND_NAME}] 错误: 命令 `{LEGACY_COMMAND_NAME}` 已废弃, 不再可用。\n"
            f"       请改用 `{CURRENT_COMMAND_NAME}` (例如 `{CURRENT_COMMAND_NAME} models`)。\n"
            f"       若仍能调用到本命令, 说明装的是旧版本: 执行 "
            f"`pip install -U tuan-cli` 后旧启动器会被移除。\n"
        )
        raise SystemExit(2)


def main(argv: list | None = None) -> int:
    _reject_legacy_command_name()
    args = list(argv if argv is not None else sys.argv[1:])
    # 极速通道: `tuan --version` 的唯一产物是 argparse action="version" 的
    # 一行输出 (f"tuan {__version__}")。精确匹配这一最窄形态时直接打印,
    # 完全不构建 94 个子命令的 argparse 树、不进 config / core 体系。
    # 组合形态 (--profile x --version 等) 仍走原路径, 行为逐字不变。
    if args == ["--version"]:
        from ..version import __version__
        print(f"tuan {__version__}")
        return 0
    # 整进程 OS 边界: 在**任何**子系统被导入之前, 需要时 os.execvp 重执行
    # 整个解释器 (bwrap mount/pid/ipc/uts ns 或 Seatbelt)。之后内置文件工具、
    # 插件、MCP、审计全部在内核边界内; 不包装 / 不可用一律如实标降级。
    # 放在 --version 极速通道之后, 保持该窄形态逐字不变。
    try:
        from ..whole_process_sandbox import ensure as _ensure_whole_sandbox
        _ensure_whole_sandbox(args)
    except SystemExit:
        raise
    except Exception as exc:  # 宽异常兜底: 不静默, doctor 可复核
        log.warning("整进程 OS 边界接线失败 (doctor 可复核): %s", exc)
    # 进程级出网总闸: 在所有真实子命令之前安装。关闭状态下, socket 层
    # 拒绝一切"供应商以外"的出站连接, 覆盖 Web/CDP/MCP/ACP/工具/插件等
    # 所有不经 SandboxManager 裁决的系统。只 patch 两个 socket 钩子,
    # 不读配置、不导入 catalog, 冷启动轻路径不受影响 (见 perf-cold-start.md)。
    try:
        from ..net_gate import install as _install_net_gate
        _install_net_gate()
    except Exception as exc:  # 宽异常兜底 (fail-closed): 闸门装不上则拒绝启动
        # 装不上闸门就没有"任何系统都拦得住"的强制点; 不静默降级为裸跑,
        # 直接拒绝启动并给出可操作提示 (fail-closed at process level)。
        sys.stderr.write(
            f"[tuan] 出网总闸安装失败, 已拒绝启动 (避免无强制点的联网): {exc}\n"
            f"       请用 `tuan Internet status` 复核或报告该环境限制。\n")
        return 2
    # 子进程出网总闸: patch subprocess.Popen / asyncio spawn 工厂, 覆盖全仓
    # 180+ 处不经过 core/proc 的裸调出口。只装钩子不做能力探测 (探测在第一次
    # 真实子进程启动时惰性发生), 冷启动不受影响; 失败只如实标注不阻断启动,
    # 因为 net_gate 的 socket 钩子仍在主进程生效。
    try:
        from ..child_guard import install as _install_child_guard
        _install_child_guard()
    except Exception as exc:  # 宽异常兜底: 不静默, doctor 的 hook 行会显示未安装
        log.warning("子进程出网钩子安装失败 (doctor 可复核): %s", exc)
    # 首次启动 / 从旧版升级: 让用户自己选一套安全姿态 (交互 TTY 才弹)。
    # 必须放在 _enter_default_workspace 之前 —— 工作区落点读的正是这份配置;
    # 非交互/只读命令只按最严格档落盘, 不阻塞也不"迷迷糊糊"沿用旧值。
    try:
        from .cmd_security_setup import maybe_run_security_setup
        _rc = maybe_run_security_setup(args)
        if _rc:
            return _rc
    except Exception as exc:  # 宽异常兜底 (fail-closed): 向导异常不掀翻启动
        sys.stderr.write(f"[tuan] 安全姿态向导异常 (按最严格临时姿态): {exc}\n")
    # 数据盘模式 (Windows + 可写非系统盘 D 盘): 启动时确保两个专用目录存在,
    # 并跑一次带 24h 节流的自动清理 (默认关闭, 开销 = 一次 stat)。
    # 非数据盘模式完全不碰磁盘, 保持其它平台原行为。
    try:
        from .. import storage_paths as _sp
        if _sp.using_data_drive():
            roots = _sp.ensure_storage_roots()
            for _e in roots["errors"]:
                log.warning("数据盘目录准备: %s", _e)
            _sp.maybe_auto_clean()
    except Exception as exc:  # 宽异常兜底 (fail-closed): 位置/清理不阻断启动
        log.warning("数据盘准备降级 (不静默): %s", exc)
    if args and args[0] == "--desktop":
        return _run_desktop(args[1:])
    # 工作目录: 默认尊重用户启动时的当前目录 (CWD), 不跳转 (2026-10-18 修正,
    # 修复「无论进入什么目录都强制转 D:\DeliveryOptimization\Tuan-Workspace」)。
    # 显式 --workspace / TUAN_WORKSPACE / agent.workspace 时用指定目录;
    # TUAN_AUTO_WORKSPACE=1 可恢复旧行为 (自动进入内置独立工作区)。见 paths.py。
    _enter_default_workspace(args)
    from .parser import main as _parser_main
    return _parser_main()


def _enter_default_workspace(args: list) -> None:
    """主入口钩子: 创建并进入默认工作目录 (失败不阻断启动)。"""
    try:
        from ..paths import maybe_enter_default_workspace

        maybe_enter_default_workspace(args)
    except Exception as exc:  # noqa: BLE001 - 位置选择不可阻塞启动
        log.warning("_enter_default_workspace(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)


def _run_desktop(args: list) -> int:
    """tuan --desktop [--install|--check|--help] —— 一键启动桌面端。

    定位项目根下的 scripts/tuan_desktop.py 启动器 (独立进程内动态加载,
    避免 scripts/ 未声明为包导致的导入问题), 并把后续参数原样透传。
    """
    root = Path(__file__).resolve().parent.parent.parent
    launcher = root / "scripts" / "tuan_desktop.py"
    if not launcher.exists():
        print(f"[青小团] 未找到桌面端启动器: {launcher}")
        return 1
    spec = importlib.util.spec_from_file_location("tuan_desktop_launcher", launcher)
    if spec is None or spec.loader is None:
        print(f"[青小团] 无法加载桌面端启动器: {launcher}")
        return 1
    mod = importlib.util.module_from_spec(spec)
    sys.modules["tuan_desktop_launcher"] = mod
    spec.loader.exec_module(mod)
    saved = sys.argv
    sys.argv = ["tuan_desktop"] + args
    try:
        return int(mod.main() or 0)
    finally:
        sys.argv = saved
