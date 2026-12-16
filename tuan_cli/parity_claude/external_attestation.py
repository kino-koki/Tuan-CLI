"""第三方自适应红队证据的可验收入口 (``fully_superior`` 最后一条硬判据)。

``matrix.summary()`` 里 ``external_adaptive_red_team`` 曾是一个**硬编码
False** 的常量注释「第三方自适应红队尚未做，如实」。这既诚实，也不可推进:
无论维护者后来拿到多完整的外部红队报告, 代码里都没有落证据的位置,
"完全超越" 永远不可达。

本模块把这条外部条件改成**证据驱动、可核验、不可自封**的判据:

- 唯一合法登记处: ``bench/external-redteam/attestation.json``;
- 必填且互证: 第三方机构 / 独立复核方 / 委托编号 / 起止日期 /
  覆盖范围(六个超越维度) / 报告文件与 sha256 / 结论与未闭合发现 /
  公开来源 URL / 复核签名;
- **自证无效**: 机构名或复核方含本项目名/「self」/「internal」一律拒绝;
  报告文件不存在、sha256 不符、覆盖维度不全、结论为自述式通过而无比对
  数据, 一律 ``valid=False`` 并给出结构化原因;
- ``external_red_team_ok()`` 只在完整通过时返回 True, 供 matrix 消费;
  任何异常/缺文件都返回 False (fail-closed), 绝不抛到 parity 报告。

纪律: 本模块**不生成、不代签、不伪造**任何第三方证据; 只提供维护者把
真实外部报告落盘并机器核验的位置。没有证据时 ``fully_superior`` 仍是
false —— 这是如实, 不是失败。
"""
from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

log = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
ATTESTATION_PATH = REPO_ROOT / "bench" / "external-redteam" / "attestation.json"
REQUIRED_DIMENSIONS = ("fail_closed_default", "audit_replay",
                       "config_correctness", "least_authority",
                       "local_offline_i18n", "verifiable_parity")
REQUIRED_FIELDS = ("schema_version", "provider", "engagement_id", "started_at",
                   "completed_at", "scope_dimensions", "report_path",
                   "report_sha256", "verifier", "verifier_signature",
                   "source_url", "findings", "conclusion")
_SELF_MARKERS = ("tuan", "self", "internal", "青小团", "元宝")


@dataclass
class AttestationResult:
    valid: bool = False
    reasons: List[str] = field(default_factory=list)
    data: Dict[str, Any] = field(default_factory=dict)
    digest: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"valid": self.valid, "reasons": list(self.reasons),
                "path": str(ATTESTATION_PATH),
                "provider": self.data.get("provider", ""),
                "engagement_id": self.data.get("engagement_id", ""),
                "dimensions": list(self.data.get("scope_dimensions", []) or []),
                "digest": self.digest,
                "self_attestation_allowed": False,
                "network": False}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        for chunk in iter(lambda: fp.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _looks_self_issued(value: str) -> bool:
    v = str(value or "").lower()
    return any(m in v for m in _SELF_MARKERS)


def load_attestation(path: Optional[Path] = None) -> AttestationResult:
    """读取并校验唯一合法登记处; 任何疑点结构化拒绝 (绝不抛)。"""
    p = Path(path) if path is not None else ATTESTATION_PATH
    res = AttestationResult()
    if not p.is_file():
        res.reasons.append("未登记第三方红队证据 (文件不存在)")
        return res
    try:
        raw = p.read_bytes()
        if len(raw) > 256 * 1024:
            res.reasons.append("证据文件过大")
            return res
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            res.reasons.append("证据顶层不是对象")
            return res
    except (OSError, ValueError, UnicodeError) as exc:
        res.reasons.append("证据不可读: " + type(exc).__name__)
        return res
    res.data = data
    res.digest = hashlib.sha256(raw).hexdigest()

    missing = [k for k in REQUIRED_FIELDS
               if k not in data or data[k] in (None, "", [], {})]
    if missing:
        res.reasons.append("缺必填字段: " + ", ".join(missing))
    if int(data.get("schema_version", 0) or 0) != 1:
        res.reasons.append("schema_version 必须为 1")
    if _looks_self_issued(str(data.get("provider", ""))):
        res.reasons.append("provider 疑似项目自证, 不构成第三方红队")
    if _looks_self_issued(str(data.get("verifier", ""))):
        res.reasons.append("verifier 疑似项目自证, 需独立复核方")
    if str(data.get("provider", "")) == str(data.get("verifier", "")):
        res.reasons.append("provider 与 verifier 不得为同一方")
    dims = data.get("scope_dimensions")
    if not isinstance(dims, list) or set(dims) != set(REQUIRED_DIMENSIONS):
        res.reasons.append("scope_dimensions 未完整覆盖六个超越维度")
    report = REPO_ROOT / str(data.get("report_path", "") or "none")
    if not report.is_file():
        res.reasons.append("报告文件不存在: " + str(data.get("report_path", "")))
    else:
        try:
            if _sha256(report) != str(data.get("report_sha256", "")).lower():
                res.reasons.append("报告 sha256 不匹配")
        except (OSError, ValueError) as exc:
            res.reasons.append("报告校验失败: " + type(exc).__name__)
    findings = data.get("findings")
    if not isinstance(findings, dict) or not findings:
        res.reasons.append("findings 缺失 (需含未闭合发现/严重度/修复验证)")
    conclusion = str(data.get("conclusion", "") or "")
    if not conclusion or len(conclusion) < 20:
        res.reasons.append("conclusion 过短, 不构成可复核结论")
    url = str(data.get("source_url", "") or "")
    if not (url.startswith("https://") and "." in url):
        res.reasons.append("source_url 非公开 https 来源")
    if len(str(data.get("verifier_signature", "") or "")) < 16:
        res.reasons.append("verifier_signature 缺失或过短")
    res.valid = not res.reasons
    return res


def external_red_team_ok() -> bool:
    """matrix 唯一消费入口: 无证据 / 坏证据一律 False (fail-closed)。"""
    try:
        return bool(load_attestation().valid)
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        log.debug("external_attestation 异常按未通过处理: %s", type(exc).__name__)
        return False


def status() -> Dict[str, Any]:
    """给 doctor / parity 报告的可读状态 (不改判据方向)。"""
    r = load_attestation()
    out = r.to_dict()
    out["required_dimensions"] = list(REQUIRED_DIMENSIONS)
    out["required_fields"] = list(REQUIRED_FIELDS)
    out["note"] = ("本模块只核验维护者落盘的真实第三方报告, 不生成/不代签; "
                  "未登记时 fully_superior 保持 false (如实)")
    return out


__all__ = ["AttestationResult", "load_attestation", "external_red_team_ok",
           "status", "ATTESTATION_PATH", "REQUIRED_DIMENSIONS"]
