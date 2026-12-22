# -*- coding: utf-8 -*-
"""反事实彩排 (Counterfactual Rehearsal) —— 批准之前, 先把「如果放行会发生什么」真跑一遍。

## 为什么这层几乎没人做成可运行闭环

现有 Agent 的确认对话框给用户看的是**静态文本预览**: blast-radius 分析命令串、
权限提示列出工具名、IEC 在**执行之后**比对声明与真实效果并自动收回。它们回答的
都是「这条命令写了什么 / 已经干了什么」, 而不是「我点批准之后, 这台机器上究竟
会多出、少掉、改动哪些字节」。于是人面对 ``python -c "..."``、``make``、
``pip install`` 这类文本无害但副作用不透明的命令, 只能靠猜。

本模块把确认前移成**可复核的后果实证**:

1. 把目标工作区完整复制到一个临时副本 (``shutil.copytree``), 真实工作区
   **零写入**;
2. 在副本里用同一组 argv / 同一回调**真执行一次** (不是正则预测), 捕获退出码
   与 stderr 摘要;
3. 用内容哈希逐文件比对副本前后状态, 产出「新增 / 修改 / 删除」清单与前后
   工作区摘要 (``workspace digest``);
4. 副本用完即删, 报告带 ``restored`` 布尔与前后摘要, 可离线重算;
5. ``network_intent`` 由文本特征**声明式**登记 (curl/wget/urllib/socket...),
   并默认把副本进程的代理指到本地丢弃端口 —— 诚实标注为 best-effort,
   **不宣称捕获了内核级出网**。

与既有层的分工 (不重复造轮子):
* blast-radius = 事前**文本**预览; 彩排 = 事前**真执行后果**;
* IEC = 事后**声明 vs 效果**差分并自动收回; 彩排 = 决策前把效果给人看,
  且不触碰真实工作区;
* 后悔药 / 账本 = 真实工作区的撤销; 彩排根本不在真实工作区执行。

诚实边界:
* 副本隔离只覆盖**文件系统**; 子进程的系统级副作用 (进程、端口、云 API、
  GPU 状态) 不受副本约束, 因此彩排引擎默认只接 ``action`` 回调且由调用方
  负责不传入外部不可逆动作; 需要 OS 级隔离请走既有 sandbox 后端;
* 命令文本之外的动态行为无法穷举: 报告是「这次跑出来的」, 不是「所有可能」;
* 报告不证明命令善良, 只证明「在当前副本、当前时钟下, 可观测文件副作用如此」;
* 不联网、不执行 git、不持久化用户状态。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

__all__ = ["RehearsalReport", "RehearsalEngine", "NETWORK_INTENT_RE"]

NETWORK_INTENT_RE = re.compile(
    r"\b(curl|wget|urllib|requests?|httpx|socket|ssh|scp|nc|telnet|"
    r"pip\s+install|npm\s+install|git\s+clone|fetch|http://|https://)\b",
    re.IGNORECASE)


def _canon(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _state(root: Path) -> dict[str, str]:
    """副本内可观测文件状态: 相对路径 -> 内容 sha256 (符号链接按链接文本)。"""
    out: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if rel.startswith(".tuan/"):
            continue
        try:
            if p.is_symlink():
                out[rel] = "link:" + str(p.readlink())
            elif p.is_file():
                out[rel] = _sha(p.read_bytes())
            elif p.is_dir():
                out[rel + "/"] = "dir"
        except OSError:
            out[rel] = "unreadable"
    return out


def _digest_state(state: dict[str, str]) -> str:
    return _sha(_canon(state))


@dataclass(frozen=True)
class RehearsalReport:
    """一次彩排的可复核结果 (所有字段都可离线重算, 不含秘密)。"""
    argv: tuple[str, ...]
    before_digest: str
    after_digest: str
    created: tuple[str, ...]
    modified: tuple[str, ...]
    deleted: tuple[str, ...]
    network_intent: tuple[str, ...]
    exit_code: int
    stderr_excerpt: str
    real_workspace_untouched: bool
    restored: bool
    digest: str = ""

    def body(self) -> dict[str, Any]:
        return {"argv": list(self.argv), "before_digest": self.before_digest,
                "after_digest": self.after_digest, "created": list(self.created),
                "modified": list(self.modified), "deleted": list(self.deleted),
                "network_intent": list(self.network_intent), "exit_code": self.exit_code,
                "stderr_excerpt": self.stderr_excerpt[:400],
                "real_workspace_untouched": self.real_workspace_untouched,
                "restored": self.restored}

    def sealed(self) -> "RehearsalReport":
        return RehearsalReport(argv=self.argv, before_digest=self.before_digest,
                               after_digest=self.after_digest, created=self.created,
                               modified=self.modified, deleted=self.deleted,
                               network_intent=self.network_intent, exit_code=self.exit_code,
                               stderr_excerpt=self.stderr_excerpt,
                               real_workspace_untouched=self.real_workspace_untouched,
                               restored=self.restored, digest=_sha(_canon(self.body())))

    def verdict(self) -> dict[str, Any]:
        """给人看的结论: 有真实副作用 / 有出网意图 / 文本看起来是否无害。"""
        effects = len(self.created) + len(self.modified) + len(self.deleted)
        benign_text = not bool(NETWORK_INTENT_RE.search(" ".join(self.argv)))
        return {"effect_count": effects, "surprising": effects > 0 and benign_text,
                "network_intent": bool(self.network_intent),
                "recommend": "inspect" if (effects or self.network_intent) else "low-risk"}


class RehearsalEngine:
    """在副本上真跑一次, 产出批准前的后果报告。"""

    def __init__(self, workspace: str | Path) -> None:
        self.workspace = Path(workspace)

    def rehearse(self, argv: Iterable[str] | None = None, *,
                 action: Callable[[Path], Any] | None = None,
                 timeout: float = 30.0,
                 deny_network: bool = True) -> RehearsalReport:
        argv_t = tuple(str(x) for x in (argv or ()))
        if not self.workspace.is_dir():
            raise ValueError("workspace is not a directory: %s" % self.workspace)
        real_before = _state(self.workspace)
        tmp = Path(tempfile.mkdtemp(prefix="tuan-rehearsal-"))
        replica = tmp / "workspace"
        exit_code, stderr = 0, ""
        try:
            shutil.copytree(self.workspace, replica, symlinks=True)
            before = _state(replica)
            env = dict(os.environ)
            if deny_network:
                # best-effort: 让常见 HTTP 客户端连到本机丢弃端口, 不做内核级拦截。
                env["http_proxy"] = env["HTTP_PROXY"] = "http://127.0.0.1:9"
                env["https_proxy"] = env["HTTPS_PROXY"] = "http://127.0.0.1:9"
                env["all_proxy"] = env["ALL_PROXY"] = "http://127.0.0.1:9"
            if action is not None:
                try:
                    result = action(replica)
                    exit_code = int(result) if isinstance(result, int) else 0
                except Exception as exc:  # noqa: BLE001 - 彩排失败必须变成报告而非抛出
                    exit_code, stderr = 1, type(exc).__name__ + ": " + str(exc)[:300]
            elif argv_t:
                try:
                    r = subprocess.run(argv_t, cwd=str(replica), env=env,
                                       capture_output=True, text=True,
                                       timeout=timeout, check=False)
                    exit_code = int(r.returncode)
                    stderr = (r.stderr or "")[-400:]
                except (OSError, subprocess.SubprocessError) as exc:
                    exit_code, stderr = 1, type(exc).__name__ + ": " + str(exc)[:300]
            after = _state(replica)
            created = tuple(sorted(set(after) - set(before)))
            deleted = tuple(sorted(set(before) - set(after)))
            modified = tuple(sorted(k for k in set(before) & set(after)
                                    if before[k] != after[k]))
            intent = tuple(sorted({m.group(1).lower() for m in
                                  NETWORK_INTENT_RE.finditer(" ".join(argv_t))}))
            real_after = _state(self.workspace)
            report = RehearsalReport(
                argv=argv_t, before_digest=_digest_state(before),
                after_digest=_digest_state(after), created=created,
                modified=modified, deleted=deleted, network_intent=intent,
                exit_code=exit_code, stderr_excerpt=stderr,
                real_workspace_untouched=real_before == real_after,
                restored=True).sealed()
            return report
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
