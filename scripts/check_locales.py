"""十语种 key 漂移门禁 —— 以 zh_CN 为主表校验全部 locale。

校验: 语言->模块映射 / TRANSLATIONS 非空 / key 集合完全一致 / 无空值 / 花括号占位符一致。
用法:: python scripts/check_locales.py && echo OK
"""
from __future__ import annotations
import argparse, importlib, json, re, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

MODULE_BY_LANG = {
    "zh-CN": "zh_CN", "zh-TW": "zh_TW", "en": "en", "ja": "ja", "ko": "ko",
    "es": "es", "pt-BR": "pt_BR", "fr": "fr", "de": "de", "ru": "ru",
}
_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _placeholders(v: str) -> set[str]:
    return set(_PLACEHOLDER.findall(v))


def collect() -> tuple[dict[str, dict[str, str]], list[str]]:
    from tuan_cli.i18n import LANGUAGES
    problems: list[str] = []
    tables: dict[str, dict[str, str]] = {}
    for lang in LANGUAGES:
        mod = MODULE_BY_LANG.get(lang)
        if mod is None:
            problems.append(f"{lang}: 缺少模块映射"); continue
        try:
            m = importlib.import_module(f"tuan_cli.i18n.locales.{mod}")
        except Exception as exc:
            problems.append(f"{lang}: 无法导入 {mod} ({exc})"); continue
        table = getattr(m, "TRANSLATIONS", None)
        if not isinstance(table, dict) or not table:
            problems.append(f"{lang}: TRANSLATIONS 缺失或为空"); continue
        tables[lang] = table
    base = tables.get("zh-CN")
    if base is None:
        problems.append("主表 zh-CN 不可用, 无法比较")
        return tables, problems
    base_keys = set(base)
    for lang, table in tables.items():
        keys = set(table)
        missing, extra = sorted(base_keys - keys), sorted(keys - base_keys)
        if missing: problems.append(f"{lang}: 缺 {len(missing)} 个 key, 例 {missing[:4]}")
        if extra: problems.append(f"{lang}: 多 {len(extra)} 个 key, 例 {extra[:4]}")
        for k, v in table.items():
            if not isinstance(v, str) or not v.strip():
                problems.append(f"{lang}: key {k!r} 值为空/非字符串"); continue
            if k in base and isinstance(base[k], str) and _placeholders(base[k]) != _placeholders(v):
                problems.append(f"{lang}: key {k!r} 占位符不一致 "
                                f"(zh-CN={sorted(_placeholders(base[k]))} / {lang}={sorted(_placeholders(v))})")
    return tables, problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="十语种 key 漂移门禁")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try: sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except Exception: pass
    tables, problems = collect()
    payload = {"languages": sorted(tables), "keys_per_language": {k: len(v) for k, v in tables.items()},
               "problems": problems, "ok": not problems}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif problems:
        for p in problems: print("  - " + p, file=sys.stderr)
    else:
        n = len(next(iter(tables.values()))) if tables else 0
        print(f"OK: {len(tables)} 个 locale / 每个 {n} 个 key / 零缺失、零空值、零占位符漂移")
    return 0 if not problems else 1

if __name__ == "__main__":
    raise SystemExit(main())
