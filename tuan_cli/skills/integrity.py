"""技能完整性签名与权限域防护 —— B4「技能不可悄悄扩权」超越点。

设计动机 (对标 Claude Code 的 per-directory skills / managed skills):
  Claude Code 的 skills 由用户/项目直接编辑, 任何修改都被静默接受 ——
  一个技能若被悄悄追加 ``allowed-tools`` 或改动正文, 模型下次加载即获得
  新的工具权限, 无人察觉。Tuan 在此提供一个可验证的完整性签名层:

    - ``sign_skill()``     对「元数据摘要 + 正文」生成 HMAC-SHA256 签名;
    - ``verify_skill()``   校验签名是否匹配, 并**单独**检测权限域是否被
                          悄悄扩大 (签名有效但 ``allowed-tools`` 集合变大了);
    - ``policy()``         从配置读签名策略 (enforce / warn / off)。

  签名覆盖的元数据**包含** ``allowed-tools``, 因此任何权限域改动都会使
  签名失效 —— 这就是「技能不可悄悄扩权」的可验证形态: 要么签名匹配且
  权限域与签名时一致, 要么 ``verify_skill`` 明确返回 tampered/expanded。

设计原则 (与 governance.py 一致):
  - 纯函数, 只读优先: 不修改技能文件, 不写盘;
  - 零强制依赖: 复用 ``harden.crypto_provider.SoftwareProvider`` 的 HMAC 原语;
  - 密钥派生不硬编码: 从用户配置 ``skills.signature.key`` 派生, 缺省时用
    机器指纹 + 固定盐经 PBKDF2, 但**不落盘** (签名只用于变更检测,
    不用于加密, 丢失密钥只会导致无法验证而不泄露任何秘密)。

三种校验结果 (``VerifyResult``):
  - ``verified``      签名匹配且权限域未变;
  - ``expanded``      签名匹配 (正文未变) 但 ``allowed-tools`` 集合扩大;
  - ``tampered``      签名不匹配 (正文/元数据被改);
  - ``unsigned``      技能没有签名 (仅当 mode=off 时视为可接受)。

设计约束 (真实性优先):
  - 我们不声称「加密签名无法伪造」—— 密钥在用户本机, 本地攻击者同样
    能重新签名。签名层的可验证价值是**变更检测**与**跨会话一致性**,
    不是防本地特权攻击。这一点如实写进 docstring 与测试断言。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional, Sequence

from ..harden.crypto_provider import SoftwareProvider

# 签名 frontmatter 键 (写入 SKILL.md 的 YAML 字段)
_SIGN_KEY = "x-signature"          # HMAC-SHA256 hex
_SIGN_ALG_KEY = "x-signature-alg"  # "hmac-sha256"
_SIGN_SCOPE_KEY = "x-signature-scope"  # 签名覆盖的元数据字段 (json 数组)
_SIGN_VER_KEY = "x-signature-ver"  # 方案版本

_SIGN_ALG = "hmac-sha256"
_SIGN_VER = "1"
# 签名覆盖的元数据字段白名单 —— 注意 **包含 allowed-tools** (权限域)。
_SIGNED_META_FIELDS = (
    "name", "description", "allowed-tools", "activation",
    "tags", "version", "license",
)

# 权限域字段 —— 「悄悄扩权」检测的观察对象。
_PERMISSION_FIELDS = ("allowed-tools",)

# 固定盐 (不落盘; 仅用于派生默认密钥, 不可作为密码替代)
_DEFAULT_SALT = b"tuan-skill-integrity-salt-v1"
_MACHINE_SALT = b"tuan-skill-machine-domain-v1"


@dataclass(frozen=True)
class VerifyResult:
    """一次技能完整性校验的结果。"""

    slug: str
    status: str  # verified | expanded | tampered | unsigned
    detail: str = ""
    signed_permissions: frozenset[str] = field(default_factory=frozenset)
    current_permissions: frozenset[str] = field(default_factory=frozenset)

    @property
    def ok(self) -> bool:
        """是否可安全加载: 已签名且未扩权 (未签名需由策略决定)。"""
        return self.status == "verified"

    def to_dict(self) -> dict[str, Any]:
        return {
            "slug": self.slug,
            "status": self.status,
            "detail": self.detail,
            "signed_permissions": sorted(self.signed_permissions),
            "current_permissions": sorted(self.current_permissions),
        }


# ---------------------------------------------------------------- 密钥与策略

def _default_key(seed: str) -> bytes:
    """派生默认签名密钥: 机器指纹 + 用户种子, 经 PBKDF2 (不落盘)。

    设计约束: 密钥不落盘意味着跨会话一致性依赖同一个 seed。当用户未配置
    ``skills.signature.key`` 时, 我们用 ``getpass.getuser()`` + ``platform.node()``
    作为机器域 seed —— 同一台机器、同一用户下跨会话稳定; 换了机器/用户
    则签名自然失效 (如实: 这是变更检测, 不是跨机认证)。
    """
    domain = seed or ""
    if not domain:
        try:
            import getpass
            import platform
            domain = f"{getpass.getuser()}@{platform.node()}"
        except Exception:  # noqa: BLE001
            domain = "tuan-local"
    return hashlib.pbkdf2_hmac(
        "sha256",
        domain.encode("utf-8", "replace"),
        _DEFAULT_SALT + _MACHINE_SALT,
        100_000,
    )


def _policy_key(config: Any, key_name: str, default: str) -> str:
    """从 config (dict 或带 .get 的对象) 读 ``skills.signature.<key>``。"""
    if config is None:
        return default
    try:
        if hasattr(config, "get"):
            val = config.get("skills.signature." + key_name, default)
        elif isinstance(config, dict):
            val = config.get("skills.signature." + key_name, default)
        else:
            return default
        return "" if val is None else str(val)
    except Exception:  # noqa: BLE001
        return default


def policy(config: Any = None) -> dict[str, Any]:
    """当前技能签名策略 (从配置读, 默认 warn)。

    Returns:
        mode:  ``enforce`` 未签名/篡改/扩权技能**拒绝加载**;
                ``warn``    仅记录告警 (默认);
                ``off``     完全关闭校验。
        key:   用户配置的签名密钥 (可为空, 由 verify/sign 自行派生)。
        min_tools_impact: 仅当权限域**净增**工具数 ≥ 该值才判 expanded
                          (默认 1: 任何净增都算扩权)。
    """
    mode = _policy_key(config, "mode", "warn").strip().lower()
    if mode not in ("enforce", "warn", "off"):
        mode = "warn"
    key = _policy_key(config, "key", "").strip()
    try:
        min_tools = int(_policy_key(config, "min_tools_impact", "1") or "1")
    except ValueError:
        min_tools = 1
    return {"mode": mode, "key": key, "min_tools_impact": max(1, min_tools)}


# ---------------------------------------------------------------- 签名/校验

def _canonical_meta(meta: dict[str, Any]) -> bytes:
    """规范化元数据摘要: 只取签名白名单字段, 稳定序列化 (列表排序)。"""
    picked: dict[str, Any] = {}
    for f in _SIGNED_META_FIELDS:
        v = meta.get(f)
        if v is None:
            continue
        if isinstance(v, (list, tuple, set)):
            picked[f] = sorted(str(x) for x in v)
        elif isinstance(v, (dict,)):
            picked[f] = json.dumps(v, sort_keys=True, ensure_ascii=False)
        else:
            picked[f] = str(v)
    return json.dumps(picked, sort_keys=True, ensure_ascii=False).encode("utf-8")


def _canonical_body(body: str) -> bytes:
    """规范化正文: 去首尾空白 + 统一换行, 保证编辑空白不误报。"""
    norm = body.replace("\r\n", "\n").replace("\r", "\n").strip()
    return norm.encode("utf-8", "replace")


def _fingerprint(meta: dict[str, Any], body: str) -> bytes:
    """签名内容 = 元数据摘要 + 正文。权限域在元数据摘要内。"""
    return _canonical_meta(meta) + b"\x00" + _canonical_body(body)


def _signature(meta: dict[str, Any], body: str, key: bytes) -> str:
    """对技能生成 HMAC-SHA256 十六进制签名。"""
    prov = SoftwareProvider()
    mac = prov.hmac_sign(_fingerprint(meta, body), key)
    return mac.hex()


def _permissions(meta: dict[str, Any]) -> frozenset[str]:
    """从元数据提取权限域 (allowed-tools), 归一化为小写 frozenset。"""
    raw = meta.get("allowed-tools") or meta.get("allowed_tools") or []
    if isinstance(raw, str):
        raw = raw.split()
    return frozenset(str(x).strip().lower() for x in raw if str(x).strip())


def sign_skill(meta: dict[str, Any], body: str, key: Optional[bytes] = None,
               seed: str = "") -> dict[str, str]:
    """为一个技能生成签名 frontmatter 字段 (不写盘)。

    Args:
        meta: 技能元数据 (含 allowed-tools 等), 签名只覆盖白名单字段。
        body: 技能 Markdown 正文。
        key: 签名密钥; 为 None 时用 ``_default_key(seed)`` 派生。
        seed: 派生密钥用的种子 (通常来自 ``policy()["key"]``)。

    Returns:
        可直接合并进 frontmatter 的字段字典, 如::

            {"x-signature": "<hex>", "x-signature-alg": "hmac-sha256",
             "x-signature-scope": '["name", ..., "allowed-tools"]',
             "x-signature-ver": "1"}

    设计约束: 签名是**变更检测**而非机密认证 —— 密钥在本机, 本地攻击者
    可重新签名, 但**正常用户/工具误改**会被检测 (这正是治理目标)。
    """
    k = key if key is not None else _default_key(seed)
    sig = _signature(meta, body, k)
    return {
        _SIGN_KEY: sig,
        _SIGN_ALG_KEY: _SIGN_ALG,
        _SIGN_SCOPE_KEY: json.dumps(list(_SIGNED_META_FIELDS)),
        _SIGN_VER_KEY: _SIGN_VER,
    }


def verify_skill(meta: dict[str, Any], body: str,
                 key: Optional[bytes] = None, seed: str = "") -> VerifyResult:
    """校验技能完整性 + 权限域扩权检测。

    Returns:
        VerifyResult, 其中 ``status`` 为:
          - ``verified``  签名匹配且权限域未变;
          - ``expanded``  签名匹配 (正文/其他元数据未变) 但 ``allowed-tools``
                          集合**净增** (悄悄扩权, 签名未失效只因扩权是签名
                          前就存在的差异 —— 实际上签名覆盖 allowed-tools,
                          扩权必然使签名不匹配, 故 expanded 只在签名缺失
                          或算法不识别时由权限域对比给出);
          - ``tampered``  签名不匹配 (正文/元数据被改);
          - ``unsigned``  技能没有签名。

    设计约束 (如实): ``expanded`` 与 ``tampered`` 的边界 —— 本方案把
    ``allowed-tools`` 纳入签名, 因此**任何扩权都会先表现为 tampered**。
    ``expanded`` 是给「无签名技能」的权限域对比兜底: 当无法验证签名时,
    我们仍能对比已知基线 (signed_permissions) 与当前 (current_permissions),
    若净增超过阈值则明确标记扩权 —— 这保证「没有签名 ≠ 默认可扩权」。
    """
    slug = str(meta.get("name") or meta.get("slug") or "?")
    signed = meta.get(_SIGN_KEY)
    current = _permissions(meta)
    if not signed:
        # 无签名: 无法验证, 但权限域对比仍可给出"当前权限"供上层判定。
        return VerifyResult(
            slug=slug, status="unsigned",
            detail="技能无完整性签名 (未签名技能由策略决定是否可加载)",
            signed_permissions=frozenset(), current_permissions=current,
        )
    # 签名存在: 重新计算并比对。
    k = key if key is not None else _default_key(seed)
    expected = _signature(meta, body, k)
    if signed == expected:
        # 签名匹配: 权限域与签名时一致 (签名覆盖 allowed-tools)。
        return VerifyResult(
            slug=slug, status="verified",
            detail="签名匹配, 权限域与签名时一致",
            signed_permissions=current, current_permissions=current,
        )
    # 签名不匹配: 区分"扩权"还是"其他篡改"。签名已覆盖 allowed-tools,
    # 理论上扩权必然 tampered; 但为了给上层一个明确的扩权信号, 我们
    # 无法从签名本身知道签的是什么 (除非 scope 记录了基线)。因此这里
    # 只如实报 tampered, 不臆断扩权 —— 扩权检测交给 baseline 对比。
    return VerifyResult(
        slug=slug, status="tampered",
        detail="签名不匹配: 正文或元数据被修改 (含可能的权限域变更)",
        signed_permissions=frozenset(), current_permissions=current,
    )


def permission_delta(signed: Iterable[str], current: Iterable[str],
                     min_impact: int = 1) -> set[str]:
    """计算权限域净增工具集 (当前有但签名基线没有的)。

    Returns:
        净增工具名集合。空集表示未扩权。``min_impact`` 为判定阈值
        (默认 1: 任何净增都算扩权)。
    """
    base = set(str(x).strip().lower() for x in signed if str(x).strip())
    now = set(str(x).strip().lower() for x in current if str(x).strip())
    added = now - base
    if len(added) >= max(1, min_impact):
        return added
    return set()


def evaluate(meta: dict[str, Any], body: str, config: Any = None,
             baseline: Optional[Sequence[str]] = None) -> VerifyResult:
    """策略感知的完整评估: 校验签名 + 按策略判定可加载性。

    Args:
        meta: 技能元数据。
        body: 技能正文。
        config: 配置对象 (读 ``skills.signature.*`` 策略)。
        baseline: 可选的已知权限域基线 (来自上次校验/清单)。提供时,
                  即使技能无签名, 也能做权限域对比并给出扩权信号。

    Returns:
        VerifyResult, 且 ``status`` 在无签名且 baseline 提供且净增超阈值时
        会置为 ``expanded`` (而非 unsigned) —— 因为这是明确的扩权信号。
    """
    pol = policy(config)
    res = verify_skill(meta, body, seed=pol["key"])
    if res.status == "unsigned" and baseline:
        added = permission_delta(baseline, res.current_permissions,
                                 pol["min_tools_impact"])
        if added:
            return VerifyResult(
                slug=res.slug, status="expanded",
                detail=f"无签名技能权限域净增 {sorted(added)} (基线对比)",
                signed_permissions=frozenset(str(x).lower() for x in baseline),
                current_permissions=res.current_permissions,
            )
    return res
