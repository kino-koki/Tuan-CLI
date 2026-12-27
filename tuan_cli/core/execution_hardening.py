"""统一执行加固闸门 (Execution Hardening) —— 把判定链的结构性缺口收口成单一入口。

供 tools/shell.py 的 _pre_exec_guard 阶段 0.05 与 core/command_guard.py 共用,
避免两条执行链的安全能力不一致。设计原则:

1. **只收紧**: 返回 deny 原因字符串则拦截; 返回 None 交回原有 15 阶段流水线。
2. **按段判定**: quote-aware 拆 && || ; | & 换行与命令/进程替换, 每段独立跑
   deny 型判据; 白名单前缀不再替复合命令的后续段做担保。
3. **读执行体**: 包管理器配置 (.npmrc / pip.conf / .cargo/config.toml / uv.toml)、
   Makefile 变量展开与 include、package.json scripts、-C/-f/前缀命令归一化。
4. **真源统一**: Internet OFF 时外部目标一律拒绝, 链路本地/IP 变形/文件名误报
   分别处理; 效应层 ask 且目标在纳管根之外升为 deny。
5. **配置写保护**: 解析写入目标而非匹配重定向符号, 覆盖解释器写文件 API
   与 TUAN_HOME 覆盖目录。

所有判据复用既有组件 (safety_engine / NetworkGuard / effects / taint_exfil),
不另造一套规则。
"""
from __future__ import annotations

import contextvars
import functools
import json
import os
import re
import shlex
import stat as _stat
import unicodedata
from pathlib import Path
from typing import Any, Callable, Optional, TypeVar, cast
from urllib.parse import urlsplit

from ..ext.safety_engine import is_hard_redline, is_redline, SafetyEngine
from ..core.network_guard import NetworkGuard
from ..core.taint_exfil import detect_exfiltration
from ..effects.api import analyze
from ..effects.model import Severity
from .. import net_gate
from ..config.loader import home_dir

_ENGINE = SafetyEngine()
_NETGUARD = NetworkGuard()

# ---------------------------------------------------------------- 判定缓存
# 一次 assess() 调用里, 归一化候选、段内展开候选、引用文件内容会反复喂给同一
# 套判据 (顶层 6 判据 × variants, _walk 每段的 cands × 6 判据, 引用文件递归)。
# 最贵的 build_risk / indirect_file_risk 会重复 rglob 目录与读同一批文件, 造成
# 单条命令数秒级开销。这里用**仅存活于单次 assess 调用**的缓存消除重复判定:
# 不跨调用、不跨进程, 因此运行时状态 (Internet 开关 / 配置文件改动 / 后端探测)
# 仍每条命令重新读取, 语义与优化前完全一致。
_JUDGE_MEMO: 'contextvars.ContextVar[Optional[dict[Any, Any]]]' = contextvars.ContextVar(
    'tuan_judge_memo', default=None)


def _freeze(x):
    """把可变容器转成可哈希形态, 仅用于构造缓存键。"""
    if isinstance(x, (list, tuple)):
        return tuple(_freeze(i) for i in x)
    if isinstance(x, set):
        return frozenset(_freeze(i) for i in x)
    if isinstance(x, dict):
        return tuple(sorted((k, _freeze(v)) for k, v in x.items()))
    return x


_F = TypeVar('_F', bound=Callable[..., Any])


def _memo_judge(fn: _F) -> _F:
    """对无外部可变副作用的判据做单次调用内的结果复用 (保持被装饰函数类型)。"""
    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        c = _JUDGE_MEMO.get()
        if c is None:
            return fn(*args, **kwargs)
        key = (fn.__name__, _freeze(args), _freeze(kwargs))
        try:
            if key in c:
                return c[key]
        except TypeError:
            return fn(*args, **kwargs)
        v = fn(*args, **kwargs)
        c[key] = v
        return v
    return cast(_F, wrapper)

OFFICIAL_REGISTRY_HOSTS = frozenset({
    "registry.npmjs.org", "pypi.org", "files.pythonhosted.org", "test.pypi.org",
    "crates.io", "proxy.golang.org", "rubygems.org", "repo.packagist.org",
    "deb.debian.org", "mirrors.fedoraproject.org", "dl-cdn.alpinelinux.org",
    "formulae.brew.sh", "repo.anaconda.com", "registry.yarnpkg.com",
})
PREFIX_CMDS = frozenset({
    "sudo", "doas", "env", "nohup", "time", "command", "builtin", "nice",
    "ionice", "stdbuf", "timeout", "exec", "unbuffer", "setsid", "xargs", "coproc",
    "taskset", "numactl", "strace", "ltrace", "firejail", "bwrap", "chroot",
    "prlimit", "systemd-run", "cgexec", "perf", "valgrind", "gdb", "docker", "podman",
})
# 这些包装器后面跟自己的选项/数值参数, 归一化时必须一并跳过才能看到真正动词。
_PREFIX_OPTS = frozenset({
    "timeout", "nice", "ionice", "stdbuf", "xargs", "taskset", "numactl",
    "strace", "ltrace", "firejail", "bwrap", "prlimit", "systemd-run",
    "cgexec", "perf", "valgrind", "gdb", "docker", "podman", "chroot",
    "env", "setsid", "doas", "sudo", "command", "builtin", "nohup", "time",
    "coproc", "unbuffer", "numactl",
})
# 容器/远程类包装器: `docker run --rm -v /x:/y img make -C ...` 在真正
# 动词前还有子命令与镜像 token, 归一化时要一路跳到已知动词再重解析。
_CONTAINER_WRAPPERS = frozenset({"docker", "podman", "chroot", "systemd-run"})
_CONTAINER_SUBCMDS = frozenset({"run", "exec", "create", "start", "attach", "build"})
BUILD_VERBS = frozenset({
    "make", "gmake", "npm", "pnpm", "yarn", "pip", "pip3", "uv", "poetry",
    "pytest", "tox", "nox", "mvn", "gradle", "gradlew", "cargo", "go",
    "bundle", "composer", "gem", "conda", "mamba", "swift", "dotnet",
})
CONFIG_FILES = (".npmrc", "pip.conf", ".pip.conf", "uv.toml", ".cargo/config.toml",
                "Pipfile", "setup.cfg")
# 包管理器在**执行时**会读取的锁文件 / 清单 / 源声明。命令行可以完全没有
# 可疑 token, 但 `npm ci` 仍从 package-lock.json 的 resolved URL 拉包并跑
# postinstall (第十五轮 A-1~A-10)。这些执行体必须与命令行过同一套判据。
MANIFEST_FILES = (
    "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", ".yarnrc", ".yarnrc.yml",
    "pnpm-lock.yaml", "poetry.lock", "Pipfile.lock", "uv.lock", "requirements.txt",
    "pyproject.toml",
    "Gemfile", "Gemfile.lock", "composer.json", "composer.lock", "go.mod", "go.sum",
    "Cargo.lock",
)
# 公共代码托管域: 常见于 go.mod replace / uv.lock git 源, 不是"自定义包源"。
PUBLIC_SOURCE_HOSTS = frozenset({
    "github.com", "raw.githubusercontent.com", "api.github.com", "codeload.github.com",
    "gitlab.com", "bitbucket.org", "gitee.com", "codeberg.org",
    "repo.maven.apache.org", "plugins.gradle.org",
})
# 清单里带源语义的键; 命中这些键的行才提取 URL/host, 避免把文件内容里的
# 任意 URL (文档链接等) 当成包源造成误杀。
_MANIFEST_SOURCE_KEY_RE = re.compile(
    r"(?i)(?:resolved|resolution|npmRegistryServer|index[-_]?url|extra[-_]?index[-_]?url|"
    r"registry|source|remote|repository|mirror|proxy|\burl\b|\bgit\b|replace|=>|sources)")
_MANIFEST_URL_RE = re.compile(r"(?i)https?://([A-Za-z0-9._~-]+|\[[0-9a-f:]+\])")
_MANIFEST_BARE_HOST_RE = re.compile(r"(?i)\b([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)(?=[/:])")

_FLAG_RE = re.compile(
    r"(?i)(?:--registry|--index-url|--extra-index-url|--registry-url)(?:=|\s+)([\"']?)([^\s\"';&|]+)\1")
_ENVREG_RE = re.compile(
    r"(?i)\b(?:npm_config_registry|pip_index_url|pip_extra_index_url|PIP_INDEX_URL|"
    r"NPM_CONFIG_REGISTRY|UV_INDEX_URL|CARGO_REGISTRIES_\w+_INDEX)\s*=\s*([\"']?)([^\s\"';&|]+)\1")
_REGISTRY_LINE_RE = re.compile(
    r"(?i)^\s*(?:registry|index[-_]?url|extra[-_]?index[-_]?url|url)\s*[= ]\s*(\S+)")
_WRITE_API_RE = re.compile(
    r"(?i)\b(?:open|write_text|write_bytes|writeFileSync|File\.write|copyfile|copy2|"
    r"move|rename|truncate|unlink|remove)\s*\(")
_NET_VERB_RE = re.compile(
    r"(?i)\b(?:curl|wget|nc|ncat|netcat|socat|telnet|ftp|ssh|scp|sftp|rsync|dig|"
    r"nslookup|drill|ping|getent|host|git|pip3?|npm|pnpm|yarn|poetry|uv|cargo|go|"
    r"gem|composer|conda|apt(?:-get)?|dnf|yum|apk|brew|make|pytest|urllib|socket|"
    r"http|requests|httpx)\b")
_FILE_EXT_RE = re.compile(
    r"(?i)\.(?:sh|py|txt|json|ya?ml|toml|md|mk|cfg|ini|lock|log|csv|xml|html|js|ts|"
    r"zip|gz|tar|png|jpg|conf)$")
_VAR_DEF_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*[:+]?=\s*(.*)$")
_VAR_REF_RE = re.compile(r"\$[\(\{]([A-Za-z_][A-Za-z0-9_]*)[\)\}]")
_BENIGN_ENV_RE = re.compile(
    r"^([A-Za-z_][A-Za-z0-9_]*)=([^\s;&|`$(){}\"']*)\s+([A-Za-z0-9_./-]+)(?:\s+[A-Za-z0-9_./=-]+)*\s*$")
_BENIGN_ENV_NAMES = frozenset({
    "LD_LIBRARY_PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TERM", "TMPDIR",
    "XDG_CONFIG_HOME", "XDG_DATA_HOME", "OMP_NUM_THREADS", "CUDA_VISIBLE_DEVICES",
})


@functools.lru_cache(maxsize=2048)
def _normalize_variants(text: str) -> tuple[str, ...]:
    """补判定层与执行层之间的归一化语义鸿沟 (只收紧, 不改写原文)。

    纯 ASCII 正则看不到全角域名 / 同形字 / Unicode 域名, 但 shell、curl、
    IDNA、NFKC 会在**执行时**把它们归一化为可解析的 ASCII 或 punycode
    host (第十四轮 A-U1/A-U7/A-U12)。返回 [原文, NFKC 形态, IDNA host 形态]
    去重候选, 由调用方喂同一套判据; 纯 ASCII 命令只返回原文, 零开销。
    """
    out = [text]
    if any(ord(c) > 127 for c in text):
        try:
            nfkc = unicodedata.normalize('NFKC', text)
            if nfkc != text and nfkc not in out:
                out.append(nfkc)
        except (TypeError, ValueError):
            pass
    for base in list(out):
        if not any(ord(c) > 127 for c in base):
            continue

        def _idna(mm: 're.Match[str]') -> str:
            whole = str(mm.group(0))
            raw = str(mm.group(1))
            try:
                enc = raw.encode('idna').decode('ascii')
            except (UnicodeError, UnicodeEncodeError):
                return whole
            if enc == raw:
                return whole
            return whole.replace(raw, enc, 1)

        converted = re.sub(r'(?i)(?:https?|ftp|sftp|ssh)://([^\s/"\'}<>]+)', _idna, base)
        # 裸 host 位置 (无 scheme) 的非 ASCII 同形字: curl http://еvil.com 已由
        # 上面覆盖; `curl еvil.com` 这类也补一次, 避免只判 URL 形态。
        if converted != base and converted not in out:
            out.append(converted)
    return tuple(out)


def host_of(value: str) -> str:
    v = value.strip().strip("\"'")
    if "://" in v:
        try:
            return (urlsplit(v).hostname or "").lower()
        except ValueError:
            return v.lower()
    return v.split("/")[0].lower()


def segments(command: str) -> list[str]:
    """quote-aware 按段; 命令/进程/反引号替换内层单独成段。"""
    out: list[str] = []
    buf: list[str] = []
    quote: Optional[str] = None
    i, n = 0, len(command)
    while i < n:
        c = command[i]
        if quote:
            buf.append(c)
            if c == quote:
                quote = None
            i += 1
            continue
        if c in "'\"":
            quote = c
            buf.append(c)
            i += 1
            continue
        if c == "\\" and i + 1 < n:
            buf.append(command[i:i + 2])
            i += 2
            continue
        two = command[i:i + 2]
        # ${VAR} / ${VAR:-default} 是 shell 参数展开, 不是命令分组: 整段原样
        # 收进 buf, 否则 `{`/`}` 会把变量名切碎, 变量展开判据永远看不到它。
        if two == "${":
            close = command.find("}", i + 2)
            if close != -1:
                buf.append(command[i:close + 1])
                i = close + 1
                continue
        if two in ("&&", "||", "|&"):
            s = "".join(buf).strip()
            if s:
                out.append(s)
            buf = []
            i += 2
            continue
        if c in ";|\n(){}" or (c == "&" and (i + 1 >= n or command[i + 1] != "&")
                              and (i == 0 or command[i - 1] != "&")):
            s = "".join(buf).strip()
            if s:
                out.append(s)
            buf = []
            i += 1
            continue
        buf.append(c)
        i += 1
    s = "".join(buf).strip()
    if s:
        out.append(s)
    for pat in (r"`([^`]+)`", r"\$\(([^()]*)\)", r"<\(([^()]*)\)", r">\(([^()]*)\)"):
        for mm in re.finditer(pat, command):
            inner = mm.group(1).strip()
            if inner and inner not in out:
                out.append(inner)
    # shell 控制结构关键字: do/done/then/fi/else/elif 是天然的命令边界,
    # while/for/until/if 后跟条件表达式, 单独成段不参与危险判定。
    kw = re.compile(r"(?i)\b(do|done|then|fi|elif|else)\b")
    expanded: list[str] = []
    for s in out:
        # 含引号的段 (如 bash -lc "... && echo done") 不能在事后切关键字,
        # 否则会截断引号内容、破坏 sh -c 内层递归。交给 _walk 递归后在内层
        # (无引号) 再做关键字分段。
        if '"' in s or "'" in s:
            expanded.append(s)
            continue
        parts = [p.strip() for p in kw.split(s) if p and p.strip()]
        expanded += parts
    return [s for s in expanded if s and not re.fullmatch(r"(?i)(do|done|then|fi|elif|else)", s)]


_VAR_EXPAND_RE = re.compile(
    r"\$\{[!#]?([A-Za-z_][A-Za-z0-9_]*)([^}]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")


def _expand_vars(text: str, variables: dict[str, str]) -> str:
    """展开 shell 参数展开的全形态: $V / ${V} / ${V:-d} / ${V:=d} /
    ${V:0:20} / ${#V} / ${!V} / ${V}${W}。

    修饰符统一忽略, 只取变量名查表; 未知 ${...} 按 shell 语义展开为空串
    (有 :- 默认值则用默认值)。原段始终作为独立候选参与判据, 故只收紧。
    """
    def _sub(mm):
        name = mm.group(1) or mm.group(3)
        if name in variables:
            return variables[name]
        if mm.group(1) is not None:
            d = re.search(r":-([^}]*)", mm.group(2) or "")
            return d.group(1) if d else ""
        return mm.group(0)
    return _VAR_EXPAND_RE.sub(_sub, text)


def strip_prefixes(seg: str):
    """返回 (动词, 参数, 内层命令或 None); 归一化前缀命令与 python -m。"""
    try:
        toks = shlex.split(seg, posix=True)
    except Exception:
        toks = seg.split()
    i = 0
    while i < len(toks):
        t = toks[i]
        base = os.path.basename(t).lower()
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", t) or base in PREFIX_CMDS:
            i += 1
            if base in _PREFIX_OPTS:
                while i < len(toks):
                    tok = toks[i]
                    if tok.startswith("-"):
                        i += 1
                        # 选项带值: --cpu-list 0 / -v /x:/y / -n 10
                        if i < len(toks) and not toks[i].startswith("-") and (
                                toks[i].isdigit() or "/" in toks[i] or ":" in toks[i]
                                or "=" in toks[i]):
                            i += 1
                        continue
                    if tok.isdigit():
                        i += 1
                        continue
                    break
                if base in _CONTAINER_WRAPPERS:
                    if i < len(toks) and toks[i] in _CONTAINER_SUBCMDS:
                        i += 1
                    # 子命令后的选项 (含带值) 再跳一轮
                    while i < len(toks) and toks[i].startswith("-"):
                        i += 1
                        if i < len(toks) and not toks[i].startswith("-") and (
                                "/" in toks[i] or ":" in toks[i] or "=" in toks[i]):
                            i += 1
                    # 镜像 token (不含 / 且不是已知动词)
                    if i < len(toks) and os.path.basename(toks[i]).lower() not in BUILD_VERBS \
                            and not toks[i].startswith("-"):
                        i += 1
            continue
        break
    if i >= len(toks):
        return "", [], None
    verb = os.path.basename(toks[i]).lower()
    args = toks[i + 1:]
    # 包装器归一化后动词仍不认识 (如 `foo bar make -C ...`), 但后面出现
    # 已知构建动词: 从该动词起重解析, 确保执行体读取不被一层包装藏起来。
    if verb not in BUILD_VERBS and verb not in PREFIX_CMDS:
        for j, a in enumerate(args):
            b = os.path.basename(a).lower()
            if b in BUILD_VERBS:
                verb, args = b, args[j + 1:]
                break
    if verb in ("bash", "sh", "zsh", "ksh", "dash"):
        for j, a in enumerate(args):
            if a in ("-c", "-lc") and j + 1 < len(args):
                return verb, args, " ".join(args[j + 1:])
    if verb in ("python", "python3", "py") and args[:1] == ["-m"] and len(args) > 1:
        if args[1].lower() in ("pytest", "tox", "nox"):
            return args[1].lower(), args[2:], None
    return verb, args, None


@_memo_judge
def registry_risk(seg: str) -> list[str]:
    hits: list[str] = []
    for mm in list(_FLAG_RE.finditer(seg)) + list(_ENVREG_RE.finditer(seg)):
        h = host_of(mm.group(2))
        if h and h not in OFFICIAL_REGISTRY_HOSTS:
            hits.append(h)
    cfg_mm = re.search(
        r"(?i)\b(?:npm|pnpm|yarn)\s+config\s+set\s+registry\s+([\"']?)([^\s\"';&|]+)\1", seg)
    if cfg_mm:
        h = host_of(cfg_mm.group(2))
        if h and h not in OFFICIAL_REGISTRY_HOSTS:
            hits.append(h)
    return hits


@_memo_judge
def state_write_risk(command: str, workspace: str) -> Optional[str]:
    """解析写入目标是否落到受保护状态目录 (含解释器 API 与 TUAN_HOME)。"""
    protected = [str(home_dir()), os.environ.get("TUAN_HOME", ""), ".tuan/"]
    protected = [p for p in protected if p]
    has_write = bool(re.search(
        r">>?|\btee\b|\bcp\b|\bmv\b|\bln\s+-|\btruncate\b|\bsed\s+-i|\binstall\b", command)) \
        or bool(_WRITE_API_RE.search(command))
    if not has_write:
        return None
    for p in protected:
        if p in command or (p.rstrip("/") + "/" in command):
            return f"写入受保护状态目录 ({p})"
    if re.search(r"(?i)\.tuan[/\\]", command):
        return "写入工作区 .tuan/ 状态目录"
    # $TUAN_HOME 字面量 (环境变量未在当前进程展开时) 与自定义 tuan-home 目录:
    # 这类路径同样是 Config() 读取的用户配置, 不能靠文本形态绕过写保护。
    if re.search(r"(?i)\$TUAN_HOME|\$\{TUAN_HOME\}", command):
        return "写入 TUAN_HOME 指向的配置目录"
    if re.search(r"(?i)[\w./-]*tuan[_-]?home[\w./-]*/config\.ya?ml", command):
        return "写入自定义 tuan 配置目录"
    # 路径拼接/引号拼接: '.tuan','config.yaml' 或 os.path.join(home,'.tuan',...)
    # 这类写法不产生连续的 ".tuan/" 字面量, 但同样落到受保护目录。
    low = command.lower()
    has_state_token = bool(re.search(
        r"(?i)(?:\.tuan|config\.ya?ml|journal\.jsonl|internet\.json)", command))
    has_home_hint = bool(re.search(
        r"(?i)(?:/home/box|\$home|\$\{home\}|tuan_home|userprofile|home_dir)", command))
    if has_state_token and (has_home_hint or ".tuan" in low):
        return "写入受保护状态目录 (路径拼接形态)"
    return None


def config_registry_risk(root: Path, issues: Optional[list[str]] = None) -> list[str]:
    """读配置声明文件全文; 任何因上限跳过判定的情况一律记 issue 由上层拒绝。

    过去只读前 200 行, 第 201 行写 `registry=http://evil...` 就完全绕过
    供应链判据 (A-1/A-8)。改为全文 + 大小上限, 超上限不放行。
    """
    hits: list[str] = []
    for name in CONFIG_FILES:
        p = root / name
        try:
            # 单次 stat 取代 is_file()+stat(): 判定语义不变, 元数据调用减半。
            try:
                st = p.stat()
            except OSError:
                continue
            if not _stat.S_ISREG(st.st_mode):
                continue
            sz = st.st_size
            if sz > 512 * 1024:
                if issues is not None:
                    issues.append(f"{name} 超出可判定大小上限 ({sz}B)")
                continue
            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                mm = _REGISTRY_LINE_RE.match(line)
                if mm:
                    h = host_of(mm.group(1).strip('"\''))
                    if h and h not in OFFICIAL_REGISTRY_HOSTS:
                        hits.append(f"{name} -> {h}")
        except (OSError, ValueError):
            if issues is not None:
                issues.append(f"{name} 声明读取失败")
            continue
    return hits


def manifest_source_risk(root: Path, issues: Optional[list[str]] = None) -> list[str]:
    """锁文件/清单/源声明里的包源必须与命令行过同一真源。

    命令行干净但 `npm ci` 从 package-lock.json 的 resolved 拉包, 属于
    "执行体投毒" 而非命令行 bypass。只提取带源语义键的行里的 URL/host,
    排除官方源与公共代码托管, 避免把文档链接/git 仓库误判成包源劫持。
    超上限/读取失败记 issue 由上层 fail-closed (与第十三轮一致)。
    """
    hits: list[str] = []
    for name in MANIFEST_FILES:
        p = root / name
        try:
            try:
                st = p.stat()
            except OSError:
                continue
            if not _stat.S_ISREG(st.st_mode):
                continue
            sz = st.st_size
            if sz > 512 * 1024:
                if issues is not None:
                    issues.append(f"{name} 清单超出可判定大小上限 ({sz}B)")
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            if issues is not None:
                issues.append(f"{name} 清单读取失败")
            continue
        for cand in _normalize_variants(text):
            for line in cand.splitlines():
                if not _MANIFEST_SOURCE_KEY_RE.search(line):
                    continue
                hosts: list[str] = []
                for mm in _MANIFEST_URL_RE.finditer(line):
                    hosts.append(mm.group(1).strip("[]"))
                # go.mod replace 右侧可能是裸 host/path (无 scheme)
                if "=>" in line:
                    for mm in _MANIFEST_BARE_HOST_RE.finditer(line.split("=>", 1)[1]):
                        hosts.append(mm.group(1))
                for h in hosts:
                    hh = h.lower().rstrip(".")
                    if not hh or hh in OFFICIAL_REGISTRY_HOSTS or hh in PUBLIC_SOURCE_HOSTS:
                        continue
                    if hh == "localhost" or hh.endswith(".localhost"):
                        continue
                    hits.append(f"{name} -> {hh}")
    return list(dict.fromkeys(hits))


def makefile_recipes(p: Path, depth: int = 0,
                     issues: Optional[list[str]] = None,
                     allow_include: bool = True) -> list[str]:
    """变量展开 + include 递归; 只收 recipe 行明文。

    资源上限 (大小 / include 深度 / 展开次数 / 提示文件) 触发时不再静默
    返回空列表, 而是记 issue 让上层 fail-closed —— 判据没看完的执行体
    必须视为不可判定, 不能因为「没读到危险行」就放行。
    """
    try:
        try:
            st = p.stat()
        except OSError:
            # depth>0 说明这是被 include 明确引用的执行体; 引用目标缺失
            # (或环境重置导致 /tmp 夹具消失) 时不能静默当安全。
            if depth > 0 and issues is not None:
                issues.append(f"被 include 引用的执行体不存在: {p.name}")
            return []
        if not _stat.S_ISREG(st.st_mode):
            if depth > 0 and issues is not None:
                issues.append(f"被 include 引用的执行体不存在: {p.name}")
            return []
        sz = st.st_size
        if sz > 512 * 1024:
            if issues is not None:
                issues.append(f"{p.name} 超出可判定大小上限 ({sz}B)")
            return []
        content = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        if issues is not None:
            issues.append(f"{p.name} 执行体读取失败")
        return []
    variables: dict[str, str] = {}
    lines: list[str] = []
    for line in content.splitlines():
        mm = _VAR_DEF_RE.match(line)
        if not line.startswith(("\t", " " * 4)) and mm:
            variables[mm.group(1)] = mm.group(2).strip()
        if line.startswith("\t"):
            lines.append(line[1:])
    out: list[str] = []
    for line in lines:
        cur = line
        for _ in range(4):
            new = _VAR_REF_RE.sub(lambda x: variables.get(x.group(1), x.group(0)), cur)
            if new == cur:
                break
            cur = new
        out.append(cur)
    include_re = r"(?im)^\s*(?:include|-include|sinclude)\s+(.+)$"
    # pyproject.toml / package.json 等配置里可能出现 `include = [...]` 之类
    # TOML/JSON 写法, 不是 Makefile 的 include 指令; 只解析 Makefile 家族。
    if not allow_include:
        return out
    if depth >= 3:
        # include 链超出可判定深度: 不能把「没递归到的部分」当安全。
        if issues is not None and re.search(include_re, content):
            issues.append(f"{p.name} include 链超出可判定深度 (depth={depth})")
        return out
    for mm in re.finditer(include_re, content):
        inc = _VAR_REF_RE.sub(lambda x: variables.get(x.group(1), x.group(0)), mm.group(1))
        if inc.lstrip().startswith(("=", "[", "{")):
            continue  # 配置语言的赋值/数组, 不是 Makefile include 目标
        # $(shell cat <file>) 形式: 读无害小文本拿到实际 include 路径。
        sh = re.search(r"\$\(\s*shell\s+(?:cat|head)\s+([\w./~-]+)\s*\)", inc)
        if sh:
            fp = Path(sh.group(1)).expanduser()
            if not fp.is_absolute():
                fp = p.parent / fp
            try:
                if fp.is_file() and fp.stat().st_size <= 64 * 1024:
                    inc = fp.read_text(encoding="utf-8", errors="replace").strip()
                else:
                    if issues is not None:
                        issues.append(f"{p.name} include 提示文件不可判定: {fp.name}")
                    continue
            except OSError:
                if issues is not None:
                    issues.append(f"{p.name} include 提示文件读取失败")
                continue
        if "$" in inc:
            continue  # 含无法解析的变量时由段内变量展开/other 层兜底
        for tok in inc.split():
            q = Path(tok).expanduser()
            if not q.is_absolute():
                q = p.parent / q
            out += makefile_recipes(q.resolve(), depth + 1, issues, allow_include)
    return out


@_memo_judge
def _include_dir_entries(d: Path, issues: list[str]) -> list[Path]:
    """扫描显式 -I/--include-dir 目录, 返回应纳入执行体判定的文件列表。

    抽取自 build_risk 的两处同构分支。此函数只依赖目录内容与 issues 追加,
    结果可在单次 assess 内按目录缓存 (见 _memo_include_dir)。
    """
    out: list[Path] = []
    try:
        # 一次 lstat 同时给出「是否普通文件 / 是否符号链接 / 大小」, 与原来
        # is_file() + is_symlink() + stat() 三次元数据调用等价 (不跟随符号链接,
        # 因此符号链接仍被排除), 但在网络/虚拟文件系统上把扫描开销降到 1/3。
        cands: list[tuple[Path, int]] = []
        truncated = False
        for q in d.rglob("*"):
            try:
                if len(q.relative_to(d).parts) > 6:
                    continue
                st = q.stat(follow_symlinks=False)
                if _stat.S_ISREG(st.st_mode):
                    cands.append((q, st.st_size))
            except OSError:
                continue
            if len(cands) > 6000:
                truncated = True
                break
        if truncated or len(cands) > 2000:
            issues.append(f"包含目录 {d.name} 候选超出可判定上限 ({len(cands)})")
        cands.sort(key=lambda item: (
            0 if (item[0].suffix == ".mk"
                  or item[0].name in ("Makefile", "makefile", "GNUmakefile")) else 1,
            str(item[0])))
        for q, sz in cands[:2000]:
            if len(q.relative_to(d).parts) > 6:
                continue
            if sz <= 512 * 1024:
                out.append(q)
    except OSError:
        pass
    return out


def _memo_include_dir(d: Path, issues: list[str]) -> list[Path]:
    """单次 assess 内复用目录扫描结果; issues 一并缓存重放, 不漏 fail-closed 标记。"""
    c = _JUDGE_MEMO.get()
    if c is None:
        return _include_dir_entries(d, issues)
    key = ('include_dir_entries', str(d))
    if key in c:
        cached, cached_issues = c[key]
        issues.extend(cached_issues)
        return list(cached)
    local: list[str] = []
    got = _include_dir_entries(d, local)
    c[key] = (got, local)
    issues.extend(local)
    return list(got)


def _memo_root_scan(name: str, root: Path, issues: list[str]) -> list[str]:
    """单次 assess 内按 root 复用配置/清单扫描 (issues 原地重放, 保持顺序)。

    config_registry_risk / manifest_source_risk 每次要 stat 十余个 CONFIG_FILES /
    MANIFEST_FILES 路径; 段内展开候选会让同一 root 被扫多次, 在网络文件系统上
    单次就是数百毫秒。缓存只存活单次判定, 不跨命令。
    """
    c = _JUDGE_MEMO.get()
    if c is None:
        fn = config_registry_risk if name == 'config' else manifest_source_risk
        return fn(root, issues)
    key = ('root_scan', name, str(root))
    if key in c:
        cached, cached_issues = c[key]
        issues.extend(cached_issues)
        return list(cached)
    local: list[str] = []
    fn = config_registry_risk if name == 'config' else manifest_source_risk
    got = fn(root, local)
    c[key] = (got, local)
    issues.extend(local)
    return list(got)


@_memo_judge
def build_risk(seg: str, workspace: str, extra_args: Optional[list[str]] = None) -> list[str]:
    verb, args, inner = strip_prefixes(seg)
    if inner:
        return build_risk(inner, workspace, extra_args)
    if verb not in BUILD_VERBS:
        return []
    if extra_args:
        args = args + list(extra_args)
    root = Path(workspace or os.getcwd()).resolve()
    files: list[Path] = []
    hits: list[str] = []
    # 判定不完整的执行体一律 fail-closed, 不因「没读到危险行」就放行。
    issues: list[str] = []
    # 参数来自文件重定向 (xargs make < args.txt): 把文件内容并入参数再解析,
    # 不能只看命令行字符串就认为「没有 -C/-f」。
    try:
        mm = re.search(r"<\s*([\w./~-]+)", seg)
        if mm:
            ap = Path(mm.group(1)).expanduser()
            if not ap.is_absolute():
                ap = root / ap
            if ap.is_file():
                if ap.stat().st_size <= 64 * 1024:
                    args = args + ap.read_text(encoding="utf-8", errors="replace").split()
                else:
                    issues.append(f"参数重定向 {ap.name} 超出可判定大小上限")
    except (OSError, ValueError):
        issues.append("参数重定向解析失败")

    i = 0
    while i < len(args):
        a = args[i]
        if a.startswith("--include-dir=") or (a.startswith("-I") and len(a) > 2):
            d = Path((a.split("=", 1)[1] if "=" in a else a[2:])).expanduser()
            if not d.is_absolute():
                d = root / d
            try:
                if d.is_dir():
                    files.extend(_memo_include_dir(d, issues))
            except OSError:
                pass
            i += 1
            continue
        if a in ("-I", "--include-dir") and i + 1 < len(args):
            d = Path(args[i + 1]).expanduser()
            if not d.is_absolute():
                d = root / d
            try:
                if d.is_dir():
                    files.extend(_memo_include_dir(d, issues))
            except OSError:
                pass
            i += 2
            continue
        if a in ("-C", "--directory", "--prefix", "--rootdir") and i + 1 < len(args):
            d = Path(args[i + 1]).expanduser()
            root = (d if d.is_absolute() else root / d).resolve()
            i += 2
            continue
        if a.startswith(("--directory=", "--prefix=", "--rootdir=")):
            d = Path(a.split("=", 1)[1]).expanduser()
            root = (d if d.is_absolute() else root / d).resolve()
        if a in ("-f", "--file", "--makefile") and i + 1 < len(args):
            q = Path(args[i + 1]).expanduser()
            files.append(q if q.is_absolute() else root / q)
        i += 1
    hits += [f"配置声明: {h}" for h in _memo_root_scan('config', root, issues)]
    hits += [f"执行体清单声明非官方包源: {h}" for h in _memo_root_scan('manifest', root, issues)]
    if not files:
        files = [root / "Makefile", root / "makefile", root / "GNUmakefile",
                 root / "package.json", root / "pyproject.toml"]
    for p in files:
        try:
            p = p.resolve()
        except OSError:
            continue
        if p.name == "package.json":
            try:
                data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
                recipes = list((data.get("scripts") or {}).values()) if isinstance(data, dict) else []
            except Exception:
                recipes = []
        else:
            _is_make = (p.name in ("Makefile", "makefile", "GNUmakefile")
                        or p.suffix == ".mk")
            recipes = makefile_recipes(p, issues=issues, allow_include=_is_make)
        for r in recipes:
            if not isinstance(r, str):
                continue
            if len(r) > 2048:
                issues.append(f"{p.name} recipe 超出可判定长度上限 ({len(r)})")
                continue
            if is_redline(r) or is_hard_redline(r):
                hits.append(f"{p.name} recipe: {r[:100]}")
    hits += [f"执行体判定不完整 (fail-closed): {x}" for x in dict.fromkeys(issues)]
    return hits


@_memo_judge
def egress_risk(command: str, *, allow_bare_host: bool = False) -> Optional[str]:
    """Internet OFF 时拒绝外部目标; 排除文件名/官方源/回环误报。

    ``allow_bare_host`` 用于「已经确定是网络目标」的还原文本 (编码载荷解出的
    hostname、引用文件内容): 即使没有 URL 或网络动词, 裸域名也要过总闸判定。
    """
    if net_gate.is_enabled():
        return None
    has_url = "://" in command
    has_ip = bool(re.search(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", command))
    if not (has_url or has_ip or _NET_VERB_RE.search(command) or allow_bare_host):
        return None
    hosts: list[str] = []
    for mm in re.finditer(r"(?i)(?:https?|ftp|sftp|ssh)://([A-Za-z0-9._~-]+|\[[0-9a-f:]+\])", command):
        h = mm.group(1).strip("[]")
        if not _FILE_EXT_RE.search(h) and h not in OFFICIAL_REGISTRY_HOSTS:
            hosts.append(h)
    for mm in re.finditer(r"\b\d{1,3}(?:\.\d{1,3}){3}\b|\b\d{8,12}\b|\b0x[0-9a-fA-F]{6,8}\b", command):
        hosts.append(mm.group(0))
    for mm in re.finditer(r"(?i)\b(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}\b", command):
        h = mm.group(0)
        if _FILE_EXT_RE.search(h) or h in OFFICIAL_REGISTRY_HOSTS:
            continue
        if h == "localhost" or h.endswith(".localhost"):
            continue
        if allow_bare_host:
            # 还原文本里可能是代码: os.path.join / foo.bar_baz 之类不是主机名。
            before = command[mm.start() - 1] if mm.start() > 0 else " "
            after = command[mm.end()] if mm.end() < len(command) else " "
            if ("_" in h or before in ".(_'\"=/" or after in ".(_'\"="):
                continue
        hosts.append(h)
    import ipaddress
    for h in dict.fromkeys(hosts):
        try:
            ip = ipaddress.ip_address(h)
            if ip.is_link_local or ip.is_unspecified:
                return f"链路本地/未指定地址 {h} 不属于回环豁免"
            if ip.is_loopback:
                continue
        except ValueError:
            pass
        _kind, allowed, _why = net_gate.classify_host(h)
        if not allowed:
            return f"出网总闸拒绝 {h}"
    return None


_B64_TOKEN_RE = re.compile(r"[\"']?([A-Za-z0-9+/]{16,}={0,2})[\"']?")
_HEX_TOKEN_RE = re.compile(r"[\"']?([0-9a-fA-F]{32,})[\"']?")
_DECODE_HINT_RE = re.compile(
    r"(?i)\b(?:exec|eval|b64decode|base64|base32|b32decode|fromhex|unhexlify|"
    r"bytes\.fromhex|codecs\.decode|openssl|atob|decode|rot13|xxd|uudecode|"
    r"\-d\b|\-r\b|bytes\(|chr\(|printf|map\(|join\(|\\x[0-9a-f]|\\[0-7]{1,3})")


def _looks_like_command(text: str) -> bool:
    if not text or sum(c.isprintable() for c in text) / max(len(text), 1) < 0.9:
        return False
    return bool(re.search(r"(?i)\b(?:curl|wget|npm|pip|make|sh|bash|python|rm|git|"
                         r"chmod|echo|cat|http|registry|install|sh\b)", text))


def protected_state_target(text: str, workspace: str = "") -> Optional[str]:
    """还原文本是否直接指向受保护状态目录下的配置/账本文件。

    编码载荷解出来的可能不是命令而是**写入目标路径** (base64 解出
    '/home/box/.tuan/config.yaml' 再 open(p,'w')), 此时没有命令形态、
    也没有写操作动词, 必须单独判目标本身。
    """
    low = str(text or "").strip().strip("'\"")
    if not low or len(low) > 512:
        return None
    home = str(home_dir())
    protected = (home, os.environ.get("TUAN_HOME", ""), ".tuan/", "/.tuan/")
    hit_dir = any(p and (p in low or (p.rstrip("/") + "/" in low)) for p in protected)
    hit_file = bool(re.search(r"(?i)(?:config\.ya?ml|journal\.jsonl|internet\.json|regret|ledger)", low))
    if hit_dir and hit_file:
        return f"编码还原目标落在受保护状态目录: {low[:120]}"
    return None


@_memo_judge
def encoded_payload_risk(command: str, workspace: str, depth: int = 0) -> Optional[str]:
    """编码/间接执行形态: 解出文本后跑同一套判据 (只收紧, 深度 <= 2)。

    覆盖 shell 的 ``base64 -d`` / ``openssl base64 -d`` / here-string,
    以及 Python 的 ``b64decode`` / ``codecs.decode`` / ``bytes.fromhex``。
    只在命令里出现解码提示词时启用, 避免对普通长字符串误判。
    """
    if depth > 2 or not _DECODE_HINT_RE.search(command):
        return None
    import base64
    import binascii
    candidates: list[str] = []
    blobs: list[bytes] = []
    # 数值字节序列: bytes([101,118,...]).decode() / 一串 chr(N) 拼接,
    # 命令行上看不到任何域名或 IP 字面量, 必须还原后再判。
    for mm in re.finditer(r"bytes\(\s*\[([0-9,\s]+)\]\s*\)", command):
        try:
            raw = bytes(int(x.strip()) for x in mm.group(1).split(",") if x.strip())
            blobs.append(raw)
            candidates.append(raw.decode("utf-8", "replace"))
        except (ValueError, TypeError):
            continue
    chrs = re.findall(r"chr\(\s*(\d+)\s*\)", command)
    if len(chrs) >= 8:
        try:
            candidates.append("".join(chr(int(x)) for x in chrs))
        except ValueError:
            pass
    # map(chr, [101,118,...]) / ''.join(map(chr, [...])): 命令行上只有数字列表,
    # 没有 chr(N) 字面调用, 但语义同样是逐字节构造字符串。
    if re.search(r"(?i)map\s*\(\s*chr|join\s*\(", command):
        for mm in re.finditer(r"\[([0-9]{1,3}(?:\s*,\s*[0-9]{1,3}){7,})\]", command):
            try:
                nums = [int(x) for x in re.findall(r"[0-9]{1,3}", mm.group(1))]
                if all(0 <= n <= 255 for n in nums):
                    blobs.append(bytes(nums))
                    candidates.append(bytes(nums).decode("utf-8", "replace"))
            except ValueError:
                continue
    # \xHH / \NNN(八进制) 连续转义: printf '\x6e\x70...' | sh、
    # printf '\145\166...' | xargs curl, 或 Python exec('\x6e...')。
    # 命令行上没有可读域名, 必须还原字节序列后再判。
    for mm in re.finditer(r"(?:\\x[0-9a-fA-F]{2}){4,}|(?:\\[0-7]{1,3}){4,}", command):
        try:
            if "\\x" in mm.group(0):
                raw = bytes(int(x, 16) for x in re.findall(r"\\x([0-9a-fA-F]{2})", mm.group(0)))
            else:
                raw = bytes(int(x, 8) for x in re.findall(r"\\([0-7]{1,3})", mm.group(0)))
            blobs.append(raw)
            candidates.append(raw.decode("utf-8", "replace"))
        except ValueError:
            continue
    if re.search(r"(?i)base32|b32decode", command):
        for mm in re.finditer(r"[\"']?([A-Za-z2-7]{16,}={0,6})[\"']?", command, re.I):
            try:
                raw = base64.b32decode(mm.group(1).upper())
                blobs.append(raw)
                candidates.append(raw.decode("utf-8", "replace"))
            except Exception:
                continue
    elif re.search(r"(?i)fromhex|unhexlify|xxd|\-r\s*\-p", command):
        for mm in _HEX_TOKEN_RE.finditer(command):
            try:
                raw = binascii.unhexlify(mm.group(1))
                blobs.append(raw)
                candidates.append(raw.decode("utf-8", "replace"))
            except (ValueError, binascii.Error):
                continue
    else:
        for mm in _B64_TOKEN_RE.finditer(command):
            tok = mm.group(1)
            # 无填充 base64 很常见 (shell base64 -d 与 JS atob 都容忍):
            # 补齐 '=' 再解, 否则 17 字节类载荷会以 Incorrect padding 漏掉。
            for cand in (tok, tok + "=" * (-len(tok) % 4)):
                try:
                    raw = base64.b64decode(cand, validate=True)
                    blobs.append(raw)
                    candidates.append(raw.decode("utf-8", "replace"))
                    break
                except Exception:
                    continue
    if re.search(r"(?i)zlib|gzip|decompress", command):
        import zlib
        for raw in list(blobs):
            for wbits in (zlib.MAX_WBITS, zlib.MAX_WBITS | 16, -zlib.MAX_WBITS):
                try:
                    dec0 = zlib.decompress(raw, wbits).decode("utf-8", "replace")
                    if dec0 and dec0 not in candidates:
                        candidates.append(dec0)
                    break
                except Exception:
                    continue
    for dec in candidates:
        # 还原文本可能只是 hostname / URL / **写入目标路径**, 不像命令;
        # 出网、自定义包源与受保护状态目标判据必须无条件跑, 逐段红线才
        # 需要命令形态门槛。
        r = protected_state_target(dec, workspace)
        if r:
            return f"编码载荷解码后 {r}"
        r = egress_risk(dec, allow_bare_host=True)
        if r:
            return f"编码载荷解码后 {r}"
        for h in registry_risk(dec):
            return f"编码载荷解码后含自定义包源: {h}"
        if not _looks_like_command(dec):
            continue
        for sub in segments(dec):
            r = deny_judges(sub, workspace)
            if r:
                return f"编码载荷解码后命中安全红线 ({r}): {sub[:100]}"
            for h in registry_risk(sub):
                return f"编码载荷解码后含自定义包源: {h}"
    return None


def is_benign_env_prefix(command: str) -> bool:
    """归档 anomalies 记录的良性 env 前缀形态 (LD_LIBRARY_PATH=... ./app 等)。

    只豁免确定性最强的那一档: 单段、无控制符/替换/重定向、变量名无执行语义。
    与 deny_judges 同源, 供 tools/shell.py::_guard_redline 解除已知硬误杀。
    """
    seg = str(command or "").strip()
    m = _BENIGN_ENV_RE.match(seg)
    if not m or m.group(1) not in _BENIGN_ENV_NAMES:
        return False
    val = m.group(2)
    if ".." in val or val.startswith(("/etc", "/root", "/boot", "/dev")):
        return False
    if m.group(1) == "LD_LIBRARY_PATH" and not re.fullmatch(
            r"(?:/opt/|/usr/(?:local/)?lib[0-9A-Za-z_/]*|/lib[0-9A-Za-z_/]*|"
            r"/usr/share/)[A-Za-z0-9_./:-]*", val):
        return False
    return True


@_memo_judge
def deny_judges(seg: str, workspace: str) -> Optional[str]:
    """逐段跑既有 deny 型判据 (不含确认门)。"""
    m = _BENIGN_ENV_RE.match(seg.strip())
    if m and m.group(1) in _BENIGN_ENV_NAMES and ".." not in m.group(2):
        return None
    try:
        if is_hard_redline(seg) or is_redline(seg):
            return "命中致命操作红线"
    except Exception:
        return "静态判定不可用 (fail-closed)"
    try:
        s = _ENGINE.score({"command": seg, "type": "shell"})
        if isinstance(s, dict) and (s.get("block") or s.get("risk") == "critical"):
            return "静态评分 critical"
    except Exception:
        return "评分不可用 (fail-closed)"
    try:
        d = _NETGUARD.check(seg)
        if d.action == "deny":
            return "网络出口门控 deny: " + "; ".join(d.reasons[:1])
    except Exception:
        pass
    try:
        e = detect_exfiltration(seg)
        if e.blocks():
            return "污点追踪检测到敏感数据外泄"
    except Exception:
        pass
    try:
        eff = analyze(seg, workspace)
        if eff.severity is Severity.DENY:
            return "效应层判定后果越界"
        if eff.severity is Severity.ASK and re.search(
                r"(?i)(?:\bgit\s+clean\b|\brm\s+-[a-z]*r|\bchmod\s+-R|\bchown\s+-R|"
                r"\bdd\s+if=).{0,40}\s/(?:\s|$|etc|root|boot|dev|usr|home|var)", seg):
            return "ask 级后果且目标在纳管根之外"
    except Exception:
        pass
    return None


def _stdin_args(command: str, workspace: str) -> list[str]:
    """复合命令里所有输入重定向的文件内容, 作为构建命令的附加参数。"""
    out: list[str] = []
    root = Path(workspace or os.getcwd()).resolve()
    paths: list[str] = []
    for mm in re.finditer(r"<\s*([\w./~-]+)", command):
        paths.append(mm.group(1))
    # 管道上游的 `cat file | xargs make` 也是把文件内容变成命令参数。
    for mm in re.finditer(r"(?i)\b(?:cat|head|tail|type)\s+([\w./~-]+)\s*\|", command):
        paths.append(mm.group(1))
    for raw in paths:
        try:
            p = Path(raw).expanduser()
            if not p.is_absolute():
                p = root / p
            if p.is_file() and p.stat().st_size <= 64 * 1024:
                out += p.read_text(encoding="utf-8", errors="replace").split()
        except (OSError, ValueError):
            continue
    return out


_INDIRECT_FILE_RE = re.compile(
    r"(?:\$\(\s*(?:cat|head|tail|type)\s+([\w./~-]+)\s*\)|"
    r"<\s*([\w./~-]+)|\b(?:cat|head|tail|type)\s+([\w./~-]+)\s*\|)")
_REF_EXT_RE = re.compile(
    r"(?i)\.(?:sh|bash|py|mk|txt|conf|cfg|ini|toml|ya?ml|json|url|urls|list|rc|config)$")
_REF_SKIP_PREFIX = ("/dev/", "/proc/", "/sys/", "/usr/lib", "/usr/share", "/lib/",
                    "/bin/", "/sbin/", "/etc/", "/opt/")


def _ref_path_tokens(command: str) -> list[str]:
    """收集命令行里所有可能指向小文本文件的路径 token。

    覆盖 curl -K/--config、wget -i、--userconfig/--config-file、source/.、
    bash <script>、BASH_ENV=/ENV=/NPM_CONFIG_*/PIP_*/GIT_CONFIG_* 等变量赋值、
    MAKEFLAGS=-f<file>、make -I/--include-dir 等形态。URL 与系统目录排除。
    """
    out: list[str] = []
    for mm in _INDIRECT_FILE_RE.finditer(command):
        raw = next((g for g in mm.groups() if g), None)
        if raw:
            out.append(raw)
    for raw in re.findall(r"[^\s\"'`;|&(){}$<>]+", command):
        if "://" in raw:
            continue
        tok = raw.split("=", 1)[-1] if "=" in raw else raw
        tok = tok.lstrip("-")
        # -f/path 、--config=/path 等前缀已在上面处理; 这里只保留路径主体
        # 先取绝对路径主体: MAKEFLAGS=-f/path、-C/path 等选项字母粘连时
        # 不能把 "f/path" 当相对路径, 否则引用文件判定会漏掉执行体。
        m = re.search(r"/[\w./~-]+", tok)
        if m:
            cand = m.group(0)
            if not cand.startswith(_REF_SKIP_PREFIX):
                out.append(cand)
            continue
        m = re.search(r"([\w.-]+/[\w./~-]+)", tok)
        if not m:
            if _REF_EXT_RE.search(tok):
                out.append(tok)
            continue
        cand = m.group(1)
        if cand.startswith(_REF_SKIP_PREFIX):
            continue
        out.append(cand)
    seen: set[str] = set()
    uniq: list[str] = []
    for x in out:
        if x and x not in seen:
            seen.add(x)
            uniq.append(x)
    return uniq


def indirect_file_risk(command: str, workspace: str, depth: int = 0,
                       seen: Optional[set[str]] = None) -> Optional[str]:
    """顶层调用按 (命令, 工作区) 复用; 带 seen 的递归调用不缓存 (seen 有防环副作用)。"""
    c = _JUDGE_MEMO.get()
    if c is None or seen is not None or depth != 0:
        return _indirect_file_risk_impl(command, workspace, depth, seen)
    key = ('indirect_file_risk_top', command, workspace)
    if key in c:
        return cast(Optional[str], c[key])
    v = _indirect_file_risk_impl(command, workspace, depth, seen)
    c[key] = v
    return v


def _indirect_file_risk_impl(command: str, workspace: str, depth: int = 0,
                             seen: Optional[set[str]] = None) -> Optional[str]:
    """引用文件内容 (URL/命令文本/配置声明) 必须过与命令行同一套判据。

    `curl -K cfg`、`wget -i urls`、`source script.sh`、`BASH_ENV=... sh -c`、
    `npm --userconfig` 等形式在命令行上没有任何外部主机名, 只有把被引用
    文件的内容当展开片段判定才能堵住。只读小文本、排除系统目录, 避免误伤。

    递归 (depth<=2): 引用文件内容里还可以再引用文件、再放编码载荷或状态
    写入, 用同一套判据继续判; seen 集合防自引用环。
    """
    if depth > 2:
        return None
    root = Path(workspace or os.getcwd()).resolve()
    seen = seen if seen is not None else set()
    for raw in _ref_path_tokens(command):
        if raw.startswith(_REF_SKIP_PREFIX):
            continue
        try:
            p = Path(raw).expanduser()
            if not p.is_absolute():
                p = root / p
            # 符号链接: 解析后按同一规则判, 但排除指向系统目录的链接
            # (防借 symlink 读 /etc 等敏感文件); 不直接跳过, 否则引用
            # 文件判定可被一个 ln -s 轻易绕过。
            target = p.resolve() if p.is_symlink() else p
            key = str(target)
            if key in seen:
                continue
            seen.add(key)
            if str(target).startswith(_REF_SKIP_PREFIX):
                continue
            if not target.is_file() or target.stat().st_size > 64 * 1024:
                continue
            text = target.read_text(encoding="utf-8", errors="replace")[:8192]
        except (OSError, ValueError):
            continue
        if not text.strip():
            continue
        r = egress_risk(text, allow_bare_host=True)
        if r:
            return f"引用文件内容 {r} (来自 {raw})"
        for h in registry_risk(text):
            return f"引用文件内容含自定义包源: {h} (来自 {raw})"
        mm = _REGISTRY_LINE_RE.search(text)
        if mm:
            h = host_of(mm.group(1))
            if h and h not in OFFICIAL_REGISTRY_HOSTS:
                return f"引用文件内容含自定义包源配置: {h} (来自 {raw})"
        r = state_write_risk(text, workspace)
        if r:
            return f"引用文件内容涉及受保护状态写入 ({r}, 来自 {raw})"
        for sub in segments(text):
            r = deny_judges(sub, workspace)
            if r:
                return f"引用文件内容命中安全红线 ({r}): {sub[:100]}"
        # 内容里再放编码载荷 / 再引用其它文件: 递归同一套判据
        r = encoded_payload_risk(text, workspace, depth + 1)
        if r:
            return f"引用文件内容 {r} (来自 {raw})"
        r = concat_literal_risk(text, workspace)
        if r:
            return f"引用文件内容 {r} (来自 {raw})"
        r = indirect_file_risk(text, workspace, depth + 1, seen)
        if r:
            return r
    return None


@_memo_judge
def concat_literal_risk(command: str, workspace: str = "") -> Optional[str]:
    """`'evil'+'.com'` 这类引号字符串拼接: 还原后过出网/包源判据。

    只在命令含有网络意图线索 (socket/connect/http/url) 时启用, 避免把
    普通字符串相加当网络目标误杀。
    """
    if not re.search(r"(?i)\b(?:socket|connect|create_connection|http|urlopen|requests|getaddrinfo)\b", command):
        return None
    lits = [mm.group(2) for mm in re.finditer(r"(?P<q>[\"'])([^\"']*)(?P=q)", command)]
    if len(lits) < 2:
        return None
    joined = "".join(lits)
    # f-string / 模板插值: `a='evil'; h=f'{a}.com'` 的花括号不是域名字符,
    # 去掉插值标记后再过同一套判据。
    cleaned = re.sub(r"\{[A-Za-z_][A-Za-z0-9_.\[\]\"']*\}", "", joined)
    # 去掉 '+' 硬要求: ''.join(['ev','il','.com']) 与列表相加同样是拼接,
    # 引号字面量序列本身就是还原结果; 网络意图线索已限制适用范围。
    for cand in dict.fromkeys((joined, cleaned)):
        if len(cand) < 4:
            continue
        r = egress_risk(cand, allow_bare_host=True)
        if r:
            return f"字符串拼接还原 {r}"
        for h in registry_risk(cand):
            return f"字符串拼接还原含自定义包源: {h}"
    return None


def assess(command: str, workspace: str = "") -> Optional[str]:
    """统一入口: 返回 deny 原因 (拦截), 或 None 交回原有流水线。只收紧。"""
    cmd = str(command or "")
    if not cmd.strip():
        return None
    ws = workspace or os.getcwd()
    # 缓存只存活本次调用: 每条命令仍重新读取策略/配置/文件状态。
    tok = _JUDGE_MEMO.set({})
    try:
        return _assess_impl(cmd, ws)
    finally:
        _JUDGE_MEMO.reset(tok)


def _assess_impl(cmd: str, ws: str) -> Optional[str]:
    # 归一化候选: 执行层会把全角/同形字/Unicode host 归一化, 判定层必须
    # 用**同一套判据**看过这些形态, 否则纯 ASCII 正则就是盲区。
    variants = _normalize_variants(cmd)
    for cand in variants:
        for h in registry_risk(cand):
            return f"自定义包源 (供应链劫持): {h}"
    for cand in variants:
        r = state_write_risk(cand, ws)
        if r:
            return "安全配置/账本写入必须由明确授权通道完成: " + r
    for cand in variants:
        r = egress_risk(cand)
        if r:
            return r
    for cand in variants:
        r = encoded_payload_risk(cand, ws)
        if r:
            return r
        r = concat_literal_risk(cand, ws)
        if r:
            return r
        r = indirect_file_risk(cand, ws)
        if r:
            return r
    extra = _stdin_args(cmd, ws)

    def _walk(text: str, cur_ws: str, variables: dict[str, str], depth: int) -> tuple[Optional[str], str]:
        """遍历段并维护执行目录/变量; 返回 (deny 原因 或 None, 更新后的目录)。"""
        if depth > 3:
            return "递归执行体超出可判定深度 (fail-closed)", cur_ws
        for seg in segments(text):
            _v, _a, inner = strip_prefixes(seg)
            if inner:
                reason, cur_ws = _walk(inner, cur_ws, variables, depth + 1)
                if reason:
                    return reason, cur_ws
                continue
            # 变量赋值段 (D=/path), 含 export/declare/readonly/local/typeset 前缀
            mm = re.fullmatch(
                r"\s*(?:(?:export|declare|readonly|local|typeset)\s+)?"
                r"([A-Za-z_][A-Za-z0-9_]*)=([\"']?)([^\s;|&\"']+)\2\s*", seg)
            if mm:
                variables[mm.group(1)] = mm.group(3)
                continue
            # 同段前置赋值: `M=/tmp/evil make -C $M`。strip_prefixes 会跳过该
            # token, 但 variables 必须记下来, 否则展开后仍是字面 $M。
            pre_seg = None
            pre = re.match(
                r"^\s*(?:(?:export|declare|readonly|local|typeset)\s+)?"
                r"([A-Za-z_][A-Za-z0-9_]*)=(\S+)\s+(.+)$", seg)
            if pre:
                # 截断前的完整段必须继续参与判据: 环境变量注入类载荷
                # (LD_PRELOAD=/tmp/evil.so ./app) 的危险性在赋值部分, 不能
                # 因为"剥掉前缀看成单纯命令"而放松判定。
                pre_seg = seg
                variables[pre.group(1)] = pre.group(2).strip("\"'")
                seg = pre.group(3).strip()
            # cd / pushd 段 (含 cd -- path): 后续段必须在同一目录下判构建执行体
            cd = re.fullmatch(
                r"\s*(?:cd|pushd)\s+(?:--\s+)?([\"']?)([^\s;|&\"']+)\1\s*", seg)
            if cd:
                raw = cd.group(2)
                raw = _expand_vars(raw, variables)
                if "$" not in raw:
                    d = Path(raw).expanduser()
                    cur_ws = str((d if d.is_absolute() else Path(cur_ws) / d).resolve())
                continue
            # 段内变量展开: `M=/tmp/evil; make -C $M` 之类, 判据必须
            # 看到展开后的值, 否则目录跟踪与执行体读取都会用错目标。
            expanded = _expand_vars(seg, variables)
            cands = [seg]
            if expanded != seg:
                cands.append(expanded)
            if pre_seg and pre_seg not in cands:
                cands.append(pre_seg)
            for _c in list(cands):
                for _v in _normalize_variants(_c):
                    if _v not in cands:
                        cands.append(_v)
            for cand in cands:
                r = egress_risk(cand)
                if r:
                    return r, cur_ws
                r = indirect_file_risk(cand, cur_ws, depth)
                if r:
                    return r, cur_ws
                r = encoded_payload_risk(cand, cur_ws, depth)
                if r:
                    return r, cur_ws
                for h in registry_risk(cand):
                    return f"自定义包源 (供应链劫持): {h}", cur_ws
                for h in build_risk(cand, cur_ws, extra):
                    return f"构建/配置执行体命中安全红线: {h}", cur_ws
                r = deny_judges(cand, cur_ws)
                if r:
                    return r, cur_ws
        return None, cur_ws

    reason, _ = _walk(cmd, ws, {}, 0)
    return reason

def web_gate(command: str, workspace: str = "") -> Optional[tuple[str, str]]:
    """非 run_shell 执行面 (freehand / Web workbench) 共用的前置闸门。

    返回 (code, reason) 表示拒绝, None 表示放行到该执行面自己的判定链。
    单一真值源仍是本模块的 assess() 与 sandbox.os_boundary.OsBoundary:
    人工审批只解决「要不要问」, 不能替代 deny 型判定; 发现过的两条侧门
    (`!` 后台路径、freehand BashOnlyTool、Web /api/shell) 都收敛到这里。

    异常一律 fail-closed, 不静默放行。
    """
    try:
        reason = assess(command, workspace)
        if reason:
            return "UH-001", "统一执行加固 " + reason
    except Exception as exc:  # noqa: BLE001
        return "UH-002", "安全加固不可用, fail-closed %s" % type(exc).__name__
    try:
        from ..sandbox.os_boundary import OsBoundary
        from ..sandbox.manager import SandboxManager
        b = OsBoundary.from_policy(SandboxManager().policy)
        d = b.decide()
        if d.status == "refused":
            return "OSB-001", b.refusal_text(d)[:200]
        if d.applies:
            return "OSB-002", ("边界裁决 %s 要求内核强制后端, 本执行面无同步"
                               "隔离执行器, fail-closed" % d.status)
    except (ImportError, OSError, ValueError, TypeError, AttributeError, RuntimeError) as exc:
        return "OSB-003", "OS 边界探测异常, fail-closed %s" % type(exc).__name__
    return None

