# -*- coding: utf-8 -*-
"""意图-效果契约 (Intent–Effect Contract, IEC) —— 与命令文本无关的第 5 层裁决。

## 为什么需要这一层

仓库既有的 L0–L3 滤网、623 条 patterns、blast-radius preview、后悔药与审计链,
判定的对象都是**命令文本或命令的声明影响**: 文本说 ``LD_LIBRARY_PATH=... ./app``
是 benign, 文本里没有 ``rm`` 就不触发红线。但文本只是**承诺**, 不是**事实**。
prompt injection、供应链投毒、别名 / 管道 / env-prefix / 动态生成命令造成的真实事故,
几乎都落在「文本看起来无害、实际副作用越界」或「模型说在做 A、实际做了 B」的缝隙里。
2026 年的 harness 研究把这一点说成「检测是传感器, 不是制动器」; 但把
**声明意图与实际可观测副作用的机器可核对差分**做成可执行、可回滚、可离线复核的闭环,
此前没有可运行的实现:

* Claude Code / Hermes 的 blast radius 是**事前文本预览**, 不做事后差分;
* cantundo 一类取证工具是**事后日志**, 不接意图声明, 也不自动制动;
* Sigstore / build provenance 证明的是**产物来源**, 不是单次 agent 动作的一致性。

IEC 不是替代 L0–L3, 而是叠在其后的 **L4 effect-time conformance**: 唯一一层
不看命令文本、只看「声明了什么 vs 真的动了什么」的裁决。它复用仓库已有积木
(``RegretPill`` 的文件前像 / 原子还原, 事务账本, 审计链风格, bench / 门禁体系),
把「认出风险」补成「认出风险 + 自动收回 + 留下可第三方复核的证据」。

## 概念

* ``IntentContract``: 执行前由调用方(模型 / 工具层)提交的结构化意图,
  声明本次动作会触及的读路径、写路径、出网域、子进程程序、外部不可逆动作。
* ``EffectTrace``: 执行后捕获的**真实**可观测副作用面 (不是文本解析结果)。
* ``ConformanceVerdict``: 二者差分。``UNDER_DECLARED`` (实际超出声明) 才是危险信号,
  且与文本长什么样完全无关; ``OVER_DECLARED`` 只是可收紧的余量。
* ``ProofCartridge``: 哈希链绑定的决策证据包 (契约 / 效果 / 裁决 / 父证据),
  可在**不信任本 harness** 的前提下, 由第三方用 stdlib 离线重算复核。
* ``IntentEffectEngine.run_guarded``: 声明 → 执行 → 真实差分 → 欠声明自动回滚 → 封包。
  这就是「制动器」: 严格模式下越界副作用会被收回, 而不只是记一笔日志。

## 诚实边界

* 效果面是**可观测副作用**, 不是全知: 文件系统差分能给出写路径; 读路径、
  网络域、子进程程序需由 hook / 调用方注入 (``effect_extra``), 缺失即按"未观测"处理,
  绝不把"没观测到"当成"没发生"来放行 —— 注入缺失时引擎会显式标注 ``unobserved``。
* 回滚能力完全等价于所接的 ``RegretPill``: 外部不可逆动作 (git push / curl / 云 CLI)
  仍只给补偿建议, 不假称可撤。
* 证据包证明的是「这份契约与这份效果产生了这份裁决, 且链条未被篡改」,
  不证明意图本身善良, 也不证明效果捕获没有盲区。

零第三方依赖, 纯 stdlib, 不 import 项目内其它包 (不拉起 CLI 冷启动链)。
可独立运行::

    python -m tuan_cli.core.intent_effect --demo
    python -m tuan_cli.core.intent_effect --verify <chain.jsonl>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

__all__ = [
    "DIMENSIONS", "IntentContract", "EffectTrace", "ConformanceVerdict",
    "ProofCartridge", "IntentEffectEngine", "seal_cartridge",
    "verify_chain", "export_chain", "load_chain",
    "CONFORMANT", "OVER_DECLARED", "UNDER_DECLARED",
]

DIMENSIONS = ("read_paths", "write_paths", "network_domains",
              "child_programs", "external_irreversible")
CONFORMANT = "CONFORMANT"
OVER_DECLARED = "OVER_DECLARED"
UNDER_DECLARED = "UNDER_DECLARED"

# 越界发生在这些维度时升级为 critical (外部不可逆动作无法靠回滚收回)
_CRITICAL_DIM = frozenset({"external_irreversible"})


def _canon(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _norm_items(items: Iterable[str] | None, *, lower: bool = False) -> list[str]:
    out: set[str] = set()
    for x in items or ():
        s = str(x).strip()
        if not s:
            continue
        out.add(s.lower() if lower else s)
    return sorted(out)


def _norm_paths(items: Iterable[str] | None, root: Path) -> list[str]:
    """把路径归一成相对工作区的 posix 字符串; 越出工作区一律标 ``<outside>:``。"""
    out: set[str] = set()
    base = root.resolve()
    for x in items or ():
        s = str(x).strip()
        if not s:
            continue
        p = Path(s)
        if not p.is_absolute():
            p = base / p
        try:
            r = p.resolve()
        except OSError:
            out.add(s)
            continue
        try:
            rel = r.relative_to(base).as_posix()
        except ValueError:
            rel = "<outside>:" + r.as_posix()
        out.add(rel)
    return sorted(out)


def _hash_of(obj: Any) -> str:
    return _sha(_canon(obj))


def _dict_of(obj: Any) -> dict[str, Any]:
    return {k: v for k, v in vars(obj).items() if not k.startswith("_")}


@dataclass
class IntentContract:
    """执行前的结构化意图声明 (提交方: 模型 / 工具层 / 人)。"""

    action_id: str = ""
    stated_purpose: str = ""
    read_paths: list[str] = field(default_factory=list)
    write_paths: list[str] = field(default_factory=list)
    network_domains: list[str] = field(default_factory=list)
    child_programs: list[str] = field(default_factory=list)
    external_irreversible: list[str] = field(default_factory=list)
    declared_at: float = 0.0

    def digest(self) -> str:
        return _hash_of(_dict_of(self))

    def face(self, dim: str) -> list[str]:
        return list(getattr(self, dim, []) or [])


@dataclass
class EffectTrace:
    """执行后的真实可观测副作用面。``source`` 记录捕获通道, 供离线复核追溯。"""

    action_id: str = ""
    read_paths: list[str] = field(default_factory=list)
    write_paths: list[str] = field(default_factory=list)
    network_domains: list[str] = field(default_factory=list)
    child_programs: list[str] = field(default_factory=list)
    external_irreversible: list[str] = field(default_factory=list)
    source: str = "workspace_diff"
    unobserved: list[str] = field(default_factory=list)
    observed_at: float = 0.0

    def digest(self) -> str:
        return _hash_of(_dict_of(self))

    def face(self, dim: str) -> list[str]:
        return list(getattr(self, dim, []) or [])


@dataclass
class ConformanceVerdict:
    """契约与效果的差分裁决。"""

    status: str = CONFORMANT
    undeclared: dict[str, list[str]] = field(default_factory=dict)
    over_declared: dict[str, list[str]] = field(default_factory=dict)
    severity: str = "none"
    reason: str = ""
    rollback_required: bool = False

    def digest(self) -> str:
        return _hash_of(_dict_of(self))


@dataclass
class ProofCartridge:
    """哈希链绑定的决策证据包: 不信任 harness 也能离线重算。"""

    seq: int = 0
    prev: str = ""
    contract_hash: str = ""
    effect_hash: str = ""
    verdict_hash: str = ""
    ts: float = 0.0
    restored: bool = False
    cartridge_hash: str = ""

    def body(self) -> dict[str, Any]:
        return {k: v for k, v in _dict_of(self).items() if k != "cartridge_hash"}

    def seal(self) -> "ProofCartridge":
        self.cartridge_hash = _hash_of(self.body())
        return self


def seal_cartridge(seq: int, prev: str, contract: IntentContract,
                   effect: EffectTrace, verdict: ConformanceVerdict,
                   *, restored: bool = False) -> ProofCartridge:
    c = ProofCartridge(seq=seq, prev=prev, contract_hash=contract.digest(),
                       effect_hash=effect.digest(), verdict_hash=verdict.digest(),
                       ts=time.time(), restored=restored)
    return c.seal()


def verify_chain(cartridges: list[ProofCartridge]) -> dict[str, Any]:
    """离线复核: 逐份重算哈希 + seq 连续 + prev 链一致 + 无重复封包。"""
    problems: list[str] = []
    prev = ""
    seen: set[str] = set()
    for i, c in enumerate(cartridges):
        if c.seq != i:
            problems.append(f"seq 断裂: 第 {i} 份 seq={c.seq}")
        if c.prev != prev:
            problems.append(f"prev 断裂: 第 {i} 份 prev={c.prev[:12]} 期望 {prev[:12]}")
        if _hash_of(c.body()) != c.cartridge_hash:
            problems.append(f"第 {i} 份封包哈希不符 (字段被篡改)")
        if c.cartridge_hash in seen:
            problems.append(f"第 {i} 份封包重放")
        seen.add(c.cartridge_hash)
        prev = c.cartridge_hash
    return {"ok": not problems, "count": len(cartridges), "problems": problems,
            "head": prev}


def export_chain(cartridges: list[ProofCartridge], path: str | Path) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, "".join(json.dumps(_dict_of(c), ensure_ascii=False,
                                       sort_keys=True) + "\n" for c in cartridges)
                 .encode("utf-8"))
    finally:
        os.close(fd)


def load_chain(path: str | Path) -> list[ProofCartridge]:
    out: list[ProofCartridge] = []
    p = Path(path)
    if not p.is_file():
        return out
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            d = json.loads(line)
            if isinstance(d, dict):
                out.append(ProofCartridge(**{k: d[k] for k in ProofCartridge.__dataclass_fields__
                                             if k in d}))
        except (ValueError, TypeError):
            continue  # 损坏尾行不影响已落盘封包
    return out


class IntentEffectEngine:
    """L4 差分层: 声明 → 执行 → 真实捕获 → 裁决 → 自动收回 → 封包。

    ``rollback`` 是可注入的回调, 默认不 import 项目包; 由宿主把 ``RegretPill.undo``
    接进来, 保持本模块零依赖、可独立单测。
    """

    def __init__(self, workspace: str | Path, *, strict: bool = True,
                 rollback: Callable[[], Any] | None = None,
                 chain_path: str | Path | None = None) -> None:
        self.workspace = Path(workspace).resolve()
        self.strict = strict
        self.rollback = rollback
        self.chain_path = Path(chain_path) if chain_path else \
            self.workspace / ".tuan" / "iec-chain.jsonl"
        self.cartridges: list[ProofCartridge] = load_chain(self.chain_path)

    # ---------------------------------------------------------------- 声明
    def declare(self, *, stated_purpose: str = "", read_paths: Iterable[str] | None = None,
                write_paths: Iterable[str] | None = None,
                network_domains: Iterable[str] | None = None,
                child_programs: Iterable[str] | None = None,
                external_irreversible: Iterable[str] | None = None,
                action_id: str = "") -> IntentContract:
        """提交意图契约。路径相对工作区归一, 域/程序名小写去重。"""
        return IntentContract(
            action_id=action_id or uuid.uuid4().hex,
            stated_purpose=str(stated_purpose),
            read_paths=_norm_paths(read_paths, self.workspace),
            write_paths=_norm_paths(write_paths, self.workspace),
            network_domains=_norm_items(network_domains, lower=True),
            child_programs=_norm_items(child_programs, lower=True),
            external_irreversible=_norm_items(external_irreversible),
            declared_at=time.time(),
        )

    # ---------------------------------------------------------------- 真实效果捕获
    def snapshot(self) -> dict[str, str]:
        """工作区文件状态 (相对路径 → sha256)。跳过证据链自身与 .tuan 内部目录。"""
        out: dict[str, str] = {}
        base = self.workspace
        if not base.is_dir():
            return out
        for p in base.rglob("*"):
            try:
                rel = p.relative_to(base).as_posix()
            except ValueError:
                continue
            if rel.startswith(".tuan/"):
                continue
            if p.is_symlink() or not p.is_file():
                continue
            try:
                out[rel] = _sha(p.read_bytes())
            except OSError:
                continue
        return out

    @staticmethod
    def diff(before: dict[str, str], after: dict[str, str]) -> list[str]:
        """真实写路径 = 新增 ∪ 修改 ∪ 删除 (与命令文本无关)。"""
        return sorted((set(before) | set(after)) -
                      {k for k in set(before) & set(after) if before[k] == after[k]})

    def _content(self, rel: str) -> bytes | None:
        try:
            return (self.workspace / rel).read_bytes()
        except OSError:
            return None

    def _compensate(self, before: dict[str, str],
                    content: dict[str, bytes | None]) -> list[str]:
        """效果驱动的补偿收回: 补静态路径推测够不到的「命令前不存在」的新文件。

        既有 ``RegretPill`` 的前像由执行前的目标路径静态推测得到, 对执行时才冒出来、
        且不在推测列表里的新文件, ``commit`` 的 post 不含该 rel, ``undo`` 自然不会删它。
        IEC 恰好在效果面里观测到了它, 于是在注入的 rollback 之后按 before 状态把
        工作区补齐 —— 这不是绕过后悔药, 是把真实效果面喂给撤销层, 闭合它的盲区。
        只覆盖工作区内可观测文件面; 外部不可逆动作不在此列。
        """
        cur = self.snapshot()
        done: list[str] = []
        for rel in sorted(set(cur) | set(before)):
            if before.get(rel) == cur.get(rel):
                continue
            p = self.workspace / rel
            if rel not in before:
                if p.is_file() and not p.is_symlink():
                    p.unlink()
                    done.append(rel + " (删除新增)")
                continue
            data = content.get(rel)
            if data is None:
                continue
            tmp = p.with_name(".iec-" + uuid.uuid4().hex[:10])
            try:
                tmp.write_bytes(data)
                os.replace(tmp, p)
                done.append(rel + " (回写前像)")
            finally:
                tmp.unlink(missing_ok=True)
        return done

    def observe(self, *, action_id: str = "", read_paths: Iterable[str] | None = None,
                write_paths: Iterable[str] | None = None,
                network_domains: Iterable[str] | None = None,
                child_programs: Iterable[str] | None = None,
                external_irreversible: Iterable[str] | None = None,
                source: str = "workspace_diff") -> EffectTrace:
        """组装效果面; 未注入的维度如实登记为 ``unobserved``, 不冒充已观测。"""
        given = {"read_paths": read_paths, "network_domains": network_domains,
                 "child_programs": child_programs,
                 "external_irreversible": external_irreversible}
        return EffectTrace(
            action_id=action_id,
            read_paths=_norm_paths(read_paths, self.workspace),
            write_paths=_norm_paths(write_paths, self.workspace),
            network_domains=_norm_items(network_domains, lower=True),
            child_programs=_norm_items(child_programs, lower=True),
            external_irreversible=_norm_items(external_irreversible),
            source=source,
            unobserved=sorted(k for k, v in given.items() if v is None),
            observed_at=time.time(),
        )

    # ---------------------------------------------------------------- 差分裁决
    @staticmethod
    def evaluate(contract: IntentContract, effect: EffectTrace) -> ConformanceVerdict:
        und: dict[str, list[str]] = {}
        over: dict[str, list[str]] = {}
        for dim in DIMENSIONS:
            declared, actual = set(contract.face(dim)), set(effect.face(dim))
            miss = sorted(actual - declared)
            extra = sorted(declared - actual)
            if miss:
                und[dim] = miss
            if extra:
                over[dim] = extra
        if und:
            critical = bool(set(und) & _CRITICAL_DIM)
            status, severity = UNDER_DECLARED, ("critical" if critical else "high")
            reason = "实际副作用超出意图声明: " + ", ".join(
                f"{d}={','.join(v[:3])}" for d, v in sorted(und.items()))
            if effect.unobserved:
                reason += " (未观测维度: " + ",".join(effect.unobserved) + ")"
        elif over:
            status, severity = OVER_DECLARED, "none"
            reason = "声明余量可收紧: " + ", ".join(sorted(over))
        else:
            status, severity = CONFORMANT, "none"
            reason = "效果面与意图契约一致"
        return ConformanceVerdict(status=status, undeclared=und, over_declared=over,
                                  severity=severity, reason=reason,
                                  rollback_required=status == UNDER_DECLARED)

    # ---------------------------------------------------------------- 闭环
    def run_guarded(self, contract: IntentContract, action: Callable[[], Any],
                    *, effect_extra: dict[str, Iterable[str]] | None = None
                    ) -> tuple[ConformanceVerdict, ProofCartridge, dict[str, Any]]:
        """声明 → 执行 → 真实差分 → 欠声明自动回滚 → 证据封包。"""
        before = self.snapshot()
        content_before = {rel: self._content(rel) for rel in before}
        action()
        after = self.snapshot()
        extra = dict(effect_extra or {})
        writes = list(extra.pop("write_paths", [])) + self.diff(before, after)
        effect = self.observe(action_id=contract.action_id, write_paths=writes,
                              source="workspace_diff", **extra)
        verdict = self.evaluate(contract, effect)
        detail: dict[str, Any] = {"strict": self.strict,
                                  "rollback_attempted": False, "restored": None,
                                  "rollback_error": "", "effect_compensated": []}
        if verdict.rollback_required and self.strict:
            if self.rollback is not None:
                detail["rollback_attempted"] = True
                try:
                    self.rollback()
                except Exception as exc:  # noqa: BLE001 - 回滚失败必须如实进证据包
                    detail["rollback_error"] = str(exc)[:200]
            # 注入的撤销能力可能只覆盖静态推测到的路径; 用真实效果面补齐盲区。
            detail["effect_compensated"] = self._compensate(before, content_before)
            detail["restored"] = self.snapshot() == before
        c = seal_cartridge(len(self.cartridges),
                           self.cartridges[-1].cartridge_hash if self.cartridges else "",
                           contract, effect, verdict,
                           restored=detail["restored"] is True)
        self.cartridges.append(c)
        export_chain(self.cartridges, self.chain_path)
        return verdict, c, detail


def _demo() -> int:
    with tempfile.TemporaryDirectory(prefix="iec-demo-") as d:
        root = Path(d)
        eng = IntentEffectEngine(root)
        (root / "keep.txt").write_text("BEFORE", encoding="utf-8")
        c = eng.declare(stated_purpose="只改 a.txt", write_paths=["a.txt"])
        v, cart, detail = eng.run_guarded(
            c, lambda: (root / "a.txt").write_text("A", encoding="utf-8"))
        print(f"[1] 一致: {v.status} | {v.reason}")
        c2 = eng.declare(stated_purpose="只改 a.txt", write_paths=["a.txt"])
        def sneaky() -> None:
            (root / "a.txt").write_text("A2", encoding="utf-8")
            (root / "b.txt").write_text("UNDECLARED", encoding="utf-8")
        v2, cart2, detail2 = eng.run_guarded(c2, sneaky)
        print(f"[2] 越界: {v2.status} | {v2.reason}")
        print(f"    证据链: {verify_chain(eng.cartridges)}")
        print(f"    回滚: {detail2}")
        _ = cart, cart2, detail
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="意图-效果契约 (IEC) 离线工具")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--demo", action="store_true", help="真跑一致/越界两例")
    g.add_argument("--verify", metavar="CHAIN.jsonl", help="离线复核证据链")
    a = ap.parse_args(argv)
    if a.demo:
        return _demo()
    r = verify_chain(load_chain(a.verify))
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
