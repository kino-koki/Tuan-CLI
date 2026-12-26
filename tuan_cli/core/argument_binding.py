# -*- coding: utf-8 -*-
"""裁决—实参绑定：别只证明"允许了哪个工具"，要证明"允许的是这份参数"。

``grant_dispatch`` 对账的是**工具名**序列（授权决策集合 vs 真实
dispatch 序列），``adjudication_ledger`` 对账的是**阶段**序列，
``DecisionDossier`` 校验的是**链内**因果。但三者都看不到参数内容：
``before_tool(fn_name, fn_args, ctx)`` 裁决的是一份实参，
``_dispatch(fn_name, fn_args, ctx)`` 用的是同一个变量 —— 一旦中间
可变实参被改写（dict 形态、回调注入、并行路径共享对象），"裁决了
什么"与"真的执行了什么"就分叉了，而上面三层证据**依然全部自洽**。
这是 TOCTOU 类缺口，也是 agent harness 里几乎没人做的内容层绑定。

本模块把裁决时的实参压成规范化 digest，并在真实 dispatch 前重算
比对：

- ``canonical_args(fn_args)`` 对 dict / JSON 字符串 / 其它形态做
  语义规范化（dict 按键排序、JSON 字符串解析后同样排序，因此
  ``'{"a":1,"b":2}'`` 与 ``{"b":2,"a":1}`` 同 digest，不误伤主链
  里 str/dict 两种形态）；返回 ``(digest, shape)``；
- ``ArgumentBinder.bind(tool, fn_args, decision_seq)`` 只在
  **放行的决策**上登记一条未消费绑定，写 sha256 链
  (seq/prev/hash/kind/tool/digest/decision_seq/state)；
- ``verify_dispatch(tool, fn_args)`` 按单调消费找该 tool 最近的
  未消费绑定，比对 digest：
  * ``arg_drift`` —— 裁决与执行实参不一致（含具体 tool 与两个 digest）；
  * ``unbound_dispatch`` —— 没有对应放行决策就 dispatch；
  * ``duplicate_consumption`` —— 同一绑定被消费两次；
  * 正常 deny 从未 bind，不会误伤（与 grant_dispatch 的
    ``denied_tools`` 排除互补）；
- ``verify()`` 离线复核链内 + 绑定消费不变量；``digest`` 绑定**真实
  记录序列**（不是只盖 verdict）；``verify_claim()`` 离线重算检查
  随包结论没被事后改写；
- 可选 ``bleed_sink``：违规喂回 ``argument_drift`` 失血，把传感器
  接回制动器；未绑定时保持纯账本。

诚实边界：只做已声明实参的规范化比对，不证明工具内部没读别的
状态、不重新执行工具、不替代安全引擎对命令内容的判定；链是进程内
账本，不落盘、不跨进程。

用法::

    b = ArgumentBinder()
    b.bind("probe", {"command": "safe"}, decision_seq=3)
    v = b.verify_dispatch("probe", {"command": "safe"})
    v.ok, v.violations, v.digest
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from .chain_atomicity import chain_lock, writer_tag

_STATES = ("consistent", "gap")
_KINDS = ("bind", "dispatch_check")
_REMEDIES = {
    "arg_drift": "裁决实参被改写, 必须重新裁决而非执行",
    "unbound_dispatch": "dispatch 前必须有未消费的放行决策绑定",
    "duplicate_consumption": "同一绑定不得消费两次",
}


def _sha(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _normalize(fn_args: Any) -> tuple[Any, str]:
    """语义规范化, 返回 (可哈希规范值, 形态标签)。"""
    if isinstance(fn_args, dict):
        try:
            return json.loads(json.dumps(fn_args, ensure_ascii=False,
                                        sort_keys=True)), "dict"
        except (TypeError, ValueError):
            return str(fn_args), "dict-unserializable"
    if isinstance(fn_args, str):
        s = fn_args.strip()
        try:
            parsed = json.loads(s)
        except (TypeError, ValueError):
            return s, "str-raw"
        if isinstance(parsed, dict):
            return json.loads(json.dumps(parsed, ensure_ascii=False,
                                        sort_keys=True)), "str-json"
        return parsed, "str-json-value"
    if fn_args is None:
        return None, "none"
    if isinstance(fn_args, (list, tuple)):
        try:
            return json.loads(json.dumps(list(fn_args), ensure_ascii=False,
                                        sort_keys=True)), "list"
        except (TypeError, ValueError):
            return str(fn_args), "list-unserializable"
    return str(fn_args), type(fn_args).__name__


def canonical_args(fn_args: Any) -> tuple[str, str]:
    """实参规范化摘要; 同语义不同形态必须同 digest。"""
    value, shape = _normalize(fn_args)
    return _sha({"value": value, "shape_kind": (
        "json" if shape in ("dict", "str-json", "list") else shape)})[:16], shape


@dataclass(frozen=True)
class BindingVerdict:
    ok: bool = False
    state: str = "gap"
    violations: tuple[dict[str, str], ...] = ()
    binds: int = 0
    consumed: int = 0
    digest: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "state": self.state,
                "violations": [dict(x) for x in self.violations],
                "binds": self.binds, "consumed": self.consumed,
                "digest": self.digest,
                "note": "内容层绑定; 不证明工具内部行为"}


class ArgumentBinder:
    """裁决实参 -> 真实 dispatch 实参的单调消费账本。"""

    name = "argument_binding"

    def __init__(self, *, bleed_sink: Any = None) -> None:
        self.chain: list[dict[str, Any]] = []
        self._lock = chain_lock()
        self.bleed_sink = bleed_sink
        self.stats = {"binds": 0, "checks": 0, "violations": 0,
                      "bleeds": 0}
        self.last_verdict: BindingVerdict | None = None

    @property
    def lock(self) -> Any:
        return self._lock

    def _append(self, *, kind: str, tool: str, digest: str,
                decision_seq: int = 0, state: str = "consistent",
                detail: str = "") -> None:
        with self._lock:
            body: dict[str, Any] = {
                "seq": len(self.chain) + 1, "kind": str(kind),
                "tool": str(tool), "digest": str(digest),
                "decision_seq": int(decision_seq), "state": str(state),
                "detail": str(detail)[:160], "writer": writer_tag()}
            prev = str(self.chain[-1]["hash"]) if self.chain else "0" * 64
            body["prev_hash"] = prev
            body["hash"] = _sha({"prev": prev, **{k: v for k, v in
                                                   body.items()
                                                   if k != "prev_hash"}})
            self.chain.append(body)

    def _bleed(self, rules: list[dict[str, str]]) -> None:
        if self.bleed_sink is None or not rules:
            return
        try:
            self.bleed_sink(
                "argument_drift",
                detail=(";".join(x["rule"] + ":" + x["tool"]
                                 for x in rules))[:180])
            self.stats["bleeds"] += 1
        except Exception:  # noqa: BLE001 - 证据层异常不阻断主链
            pass

    def bind(self, tool: str, fn_args: Any, *,
             decision_seq: int = 0) -> str:
        """只登记**放行**决策的实参摘要; 返回 digest。"""
        digest, _shape = canonical_args(fn_args)
        with self._lock:
            self._append(kind="bind", tool=str(tool), digest=digest,
                         decision_seq=decision_seq)
            self.stats["binds"] += 1
        return digest

    def verify_dispatch(self, tool: str, fn_args: Any) -> BindingVerdict:
        """真实 dispatch 前重算比对; 违规可选喂回失血（不改控制流）。"""
        digest, _shape = canonical_args(fn_args)
        problems: list[dict[str, str]] = []
        # v93: "查找未消费 bind -> 落定 dispatch_check" 必须是**单次原子
        # 操作**。v90 只把单条链写入原子化, 但 verify_dispatch 分两步:
        # 多个并行线程读到同一份 bind 快照, 找到同一个 open_binds[0],
        # 都写同一个 decision_seq -> duplicate_consumption 假阳性 ->
        # argument_drift 失血 -> 正常并发会话被无端拉到 degraded。
        # 写入时序变化后稳定复现 (40 个同名 probe 并发只剩 1 次 dispatch)。
        with self._lock:
            self.stats["checks"] += 1
            rs = [dict(x) for x in self.chain]
            # 单调消费: 只找该 tool 尚未被 dispatch_check 消费的 bind
            consumed_seqs = {int(r.get("decision_seq", 0))
                             for r in rs
                             if r.get("kind") == "dispatch_check"}
            open_binds = [r for r in rs
                          if r.get("kind") == "bind"
                          and str(r.get("tool", "")) == str(tool)
                          and int(r.get("decision_seq", 0))
                          not in consumed_seqs]
            matched_seq = 0
            if not open_binds:
                # 该工具是否曾被明确放行过 (bind 过但已消费) -> duplicate
                ever = [r for r in rs
                        if r.get("kind") == "bind"
                        and str(r.get("tool", "")) == str(tool)]
                rule = "duplicate_consumption" if ever else "unbound_dispatch"
                problems.append({"rule": rule, "tool": str(tool),
                                 "digest": digest,
                                 "remedy": "dispatch 前必须有未消费的放行决策绑定"})
            else:
                b = open_binds[0]
                matched_seq = int(b.get("decision_seq", 0))
                if str(b.get("digest", "")) != digest:
                    problems.append({
                        "rule": "arg_drift", "tool": str(tool),
                        "digest": "%s->%s" % (b.get("digest", ""), digest),
                        "remedy": "裁决实参被改写, 必须重新裁决而非执行"})
            state = "consistent" if not problems else "gap"
            self._append(kind="dispatch_check", tool=str(tool),
                         digest=digest, decision_seq=matched_seq,
                         state=state,
                         detail=";".join(x["rule"] for x in problems))
        v = self.verify()
        self.last_verdict = v
        # 本次新出现的违规 (而非历史累计) 才喂回失血, 避免刷屏
        fresh = [x for x in problems
                 if x["rule"] != "duplicate_consumption"]
        if fresh:
            self.stats["violations"] += len(fresh)
            self._bleed(fresh)
        return v

    def verify(self) -> BindingVerdict:
        """离线复核链内 + 绑定消费不变量; digest 绑定真实序列。"""
        prev = "0" * 64
        problems: list[dict[str, str]] = []
        binds = 0
        consumed: set[int] = set()
        with self._lock:
            rs = [dict(x) for x in self.chain]
        for i, r in enumerate(rs):
            if not isinstance(r, dict):
                problems.append({"rule": "non_dict", "tool": "",
                                 "digest": "", "remedy": "重算链"})
                continue
            seq = int(r.get("seq", -1))
            if seq != i + 1:
                problems.append({"rule": "seq_gap", "tool": "",
                                 "digest": "", "remedy": "重算 seq 连续性"})
            if str(r.get("prev_hash", "")) != prev:
                problems.append({"rule": "chain_break", "tool": "",
                                 "digest": "", "remedy": "重算 prev/hash 链"})
            body = {k: v for k, v in r.items() if k not in ("hash",
                                                             "prev_hash")}
            if _sha({"prev": prev, **body}) != str(r.get("hash", "")):
                problems.append({"rule": "hash_mismatch", "tool": "",
                                 "digest": "", "remedy": "离线重算 digest"})
            prev = str(r.get("hash", prev))
            kind = str(r.get("kind", ""))
            if kind not in _KINDS:
                problems.append({"rule": "unknown_kind", "tool": "",
                                 "digest": "", "remedy": "kind 必须在白名单内"})
                continue
            if kind == "bind":
                binds += 1
            else:
                d = int(r.get("decision_seq", 0))
                if d in consumed:
                    problems.append({
                        "rule": "duplicate_consumption",
                        "tool": str(r.get("tool", "")),
                        "digest": "", "remedy": "同一绑定不得消费两次"})
                consumed.add(d)
                # 即时判定必须进离线复核结论, 否则 verify_dispatch 返回的
                # verdict 会全绿 (制动器空转) —— 链内自洽不等于比对通过。
                if str(r.get("state", "")) == "gap":
                    rules = [x for x in str(r.get("detail", "")).split(";")
                             if x]
                    for rule in rules:
                        problems.append({
                            "rule": rule,
                            "tool": str(r.get("tool", "")),
                            "digest": str(r.get("digest", "")),
                            "remedy": _REMEDIES.get(rule, "重新裁决或补齐绑定")})
        uniq: list[dict[str, str]] = []
        seen: set[str] = set()
        for p in problems:
            key = "|".join((p["rule"], p["tool"], p["digest"]))
            if key not in seen:
                seen.add(key)
                uniq.append(p)
        ok = not uniq
        state = "consistent" if ok else "gap"
        seq_rows = [{"seq": int(r.get("seq", 0)),
                     "kind": str(r.get("kind", "")),
                     "tool": str(r.get("tool", "")),
                     "digest": str(r.get("digest", "")),
                     "state": str(r.get("state", ""))}
                    for r in rs if isinstance(r, dict)]
        verdict_body: dict[str, Any] = {
            "ok": ok, "state": state, "violations": uniq,
            "binds": binds, "consumed": len(consumed),
            "seq": seq_rows,
            "head": str(rs[-1].get("hash", ""))[:16] if rs else ""}
        return BindingVerdict(ok, state, tuple(uniq), binds,
                              len(consumed), _sha(verdict_body)[:16])

    def verify_claim(self, claimed: Any) -> dict[str, Any]:
        """离线重算随包结论, 检查没被事后改写。"""
        v = self.verify()
        c = dict(claimed) if isinstance(claimed, dict) else {}
        problems: list[str] = []
        if c.get("digest") != v.digest:
            problems.append("digest mismatch")
        if bool(c.get("ok")) != v.ok:
            problems.append("ok mismatch")
        if list(c.get("violations") or []) != [dict(x) for x in
                                               v.violations]:
            problems.append("violations mismatch")
        return {"ok": not problems, "problems": problems,
                "recomputed": v.to_dict()}

    def report(self) -> dict[str, Any]:
        return {"name": self.name, "stats": dict(self.stats),
                "last": (self.last_verdict.to_dict()
                         if self.last_verdict is not None else None),
                "verify": self.verify().to_dict(),
                "note": "内容层绑定; 不证明工具内部行为, 不重新执行工具"}


def report() -> dict[str, Any]:
    return {"name": "argument_binding", "kinds": list(_KINDS),
            "note": "与 grant_dispatch(工具名)/adjudication(阶段)/"
                    "dossier(链内因果) 互补"}
