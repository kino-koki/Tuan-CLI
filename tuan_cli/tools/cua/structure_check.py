# -*- coding: utf-8 -*-
"""项目结构门禁的 CLI 封装：把 layers.validate() 变成一条命令。"""
from __future__ import annotations
import json
from . import layers

def report() -> dict:
    return layers.report()

def main() -> int:
    r = report()
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0 if r["ok"] else 1

if __name__ == "__main__":
    raise SystemExit(main())
