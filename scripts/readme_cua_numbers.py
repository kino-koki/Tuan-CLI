#!/usr/bin/env python3
"""README CUA 章节数字单一真值源（薄入口，实现在 cua/readme_contract.py）。

``--emit`` 打印块，``--write`` 写回 README，``--check`` 校验生成块 +
章节锚点 + 边界口径（CI 使用），不一致返回 1。
"""
from __future__ import annotations
import argparse, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tuan_cli" / "tools"))

def main(argv=None) -> int:
    from cua import readme_contract as rc
    ap = argparse.ArgumentParser(description="生成/校验 README 的 CUA 数字块")
    ap.add_argument("--emit", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    if a.emit:
        print(rc.render(rc.truth()), end="")
        return 0
    if a.write:
        return 0 if rc.write_block() else 1
    r = rc.verify()
    for e in r.errors: print("FAIL:", e)
    return 0 if r.ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
