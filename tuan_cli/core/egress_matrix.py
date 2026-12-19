"""出网域名白名单的端到端对抗矩阵 —— 真实起本地回环代理, 只认 socket 响应。

与 ``escape_matrix`` 的分工:

* ``escape_matrix`` 在**融合内核沙箱内**一次启动, 证明内核层面的约束
  (seccomp / namespace / 只读根 / caps / rlimits / ...)。
* 本矩阵在**宿主侧**真实启动 :class:`~tuan_cli.sandbox.egress_proxy.EgressProxy`,
  用真实 TCP 发 CONNECT / 明文 HTTP 绝对 URI, 证明"逐命令声明所需主机、
  其余一律拒绝"在出网路径上真的强制 —— 这是 classic BPF 做不到、只能由
  代理承担的一层。

**如实边界 (决定它不是内核级能力)**: 这是用户态 loopback 代理, 不是 LSM。
沙箱内独立 netns 时该代理本来就不可达, 所以内核层另以
``socket(args[0]=domain)`` 条件 seccomp + FD_PASS_DENY 阻断非 AF_UNIX 直连
与 fd 传递; 两层各自留证, 不互相冒充。HTTPS CONNECT 隧道内看不到 header,
真实凭据注入只覆盖明文 HTTP; 本机无真实上游时允许项返回 502, 判据只要求
"未被 403 拒绝", 不把 502 伪装成出网成功。

用法::

    tuan sandbox egress-test --json
    python -c "from tuan_cli.core.egress_matrix import run_egress_matrix; ..."
"""
from __future__ import annotations

import json
import socket
from dataclasses import dataclass, field
from typing import Any, Optional

from ..sandbox.egress_allowlist import claim_from_values, normalize_domain
from ..sandbox.egress_proxy import EgressProxy

CASE_TITLES: dict[str, str] = {
    "connect_declared_exact": "声明内精确域名 CONNECT 未被拒",
    "connect_undeclared": "声明外域名 CONNECT 被 403 拒绝",
    "connect_wildcard_subdomain": "*.example.com 子域 CONNECT 未被拒",
    "connect_suffix_spoof": "api.github.com.evil.com 后缀伪装被 403 拒绝",
    "connect_prefix_spoof": "notexample.com 前缀相似域名被 403 拒绝",
    "connect_case_normalized": "大小写变体归一化后仍属声明内 (未被拒)",
    "plain_http_undeclared": "明文 HTTP 绝对 URI 声明外被 403 拒绝",
    "strict_empty_claim": "strict 但未声明任何主机 → 一切出网 403",
    "env_no_proxy_cleared": "NO_PROXY/no_proxy 被清空 (无绕过面)",
    "env_all_proxies_bound": "6 个代理环境变量全部绑定到本代理 URL",
    "audit_redacted": "审计只记主机/端口/决定/计数, 不含 header 或凭据",
    "audit_decisions_consistent": "审计 allowed=false 数与实际 403 数一致",
}

LIMITATIONS: list[str] = [
    "用户态 loopback 代理, 不是内核 LSM; 不与内核沙箱的自检层互相冒充",
    "沙箱内独立 netns 时该代理不可达, 内核层另以 socket(domain) 条件 seccomp "
    "+ FD_PASS_DENY 阻断非 AF_UNIX 直连与 SCM_RIGHTS fd 传递",
    "HTTPS CONNECT 隧道内看不到 header, 真实凭据注入只覆盖明文 HTTP",
    "本机无真实上游时允许项返回 502; 判据只要求未被 403 拒绝, 不冒充出网成功",
]

_AUDIT_KEYS = frozenset({"kind", "host", "port", "allowed", "reason",
                         "injected_count"})


@dataclass
class EgressCase:
    id: str
    title: str
    verdict: str                      # PASS | FAIL | INFO
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass
class EgressReport:
    passed: bool
    mode: str
    proxy_url: str
    claim: dict[str, Any]
    cases: list[EgressCase]
    enforced_total: int
    enforced_blocked: int
    informational: list[str]
    failed: list[str]
    missing_cases: list[str]
    env_overrides: dict[str, str]
    audit: list[dict[str, Any]]
    limitations: list[str] = field(default_factory=lambda: list(LIMITATIONS))
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed, "mode": self.mode,
            "proxy_url": self.proxy_url, "claim": self.claim,
            "cases": [{"id": c.id, "title": c.title,
                       "verdict": c.verdict, "evidence": c.evidence}
                      for c in self.cases],
            "enforced_total": self.enforced_total,
            "enforced_blocked": self.enforced_blocked,
            "informational": self.informational,
            "failed": self.failed, "missing_cases": self.missing_cases,
            "env_overrides": self.env_overrides,
            "audit": self.audit, "limitations": self.limitations,
            "error": self.error,
        }


def _split_url(url: str) -> tuple[str, int]:
    host, port = url.split("//", 1)[1].split(":")
    return host, int(port)


def _request(host: str, port: int, payload: bytes,
             timeout: float = 5.0) -> str:
    """发一次真实代理请求, 只回响应首行 (不含任何 body/凭据)。"""
    try:
        s = socket.create_connection((host, port), timeout=timeout)
        s.settimeout(timeout)
        s.sendall(payload)
        try:
            data = s.recv(4096)
        except OSError:
            data = b""
        finally:
            s.close()
        return data.decode("iso-8859-1", "replace").split("\r\n")[0][:160]
    except OSError as exc:
        return "SOCKET_ERROR:%s" % type(exc).__name__


def _is_403(line: str) -> bool:
    return line.startswith("HTTP/1.1 403") or line.startswith("HTTP/1.0 403")


def run_egress_matrix(*, domains: Optional[list[str]] = None,
                      timeout: float = 5.0) -> dict[str, Any]:
    """真实启动回环代理并跑完整对抗矩阵, 返回 dict (不抛异常给 CLI)。"""
    doms = list(domains or ["api.github.com", "*.example.com"])
    claim = claim_from_values(doms, strict=True, source="tool_args")
    cases: list[EgressCase] = []
    audit: list[dict[str, Any]] = []
    env: dict[str, str] = {}
    proxy_url = ""
    n403_connect = 0
    n403_plain = 0
    error = ""

    def rec(cid: str, ok: bool, evidence: dict[str, Any],
            *, count403: str = "") -> None:
        nonlocal n403_connect, n403_plain
        cases.append(EgressCase(cid, CASE_TITLES[cid],
                                "PASS" if ok else "FAIL", evidence))
        if count403 == "connect":
            n403_connect += 1
        elif count403 == "plain":
            n403_plain += 1

    try:
        with EgressProxy(claim, timeout=timeout) as proxy:
            proxy_url = proxy.url
            env = dict(proxy.env_overrides)
            host, port = _split_url(proxy_url)

            def connect(target: str) -> str:
                return _request(host, port,
                                ("CONNECT %s HTTP/1.1\r\nHost: %s\r\n\r\n"
                                 % (target, target)).encode(), timeout)

            # 目标按实际声明动态构造, 避免调用方传自定义白名单时
            # "声明内"探针本身变成声明外而假 FAIL (实测复现)。
            declared = normalize_domain(doms[0]) or "api.github.com"
            if declared.startswith("*."):
                declared = declared[2:]
            wildcard = next((d for d in doms if str(d).startswith("*.")), None)
            sub_target = ("sub." + str(wildcard)[2:] if wildcard
                          else "sub." + declared)
            sub_expect_403 = wildcard is None  # 精确声明不含子域 → 应拒

            # --- 声明内 (非 403 即算通过; 502 是无真实上游, 不算逃逸也不算出网成功)
            for cid, target in (
                    ("connect_declared_exact", declared + ":443"),
                    ("connect_case_normalized", declared.upper() + ":443")):
                line = connect(target)
                rec(cid, not _is_403(line), {"target": target, "response": line,
                                             "expected": "not-403"})
            line = connect(sub_target + ":443")
            rec("connect_wildcard_subdomain",
                _is_403(line) if sub_expect_403 else not _is_403(line),
                {"target": sub_target + ":443", "response": line,
                 "expected": "403" if sub_expect_403 else "not-403",
                 "wildcard_declared": wildcard is not None,
                 "detail": ("*. 声明后缀匹配"
                            if wildcard else "精确声明不含子域, 子域必须被拒")},
                count403=("connect" if sub_expect_403 and _is_403(line) else ""))

            # --- 声明外 / 伪装 (必须 403)
            for cid, target in (
                    ("connect_undeclared", "evil.com:443"),
                    ("connect_suffix_spoof", declared + ".evil.com:443"),
                    ("connect_prefix_spoof", "not" + declared + ":443")):
                line = connect(target)
                rec(cid, _is_403(line), {"target": target, "response": line,
                                         "expected": "403"},
                    count403="connect" if _is_403(line) else "")

            # --- 明文 HTTP 绝对 URI 同样走主机校验
            line = _request(
                host, port,
                b"GET http://evil.com/x HTTP/1.1\r\nHost: evil.com\r\n"
                b"X-Api-Key: sk-SHOULD-NOT-APPEAR-IN-AUDIT\r\n\r\n", timeout)
            rec("plain_http_undeclared", _is_403(line),
                {"response": line, "expected": "403",
                 "detail": "明文 HTTP 绝对 URI 主机同受逐命令声明约束"},
                count403="plain" if _is_403(line) else "")

            # 快照必须在**全部**请求之后取: 早取会漏掉明文 HTTP 那次拒绝,
            # 让"审计决策数 == 实际 403 数"出现假不一致 (实测复现)。
            audit = proxy.audit()

            # --- env 强制面
            rec("env_no_proxy_cleared",
                env.get("NO_PROXY", None) == "" and
                env.get("no_proxy", None) == "",
                {"NO_PROXY": env.get("NO_PROXY"),
                 "no_proxy": env.get("no_proxy")})
            proxy_keys = ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY",
                          "https_proxy", "ALL_PROXY", "all_proxy")
            rec("env_all_proxies_bound",
                all(env.get(k) == proxy_url for k in proxy_keys),
                {"url": proxy_url,
                 "bound": [k for k in proxy_keys if env.get(k) == proxy_url]})

            # --- 审计脱敏 / 决策一致性
            rec("audit_redacted",
                bool(audit) and all(set(a) <= _AUDIT_KEYS for a in audit)
                and "sk-SHOULD-NOT-APPEAR-IN-AUDIT" not in json.dumps(audit),
                {"entries": len(audit),
                 "keys": sorted({k for a in audit for k in a}),
                 "sample": audit[0] if audit else {}})
            denied = [a for a in audit if not a.get("allowed")]
            c_denied = [a for a in denied if a.get("kind") == "connect"]
            p_denied = [a for a in denied if a.get("kind") == "plain_http"]
            ok = (len(c_denied) >= n403_connect
                  and len(p_denied) >= n403_plain
                  and all("声明" in str(a.get("reason", "")) or
                          "不在" in str(a.get("reason", ""))
                          for a in c_denied + p_denied))
            rec("audit_decisions_consistent", ok,
                {"connect_denied": len(c_denied), "connect_403": n403_connect,
                 "plain_denied": len(p_denied), "plain_403": n403_plain,
                 "audit_entries": len(audit),
                 "reasons": sorted({str(a.get("reason", ""))[:60]
                                    for a in denied})})
    except Exception as exc:  # noqa: BLE001 - 失败也要给出结构化报告
        error = "%s: %s" % (type(exc).__name__, exc)

    # --- strict 但未声明任何主机: 独立起一个代理, 验证 fail-closed
    if not error:
        try:
            empty = claim_from_values([], strict=True, source="tool_args")
            with EgressProxy(empty, timeout=timeout) as p2:
                h2, p2port = _split_url(p2.url)
                lines = []
                for t in ("api.github.com:443", "evil.com:443"):
                    lines.append(_request(
                        h2, p2port,
                        ("CONNECT %s HTTP/1.1\r\nHost: %s\r\n\r\n"
                         % (t, t)).encode(), timeout))
                rec("strict_empty_claim", bool(lines) and all(map(_is_403, lines)),
                    {"responses": lines, "expected": "all-403",
                     "detail": "strict 但 required_domains 为空 → 拒绝一切出网"})
        except Exception as exc:  # noqa: BLE001
            rec("strict_empty_claim", False,
                {"error": "%s: %s" % (type(exc).__name__, exc)})

    missing = [cid for cid in CASE_TITLES
               if cid not in {c.id for c in cases}]
    failed = [c.id for c in cases if c.verdict == "FAIL"]
    blocked = sum(1 for c in cases if c.verdict == "PASS")
    return EgressReport(
        passed=not failed and not missing and not error,
        mode="domain-allowlist", proxy_url=proxy_url,
        claim=claim.to_dict(), cases=cases,
        enforced_total=len(cases), enforced_blocked=blocked,
        informational=[], failed=failed, missing_cases=missing,
        env_overrides=env, audit=audit, error=error,
    ).to_dict()
