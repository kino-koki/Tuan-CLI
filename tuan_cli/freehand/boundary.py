# -*- coding: utf-8 -*-
"""分界线测量: 把论文未决问题从上一步的「协议」推到「可执行 + 可判红」。

上一步 thickness.boundary_protocol() 只定义了该怎么做, 状态是
「协议已定义, 真实分界线测量未执行」。本模块落地 runner 与存档格式:

  B1 固定模型与任务集, 只切换 harness 厚度 (thin/standard/scaffolded)
  B2 每任务 3-5 次, 报 pass@1 / 方差 / 单任务成本 / 归一化耗时
  B3 外部语料优先 (bench/external_corpus.py::load_cases), 缺失如实 unavailable
  B4 存档带 platform 字段; 未跑的平台标 not_run, **不伪造三平台数字**
  B5 判红门禁: 单平台自评 / 只用自造样本 / 无 platform / 无方差 => refused
  B6 注入式 executor: 不绑定任何模型/API, 离线可复现;
     默认 stub 只在「框架自检」模式产生确定性样本, 存档如实标
     evidence_kind="deterministic-stub", 绝不冒充模型实测结论

诚实边界: 本模块交付的是**测量装置与存档格式**, 不是「Tuan 的分界线在哪」。
真实结论需要接真模型 + 外部任务集 + 三平台各跑一遍。
"""
from __future__ import annotations

import json
import os
import platform as _platform
import statistics
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from .thickness import THICKNESS, TIERS

ARCHIVE_VERSION = "boundary-archive-p0-1"
THICKNESS_TIERS = tuple(v["tier"] for v in THICKNESS.values())  # thin/standard/scaffolded
REQUIRED_PLATFORMS = ("linux", "darwin", "win32")


def _current_platform() -> str:
    p = _platform.system().lower()
    if p.startswith("win"):
        return "win32"
    if p == "darwin":
        return "darwin"
    return "linux"


def load_external_corpus(path: str | None = None,
                         cases_path: str | None = None) -> dict[str, Any]:
    """B3: 优先加载真实外部语料; 不可用如实说明, 不静默改用自造样本。

    「接口存在」不等于「语料已加载」: available 只在真的拿到 cases 时为 True,
    否则门禁会照样判红(避免用空语料冒充外部证据)。
    """
    cand = path or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))), "bench", "external_corpus.py")
    if not os.path.exists(cand):
        return {"available": False, "loader_present": False,
                "reason": "bench/external_corpus.py 不可用",
                "path": cand, "cases": []}
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("_fh_external_corpus", cand)
        if spec is None or spec.loader is None:
            return {"available": False, "loader_present": False,
                    "reason": "外部语料模块无法解析", "path": cand, "cases": []}
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        loader = getattr(mod, "load_cases", None)
        if loader is None:
            return {"available": False, "loader_present": False,
                    "reason": "无 load_cases 接口", "cases": []}
        if not cases_path or not os.path.exists(cases_path):
            return {"available": False, "loader_present": True,
                    "reason": "load_cases 接口存在, 但未提供语料文件(不伪造样本)",
                    "path": cand, "cases": [], "loader": "load_cases"}
        from pathlib import Path
        cases = loader(Path(cases_path))
        return {"available": bool(cases), "loader_present": True,
                "reason": "已加载外部语料" if cases else "语料文件为空",
                "path": cases_path, "cases": list(cases), "loader": "load_cases"}
    except Exception as exc:
        return {"available": False, "loader_present": True,
                "reason": "%s: %s" % (type(exc).__name__, exc), "cases": []}


@dataclass
class TaskCase:
    id: str
    kind: str                     # "external" | "deterministic-stub"
    prompt: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "prompt": self.prompt[:120]}


@dataclass
class RunResult:
    task_id: str
    thickness: str
    run: int
    passed: bool
    cost_usd: float
    elapsed_min: float
    evidence_kind: str

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items()}


@dataclass
class Archive:
    """机器可读存档, 带 platform 字段与证据类型。"""
    version: str = ARCHIVE_VERSION
    model: str = ""
    task_set: str = ""
    platform: str = ""
    evidence_kind: str = "deterministic-stub"
    runs_per_task: int = 3
    thickness: tuple[str, ...] = THICKNESS_TIERS
    tasks: list[dict[str, Any]] = field(default_factory=list)
    results: list[dict[str, Any]] = field(default_factory=list)
    aggregates: dict[str, dict[str, float]] = field(default_factory=dict)
    external_corpus: dict[str, Any] = field(default_factory=dict)
    created: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {"version": self.version, "model": self.model,
                "task_set": self.task_set, "platform": self.platform,
                "evidence_kind": self.evidence_kind,
                "runs_per_task": self.runs_per_task,
                "thickness": list(self.thickness), "tasks": self.tasks,
                "results": self.results, "aggregates": self.aggregates,
                "external_corpus": self.external_corpus,
                "platforms_verified": [self.platform],
                "platforms_not_run": [p for p in REQUIRED_PLATFORMS if p != self.platform],
                "conclusion": "无: 本存档只是装置自检/框架输出, 不构成模型能力分界线",
                "created": self.created}

    def write(self, path: str) -> str:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)
        return path


class BoundaryGate:
    """B5: 判红门禁 —— 不合格的测量请求直接 refused。"""

    def check(self, archive: dict[str, Any],
              archive_platforms: Iterable[str] = ()) -> dict[str, Any]:
        reasons: list[str] = []
        if not archive.get("platform"):
            reasons.append("缺 platform 字段")
        if archive.get("evidence_kind") == "deterministic-stub":
            reasons.append("仅确定性 stub, 不能作为模型实测结论")
        if not archive.get("external_corpus", {}).get("available"):
            reasons.append("外部语料不可用(不得只跑自造样本)")
        if archive.get("runs_per_task", 0) < 3:
            reasons.append("每任务不足 3 次")
        for tier, agg in (archive.get("aggregates") or {}).items():
            if "variance" not in agg:
                reasons.append("%s 缺方差" % tier)
        # v69: 缺 platform 时旧写法把 None 塞进平台集合凑数, 既是不诚实形状
        # 也是 mypy 的 list-item 报错源; 只收 str, 缺字段如实按"平台不齐"判红。
        raw_platforms: list[Any] = list(archive_platforms or [])
        if not raw_platforms:
            raw_platforms = [archive.get("platform")]
        plats = {p for p in raw_platforms if isinstance(p, str) and p}
        if len(plats) < 3:
            reasons.append("三平台存档不齐(单平台自评不能下结论)")
        return {"ok": not reasons, "refused": bool(reasons),
                "reasons": reasons, "required_platforms": list(REQUIRED_PLATFORMS)}


class BoundaryRunner:
    """B1-B6 的可执行测量装置。"""

    def __init__(self, model: str = "declared-frontier",
                 task_set: str = "offline-selftest",
                 runs_per_task: int = 3,
                 executor: Callable[[str, str, int], dict[str, Any]] | None = None,
                 corpus_path: str | None = None,
                 cases_path: str | None = None) -> None:
        self.model, self.task_set = model, task_set
        self.runs_per_task = max(3, min(5, int(runs_per_task)))
        self.executor = executor or self._stub_executor
        self.corpus = load_external_corpus(corpus_path, cases_path)
        self.platform = _current_platform()
        self.gate = BoundaryGate()
        self.archives: list[Archive] = []

    @staticmethod
    def _stub_executor(task: str, thickness: str, run: int) -> dict[str, Any]:
        """确定性 stub: 让 runner 本身可离线复现, **不是模型能力数据**。

        厚度越厚 -> 工具与静态前缀越多 -> 成本与耗时单调上升;
        通过与否只按 (task, run) 的确定性哈希, 与厚度无隐含优越关系,
        避免把「thin 更好」偷偷写进装置。
        """
        import hashlib
        seed = int(hashlib.sha256(("%s|%d" % (task, run)).encode()).hexdigest()[:8], 16)
        passed = (seed % 100) < 62
        spec = next(v for v in THICKNESS.values() if v["tier"] == thickness)
        return {"passed": passed,
                "cost_usd": round(0.4 + spec["model_tools"] * 0.02 + (seed % 7) * 0.001, 4),
                "elapsed_min": round(1.0 + spec["prompt_words"] / 1000.0, 3),
                "evidence_kind": "deterministic-stub"}

    def tasks(self, n: int = 6) -> list[TaskCase]:
        ext = self.corpus.get("cases") or []
        if ext:
            return [TaskCase(str(c.get("id", i)), "external",
                             str(c.get("prompt", ""))) for i, c in enumerate(ext[:n])]
        return [TaskCase("stub-%02d" % i, "deterministic-stub",
                         "离线装置自检任务 %d" % i) for i in range(n)]

    def run(self, n_tasks: int = 6) -> Archive:
        a = Archive(model=self.model, task_set=self.task_set,
                    platform=self.platform, runs_per_task=self.runs_per_task,
                    external_corpus={k: v for k, v in self.corpus.items()
                                     if k != "loader"})
        cases = self.tasks(n_tasks)
        a.tasks = [c.to_dict() for c in cases]
        a.evidence_kind = cases[0].kind if cases else "deterministic-stub"
        for tier in THICKNESS_TIERS:
            bucket: list[RunResult] = []
            for c in cases:
                for r in range(1, self.runs_per_task + 1):
                    out = self.executor(c.id, tier, r)
                    rr = RunResult(c.id, tier, r, bool(out.get("passed")),
                                   float(out.get("cost_usd", 0)),
                                   float(out.get("elapsed_min", 0)),
                                   str(out.get("evidence_kind", a.evidence_kind)))
                    bucket.append(rr)
                    a.results.append(rr.to_dict())
            passes = [1.0 if x.passed else 0.0 for x in bucket]
            costs = [x.cost_usd for x in bucket]
            times = [x.elapsed_min for x in bucket]
            a.aggregates[tier] = {
                "pass@1": round(statistics.fmean(passes), 4) if passes else 0.0,
                "variance": round(statistics.pvariance(passes), 6) if len(passes) > 1 else 0.0,
                "mean_cost_usd": round(statistics.fmean(costs), 4) if costs else 0.0,
                "mean_elapsed_min": round(statistics.fmean(times), 3) if times else 0.0,
                "runs": len(bucket),
            }
        self.archives.append(a)
        return a

    def verdict(self, archive: Archive | None = None) -> dict[str, Any]:
        a = archive or (self.archives[-1] if self.archives else self.run())
        g = self.gate.check(a.to_dict(), [a.platform])
        return {"gate": g, "archive": a.to_dict(),
                "status": "装置自检通过, 真实分界线未测量",
                "next": ["接真模型与 bench/external_corpus 语料",
                         "linux/darwin/win32 各跑一份带 platform 的存档",
                         "公开 模型×任务×厚度 结果矩阵再下结论"]}

    def doctor(self) -> dict[str, Any]:
        a = self.archives[-1] if self.archives else None
        return {"archive_version": ARCHIVE_VERSION,
                "model": self.model, "task_set": self.task_set,
                "platform": self.platform, "runs_per_task": self.runs_per_task,
                "thickness": list(THICKNESS_TIERS),
                "external_corpus": self.corpus,
                "archives": len(self.archives),
                "aggregate_preview": a.aggregates if a else {},
                "gate": self.gate.check(a.to_dict(), [a.platform]) if a else
                        {"ok": False, "reasons": ["未跑"]},
                "design": ["固定模型与任务集", "只切厚度", "3-5 次",
                           "pass@1/方差/成本/耗时", "platform 字段", "外部语料"],
                "honest": "测量装置与存档格式已可执行; 三平台真实测量与分界线结论仍未做"}
