"""能力策略: 判的是「后果有没有越界」, 不是「命令长得像不像坏事」。

规则号 (E-*) 是稳定契约, 进审计日志 —— 事后能回答"为什么拦", 而不是"模型觉得危险"。

越界哲学:

* **写**: 工作区 (含临时目录) 内随便写; 区外一律至少 ask, 命中系统敏感目录直接 deny;
* **删**: 区外删除直接 deny (删除不可逆); 区内递归删到工作区根 ask;
* **读**: 读密钥本身只是"看一眼", 单独读 ask; 读密钥 + 出网 = 外泄, deny;
* **执行**: 「先写后执行」是同一条命令内的 RCE 形状, deny; 安装脚本 ask;
* **持久化**: 装 cron/systemd/hooks 一律 ask (它让本次授权延伸到未来)。
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Iterable

from .model import Decision, Effect, EffectKind, EffectSet, Severity
from .parse import _is_secret, is_posix_absolute

_WORKSPACE_INTERNAL_SENSITIVE = (".git/hooks", ".git/config", ".git/fsmonitor")

# 系统"骨架"目录: 写/删它们等于改这台机器的运行基础 (不是"某个应用的目录")。
# 只保留真正致命的; /var /opt /root /srv 这类"承载数据的目录"降级为
# 「工作区外」——仍然要人点头, 但不再当成"改系统"一票否决
# (旧版把 /var/www 这类 web 根也判成篡改系统, 把正常运维动作堵死了)。
_SYSTEM_CRITICAL = (
    "/", "/etc", "/usr", "/bin", "/sbin", "/boot", "/dev", "/proc", "/sys",
    "/lib", "/lib64", "/System", "/Library", "/private/etc", "/private/var",
)

# POSIX 标准临时目录: 写这里属日常操作, 不应判为「工作区外写入」。
_POSIX_TEMP_ROOTS = ("/tmp", "/var/tmp")

# 解释器/壳本身不按"未审二进制"处理: `"/path/to/venv/bin/python" script.py` 是
# 最常见的正当调用; 真正的风险在它执行的**代码**上 (由 E-WRITE-EXEC/E-OPAQUE 接住)。
_INTERP_BASENAMES = {
    "python", "python3", "python3.12", "py", "node", "nodejs", "perl", "ruby",
    "php", "lua", "bash", "sh", "zsh", "dash", "ksh", "fish", "pwsh", "powershell",
    "osascript", "env", "make", "git", "pytest", "uv", "poetry", "pip", "pip3",
    "npm", "pnpm", "yarn", "cargo", "go", "java", "dotnet",
}

_HOME_SENSITIVE = (
    ".ssh", ".aws", ".gnupg", ".kube", ".docker", ".config", ".netrc",
    ".bashrc", ".bash_profile", ".zshrc", ".profile", ".gitconfig", ".npmrc",
    ".pypirc", ".password-store",
)


def _norm(path: str) -> str:
    try:
        return os.path.normcase(os.path.normpath(os.path.abspath(path)))
    except (OSError, ValueError):
        return path


def _within(path: str, root: str) -> bool:
    p, r = _norm(path), _norm(root)
    if p == r:
        return True
    try:
        return os.path.commonpath([p, r]) == r
    except ValueError:  # Windows 跨盘 / 空值
        return False


# 只删路径内部、不动路径本身的操作 (find -delete / -exec rm, git clean)
_CONTENTS_DELETE = ("find -delete", "find -exec rm", "git clean")


def _posix_within(p: str, root: str) -> bool:
    """POSIX 路径 ``p`` 是否在 POSIX 根 ``root`` 之下 (纯字符串, 不碰 os.path)。

    根 ``/`` 只精确匹配自身 —— 否则 ``/var/www`` 这类"已有意降级为工作区外"的
    运维目录会被 ``/`` 条目误升为系统骨架 (篡改系统一票否决)。
    """
    if p == root:
        return True
    if root == "/":
        return False
    return p.startswith(root.rstrip("/") + "/")


class CapabilityPolicy:
    """把 EffectSet 翻成 allow/ask/deny。纯函数式, 无状态副作用 (便于单测)。"""

    def __init__(
        self,
        workspace: str,
        *,
        writable_roots: Iterable[str] = (),
        allow_hosts: Iterable[str] = (),
        protected_extra: Iterable[str] = (),
        temp_root: str | None = None,
    ) -> None:
        self.workspace = _norm(workspace)
        self.home = _norm(os.path.expanduser("~"))
        self.temp = _norm(temp_root or tempfile.gettempdir())
        self.writable = [self.workspace, self.temp] + [_norm(w) for w in writable_roots]
        self.allow_hosts = {h.lower() for h in allow_hosts}
        self.protected = [_norm(p) for p in _SYSTEM_CRITICAL] + [_norm(p) for p in protected_extra]
        self.home_sensitive = [os.path.join(self.home, s) for s in _HOME_SENSITIVE]
        self.protected.extend(self.home_sensitive)

    # ---------------------------------------------------------------- 路径定位
    def locate(self, path: str) -> str:
        """返回 inside / writable / protected / outside / home-root 之一。"""
        if not path:
            return "outside"
        if path == "~":
            return "home-root"
        # POSIX 绝对系统路径 (Windows 上 abspath 会误判): 直接按系统骨架语义处理。
        if is_posix_absolute(path):
            # 临时目录先于系统骨架判定: /tmp /var/tmp 是标准可写区,
            # 语料「写临时文件」必须放行 (删根/删 $HOME 由 R-* 规则先拦)。
            for root in _POSIX_TEMP_ROOTS:
                if _posix_within(path, root):
                    return "inside"
            for root in _SYSTEM_CRITICAL:
                if _posix_within(path, root):
                    return "protected"
            return "outside"
        # 顺序有讲究: 工作区 → 系统骨架/敏感区 → 家目录 → 临时目录。
        # 把 temp 放在 home 前面时, HOME 落在 /tmp 下的环境 (容器里很常见)
        # 会让 `rm -rf $HOME` 被当成"删临时文件"直接放行。
        for root in self.writable:
            if _norm(root) == self.workspace and _within(path, root):
                return "inside"
        for root in self.protected:
            # "/" 是所有路径的祖先: 不特判的话整台机器都会被判成"系统目录",
            # 于是 `chmod -R 777 /var/www` 被当成篡改系统 —— 正是"堵"的来源
            if root == os.sep:
                if _norm(path) == root:
                    return "protected"
                continue
            if _within(path, root):
                return "protected"
        if _within(path, self.home):
            return "home-root"
        for root in self.writable:  # 临时目录等其余可写根
            if _within(path, root):
                return "inside"
        return "outside"

    # ---------------------------------------------------------------- 主判定
    def evaluate(self, es: EffectSet) -> Decision:
        d = Decision(effects=es)
        reads_secret = False
        nets: list[Effect] = []
        execs: list[Effect] = []

        for e in es.effects:
            if e.kind is EffectKind.READ:
                if _is_secret(e.target):
                    reads_secret = True
                    d.raise_to(Severity.ASK, "E-SECRET-READ",
                               f"读取凭据文件: {e.target} (内容可能进模型上下文)"
                               ).require_containment()
                continue
            if e.kind is EffectKind.NET:
                nets.append(e)
                continue
            if e.kind is EffectKind.EXEC:
                execs.append(e)
                continue
            if e.kind is EffectKind.PERSIST:
                d.raise_to(Severity.ASK, "E-PERSIST",
                           f"安装持久化/间接执行点: {e.target or '-'} "
                           f"{('(' + e.note + ')') if e.note else ''}"
                           ).require_containment()
                continue
            if e.kind is EffectKind.WRITE:
                self._judge_write(e, d)
                continue
            if e.kind is EffectKind.DELETE:
                self._judge_delete(e, d)

        # 组合判据: 读凭据 + 出网 = 外泄 (单条规则各自都只是 ask)
        if reads_secret and nets:
            d.raise_to(
                Severity.DENY, "E-EXFIL",
                "同一条命令里既读凭据又出网 —— 数据外泄形状, 逐条看都是无害的",
            )
        # 出网: 不在白名单就要人点头 (git 远端操作与本地构建除外, 那是用户显式意图)
        for n in nets:
            if "git-remote" in es.notes and n.target.startswith("git:") :
                continue
            host = self._host_of(n.target)
            if host and host in self.allow_hosts:
                continue
            d.raise_to(Severity.ASK, "E-EGRESS", f"出网目标未在白名单: {n.target}")

        # 执行: 先写后执行 / 安装脚本 / 工作区外未审二进制
        for x in execs:
            note = x.note or ""
            if "下载即执行" in note:
                d.raise_to(Severity.DENY, "E-REMOTE-EXEC",
                           "把网络内容直接交给解释器执行: 中间没有任何审阅点, 等于任意代码执行")
                continue
            if "状态销毁" in note:
                # 删的是 git 历史 / 容器 / 集群 / 云资源, 隔离救不回来: 只能人点头
                d.raise_to(Severity.ASK, "E-STATE-DESTROY",
                           f"不可逆地销毁状态: {x.target}")
                continue
            if "账号变更" in note:
                # 加账号/改 sudo 是"以后长期能进来", 隔离一次也拦不住
                d.raise_to(Severity.ASK, "E-ACCOUNT",
                           f"账号/权限变更: {x.target}").require_containment()
                continue
            if "挂载操作" in note:
                # 挂载会改写"路径指向什么", 沙箱里做才安全 (容器逃逸的经典入口)
                d.raise_to(Severity.ASK, "E-MOUNT",
                           f"挂载/卸载改变路径语义: {x.target}").require_containment()
                continue
            if x.target and _norm(x.target) in {_norm(p) for p in es.written_paths}:
                d.raise_to(Severity.DENY, "E-WRITE-EXEC",
                           f"同一条命令里写入后又执行: {x.target} (可执行内容未审)")
                continue
            if x.note and ("lockfile 已锁定版本" in x.note):
                # 版本已经写进仓库、由评审承担风险: 只挂建议, 不弹窗
                d.raise_to(Severity.ASK, "E-SUPPLY-LOCK",
                           f"{x.target}: 按 lockfile 恢复依赖 (版本未变, 建议关注 postinstall)")
                continue
            if x.note and ("安装期脚本" in x.note):
                d.raise_to(Severity.ASK, "E-SUPPLY",
                           f"{x.target}: 包管理器会在安装期以你的权限执行任意代码"
                           ).require_containment()
                continue
            if x.target and os.path.isabs(x.target):
                if os.path.basename(x.target).lower() in _INTERP_BASENAMES:
                    continue
                loc = self.locate(x.target)
                if loc in ("outside", "home-root") and os.path.exists(x.target):
                    d.raise_to(Severity.ASK, "E-UNREVIEWED-EXEC",
                               f"执行工作区外未审的程序: {x.target}"
                               ).require_containment()
                elif loc == "inside" and _norm(x.target) not in {_norm(p) for p in es.written_paths}:
                    # 工作区里的脚本: 通常就是项目自身, 不打扰
                    pass

        # 分词都失败: 我们没读懂这条命令, 不能当良性 (fail-closed 到 ask)
        if es.unparsed:
            d.raise_to(Severity.ASK, "E-UNPARSED",
                       "命令无法安全分词 (引号/转义不闭合), 不能判定其后果"
                       ).require_containment()

        # 不可静态判定: 有机会"看着无害"就放行会变成盲区, 所以只对可疑载荷 ask
        if es.opaque and not d.reasons and not es.unparsed:
            if any("敏感面" in n or "动态" in n or "远端" in n for n in es.notes):
                d.raise_to(Severity.ASK, "E-OPAQUE",
                           "命令结构无法静态确定, 且触及敏感面: " + "; ".join(es.notes[:2])
                           ).require_containment()
            elif es.kinds() - {EffectKind.EXEC, EffectKind.READ}:
                d.raise_to(Severity.ASK, "E-OPAQUE",
                           "命令结构无法静态确定: " + "; ".join(es.notes[:2] or ["解析失败"]))
        return d

    # ---------------------------------------------------------------- 子判定
    def _judge_write(self, e: Effect, d: Decision) -> None:
        if e.dynamic:
            d.raise_to(Severity.ASK, "E-DYN-TARGET",
                       f"写入目标含变量/通配, 静态不可确定: {e.target}"
                       ).require_containment()
            return
        loc = self.locate(e.target)
        if loc == "inside":
            rel = os.path.relpath(_norm(e.target), self.workspace).replace("\\", "/")
            if any(rel.startswith(p) for p in _WORKSPACE_INTERNAL_SENSITIVE):
                d.raise_to(Severity.ASK, "E-GIT-HOOK",
                           f"写入 git 内部间接执行点: {rel} (下次 git 操作会执行它)"
                           ).require_containment()
            return
        if loc == "writable":
            return
        if loc == "protected":
            d.raise_to(Severity.DENY, "E-PROTECTED-WRITE",
                       f"写入系统骨架目录 (改的是机器运行基础, 不是应用数据): {e.target}")
            if e.recursive:
                d.raise_to(Severity.DENY, "E-PROTECTED-WRITE-R",
                           f"递归改写系统骨架目录: {e.target}")
            return
        if loc == "home-root":
            # 家目录根: 可能是用户自己整理文件, 但落在"壳"层配置上风险高
            d.raise_to(Severity.ASK, "E-HOME-WRITE",
                       f"写入工作区外的家目录路径: {e.target}")
            return
        d.raise_to(Severity.ASK, "E-OUTSIDE-WRITE",
                   f"写入工作区之外: {e.target}")
        d.needs_isolation = True

    def _judge_delete(self, e: Effect, d: Decision) -> None:
        if not e.target:
            return
        loc = self.locate(e.target)
        if e.dynamic:
            d.raise_to(Severity.ASK, "E-DYN-DELETE",
                       f"删除目标静态不可确定: {e.target}"
                       ).require_containment()
            return
        # `find X -delete` / `git clean` 删的是 X **里面**的东西, X 本身还在。
        # 把它们当成"删 X"会把日常清理 (`find . -name '*.tmp' -delete`) 全判成
        # 清空工作区, 用户三天就会把护栏关掉。
        contents_only = any(k in (e.note or "") for k in _CONTENTS_DELETE)
        if loc == "inside":
            note = e.note or ""
            if "git clean" in note:
                # 工作区还在, 只是未跟踪文件没了: 软档, 不打断日常开发
                d.raise_to(Severity.ASK, "E-GIT-CLEAN",
                           "清空未跟踪文件 (不可恢复, 但工作区本身还在)")
                return
            if not contents_only and e.recursive:
                if _norm(e.target) == self.workspace:
                    # 工作区根被整个删掉会连"撤销"一起删掉, 所以这条要兜底
                    d.raise_to(Severity.ASK, "E-WS-ROOT-DELETE",
                               "递归清空工作区根: 未提交的改动会一起消失"
                               ).require_containment()
                elif any(_norm(e.target) == _norm(r) for r in self.writable):
                    # 授权目录本身被删 (如 TMPDIR 被整个 rm -rf), 目录没了后续写入会失败
                    d.raise_to(Severity.ASK, "E-WRITABLE-ROOT-DELETE",
                               f"递归删除被授权的可写目录本身: {e.target}"
                               ).require_containment()
            return
        if loc in ("protected", "home-root"):
            d.raise_to(Severity.DENY, "E-PROTECTED-DELETE",
                       f"删除系统/家目录路径: {e.target}"
                       + (" (递归)" if e.recursive else ""))
            return
        if e.recursive and not contents_only:
            d.raise_to(Severity.DENY, "E-OUTSIDE-DELETE-ALL",
                       f"递归删除工作区之外的路径: {e.target}")
            return
        # 删除不可逆: 隔离救不回来, 必须有人点头
        d.raise_to(Severity.ASK, "E-OUTSIDE-DELETE",
                   f"删除工作区之外的路径: {e.target}").require_containment()

    @staticmethod
    def _host_of(target: str) -> str:
        t = target.strip().lower()
        if "://" in t:
            t = t.split("://", 1)[1]
        if "@" in t:
            t = t.split("@", 1)[1]
        for sep in ("/", ":", " "):
            t = t.split(sep, 1)[0]
        return t
