#!/usr/bin/env python3
"""CI 最终态一键应用 / 校验 (配套 scripts/fixes/ 下的 final 版与补丁)。

背景: 早期凭据的 X-OAuth-Scopes 只有 repo, GitHub 服务端对任何含
`.github/workflows/*` 变更的 tree / commit / ref 一律 404 (GH013),
`workflow` scope 是硬检查, 仓库规则 bypass 也覆盖不到。CI 的 4 项残留红
(mypy x3 / Windows portable subset / numbers gate) 的最后一步是落地 final 版:

  方式 A (无需新凭据): 浏览器打开
    https://github.com/kino-koki/Tuan-CLI/edit/main/.github/workflows/ci.yml
    https://github.com/kino-koki/Tuan-CLI/edit/main/.github/workflows/security-ci.yml
  分别全选替换为 ci-final.yml / security-ci-final.yml 的内容后 commit。

  方式 B (换带 workflow scope 的凭据, 一条命令闭合):
    GH_TOKEN=<带 workflow scope 的 token> python scripts/ci_final_apply.py --apply-remote

  方式 C (有 workflow scope 的凭据 + 本地 git):
    python scripts/ci_final_apply.py --apply-local && git add .github/workflows/ && git commit && git push

终态说明: 带 ``workflow`` scope 的凭据已把两份 final 版落到云端 main;
``scripts/fixes/`` 下的补丁保留作历史归档。``--verify`` 双口径: 若 workflow 已是
final 终态则直接核对逐字相同; 否则核对补丁相对云端版可干净应用且应用后与
final 一致。云端被回退成旧版时同样按补丁口径校验。``cloud()`` 以 Contents API
为实时真值 (raw CDN 会缓存旧版, 曾造成已落地却报 PENDING 的误判)。
本脚本不绕过平台鉴权: `--verify` 只读不写, `--apply-local` 只改本地工作树,
`--apply-remote` 先校验 token 确实带 workflow scope, 缺则明确拒绝且不写任何文件。
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "scripts" / "fixes"
WF = ROOT / ".github" / "workflows"
REPO = "kino-koki/Tuan-CLI"
RAW = f"https://raw.githubusercontent.com/{REPO}/main/.github/workflows/"
API = f"https://api.github.com/repos/{REPO}"

PAIRS = [
    ("ci.yml", "ci-final.yml", "ci-gates-final.patch"),
    ("security-ci.yml", "security-ci-final.yml", "security-ci-gate.patch"),
]


def _token() -> str | None:
    return os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or None


def _req(url: str, method: str = "GET", payload=None, token: str | None = None):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "tuan-ci-final-apply"}
    if token:
        headers["Authorization"] = "token " + token
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=45) as r:
        return r.status, dict(r.headers), json.load(r)


def cloud(name: str) -> str | None:
    """读云端 workflow: 以 Contents API 为真值, raw 仅作兜底。

    raw.githubusercontent.com 的 CDN 会缓存旧版 workflow, 曾导致 final 版
    明明已落地却仍被 --verify 报成 PENDING; API 返回的是当前 main 的实时内容。
    """
    try:
        st, _, d = _req(API + "/contents/.github/workflows/" + name + "?ref=main",
                        token=_token())
        return base64.b64decode(d["content"]).decode("utf-8")
    except Exception as exc:
        print(f"  [WARN] API 读取 {name} 失败 ({exc}); 改用 raw")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(RAW + name, timeout=30) as r:
                return r.read().decode("utf-8")
        except Exception as exc:
            if attempt == 2:
                print(f"  [WARN] raw 三次均失败 ({exc})")
    return None


def verify() -> int:
    patch_ok = True
    applied_all = True
    for wf, final, patch in PAIRS:
        cur = cloud(wf)
        tgt = (FIX / final).read_text(encoding="utf-8")
        if cur is None:
            print(f"  [SKIP] {wf}: 云端不可读")
            applied_all = False
            continue
        applied = cur == tgt
        print(f"  [{'OK' if applied else 'PENDING'}] {wf}: "
              f"{'已应用 final 版' if applied else '仍为旧版, 需应用补丁'}")
        if not applied:
            applied_all = False
        if applied:
            print(f"  [OK] {wf}: final 版已落地 (终态, 补丁仅作历史归档)")
            continue
        # 补丁相对云端版必须可应用 (在临时树里做, 不动工作树)
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / ".github" / "workflows"
            p.mkdir(parents=True)
            (p / wf).write_text(cur, encoding="utf-8")
            r = subprocess.run(["git", "apply", "--check", str(FIX / patch)],
                               cwd=d, capture_output=True, text=True)
            print(f"  [{'OK' if r.returncode == 0 else 'FAIL'}] {patch} 相对云端可应用")
            if r.returncode != 0:
                patch_ok = False
    if applied_all and patch_ok:
        print("\n结论: CI 已闭合 (final 版已在云端, 补丁已归档)")
    else:
        print("\n结论: CI 补丁待应用 (remote_apply_required=true); "
              "补丁可应用=" + str(patch_ok) + "; 见文件头三种方式")
    return 0 if patch_ok else 1


def apply_local() -> int:
    WF.mkdir(parents=True, exist_ok=True)
    for wf, final, _ in PAIRS:
        (WF / wf).write_text((FIX / final).read_text(encoding="utf-8"), encoding="utf-8")
        print(f"  已写入 {WF / wf}")
    print("下一步: git add .github/workflows/ && git commit && git push (需 workflow scope)")
    return 0


def apply_remote() -> int:
    """带 workflow scope 的凭据经 Contents API 逐字写入两个 workflow 文件。"""
    tok = _token()
    if not tok:
        print("[FAIL] 需 GH_TOKEN 或 GITHUB_TOKEN 环境变量 (带 workflow scope)", file=sys.stderr)
        return 2
    try:
        st, hdrs, _ = _req(API, token=tok)
        scopes = (hdrs.get("X-OAuth-Scopes") or "").split(", ")
    except urllib.error.HTTPError as e:
        print(f"[FAIL] 凭据校验失败: HTTP {e.code}", file=sys.stderr)
        return 2
    print("  X-OAuth-Scopes:", hdrs.get("X-OAuth-Scopes") or "(空)")
    if "workflow" not in scopes:
        print("[FAIL] 该凭据缺 workflow scope; GitHub 服务端仍会 GH013 拒绝。"
              "请生成带 workflow scope 的新 token 后重试。未写入任何文件。", file=sys.stderr)
        return 2
    rc = 0
    for wf, final, _ in PAIRS:
        txt = (FIX / final).read_text(encoding="utf-8")
        try:
            _, _, old = _req(API + "/contents/.github/workflows/" + wf + "?ref=main", token=tok)
            sha = old.get("sha")
        except urllib.error.HTTPError as e:
            print(f"  [FAIL] 读取 {wf} 失败 HTTP {e.code}")
            rc = 1
            continue
        payload = {"message": "fix(ci): " + wf + " 应用 final 版门禁",
                   "content": base64.b64encode(txt.encode("utf-8")).decode("ascii"),
                   "branch": "main"}
        if sha:
            payload["sha"] = sha
        try:
            s, _, d = _req(API + "/contents/.github/workflows/" + wf, "PUT", payload, tok)
            print(f"  ✅ {wf}: HTTP {s}, commit {str(d.get('commit', {}).get('sha',''))[:8]}")
        except urllib.error.HTTPError as e:
            print(f"  ❌ {wf}: HTTP {e.code} {e.read().decode()[:200]}")
            rc = 1
    print("\n完成: 全部写入后重跑 --verify 应显示 'CI 已闭合'。" if rc == 0
          else "\n部分失败, 见上方状态码。")
    return rc


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--verify", action="store_true")
    g.add_argument("--apply-local", action="store_true")
    g.add_argument("--apply-remote", action="store_true")
    a = ap.parse_args()
    if a.apply_local:
        sys.exit(apply_local())
    if a.apply_remote:
        sys.exit(apply_remote())
    sys.exit(verify())
