"""六边形融合矩阵：Hermes / OpenCode / Codex 最新版 → 六个能力面。

用法::

    from tuan_cli.parity_hexagon import matrix
    matrix.report()       # 完整可核验报告
    matrix.validate()     # 空列表 = 自洽
    matrix.summary()["fully_hexagonal"]

CLI: ``tuan hexagon [--json] [--probes]``。
"""
from __future__ import annotations

from . import catalog, matrix, probes, upstream

__all__ = ["catalog", "matrix", "probes", "upstream"]
