"""出网域名白名单端到端对抗矩阵回归 (真实回环 TCP, 不 mock 代理)。

长期被记为"如实边界"的一项: 域名级判定归用户态 egress, 内核 classic
BPF 做不了。本轮不再只写边界, 而是真实起 :class:`EgressProxy`, 用真实
socket 发 CONNECT / 明文 HTTP 绝对 URI, 只认响应首行与脱敏审计:

  * 声明内 / 大小写归一化 / `*.` 子域 → 非 403;
  * 声明外 / 后缀伪装 / 前缀相似 / 精确声明下的子域 → 403;
  * strict 但空声明 → 一切出网 403;
  * env 六个代理变量绑定同一 URL、NO_PROXY 清空;
  * 审计只含 kind/host/port/allowed/reason/injected_count, 不含 header 值;
  * 审计拒绝数与实际 403 数按 kind 分组一致。

**如实边界**: 这是用户态代理, 不是内核 LSM。沙箱内独立 netns 时它不可达,
内核层另以 socket(domain) 条件 seccomp + FD_PASS_DENY 阻断非 AF_UNIX
直连与 SCM_RIGHTS fd 传递; HTTPS CONNECT 隧道内无法注入真实凭据。
两层各自留证, 不互相冒充 (报告 ``limitations`` 字段逐条写明)。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tuan_cli.core import egress_matrix as em

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_case_titles_and_limitations_are_explicit():
    assert len(em.CASE_TITLES) == 12
    assert "用户态 loopback 代理" in em.LIMITATIONS[0]
    assert any("HTTPS CONNECT" in x for x in em.LIMITATIONS)


@pytest.mark.parametrize("domains", [
    None,
    ["example.com"],
    ["*.example.com"],
    ["api.github.com", "*.example.com"],
])
def test_matrix_passes_for_all_claim_shapes(domains):
    """自定义声明不能让'声明内'探针自己变成声明外而假 FAIL (实测复现过)。"""
    r = em.run_egress_matrix(domains=domains)
    assert r["passed"], (domains, r["failed"], r["missing_cases"], r["error"])
    assert r["enforced_total"] == r["enforced_blocked"] == 12
    assert r["failed"] == [] and r["missing_cases"] == []
    assert r["informational"] == []
    assert r["mode"] == "domain-allowlist"
    assert r["proxy_url"].startswith("http://127.0.0.1:")
    assert r["claim"]["strict"] is True
    assert len(r["cases"]) == 12
    # 7 次代理请求必有 7 条审计; 允许项建立隧道失败时可能多一条
    assert len(r["audit"]) >= 7
    assert len(r["limitations"]) == 4


def test_kernel_response_anchors_and_env_audit():
    by_id = {c["id"]: c for c in em.run_egress_matrix()["cases"]}
    for cid in ("connect_undeclared", "connect_suffix_spoof",
                "connect_prefix_spoof", "plain_http_undeclared",
                "strict_empty_claim"):
        e = by_id[cid]["evidence"]
        if cid == "strict_empty_claim":
            assert all(x.startswith("HTTP/1.1 403") for x in e["responses"])
        else:
            assert e["response"].startswith("HTTP/1.1 403"), (cid, e)
    assert by_id["connect_declared_exact"]["evidence"]["response"].startswith(
        "HTTP/1.1 200")
    assert by_id["env_no_proxy_cleared"]["evidence"] == {
        "NO_PROXY": "", "no_proxy": ""}
    assert len(by_id["env_all_proxies_bound"]["evidence"]["bound"]) == 6
    a = by_id["audit_redacted"]["evidence"]
    assert set(a["keys"]) == {"kind", "host", "port", "allowed", "reason",
                              "injected_count"}
    d = by_id["audit_decisions_consistent"]["evidence"]
    assert d["connect_denied"] >= d["connect_403"] >= 3
    assert d["plain_denied"] >= d["plain_403"] >= 1


def test_exact_claim_denies_subdomain():
    """精确声明 (无 *.) 时子域必须 403, 且该项按 connect 403 计数。"""
    r = em.run_egress_matrix(domains=["example.com"])
    c = next(x for x in r["cases"] if x["id"] == "connect_wildcard_subdomain")
    assert c["verdict"] == "PASS"
    assert c["evidence"]["expected"] == "403"
    assert c["evidence"]["wildcard_declared"] is False
    assert c["evidence"]["response"].startswith("HTTP/1.1 403")
    d = next(x for x in r["cases"]
             if x["id"] == "audit_decisions_consistent")["evidence"]
    assert d["connect_403"] == 4


def test_cli_json_contract():
    proc = subprocess.run(
        [sys.executable, "-m", "tuan_cli", "sandbox", "egress-test", "--json"],
        capture_output=True, text=True, cwd=str(REPO_ROOT), timeout=120,
        # 子进程姿态独立: 本用例验证 claim 强绑定在出网代理上的强制点,
        # 显式声明 Internet 已开启; 总闸 OFF 的行为由 test_internet_gate 覆盖。
        env={**os.environ, "TUAN_INTERNET": "1"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    d = json.loads(proc.stdout)
    assert d["passed"] and d["enforced_blocked"] == d["enforced_total"] == 12
    assert "limitations" in d and d["failed"] == []
