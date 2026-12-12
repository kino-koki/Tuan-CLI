"""marketplace 来源策略: ``strictKnownMarketplaces`` / ``blockedMarketplaces``。

对齐 Claude Code 的插件 marketplace 来源限制（含 owner 通配）：

- ``plugins.blockedMarketplaces``: **总是拒绝**，优先级最高；
- ``plugins.strictKnownMarketplaces``: 非空时只允许命中的来源（白名单）；
- 模式支持 ``owner`` / ``owner/*`` / ``owner/repo`` / ``github:owner/repo`` / ``*``；
  ``owner`` 与 ``owner/*`` 同义（该 owner 下全部仓库），匹配对大小写不敏感，
  ``github:`` 前缀与尾部 ``/`` 会被规范化掉。

策略只作用于**来源身份**（marketplace owner / 插件 github repo），不检查
已下载内容；内容完整性由 sha256 pin 负责。配置读取失败一律 fail-closed
（拒绝安装），与「安全配置坏了不能静默放宽」的既有约束一致。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Sequence

_GITHUB_PREFIXES = ("github:", "https://github.com/", "http://github.com/")


def normalize_identity(value: str) -> str:
    """把 owner / owner/repo / github:owner/repo 统一成小写 ``owner/repo`` 形式。"""
    text = (value or "").strip()
    for prefix in _GITHUB_PREFIXES:
        if text.lower().startswith(prefix):
            text = text[len(prefix):]
            break
    text = text.strip().strip("/")
    # 去掉 URL 尾巴 (owner/repo.git / owner/repo/树路径)
    if text.lower().endswith(".git"):
        text = text[:-4]
    return text.lower()


def _match_one(pattern: str, value: str) -> bool:
    """单条模式是否命中来源身份。"""
    pat = normalize_identity(pattern)
    val = normalize_identity(value)
    if not pat or not val:
        return False
    if pat == "*":
        return True
    if pat.endswith("/*"):
        owner = pat[:-2].rstrip("/")
        return bool(owner) and val.split("/", 1)[0] == owner
    if "/" not in pat:
        # 纯 owner 模式 = 该 owner 下的全部仓库 (与 owner/* 同义)
        return val.split("/", 1)[0] == pat
    return pat == val


def matches_any(patterns: Iterable[str], value: str) -> bool:
    return any(_match_one(p, value) for p in patterns if isinstance(p, str))


@dataclass(frozen=True)
class MarketplacePolicy:
    """来源策略快照（不可变，便于测试与并发读取）。"""

    strict_known: tuple[str, ...] = ()
    blocked: tuple[str, ...] = ()

    @classmethod
    def from_config(cls, config: Any) -> "MarketplacePolicy":
        """从 ``plugins.*`` 读取；缺失/类型非法时按「无限制」处理。

        注意: 配置对象本身不可用 (异常) 时**不是**无限制 —— 调用方应先拿到
        配置；这里只处理键缺失。真正的读取异常由调用方 fail-closed。
        """
        def _list(key: str) -> tuple[str, ...]:
            if config is None:
                return ()
            try:
                raw = config.get(key, []) or []
            except Exception:  # noqa: BLE001 - 由调用方统一 fail-closed
                raise
            if not isinstance(raw, (list, tuple)):
                return ()
            return tuple(str(x) for x in raw if isinstance(x, str) and x.strip())

        return cls(
            strict_known=_list("plugins.strictKnownMarketplaces"),
            blocked=_list("plugins.blockedMarketplaces"),
        )

    def check(self, identities: Sequence[str]) -> tuple[bool, str]:
        """返回 (是否允许, 拒绝原因)。blocked 优先于 strict_known。"""
        candidates = [c for c in identities if c]
        for cand in candidates:
            if matches_any(self.blocked, cand):
                return False, f"来源 {cand} 命中 blockedMarketplaces"
        if self.strict_known:
            for cand in candidates:
                if matches_any(self.strict_known, cand):
                    return True, ""
            return False, (
                "来源不在 strictKnownMarketplaces 白名单内: "
                + ", ".join(candidates))
        return True, ""

    def check_marketplace(self, owner: str = "", source: str = "") -> tuple[bool, str]:
        """marketplace 本体来源检查 (owner 与显式 source 都参与匹配)。"""
        return self.check([owner, source])

    def check_plugin_repo(self, repo: str) -> tuple[bool, str]:
        """插件条目 github repo 检查 (``owner/repo``)。"""
        return self.check([repo])
