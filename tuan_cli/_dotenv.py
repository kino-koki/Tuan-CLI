"""``~/.tuan/.env`` 加载 —— CLI 启动路径上的零依赖轻模块。

为什么放在包外: 只要 ``import tuan_cli.config.xxx``, Python 就会先执行
``config/__init__.py`` (连带 defaults / loader / _yaml / core.errors, 实测
冷启动约 0.5s)。而 ``main()`` 第一件事只是把 .env 的密钥放进环境变量 ——
``--version`` / ``--help`` 也付这份代价。本模块挂在 ``tuan_cli`` 顶层且只
依赖 stdlib, 让启动链先走轻路径;
完整的配置组合视图 (Config / home_dir / 迁移) 仍由 ``loader.py`` 在真正
需要时加载, 行为不变, 只是把「读配置」推迟到用得上的那一刻。

注意: ``home_dir()`` 里的旧目录迁移属尽力而为, 发生在实际读配置时;
本模块不做迁移, 但也不改任何目录, 因此不会丢用户数据。
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)

APP_DIR_NAME = ".tuan"


def default_home() -> Path:
    """不触发迁移的 home 解析: ``TUAN_HOME`` 优先, 否则 ``~/.tuan``。"""
    override = os.environ.get("TUAN_HOME")
    if override:
        return Path(override)
    return Path.home() / APP_DIR_NAME


def load_dotenv(home: Optional[Path] = None) -> None:
    """把 home/.env 的键值加载进进程环境变量 (不覆盖已有变量)。"""
    env_path = (home or default_home()) / ".env"
    if not env_path.exists():
        return
    try:
        text = env_path.read_text(encoding="utf-8")
    except OSError:
        return
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


__all__ = ["APP_DIR_NAME", "default_home", "load_dotenv"]
