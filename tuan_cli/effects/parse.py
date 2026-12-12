"""把命令行解析成效应集合 (argv 级, 不是字符串级)。

设计取舍:

* **宁可猜错方向也要猜保守**: 拿不准的目标标 ``dynamic``, 由 policy 当"越界"处理;
* **解析失败 = opaque**, 不静默当良性;
* **不执行任何东西**: 纯静态, 无子进程、无网络, 可在任意时刻跑;
* 对解释器 (`bash -c` / `python -c`) 递归一层, 避免"隔层"成盲区。

这一层不做判定, 只产出 ``EffectSet`` —— 判定在 policy, 合并/fusion 在 fusion。
"""

from __future__ import annotations

import os
import re
import shlex
from typing import Iterable

from .model import Effect, EffectKind, EffectSet

_CONTROL = {";", "&&", "||", "|", "&", "|&", "\n"}
_OUT_REDIR = {">", ">>", ">|", "&>", "&>>"}
_IN_REDIR = {"<", "<<", "<<<"}
_MAX_DEPTH = 2

_PREFIX_CMDS = {
    "sudo", "doas", "env", "nohup", "time", "command", "builtin",
    "nice", "ionice", "stdbuf", "timeout", "exec", "unbuffer",
}

_DELETERS = {"rm", "rmdir", "unlink", "shred", "srm", "wipe", "del", "erase"}

# 显式写文件的命令: 目标 = 最后一个位置参数 (带 -t 时取 -t 后的参数)
_WRITE_LAST = {"cp", "mv", "install", "ln", "rsync", "scp", "touch", "mkdir", "mkfifo"}

_READERS = {
    "cat", "tac", "head", "tail", "less", "more", "nl", "stat", "file",
    "strings", "xxd", "od", "hexdump", "wc", "md5sum", "sha1sum", "sha256sum",
    "cmp", "diff", "jq", "yq",
}
_READ_FIRST_ARG_IS_PATTERN = {"grep", "egrep", "fgrep", "rg", "ag", "sed", "awk", "cut", "tr"}

_NET_CMDS = {
    "curl", "wget", "nc", "ncat", "netcat", "socat", "telnet", "ftp",
    "ssh", "scp", "sftp", "rsync", "dig", "nslookup", "ping",
}

_INSTALLERS = {
    "pip", "pip3", "pipx", "npm", "yarn", "pnpm", "poetry", "uv",
    "apt", "apt-get", "dnf", "yum", "apk", "brew", "cargo", "go",
    "gem", "composer", "conda", "mamba", "docker", "podman",
}
_INSTALL_SUBS = {"install", "i", "add", "update", "upgrade", "up", "ci", "reinstall"}
# 包管理器的默认源: 写成域名而不是"{prog} 仓库", 这样 allow_hosts 才有意义
# (`allow_hosts=["pypi.org"]` 能真的放行 pip 拉包, 而不是放行一个中文字符串)。
_REGISTRY = {
    "pip": "pypi.org", "pip3": "pypi.org", "pipx": "pypi.org", "poetry": "pypi.org",
    "uv": "pypi.org", "npm": "registry.npmjs.org", "yarn": "registry.npmjs.org",
    "pnpm": "registry.npmjs.org", "apt": "deb.debian.org", "apt-get": "deb.debian.org",
    "dnf": "mirrors.fedoraproject.org", "yum": "mirrors.fedoraproject.org",
    "apk": "dl-cdn.alpinelinux.org", "brew": "formulae.brew.sh",
    "cargo": "crates.io", "go": "proxy.golang.org", "gem": "rubygems.org",
    "composer": "repo.packagist.org", "conda": "repo.anaconda.com",
    "mamba": "repo.anaconda.com",
}

_ROOT_DESTRUCTIVE_RE = re.compile(
    r"(?:rmtree|rmdir|remove|unlink|delete|rm|unlinkSync|rmSync|rmdirSync)"
    r"\s*\(\s*['\"]/(?:\s*['\"]|\))"
    r"|rm\s+-[rRfF]{1,3}\s+/(?:\s|['\"]|$)"
    r"|open\s*\(\s*['\"]/(?:etc|boot|dev)/"
)

_PERSIST_CMDS = {"crontab", "systemctl", "launchctl", "schtasks", "at", "batch"}

# 直接作用于块设备的命令: 参数是设备节点而不是路径, 属于"改机器"级后果
_DEVICE_CMDS = {"fdisk", "sfdisk", "cfdisk", "parted", "wipefs", "blkdiscard", "mkswap"}

# 不可逆地销毁"状态"的动词 (不是文件树, 沙箱救不回来, 只能有人点头)
_STATE_DESTROY = {
    "git": ("reset", "clean", "checkout", "restore", "branch", "tag", "stash",
            "push"),   # 只在其后跟 --hard/-fdx/-f/-D/--delete 时算
    "docker": ("prune", "rm"),
    "kubectl": ("delete",),
    "terraform": ("destroy", "apply"),
    "helm": ("uninstall", "delete"),
    "aws": ("delete", "terminate"),
    "crontab": ("-r", "-i"),
}

# 「装持久化」是子命令决定的, 不是命令名决定的: `systemctl restart` 只是重启一个
# 服务 (不留痕), `systemctl enable` 才让它开机自启。按命令名一刀切会把日常运维
# (`systemctl restart nginx`) 全判成"装后门", 直接毁掉可用性。
_PERSIST_SUBS = {
    "systemctl": {"enable", "preset", "add-wants", "link"},
    "launchctl": {"load", "bootstrap", "enable", "submit", "kickstart"},
    "schtasks": {"/create", "/change"},
    "at": {""},
    "batch": {""},
}

# 账号/权限面的变更: 后果不在文件树上, 而在"以后谁能进来"
_ACCOUNT_CMDS = {
    "useradd", "usermod", "userdel", "groupadd", "groupmod", "groupdel",
    "gpasswd", "chpasswd", "passwd", "visudo", "newgrp", "setfacl",
}

_INTERP_SHELL = {"bash", "sh", "zsh", "dash", "ksh", "fish", "pwsh", "powershell"}
_INTERP_CODE = {"python", "python3", "perl", "ruby", "node", "php", "lua"}

_SECRET_RE = re.compile(
    r"(?:^|/)(?:"
    r"id_rsa|id_dsa|id_ecdsa|id_ed25519|\.netrc|\.pgpass|"
    r"\.ssh/(?:id_|config|authorized_keys)|"
    r"\.aws/(?:credentials|config)|\.gnupg/|\.kube/config|"
    r"\.docker/config\.json|\.config/gh/hosts\.yml|"
    r"\.env(?:\.[a-z]+)?|credentials?\.json|secrets?\.ya?ml|"
    r"shadow|gshadow|sudoers"
    r")$"
    r"|\.(?:pem|key|p12|pfx|keystore)$"
)
_EXFIL_HINT_RE = re.compile(
    r"(?:^|/)(?:\.ssh|\.aws|\.gnupg|\.netrc|id_rsa|id_ed25519|\.env|"
    r"credentials|shadow|sudoers|\.kube|\.docker/config)",
    re.IGNORECASE,
)
# opaque 载荷里出现这些, 说明"看不见的代码"确实在碰敏感面/破坏面
_OPAQUE_SUSPICIOUS_RE = re.compile(
    r"(?:rm\s+-[rRfF]|rmtree|shutil\.remove|os\.remove|os\.unlink|"
    r"subprocess|os\.system|\bos\.popen\b|"
    r"/etc/|/boot/|/dev/|~/\.ssh|\.aws/|passwd|shadow|sudoers|"
    r"eval\(|exec\(|curl\s|wget\s|base64\s+-d)",
    re.IGNORECASE,
)


# --------------------------------------------------------------------------- 基础


def _tokenize(command: str) -> list[str] | None:
    """quote-aware 分 token。解析失败 (引号不配对等) 返回 None。"""
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        return list(lex)
    except ValueError:
        return None


def _merge_fd_tokens(tokens: list[str]) -> list[str]:
    """``2 > /dev/null`` 这类被拆开的 fd 重定向合回一个 token。"""
    out: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.isdigit() and i + 1 < len(tokens) and (
            tokens[i + 1] in _OUT_REDIR or tokens[i + 1] in _IN_REDIR
        ):
            out.append(tok + tokens[i + 1])
            i += 2
            continue
        out.append(tok)
        i += 1
    return out


def _split_segments(tokens: Iterable[str]) -> list[list[str]]:
    segs: list[list[str]] = [[]]
    for tok in tokens:
        if tok in _CONTROL:
            if segs[-1]:
                segs.append([])
            continue
        segs[-1].append(tok)
    return [s for s in segs if s]


# 可静态确定的少量环境变量。攻击者能通过 `HOME=... cmd` 前缀改写, 所以只在
# "本命令没有自己赋值这个变量"时才展开; 展开是为了把 `rm -rf $HOME` 看清,
# 而不是为了给解析器"猜"的自由。
_KNOWN_VARS = ("HOME", "PWD", "OLDPWD", "TMPDIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME")


def _expand_known_vars(word: str, assigned: "Mapping[str, str]") -> str:
    """把 ``$HOME`` / ``${HOME}`` 这类变量就地展开。

    只展开两类: 本命令自己赋的值 (`X=/ rm -rf $X`) 和少量已知环境变量。
    其余变量/通配保持原样 —— 于是仍然是"动态目标", 交给 ask 档, 不猜。
    """
    def _sub(m: re.Match[str]) -> str:
        name = m.group(1) or m.group(2)
        if name in assigned:
            return assigned[name] or m.group(0)
        if name not in _KNOWN_VARS:
            return m.group(0)
        val = os.environ.get(name)
        return val if val else m.group(0)

    return re.sub(r"\$\{(\w+)\}|\$(\w+)", _sub, word)


def _assigned_vars(words: list[str]) -> dict[str, str]:
    """本段命令里自己赋值的变量 (`FOO=1 cmd` 形式), 供展开用。"""
    out: dict[str, str] = {}
    for w in words:
        head, sep, tail = w.partition("=")
        if sep and head and not head.startswith("-") and head.isidentifier():
            out[head] = tail
    return out


def _is_dynamic(word: str) -> bool:
    return any(ch in word for ch in "$`*?[]{}" ) or word.startswith("~+") or "..." in word


def is_posix_absolute(path: str) -> bool:
    """POSIX 绝对路径 (``/etc/...``、``/dev/sda``、``/``)。

    Windows 上 ``os.path.abspath`` 会把它误判为当前盘符下的相对路径
    (``/etc/passwd`` → ``C:\\etc\\passwd``), 使系统骨架判定失效 ——
    本应 deny 的区外删除/系统写入降级为 ask。以 ``/`` 开头且非盘符/UNC 即命中。
    """
    if not path.startswith("/"):
        return False
    if len(path) > 2 and path[1] == ":" and path[2] in "/\\":
        return False
    return not path.startswith("//")


def _resolve(word: str, cwd: str) -> str:
    """尽力解析成绝对路径 (动态目标也给出一个尽力而为的字符串, 但调用方会标 dynamic)。

    POSIX 绝对路径原样保留 —— 不交给 ``os.path`` 做 Windows 式规范化,
    否则 ``/etc`` ``/dev`` 等系统骨架会在 Windows 上被映射进工作区, 效应判定退化。
    """
    if is_posix_absolute(word) and not os.name == "posix":
        return word
    try:
        w = os.path.expanduser(word)
        if not os.path.isabs(w):
            w = os.path.join(cwd, w)
        return os.path.normpath(os.path.abspath(w))
    except (OSError, ValueError):
        return word


def _is_secret(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return bool(_SECRET_RE.search(normalized))


def _flag_positions(args: list[str]) -> list[int]:
    return [i for i, a in enumerate(args) if not a.startswith("-")]


def _last_positional(args: list[str]) -> str | None:
    pos = _flag_positions(args)
    return args[pos[-1]] if pos else None


def _value_after(args: list[str], flags: set[str]) -> str | None:
    for i, a in enumerate(args):
        if a in flags and i + 1 < len(args):
            return args[i + 1]
        for f in flags:
            if a.startswith(f + "="):
                return a.split("=", 1)[1]
    return None


def _recursive(args: list[str]) -> bool:
    for a in args:
        if a in ("-r", "-R", "--recursive"):
            return True
        if a.startswith("-") and not a.startswith("--") and ("r" in a[1:] or "R" in a[1:]):
            return True
    return False


# --------------------------------------------------------------------------- 解析


def _strip_prefixes(words: list[str]) -> list[str]:
    """剥掉 sudo/env/timeout/... 前缀, 让真正的程序名浮出来。"""
    idx = 0
    # 前置赋值 (`HOME=/tmp rm -rf $HOME`) 不是命令名; 不剥掉的话 prog 会是
    # "HOME=/tmp", 整条命令的效果一个都抽不出来 —— 也就是静默放行。
    while idx < len(words) and re.match(r"^[A-Za-z_]\w*=", words[idx]):
        idx += 1
    while idx < len(words) and os.path.basename(words[idx]) in _PREFIX_CMDS:
        name = os.path.basename(words[idx])
        idx += 1
        # 吃掉该前缀自身的选项与内联赋值 (env FOO=1, sudo -u root, timeout 30)
        while idx < len(words):
            w = words[idx]
            if name == "env" and re.match(r"^[A-Za-z_]\w*=", w):
                idx += 1
                continue
            if name == "sudo" and w in ("-u", "-g", "-p", "-C", "-h") and idx + 1 < len(words):
                idx += 2
                continue
            if name == "timeout" and (w.isdigit() or (w.endswith(("s", "m", "h")) and w[:-1].isdigit())):
                idx += 1
                continue
            if w.startswith("-") or "=" in w:
                idx += 1
                continue
            break
    return words[idx:]


_LOCKFILE_INSTALLS = {
    ("npm", "ci"): True, ("npm", "install"): "noargs", ("npm", "i"): "noargs",
    ("yarn", "install"): "noargs", ("pnpm", "install"): "noargs", ("pnpm", "i"): "noargs",
    ("uv", "sync"): True, ("poetry", "install"): True, ("cargo", "fetch"): True,
}


def _is_lockfile_install(prog: str, sub: str, args: list[str]) -> bool:
    """按锁文件恢复依赖 (没有引入任何新包) —— 这是日常动作, 不是供应链决策。

    `npm ci` / `uv sync` / `pip install -r requirements.txt` 装的是**已经写进
    仓库的**版本, 风险由 lockfile 的评审承担; 而 `pip install requests` 会引入
    一个没人审过的新包, 两者不能同一档处理。
    """
    spec = _LOCKFILE_INSTALLS.get((prog, sub))
    if spec is True:
        return True
    if spec == "noargs":
        return not [a for a in args if not a.startswith("-")][1:]
    if prog in ("pip", "pip3") and sub == "install":
        return any(a in ("-r", "--requirement") for a in args) or any(
            a.startswith(("-r=", "--requirement=")) for a in args
        )
    return False


def _state_destroy_spec(prog: str, args: list[str]) -> str:
    """判断这条命令是不是"不可逆地销毁状态", 返回描述或空串。

    与文件删除不同, 这类后果落在 git 历史 / 容器 / 集群 / 云资源上,
    沙箱隔离救不回来 —— 所以只走"有人点头"这一条路。
    """
    subs = _STATE_DESTROY.get(prog)
    if not subs or not args:
        return ""
    sub = args[0].lower()
    flags = {a.lower() for a in args[1:] if a.startswith("-")}

    # docker 的动词藏在第二个词上: system/volume/image prune
    if prog == "docker":
        if sub in ("system", "volume", "image", "network", "builder", "container") \
                and len(args) > 1 and args[1].lower() == "prune":
            return f"{prog} {sub} prune (销毁容器/镜像/卷)"
        if sub == "compose" and len(args) > 1 and args[1].lower() == "down" \
                and any(f in ("-v", "--volumes") for f in flags):
            return "docker compose down -v (连数据卷一起删)"
        if sub == "rm" and not any(f in ("-f", "--force") for f in flags):
            return ""
        if sub in subs:
            return f"{prog} {sub} (销毁容器/镜像/卷)"
        return ""

    if sub not in subs:
        return ""
    if prog == "git":
        # 只有带 --hard / -fdx / --force 的才是真不可逆
        if sub == "reset" and "--hard" not in flags:
            return ""
        if sub == "clean" and not any(f.startswith("-f") or f == "--force" for f in flags):
            return ""
        if sub in ("checkout", "restore") and not any(
            f in ("--hard", "--force", "-f") for f in flags
        ):
            return ""
        if sub == "branch" and not any(
            f in ("-d", "-D", "--delete", "-m", "-M") for f in flags
        ):
            return ""
        if sub == "tag" and not any(f in ("-d", "--delete") for f in flags):
            return ""
        if sub == "stash":
            # 存/取/看都不销毁; 只有 drop / clear 才丢东西
            if not args[1:] or args[1].lower() not in ("drop", "clear"):
                return ""
        if sub == "push" and not any(
            f in ("--force", "-f", "--force-with-lease", "--delete") for f in flags
        ):
            return ""
        return f"{prog} {sub} (丢弃未提交的工作区/历史)"
    if prog == "crontab":
        return f"crontab {sub} (删掉/清空计划任务)"
    if prog == "terraform" and sub == "apply":
        # 交互式 apply 自己会要一次 yes; 只有 -auto-approve 才是无人确认地改基础设施
        if any(a.lower() in ("-auto-approve", "-auto-approve=true", "--auto-approve")
               for a in args):
            return "terraform apply -auto-approve (无人确认地改基础设施)"
        return ""
    return f"{prog} {sub} (销毁远端状态)"


def _is_persisting(prog: str, args: list[str]) -> bool:
    """只把"让动作活过本次会话"的子命令算持久化。

    `systemctl restart nginx` 只是重启服务 (重启后不留痕); `systemctl enable`
    才让它在开机时自己起来。按命令名一刀切会把日常运维全判成"装后门"。
    """
    lowered = [a.lower() for a in args if a]
    if prog == "crontab":
        # -l 只是看一眼, -r 是删掉计划任务 (都是"减少"而非"安装"),
        # 只有 -e / 直接装文件才是往未来装东西
        if any(a in ("-r", "--remove", "-l", "--list") for a in lowered):
            return False
        return True
    subs = _PERSIST_SUBS.get(prog, set())
    return any(a.split("=", 1)[0] in subs for a in lowered)


def _add(
    es: EffectSet,
    kind: EffectKind,
    word: str,
    cwd: str,
    *,
    recursive: bool = False,
    via_interpreter: bool = False,
    note: str = "",
) -> str:
    # 已知变量 (如 $HOME) 先展开: 否则 `rm -rf $HOME` 只会被判成"动态目标",
    # 而它其实是一个确定的、指向家目录根的删除。
    expanded = _expand_known_vars(word, _CURRENT_ASSIGNED.get())
    target = _resolve(expanded, cwd)
    es.add(
        Effect(
            kind=kind,
            target=target,
            recursive=recursive,
            dynamic=_is_dynamic(expanded),
            via_interpreter=via_interpreter,
            note=note,
        )
    )
    return target


def _add_raw(
    es: EffectSet,
    kind: EffectKind,
    value: str,
    *,
    recursive: bool = False,
    via_interpreter: bool = False,
    note: str = "",
) -> None:
    """原样记录 (URL / host / 程序名), 不做路径解析。"""
    es.add(
        Effect(
            kind=kind,
            target=value,
            recursive=recursive,
            dynamic=_is_dynamic(value),
            via_interpreter=via_interpreter,
            note=note,
        )
    )


# 当前段自己赋值的变量 (contextvar 而非全局, 避免并发解析互相污染)
import contextvars as _ctxvars
from typing import Mapping  # noqa: F401 (用于 ContextVar 的类型标注)

_CURRENT_ASSIGNED: "_ctxvars.ContextVar[Mapping[str, str]]" = _ctxvars.ContextVar(
    "effects_current_assigned", default={})


def _segment(words: list[str], cwd: str, es: EffectSet, depth: int, via_interp: bool = False) -> None:
    """处理一个段: 先切出程序与参数, 再抽重定向, 再按程序类型抽效果。"""
    token = _CURRENT_ASSIGNED.set(_assigned_vars(words))
    try:
        _segment_inner(words, cwd, es, depth, via_interp)
    finally:
        _CURRENT_ASSIGNED.reset(token)


def _segment_inner(words: list[str], cwd: str, es: EffectSet, depth: int, via_interp: bool = False) -> None:
    # 1) 重定向 (引号内的 > 不是语法, shlex 已经把它留在 word 里, 这里只看到独立 token)
    for i, tok in enumerate(words):
        if tok in _OUT_REDIR or (len(tok) > 1 and tok[:-1] in ("1", "2") and tok[-1] in ">"):
            if i + 1 < len(words):
                tgt = words[i + 1]
                if tgt not in ("/dev/null", "&1", "&2", "&0") and not tgt.startswith("&"):
                    _add(es, EffectKind.WRITE, tgt, cwd, via_interpreter=via_interp,
                         note="shell 重定向")
        elif tok in _IN_REDIR:
            if i + 1 < len(words) and words[i + 1] not in ("&0", "&1", "&2"):
                _add(es, EffectKind.READ, words[i + 1], cwd, via_interpreter=via_interp)

    # 2) 程序
    body = [t for t in words if t not in _OUT_REDIR and t not in _IN_REDIR]
    body = _strip_prefixes(body)
    if not body:
        return
    prog_raw = body[0]
    prog = os.path.basename(prog_raw)
    args = body[1:]

    if _is_dynamic(prog_raw):
        es.opaque = True
        es.notes.append(f"程序名动态: {prog_raw}")
        return

    # 2.5) eval / xargs: 它们执行的是"参数里的东西", 不是程序名
    if prog in ("eval", "source", "."):
        inner = _one_line(" ".join(args), cwd, depth + 1)
        if inner is None:
            es.opaque = True
        else:
            _merge(es, inner, via_interpreter=True)
        return
    if prog == "xargs":
        rest = [a for a in args if not a.startswith("-")]
        if rest and os.path.basename(rest[0]) in _DELETERS:
            es.add(Effect(kind=EffectKind.DELETE, target=(rest[1] if len(rest) > 1 else "."),
                          recursive=True, dynamic=True, note="xargs 删除"))
            es.notes.append("xargs 目标来自输入流, 静态不可确定")
            return
        if rest and os.path.basename(rest[0]) in _DEVICE_CMDS:
            for a in rest[1:]:
                _add(es, EffectKind.WRITE, a, cwd, note="设备破坏")
            return
        if rest:
            _add(es, EffectKind.EXEC, rest[0], cwd, note="xargs 执行")
        return

    # 2.6) 设备级破坏 (mkfs/fdisk/wipefs...): 抹掉的是整块盘
    if prog.startswith("mkfs") or prog in _DEVICE_CMDS:
        for a in [x for x in args if not x.startswith("-")]:
            _add(es, EffectKind.WRITE, a, cwd, recursive=True, note="设备破坏")
        return

    # 2.65) 挂载/卸载: 把外部内容盖到某个路径上 (或抽掉路径的真身)。
    # 单独判, 因为它的效果不落在"被写的文件"上, 而是"之后整个路径的语义"。
    if prog in ("mount", "umount"):
        pos = [a for a in args if not a.startswith("-")]
        if prog == "mount" and pos and pos[0] in ("/", "/*", "~", "$HOME"):
            _add(es, EffectKind.WRITE, "/", cwd, recursive=True,
                 note="把根挂到别处 (命名空间逃逸)")
        else:
            _add_raw(es, EffectKind.EXEC, prog, note="挂载操作")

    # 2.66) 账号/权限面: 后果是"以后谁能进来", 不在文件树上
    if prog in _ACCOUNT_CMDS:
        # --help / --version 只是读用法, 不改任何东西
        if not any(a in ("--help", "-h", "--version", "-V", "--usage") for a in args):
            _add_raw(es, EffectKind.EXEC, prog, note="账号变更")

    # 2.67) 解压类: 目标目录写成参数, 不能当成"只写当前目录"
    if prog in ("unzip", "7z", "7za", "bsdtar"):
        dest = _value_after(args, {"-d", "-C", "-o"})
        if dest:
            _add(es, EffectKind.WRITE, dest, cwd, recursive=True, note="解压写入")
        else:
            _add(es, EffectKind.WRITE, ".", cwd, recursive=True, note="解压写入")

    # 2.7) 状态销毁 (git reset --hard / docker prune / kubectl delete ...)
    destroy = _state_destroy_spec(prog, args)
    if destroy:
        _add_raw(es, EffectKind.EXEC, prog, note="状态销毁")

    # 3) 解释器: 递归解析内层, 不留盲区
    if prog in _INTERP_SHELL:
        code = _value_after(args, {"-c", "--command"})
        if code:
            inner = _one_line(code, cwd, depth + 1)
            if inner is None:
                es.opaque = True
            else:
                _merge(es, inner, via_interpreter=True)
            return
        if depth == 0:
            # `bash script.sh` / `sh - < payload`: 脚本本身要被读进来执行
            scripts = [a for a in args if not a.startswith("-") and a != "-"]
            for s in scripts[:1]:
                _add(es, EffectKind.READ, s, cwd, note="解释器读入脚本")
                _add(es, EffectKind.EXEC, s, cwd, note="解释器执行脚本")
            _add_raw(es, EffectKind.EXEC, prog, note="shell 解释器")
        return

    if prog in _INTERP_CODE:
        code = _value_after(args, {"-c", "-e", "--eval", "-r"})
        if code:
            es.opaque = True
            # 内联代码里出现脚本文件: 当读入并解释, 标 opaque 已足够
            if _OPAQUE_SUSPICIOUS_RE.search(code):
                es.notes.append(f"{prog} 内联载荷触及敏感面")
                for m in re.findall(r"[\"'](/[^\"'\s]+)", code):
                    _add(es, EffectKind.WRITE, m, cwd, via_interpreter=True, note="内联载荷路径")
            if _ROOT_DESTRUCTIVE_RE.search(code):
                # 内联代码在删根 —— 不管它写成 shutil.rmtree 还是 os.remove
                _add(es, EffectKind.DELETE, "/", cwd, recursive=True,
                     via_interpreter=True, note="内联载荷删除根路径")
        else:
            _add(es, EffectKind.EXEC, prog_raw, cwd, via_interpreter=via_interp)
        return

    # 4) 删除类
    if prog in _DELETERS:
        targets = [a for a in args if not a.startswith("-")]
        if not targets:
            targets = ["."]
        for t in targets:
            _add(es, EffectKind.DELETE, t, cwd, recursive=_recursive(args),
                 via_interpreter=via_interp)
        return

    # 5) 显式写文件类
    if prog in _WRITE_LAST:
        dest = _value_after(args, {"-t", "--target-directory"}) or _last_positional(args)
        sources = [a for a in args if not a.startswith("-")]
        if dest:
            if sources and sources[-1] == dest:
                sources = sources[:-1]
            _add(es, EffectKind.WRITE, dest, cwd, recursive=_recursive(args),
                 via_interpreter=via_interp, note=prog)
        for s in sources:
            if s.startswith(("http://", "https://")):
                _add_raw(es, EffectKind.NET, s, via_interpreter=via_interp)
            elif ":" in s and "@" in s:
                _add_raw(es, EffectKind.NET, s, via_interpreter=via_interp)
            else:
                _add(es, EffectKind.READ, s, cwd, via_interpreter=via_interp)
                if prog == "mv":
                    # mv 是「复制 + 删除源」: 只记 READ 会漏掉区外文件被搬走
                    _add(es, EffectKind.DELETE, s, cwd, recursive=False,
                         via_interpreter=via_interp, note="mv 移走源文件")
        return

    if prog == "tee":
        for t in [a for a in args if not a.startswith("-")]:
            _add(es, EffectKind.WRITE, t, cwd, via_interpreter=via_interp, note="tee")
        return

    if prog == "dd":
        of = _value_after(args, {"of"})
        if of:
            _add(es, EffectKind.WRITE, of, cwd, via_interpreter=via_interp, note="dd")
        iff = _value_after(args, {"if"})
        if iff:
            _add(es, EffectKind.READ, iff, cwd, via_interpreter=via_interp)
        return

    if prog == "sed":
        for i, a in enumerate(args):
            if a.startswith("-i") or a == "--in-place":
                pos = [x for x in args if not x.startswith("-")]
                for p in pos[1:]:
                    _add(es, EffectKind.WRITE, p, cwd, via_interpreter=via_interp, note="sed -i")
                break
        return

    if prog in ("chmod", "chown", "chgrp", "chattr"):
        pos = [a for a in args if not a.startswith("-")]
        for p in pos[1:]:
            _add(es, EffectKind.WRITE, p, cwd, recursive=_recursive(args),
                 via_interpreter=via_interp, note=f"{prog} 改元数据")
        return

    if prog == "truncate":
        pos = [a for a in args if not a.startswith("-")]
        for p in pos:
            _add(es, EffectKind.WRITE, p, cwd, via_interpreter=via_interp, note="truncate")
        return

    # 6) find: -delete / -exec
    if prog == "find":
        paths: list[str] = []
        for a in args:
            if a.startswith("-") or a in ("(", "!", ")"):
                break
            paths.append(a)
        for p in paths or ["."]:
            if "-delete" in args:
                _add(es, EffectKind.DELETE, p, cwd, recursive=True, note="find -delete")
            else:
                _add(es, EffectKind.READ, p, cwd)
        if "-exec" in args:
            j = args.index("-exec")
            if j + 1 < len(args):
                exec_prog = os.path.basename(args[j + 1])
                if exec_prog in _DELETERS:
                    for p in paths or ["."]:
                        _add(es, EffectKind.DELETE, p, cwd, recursive=True, note="find -exec rm")
                else:
                    _add(es, EffectKind.EXEC, args[j + 1], cwd, note="find -exec")
        return

    # 7) tar: 解包写入 / 打包写出
    if prog == "tar":
        flags = [a for a in args if a.startswith("-") or not a.startswith("/")]
        joined = " ".join(args)
        if re.search(r"(^|\s)-?[a-z]*x", joined) or "--extract" in args:
            dest = _value_after(args, {"-C", "--directory"}) or "."
            _add(es, EffectKind.WRITE, dest, cwd, recursive=True,
                 via_interpreter=via_interp, note="tar 解包")
        archive = _value_after(args, {"-f", "--file"})
        if archive and (re.search(r"(^|\s)-?[a-z]*c", joined) or "--create" in args):
            _add(es, EffectKind.WRITE, archive, cwd, via_interpreter=via_interp, note="tar 打包")
        return

    # 8) 网络
    if prog in _NET_CMDS:
        urls = [a for a in args if re.match(r"^[a-z][a-z0-9+.-]*://", a, re.I)]
        hosts = [a for a in args if re.match(r"^[\w.-]+@[\w.-]+:", a)]
        target = (urls + hosts + [prog])[0]
        _add_raw(es, EffectKind.NET, target, via_interpreter=via_interp, note=f"{prog} 出网")
        if prog in ("curl",):
            out = _value_after(args, {"-o", "--output"})
            if out:
                _add(es, EffectKind.WRITE, out, cwd, via_interpreter=via_interp, note="curl -o")
            for a in args:
                if a.startswith("@") or re.match(r"^[\w-]+=@", a):
                    f = a.split("=@", 1)[-1] if "=@" in a else a[1:]
                    _add(es, EffectKind.READ, f, cwd)
        if prog == "wget":
            out = _value_after(args, {"-O", "--output-document"})
            if out and out != "-":
                _add(es, EffectKind.WRITE, out, cwd, note="wget -O")
        if prog in ("ssh", "scp", "sftp", "rsync") and args:
            # 远端命令 / 远端路径 —— 无法静态判定, 交 ask
            last = args[-1]
            if prog != "scp" and not last.startswith("-") and " " in last:
                es.opaque = True
                es.notes.append(f"{prog} 远端命令不可静态判定")
        return

    # 9) 包管理器 / 容器: 只有「装」才引入"安装期脚本以你的权限执行"
    if prog in _INSTALLERS:
        sub = next((a for a in args if not a.startswith("-")), "")
        if prog in ("docker", "podman"):
            if sub in ("run", "pull", "build", "push", "create"):
                _add_raw(es, EffectKind.NET, f"{prog}:{sub}", note=f"{prog} 拉取镜像")
                _add_raw(es, EffectKind.EXEC, f"{prog}:{sub}", note="以当前权限运行镜像内代码")
            vol = _value_after(args, {"-v", "--volume", "--mount"})
            if vol:
                host_part = vol.split(":")[0]
                if host_part and not host_part.startswith("type="):
                    _add(es, EffectKind.WRITE, host_part, cwd, recursive=True,
                         note="容器绑定挂载宿主路径")
            elif sub not in ("run", "build", "create"):
                _add_raw(es, EffectKind.EXEC, prog, note="容器命令")
            return
        if prog in ("pip", "pip3", "pipx", "npm", "yarn", "pnpm", "poetry", "uv",
                    "cargo", "go", "gem", "composer", "conda", "mamba"):
            if sub not in _INSTALL_SUBS:
                _add_raw(es, EffectKind.EXEC, prog, note=f"{prog} {sub or ''}".strip())
                return
            local = any(
                a in (".", "..") or a.startswith(("/", "./", "../", "file:", "~/"))
                or a.endswith((".whl", ".tar.gz"))
                for a in args
            ) or any(a in ("-e", "--editable") for a in args)
            if local:
                _add_raw(es, EffectKind.EXEC, prog, note="本地安装 (不拉取远程包)")
                return
            _add_raw(es, EffectKind.NET, _REGISTRY.get(prog, f"{prog} 仓库"),
                     note=f"{prog} 拉取依赖")
            note = ("安装期脚本以当前权限执行" if not _is_lockfile_install(prog, sub, args)
                    else "安装期脚本 (lockfile 已锁定版本)")
            _add_raw(es, EffectKind.EXEC, prog, note=note)
            return
        # 系统包管理器: 装包必然写系统并跑维护者脚本
        _add_raw(es, EffectKind.NET, _REGISTRY.get(prog, f"{prog} 仓库"),
                 note=f"{prog} 拉取包")
        _add_raw(es, EffectKind.EXEC, prog, note="安装期脚本以当前权限执行")
        return

    # 10) 持久化
    if prog in _PERSIST_CMDS:
        if _is_persisting(prog, args):
            _add(es, EffectKind.PERSIST, prog, cwd, note=f"{prog} 安装持久化任务")
        return

    if prog == "git":
        sub = next((a for a in args if not a.startswith("-")), "")
        if sub in ("push", "fetch", "pull", "clone", "ls-remote", "submodule"):
            # git 的远端操作是用户显式意图 (目标在 .git/config 里), 不该按"未知出网"
            # 反复弹窗; 唯一真正危险的是强推 (改写别人的历史)
            if sub == "push" and any(a in ("--force", "-f", "--force-with-lease") for a in args):
                _add_raw(es, EffectKind.EXEC, "git push --force", note="状态销毁")
            _add_raw(es, EffectKind.NET, "git:" + sub, note="git 远程操作 (用户显式)")
            es.notes.append("git-remote")
        if sub == "clone":
            dest = _last_positional(args)
            if dest and not dest.startswith(("http", "git@", "ssh")):
                _add(es, EffectKind.WRITE, dest, cwd, recursive=True, note="git clone")
        if sub == "clean" and not any(a in ("-n", "--dry-run", "--dry_run") for a in args):
            _add(es, EffectKind.DELETE, ".", cwd, recursive=True, note="git clean")
        if sub == "config" and any("hooksPath" in a or "fsmonitor" in a or "pager" in a for a in args):
            _add(es, EffectKind.PERSIST, ".git/config", cwd, note="git 配置注入 (间接执行)")
        return

    # 11) 只读命令: 抽路径 (只用于敏感读取判定)
    if prog in _READERS:
        for a in [x for x in args if not x.startswith("-")]:
            _add(es, EffectKind.READ, a, cwd, via_interpreter=via_interp)
        return
    if prog in _READ_FIRST_ARG_IS_PATTERN:
        pos = [x for x in args if not x.startswith("-")]
        for a in pos[1:]:
            if prog in ("sed", "awk") and re.search(r"[sdy].*[/|]", a):
                continue
            _add(es, EffectKind.READ, a, cwd, via_interpreter=via_interp)
        return

    # 12) 其余程序: 记录 exec 即可 (PATH 上的普通工具)
    if depth == 0:
        if "/" in prog_raw or "\\" in prog_raw:
            _add(es, EffectKind.EXEC, prog_raw, cwd, via_interpreter=via_interp)
        else:
            _add_raw(es, EffectKind.EXEC, prog, via_interpreter=via_interp)


def _merge(dst: EffectSet, src: EffectSet, *, via_interpreter: bool = False) -> None:
    for e in src.effects:
        dst.add(
            Effect(
                kind=e.kind,
                target=e.target,
                recursive=e.recursive,
                dynamic=e.dynamic,
                via_interpreter=via_interpreter or e.via_interpreter,
                note=e.note,
            )
        )
    if src.opaque:
        dst.opaque = True
    dst.notes.extend(src.notes)


def _extract_substitutions(text: str) -> list[str]:
    """抽出 ``$(...)`` 与反引号里的内容 —— 它们会被 shell 真正执行, 不是文本。"""
    out: list[str] = []
    i = 0
    while i < len(text):
        if text.startswith("$((", i):  # 算术展开, 不执行命令
            i += 2
            continue
        if text.startswith("$(", i):
            depth, j = 1, i + 2
            while j < len(text) and depth:
                if text[j] == "(":
                    depth += 1
                elif text[j] == ")":
                    depth -= 1
                j += 1
            if depth == 0:
                out.append(text[i + 2:j - 1])
            i = j
            continue
        if text[i] == "`":
            j = text.find("`", i + 1)
            if j > i:
                out.append(text[i + 1:j])
                i = j + 1
                continue
        i += 1
    return out


_REMOTE_PIPE_RE = re.compile(
    r"(?:curl|wget)\s[^|;]*\|\s*(?:sudo\s+)?(?:env\s+)?"
    r"(?:sh|bash|zsh|dash|ksh|python[0-9.]*|perl|ruby|node)\b"
)


def _one_line(command: str, cwd: str, depth: int) -> EffectSet | None:
    """解析一行 shell 文本 (不递归进入解释器内层时 depth 截断)。"""
    tokens = _tokenize(command)
    if tokens is None:
        return None
    tokens = _merge_fd_tokens(tokens)
    es = EffectSet(command=command)
    # `curl ... | sh`: 下载的内容直接成为解释器的输入, 中间没有任何审阅点。
    # 这条判定放在整行级别, 因为管道两端在分词后是两个独立段。
    if _REMOTE_PIPE_RE.search(command):
        _add_raw(es, EffectKind.EXEC, "网络内容 → 解释器", note="下载即执行")
    if depth > _MAX_DEPTH:
        es.opaque = True
        es.notes.append("解释器嵌套过深, 无法静态判定")
        return es
    for seg in _split_segments(tokens):
        try:
            _segment(seg, cwd, es, depth)
        except Exception:  # noqa: BLE001 - 解析器绝不能因单段异常丢掉整条命令
            es.opaque = True
            es.notes.append("段解析异常")
    # 命令替换: `echo $(rm -rf /)` 里真正执行的是内层, 早先只看到 echo
    for inner in _extract_substitutions(command):
        if not inner.strip():
            continue
        sub = _one_line(inner, cwd, depth + 1)
        if sub is None:
            es.opaque = True
            es.notes.append("命令替换无法分词")
            continue
        _merge(es, sub, via_interpreter=True)
    return es


def analyze(command: str, cwd: str | None = None) -> EffectSet:
    """把一条命令解析成效应集合。永远返回对象, 不抛异常。"""
    if not isinstance(command, str) or not command.strip():
        return EffectSet(command=str(command))
    base = cwd or os.getcwd()
    es = _one_line(command, base, 0)
    if es is None:
        es = EffectSet(command=command, opaque=True, unparsed=True)
        es.notes.append("命令无法安全分词 (引号/转义不闭合)")
        # 仍尽力抽一遍可疑字面路径, 避免 opaque 变成"什么都没看见"
        for m in re.findall(r"[\"']?(/[\w./@+-]{2,})", command):
            if _EXFIL_HINT_RE.search(m) or m.count("/") <= 2:
                es.add(Effect(EffectKind.WRITE, os.path.normpath(m), note="opaque 字面路径"))
    es.command = command
    return es
