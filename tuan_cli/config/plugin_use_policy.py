"""plugin.use 按实际安装源校验（融合 OpenCode v2.5.0 / v2.4.6 治理面）。

opencode v2.5.0: "Check plugin.use policy against what npm actually installs,
including aliases, .. paths and Git sources" —— 策略不能只看配置里写的名字，
要核对 npm **实际会装的东西**。v2.4.6 另有企业策略禁远程配对访问。

本模块是 Tuan 侧的等价治理出口:
- :func:`normalize_install_source` 把 npm 名 / alias (``npm:x@y``) /
  相对路径（含 ``..``）/ Git 源（``git+https`` / ``github:`` / ``#ref``）/
  file: / URL 规范化成可比较的规范形态；
- :func:`check_plugin_use` 把策略允许集与**实际安装源**逐一比对；
  未知形态 / 路径逃逸 / 别名影射 / 策略漂移一律 fail-closed 拒绝；
- :func:`remote_access_policy` 提供 ``deny.pair(*)`` 等价的企业策略判定；
- 只做策略裁决，**不执行 npm / git / 任何子进程**，不联网、不落盘。

纪律: 纯 stdlib；异常一律收敛为结构化拒绝。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Tuple

_NPM_NAME = re.compile(r"^(?:@[a-z0-9._-]+/)?[a-z0-9][a-z0-9._-]*$", re.I)
_ESCAPE_PARTS = frozenset({"..", ".git", ".ssh"})


@dataclass(frozen=True)
class InstallSource:
    kind: str                  # npm | alias | path | git | file | url | invalid
    canonical: str
    raw: str
    risky: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {"kind": self.kind, "canonical": self.canonical,
                "raw": self.raw[:120], "risky": self.risky}


@dataclass
class PolicyDecision:
    ok: bool = False
    status: str = "denied"     # allowed | denied
    reasons: List[str] = field(default_factory=list)
    sources: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {"ok": self.ok, "status": self.status,
                "reasons": list(self.reasons), "sources": list(self.sources),
                "network": False, "subprocess": "never_executed"}


def normalize_install_source(raw: str) -> InstallSource:
    """把配置里写的安装源规范化；疑点标 risky，绝不猜测式放行。"""
    s = str(raw or "").strip()
    if not s:
        return InstallSource("invalid", "", s, True)
    low = s.lower()
    if low.startswith("git+") or low.startswith("github:") or \
            low.startswith("git@") or "git+" in low or "#" in s and low.endswith(".git"):
        # git 源带 ref 时保留 ref 作为规范形态的一部分
        return InstallSource("git", s.replace("\\", "/"), s, "#" in s)
    if low.startswith("file:"):
        rest = s[5:].replace("\\", "/")
        risky = ".." in rest.split("/") or rest.startswith("/")
        return InstallSource("file", "file:" + rest.lstrip("/"), s, risky)
    if low.startswith("http://") or low.startswith("https://"):
        return InstallSource("url", s.split("#", 1)[0], s, low.startswith("http://"))
    if low.startswith("npm:"):
        spec = s[4:]
        name = spec.split("@", 1)[0] if not spec.startswith("@") else \
            "@".join(spec.split("@", 2)[:2])
        ok = bool(_NPM_NAME.match(name))
        return InstallSource("alias", "npm:" + name.lower(), s,
                             risky=not ok or "@" in spec[1:])
    if _NPM_NAME.match(s):       # scoped 名 (@scope/tool) 含 "/" 但不是路径
        return InstallSource("npm", s.lower(), s)
    if s.startswith((".", "/", "~")) or "/" in s:
        parts = [p for p in s.replace("\\", "/").split("/") if p]
        risky = any(p in _ESCAPE_PARTS for p in parts) or s.startswith("/")
        return InstallSource("path", "/".join(parts), s, risky)
    return InstallSource("invalid", s[:120], s, True)


def check_plugin_use(policy: Mapping[str, Any],
                     installed_sources: Tuple[str, ...] | List[str]) -> PolicyDecision:
    """策略允许集 vs npm 实际安装源的逐一比对（fail-closed）。"""
    d = PolicyDecision()
    if not isinstance(policy, Mapping):
        d.reasons.append("策略不是对象 (fail-closed)")
        return d
    allow = policy.get("use") or policy.get("allow") or ()
    if not isinstance(allow, (list, tuple)) or not allow:
        d.reasons.append("plugin.use 允许集为空 (无显式授权即拒绝)")
        return d
    allowed: set[str] = set()
    for item in allow:
        src = normalize_install_source(str(item))
        if src.kind in ("invalid",):
            d.reasons.append(f"策略项形态非法: {str(item)[:60]}")
        else:
            allowed.add(src.canonical)
    actual = list(installed_sources or [])
    if not actual:
        d.reasons.append("实际安装源清单为空, 无法证明合规 (fail-closed)")
        return d
    for raw in actual:
        src = normalize_install_source(str(raw))
        d.sources.append(src.to_dict())
        if src.risky or src.kind == "invalid":
            d.reasons.append(f"实际安装源风险/未知形态: {src.canonical[:60]} "
                             f"({src.kind})")
        elif src.canonical not in allowed:
            d.reasons.append(f"实际安装源未在 plugin.use 授权内: {src.canonical[:60]} "
                             f"(alias/../git 影射同样拦下)")
    d.ok = not d.reasons
    d.status = "allowed" if d.ok else "denied"
    return d


def remote_access_policy(policy: Mapping[str, Any], *,
                         requested: str = "pair") -> Tuple[bool, str]:
    """``deny.experimental.server.pair(*)`` 等价判定：禁远程但保留本地。"""
    if not isinstance(policy, Mapping):
        return False, "策略不可用 (fail-closed 拒绝远程访问)"
    deny = policy.get("deny")
    keys = list(deny) if isinstance(deny, (list, tuple, dict)) else \
        ([str(deny)] if deny is not None else [])
    for k in keys:
        ks = str(k).lower()
        if ks.endswith("*") or ks.endswith("pair") or "server.pair" in ks:
            return False, f"企业策略拒绝远程 {requested}; 本地访问保持可用"
    return True, "未登记远程访问禁用策略"


__all__ = ["InstallSource", "PolicyDecision", "normalize_install_source",
           "check_plugin_use", "remote_access_policy"]
