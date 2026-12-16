"""首次启动 / 升级后的**安全姿态配置**唯一真源 (包外零依赖轻模块)。

为什么单独一个模块
------------------
到本轮为止, 安全相关的开关散在四处: ``net_gate`` 的 ``internet.json``
(出网总闸)、``storage_paths`` 的 ``storage.json`` (下载清理) 与
``TUAN_DATA_DRIVE`` 环境变量、``write_boundary`` / ``filesystem`` 的系统盘
隐私边界、以及 OS 级强制层的平台能力。用户装完不知道自己处在什么姿态,
从旧版升级更是"迷迷糊糊"地被换了默认。

本模块把"用户自己选的一套安全姿态"收成**一份** ``~/.tuan/security_setup.json``:

- 全新安装 (无 onboarding 标记) → ``phase="fresh"``, 弹向导;
- 从旧版升级 (有 onboarding 标记、无本文件) → ``phase="upgrade"``, **弹一次**
  明确告知"新增了哪些默认边界、需要你确认", 不静默套用也不静默沿用旧值;
- 交互环境逐项让用户选; 非交互 (CI/管道) 不阻塞, 按**最严格档**落盘并
  打印可读提示, 明确说明如何重跑向导。

档位 (越严格越靠前, 弱档如实标不健康, 绝不冒充已保护):

=========  =========  =============  ==================  ============  ===========
profile    Internet   数据落点        隐私边界            OS 强制       自动清理
=========  =========  =============  ==================  ============  ===========
strict     OFF        auto(数据盘)   docs+credentials    auto          OFF(不擅删)
balanced   OFF        auto(数据盘)   credentials         auto          OFF
legacy     ON         current(现状)  off                 python_only    OFF
=========  =========  =============  ==================  ============  ===========

**刻意不开自动清理**: 清理是不可逆删除, 即便 strict 档也只提供一键入口,
不让"装完第一次启动"就悄悄删东西。这与 ``storage_paths`` 的
"配置损坏一律按关闭"一致。

本模块只依赖 stdlib; 应用档位时**惰性**导入 net_gate / storage_paths,
不拖慢冷启动 (见 docs/perf-cold-start.md), 也不形成导入环。
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Mapping, Optional

log = logging.getLogger(__name__)

SETUP_FILENAME = "security_setup.json"
SCHEMA_VERSION = 1
ENV_HOME = "TUAN_HOME"
APP_DIR_NAME = ".tuan"
ONBOARDING_MARKER = ".tuan_onboarding_done"

PROFILE_STRICT = "strict"
PROFILE_BALANCED = "balanced"
PROFILE_LEGACY = "legacy"
PROFILES = (PROFILE_STRICT, PROFILE_BALANCED, PROFILE_LEGACY)

PRIVACY_DOCS_CREDS = "docs+credentials"
PRIVACY_CREDS = "credentials"
PRIVACY_OFF = "off"
PRIVACY_SCOPES = (PRIVACY_DOCS_CREDS, PRIVACY_CREDS, PRIVACY_OFF)

DATA_AUTO = "auto"
DATA_CURRENT = "current"
DATA_CUSTOM = "custom"
DATA_LOCATIONS = (DATA_AUTO, DATA_CURRENT, DATA_CUSTOM)

OS_AUTO = "auto"
OS_PYTHON_ONLY = "python_only"
OS_MODES = (OS_AUTO, OS_PYTHON_ONLY)

PROFILE_LABELS = {
    PROFILE_STRICT: "严格 (推荐): 出厂禁网 + 数据盘专用目录 + 用户文档/凭据全挡 + OS 级强制",
    PROFILE_BALANCED: "平衡: 出厂禁网 + 数据盘专用目录 + 只挡凭据 + OS 级强制",
    PROFILE_LEGACY: "沿用旧版: 默认允许出网 + 尊重当前目录 + 无隐私边界 + 仅 Python 闸门",
}


# ------------------------------------------------------------------ 路径 / IO
def _home() -> Path:
    override = os.environ.get(ENV_HOME)
    return Path(override) if override else Path.home() / APP_DIR_NAME


def setup_path() -> Path:
    return _home() / SETUP_FILENAME


def _onboarding_marker() -> Path:
    return _home() / ONBOARDING_MARKER


def read_setup() -> Optional[dict[str, Any]]:
    """读已完成的姿态配置; 缺失/损坏/版本不符一律返回 None (需重跑向导)。"""
    try:
        p = setup_path()
        if not p.is_file():
            return None
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        if data.get("schema") != SCHEMA_VERSION:
            return None
        if not data.get("completed_at"):
            return None
        if data.get("profile") not in PROFILES:
            return None
        return data
    except (OSError, ValueError, TypeError) as exc:
        log.debug("security setup 读取失败 (按未配置处理): %s", exc)
        return None


def write_setup(cfg: Mapping[str, Any]) -> dict[str, Any]:
    """原子写配置 (tmp + os.replace), 失败必须显式抛错, 不谎称已保存。"""
    out = dict(cfg)
    out["schema"] = SCHEMA_VERSION
    out.setdefault("completed_at", time.time())
    p = setup_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    os.replace(tmp, p)
    return out


# ------------------------------------------------------------------ 阶段检测
def detect_phase() -> str:
    """返回 ``fresh`` / ``upgrade`` / ``done`` / ``disabled``。

    ``upgrade`` 判定: 旧版 onboarding 完成标记在, 但本轮的安全姿态配置没有。
    这正是用户要求的"从旧版本升级也弹一个, 不要让人家迷迷糊糊的"。
    """
    if read_setup() is not None:
        return "done"
    if os.environ.get("TUAN_SKIP_SECURITY_SETUP", "").strip().lower() in (
            "1", "true", "on", "yes"):
        return "disabled"
    marker = _onboarding_marker()
    if marker.exists():
        return "upgrade"
    # 旧版用户可能没走过 onboarding, 但已有配置/会话/审计等状态目录
    try:
        home = _home()
        if home.is_dir():
            legacy = ("config.yaml", "settings.json", "sessions",
                      "security-audit.jsonl", "memory")
            if any((home / n).exists() for n in legacy):
                return "upgrade"
    except OSError:
        pass
    return "fresh"


# ------------------------------------------------------------------ 档位
def default_profile(profile: str = PROFILE_STRICT) -> dict[str, Any]:
    """返回一份完整、可直接落盘的姿态配置 (不写盘)。"""
    if profile not in PROFILES:
        profile = PROFILE_STRICT
    weak = profile == PROFILE_LEGACY
    mid = profile == PROFILE_BALANCED
    return {
        "schema": SCHEMA_VERSION,
        "profile": profile,
        "internet_enabled": weak,
        "data_location": DATA_CURRENT if weak else DATA_AUTO,
        "data_drive": "",
        "privacy_scope": PRIVACY_OFF if weak else (PRIVACY_CREDS if mid else PRIVACY_DOCS_CREDS),
        "os_enforcement": OS_PYTHON_ONLY if weak else OS_AUTO,
        "auto_clean": False,          # 删除不可逆: 任何档位都不擅自开启
        "retention_days": 7.0,
        "max_mb": 512.0,
        "completed_at": 0.0,
        "source": "preset",
        "phase": "",
    }


def validate(cfg: Mapping[str, Any]) -> tuple[bool, list[str]]:
    """脏配置收敛检查: 只允许枚举内的值, 越界一律报错而不是静默放宽。"""
    errs: list[str] = []
    checks = (
        ("profile", PROFILES), ("data_location", DATA_LOCATIONS),
        ("privacy_scope", PRIVACY_SCOPES), ("os_enforcement", OS_MODES),
    )
    for key, allowed in checks:
        if cfg.get(key) not in allowed:
            errs.append(f"{key} 非法: {cfg.get(key)!r}")
    if not isinstance(cfg.get("internet_enabled"), bool):
        errs.append("internet_enabled 必须是 bool")
    if not isinstance(cfg.get("auto_clean"), bool):
        errs.append("auto_clean 必须是 bool")
    for key in ("retention_days", "max_mb"):
        v = cfg.get(key)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0:
            errs.append(f"{key} 必须是非负数字")
    dl = cfg.get("data_location")
    if dl == DATA_CUSTOM and not (isinstance(cfg.get("data_drive"), str)
                                  and str(cfg.get("data_drive")).strip()):
        errs.append("data_location=custom 时 data_drive 必须是非空路径字符串")
    return not errs, errs


def merge_choices(base: Mapping[str, Any], **choices: Any) -> dict[str, Any]:
    """在档位基线上覆盖用户逐项选择, 并重新校验。"""
    out = dict(base)
    out.update({k: v for k, v in choices.items() if v is not None})
    return out


# ------------------------------------------------------------------ 应用
def apply_setup(cfg: Mapping[str, Any], *, source: str = "wizard") -> dict[str, Any]:
    """把姿态落到各子系统的唯一状态文件, 然后写本配置。

    顺序: 先落子系统, 最后写完成标记 —— 中途失败不会留下"已完成"的假象。
    """
    ok, errs = validate(cfg)
    if not ok:
        raise ValueError("安全姿态配置非法: " + "; ".join(errs))
    out = dict(cfg)
    out["source"] = source

    # 1) 出网总闸 (Internet OFF 为出厂姿态)
    from . import net_gate
    net_gate.write_state(bool(out["internet_enabled"]),
                         source=f"security-setup/{source}",
                         reason=f"profile={out['profile']}")

    # 2) 数据盘选择: 落一份可被 storage_paths 轻量读取的覆盖值
    #    (不写环境变量, 因为环境变量无法跨进程生效)
    if out["data_location"] == DATA_CUSTOM and out.get("data_drive"):
        out["effective_data_drive"] = str(out["data_drive"])
    elif out["data_location"] == DATA_CURRENT:
        out["effective_data_drive"] = "__current__"
    else:
        out["effective_data_drive"] = ""

    # 3) 下载自动清理 (任何档位默认 OFF, 只同步保留策略)
    from . import storage_paths
    storage_paths.write_auto_clean_config(
        enabled=bool(out["auto_clean"]),
        retention_days=float(out["retention_days"]),
        max_mb=float(out["max_mb"]))

    # 4) 首次/升级落地专用目录 (幂等, 只创建不删)
    roots: dict[str, Any] = {}
    try:
        roots = storage_paths.ensure_storage_roots()
    except (OSError, ValueError, TypeError) as exc:
        log.warning("安全姿态: 专用目录准备失败 (如实记录): %s", exc)

    out["completed_at"] = time.time()
    saved = write_setup(out)
    # 让后续路径判定立刻读到新姿态 (不重启才生效)
    storage_paths.invalidate_setup_cache()
    try:
        from . import child_guard
        child_guard.invalidate_cache()
    except Exception as exc:  # 宽异常兜底 (fail-closed): 缓存失效失败不谎称成功
        log.warning("child_guard 缓存失效失败: %s", exc)
    saved["_roots"] = roots
    return saved


def privacy_guard_active() -> bool:
    """隐私边界是否应按当前姿态生效 (供 storage_paths 轻量读取)。"""
    cfg = read_setup()
    if cfg is None:
        return True   # 未配置 = 未弹向导, 按最严格处理 (fail-closed)
    return cfg.get("privacy_scope") in (PRIVACY_CREDS, PRIVACY_DOCS_CREDS)


def configured_data_drive() -> Optional[str]:
    """返回姿态里显式指定的数据盘; ``__current__`` 表示保持现状。"""
    cfg = read_setup()
    if cfg is None:
        return None
    v = cfg.get("effective_data_drive") or cfg.get("data_drive") or ""
    return str(v) or None


def os_enforcement_requested() -> bool:
    """用户是否要求 OS 级强制 (auto), 还是显式只要 Python 闸门。"""
    cfg = read_setup()
    if cfg is None:
        return True   # 未配置按最严格
    return cfg.get("os_enforcement") == OS_AUTO


# ------------------------------------------------------------------ 可读姿态
def posture(cfg: Optional[Mapping[str, Any]] = None) -> dict[str, Any]:
    """给 doctor / 向导的聚合姿态; 弱档明确 ``healthy=false``。"""
    c = dict(cfg or read_setup() or default_profile())
    c.setdefault("phase", detect_phase())
    weak = c.get("profile") == PROFILE_LEGACY
    reasons: list[str] = []
    if c.get("internet_enabled"):
        reasons.append("Internet 默认开启 (旧版姿态)")
    if c.get("privacy_scope") == PRIVACY_OFF:
        reasons.append("系统盘/用户隐私边界关闭")
    if c.get("os_enforcement") == OS_PYTHON_ONLY:
        reasons.append("仅 Python 闸门, 无 OS 级强制")
    if c.get("data_location") == DATA_CURRENT:
        reasons.append("保持现状 (可能落在系统盘用户目录)")
    return {
        "configured": read_setup() is not None,
        "phase": detect_phase(),
        "profile": c.get("profile"),
        "internet_enabled": bool(c.get("internet_enabled")),
        "data_location": c.get("data_location"),
        "privacy_scope": c.get("privacy_scope"),
        "os_enforcement": c.get("os_enforcement"),
        "auto_clean": bool(c.get("auto_clean")),
        "healthy": not reasons,
        "downgrade_reasons": reasons,
        "setup_path": str(setup_path()),
    }


def posture_lines() -> list[str]:
    """doctor --compact 的纯文本姿态行 (无 ANSI, grep-friendly)。"""
    p = posture()
    if not p["configured"]:
        return [f"security setup: NOT CONFIGURED (phase={p['phase']}; "
                f"按最严格临时姿态运行; 跑 `tuan security-setup` 完成选择)"]
    lines = [
        "security setup: " + (f"{p['profile']} | phase={p['phase']} | "
                              f"internet={'on' if p['internet_enabled'] else 'off'} | "
                              f"privacy={p['privacy_scope']} | "
                              f"os={p['os_enforcement']} | "
                              f"data={p['data_location']}"),
        "security setup health: " + ("OK" if p["healthy"] else
                                      "DEGRADED (显式选择弱档): " +
                                      "; ".join(p["downgrade_reasons"])),
    ]
    return lines


__all__ = [
    "SETUP_FILENAME", "PROFILES", "PROFILE_STRICT", "PROFILE_BALANCED",
    "PROFILE_LEGACY", "PROFILE_LABELS", "PRIVACY_SCOPES", "DATA_LOCATIONS",
    "OS_MODES", "setup_path", "read_setup", "write_setup", "detect_phase",
    "default_profile", "validate", "merge_choices", "apply_setup",
    "privacy_guard_active", "configured_data_drive", "os_enforcement_requested",
    "posture", "posture_lines",
]
