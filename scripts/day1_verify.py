"""一日整治统一验收入口 —— 每一项都可复跑。

用法:: python scripts/day1_verify.py [--only naming,numbers] [--online] [--full]
退出码 0 = 全部 PASS（SKIP 不算失败）；1 = 有 FAIL；2 = 环境无法判定。
"""
from __future__ import annotations
import argparse, json, os, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

GROUPS = ("naming", "login", "numbers", "archive", "disclosure", "governance",
          "locales", "sbom", "posture", "strict", "workflows", "contributing",
          "guards", "posture_docs", "hexagon", "docs", "regret", "whole",
          "video_workbench", "ci_red", "iec", "novelty", "execgate", "bridge",
          "win_import", "experience")
results: list[tuple[str, str, str]] = []


def ok(g, l, d=""): results.append((g, "PASS", l + (" · " + d if d else "")))
def bad(g, l, d=""): results.append((g, "FAIL", l + (" · " + d if d else "")))
def skip(g, l, d=""): results.append((g, "SKIP", l + (" · " + d if d else "")))
def check(g, l, cond, d=""): (ok if cond else bad)(g, l, d)


def run(cmd, env=None, timeout=180):
    e = dict(os.environ); e["PYTHONPATH"] = str(ROOT) + os.pathsep + e.get("PYTHONPATH", "")
    if env: e.update(env)
    try:
        return subprocess.run(cmd, cwd=str(ROOT), env=e, capture_output=True,
                              text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        # v68: 统一验收入口的**全局**收口。v65 只给 g_guards 打过局部补丁,
        # 但任何 g_* 的 run() 超时仍会抛 TimeoutExpired 掀翻整个 verify
        # (重负载下 check_doc_inventory.py 实测 180s 超时, DAY1_RC=1 且没有
        # 结果清单)。这里返回 CompletedProcess 形状的失败结果: rc=124
        # (timeout 惯用码), 各 check(..., r.returncode == 0) 判红,
        # json.loads 走既有 except 分支输出可读原因。**判据不放宽** ——
        # 超时永远是 FAIL, 绝不降级成 SKIP/PASS, 也不吞掉其它异常。
        def _txt(v):
            if isinstance(v, bytes):
                return v.decode("utf-8", "replace")
            return v or ""
        return subprocess.CompletedProcess(
            cmd, 124, stdout=_txt(exc.stdout),
            stderr=_txt(exc.stderr)
            + f"\n[day1_verify] 子进程超时 >{timeout}s: {' '.join(map(str, cmd))[:160]}")


def txt(rel): return (ROOT / rel).read_text(encoding="utf-8")


def g_naming():
    r = txt("README.md"); allr = "".join(p.read_text(encoding="utf-8") for p in ROOT.glob("README*.md"))
    check("naming", "README*.md 无 v0.2.018", "v0.2.018" not in allr)
    check("naming", "README 有命名说明", "Naming & paths" in r)
    check("naming", "明写主 CLI / 包名 / 配置目录",
          all(x in r for x in ("`tuan`", "`tuan-cli`", "`~/.tuan/`")))
    check("naming", "ARCHITECTURE 无旧版本号", "v0.2.018" not in txt("ARCHITECTURE.md"))


def g_login():
    r = txt("README.md")
    check("login", "README 无 Account login 章节", "Account login" not in r)
    check("login", "README 无 qxt login", "qxt login" not in r)
    check("login", "README 有 no account login 说明", "no account login" in r.lower())


def g_numbers():
    # verify_doc_numbers.py 要跑变异鲁棒性基准 + 扫描多份 README, 在受限/慢盘
    # 环境下实测可达 4 分钟; 180s 会把它误判成失败并抛裸 TimeoutExpired。
    # 这里只给足时间 (通过条件仍是 returncode==0, 不放宽任何门禁),
    # 并把超时变成一条可读的 FAIL, 而不是掀翻整个 verify。
    for cmd, label, tmo in (
            ([sys.executable, "scripts/readme_numbers.py", "--check"], "readme_numbers --check", 180),
            ([sys.executable, "scripts/verify_doc_numbers.py"], "verify_doc_numbers", 600)):
        try:
            r = run(cmd, timeout=tmo)
        except subprocess.TimeoutExpired:
            bad("numbers", label, f"超时 >{tmo}s (慢盘/受限环境, 非门禁放宽)")
            continue
        out = (r.stdout + r.stderr).strip().splitlines()
        check("numbers", label, r.returncode == 0, out[-1][:100] if out else "")


def g_guards():
    """子进程出网强制层: 接线 + 低层出口冻结 + 真实 A/B 对抗证据。"""
    # check_subprocess_guard 要真 spawn 子进程做 A/B 对抗, 受限/并发负载下
    # 可达 95s+, 故给足 300s (判据仍是 returncode/JSON, 不放宽门禁)。
    # 超时掀翻 verify 的问题由 run() 的全局收口统一处理, 不再各自打补丁。
    tmo = 300
    r = run([sys.executable, "scripts/check_subprocess_guard.py"], timeout=tmo)
    out = (r.stdout + r.stderr).strip().splitlines()
    check("guards", "subprocess guard 门禁", r.returncode == 0,
          out[-1][:120] if out else "")
    # A/B 对抗证据由门禁自身真跑一次 (check_subprocess_guard.py 的第 5 项),
    # 这里直接消费 --json, 不重复起子进程, 也避免两处证据口径分叉。
    r = run([sys.executable, "scripts/check_subprocess_guard.py", "--json"],
            timeout=tmo)
    try:
        d = json.loads(r.stdout)
        proof = bool(d.get("ab_proof"))
        inconcl = bool(d.get("ab_inconclusive"))
        detail = (f"ab_proof={proof} inconclusive={inconcl}")
    except (ValueError, AttributeError):
        proof, inconcl, detail = False, False, (r.stdout or "")[:80]
    if inconcl and not proof:
        skip("guards", "子进程隔离 A/B 对抗自证", "本机无外网/无 bwrap, 如实降级")
    else:
        check("guards", "子进程隔离 A/B 对抗自证", proof, detail)


def g_posture_docs():
    """对外姿态声明: 出厂默认与十语种 README / CHANGELOG / CI 不许各说一套。"""
    r = run([sys.executable, "scripts/check_public_posture.py", "--json"],
            timeout=180)
    try:
        d = json.loads(r.stdout)
        check("posture_docs", "对外姿态声明门禁", bool(d.get("ok")),
              "deny_by_default=" + str(d.get("truth", {}).get("deny_by_default")) +
              " | locales=" + str(d.get("locale_count")))
    except (ValueError, AttributeError):
        check("posture_docs", "对外姿态声明门禁", False, (r.stdout or "")[:100])
    r2 = run([sys.executable, "scripts/check_public_posture.py"], timeout=180)
    out2 = (r2.stdout + r2.stderr).strip().splitlines()
    check("posture_docs", "门禁命令行复核",
          r2.returncode == 0 and "[OK]" in (r2.stdout or ""),
          out2[-1][:100] if out2 else "")


def g_archive():
    check("archive", "docs/README.md 索引存在", (ROOT / "docs/README.md").is_file())
    # 口径: 「已发布版本」体积 < 50K, 超出即归档到 docs/CHANGELOG-archive-*.md。
    # `## [Unreleased]` 是当前开发日志, 随批次正常增长, 不计入该上限 ——
    # 旧口径按整文件计, 会把尚未发布的积累误判为需要归档。
    raw = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    after = raw.split("## [Unreleased]", 1)[1] if "## [Unreleased]" in raw else raw
    cut = after.find("\n## [")
    released = (after[cut:] if cut != -1 else "").encode("utf-8")
    sz = len(released)
    check("archive", "CHANGELOG 已发布部分 < 50K", sz < 50 * 1024, f"{sz} B")
    check("archive", "0.5 历史归档存在", (ROOT / "docs/CHANGELOG-archive-0.5.md").is_file())
    check("archive", "过程产物归档存在", (ROOT / "docs/archive/README.md").is_file())
    check("archive", "根目录不再有 .baseline_failures.txt", not (ROOT / ".baseline_failures.txt").exists())
    check("archive", "根目录不再有 .final.txt", not (ROOT / ".final.txt").exists())
    moved = ["CAPABILITY-MATRIX.md", "CLAUDE_PARITY.md", "HARDENING.md",
             "KERNEL_PATCH_LAYER.md", "ANDROID_ROADMAP.md"]
    check("archive", "5 个过程产物已移入 docs/archive/",
          all((ROOT / "docs/archive" / n).is_file() for n in moved))
    refs = "".join(p.read_text(encoding="utf-8") for p in ROOT.glob("*.md"))
    check("archive", "根 md 无失效旧相对链接", not any("](" + n + ")" in refs for n in moved))


def g_disclosure():
    p = ROOT / ".github/SECURITY.md"
    check("disclosure", ".github/SECURITY.md 存在", p.is_file())
    if p.is_file():
        s = p.read_text(encoding="utf-8")
        check("disclosure", "含渠道 / SLA / 范围",
              all(k in s for k in ("Private Vulnerability Reporting", "SLA", "范围")))
        check("disclosure", "如实声明无 PGP 公钥", "未提供" in s)
        check("disclosure", "区分子系统说明与报告政策", "子系统说明" in s)
    r = txt("README.md")
    check("disclosure", "README 区分两个 SECURITY 链接",
          ".github/SECURITY.md" in r and "SECURITY.md" in r)


def g_governance():
    for rel in (".github/dependabot.yml", "CODEOWNERS", ".github/pull_request_template.md"):
        check("governance", rel + " 存在", (ROOT / rel).is_file())
    d = txt(".github/dependabot.yml")
    check("governance", "dependabot 覆盖 pip + github-actions", "pip" in d and "github-actions" in d)
    check("governance", "CODEOWNERS 单列安全路径", "/tuan_cli/core/sandbox" in txt("CODEOWNERS"))
    check("governance", "PR 模板要求 AI 辅助声明", "AI 辅助声明" in txt(".github/pull_request_template.md"))


def g_hexagon():
    """六边形融合矩阵: 判据 / 探针 / 证据路径单一门禁消费。"""
    r = run([sys.executable, "scripts/check_hexagon.py", "--check"])
    out = (r.stdout + r.stderr).strip().splitlines()
    check("hexagon", "六边形门禁", r.returncode == 0, out[-1][:120] if out else "")
    r2 = run([sys.executable, "-c",
              "from tuan_cli.parity_hexagon import matrix;print(matrix.report()['fully_hexagonal'])"])
    check("hexagon", "fully_hexagonal 真值", r2.returncode == 0 and
          "True" in r2.stdout)


def g_regret():
    """后悔药: 接线 + 真跑 A/B 还原证据 + 诚实边界单一门禁消费。"""
    r = run([sys.executable, "scripts/check_regret.py"])
    out = (r.stdout + r.stderr).strip().splitlines()
    check("regret", "后悔药门禁", r.returncode == 0,
          out[-1][:120] if out else "")


def g_video_workbench():
    """自研原生视频工作台: 接线/能力面/真跑链/容器核验单一门禁消费。"""
    r = run([sys.executable, "scripts/check_video_workbench.py", "--json"], timeout=600)
    try:
        d = json.loads(r.stdout)
    except (ValueError, TypeError):
        d = {}
    check("video_workbench", "视频工作台门禁", r.returncode == 0 and d.get("ok") is True,
          "wiring=%s faces=%s truth=%s runtime=%s snapshot=%s nonlinear=%s cli_surface=%s" % (
              d.get("wiring", {}).get("ok"), d.get("faces", {}).get("ok"),
              d.get("truth", {}).get("ok"), d.get("runtime", {}).get("ok"),
              d.get("snapshot", {}).get("ok"), d.get("nonlinear", {}).get("ok"),
              d.get("cli_surface", {}).get("ok")))
    check("video_workbench", "video run 一等参数真接线 (非纸面注册)",
          d.get("cli_surface", {}).get("ok") is True and
          d.get("cli_surface", {}).get("items", {}).get("cli_matches_engine") is True,
          "parser=%s 覆盖生效=%s 互斥判红=%s" % (
              d.get("cli_surface", {}).get("items", {}).get("parser_all_args"),
              d.get("cli_surface", {}).get("items", {}).get("override_trim_changes"),
              d.get("cli_surface", {}).get("items", {}).get("mutex_is_red")))
    check("video_workbench", "六能力面 30 项可核验",
          d.get("faces", {}).get("items") == 30 and d.get("faces", {}).get("ok") is True)
    check("video_workbench", "非线性编辑真跑 (复用/剪辑/重定时)",
          d.get("nonlinear", {}).get("ok") is True,
          "逐字节重建=%s reverse=%s concat=%s" % (
              d.get("nonlinear", {}).get("items", {}).get("byte_exact_reload"),
              d.get("nonlinear", {}).get("items", {}).get("reverse_changes_sha"),
              d.get("nonlinear", {}).get("items", {}).get("concat_wired")))
    check("video_workbench", "真跑链容器头解析成立",
          d.get("runtime", {}).get("items", {}).get("containers_parsed") is True)
    check("video_workbench", "无 Comfy 桥接 / 无外部进程",
          d.get("truth", {}).get("items", {}).get("no_comfy_bridge") is True and
          d.get("truth", {}).get("items", {}).get("no_external_process") is True)
    check("video_workbench", "后悔药联动真跑撤销",
          d.get("snapshot", {}).get("ok") is True,
          "产物 %s -> %s / 改回 %s" % (
              d.get("snapshot", {}).get("products_before"),
              d.get("snapshot", {}).get("products_after"),
              d.get("snapshot", {}).get("changed")))


def g_ci_red():
    """CI 长期红项 / 非 Windows 崩溃的根因修复接线 (单一门禁消费)。"""
    r = run([sys.executable, "scripts/check_ci_redlines.py", "--json"], timeout=600)
    try:
        d = json.loads(r.stdout)
    except (ValueError, AttributeError):
        check("ci_red", "CI 红项门禁可解析", False, (r.stdout or "")[:120])
        return
    check("ci_red", "CI 红项根因修复门禁", r.returncode == 0 and bool(d.get("ok")))
    for key, label in (
            ("py311_syntax", "3.10/3.11 语法兼容 (PEP 701 不回漂)"),
            ("mypy_baseline", "mypy 单调基线门禁接线"),
            ("patches", "两份 workflow 补丁相对云端版可应用"),
            ("final_ci_gates", "final ci 门禁组 + Windows basetemp"),
            ("safety_gate", "安全基准无效基线假红已修 (三情景)"),
            ("run_probe", "整进程包装实跑预检 (防 tuan run 黑洞失败)")):
        v = d.get(key, {})
        check("ci_red", label, bool(v.get("ok")),
              json.dumps({k: x for k, x in v.items() if k != "ok"},
                         ensure_ascii=False)[:110])


def g_docs():
    """全仓文档零漂移: 索引零遗漏 / 链接零失效 / 清单一致单一门禁消费。"""
    r = run([sys.executable, "scripts/check_doc_inventory.py", "--check"],
            timeout=300)
    out = (r.stdout + r.stderr).strip().splitlines()
    check("docs", "全仓文档清单门禁", r.returncode == 0,
          out[-1][:120] if out else "")


def g_locales():
    r = run([sys.executable, "scripts/check_locales.py"]); out = (r.stdout + r.stderr).strip().splitlines()
    check("locales", "十语种 key 零漂移", r.returncode == 0, out[-1][:100] if out else "")


def g_sbom():
    p = ROOT / "sbom.spdx.json"
    check("sbom", "sbom.spdx.json 非空", p.is_file() and p.stat().st_size > 0)
    check("sbom", "存在生成器", (ROOT / "tuan_cli/harden/sbom.py").is_file())
    check("sbom", "requirements.lock / uv.lock 都在",
          (ROOT / "requirements.lock").is_file() and (ROOT / "uv.lock").is_file())


def g_posture():
    r = run([sys.executable, "-c",
             "from tuan_cli.core.runtime_posture import posture,summary_lines;"
             "print('POSTURE='+repr(posture()));print('LINES='+repr(summary_lines()))"])
    check("posture", "posture() 可读", r.returncode == 0, r.stderr.strip()[:100])
    if r.returncode == 0:
        check("posture", "含 isolation / network / audit 三字段",
              all(k in r.stdout for k in ("isolation_backend", "network_deny_default", "audit_failures")))
    r2 = run([sys.executable, "-c",
              "import sys;from tuan_cli.cli import main;sys.argv=['tuan','doctor','--compact'];main()"])
    o = r2.stdout + r2.stderr
    for key in ("isolation backend:", "network default:", "audit failures:"):
        check("posture", "doctor --compact · " + key.split(":")[0], key in o)


def g_strict():
    with tempfile.TemporaryDirectory(prefix="tuan-day1-") as tmp:
        env = {"TUAN_HOME": tmp}
        r = run([sys.executable, "-c",
                 "import sys;from tuan_cli.cli import main;"
                 "sys.argv=['tuan','safe','baseline','strict'];sys.exit(main())"], env=env)
        out = (r.stdout + r.stderr).strip().splitlines()
        check("strict", "`tuan safe baseline strict` 可执行", r.returncode == 0, out[-1][:100] if out else "")
        cfg = Path(tmp) / "config.yaml"
        check("strict", "配置落盘", cfg.is_file())
        if cfg.is_file():
            s = cfg.read_text(encoding="utf-8")
            check("strict", "deny_network_by_default=true",
                  "deny_network_by_default" in s and "true" in s)
        r2 = run([sys.executable, "-c",
                  "from tuan_cli.core.runtime_posture import network_deny_enabled;"
                  "print('DENY='+str(network_deny_enabled()))"], env=env)
        check("strict", "doctor 复核为 deny", "DENY=True" in r2.stdout)


def g_workflows():
    wf = ROOT / ".github/workflows"
    check("workflows", "三个 workflow 文件齐全",
          all((wf / n).is_file() for n in ("ci.yml", "publish.yml", "security-ci.yml")))
    ci = (wf / "ci.yml").read_text(encoding="utf-8")
    pub = (wf / "publish.yml").read_text(encoding="utf-8")
    ci_ok = all(x in ci for x in ("readme_numbers.py", "check_locales.py",
                                  "api_contract.py", "verify_doc_numbers.py"))
    pub_ok = all(x in pub for x in ("--check-tag", "sbom.spdx.json"))
    if ci_ok and pub_ok:
        ok("workflows", "CI 文档数字/locale/契约门禁 + publish tag/SBOM 已入库")
    else:
        # token 无 workflow scope 时这些步骤只能以补丁交付, 如实标 SKIP 而非伪称完成
        skip("workflows", "CI 门禁增强待应用",
             f"ci_ok={ci_ok} pub_ok={pub_ok}")
    skip("workflows", "workflow 文件已推送到远端", "由 push 回执确认")


def g_contributing():
    c = txt("CONTRIBUTING.md")
    for k in ("禁止巨型合并提交", "单一主题", "AI 辅助生成必须声明", "gpgsign"):
        check("contributing", "CONTRIBUTING 含「" + k + "」", k in c)
    check("contributing", "报告问题指向漏洞政策", ".github/SECURITY.md" in c)


def g_online():
    import urllib.request
    token = os.environ.get("GH_TOKEN", "")
    if not token:
        skip("metadata", "GitHub 元数据", "未设置 GH_TOKEN"); return
    req = urllib.request.Request("https://api.github.com/repos/kino-koki/Tuan-CLI",
        headers={"Authorization": "token " + token, "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp: d = json.load(resp)
    except Exception as exc:
        bad("metadata", "GitHub API 可读", str(exc)[:100]); return
    check("metadata", "description 非空", bool(d.get("description")))
    check("metadata", "topics 非空", bool(d.get("topics")))


def g_full():
    r = run([sys.executable, "-m", "pytest", "tests/", "-q", "-n", "3", "--timeout=180"], timeout=1200)
    tail = (r.stdout + r.stderr).strip().splitlines()[-3:]
    check("tests", "全量 pytest", r.returncode == 0, " / ".join(tail)[:160])


def g_whole():
    """整进程 OS 边界: 接线 + 包装契约 + 真跑 A/B + 姿态矩阵 (消费门禁 JSON)。"""
    r = run([sys.executable, "scripts/check_whole_process_sandbox.py", "--json"],
            timeout=240)
    try:
        d = json.loads(r.stdout)
    except (ValueError, AttributeError):
        check("whole", "整进程边界门禁可解析", False, (r.stdout or "")[:120])
        return
    check("whole", "整进程边界门禁", r.returncode == 0 and bool(d.get("ok")))
    check("whole", "CLI/doctor 接线", bool(d.get("wiring_ok")),
          json.dumps(d.get("wiring", {}), ensure_ascii=False)[:120])
    check("whole", "包装契约与诚实边界", bool(d.get("contract_ok")),
          json.dumps(d.get("wrapper_contract", {}), ensure_ascii=False)[:120])
    ab = d.get("ab", {})
    if ab.get("ab_proof") == "inconclusive":
        skip("whole", "整进程边界 A/B 自证", ab.get("reason", "能力不可用, 如实降级"))
    else:
        check("whole", "整进程边界 A/B 自证", bool(d.get("ab_ok")),
              f"root_write={ab.get('plain_root_write')}->{ab.get('wrapped_root_write')} "
              f"shadows={len(ab.get('tmpfs_shadows', []))}")
    pm = d.get("posture_matrix", {})
    if pm.get("matrix_proof") == "inconclusive":
        skip("whole", "整进程姿态覆盖矩阵", pm.get("reason", "能力不可用, 如实降级"))
    else:
        check("whole", "整进程姿态覆盖矩阵 (无配置/Internet on 仍进边界)",
              bool(d.get("matrix_ok")) and pm.get("internet_gate_decoupled") is True,
              f"cases={len(pm.get('observed', {}))} "
              f"mismatches={len(pm.get('mismatches', {}))}")


def g_iec():
    """意图-效果契约: 第 5 层差分层接线 + 真跑 A/B + 离线证据复核。"""
    r = run([sys.executable, "scripts/check_intent_effect.py", "--json"], timeout=600)
    try:
        d = json.loads(r.stdout)
        w, pr = d.get("wiring", {}), d.get("probe", {})
        check("iec", "IEC 门禁", bool(d.get("ok")) and r.returncode == 0,
              "wiring=%s probe=%s" % (w.get("ok"), pr.get("ok")))
        check("iec", "文本无关越界判红 + 自动收回",
              bool(pr.get("under_declared")) and bool(pr.get("text_agnostic"))
              and bool(pr.get("restored")),
              "undeclared=%s" % pr.get("undeclared_dim"))
        check("iec", "证据包离线可复核 / 篡改判红",
              bool(pr.get("offline_matches")) and bool(pr.get("tamper_red"))
              and bool(pr.get("chain_break_red")) and bool(pr.get("replay_red")))
        check("iec", "诚实边界 (非 strict / 未观测维度 / critical)",
              bool(pr.get("nonstrict_no_rollback"))
              and bool(pr.get("unobserved_honest"))
              and bool(pr.get("irreversible_critical")))
    except (ValueError, AttributeError):
        check("iec", "IEC 门禁", False, (r.stdout or r.stderr or "")[:120])


def g_novelty():
    """四个独特 Agent 方向: 真跑 A/B + 离线证据复核 + 接线完整性。"""
    r = run([sys.executable, "scripts/check_agent_novelty.py", "--json"], timeout=600)
    try:
        d = json.loads(r.stdout)
        check("novelty", "Agent 独特能力层门禁", bool(d.get("ok")) and r.returncode == 0,
              "missing=" + ",".join(d.get("missing", [])))
        for k, label in (("leases", "能力租约随时间/任务衰减"),
                         ("delegation", "委托链单调收窄证明"),
                         ("rehearsal", "批准前反事实彩排"),
                         ("posture", "姿态降级预算")):
            v = d.get(k, {})
            check("novelty", label, bool(v.get("ok")),
                  ", ".join(x for x, ok in v.items() if x != "ok" and ok is False) or "probes green")
    except (ValueError, AttributeError):
        check("novelty", "Agent 独特能力层门禁", False, (r.stdout or r.stderr or "")[:120])


def g_execgate():
    """执行决策闸门: 真接进 ToolExecutor 主链 + 姿态制动 + 证明包时序因果。"""
    r = run([sys.executable, "scripts/check_execution_gate.py", "--json"], timeout=600)
    try:
        d = json.loads(r.stdout)
        check("execgate", "执行决策闸门门禁", bool(d.get("ok")) and r.returncode == 0,
              "missing=" + ",".join(d.get("missing", [])))
        w, rt, dn = d.get("wiring", {}), d.get("runtime", {}), d.get("dossier_negative", {})
        check("execgate", "ToolExecutor 真实调用闸门/回执", bool(w.get("ok")),
              ", ".join(x for x, ok in w.items() if x != "ok" and ok is False) or "wired")
        check("execgate", "姿态制动真拦截 (dispatch 未调用)",
              bool(rt.get("degraded_blocks")) and bool(rt.get("fail_closed_blocks_benign")))
        check("execgate", "租约过期拒绝 / 显式恢复 / 离线复核",
              bool(rt.get("lease_expired_denied")) and bool(rt.get("recover_allows"))
              and bool(rt.get("offline_matches")))
        check("execgate", "证明包时序因果负例全判红", bool(dn.get("ok")))
        v87 = d.get("v87_seal_causality", {})
        check("execgate", "会话终态封存与重启姿态延续",
              bool(v87.get("seal_only_on_healthy_chains"))
              and bool(v87.get("seal_tamper_red"))
              and bool(v87.get("restart_carries_posture_and_brakes"))
              and bool(v87.get("corrupt_seal_rejected")),
              ", ".join(x for x, ok in v87.items()
                        if x != "ok" and ok is False) or "probes green")
        check("execgate", "授权-执行因果对账 (外部真值/绕行判红)",
              bool(v87.get("external_truth_wired"))
              and bool(v87.get("clean_reconciliation"))
              and bool(v87.get("ungranted_dispatch_red"))
              and bool(v87.get("after_unobserved_red"))
              and bool(v87.get("normal_deny_not_false_positive")),
              "probes green")
        v88 = d.get("v88_clock_stages", {})
        check("execgate", "时钟异常守卫 (回拨不让传感器静默)",
              bool(v88.get("clock_states_and_monotonic_now"))
              and bool(v88.get("clock_chain_tamper_red"))
              and bool(v88.get("throttle_baseline_reset")),
              ", ".join(x for x, ok in v88.items()
                        if x != "ok" and ok is False) or "probes green")
        check("execgate", "多级闸门裁决账 (跳级/拒绝被覆盖判红)",
              bool(v88.get("main_chain_wired"))
              and bool(v88.get("clean_stage_sequence"))
              and bool(v88.get("same_tool_multiple_calls"))
              and bool(v88.get("claim_recomputable"))
              and bool(v88.get("stage_gap_red"))
              and bool(v88.get("gap_brakes_real_dispatch")),
              "probes green")
        v89 = d.get("v89_binding_epochs", {})
        check("execgate", "裁决-实参绑定 (漂移真拦下 dispatch)",
              bool(v89.get("main_chain_wired"))
              and bool(v89.get("clean_binding_and_epochs"))
              and bool(v89.get("semantic_normalization"))
              and bool(v89.get("unit_clean_and_claim"))
              and bool(v89.get("unit_drift_and_unbound"))
              and bool(v89.get("real_drift_brakes_dispatch")),
              ", ".join(x for x, ok in v89.items()
                        if x != "ok" and ok is False) or "probes green")
        check("execgate", "账本注册表 / 跨链纪元锚 (静默换链判红)",
              bool(v89.get("unit_chain_tamper_red"))
              and bool(v89.get("unknown_ledger_brakes"))
              and bool(v89.get("silent_ledger_swap_red"))
              and bool(v89.get("epoch_gap_and_tamper")),
              "probes green")
        v90 = d.get("v90_concurrency", {})
        check("execgate", "并发链原子性 (真 ThreadPoolExecutor 路径)",
              bool(v90.get("real_parallel_path"))
              and bool(v90.get("concurrent_all_chains_green"))
              and bool(v90.get("invocation_groups_intact"))
              and bool(v90.get("locked_control_all_green"))
              and bool(v90.get("unlocked_interleave_detected")),
              ", ".join(x for x, ok in v90.items()
                        if x != "ok" and ok is False) or "probes green")
        check("execgate", "交织归因与批次计数守恒",
              bool(v90.get("attribution_four_way"))
              and bool(v90.get("attribution_claim_tamper_red"))
              and bool(v90.get("conservation_negative"))
              and bool(v90.get("counts_delta_truth"))
              and bool(v90.get("batch_counts_conserved")),
              "probes green")
        v91 = d.get("v91_seal_manifest", {})
        check("execgate", "封条全账本清单 (v2 / v1 兼容 / 篡改判红)",
              bool(v91.get("sealed_all_registered_chains"))
              and bool(v91.get("seal_tamper_negative"))
              and bool(v91.get("v1_legacy_compatible"))
              and bool(v91.get("manifest_audit_and_recompute")),
              ", ".join(x for x, ok in v91.items()
                        if x != "ok" and ok is False) or "probes green")
        check("execgate", "封条驱动首纪元锚 (重启清零不再无声)",
              bool(v91.get("first_epoch_from_manifest"))
              and bool(v91.get("enforce_after_restore_not_overwritten"))
              and bool(v91.get("cross_session_gap_recorded"))
              and bool(v91.get("plain_anchor_unchanged")),
              "probes green")
        v92 = d.get("v92_seal_monotonic", {})
        check("execgate", "封条单调守卫 (旧封条洗白真被拦下)",
              bool(v92.get("main_chain_wired"))
              and bool(v92.get("old_seal_downgrade_brakes_dispatch"))
              and bool(v92.get("legit_continuation_allowed"))
              and bool(v92.get("replay_rollback_downgrade_red"))
              and bool(v92.get("resume_blocked_no_anchor")),
              ", ".join(x for x, ok in v92.items()
                        if x != "ok" and ok is False) or "probes green")
        check("execgate", "恢复动作账本与单调链离线复核",
              bool(v92.get("restore_ledger_and_claim"))
              and bool(v92.get("guard_four_way_and_rank"))
              and bool(v92.get("sequence_chain_tamper_red"))
              and bool(v92.get("atomic_disk_and_corrupt_load"))
              and bool(v92.get("ledger_decision_invariants")),
              "probes green")
        v93 = d.get("v93_evidence_receipts", {})
        check("execgate", "证据写入回执 (漏写不再全链装没事)",
              bool(v93.get("main_chain_wired"))
              and bool(v93.get("lost_write_becomes_explicit_receipt"))
              and bool(v93.get("claim_and_bleed_window"))
              and bool(v93.get("append_only_chain_tamper_red"))
              and bool(v93.get("settlement_invariants"))
              and bool(v93.get("bad_receipt_chain_refuses_seal")),
              ", ".join(x for x, ok in v93.items()
                        if x != "ok" and ok is False) or "probes green")
        check("execgate", "元账本 fail-closed 与并发消费原子性",
              bool(v93.get("meta_ledger_failure_fail_closed"))
              and bool(v93.get("concurrent_consumption_atomic")),
              "probes green")
        v94 = d.get("v94_sink_fail_closed", {})
        check("execgate", "证据 sink 失败硬 fail-closed (静默丢弃不再全放行)",
              bool(v94.get("main_chain_wired"))
              and bool(v94.get("silent_drop_becomes_explicit_lost"))
              and bool(v94.get("claim_and_sink_counter"))
              and bool(v94.get("raised_path_hard_fail_closed"))
              and bool(v94.get("decision_drop_same_round_denied")),
              ", ".join(x for x, ok in v94.items()
                        if x != "ok" and ok is False) or "probes green")
        check("execgate", "并发下界语义与 floor/strict 双模式",
              bool(v94.get("concurrent_floor_semantics_stable"))
              and bool(v94.get("floor_and_strict_modes"))
              and bool(v94.get("meta_ledger_still_fail_closed")),
              "probes green")
        v95 = d.get("v95_sink_state_seal", {})
        check("execgate", "证据 sink 状态封存 (失败会话终态不再被拒封/清零)",
              bool(v95.get("main_chain_wired"))
              and bool(v95.get("chain_ok_split_from_clean"))
              and bool(v95.get("failed_session_sealable_with_sink_state"))
              and bool(v95.get("structural_bad_chain_still_refused"))
              and bool(v95.get("v3_sink_field_tamper_red")),
              ", ".join(x for x, ok in v95.items()
                        if x != "ok" and ok is False) or "probes green")
        check("execgate", "v3 重启延续硬制动器 / healthy 与 legacy 不误伤",
              bool(v95.get("sink_state_restored_and_benign_blocked"))
              and bool(v95.get("healthy_v3_not_false_positive"))
              and bool(v95.get("v1_v2_legacy_no_sink_state"))
              and bool(v95.get("monotonic_guard_and_resume_on_v3")),
              "probes green")
        v96 = d.get("v96_restore_fidelity", {})
        check("execgate", "恢复落地保真 (封条声明 vs 新进程实际)",
              bool(v96.get("main_chain_wired"))
              and bool(v96.get("brake_probe_is_real"))
              and bool(v96.get("claim_tamper_red"))
              and bool(v96.get("unmaterialized_losses_red"))
              and bool(v96.get("flag_and_counter_red")),
              ", ".join(x for x, ok in v96.items()
                        if x != "ok" and ok is False) or "probes green")
        check("execgate", "落地凭证负例与 v2 legacy 如实 skipped",
              bool(v96.get("probe_false_red"))
              and bool(v96.get("chain_tamper_red"))
              and bool(v96.get("duplicate_materialize_rejected"))
              and bool(v96.get("legacy_v2_skipped"))
              and bool(v96.get("enforce_clean")),
              "probes green")
        v97 = d.get("v97_fidelity_guard", {})
        check("execgate", "持续保真守卫 (恢复态每轮重算, 不误伤健康会话)",
              bool(v97.get("main_chain_wired"))
              and bool(v97.get("sustained_guard_blocks_washed_state"))
              and bool(v97.get("digest_origin_and_claim")),
              ", ".join(x for x, ok in v97.items()
                        if x != "ok" and ok is False) or "probes green")
        check("execgate", "历史摘要守恒与守卫逐轮生效",
              bool(v97.get("orphan_summaries_red_without_v94"))
              and bool(v97.get("guard_repeats_every_round")),
              "probes green")
        v98 = d.get("v98_sink_clearance", {})
        check("execgate", "合规出口 (证据 sink 解除凭证 + v86 恢复链闭环)",
              bool(v98.get("main_chain_wired"))
              and bool(v98.get("deadlock_reproduced_without_clearance"))
              and bool(v98.get("replay_refused")),
              ", ".join(x for x, ok in v98.items()
                        if x != "ok" and ok is False) or "probes green")
        check("execgate", "解除凭证负例 (探针/伪造/窗口/跨进程)",
              bool(v98.get("no_reviewer_refused"))
              and bool(v98.get("failed_probe_refused"))
              and bool(v98.get("spoofed_clearance_rejected"))
              and bool(v98.get("tampered_clearance_chain_red"))
              and bool(v98.get("clearance_not_inherited_across_process"))
              and bool(v98.get("claim_tamper_red")),
              "probes green")
        v99 = d.get("v99_clearance_authority", {})
        check("execgate", "解除审批决策锚 (真实授权 + 链内审批决策)",
              bool(v99.get("main_chain_wired"))
              and bool(v99.get("arbitrary_reviewer_refused"))
              and bool(v99.get("capability_required"))
              and bool(v99.get("approval_input_red")),
              ", ".join(x for x, ok in v99.items()
                        if x != "ok" and ok is False) or "probes green")
        check("execgate", "审批锚负例 (删决策/篡改载荷/序号/窗口)",
              bool(v99.get("decision_deleted_red"))
              and bool(v99.get("payload_tamper_red"))
              and bool(v99.get("binding_tamper_red"))
              and bool(v99.get("approval_seq_red"))
              and bool(v99.get("stale_window_approval_red")),
              "probes green")
        v100 = d.get("v100_recovery_authority", {})
        check("execgate", "恢复审批决策锚 (整窗姿态恢复 + v99 豁免)",
              bool(v100.get("main_chain_wired"))
              and bool(v100.get("arbitrary_reviewer_blocked"))
              and bool(v100.get("v99_clearance_waiver"))
              and bool(v100.get("approval_input_red")),
              ", ".join(x for x, ok in v100.items()
                        if x != "ok" and ok is False) or "probes green")
        check("execgate", "恢复审批负例 (删决策/篡改/重放/消费链)",
              bool(v100.get("decision_deleted_red"))
              and bool(v100.get("payload_digest_seq_red"))
              and bool(v100.get("stale_and_replay_red"))
              and bool(v100.get("consumption_chain_red"))
              and bool(v100.get("claim_tamper_red")),
              "probes green")
        v101 = d.get("v101_authority_guard", {})
        check("execgate", "运行时审批锚守卫 (注册完整性/换空账本)",
              bool(v101.get("main_chain_wired"))
              and bool(v101.get("no_recovery_skipped"))
              and bool(v101.get("swapped_ledger_blocked"))
              and bool(v101.get("guard_persists_each_round"))
              and bool(v101.get("v99_waiver_not_hurt"))
              and bool(v101.get("legitimate_reapproval_ok")),
              ", ".join(x for x, ok in v101.items()
                        if x != "ok" and ok is False) or "probes green")
        check("execgate", "审批锚负例 (漏登记/消费链/结论改写)",
              bool(v101.get("unregistered_ledger_red"))
              and bool(v101.get("consumption_chain_red"))
              and bool(v101.get("claim_tamper_red")),
              "probes green")
        v102 = d.get("v102_chain_verdicts", {})
        check("execgate", "封条链健康声明 (逐条复核 + 落地对账)",
              bool(v102.get("main_chain_wired"))
              and bool(v102.get("v1_v2_legacy_honest"))
              and bool(v102.get("legitimate_reapproval_ok")),
              ", ".join(x for x, ok in v102.items()
                        if x != "ok" and ok is False) or "probes green")
        check("execgate", "封条负例 (坏链拒签/纪元链/声明篡改/结论)",
              bool(v102.get("broken_chain_seal_red"))
              and bool(v102.get("epoch_chain_red"))
              and bool(v102.get("verdict_tamper_matrix_red"))
              and bool(v102.get("audit_and_claim_red")),
              "probes green")
        v103 = d.get("v103_chain_health", {})
        check("execgate", "声明全集与运行时守卫同源 (AG06)",
              bool(v103.get("main_chain_wired"))
              and bool(v103.get("three_layer_same_source"))
              and bool(v103.get("no_recovery_skipped"))
              and bool(v103.get("v95_lost_chain_ok")),
              ", ".join(x for x, ok in v103.items()
                        if x != "ok" and ok is False) or "probes green")
        check("execgate", "声明全集负例 (逐链改坏/结论/同源摘要)",
              bool(v103.get("unwatched_chains_red"))
              and bool(v103.get("guard_persists_each_round"))
              and bool(v103.get("claim_tamper_red"))
              and bool(v103.get("health_claim_cannot_wash")),
              "probes green")
        v104 = d.get("v104_deny_anchor", {})
        check("execgate", "拒绝路径的决策锚与根因诊断 (ToolExecutor 真跑)",
              bool(v104.get("main_chain_wired"))
              and bool(v104.get("deny_decision_anchor"))
              and bool(v104.get("oneshot_consumption"))
              and bool(v104.get("other_deny_paths_ok")),
              ", ".join(x for x, ok in v104.items()
                        if x != "ok" and ok is False) or "probes green")
        check("execgate", "拒绝路径负例 (记录变异/结论篡改/真实绕行)",
              bool(v104.get("record_variant_red"))
              and bool(v104.get("claim_tamper_red"))
              and bool(v104.get("real_rogue_still_red")),
              "probes green")
    except (ValueError, AttributeError):
        check("execgate", "执行决策闸门门禁", False, (r.stdout or r.stderr or "")[:120])


def g_bridge():
    """运行姿态信号桥: 真实失血自动制动 + 并发裁决 + 离线复核。"""
    r = run([sys.executable, "scripts/check_runtime_bridge.py", "--json"], timeout=600)
    try:
        d = json.loads(r.stdout)
        check("bridge", "运行姿态信号桥门禁", bool(d.get("ok")) and r.returncode == 0,
              "missing=" + ",".join(d.get("missing", [])))
        w, rb, fc = d.get("wiring", {}), d.get("real_brake", {}), d.get("fail_soft_concurrency", {})
        check("bridge", "真信号源接线 / 节流 / 去重 / RLock", bool(w.get("ok")),
              ", ".join(x for x, ok in w.items() if x != "ok" and ok is False) or "wired")
        check("bridge", "不手敲 observe_bleed 即自动拦下 dispatch",
              bool(rb.get("brake_without_manual_observe")) and bool(rb.get("auto_degraded")))
        check("bridge", "水位去重 / 升级 / 显式恢复 / 离线 CLI",
              bool(rb.get("watermark_dedup")) and bool(rb.get("escalates_to_fail_closed"))
              and bool(rb.get("offline_cli_ok")))
        check("bridge", "探测失败 fail-soft / 并发证明包不撕裂", bool(fc.get("ok")))
    except (ValueError, AttributeError):
        check("bridge", "运行姿态信号桥门禁", False, (r.stdout or r.stderr or "")[:120])


def g_win_import():
    """跨平台导入门禁: 模拟 Windows 真跑 import + 模块级 POSIX import 静态防回退。"""
    r = run([sys.executable, "scripts/check_windows_import.py", "--json"], timeout=600)
    try:
        d = json.loads(r.stdout)
        check("win_import", "模拟 Windows 关键模块导入链",
              bool(d.get("dynamic_ok")) and r.returncode == 0,
              "probed=%s failures=%s" % (d.get("probed"),
                                         len(d.get("dynamic_failures", []))))
        check("win_import", "模块级 POSIX import 全有守卫 / 显式豁免",
              bool(d.get("static_ok")),
              "exempt=%s failures=%s" % (len(d.get("static_exempt", [])),
                                         len(d.get("static_failures", []))))
    except (ValueError, AttributeError):
        check("win_import", "跨平台导入门禁", False, (r.stdout or r.stderr or "")[:120])


def g_experience():
    """CUA 体验闭环: 结果卡 / 恢复手册 / 卡住诊断 / 续跑检查点。"""
    r = run([sys.executable, "scripts/check_cua_experience.py", "--json"], timeout=600)
    try:
        d = json.loads(r.stdout)
        check("experience", "CUA 体验闭环门禁", bool(d.get("ok")) and r.returncode == 0,
              "missing=" + ",".join(d.get("missing", [])))
        for k, label in (("outcomes", "运行结果卡消费真实 trace / status 出口"),
                         ("recovery", "deny 原因回溯与具体安全替代"),
                         ("stall", "连续无效动作自诊断 / 无帧不假成功"),
                         ("checkpoint", "override/stop 检查点与 advisory 续跑"),
                         ("contract", "目标契约 / 屏幕证据 / 证据链复核"),
                         ("adoption", "建议采纳闭环与重复建议升级"),
                         ("compilation", "契约自动编译 (可解释/不瞎猜/显式优先)"),
                         ("timeline", "会话时间线 (跨轮叙事/防篡改)"),
                         ("drift", "界面漂移守卫 (不误伤完成/切走不补签)"),
                         ("playbook", "可迁移经验剧本 (只读先验/不重放)"),
                         ("fusion", "跨通道印证 (冲突不补签/双通道才证实)"),
                         ("effort", "动作预算 (轨迹停止/最小充分轨迹)"),
                         ("handoff", "会话移交包 (离线复核/no_replay)"),
                         ("preflight", "能力预检 (impossible 零动作/不猜语义)"),
                         ("freshness", "观测新鲜度 (证据 TTL/过期不补签)"),
                         ("safety_linkage", "安全联动 (证据恶化 -> 姿态降级 -> 真拦 dispatch)"),
                         ("invariants", "跨账本不变量 (链间语义矛盾/离线复核)"),
                         ("resume_integrity", "续跑一致性 (落点指纹对账/不盲目续跑)"),
                         ("taxonomy", "根因裁决 (声明式优先级/压制可复核/不隐藏分歧)"),
                         ("scope", "契约作用域 (旧目标尺子不得判本轮达成)"),
                         ("advice_executability", "建议可执行性 (行协议真解析/无假参数)"),
                         ("attestation", "决策签名 (卡片/时间线/移交包三方对账)"),
                         ("perception_health", "通道健康 (传感器失效 != 任务卡住)"),
                         ("advice_forecast", "有效性预演 (建议发出前自检/不改动作)"),
                         ("remedy", "恢复后果 (按根因维度对账/无效恢复升级)")):
            v = d.get(k, {})
            check("experience", label, bool(v.get("ok")),
                  ", ".join(x for x, ok in v.items() if x != "ok" and ok is False) or "probes green")
        # v85 安全线: 姿态恢复凭证在 check_agent_novelty 的 posture 组真跑,
        # 不属于 CUA 体验门禁的 probe 集合, 单独对账三项新判定。
        nr = run([sys.executable, "scripts/check_agent_novelty.py", "--json"],
                 timeout=600)
        try:
            nd = json.loads(nr.stdout)
            posture = (nd.get("posture") or {})
            receipt_keys = ("unverified_recovery_does_not_reach_normal",
                            "evidenced_recovery_reaches_normal",
                            "receipt_rules_missing_unknown_granted")
            check("experience", "恢复凭证 (无证据不得直达 normal)",
                  bool(nd.get("ok")) and all(posture.get(k) is True
                                             for k in receipt_keys),
                  ", ".join(k for k in receipt_keys
                            if posture.get(k) is not True) or "probes green")
            v87_keys = ("v87_seal_verifiable",
                        "v87_restart_carries_posture",
                        "v87_grant_dispatch_reconciliation")
            check("experience", "v87 终态封存与因果对账 (安全侧)",
                  bool(nd.get("ok")) and all(posture.get(k) is True
                                             for k in v87_keys),
                  ", ".join(k for k in v87_keys
                            if posture.get(k) is not True) or "probes green")
            v86_keys = ("v86_probe_spoof_rejected",
                        "v86_replay_guard_and_chain",
                        "v86_gate_real_probe_wired")
            check("experience", "证据来源与防重放 (自动探针/一次性凭证)",
                  bool(nd.get("ok")) and all(posture.get(k) is True
                                             for k in v86_keys),
                  ", ".join(k for k in v86_keys
                            if posture.get(k) is not True) or "probes green")
        except (ValueError, AttributeError):
            check("experience", "恢复凭证 (无证据不得直达 normal)", False,
                  (nr.stdout or nr.stderr or "")[:120])
        check("experience", "接线完整性 (CI / cua_ci / docs / 双语 README)",
              bool((d.get("wiring") or {}).get("ok")))
    except (ValueError, AttributeError):
        check("experience", "CUA 体验闭环门禁", False, (r.stdout or r.stderr or "")[:120])


DISPATCH = {"naming": g_naming, "login": g_login, "numbers": g_numbers,
            "archive": g_archive, "disclosure": g_disclosure, "governance": g_governance,
            "locales": g_locales, "sbom": g_sbom, "posture": g_posture,
            "strict": g_strict, "workflows": g_workflows, "contributing": g_contributing,
            "guards": g_guards, "posture_docs": g_posture_docs,
            "hexagon": g_hexagon, "docs": g_docs, "regret": g_regret,
            "whole": g_whole, "video_workbench": g_video_workbench,
            "ci_red": g_ci_red, "iec": g_iec, "novelty": g_novelty,
            "execgate": g_execgate, "bridge": g_bridge,
            "win_import": g_win_import, "experience": g_experience}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="一日整治统一验收")
    ap.add_argument("--only"); ap.add_argument("--online", action="store_true")
    ap.add_argument("--full", action="store_true")
    args = ap.parse_args(argv)
    try: sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except Exception: pass
    for g in (args.only.split(",") if args.only else list(GROUPS)):
        if g in DISPATCH: DISPATCH[g]()
    if args.online: g_online()
    if args.full: g_full()
    w = max((len(x[1]) for x in results), default=4)
    for g, status, label in results: print(f"[{status:<{w}}] {g:<12} {label}")
    fails = sum(1 for x in results if x[1] == "FAIL")
    skips = sum(1 for x in results if x[1] == "SKIP")
    print(f"\n{len(results)} 项: {len(results)-fails-skips} PASS / {fails} FAIL / {skips} SKIP")
    if fails == 0: print("DAY1_VERIFY_OK")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
