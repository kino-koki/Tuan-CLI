# -*- coding: utf-8 -*-
"""README ↔ CUA 契约一致性校验：文档宣称不能悄悄跑偏。

对齐上游 `scripts/readme_numbers.py` 的 "generated, not hand-written" 哲学，
但补上它没覆盖的一点：**只校验数字块，章节正文被删掉也不会报错**。
本模块同时校验：
  1. `<!-- readme-cua:begin/end -->` 生成块与代码真值逐字一致；
  2. CUA 章节存在且含全部关键锚点（自动适配、纯文本、抢占、安全、边界、复现命令）；
  3. 明确为 false 的模型侧依赖在 README 中被如实标注。

可由 CLI `--readme-check` / MCP `cua_readme_check` / ACP `readme/check` 调用，
也由 `scripts/readme_cua_numbers.py --check` 与 CI 门禁复用。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

BEGIN = "<!-- readme-cua:begin -->"
END = "<!-- readme-cua:end -->"
SECTION_HEADING = "## Computer use: the CUA upgrade layer"

# 章节必须包含的锚点：删掉任何一段都会让 README 与实现脱节
REQUIRED_ANCHORS = (
    "blue square on a plain white",
    "Automatic capability routing",
    "text-only route",
    "one timeline",
    "user input takes priority over agent input",
    "hard redlines",
    "action ledger",
    "scripts/cua_ci.sh",
    "Honest boundaries",
    "comparable=False",
    "model_native_video",
    "workflow` scope",
    "parallel_runtime.py",
    "agent.handle()",
)

def _root() -> Path:
    return Path(__file__).resolve().parents[3]

def readme_path() -> Path:
    return _root() / "README.md"

def truth() -> dict[str, Any]:
    """全部数字现场从代码读取，不手写。"""
    from .api_contract import snapshot
    from .backends import build_agent
    root = _root()
    s = snapshot()
    _a, caps = build_agent()
    cua_dir = root / "tuan_cli" / "tools" / "cua"
    ci = (root / "scripts" / "cua_ci.sh").read_text(encoding="utf-8")
    nums = re.findall(r'echo "\[(\d+)/(\d+)\]', ci)
    return {
        "contract": s["version"],
        "modules": len(list(cua_dir.glob("*.py"))),
        "mcp_tools": len(s["mcp_tools"]),
        "acp_methods": len(s["acp_methods"]),
        "cli_flags": len(s["cli_flags"]),
        "capability_keys": len(s["capability_keys"]),
        "test_files": len(list((root / "tests").glob("test_cua_*.py"))),
        "ci_steps": len(nums),
        "ci_total": int(nums[0][1]) if nums else 0,
        "external_deps": sorted(k for k in ("model_native_video",
                                            "model_native_audio",
                                            "internal_activation_access")
                                if caps.get(k) is False),
    }

def render(t: dict[str, Any]) -> str:
    return (
        "<!-- 本块由 `python scripts/readme_cua_numbers.py --emit` 生成；"
        "`--check` 与 CI 门禁校验，请勿手改。 -->\n"
        "### CUA layer: verified numbers (generated, not hand-written)\n\n"
        "| Claim | Value | Source |\n|---|---|---|\n"
        f"| Contract | `{t['contract']}` | `cua/api_contract.py` snapshot |\n"
        f"| cua modules | {t['modules']} | `tuan_cli/tools/cua/*.py` |\n"
        f"| CUA test files | {t['test_files']} | `tests/test_cua_*.py` |\n"
        f"| MCP tools | {t['mcp_tools']} | contract snapshot |\n"
        f"| ACP methods | {t['acp_methods']} | contract snapshot |\n"
        f"| CLI flags | {t['cli_flags']} | contract snapshot |\n"
        f"| Capability keys | {t['capability_keys']} | contract snapshot |\n"
        f"| CI steps | {t['ci_steps']} | `scripts/cua_ci.sh` |\n"
        f"| Model-side deps still `false` | {', '.join('`'+x+'`' for x in t['external_deps'])} | "
        "`build_agent()` capabilities |\n"
    )

@dataclass
class ReadmeCheck:
    ok: bool = False
    checks: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)
    truth: dict = field(default_factory=dict)
    def to_dict(self) -> dict:
        return {"ok": self.ok, "checks": self.checks,
                "errors": self.errors, "truth": self.truth}

def _section(text: str) -> str:
    i = text.find(SECTION_HEADING)
    if i < 0: return ""
    j = text.find("\n## ", i + len(SECTION_HEADING))
    return text[i:j if j > 0 else len(text)]

def verify() -> ReadmeCheck:
    """一次性校验：生成块 + 章节锚点 + 边界口径。"""
    out = ReadmeCheck()
    try:
        t = truth()
        out.truth = t
        text = readme_path().read_text(encoding="utf-8")
        m = re.search(re.escape(BEGIN) + r"\n(.*?)" + re.escape(END), text, re.S)
        sec = _section(text)
        out.checks = {
            "section_present": bool(sec),
            "generated_block_present": m is not None,
            "generated_block_matches_truth": (m is not None
                                              and m.group(1).strip() == render(t).strip()),
            "all_required_anchors": all(a in sec for a in REQUIRED_ANCHORS),
            "external_deps_documented": all(k in sec for k in t["external_deps"]),
            "ci_command_documented": "bash scripts/cua_ci.sh" in sec,
            "no_equivalence_claim": "not a ranking" in sec,
        }
        missing = [a for a in REQUIRED_ANCHORS if a not in sec]
        out.errors = ([f"missing anchor: {a}" for a in missing]
                      + [k for k, v in out.checks.items() if not v and k != "all_required_anchors"])
        out.ok = all(out.checks.values())
        return out
    except Exception as ex:
        out.errors = [f"exception: {type(ex).__name__}: {ex}"]
        return out

def check_block() -> list[str]:
    """供 scripts/readme_cua_numbers.py 复用；返回错误列表。"""
    r = verify()
    return r.errors

def write_block() -> bool:
    text = readme_path().read_text(encoding="utf-8")
    block = render(truth()).rstrip("\n")
    pat = re.escape(BEGIN) + r"\n.*?" + re.escape(END)
    new = BEGIN + "\n" + block + "\n" + END
    if not re.search(pat, text, re.S): return False
    readme_path().write_text(
        re.sub(pat, lambda _: new, text, count=1, flags=re.S), encoding="utf-8")
    return True
