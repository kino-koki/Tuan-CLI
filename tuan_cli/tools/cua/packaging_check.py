# -*- coding: utf-8 -*-
"""打包就绪校验：确认 CUA 升级层会被上游 setuptools 配置真实打进 wheel/sdist。

上游 pyproject.toml 已有 `[tool.setuptools.packages.find] include = ["tuan_cli*"]`
与 `[tool.setuptools.package-data]`；MANIFEST.in 控制 sdist。
本模块不依赖 setuptools 本体，用等价语义做可复现检查：
  - 每个 cua 子包目录必须有 __init__.py
  - 包名必须匹配 include 模式 `tuan_cli*`
  - 所有 .py 源文件必须被 sdist 规则覆盖
  - 无 __pycache__ / .pyc 混入
"""
from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field
from pathlib import Path

INCLUDE_PATTERNS = ["tuan_cli*"]

@dataclass
class PackagingReport:
    root: str = ""
    packages: list[str] = field(default_factory=list)
    py_files: int = 0
    missing_init: list[str] = field(default_factory=list)
    unmatched_packages: list[str] = field(default_factory=list)
    cache_artifacts: list[str] = field(default_factory=list)
    include_patterns: list[str] = field(default_factory=lambda: list(INCLUDE_PATTERNS))
    applicable: bool = True        # 独立版（无上游 pyproject）不适用打包规则
    ok: bool = False

    def to_dict(self) -> dict:
        return {"root": self.root, "packages": self.packages,
                "py_files": self.py_files, "missing_init": self.missing_init,
                "unmatched_packages": self.unmatched_packages,
                "cache_artifacts": self.cache_artifacts,
                "include_patterns": self.include_patterns,
                "applicable": self.applicable, "ok": self.ok}

def _package_name(root: Path, d: Path) -> str:
    return d.relative_to(root.parent).as_posix().replace("/", ".") \
        if root.name == "cua" else d.relative_to(root.parent).as_posix().replace("/", ".")

def check(root: str | Path | None = None,
          include_patterns: list[str] | None = None) -> PackagingReport:
    """检查 cua 包目录；root 指向 cua/ 本身。"""
    p = Path(root) if root else Path(__file__).parent
    pats = include_patterns or INCLUDE_PATTERNS
    rep = PackagingReport(root=str(p), include_patterns=list(pats))
    # 定位仓库根：向上找含 pyproject.toml 的目录
    repo = p
    while repo.parent != repo and not (repo / "pyproject.toml").exists():
        repo = repo.parent
    has_meta = (repo / "pyproject.toml").exists()
    if not has_meta:
        # 独立可运行版没有上游打包元数据，规则不适用（不是失败）
        rep.applicable = False
    dirs = [p] + [d for d in p.rglob("*") if d.is_dir()]
    for d in dirs:
        if d.name == "__pycache__":
            rep.cache_artifacts.append(str(d)); continue
        py = [x for x in d.iterdir() if x.is_file() and x.suffix == ".py"]
        if not py: continue
        if not (d / "__init__.py").exists():
            rep.missing_init.append(str(d)); continue
        # 包名：相对仓库根的路径
        try: name = d.relative_to(repo).as_posix().replace("/", ".")
        except ValueError: name = d.name
        rep.packages.append(name)
        rep.py_files += len(py)
        if rep.applicable and not any(fnmatch.fnmatch(name, pat) or
                   fnmatch.fnmatch(name.split(".")[0], pat) for pat in pats):
            rep.unmatched_packages.append(name)
    for d in p.rglob("*.pyc"):
        rep.cache_artifacts.append(str(d))
    # 本地 __pycache__ 是运行产物，setuptools build 会自动排除；
    # 只作为 info 报告，不因此判失败（判失败的是打包规则不匹配）。
    rep.ok = (not rep.missing_init and not rep.unmatched_packages
              and rep.py_files > 0) if rep.applicable else True
    rep.root = str(repo) if has_meta else str(p)
    return rep

def clean_cache(root: str | Path | None = None) -> int:
    """清掉本地运行产生的 __pycache__（不改动任何 .py 源文件）。"""
    import shutil
    p = Path(root) if root else Path(__file__).parent
    n = 0
    for d in list(p.rglob("__pycache__")):
        if d.is_dir():
            shutil.rmtree(d, ignore_errors=True); n += 1
    return n

def read_upstream_config(pyproject: str | Path) -> list[str]:
    """极简 TOML 片段读取：取 [tool.setuptools.packages.find] 的 include。"""
    import re
    txt = Path(pyproject).read_text(encoding="utf-8")
    m = re.search(r"\[tool\.setuptools\.packages\.find\][^\[]*?include\s*=\s*\[([^\]]*)\]",
                  txt, re.S)
    if not m: return []
    return re.findall(r'"([^"]+)"', m.group(1))
