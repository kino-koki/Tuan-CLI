"""后悔药 (RegretPill) —— 比 git 更轻量的「命令级还原」工具。

与 git / 现有 MutationLedger 的分工:

* git          = 意图快照, DAG 分支合并, packfile, 需要用户主动 commit;
* MutationLedger = 结构化写工具的 best-effort diff 反向变换, 200 条窗口,
  **shell 副作用不可撤**;
* 后悔药      = 操作流水: 每条 shell 命令跑之前对纳管路径做**前像快照**,
  跑完记一条线性链, 撤销 = 原子还原前像 (O(受影响文件), 与仓库大小无关)。

诚实边界 (不吹牛):
* 能还原的是**本机文件系统副作用**: 改写、删除、新增、整目录;
* 还原不了的 (``EXTERNALLY_IRREVERSIBLE``): 命令已发出的网络/云/邮件/
  转账副作用 —— 后果发生在别人的服务器上, 本机回滚物理上救不了;
  只给**补偿建议**, 补偿 ≠ 回滚, 不混为一谈;
* 文件系统一致 ≠ 系统一致: 命令可能已经把结果喂给下一条命令或写进数据库,
  文件回到过去不代表逻辑状态回去;
* 没有 staging / index / DAG / packfile; 线性链 + 内容寻址 blob + 检查点;
* 滑动窗口之外的记录会变成 ``evicted`` (不可撤), 不假装永久留;
* 以管理员/root 运行时不额外提供保证 (与其余强制层同一前提)。

存储布局 ``<workspace>/.tuan/regret/``::

    journal.jsonl      append-only 线性操作链 (崩溃可续, 不含正文)
    blobs/<sha256>     前像内容寻址去重, 按保留窗口回收
    checkpoints/<id>   检查点摘要 (截断重放链, 兜完整性)

纯 stdlib, 不联网, 不执行子进程, 不 import 整个包。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

# ---------------------------------------------------------------------------
# 不可逆副作用分类: 执行前就标记, 别等撤不了才说
# ---------------------------------------------------------------------------
_IRREVERSIBLE: tuple[tuple[str, str], ...] = (
    # git push 的合法写法变体 (全局选项 / -C 换目录 / git lfs push) 也必须标:
    # 首页对外宣称 "git push ... tagged EXTERNALLY_IRREVERSIBLE", 旧正则只认
    # 动词紧跟 git 的形态, `git -c x push` / `git -C /repo push` 全部漏标。
    (r"\bgit\s+(?:(?:-[cC]\s+\S+|--[\w-]+(?:=\S+)?|lfs)\s+)*push\b",
     "git revert <sha> 后再 push (生成补偿提交, 不是回滚远端历史)"),
    (r"\b(?:curl|wget)\b", "远端已收到请求; 如有幂等键可重放取消, 否则联系服务方"),
    (r"\b(?:aws|gcloud|az|gh|kubectl|terraform|ansible)\b",
     "云资源/集群变更已生效; 按对应 CLI 生成反向脚本重建或删除"),
    # P0-104: registry 所有权 / 远端 URL 变更同样是外部副作用,
    # 本地 /undo 无法还原, 只能给补偿建议。
    (r"\b(?:gem|cargo|npm)\s+owner\s+--(?:add|remove)\b|"
     r"\bgit\s+remote\s+set-url\b",
     "远端所有权/remote URL 已变更; 需显式改回, /undo 不覆盖远端状态"),
    # P0-84: yank / 撤回发布同样是远端不可撤回副作用。
    (r"\b(?:cargo|gem)\s+yank\b|\bpnpm\s+unpublish\b",
     "已 yank 的版本不可真正撤回; 需联系 registry 或发新版本覆盖"),
    # P0-56: 其它语言/包管理器的发布命令同样是远端不可撤回副作用。
    (r"\b(?:pnpm|yarn|uv|poetry|bundle)\s+publish\b|\bgem\s+push\b",
     "已发布制品不可撤回; 只能发新版本并标记旧版 yanked/deprecated"),
    # P0-34: registry 元数据变更 / 撤回发布同样是远端不可撤回副作用。
    (r"\bnpm\s+(?:dist-tag|deprecate|unpublish|access|owner|star|unstar)\b",
     "远端 registry 元数据/发布状态已变更; 需联系 registry 或发新版本覆盖"),
    (r"\bhelm\s+(?:uninstall|delete|rollback)\b",
     "集群 release 已变更; 用反向 helm 操作补偿, 本机回滚覆盖不到"),
    (r"\bgh\s+(?:repo|release|secret|variable)\s+(?:delete|create|edit|set)\b",
     "远端 GitHub 资源已变更; 需登录控制台反向操作"),
    (r"\b(?:npm|pypi|twine|pip)\s+(?:publish|upload)\b",
     "已发布制品不可撤回; 只能发新版本并标记旧版 yanked/deprecated"),
    # 云/集群/制品 CLI 的另一批常见形态: 旧表只列 aws|gcloud|az|gh|kubectl|
    # terraform|ansible, gsutil / docker push / helm upgrade / 部署平台 / 语言包
    # 发布器全部漏标 (审计 P0-22)。只匹配这些 CLI 的外部副作用动词,
    # `cargo build` / `docker run` 等本地形态不误标。
    (r"\b(?:gsutil|docker|podman|helm|firebase|netlify|heroku|poetry|cargo|vercel)\s+"
     r"(?:[^\n;|&]*?\s)?(?:push|publish|deploy|upgrade|upload|rm|cp)\b",
     "远端制品/资源变更已生效; 按对应 CLI 生成反向脚本, 本机回滚覆盖不到"),
    # P0-116/117: 平台 CLI 的 destroy/delete/:deploy 形态。已有那组规则
    # 只认空白分隔的 push/publish/deploy/rm/cp, `heroku apps:destroy`、
    # `netlify sites:delete`、`firebase hosting:channel:deploy` 全漏标。
    (r"\b(?:heroku|doctl|netlify|firebase|vercel|render|railway|fly|wrangler)\b"
     r"[^\n;|&]*?(?:destroy|delete|remove|deploy)\b",
     "远端资源/部署已变更或销毁; 需登录控制台重建或回滚, /undo 不覆盖远端状态"),
    # P0-129: 另一批部署平台 CLI 的 publish/deploy/up 形态。
    (r"\b(?:wrangler|kamal|cap|now|railway)\b[^\n;|&]*?"
     r"\b(?:publish|deploy|up|--prod)\b",
     "远端部署已生效; 需登录控制台回滚到上一版本, /undo 不覆盖远端状态"),
    # P0-140: 又一批部署/发布/同步 CLI。已有平台规则按空白分隔动词,
    # 冒号/子命令形态 (expo publish / eas submit / fastlane deliver /
    # doctl apps create-deployment) 与文件同步 CLI 全漏标。
    (r"\b(?:surge|expo|eas|fastlane|lftp|rclone|s3cmd|doctl)\b"
     r"[^\n;|&]*?(?:\b(?:publish|submit|deliver|put|copy|sync|move|"
     r"create-deployment)\b|--domain\b)",
     "远端制品/资源已变更或同步; 需登录控制台反向操作, /undo 不覆盖远端状态"),
    # P0-141: now --prod 是 vercel 前身的同款部署形态。
    # P0-156: IaC / 发布链 CLI 的外部副作用动词。
    (r"\b(?:cdk|pulumi|serverless|sls)\b[^\n;|&]*?"
     r"\b(?:deploy|destroy|up|remove|down)\b",
     "云资源/服务端部署已生效; 需按对应 CLI 生成反向脚本, 本机回滚覆盖不到"),
    (r"\bmake\s+deploy\b|\bbundle\s+exec\s+rake\s+release\b",
     "远端发布/部署已生效; /undo 不覆盖远端状态"),
    # P0-168/169: 远端状态切换与 SaaS 控制台删除类动词。
    (r"\b(?:heroku|sentry|stripe|grafana|datadog)\b[^\n;|&]*?"
     r"\b(?:maintenance:on|maintenance:off|delete|remove|purge|revoke|"
     r"disable|destroy|archive)\b",
     "远端服务状态已变更; 需登录控制台反向操作, /undo 不覆盖远端状态"),
    # P0-181: 平台环境变量/配置删除也是远端副作用, 本机 /undo 覆盖不到。
    (r"\b(?:netlify|vercel|heroku|render|fly|railway|wrangler|firebase)\b"
     r"[^\n;|&]*?\b(?:env:unset|env:rm|config:unset|config:rm)\b",
     "远端环境变量/配置已变更; 需登录控制台恢复, /undo 不覆盖远端状态"),
    (r"\bnow\s+--prod\b",
     "部署平台已发布; 需登录控制台回滚到上一版本"),
    (r"\bvercel\s+(?:--prod|--yes)\b",
     "部署平台已发布; 需登录控制台回滚到上一版本"),
    (r"\b(?:scp|rsync|ssh|ftp|sftp)\b", "远端已写入; 需登录远端手动还原"),
    (r"\b(?:sendmail|mail|msmtp|curl\s+.*mail)\b", "邮件已投递, 不可撤回"),
    (r"\brm\s+-[a-z]*r[a-z]*f?\s+/", "系统盘删除可能触及纳管根之外, 本机快照覆盖不到"),
    (r"(?:\|\s*(?:sh|bash)|curl\s+[^\n]*\|\s*sh)", "管道脚本副作用不可静态枚举, 仅文件面前像可还原"),
)
_COMPENSATION_NOTE = "补偿动作 ≠ 回滚；执行前请先读这条命令的不可逆分类"

# 纳管根内一律不快照的自产目录 (避免自我递归)
_SELF_DIR = ".tuan/regret"


@dataclass
class Checkpoint:
    """一次「命令前」前像快照。"""

    id: str
    ts: float
    command: str
    turn_id: str = ""
    provenance: str = ""
    files: dict[str, str] = field(default_factory=dict)          # rel -> pre sha256 ('' = 不存在)
    blobs: dict[str, str] = field(default_factory=dict)          # sha256 -> blob 路径
    irreversible: list[str] = field(default_factory=list)        # 命中的不可逆原因
    compensations: list[str] = field(default_factory=list)
    enforced: str = "fs_snapshot"

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.ts)),
            "command": self.command[:120],
            "turn_id": self.turn_id,
            "provenance": self.provenance,
            "files": len(self.files),
            "irreversible": self.irreversible,
            "compensations": self.compensations,
            "enforced": self.enforced,
        }


class RegretError(Exception):
    """还原失败 (漂移 / 窗口外 / 路径逃逸 / 后端不可用)。"""


def classify(command: str) -> tuple[list[str], list[str]]:
    """静态分类外部不可逆副作用。返回 (原因, 补偿建议)。"""
    reasons: list[str] = []
    comps: list[str] = []
    for pat, advice in _IRREVERSIBLE:
        if re.search(pat, command, re.IGNORECASE):
            reasons.append(pat)
            comps.append(advice)
    return reasons, comps


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hash_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class RegretPill:
    """后悔药引擎 (每工作区一份)。线程安全, 崩溃安全。"""

    def __init__(self, workspace: str | Path, config: Any = None,
                 max_records: int = 500) -> None:
        self.workspace = Path(workspace).resolve()
        self.root = self.workspace / ".tuan" / "regret"
        self.blobs = self.root / "blobs"
        self.checkpoints = self.root / "checkpoints"
        for d in (self.root, self.blobs, self.checkpoints):
            d.mkdir(parents=True, exist_ok=True)
        self.journal = self.root / "journal.jsonl"
        self._lock = threading.RLock()
        if config is not None:
            try:
                max_records = int(config.get("regret.max_records", max_records))
            except (TypeError, ValueError, AttributeError, KeyError):
                max_records = 500   # 配置读取失败按默认窗口, 不影响还原面
        self.max_records = max(1, int(max_records))

    # ------------------------------------------------------------------ 路径
    def _rel(self, p: Path) -> str:
        try:
            r = p.resolve().relative_to(self.workspace)
        except ValueError as exc:
            raise RegretError("路径逃逸纳管根: %s" % p) from exc
        return r.as_posix()

    def _safe_target(self, rel: str) -> Path:
        if not rel or rel.startswith("/") or "\\" in rel:
            raise RegretError("非法相对路径: %r" % rel)
        p = (self.workspace / rel).resolve()
        if not p.is_relative_to(self.workspace):
            raise RegretError("路径逃逸纳管根: %s" % rel)
        if rel == _SELF_DIR or rel.startswith(_SELF_DIR + "/"):
            raise RegretError("自产目录不可作为还原目标: %s" % rel)
        return p

    def _iter_nas(self, root: Path) -> Iterable[Path]:
        """遍历纳管根, 只收普通文件; 符号链接/特殊文件一律跳过并记录边界。"""
        for dp, dns, fns in os.walk(root, followlinks=False):
            d = Path(dp)
            dns[:] = [x for x in dns
                      if not (d / x).is_symlink()
                      and self._rel(d / x) != _SELF_DIR]
            for fn in fns:
                p = d / fn
                if p.is_symlink() or not p.is_file():
                    continue
                yield p

    # -------------------------------------------------------------- 前像快照
    def _blob_put(self, digest: str, src: Path) -> str:
        dst = self.blobs / digest
        if not dst.exists():
            # 先写同目录临时再原子改名, 崩溃不会留半截 blob
            tmp = self.blobs / (digest + ".partial-" + uuid.uuid4().hex[:8])
            shutil.copyfile(src, tmp)
            os.replace(tmp, dst)
        return dst.as_posix()

    def capture(self, command: str, *, turn_id: str = "", provenance: str = "",
                paths: list[str] | None = None) -> Checkpoint:
        """命令执行前: 对纳管路径做前像快照 (不执行命令)。"""
        reasons, comps = classify(command)
        cp = Checkpoint(
            id=uuid.uuid4().hex, ts=time.time(), command=command,
            turn_id=turn_id, provenance=provenance,
            irreversible=reasons, compensations=comps,
        )
        with self._lock:
            roots: list[Path]
            if paths:
                roots = [self._safe_target(r) for r in paths]
            else:
                roots = [self.workspace]
            for root in roots:
                if root.is_file():
                    it = [root]
                elif root.is_dir():
                    it = list(self._iter_nas(root))
                else:                      # 命令前不存在 -> 记空前像, 撤销时删新增
                    cp.files[self._rel(root)] = ""
                    continue
                for p in it:
                    rel = self._rel(p)
                    if rel == _SELF_DIR or rel.startswith(_SELF_DIR + "/"):
                        continue
                    digest = _hash_file(p)
                    cp.files[rel] = digest
                    cp.blobs[digest] = self._blob_put(digest, p)
            (self.checkpoints / cp.id).write_text(
                json.dumps({"id": cp.id, "ts": cp.ts, "files": len(cp.files),
                            "command": command[:200], "enforced": cp.enforced,
                            # P0-46: 只校验 id/files 数量不够, 篡改 pre 字段
                            # 可让 undo 把既有文件当「命令新增」删掉。
                            "pre_digest": _sha(json.dumps(
                                cp.files, ensure_ascii=False, sort_keys=True).encode("utf-8"))},
                           ensure_ascii=False), encoding="utf-8")
        return cp

    # ------------------------------------------------------------------ 流水
    def _read_journal(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if not self.journal.exists():
            return out
        with self.journal.open("r", encoding="utf-8") as f:
            for line in f:                      # 损坏的尾行不影响已落盘的记录
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(rec, dict):
                    out.append(rec)
        return out

    def _append(self, rec: dict[str, Any]) -> None:
        line = json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n"
        fd = os.open(self.journal, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(fd, line.encode("utf-8"))   # 单行 append, 崩溃可续
        finally:
            os.close(fd)

    def commit(self, cp: Checkpoint, *, result: str = "") -> dict[str, Any]:
        """命令执行后: 重算 post 状态, 追加一条线性链记录。"""
        with self._lock:
            recs = self._read_journal()
            parent = recs[-1]["id"] if recs else ""
            post: dict[str, str] = {}
            for rel in cp.files:
                p = self._safe_target(rel)
                post[rel] = _hash_file(p) if p.is_file() and not p.is_symlink() else ""
            rec = {
                "id": uuid.uuid4().hex,
                "parent": parent,
                "op": "command",
                "ts": time.time(),
                "command": cp.command,
                "turn_id": cp.turn_id,
                "provenance": cp.provenance,
                "checkpoint": cp.id,
                "enforced": cp.enforced,
                "pre": cp.files,
                "post": post,
                "blobs": cp.blobs,
                "irreversible": cp.irreversible,
                "compensations": cp.compensations,
                "result": result,
            }
            self._append(rec)
            return rec

    # ------------------------------------------------------------------ 还原
    def _select(self, n: int = 1, *, turn_id: str = "", path: str = "",
                provenance: str = "") -> list[dict[str, Any]]:
        recs = [r for r in self._read_journal() if r.get("op") == "command"]
        # 已撤销的命令不再重复入选: 否则它的 post 与当前文件状态不符,
        # 下一次 undo 会被自己留下的历史记录卡在漂移检测上 (fail-closed 误伤)。
        already = {t for r in self._read_journal() if r.get("op") == "undo"
                   for t in r.get("targets", [])}
        recs = [r for r in recs if r["id"] not in already]
        if turn_id:
            recs = [r for r in recs if r.get("turn_id") == turn_id]
        if provenance:
            recs = [r for r in recs if r.get("provenance") == provenance]
        if path:
            rel = self._rel(self._safe_target(path))
            recs = [r for r in recs if rel in r.get("pre", {}) or rel in r.get("post", {})]
        if not recs:
            raise RegretError("没有匹配的记录")
        live = recs[-self.max_records:] if len(recs) > self.max_records else recs
        k = max(1, int(n))
        chosen = list(reversed(live[-k:]))     # 从最新往回撤, 逐条还原
        if len(recs) > self.max_records and n > len(live):
            raise RegretError("超出保留窗口: %d 条之外已 evicted, 不可撤" % self.max_records)
        return chosen

    def _valid_record(self, rec: dict[str, Any], expected_parent: str) -> bool:
        """journal 记录的链/快照自洽校验 (审计 P0-10 第二面)。

        journal 是工作区内明文可写文件。只校验 blob 路径与 digest 不够:
        投毒一条 ``pre: {rel: ""}`` 的记录, undo 会把本就存在的工作区文件
        当「命令新增」删掉, 还回报 ok:true。正常 ``commit`` 一定同时落
        ``checkpoints/<id>`` 元数据并接线性链, 因此这里要求:
          - checkpoint id 合法且元数据文件存在, id/files/command 与记录一致;
          - parent 等于 journal 中紧邻前一条记录的 id。
        篡改 journal 单条记录不再足以驱动删除/还原, 除非连快照元数据一起伪造。
        """
        try:
            if rec.get("op") != "command":
                return False
            cp_id = rec.get("checkpoint")
            if not isinstance(cp_id, str) or not re.fullmatch(r"[0-9a-f]{32}", cp_id):
                return False
            if str(rec.get("parent", "")) != str(expected_parent or ""):
                return False
            meta_p = self.checkpoints / cp_id
            if not meta_p.is_file():
                return False
            meta = json.loads(meta_p.read_text(encoding="utf-8", errors="replace"))
            pre, post = rec.get("pre"), rec.get("post")
            if not isinstance(pre, dict) or not isinstance(post, dict):
                return False
            if meta.get("id") != cp_id:
                return False
            if int(meta.get("files", -1)) != len(pre):
                return False
            expect = _sha(json.dumps(pre, ensure_ascii=False, sort_keys=True).encode("utf-8"))
            if meta.get("pre_digest") != expect:
                return False
            if meta.get("command") != str(rec.get("command", ""))[:200]:
                return False
            return True
        except (OSError, ValueError, TypeError, AttributeError, RegretError):
            return False

    def _assert_records_intact(self, chosen: list[dict[str, Any]]) -> None:
        """撤销前逐条校验选中记录; 任一不自洽即整次 undo fail-closed (不做任何变更)。"""
        all_recs = self._read_journal()
        pos = {r.get("id"): i for i, r in enumerate(all_recs)}
        for rec in chosen:
            i = pos.get(rec.get("id"))
            expected = all_recs[i - 1].get("id", "") if isinstance(i, int) and i > 0 else ""
            if not self._valid_record(rec, expected):
                raise RegretError(
                    "journal 记录自洽校验失败 (疑似投毒/篡改), 拒绝 undo: %s"
                    % str(rec.get("id", ""))[:16])

    def _valid_blob(self, digest: str, blob: Any) -> bool:
        """前像 blob 必须位于自产 blobs 目录内, 且内容 sha256 与声明的 digest 一致。

        journal 是工作区内可照明文文件, 不能信任其中的绝对路径: 否则一次
        undo 就会把 /etc/shadow、~/.ssh/id_rsa 等复制进纳管根 (或反向覆盖)。
        与 ledger._restore_one 的边界防护同口径。
        """
        try:
            if not isinstance(blob, str) or not blob or not digest:
                return False
            p = Path(blob).resolve()
            if not p.is_relative_to(self.blobs.resolve()) or not p.is_file():
                return False
            return _hash_file(p) == digest
        except (OSError, ValueError, RegretError):
            return False

    def _atomic_write(self, dest: Path, blob: str) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.parent / (".regret-" + uuid.uuid4().hex[:10])
        shutil.copyfile(Path(blob), tmp)
        os.replace(tmp, dest)                  # 原子落地, 中途挂掉不会留半截文件

    def undo(self, n: int = 1, *, turn_id: str = "", path: str = "",
             provenance: str = "", force: bool = False) -> dict[str, Any]:
        """原子还原: 漂移检测 → 前像落地 → 新增文件删除 → 审计留痕。"""
        with self._lock:
            chosen = self._select(n, turn_id=turn_id, path=path, provenance=provenance)
            self._assert_records_intact(chosen)
            changed: list[str] = []
            skipped: list[str] = []
            for rec in chosen:
                pre: dict[str, str] = rec.get("pre", {})
                post: dict[str, str] = rec.get("post", {})
                blobs: dict[str, str] = rec.get("blobs", {})
                # 1) 漂移检测: 当前状态与 post 不符说明期间有别的东西动过
                drift = []
                for rel, digest in post.items():
                    p = self._safe_target(rel)
                    cur = _hash_file(p) if p.is_file() and not p.is_symlink() else ""
                    if cur != digest:
                        drift.append(rel)
                if drift and not force:
                    raise RegretError(
                        "漂移检测未通过, 期间有其它写入 (%s); "
                        "加 force=True 才会覆盖, 默认 fail-closed" % ", ".join(drift[:6]))
                # 2) 还原前像 (含「命令前不存在」→ 删除新增文件)
                for rel, digest in pre.items():
                    p = self._safe_target(rel)
                    if p.is_symlink():
                        skipped.append(rel + " (符号链接, 拒绝)")
                        continue
                    if digest == "":
                        if p.is_file():
                            p.unlink()
                            changed.append(rel + " (删除新增)")
                        continue
                    blob = blobs.get(digest, "")
                    if not self._valid_blob(digest, blob):
                        skipped.append(rel + " (前像 blob 越界或 digest 不自洽, 拒绝)")
                        continue
                    self._atomic_write(p, blob)
                    changed.append(rel)
                # 3) 命令新增的文件 (pre 里没有, post 里有) 也要删
                for rel in post:
                    if rel not in pre:
                        p = self._safe_target(rel)
                        if p.is_file() and not p.is_symlink():
                            p.unlink()
                            changed.append(rel + " (删除新增)")
            audit = {
                "id": uuid.uuid4().hex, "parent": chosen[0].get("parent", ""),
                "op": "undo", "ts": time.time(),
                "targets": [r["id"] for r in chosen],
                "changed": changed, "skipped": skipped,
                "force": bool(force),
                "externally_irreversible": any(r.get("irreversible") for r in chosen),
                "compensations": [c for r in chosen for c in r.get("compensations", [])],
            }
            self._append(audit)
            return {
                "ok": not bool(skipped),
                "undone": len(chosen),
                "changed": changed,
                "skipped": skipped,
                "irreversible": audit["externally_irreversible"],
                "compensations": audit["compensations"],
                "note": (("部分前像校验失败, 未全部还原: " + "; ".join(skipped[:3]))
                         if skipped else
                         (_COMPENSATION_NOTE if audit["externally_irreversible"]
                          else "本机文件系统副作用已还原; 逻辑状态与外部副作用不在范围内")),
            }

    # -------------------------------------------------------------- 视图 / GC
    def why(self, rel: str) -> list[dict[str, Any]]:
        """这文件为啥变成这样、谁动的 (审计视角)。"""
        with self._lock:
            r = self._rel(self._safe_target(rel))
            hits = []
            for rec in reversed(self._read_journal()):
                if rec.get("op") != "command":
                    continue
                if r in rec.get("pre", {}) or r in rec.get("post", {}):
                    hits.append({
                        "id": rec["id"], "command": rec.get("command", ""),
                        "provenance": rec.get("provenance", ""),
                        "turn_id": rec.get("turn_id", ""),
                        "pre": rec.get("pre", {}).get(r, ""),
                        "post": rec.get("post", {}).get(r, ""),
                        "time": time.strftime("%Y-%m-%d %H:%M:%S",
                                              time.localtime(rec.get("ts", 0))),
                    })
            return hits

    def status(self) -> dict[str, Any]:
        with self._lock:
            recs = self._read_journal()
            cmds = [r for r in recs if r.get("op") == "command"]
            return {
                "backend": "fs_snapshot",
                "enforced": "file-system preimage only (no OS overlay, no external effects)",
                "records": len(cmds),
                "undoable": min(len(cmds), self.max_records),
                "evicted": max(0, len(cmds) - self.max_records),
                "max_records": self.max_records,
                "blobs": sum(1 for p in self.blobs.iterdir()
                             if p.is_file() and not p.name.startswith(".")),
                "undos": sum(1 for r in recs if r.get("op") == "undo"),
                "boundary": "EXTERNALLY_IRREVERSIBLE 类副作用只能补偿, 不承诺回滚",
            }

    def gc(self) -> int:
        """按保留窗口回收无引用 blob。返回删除数 (审计记录永不删)。"""
        with self._lock:
            recs = self._read_journal()
            live = [r for r in recs if r.get("op") == "command"][-self.max_records:]
            used = {d for r in live for d in r.get("blobs", {})}
            n = 0
            for p in self.blobs.iterdir():
                if p.is_file() and p.name not in used:
                    p.unlink()
                    n += 1
            return n


__all__ = ["RegretPill", "RegretError", "Checkpoint", "classify"]
