"""README 数字单一真值源 —— 生成并校验 ``<!-- readme-numbers -->`` 块。

* 所有数值现场从代码读取：版本/包名/入口来自 pyproject.toml + tuan_cli.version，
  providers/models/子命令数复用 verify_doc_numbers.collect_numbers()，语种数来自 i18n.LANGUAGES。
* ``--emit`` 输出块；``--write`` 写回 README；``--check`` 比对，不一致返回 1。
* ``check_block()`` 被 verify_doc_numbers.py 调用，已有 CI 门禁自动覆盖。
"""
from __future__ import annotations
import argparse, re, sys, tomllib
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

BEGIN = "<!-- readme-numbers:begin -->"
END = "<!-- readme-numbers:end -->"
README = REPO_ROOT / "README.md"


def truth() -> dict[str, Any]:
    from tuan_cli import version as vmod
    from tuan_cli.i18n import LANGUAGES
    from verify_doc_numbers import collect_numbers
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = pyproject.get("project", {})
    scripts = project.get("scripts", {})
    n = collect_numbers()
    return {
        "cli": next(iter(scripts), "tuan"),
        "package": project.get("name", "tuan-cli"),
        "version": vmod.__version__,
        "providers": n["providers"], "models": n["models"],
        "subcommands": n["subcommands"], "subcommands_total": n["subcommands_total"],
        "languages": len(LANGUAGES),
    }


def render(t: dict[str, Any]) -> str:
    return (
        "<!-- 本块由 `python scripts/readme_numbers.py --emit` 生成；"
        "`--check` 与 CI 门禁校验，请勿手改。 -->\n"
        "### Verified numbers (generated, not hand-written)\n\n"
        "| Claim | Value | Source |\n|---|---|---|\n"
        f"| CLI command | `{t['cli']}` | `pyproject.toml [project.scripts]` |\n"
        f"| Package | `{t['package']}` | `pyproject.toml [project]` |\n"
        f"| Version | {t['version']} | `tuan_cli/version.py` |\n"
        f"| Providers | {t['providers']} | `tuan_cli.models.provider_catalog.ALL_PROVIDERS` |\n"
        f"| Model entries | {t['models']} | `MODEL_LISTS` |\n"
        f"| Core subcommands | {t['subcommands']} | `tuan_cli.cli.parser.build_parser()` |\n"
        f"| Subcommands incl. nested | {t['subcommands_total']} | same parser |\n"
        f"| UI languages | {t['languages']} | `tuan_cli.i18n.LANGUAGES` |\n"
    )


def _current_block(text: str) -> str | None:
    m = re.search(re.escape(BEGIN) + r"\n(.*?)\n" + re.escape(END), text, re.S)
    return m.group(1) if m else None


def check_block() -> list[str]:
    try:
        t = truth()
    except Exception as exc:
        return [f"无法读取代码真值: {exc}"]
    cur = _current_block(README.read_text(encoding="utf-8"))
    if cur is None:
        return ["README 缺少 readme-numbers 生成块"]
    if cur.strip() != render(t).strip():
        return ["README 的 Verified numbers 块与代码真值不一致；运行 "
                "`python scripts/readme_numbers.py --write` 重新生成"]
    return []


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="生成/校验 README 的数字块")
    ap.add_argument("--emit", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    if not (args.emit or args.write or args.check):
        args.check = True
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except Exception:
        pass
    t = truth()
    if args.emit:
        print(BEGIN); print(render(t), end=""); print(END); return 0
    if args.write:
        text = README.read_text(encoding="utf-8")
        cur = _current_block(text)
        if cur is None:
            print("README 缺少生成块标记", file=sys.stderr); return 2
        README.write_text(text.replace(cur, render(t).rstrip("\n"), 1), encoding="utf-8")
        print(f"已写回 {README.relative_to(REPO_ROOT)}"); return 0
    problems = check_block()
    if problems:
        for p in problems: print("  - " + p, file=sys.stderr)
        return 1
    print(f"OK: README 数字块与代码真值一致 (v{t['version']} / {t['providers']} providers / "
          f"{t['subcommands']} core subcommands / {t['languages']} languages)")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
