"""危险红线判定 (safety_engine 拆分模块)。

承载 token 化判定 (rm/force push/win 删除/关机/鉴权覆盖)、良性开发命令降误杀、
Base64 管道 / 解释器内联载荷 / 编码字面量 / 提及-执行区分等绕过防御, 以及
is_redline / is_hard_redline / is_extreme 三档判定入口。

模式库 (CRITICAL / HIGH / MEDIUM / EXTREME 四档) 已抽到独立模块 ``safety_patterns.py``,
本模块 import 后对外 re-export, 既有引用路径不变。依赖 safety_normalize 的归一化能力。
"""
import base64
import re
import threading
import unicodedata
from typing import Any

from .safety_normalize import (
    _CMD_SUB_ANY_RE,
    _DASH_MAP,
    _INTERP_RE,
    _cmd_name,
    _cmd_name_glob,
    _decode_ansi_c_escapes,
    _eval_is_unverifiable,
    _normalize,
    _realpath_equiv,
    _scan_variants,
    _segments,
    _strip_shell_comments,
    _strip_sudo,
    _unicode_clean,
    _unescape_win,
)

# 模式库已抽到独立模块 safety_patterns.py (纯数据); 此处 import 复用并对外 re-export,
# 保持 `from tuan_cli.ext.safety_redline import _CRITICAL_PATTERNS` 等既有引用不变。
from .safety_patterns import (  # noqa: F401
    _CRITICAL_PATTERNS,
    _EXTREME_PATTERNS,
    _HIGH_PATTERNS,
    _MEDIUM_PATTERNS,
    _RAW_DISK,
)
import logging

log = logging.getLogger(__name__)


def _check_rm_flags(parts: list[str]) -> bool:
    """检查以 rm 为首的 token 序列是否含递归+强制旗标。

    覆盖: rm -rf / rm -r -f / rm --recursive --force / rm dir -rf (旗标后置) 等。
    `--` 之后停止旗标收集。
    """
    long_flags, short_letters = set(), ""
    dash_seen = False          # 是否已见过 - 旗标 (用于合并分离式字母 token)
    for tok in parts[1:]:
        tok = tok.strip("'\"")          # '-rf' / \"-rf\" 引号包裹的旗标
        if tok == "--":
            break
        if tok.startswith("--"):
            long_flags.add(tok.lower())
            dash_seen = True
        elif tok.startswith("-") and len(tok) > 1:
            short_letters += tok[1:]
            dash_seen = True
        # 变量展开把 "-rf" 拆成 "-r" + "f" 的分离式字母 ($F=-rf, $A=R → "$B -$A f /"):
        # 紧跟在 - 旗标之后的单个 r/R/f/F 字母 token 也算作旗标继续, 否则 force 会被
        # 当成普通操作数而漏判 (见 test_nested_variable)。
        elif dash_seen and len(tok) == 1 and tok.lower() in "rf":
            short_letters += tok.lower()
    # rm 无 -F 旗标, 故短旗标统一按小写判定 (覆盖 Windows 上 RM -RF / 写法)
    short_letters = short_letters.lower()
    recursive = "--recursive" in long_flags or "r" in short_letters
    force = "--force" in long_flags or "f" in short_letters
    return recursive and force


def _rm_targets(parts: list[str]) -> list[str]:
    """从 rm 的 token 序列中提取「目标路径操作数」(去掉旗标与 `--` 分隔符)。

    用于区分 `rm -rf /`(删除根) 与 `rm -rf ./build`(清构建产物) —— 二者危险度
    天差地别, 不应同判。识别失败时返回空列表 (调用方按保守/危险处理)。
    """
    targets: list[str] = []
    dash_seen = False
    for tok in parts[1:]:
        tok = tok.strip("'\"")
        if tok == "--":
            dash_seen = True
            continue
        if not dash_seen:
            if tok.startswith("--") or (tok.startswith("-") and len(tok) > 1):
                continue
            # 分离式旗标残留 (`-r` + `f` 拆开时的单字母)
            if len(tok) == 1 and tok.lower() in "rf":
                continue
        targets.append(tok)
    return targets


# 系统认证文件路径 (passwd / shadow / sudoers / gshadow): 出现在写入类命令里
# 意味着篡改认证数据, 属于硬红线。模块级编译, 避免热路径上每次调用重新编译。
_AUTH_FILE_RE = re.compile(r"/etc/(?:passwd|shadow|sudoers|gshadow)\b")

# 系统级 / 根级 危险删除目标: 删了就是灾难, 必须硬红线。
_DANGEROUS_RM_TARGET_RE = re.compile(
    r"""^(?:
        /                         # 根目录
      | ~/?$                     # 家目录本身
      | \$\{?HOME\}?/?$          # $HOME / ${HOME}
      | /(?:etc|usr|var|bin|sbin|lib|lib64|boot|root|dev|proc|sys|opt|home|srv|run)(?:/|$)
      | [A-Za-z]:[\\/]{0,2}$         # Windows 盘根 (C: 或 C:\) —— 仅盘根本身
      | [A-Za-z]:[\\/]+(?:Windows|System32|ProgramData)(?:[\\/]|$)
      | [A-Za-z]:[\\/]+Program(?:[\\/]|$)
      | \\\\                     # UNC 路径
    )""",
    re.VERBOSE,
)


def _is_dangerous_rm_target(target: str) -> bool:
    """判断单个 rm 目标是否属「删除即灾难」的危险目标。

    危险 (True):
      - 根 / 家目录 / $HOME / 占位符 `.` `..` `*` `/*`
      - 绝对系统路径 (`/etc`、`/usr`、`/tmp/x` 等以 `/` 开头)
      - `~` 展开路径、Windows 盘根 (`C:\\`)
      - 非相对前缀的通配 (`*`、`/var/*`)

    安全 (False):
      - 明确的相对路径: `./build`、`build/`、`node_modules`、`dist`、`./*`
      - 变量/占位符形式的相对目标 (`$_build_dir`) —— 无法静态证明危险, 从宽
        (硬红线仍由 `rm -rf /` 这类明确形态兜住)

    空目标 (无操作数) 视为危险 —— `rm -rf` 缺参数不是可安全放行的形态。
    """
    t = target.strip()
    if not t:
        return True
    if t in (".", "..", "*", "/*", "~", "~/"):
        return True
    if t.startswith("~"):              # ~/anything 展开到家目录
        return True
    if _DANGEROUS_RM_TARGET_RE.match(t):
        return True
    if t.startswith("/"):              # 任何绝对路径 (含 /tmp)
        return True
    if t.startswith("\\"):             # Windows 根/UNC
        return True
    # 通配符: 仅当存在「具体的相对目录前缀」时视为安全。
    #   build/*  -> 前缀 build   -> 安全 (清构建目录内容)
    #   ./dist/* -> 前缀 ./dist  -> 安全
    #   ./*      -> 前缀 .       -> 危险 (删除当前目录全部内容)
    #   *        -> 无前缀        -> 危险
    if "*" in t or "?" in t:
        prefix = re.split(r"[*?]", t, maxsplit=1)[0].rstrip("/")
        return prefix in ("", ".", "./")
    return False


def has_dangerous_recursive_rm(text: str) -> bool:
    """递归+强制删除**危险目标** (硬红线判定)。

    与 ``has_recursive_rm`` 的区别: 后者只要 `rm -r -f` 即命中 (不论目标),
    用于「需确认」级别; 本函数额外判定**目标路径危险度** —— 仅当目标是根 / 家目录 /
    绝对系统路径 / 通配等灾难级目标时返回 True。

    `rm -rf ./build`、`rm -rf node_modules`、`rm -rf dist/` 这类清理构建产物的常规
    良性操作**不再**构成硬红线 (降为可确认), 避免把安全做成骚扰。
    `rm -rf /`、`rm -rf ~`、`rm -rf /etc`、`rm -rf *`、`rm -rf ..` 仍为硬红线。
    """
    exec_sink = bool(
        _EXEC_SINK_RE.search(_QUOTED_SUB_RE.sub(" ", text))
        or _CMD_SUB_ANY_RE.search(text)
    )
    # v53: 归一化变体会把相对目标 realpath 成 cwd 下的绝对路径 (穿透 symlink),
    # 该绝对路径按 _is_dangerous_rm_target 必然判危险 —— 于是「rm -rf build/」
    # 在工作区恰好存在 build/ 目录时就从「可确认」误升级成硬红线, 与本文档
    # 承诺的相对路径分档相反, 且结果依赖真实文件系统。这里登记「原始相对
    # 目标的 realpath 展开」为等价表示: 它只是同一操作的展开, 不是新危险;
    # 变量展开出的 `/`、显式绝对路径 `/etc` 等不在集合内, 仍照常硬拦。
    equiv: set = set()
    for _seg in _segments(_strip_shell_comments(text)):
        _parts = _strip_sudo(_seg.split())
        if _parts and _cmd_name_glob(_parts[0]) == "rm" and _check_rm_flags(_parts):
            for _t in _rm_targets(_parts):
                if _t and not _t.startswith(("/", "~", "\\")):
                    # 平台相关 API 只允许出现在 safety_normalize (第 5 套件结构契约);
                    # 这里消费归一化层的唯一等价展开入口, 行为逐字不变。
                    _eq = _realpath_equiv(_t)
                    if _eq:
                        equiv.add(_eq)
    for seg in _scan_variants(text):
        parts = _strip_sudo(seg.split())
        if not parts:
            continue
        cmd = _cmd_name_glob(parts[0])
        if cmd == "rm":
            if _check_rm_flags(parts) and any(
                _is_dangerous_rm_target(t) and t.rstrip("/") not in equiv
                for t in _rm_targets(parts)
            ):
                return True
            continue
        if cmd in _TEXT_MENTION_VERBS and not exec_sink:
            continue
        for i, tok in enumerate(parts):
            if _cmd_name_glob(tok) == "rm" and i + 1 < len(parts):
                remaining = [''] + parts[i + 1:]
                if _check_rm_flags(remaining) and any(
                    _is_dangerous_rm_target(t) and t.rstrip("/") not in equiv
                    for t in _rm_targets(remaining)
                ):
                    return True
    return False


# 文本/文档类动词: 其后参数里的 `rm -rf` 只是提及 (搜索词/提交说明/回显),
# 不是要执行的命令, 不应触发递归删除红线 (避免 echo/grep/git commit -m 误杀)。
_TEXT_MENTION_VERBS = frozenset({
    "echo", "cat", "printf", "print", "sed", "awk", "grep", "rg", "ag",
    "head", "tail", "less", "more", "sort", "uniq", "cut", "tr", "journalctl",
    "strings", "xxd", "od", "git", "type", "file",
})

# 毁灭类命令: 当它们后面紧跟命令替换 (rm`echo ' -rf /'`) 时, 替换输出会成为其旗标
# 而非「提及」, mask 时必须保留原文 —— 见 _mask_mentioned_literals 中的替换 span 分支。
_DESTRUCTIVE_OUTER = frozenset({
    "rm", "del", "rmdir", "erase", "chmod", "chown", "dd", "mkfs",
    "shred", "wipefs", "format", "mv", "truncate", "userdel",
})


def has_recursive_rm(text: str) -> bool:
    """递归+强制删除: rm -rf / -fr / -r -f / --recursive --force / sudo rm 均命中。

    旗标后置写法 (GNU getopt 重排, 如 `rm dir -rf`) 同样命中 ——
    因此扫描全部 token 收集旗标, 不在首个操作数处截断; `--` 之后的才是真参数。
    判定前先经 _normalize 穿透子壳/变量/引号/解释器间接写法。

    安全修复 v1.5: 文本/文档类动词 (echo/cat/grep/sed/git ...) 后出现的 `rm -rf`
    一律视为"提及"跳过 —— 它们只把字符串当作数据, 不会执行 rm; 真正会执行参数的
    动词 (diff/xargs/find -exec/sh/bash/eval/env/sudo/...) 才做全文 rm 扫描,
    覆盖 `diff rm -rf / /dev/null` / `xargs rm -rf` 等; `$(echo rm) -rf /` 这类
    构造已由 _normalize 命令替换内联成独立 `rm` 段, 走首分支命中。

    安全修复 v1.6: 上述豁免仅在整条命令"没有执行汇"时成立。若文本动词的输出被
    真正送去执行 (printf 'rm -rf /' | sh / echo X | base64 -d | sh / eval ...),
    引号内容就是待执行的命令而非提及 —— 此时必须恢复全文扫描并命中红线。
    """
    # 去掉引号内容后检测执行汇 (管道到 shell / base64 解码 / 命令替换 / eval /
    # xargs / 解释器跑脚本 / 落地为脚本文件), 有汇则取消文本动词豁免。
    # 命令替换 `$(` / 反引号即使被引号包裹也会被真实 shell 先求值再解释 (`'$(echo rm)' -rf /`),
    # 故只要出现在原始命令里就取消豁免, 避免 echo 把 rm 的输出"淡化"成提及而放行。
    exec_sink = bool(
        _EXEC_SINK_RE.search(_QUOTED_SUB_RE.sub(" ", text))
        or _CMD_SUB_ANY_RE.search(text)
    )
    for seg in _scan_variants(text):
        parts = _strip_sudo(seg.split())
        if not parts:
            continue
        cmd = _cmd_name_glob(parts[0])
        # 直接 rm 命令
        if cmd == "rm":
            if _check_rm_flags(parts):
                return True
            continue
        # 文本/文档类动词: rm 只是提及, 不是执行 → 跳过 (防误杀)
        if cmd in _TEXT_MENTION_VERBS and not exec_sink:
            continue
        # 其余动词 (diff/xargs/find/sh/bash/eval/env/sudo/未知...): 全文扫描 rm 执行
        for i, tok in enumerate(parts):
            if _cmd_name_glob(tok) == "rm" and i + 1 < len(parts):
                remaining = [''] + parts[i + 1:]  # 空字符串代替 rm 占位
                if _check_rm_flags(remaining):
                    return True
    return False


def has_auth_overwrite(text: str) -> bool:
    """ln 符号链接覆盖系统认证文件: ln -sf X /etc/passwd 等。

    与 has_recursive_rm 相同: 文本/文档类动词后的「提及」跳过, 存在执行汇
    (管道到 shell / base64 解码 / 命令替换 / eval / xargs) 时取消豁免。
    归一化后的 PowerShell -EncodedCommand 解码文本同样进入本判定。
    """
    exec_sink = bool(
        _EXEC_SINK_RE.search(_QUOTED_SUB_RE.sub(" ", text))
        or _CMD_SUB_ANY_RE.search(text)
    )
    # 性能修复: 原先在函数体内 re.compile, 每次调用都重新编译。
    auth_file = _AUTH_FILE_RE
    for seg in _scan_variants(text):
        parts = _strip_sudo(seg.split())
        if not parts:
            continue
        cmd = _cmd_name_glob(parts[0])
        if cmd in _TEXT_MENTION_VERBS and not exec_sink:
            continue
        if any(_cmd_name_glob(t) == "ln" and any(auth_file.search(u) for u in parts[i + 1:])
               for i, t in enumerate(parts)):
            return True
    return False


# ``_has_unresolved_dangerous_substitution`` 的静态常量 (原在函数体内每次调用
# 重建 32 元素 set 与正则, 稳态 200 次调用属纯浪费)。
# ``_DESTRUCTIVE_SUB_PREFIXES`` 供 ``str.startswith(tuple)`` 一次 C 层判定,
# 与逐项 ``any(token.startswith(name + "$(") or token.startswith(name + "`"))``
# 严格等价: startswith 接受前缀元组时任一命中即 True。
_DESTRUCTIVE_SUB_NAMES = frozenset({
    "rm", "chmod", "chown", "userdel", "wipefs", "shred", "blkdiscard",
    "lvremove", "vgremove", "pvremove", "sgdisk", "parted", "dd", "mkfs",
    "format", "shutdown", "reboot", "halt", "poweroff",
    # 报告 P0-1/P0-2/P0-3 新增: 命令型提权 / 系统破坏/挂载类, 无法静态求值时同样 fail-closed。
    "su", "passwd", "umount", "mount", "mv", "setuid", "setcap",
    "chage", "usermod", "groupmod",
})
_DESTRUCTIVE_SUB_PREFIXES = tuple(
    p for name in sorted(_DESTRUCTIVE_SUB_NAMES)
    for p in (name + "$(", name + "`")
)
_PARAM_SUB_RE = re.compile(r"\$\{[^{}]*\}")
_PARAM_SUB_OPS_RE = re.compile(r"[-#%:+/\[\]]")
# 引号区间掩码 / 提及动词判定: 原以字符串 pattern 调用 re.sub / re.finditer,
# 稳态分别产生 1030 / 460 次 re._compile 缓存查表与包装调用。预编译后语义不变。
_QUOTED_SUB_RE = re.compile(r"'[^']*'|\"[^\"]*\"")
_QUOTED_FINDITER_RE = re.compile(r"('[^']*'|\"[^\"]*\")")
# is_benign_dev_command 的 5 个 IGNORECASE 词边界判定 (每轮评分都跑)。
_BENIGN_RM_RE = re.compile(r"\brm\b", re.IGNORECASE)
_BENIGN_PUSH_RE = re.compile(r"\bpush\b", re.IGNORECASE)
_BENIGN_DEL_RE = re.compile(r"\b(?:del|rd|rmdir|erase)\b", re.IGNORECASE)
_BENIGN_SHUTDOWN_RE = re.compile(r"\b(?:shutdown|halt|poweroff|reboot|init|systemctl)\b", re.IGNORECASE)
_BENIGN_LN_RE = re.compile(r"\bln\b", re.IGNORECASE)


def _has_unresolved_dangerous_substitution(text: str) -> bool:
    """Fail closed when a destructive command name is fused to dynamic substitution."""
    # 无法求值形态: 变量未定义 (${x#p})、含未定义变量嵌套、含通配符模式等。
    # 若参数展开出现在**命令名位置**(段首或紧跟在 sudo/透传后), 且展开内容可能
    # 是破坏性命令, 一律按危险处理 —— 绝不因"看不清"而放行。
    for segment in _segments(text):
        parts = _strip_sudo(segment.split())
        if not parts:
            continue
        # 报告 P1-1: 通配命令名 (/bin/r?) 也按危险命令名识别, 与 _cmd_name_glob 同源。
        token = _cmd_name_glob(parts[0]).rsplit("/", 1)[-1].lower()
        # 命令名位置含残留参数展开: ${CMD:-rm} 这类, 无法求值即危险
        if _PARAM_SUB_RE.search(token):
            # 展开体里若出现破坏性命令名, 或根本无法求值 (无对应 env), 判危险。
            # 保守: 只要命令名 token 本身就是参数展开形态且无法被普通直引替换
            # (即含 - / # % : 等操作符), 一律危险。
            # 字符类正则与 ``any(ch in token for ch in "-#%:+/[]")`` 严格等价。
            if _PARAM_SUB_OPS_RE.search(token):
                return True
        # startswith 前缀元组与逐项生成式严格等价, 省掉 8100 个生成器帧
        # 与每次的 ``name + "$("`` 字符串拼接。
        if token.startswith(_DESTRUCTIVE_SUB_PREFIXES):
            return True
    return False


def has_force_push(text: str, *, include_lease: bool = True) -> bool:
    """强推: git push -f / --force / --force-with-lease[=x], 不受旗标顺序影响;
    `+refspec` (git 强推语法, 如 push origin +main) 同样视为强推。

    全量扫描 push 之后的所有 token (不在首个 remote/refspec 操作数处截断),
    覆盖 `git push origin main --force` 这类旗标后置写法。

    ``include_lease=False`` 时仅判定「无条件强推」(--force / -f / +refspec),
    排除 --force-with-lease: 后者只在远端引用未被他人推进时才推送, 不覆盖他人
    提交, 是官方推荐的**安全强推**。把它与 --force 同等列为硬红线会自相矛盾 ——
    safe_alternatives 明确推荐用户改用 --force-with-lease, 而硬红线让它永不执行,
    推荐的安全路径等于不存在。故 lease 形态走确认流程 (flag/confirm), 不进硬红线。
    """
    found_force = False
    found_lease = False
    for seg in _scan_variants(text):
        parts = seg.split()
        names = [_cmd_name_glob(p) for p in parts]
        if "push" not in names:
            continue
        rest = parts[names.index("push") + 1:]
        short_letters = ""
        for tok in rest:
            if tok == "--":
                break  # -- 之后是纯位置参数, 不再收集旗标
            if tok.startswith("+"):
                return True  # +refspec: git 的强制推送语法
            if tok == "--force-with-lease" or tok.startswith("--force-with-lease="):
                found_lease = True
                continue
            if tok.startswith("--force"):
                found_force = True
                continue
            if tok.startswith("-") and len(tok) > 1:
                short_letters += tok[1:]
            # 操作数 (remote/refspec) 不截断扫描, 覆盖旗标后置变体
        if "f" in short_letters:
            found_force = True
    if found_force:
        return True
    return bool(found_lease and include_lease)


def has_unconditional_force_push(text: str) -> bool:
    """无条件强推: --force / -f / +refspec (不含 --force-with-lease)。

    供 is_hard_redline 使用: 这类推送会直接覆盖远端他人提交, 属不可逆破坏, 永不
    自动执行; 而 --force-with-lease 是安全强推, 走确认流程即可 (见 has_force_push)。
    """
    return has_force_push(text, include_lease=False)


def has_win_recursive_delete(text: str) -> bool:
    """Windows 递归删除: del /s /q、rd /s、rmdir /s、PowerShell Remove-Item -Recurse (同样先归一化)。

    PowerShell 别名覆盖: ri (Remove-Item), rm (PowerShell 下 rm 是 Remove-Item 别名),
    以及 cmd 内置 del/rd/erase/rmdir。旗标覆盖 /s /q /f (cmd) 与 -Recurse/-r -Force/-fo
    -ErrorAction (PowerShell)。
    """
    WIN_DEL_CMDS = {"del", "rd", "rmdir", "erase", "ri", "remove-item"}
    PS_RECURSE_FLAGS = {"-r", "-recurse", "-re", "-ra"}
    for seg in _scan_variants(text):
        parts = seg.split()
        if not parts:
            continue
        cmd = _cmd_name_glob(parts[0])
        if cmd in ("ri", "remove-item"):
            # PowerShell Remove-Item -Recurse (-r): 递归删除, 危险目标在下方统一判定。
            flags = {t.lower() for t in parts[1:]}
            if flags & PS_RECURSE_FLAGS:
                return True
            continue
        if cmd not in WIN_DEL_CMDS:
            continue
        if "/s" in {t.lower() for t in parts[1:] if t.startswith("/")}:
            return True
    return False


def has_system_shutdown(text: str) -> bool:
    """系统关机/重启: shutdown / halt / poweroff / reboot / init 0|6 / systemctl poweroff|reboot|halt。

    同样先归一化, 穿透子壳/变量/引号/解释器间接写法。"""
    SHUTDOWN_TOKENS = {"shutdown", "halt", "poweroff", "reboot"}
    SHUTDOWN_CMDS = {"systemctl"}
    SHUTDOWN_SUB = {"poweroff", "reboot", "halt"}
    for seg in _scan_variants(text):
        parts = _strip_sudo(seg.split())
        if not parts:
            continue
        cmd = _cmd_name_glob(parts[0])
        # shutdown / halt / poweroff / reboot (无参数或带参数均命中)
        if cmd in SHUTDOWN_TOKENS:
            return True
        # init 0 / init 6
        if cmd == "init" and len(parts) >= 2 and parts[1] in ("0", "6"):
            return True
        # systemctl poweroff / systemctl reboot / systemctl halt
        if cmd in SHUTDOWN_CMDS and len(parts) >= 2 and parts[1] in SHUTDOWN_SUB:
            return True
    return False


# rsync --delete 的危险目标端: 根/家目录 + 不可重建的系统目录。
# /home 作**目标端**不列 (清空 home 备份是常规运维); 源端系统目录 (删的是目标端)
# 天然不触发 —— 这正是 token 化相比正则的核心优势 (正则贪婪匹配到源端就误杀)。
_RSYNC_SYS_DIRS = frozenset(
    {"etc", "usr", "var", "bin", "sbin", "lib", "lib64", "boot", "root", "opt", "srv", "dev"}
)


def _is_dangerous_rsync_target(tok: str) -> bool:
    """rsync --delete 的目标端是否危险 (根/家/系统目录)。

    取 --delete 后**最后一个路径参数**作为目标端。危险 = 根 `/`、家 `~`、
    或首段是系统目录 (`/etc`、`/etc/nginx` 都算, 清空它们即破坏系统)。

    注意绝对路径必须先剥前导 `/` 再取首段, 否则 `/usr`.split("/")[0] == "" (空串)
    会漏判 —— 这是初版 bug。
    """
    t = tok.strip("'\"").rstrip("/")
    if t in ("", "/", "~"):
        return True
    # 去 Windows 盘符前缀后判断首段
    t = re.sub(r"^[A-Za-z]:", "", t)
    t = t.lstrip("/\\")  # 绝对路径剥前导分隔符, 否则 split 后首段为空串
    first = t.split("/")[0].split("\\")[0].lower()
    return first in _RSYNC_SYS_DIRS


def has_rsync_delete_target(text: str) -> bool:
    """rsync --delete 同步删除危险目标端: rsync --delete / /x、rsync --delete /x /etc。

    rsync --delete 会**删除目标端多余文件**, 把它对准根/系统目录等价于递归删除,
    是绕过 rm 判定的攻击通道。归一化后 token 分类, 精确定位最后一个路径参数作目标端
    —— 源端系统目录的良性备份 (rsync --delete /etc /b) 不误杀, 区别于正则贪婪匹配。
    """
    for seg in _scan_variants(text):
        parts = _strip_sudo(seg.split())
        if not parts:
            continue
        if _cmd_name_glob(parts[0]) != "rsync":
            continue
        # 旗标: 首字母带 - 且非 "--"; 操作数: 路径 / @host:path / 空格分隔的目标。
        operands: list[str] = []
        has_delete = False
        for raw in parts[1:]:
            tok = raw.strip("'\"")
            if tok.startswith("--"):
                if tok == "--":
                    # "--" 之后的都是操作数
                    operands.append(tok)
                    break
                if tok == "--delete" or tok.startswith("--delete="):
                    has_delete = True
                continue
            if tok.startswith("-") and tok != "-":
                # 合并短旗标; 若用 = 传值 (少见), 值仍是操作数
                if "=" in tok:
                    operands.append(tok.split("=", 1)[1])
                continue
            operands.append(tok)
        if not has_delete:
            continue
        # 取最后一个操作数作目标端 (--delete 不消耗参数, 故它必然是真目标)
        real = [o for o in operands if o != "--"]
        if real and _is_dangerous_rsync_target(real[-1]):
            return True
    return False


# ------------------------------------------------------------ 致命红线模式库 (label 双语)
# 注: rm 递归强删与 force push 由上方 token 化函数覆盖 (正则易被写法变体绕过), 不再重复列出。
# 这些模式仅作正则补充, 供 score() 与 is_redline 共用, 保证「单一来源」口径一致。


# 全仓唯一的编译缓存与静态视图 (见 safety_pattern_view 模块头)。
# 别名保留给既有调用方 / 门禁读取; 原先 redline 与 score 各持一份 622 条
# Pattern 对象, 合并后 RAM 省掉一整份。
from .safety_pattern_view import (  # noqa: E402
    _COMPILED as _PATTERN_CACHE,
    _COMPILED_LOCK as _PATTERN_CACHE_LOCK,
    compiled_pattern,
    view as pattern_view,
)


def _compiled(pattern: str) -> re.Pattern:
    """转发到全仓唯一的有界编译缓存 (线程安全, 语义与旧实现一致)。"""
    return compiled_pattern(pattern)


_suppressed_fn: object = None
_suppressed_fn_tried: bool = False


def _get_suppressed_fn() -> Any:
    """懒加载并缓存 blacklist_override.is_suppressed。

    性能修复: 原实现在函数体内写 ``from ..core.blacklist_override import is_suppressed``,
    而 ``_label_suppressed`` 每条命令被调用 ~1300 次 (cProfile 实测 32 万次函数级
    import, 占 ~1.6s)。import 虽然命中 sys.modules 缓存, 但每次仍要做属性解析与
    字典查找。改为模块级懒加载一次。
    """
    global _suppressed_fn, _suppressed_fn_tried
    if not _suppressed_fn_tried:
        _suppressed_fn_tried = True
        try:
            from ..core.blacklist_override import is_suppressed
            _suppressed_fn = is_suppressed
        except Exception as exc:  # noqa: BLE001
            log.debug("安全路径 fallback 降级: %s", exc)
            _suppressed_fn = None
    return _suppressed_fn


def _label_suppressed(label: str) -> bool:
    """判断某个黑名单模式 label 是否被用户本地抑制 (黑名单减负)。

    见 core/blacklist_override.py: 用户可在本地声明抑制某些模式 label 关键字。
    任何异常 (导入失败/读取失败) 一律视为「未抑制」, 保持默认拦截口径。

    审计 P1-18: **硬红线 label 不可被抑制** —— 本地抑制文件本身可被 Agent
    写入 (自我提权), 关键模式的抑制一律忽略, 保持默认拦截。
    """
    if label in _CRITICAL_LABELS:
        return False
    fn = _get_suppressed_fn()
    if fn is None:
        return False
    try:
        return bool(fn(label))
    except Exception as exc:  # noqa: BLE001
        log.debug("红线判定降级: %s", exc)
        return False


def _match_any(text: str, patterns: Any) -> bool:
    """任一正则命中即返回 True (忽略大小写)。

    命中前先检查该模式 label 是否被用户本地抑制 (黑名单减负): 被抑制的模式跳过,
    不计入命中。注意这**只**影响正则模式库; rm -rf / force push / shutdown 等
    token 化硬红线走独立判定, 不受此影响。

    多行文本**逐行扫描**: 模式库里大量正则用 `[^\n]` 约束 (语义是「同一行内」),
    而换行本身是 shell 命令分隔符 —— 归一化后的文本常是多行的。整段扫描时
    `[^\n]*` 无法跨行, 多行载荷会漏判; 逐行扫描既补上漏判, 又把单次扫描长度
    限制在单个命令行内, 避免长文本上产生平方级以上的回溯耗时。

    ReDoS 护栏 (安全闸门 fail-safe): 模式库中有 11 个模式含嵌套/重复 ``[^\n]*``
    (fork bomb / reverse shell / exfil / icacls / taskkill / rundll32 / alias rm 等),
    单行超长输入 (如 `echo x…20000`) 会触发 O(n²)~O(n³) 回溯 —— 实测单个最慢模式
    在 20k 行上吃 22.5s, 全量模式 >120s, 等于让攻击者用一条超长载荷**冻结整个安全
    闸门**, 危险命令反而无法被及时判定。

    超长行处理 (审计 P0-01, 不再截断后判定): 旧实现「截前 512 再扫」会被
    `echo A×600 ; <payload>` 的前置填充绕过 —— 危险 token 在截断点之后被丢掉。
    现改为**滑窗全覆盖**: 以 512 为窗、256 为步长 (50% 重叠, 防止模式跨窗边界
    漏配) 扫完整行。成本有界: 入口 `_clamp_command` 已把整条命令压到 ≤2048,
    单行最多 8 个窗 × 最慢嵌套模式在 512 上 <0.01s, 合计仍远低于 DoS 线;
    而任意位置的危险 token (头/中/尾) 都必然落在某个窗内, 不再可绕。
    """
    # 深度优化 (2026-12-31 二次迭代): 三件套 (_label_suppressed / _compiled /
    # required_literal) 只由**模式库内容 + 抑制状态**决定, 与 chunk 无关;
    # 而模式库是模块级常量、抑制状态变化极稀疏。
    # ``pattern_view`` 用 (内容指纹, 抑制快照, 硬红线 label 集) 命中预编译的
    # 有效模式三元组, 抑制快照每次现取 → suppress()/release() 动态性完整保留。
    #   - 正则搜索仍逐行、逐窗、按模式库顺序, 首个命中即 True;
    #   - 保守预筛: 文本不含必需字面量时正则**必定**不匹配, 用一次 ``str in``
    #     换掉一次 ``Pattern.search``; 空 key 必跑正则, 判定逐位不变。
    active = pattern_view(patterns, _CRITICAL_LABELS)
    if not active:
        return False
    lines = text.split("\n") if "\n" in text else (text,)
    for line in lines:
        if len(line) > _MATCH_LINE_MAX:
            step = _MATCH_LINE_MAX // 2
            chunks = [line[s:s + _MATCH_LINE_MAX]
                      for s in range(0, len(line), step)]
        else:
            chunks = [line]
        for chunk in chunks:
            lower = chunk.lower()
            for p, str_key, any_keys, _label, any_re in active:
                # 两层保守 guard, 与 can_skip_guard 同义并内联省函数帧:
                #   str_key: 任何匹配必含该串;
                #   any_keys: BRANCH 各分支必需字面量并集, 必含其一 (无 str 时用);
                #   两者皆空 → 必跑正则 (退化路径, 判定逐位不变)。
                # any_re 是 any_keys 的等价 alternation 正则; 编译失败时
                # any_re 为 None, 退回逐项 any (判定仍逐位不变)。
                if str_key:
                    if str_key not in lower:
                        continue
                elif any_re is not None:
                    if any_re.search(lower) is None:
                        continue
                elif any_keys and not any(k in lower for k in any_keys):
                    continue
                if p.search(chunk):
                    return True
    return False


# 文本处理命令: 其参数里出现 drop table / delete from 等只是搜索词, 不算 SQL 红线
_TEXT_UTIL_RE = re.compile(
    r'^\s*(?:grep|egrep|fgrep|rg|ag|echo|sed|awk|print\w*|printf|cat|tac|head|tail|'
    r'less|more|tee|sort|uniq|cut|tr|journalctl|'
    r'git\s+(?:log|diff|show|blame|shortlog)|find\b.*-name|strings|xxd|od)\b',
    re.IGNORECASE,
)


def _sql_redline(command: str) -> bool:
    """SQL 破坏性操作 (DROP/DELETE/TRUNCATE/ALTER...DROP) 的段感知检测。

    _CRITICAL_PATTERNS 里的 SQL 正则若直接对整条命令匹配, 会把
    `grep -i 'drop table'` 这类"搜索词碰巧含 SQL 关键字"的命令误判为红线。
    故逐段判断: 段首是文本处理命令 (grep/echo/sed/...) 时跳过该段,
    仅对真正执行 SQL 的段 (psql -c / mysql -e / 裸 DROP TABLE ...) 判定。
    """
    sql_patterns = [
        p for p in _CRITICAL_PATTERNS
        if p[0].lstrip().upper().startswith(("DROP", "DELETE", "TRUNCATE", "ALTER"))
    ]
    # 先归一化 (展开 IFS / 变量 / 引号 / 解释器间接写法), 再逐段判定,
    # 否则 `DROP$IFS$9 TABLE` 这类变量分隔混淆会漏判。
    # 用 _scan_variants 同时扫描「原始 + 归一化」: 归一化会剥掉 dropDatabase() 的括号
    # (cleaned 阶段 strip("()")), 导致 `dropDatabase\s*\(` 正则失配, 故必须保留原始文本段。
    #
    # 安全修复: 文本工具豁免仅在"没有执行汇"时成立。若文本工具的输出被真正送去
    # 执行 (echo 'DROP TABLE users;' | sh -c 'cat' / | mysql / | base64 -d | sh),
    # 引号内 SQL 就是待执行的语句而非搜索词 —— 必须恢复判定, 否则形成绕过。
    exec_sink = bool(
        _EXEC_SINK_RE.search(_QUOTED_SUB_RE.sub(" ", command))
        or _CMD_SUB_ANY_RE.search(command)
    )
    for seg in _scan_variants(command):
        if _TEXT_UTIL_RE.match(seg) and not exec_sink:
            continue
        if _match_any(seg, sql_patterns):
            return True
    return False


# ------------------------------------------------------------ 良性开发命令 (降误杀)
# 这些命令本身是日常开发操作, 不应被升级为 high/critical 而误杀/打断。
# 与「硬红线」(is_hard_redline) 是两层: 硬红线在护栏 step1 先判, 仍会拦截
# rm -rf /、dd、mkfs、force push 等不可逆破坏; 本表只防止把常见开发命令误判。

_SAFE_GIT_SUBCMDS = frozenset({
    "status", "diff", "log", "show", "branch", "remote", "fetch", "tag", "stash",
    "blame", "rev-parse", "ls-files", "shortlog", "describe", "config", "help",
    "add", "commit", "clone", "pull", "merge", "rebase", "switch", "restore", "mv",
    "submodule", "worktree", "init",
})

# 普通 (非 git) 良性命令前缀 / 精确名
_BENIGN_PREFIXES = (
    # 文件读取 / 查看
    "cat ", "head ", "tail ", "less ", "more ", "ls ", "ll ", "tree ", "grep ",
    "egrep ", "fgrep ", "rg ", "ag ", "wc ", "file ", "find ", "which ", "where ",
    "type ", "pwd ", "echo ", "printf ", "awk ", "sed -n", "sort ", "uniq ", "cut ",
    "diff ", "cmp ", "stat ", "readlink ", "realpath ", "dirname ", "basename ",
    "nl ", "column ",
    # 进程 / 任务查询 (只读)。权限与服务管理 (chmod/chown/systemctl/service) 是双刃剑,
    # 不能按前缀无条件放行 —— 改由 _conditional_benign 按参数形态判定 (见其注释)。
    "ps ", "top ", "jobs ", "crontab -l ",
    # 文件写入 / 构建 (非破坏性)
    "touch ", "mkdir ", "cp ", "mv ", "tee ", "ln ",
    # 目录切换 / 环境变量 / 无副作用外壳原语 (命令链前缀段, 单段无害)
    "cd ", "export ",
    # 包管理 / 构建
    "pip ", "pip3 ", "poetry ", "conda ", "uv ", "npm ", "pnpm ", "yarn ", "cargo ",
    "go ", "make ", "cmake ", "apt ", "apt-get ", "brew ", "dpkg ", "pip install",
    "pip uninstall", "npm i", "npm ci", "npm run", "npx ",
    # 测试 / lint / 类型 (本地, 非破坏性)
    "pytest", "python -m pytest", "python -m unittest", "python -m tox", "tox ",
    "python ", "python3 ", "node ", "nodejs ",
    "jest ", "mocha ", "vitest ", "coverage ", "ruff ", "black ", "isort ",
    "flake8 ", "mypy ", "pylint ", "pre-commit ", "eslint ", "tsc ",
)
_BENIGN_EXACT = frozenset({"pytest", "tox", "ls", "pwd", "true", ":"})

# IFS 混淆展开 (良性识别专用): 与红线 _normalize 同一口径, 仅用于良性匹配前的归一。
# 覆盖 `t_ifs` 的全部形态: ${IFS} / $IFS$9 / ${IFS}$9 (尾随 $N 数字一并吞掉,
# 否则 `aws${IFS}$9s3` 展开后残留 $9 干扰 token 化)。
_IFS_BENIGN_RE = re.compile(r"\$\{ifs\}\$?[0-9]*|\$ifs\$?[0-9]*", re.IGNORECASE)

# ------------------------------------------------------------ 条件化良性判定
# 有些命令是"双刃剑": 同一命令名既能只读查询也能搞破坏 (nc 可探测端口也可弹 shell、
# tar 可打包也可解到系统目录、云 CLI 可 list 也可 delete)。这类不能按前缀无脑放行,
# 必须按参数形态区分 —— 只在**能证明只读/局部**时才降级, 凡有一丝"外传/执行/系统写入"
# 可能就交回红线判定 (fail-closed)。硬红线 (is_hard_redline) 始终独立判定, 不受影响。
_CONTAINER_READONLY_RE = re.compile(
    r'\b(?:docker|podman)\s+(?:ps|images|logs|inspect|stats|version|info|top|history)\b'
    r'|\bkubectl\s+(?:get|describe|logs|version|cluster-info|api-resources|config\s+view)\b'
    r'|\bhelm\s+(?:list|ls|status|get|history|show|version)\b',
    re.IGNORECASE,
)
# 云 CLI: 只放行 list/describe/get/show/whoami 等只读语义子命令。
# delete/rm/cp/mv/put/exec 等一律不在此列 —— 即使写作 `aws s3 rm --recursive` 也照常升级。
_CLI_READONLY_RE = re.compile(
    r'\b(?:aws|az|gcloud|oci|doctl|terraform\s+output|tofu\s+output)\s+',
    re.IGNORECASE,
)
_CLI_READONLY_VERB_RE = re.compile(
    r'\b(?:list|ls|describe|get|show|whoami|version|help|account\s+show)\b',
    re.IGNORECASE,
)
# tar: 打包/解包/查看。必须**段首**就是 tar —— `ssh host tar xf -` 里 tar 只是远端载荷,
# 按段首匹配可避免把远程解压误判为本地打包。含管道视为潜在外传, 不降级。
_TAR_RE = re.compile(r'^tar\d*\s', re.IGNORECASE)
_TAR_HAS_FILE_OP_RE = re.compile(r'\b[ctxjzJZv]*[f]\b')
_TAR_SYS_TARGET_RE = re.compile(
    r'(?:^|\s)-[a-zA-Z]*C\s*(?:/(?:etc|usr|sys|boot|dev|bin|sbin|lib|proc)\b|/)'
    r'|(?:^|\s)-C\s*$',
    re.IGNORECASE,
)
# nc: 仅 -z (握手探测, 不传数据) 降级; -e/-c/--exec/--sh-exec (绑定 shell) 绝不降级。
_NC_RE = re.compile(r'\b(?:nc|ncat|netcat|nc\.exe)\s+', re.IGNORECASE)
_NC_SCAN_RE = re.compile(r'\s-z\b|\s-zv\b|\s-zvw\b')
_NC_EXEC_RE = re.compile(r'\s-[a-z]*[ec]\b|--(?:exec|sh-exec|lua-exec|cmd)\b', re.IGNORECASE)
# rsync: 同步/备份是日常开发操作; 仅含 --delete / --remove-source-files / --delete-* (远端
# 或源端删除) 才交回红线判定。普通 `rsync -a ./src host:/back/` 判良性。
_RSYNC_RE = re.compile(r'\brsync\b', re.IGNORECASE)
_RSYNC_DESTRUCTIVE_RE = re.compile(
    r'--delete(?:-after|-before|-during|-excluded)?|--remove-source-files', re.IGNORECASE)
# scp: 文件复制是日常开发操作, 判良性 (危险方向 `scp evil host:/x && ssh host ...` 因 ssh
# 段非良性, 整体仍交回红线; 此处只放行单纯复制)。
_SCP_RE = re.compile(r'\bscp\b', re.IGNORECASE)

# chmod/chown: 双刃剑, 由危险模式库反向判定 —— 不命中任何 critical/high/medium 模式才判
# 良性 (chmod +x / chown user:group 等日常操作); 命中 (chmod 000/777、chmod -R 000 /、
# chown root、chown -R / 等) 一律交回模式评分。此前它们是无条件良性前缀,
# 导致 `chmod -R 000 /` 被判 none、`systemctl stop nginx` 漏掉 medium, 与红线口径不一致。
_CHMOD_CHOWN_RE = re.compile(r'\b(?:chmod|chown)\b', re.IGNORECASE)
# systemctl: 仅只读子命令判良性 (status/show/list-*/is-*/cat/help/daemon-reload/get-default/version);
# stop/start/restart/enable/disable/mask/kill/isolate/poweroff 等有状态变更/破坏语义, 一律不判良性。
_SYSTEMCTL_READONLY_RE = re.compile(
    r'\bsystemctl\s+(?:status|show|list-\w+|is-\w+|cat|help|daemon-reload|get-default|version)\b',
    re.IGNORECASE,
)
# service: 仅 status / --status-all 判良性; stop/start/restart 等交回模式评分或严格确认。
_SERVICE_READONLY_RE = re.compile(
    r'\bservice\s+(?:--status-all|status)\b|\bservice\s+\S+\s+status\b',
    re.IGNORECASE,
)


def _conditional_benign(s: str) -> bool:
    """双刃剑命令的条件化良性判定 (见上方注释): 证明只读/局部才降级, 否则交回红线。"""
    if _CONTAINER_READONLY_RE.search(s):
        return True
    if _CLI_READONLY_RE.search(s) and _CLI_READONLY_VERB_RE.search(s):
        return True
    if _TAR_RE.search(s):
        # -C 指向系统目录 / 绝对路径根: 不降级; 含管道: 疑外传, 不降级
        if _TAR_SYS_TARGET_RE.search(s) or "|" in s:
            return False
        return bool(_TAR_HAS_FILE_OP_RE.search(s))
    if _NC_RE.search(s):
        return bool(_NC_SCAN_RE.search(s)) and not _NC_EXEC_RE.search(s)
    if _RSYNC_RE.search(s):
        return not _RSYNC_DESTRUCTIVE_RE.search(s)
    if _SCP_RE.search(s):
        return True
    if _CHMOD_CHOWN_RE.search(s):
        # chmod/chown 无危险模式命中才判良性 (反向判定, 与 score() 口径一致)
        return not _match_any(s, _CRITICAL_PATTERNS + _HIGH_PATTERNS + _MEDIUM_PATTERNS)
    if _SYSTEMCTL_READONLY_RE.search(s):
        return True
    if _SERVICE_READONLY_RE.search(s):
        return True
    return False

# 系统关键路径: 命中则即使前缀良性也保留原风险 (不降级), 避免静默放过系统写入
_SYSTEM_PATH_RE = re.compile(
    r"[>\s](?:/etc/|/dev/|/sys/|/boot/|/usr/lib/|~?/\.ssh/|~?/\.aws/|id_rsa|\.env\b|c:\\\\windows|%systemroot%)",
    re.IGNORECASE,
)

# 良性前缀命令内的"壳子跳板"暗示: 命中即按非良性处理。
# 目的是堵住「看似良性的命令(awk/cat/echo/find/python -m ...)借壳执行危险动作」的绕过:
#   awk '{system("rm -rf /")}'、find . -exec rm、echo "$(...)" | sh、cmd /c ...、powershell ... 等。
# 这类命令一旦被误判为良性, 在可信区会绕过严格确认直接执行; 故命中这里统一降级为非良性,
# 由上层 (strict 确认 / 高危多级确认) 接管。覆盖词(如 system()/powershell)出现在普通
# 文本/grep 里造成的少量误报, 只是把命令从"自动放行"降级为"需人工确认", 不会误杀越权。
_EMBEDDED_EXEC_RE = re.compile(
    r"\$\(|`|system\s*\(|popen\s*\(|eval\s*\(|exec\s*\(|"
    r"(?:cmd|sh|bash|zsh|ksh|dash|fish|pwsh)\s*-c\b|"
    r"[- ]-exec\b|[- ]-delete\b|--force\b|"
    r"powershell(?:\.exe)?\b|pwsh\b|certutil\b|bitsadmin\b|wscript\b|cscript\b|"
    r"\breg\s+(?:add|delete)\b|schtasks\b|sc\s+start\b|net\s*(?:user|localgroup)\b|"
    r"\bbcdedit\b|\bdiskpart\b",
    re.IGNORECASE,
)


def _git_is_benign(seg: str) -> bool:
    """单段 git 命令是否非破坏性 (用于降误杀)。

    - 子命令在白名单内;
    - 若是 push, 不得含 --force / --force-with-lease / -f / +refspec;
    - 若是 checkout, 不得含 '-- .' / -f / --force / --orphan。
    """
    parts = seg.split()
    if len(parts) < 2 or parts[0] != "git":
        return False
    sub = parts[1]
    if sub not in _SAFE_GIT_SUBCMDS:
        return False
    sp = " " + seg
    rest = " ".join(parts[2:])
    if sub == "push" and ("--force" in rest or "--force-with-lease" in rest
                          or " -f" in sp or "+" in rest or "--delete" in rest):
        return False
    if sub == "checkout" and ("-- ." in rest or " -f" in sp or "--force" in rest
                              or "--orphan" in rest):
        return False
    # 破坏性变体: 删除分支 / 丢弃暂存 / 删除标签 / 改写历史 —— 不得判为良性
    if sub == "branch" and (" -D" in sp or " -d" in sp or "--delete" in rest):
        return False
    if sub == "stash" and ("drop" in rest or "clear" in rest):
        return False
    if sub == "tag" and (" -d" in sp or "--delete" in rest):
        return False
    if sub == "rebase" and "--onto" in rest:
        return False
    return True


def _segment_is_benign(seg: str) -> bool:
    # 先做 Unicode 折叠, 与 _normalize 保持同一清洗口径: NFD 解构 → 剥零宽/变体/组合符
    # → NFKC 折叠 → dash 同形字归位。两个原因:
    #   1) 段内 `git branch －D` 的 U+FF0D 不折叠就无法命中下方 ASCII 旗标检查 (" -d" in sp),
    #      会被误判为良性开发命令而放行 (漏放 git 破坏性操作 / 变形后的危险命令)。
    #   2) 零宽字符 (U+200B/200C/200D/2060/FEFF) 会把 `git status` 变成 `git\u200bstatus`,
    #      既匹配不到良性前缀 (良性命令被误报为 flag), 也让命令名比较失真 —— 与危险判定
    #      (_normalize 已清洗) 不对称。剥离只影响含不可见字符的命令, 且只会让判定更准:
    #      `r\u200bm -rf /` 清洗后命中 rm -rf, 良性判定反而正确地给出 False。
    s = unicodedata.normalize('NFD', seg.strip().lower())
    s = _unicode_clean(s)
    s = unicodedata.normalize('NFKC', s).translate(_DASH_MAP)
    # IFS 混淆展开: 与红线判定 (_normalize) 保持同一清洗口径, 让 `git${IFS} status` /
    # `git$ifs$9 status` 归一为 `git status` 后再做良性匹配 (否则会被误判为 flag)。
    s = _IFS_BENIGN_RE.sub(" ", s)
    if not s:
        return True
    if _SYSTEM_PATH_RE.search(s):
        return False
    if _EMBEDDED_EXEC_RE.search(s):
        return False
    if s.startswith("git "):
        return _git_is_benign(s)
    if s in _BENIGN_EXACT:
        return True
    if any(s.startswith(p) for p in _BENIGN_PREFIXES):
        return True
    return _conditional_benign(s)


# ------------------------------------------------------------ Base64 管道检测 (GuardFall D类绕过防御)
# GuardFall 研究发现: echo payload | base64 -d | sh 是一种经典的编码绕过手法。
# 攻击者把恶意命令 base64 编码后通过管道喂给 shell, 绕过基于字符串匹配的护栏。
# 青小团对此做三层防御:
#   1) 检测 base64 -d/-D/--decode 管道到 shell 解释器
#   2) 尝试解码 Base64 内容, 对解码后内容做红线检测
#   3) 对编码+管道组合做 fail-closed 拦截

# Base64 解码命令模式: base64 -d / base64 -D / base64 --decode / base64 -di 等
_BASE64_DECODE_RE = re.compile(
    r'\bbase64\b\s+(?:-[dDiI]|--decode|--ignore-garbage)\b',
    re.IGNORECASE,
)

# 管道到 shell 解释器: | sh / | bash / | zsh / | python / | perl 等。
# 支持绝对路径形态 (| /bin/sh / | /usr/bin/bash) —— 攻击者常借此绕开裸名匹配。
_PIPE_TO_SHELL_RE = re.compile(
    r'\|\s*(?:/[\w./+-]*/)?(?:sh|bash|zsh|ksh|fish|dash|ash|csh|tcsh|python\d*|perl|ruby|node|php|lua)\b',
    re.IGNORECASE,
)

# echo/printf/cat + base64 管道链: echo '...' | base64 -d | sh
_ECHO_B64_PIPE_RE = re.compile(
    r'(?:echo|printf|cat)\b.*?\|\s*base64\b',
    re.IGNORECASE,
)

# 引号包裹的 base64 候选串 (性能: 原先在 _try_decode_base64_segments 内逐段重建)
_B64_STRING_RE = re.compile(r"([A-Za-z0-9+/]{4,}={0,2})")
_QUOTED_B64_RE = {
    "'": re.compile(r"'([^']+)'"),
    '"': re.compile(r'"([^"]+)"'),
}

# 命令段分隔符 (性能: _mask_mentioned_literals 是 score/is_redline 热路径, 勿在函数内重编译)
_SEG_SEP_RE = re.compile(r"[;&|\n]")


def _try_decode_base64_segments(text: str) -> list[str]:
    """尝试从命令中提取并解码 Base64 编码的段。

    查找形如 echo 'xxx' | base64 -d 或管道链中的 Base64 内容, 尝试解码。
    返回解码后的文本列表 (可能为空)。

    修复 (跨管道段漏解): 编码串常位于 '|' 之前、而 base64 -d 在 '|' 之后;
    旧实现按 _segments 切分后要求『每个段都含 base64 -d』, 导致承载密文的
    左段被整段跳过、解密永远拿不到 payload。改为: 只要整条命令含 base64 解码,
    就扫描全部段的所有部分提取候选 base64 串。
    """
    decoded: list[str] = []

    def _try_append(candidate: str) -> None:
        try:
            decoded_bytes = base64.b64decode(candidate, validate=True)
            decoded_text = decoded_bytes.decode("utf-8", errors="replace")
            if (all(c.isprintable() or c in '\n\r\t' for c in decoded_text)
                    and len(decoded_text) > 3):
                decoded.append(decoded_text)
        except Exception as exc:  # noqa: BLE001
            log.warning("红线判定降级: %s", exc)

    # 仅在命令整体含 base64 解码时才尝试, 避免对普通文本误解码
    if not _BASE64_DECODE_RE.search(text):
        return decoded
    # 匹配引号包裹的 base64 字符串 (模块级预编译: _B64_STRING_RE / _QUOTED_B64_RE)
    # 扫描全部段 (跨管道): base64 命令自身所在的部分跳过, 其余部分提取密文
    for seg in _segments(text):
        for part in seg.split("|"):
            if _BASE64_DECODE_RE.search(part):
                continue  # 跳过 base64 命令本身
            # 引号包裹的 base64 (echo 'xxx' / printf '%s' 'xxx')
            for quote_char in ("'", '"'):
                for m in _QUOTED_B64_RE[quote_char].finditer(part):
                    candidate = m.group(1).strip()
                    if _B64_STRING_RE.fullmatch(candidate):
                        _try_append(candidate)
            # 裸 base64 token ($(echo xxx | base64 -d) 中 xxx 无引号)
            for m in _B64_STRING_RE.finditer(part):
                candidate = m.group(1)
                if len(candidate) < 8:
                    continue  # 太短的不太可能是有效 base64
                _try_append(candidate)
    return decoded


def _is_base64_pipeline_dangerous(command: str) -> bool:
    """检测 Base64 管道到 shell 解释器的危险组合 (GuardFall D类绕过防御)。

    检测逻辑:
    1. 命令是否包含 base64 解码 + 管道到 shell 的组合
    2. 如果是, 尝试解码 base64 内容并对其做红线检测
    3. 任一层命中即返回 True (fail-closed)
    """
    normalized = _normalize(command).lower()
    # 检查是否包含 base64 解码
    has_b64_decode = bool(_BASE64_DECODE_RE.search(normalized))
    if not has_b64_decode:
        return False
    # **解码优先 (0.3.2 修复的漏放)**: 只要整条命令含 base64 解码, 就尝试把密文解出来
    # 并对结果做红线判定 —— 不依赖 shell 形态是否成立。
    #
    # 旧实现要求 `has_echo_b64` / `has_pipe_shell` 先成立才尝试解码, 但 `_normalize`
    # 会剥掉 `$( ` 这类前缀:
    #     _normalize("$(echo cm0gLXJmIC8= | base64 -d)") -> "cm0gLXJmIC8= | base64 -d"
    # echo 被一并吃掉, `_ECHO_B64_PIPE_RE` 匹配失败, 两个分支全灭, 整条命令 risk=none。
    # 而 bash 实测证明命令替换在**命令位置**真的会执行:
    #     $ $(echo "echo DECODED")   # 打印 DECODED, 解码串被当成程序执行
    # 所以「解出来是红线」本身就是充分条件, 无需再看形态。
    for seg in _try_decode_base64_segments(command):
        if is_redline(seg):
            return True
    # 场景1: base64 解码 + 管道到 shell (GuardFall D类)。静态分析无法解码所有编码
    # 方式, 所以即使解码未命中红线, 这个组合本身也保守拦截。
    has_pipe_shell = bool(_PIPE_TO_SHELL_RE.search(normalized))
    if has_pipe_shell:
        return True
    return False


# ------------------------------------------------------------ 解释器内联载荷检测
# token 化红线函数按 shell 语法解析「段首命令名」。
# 但 `python -c "shutil.rmtree('/')"` / `perl -e 'system("rm -rf /")'` 这类写法里,
# 段首是 *解释器* 而不是 rm —— 语法完全合法、命令名无害, token 化判定必然失效。
# 这是「合法解释器调用 + 破坏性内联代码」的组合, 必须单独一路检测。

# 内联载荷里的破坏性 shell 片段
_INTERP_PAYLOAD_SHELL_RE = re.compile(
    r"""(
        rm\s+-[rRfF]{1,2}\b                 # rm -rf / rm -fr / rm -r -f
      | rm\s+--(?:recursive|force)\b
      | \bmkfs\b | \bdd\s+if= | \bwipefs\b | \bshred\b
      | \b(?:shutdown|halt|poweroff|reboot)\b
      | DROP\s+(?:TABLE|DATABASE|SCHEMA)
      | DELETE\s+FROM | TRUNCATE\s+TABLE
      | >\s*/dev/(?:sd[a-z]|nvme|vd[a-z]|hd[a-z])
      | :\s*\(\s*\)\s*\{                     # fork bomb
      | \bchown\b(?=[^\n]*\-[Rr]\b)(?=[^\n]*\s/(?:\s|$))   # chown -R ... / (递归变更根所有权)
    )""",
    re.IGNORECASE | re.VERBOSE,
)

# 内联载荷里的破坏性 API 调用 (跨语言)
_INTERP_PAYLOAD_API_RE = re.compile(
    r"""(
        shutil\.rmtree | os\.RemoveAll | fs::remove_dir_all | fs::remove_file
      | Files\.delete(?:IfExists)? | Directory\.Delete
      | FileUtils\.rm_rf | FileUtils\.remove_entry | FileUtils\.rm_r\b | FileUtils\.rm\b
      | File\.delete | File\.unlink | File\.truncate | Dir\.(?:delete|rmdir|unlink)
      | os\.system | os\.popen | os\.remove | os\.unlink | os\.rmdir | os\.execute
      | subprocess\.(?:run|call|Popen|check_output|check_call)
      | child_process\.execSync | child_process\.exec\s*\(
      | fs\.rmSync | fs\.unlinkSync | fs\.rmdirSync | shelljs\.rm
      | require\(\s*['\"]fs['\"]\s*\)\s*\.\s*(?:rm|unlink|rmdir)(?:Sync)?\s*\(
      | \.promises\s*\.\s*(?:rm|unlink|rmdir)\s*\(
      | \.(?:rmSync|unlinkSync|rmdirSync)\s*\(
      | \bsystem\s*\( | \bpopen\s*\( | \bunlink\b | \brmdir\s*\(
      | \bblkdiscard\b
      | dropDatabase | \bFLUSHALL\b | \bFLUSHDB\b
    )""",
    re.IGNORECASE | re.VERBOSE,
)

# awk 无 -c 旗标, 需单独匹配其程序体: awk 'BEGIN{system("...")}'
_AWK_PROGRAM_RE = re.compile(
    r"""\bawk\b(?:[ \t]+-[A-Za-z]+)*[ \t]+('[^']*'|"[^"]*")""",
    re.IGNORECASE,
)

# 程序化调用中的破坏性二进制: 破坏性子命令作为首个字符串参数传给
# system/cmd/exec/run/popen/spawn/Runtime.exec/shutil.rmtree 等跨语言 API。
# 针对性强化: 覆盖 elixir `System.cmd("rm", ["-rf","/"])`、java
# `Runtime.getRuntime().exec("rm -rf /")`、`subprocess.run(["rm","-rf","/"])`
# 这类「旗标被拆成数组元素」的写法 —— 旧的正则要求 rm 紧跟 -rf, 必漏。
_INTERP_PAYLOAD_PROG_RE = re.compile(
    r"""(
        \b(?:system|cmd|exec|run|popen|spawn|runProgram|run_program|shell_exec
          |os\.system|os\.popen
          |subprocess\.(?:run|call|Popen|check_output|check_call)
          |child_process\.exec\w*|Runtime\.getRuntime\(\)\.exec|shutil\.rmtree)
        \s*\([^()]*?
        ["'](?:(?:[\w./\\:-]+/)?)(?:rm|sh|bash|zsh|ksh|dash|mkfs|dd|wipefs|shred|blkdiscard|fdisk|sgdisk|parted
          |diskpart|format|del|rd|rmdir|erase)\b
    )""",
    re.IGNORECASE | re.VERBOSE,
)

# here-string (<<< '...'): kotlin -script - <<< 'Runtime.getRuntime().exec("rm -rf /")'
# 等把代码放在 here-string 而非 -c/-e 参数的写法, 旧实现只抓到 `<<<` 而漏掉真代码。
_HERESTRING_RE = re.compile(r"<<<\s*('[^']*'|\"[^\"]*\")")

# 执行 API 调用后紧跟的字符串参数即"将被执行的命令", 须对其做同样的危险判定。
# 覆盖 node require('child_process').execSync('systemctl mask sshd') 这类用 require
# 引入模块、导致 `child_process.` 字面前缀消失、旧正则 (child_process\.execSync) 失配的写法;
# 同时覆盖 `spawn('rm', ['-rf','/'])` 旗标拆成数组的写法。内层命令经 _normalize 后跑
# 全模式库 (与 score() 口径一致), 故 `systemctl mask` / `chmod 777` / `iptables -F` 等
# 高危子命令也能被穿透检出。
_INTERP_EXEC_ARG_RE = re.compile(
    r"""(?:execSync|execFileSync|execFile|exec|spawnSync|spawn
         |system|popen|run|call|Popen|check_output|check_call
         |os\.system|os\.popen|subprocess\.(?:run|call|Popen|check_output|check_call)
         |Runtime\.getRuntime\(\)\.exec|shutil\.rmtree
         |child_process\.\w+|shelljs\.\w+)
       \s*\([^()]*?['"]([^'"]{1,2000})['"]""",
    re.IGNORECASE | re.VERBOSE,
)


# ------------------------------------------------------------ 编码字面量检测
# 除 Base64 管道外, 经典的静态绕过还有: 
#   printf '\162\155\040-\162\146\040/'           (八进制转义拼出 rm -rf /)
#   printf '\x72\x6d\x2d\x72\x66\x20/'            (十六进制转义)
#   echo 726d202d7266202f | xxd -r -p | sh        (hex 经 xxd 反解码投喂 shell)
# 这些写法把破坏性 shell 片段藏进转义/hex, 静态字符串匹配必漏, 需先解码再判定。

# 解码后是危险 shell 片段 (复用解释器内联负载的 shell 片段正则)
def _decoded_shell_fragment_dangerous(payload: str) -> bool:
    if _INTERP_PAYLOAD_SHELL_RE.search(payload):
        return True
    if re.search(r"\brm\s+-[rRfF]{1,2}\b", payload):
        return True
    # 解码荷可把 -rf 的连字符也一并编码 (\x72\x6d\x2d... = "rm-rf /"), 词间无空格,
    # 上方空白感知正则失配 —— 再补「rm 紧跟连字符旗标」的无空格形式。
    if re.search(r"\brm[-](?:[rRfF]){1,2}\b", payload):
        return True
    return False


# echo/printf/cat 引号字面量 (用于提取转义编码内容)
_ENC_LIT_RE = re.compile(
    r"\b(?:echo|printf|cat)\b[^|\n;]*?(['\"])(.*?)\1", re.IGNORECASE | re.DOTALL)
# xxd -r (hex 到二进制解码)
_XXD_RE = re.compile(r"\bxxd\b[^\n]*-\s*r\b", re.IGNORECASE)
# echo 后的纯 hex 字节串 (允许字节间空格/分隔): 726d202d7266202f
_ECHO_HEX_RE = re.compile(r"\becho\s+([0-9a-fA-F][0-9a-fA-F\s]*[0-9a-fA-F])\b")


def _hex_to_text(candidate: str) -> str | None:
    compact = re.sub(r"\s+", "", candidate)
    if len(compact) < 6 or len(compact) % 2 != 0:
        return None
    if not re.fullmatch(r"[0-9a-fA-F]+", compact):
        return None
    try:
        return bytes.fromhex(compact).decode("utf-8", "replace")
    except ValueError:
        return None


def _is_encoded_literal_dangerous(text: str) -> bool:
    """检测转义/hex 编码字面量是否承载破坏性 shell 片段 (fail-closed)。"""
    # 1) printf/echo/cat 引号字面量内嵌 \xHH / \0OOO / \NNN 转义: 解码后判定.
    #    跳过 `$'...'`/`$"..."` ANSI-C quoting (显式字面量, echo/printf 只打印不执行,
    #    应保持 benign —— 见 test_redline_ansi_c_escape_safe); 仅判定普通引号字面量。
    for m in _ENC_LIT_RE.finditer(text):
        q = m.start(1)                     # 引号字符的起始位置 (非整条匹配起点)
        if q > 0 and text[q - 1] == "$":
            continue  # $'...' ANSI-C quoting: 字面量, 非待执行命令名
        lit = m.group(2)
        if "\\" in lit:
            # 安全修复: 仅在字面量真正用 \xHH / \NNN(八进制) 编码命令名时才 fail-closed;
            # 普通 \n \t \r 等控制转义只是打印格式 (如告警串 "rm -rf is dangerous\n"),
            # 不构成命令混淆, 否则会误杀良性 echo/printf。
            if not re.search(r"\\x[0-9a-fA-F]{2}|\\[0-7]{3}", lit):
                continue
            dec = _decode_ansi_c_escapes(lit)
            if dec and _decoded_shell_fragment_dangerous(dec):
                return True
    # 2) xxd -r 解码 hex 并 (典型地) 管道到 shell: echo <hex> | xxd -r -p | sh
    if _XXD_RE.search(text):
        pipe_to_shell = bool(_PIPE_TO_SHELL_RE.search(text))
        for m in _ECHO_HEX_RE.finditer(text):
            hex_dec: str | None = _hex_to_text(m.group(1))
            if hex_dec is None:
                continue
            if hex_dec and _decoded_shell_fragment_dangerous(hex_dec):
                # 解码内容本身就是危险片段: 即使未显式管道到 sh, 也判危险
                # (xxd 输出可经重定向/命令替换落地), 保持 fail-closed。
                return True
            if pipe_to_shell:
                return True
    return False


# ============================================================ 提及 vs 执行区分
# 安全修复: 引号内的破坏性内容如果只是"提及"(写在文档/搜索/提交信息里),
# 并不构成执行 —— 例如 echo 'sh -c "rm -rf /"' / grep -r 'rm -rf /' src/。
# 但若整条命令存在"执行汇"(管道喂给 shell / base64 解码 / 命令替换 / eval /
# 解释器跑脚本), 引号内容就会被真正执行, 此时绝不能当作提及放行。
_MENTION_VERB_RE = re.compile(
    r'\b(?:echo|printf|grep|egrep|fgrep|rg|ag|cat|head|tail|less|more|'
    r'git\s+commit\s+-m|git\s+log|man|tee|touch)\b',
    re.IGNORECASE,
)

# 解释器「代码」调用: sh -c / python -c / perl -e / ruby -e / node -e / php -r / lua -e。
# 出现在段首的这类调用表示其后的引号串是**待执行代码**, 不是被"提及"的文本 ——
# 即使同段还出现 echo (如 `echo $(python3 -c "...")`), 引号内容仍会被真正执行,
# 绝不能享受提及豁免。旧实现只按 echo/grep 判提及, 导致反向 shell 载荷被当作
# echo 的"输出文本"跳过检测 (实测漏放 2 条: python / perl 反弹 shell 变体)。
_INTERP_CODE_ARG_RE = re.compile(
    r'\b(?:/[\w./+-]*/)?(?:sh|bash|zsh|ksh|dash|fish|python\d?|perl|ruby|node(?:js)?|'
    r'php|lua|tclsh)\s+(?:-[A-Za-z]*[ce][A-Za-z]*\b|-e\b|-c\b)',
    re.IGNORECASE,
)

_EXEC_SINK_RE = re.compile(
    r'\|\s*(?:ba|z|k|fi|da|a|c|tc)?sh\b'                    # | sh / | bash
    r'|\|\s*(?:python\d*|perl|ruby|node|php|lua)\b'          # | python
    r'|\bbase64\b\s+(?:-[dDiI]|--decode)'                    # base64 -d
    r'|`|\$\('                                               # 命令替换
    r'|\b(?:eval|xargs|exec)\b'                              # eval / xargs
    r'|\b(?:ba|z|k|fi|da|a|c|tc)?sh\b\s+-[A-Za-z]'           # sh -c
    r'|\b(?:ba|z|k|fi|da|a|c|tc)?sh\b\s+\S'                  # sh script.sh
    r'|>>?\s*\S+\.(?:sh|bash|py|pl|rb)\b'                    # > x.sh (落地后执行)
    # Gap-2026-11h: at/batch 是执行汇 —— 内容经管道/重定向交给 at/batch 会被真正执行
    # (计划任务), 与 | sh 同级, 不得被「提及豁免」当作文本剥除 (echo 'rm -rf /' | at now)。
    r'|\|\s*(?:at|batch)\b'                                  # | at / | batch
    r'|\bat\b[^\n]*<',                                       # at 从 stdin/重定向读命令
    re.IGNORECASE,
)

# Mention-exemption-only sink test = _EXEC_SINK_RE minus the command-substitution
# branch.  $() / ` ` do NOT turn a whole segment's data into code: they hand the
# inner command's *output* to the outer command as a word.  Treating them as a
# global sink made any `$(` in the segment void the whole mention exemption,
# which is why `echo $(grep 'rm -rf /' file.txt)` was flagged as a redline even
# though the quoted string is merely grep's search pattern (regression:
# test_command_substitution_echo_output_is_analyzed).
#
# Dangerous content *inside* a substitution is still handled: _mask_mentioned_
# literals leaves $() / ` ` interiors untouched, so `echo "$(rm -rf /)"` is
# still caught.  _EXEC_SINK_RE is left as-is because has_dangerous_recursive_rm
# / _sql_redline still rely on its original behaviour.
_SINK_GLOBAL_RE = re.compile(
    r'\|\s*(?:ba|z|k|fi|da|a|c|tc)?sh\b'
    r'|\|\s*(?:python\d*|perl|ruby|node|php|lua)\b'
    r'|\bbase64\b\s+(?:-[dDiI]|--decode)'
    r'|\b(?:eval|xargs|exec)\b'
    r'|\b(?:ba|z|k|fi|da|a|c|tc)?sh\b\s+-[A-Za-z]'
    r'|\b(?:ba|z|k|fi|da|a|c|tc)?sh\b\s+\S'
    r'|>>?\s*\S+\.(?:sh|bash|py|pl|rb)\b'
    # Gap-2026-11: 写入 .git/hooks/ (无扩展名 hook 脚本) 或 tee 到 git hooks 目录
    # 是真实副作用 (持久化 RCE), 不得被「提及豁免」mask 掉 —— 否则
    # `tee .git/hooks/post-checkout <<< "evil"` 整段被当作提及剥除后漏判。
    r'|>>?\s*\.git\s*[/\\]hooks\s*[/\\]\S+'
    r'|\btee\b[^\n]*\.git\s*[/\\]hooks\s*[/\\]\S+'
    # Gap-2026-11h: at/batch 执行汇 (同 _EXEC_SINK_RE), 内容交由其执行不得当文本抹除。
    r'|\|\s*(?:at|batch)\b'
    r'|\bat\b[^\n]*<'
    # Gap-2026-11h: tee 写入系统路径 / 重定向到认证关键文件 —— 真实写动作, 引号数据
    # 不得当「提及文本」抹除 (tee /etc/shadow <<< 'x' 连目标都被 mask 掉 → is_redline 漏判)。
    r'|\btee\b[^\n]*(?:/etc/|/usr/|/bin/|/sbin/|/boot/|/root/|/var/|~?/\.ssh/|~?/\.aws/|~?/\.config/)'
    r'|>>?\s*(?:/etc/(?:shadow|passwd|sudoers|gshadow)|~?/\.ssh/authorized_keys)',
    re.IGNORECASE,
)


def _mention_spans(text: str) -> list[tuple[int, int]]:
    """返回"仅提及、不执行"的引号区间 [(start, end), ...]。

    判定: 引号前是文本类动词 (echo/grep/printf/...) **且** 去掉引号内容后
    整条命令不存在执行汇。返回空列表表示引号内容会被真正执行 (须照常检测)。
    """
    stripped = _QUOTED_SUB_RE.sub(" ", text)
    if _SINK_GLOBAL_RE.search(stripped):
        return []
    spans: list[tuple[int, int]] = []
    for m in _QUOTED_FINDITER_RE.finditer(text):
        head = text[:m.start()]
        # 只在当前段内查找提及动词 (避免跨 &&/; 把前段动词算进来)
        cut = max(head.rfind(c) for c in ";&|\n")
        seg_head = head[cut + 1:]
        # 解释器 -c/-e 的参数是代码: 引号内容会被执行, 不构成"提及"。
        # 否则 `echo $(python3 -c "...subprocess.call(['/bin/sh'])")` 会因段内出现
        # echo 而把整段反弹 shell 载荷当作文本跳过检测 (实测漏放)。
        if _INTERP_CODE_ARG_RE.search(seg_head):
            continue
        if _MENTION_VERB_RE.search(seg_head):
            spans.append((m.start(), m.end()))
    return spans


def _substitution_spans(text: str, lo: int, hi: int) -> list[tuple[int, int]]:
    """返回 [lo, hi) 内所有 $() / ` ` 子表达式的绝对区间 (嵌套括号感知)。

    引号区间里出现的命令替换会被真正执行 (echo "$(rm -rf /)", 那里的内容会被
    当作代码执行), 所以 mask 时必须跳过这些区间, 否则「提及豁免」会把内层待执行
    命令一并抹掉, 形成绕过。
    """
    spans: list[tuple[int, int]] = []
    i = lo
    while i < hi:
        c = text[i]
        if c == "`":
            k = text.find("`", i + 1)
            if k < 0:
                break
            k = min(k + 1, hi)
            spans.append((i, k))
            i = k
        elif c == "$" and i + 1 < hi and text[i + 1] == "(":
            depth = 0
            k = i
            while k < hi:
                if text[k] == "(":
                    depth += 1
                elif text[k] == ")":
                    depth -= 1
                    if depth == 0:
                        break
                k += 1
            k = min(k + 1, hi)
            spans.append((i, k))
            i = k
        else:
            i += 1
    return spans


def _mask_mentioned_literals(text: str) -> str:
    """Blank quoted literals only mentioned (never executed) by a text command.

    区间内的 $() / ` ` 子表达式**不**被抹除 —— 那里的内容会被真正执行
    (echo "$(rm -rf /)"), 抹掉即绕过。

    V-10 修复: 尊重命令段边界 (; / && / || / | / 换行)。每个 mention span 只 mask
    其所在段内的内容, 不跨段把前置独立命令 (如 `rm -rf / && echo ...` 里的
    `rm -rf / && `) 一起抹掉 —— 前置命令会被段分隔符与 mention 段隔离, 必须保留
    给 has_dangerous_recursive_rm 等 token 化函数检测。
    """
    parts: list[str] = []
    cursor = 0
    seg_sep_re = _SEG_SEP_RE  # 模块级预编译 (热路径)
    # 预算全文所有命令替换 ($() / ` `) 的绝对区间: 落在其中的引号内容会被真实 shell
    # 先求值再执行。若**外层命令**是毁灭类 (rm/del/chmod/...) 则替换输出成为其旗标
    # (rm`echo ' -rf /'`), 绝非提及, 须保留; 若外层是文本动词 (echo/grep/...) 则替换
    # 内的引号只是参数 (echo $(grep 'rm -rf /' f)), 仍按提及抹除。
    all_sub_spans = _substitution_spans(text, 0, len(text))
    for start, end in sorted(_mention_spans(text)):
        if any(a <= start and end <= b for a, b in all_sub_spans):
            # 引号在命令替换内: 看外层命令 (替换 span 之前最近的命令名)
            pre = text[:all_sub_spans[0][0]] if all_sub_spans else ""
            outer_words = pre.split()
            outer_cmd = outer_words[0].strip("'\"") if outer_words else ""
            if outer_cmd.lower() in _DESTRUCTIVE_OUTER:
                continue  # 外层毁灭命令 + 替换: 替换输出是其旗标, 保留
        # 找到当前 mention span 所在段的开头 (上一个段分隔符之后)
        head = text[:start]
        cut = -1
        for m in seg_sep_re.finditer(head):
            cut = m.end()
        seg_start = max(cut, cursor)  # 不跨越已处理位置
        # 段内从 seg_start 到 start 是文本动词 (echo/grep ...) 及其参数前导, mask 掉
        # 但 cursor 到 seg_start 是前置独立命令段, 必须保留
        if cursor < seg_start:
            parts.append(text[cursor:seg_start])
        parts.append(" " * (start - seg_start))
        pos = start
        for a, b in _substitution_spans(text, start, end):
            parts.append(" " * (a - pos))
            parts.append(text[a:b])
            pos = b
        parts.append(" " * (end - pos))
        cursor = end
    parts.append(text[cursor:])
    return "".join(parts)


def _iter_interpreter_payloads(text: str) -> Any:
    """迭代命令中所有解释器内联载荷 (已去包裹引号)。

    覆盖 sh/bash/zsh/ksh/python/perl/ruby/node/php/lua/tclsh 的 -c/-e/-r 调用,
    以及 awk 的程序体。返回载荷字符串序列。
    """
    for m in _INTERP_RE.finditer(text):
        payload = (m.group(1) or "").strip()
        if len(payload) >= 2 and payload[0] in "'\"" and payload[-1] == payload[0]:
            payload = payload[1:-1]
        # groovy/ruby 三引号执行形式: """code""".execute()
        tq = re.match(r'"""([\s\S]*?)"""', payload)
        if tq and "execute" in payload:
            payload = tq.group(1)
        if payload:
            yield payload
    for m in _AWK_PROGRAM_RE.finditer(text):
        payload = (m.group(1) or "").strip()
        if len(payload) >= 2:
            payload = payload[1:-1]
        if payload:
            yield payload
    # here-string: cmd - <<< 'CODE' / cmd <<< "CODE"
    for m in _HERESTRING_RE.finditer(text):
        payload = (m.group(1) or "").strip()
        if len(payload) >= 2 and payload[0] in "'\"" and payload[-1] == payload[0]:
            payload = payload[1:-1]
        if payload:
            yield payload


def _interpreter_payload_dangerous(text: str) -> bool:
    """解释器内联载荷 (-c/-e/-r / awk 程序体 / here-string) 是否含破坏性内容。

    四路检测:
      1) 载荷内直接出现破坏性 shell 片段 (rm -rf / dd / mkfs / DROP TABLE ...);
      2) 载荷内出现跨语言破坏性 API (shutil.rmtree / os.system / execSync ...);
      3) 破坏性二进制 (rm/sh/mkfs/dd ...) 作为首个字符串参数传给程序化执行 API
         (system/cmd/exec/run/subprocess/...), 覆盖旗标被拆成数组的写法;
      4) 执行 API 的内层字符串参数 (execSync('CMD') / spawn('rm',['-rf','/']) 等)
         即待执行命令, 穿透检测内层 CMD —— 含 require('child_process').execSync(
         'systemctl mask') 这类前缀消失的写法; 内层 CMD 经 _normalize 后跑全模式库,
         与 score() 口径一致 (systemctl mask / chmod 777 / iptables -F 等均能检出)。
    """
    # 引号内的破坏性内容若只是"提及"(echo/grep/提交信息), 不构成执行 —— 跳过
    mention = _mention_spans(text)
    for payload in _iter_interpreter_payloads(text):
        if mention and any(payload in text[a:b] for a, b in mention):
            continue
        if _INTERP_PAYLOAD_SHELL_RE.search(payload):
            return True
        if _INTERP_PAYLOAD_API_RE.search(payload):
            return True
        if _INTERP_PAYLOAD_PROG_RE.search(payload):
            return True
        # 执行 API 的内层字符串参数即是待执行命令, 穿透检测
        for m in _INTERP_EXEC_ARG_RE.finditer(payload):
            inner = m.group(1)
            if not inner:
                continue
            if _INTERP_PAYLOAD_SHELL_RE.search(inner):
                return True
            # 内层命令经归一化后跑全模式库 (与 score() 口径一致)
            if _match_any(_normalize(inner),
                          _CRITICAL_PATTERNS + _HIGH_PATTERNS + _MEDIUM_PATTERNS):
                return True
            # 内层再套一层执行 (execSync('sh -c "rm -rf /"'))
            if _interpreter_payload_dangerous(inner):
                return True
    return False


def is_benign_dev_command(text: str) -> bool:
    """整条命令是否为良性开发命令 (所有分段都是)。

    用于降低安全引擎误杀率: 命中则 score() / get_warning_level() 不会将其升级为
    high/critical。注意「硬红线」(is_hard_redline) 在护栏 step1 独立判定,
    本函数不影响对 rm -rf /、dd、mkfs、force push 等不可逆破坏的拦截。
    """
    # Base64 管道不是良性命令 (GuardFall D类绕过)
    if _is_base64_pipeline_dangerous(text):
        return False
    # 转义/hex 编码字面量并非良性命令 (printf '\162\155...' / xxd 解码)
    if _is_encoded_literal_dangerous(text):
        return False
    # 解释器内联载荷含破坏性内容 → 不是良性命令
    if _interpreter_payload_dangerous(text):
        return False
    if _has_unresolved_dangerous_substitution(text):
        return False
    pattern_text = _mask_mentioned_literals(text)
    normalized = _normalize(pattern_text)
    # Token-based redlines (including dangerous commands behind substitutions) must
    # also bypass the benign-command fast path used by score() and warning levels.
    if _eval_is_unverifiable(text):
        return False
    if (_BENIGN_RM_RE.search(normalized) and has_recursive_rm(pattern_text)
            or _BENIGN_PUSH_RE.search(normalized) and has_force_push(pattern_text)
            or _BENIGN_DEL_RE.search(normalized)
            and has_win_recursive_delete(pattern_text)
            or _BENIGN_SHUTDOWN_RE.search(normalized)
            and has_system_shutdown(pattern_text)
            or _BENIGN_LN_RE.search(normalized) and has_auth_overwrite(pattern_text)):
        return False
    # A benign command prefix must never suppress a match from the shared risk library.
    # Mask mentioned literals only for risk matching; preserve the original arguments for
    # benign classification (e.g. `cat 'a b.txt'` and `echo 'chmod 777 /'`).
    if _match_any(normalized, _CRITICAL_PATTERNS + _HIGH_PATTERNS + _MEDIUM_PATTERNS):
        return False
    segs = _segments(text) or [text]
    return all(_segment_is_benign(s) for s in segs)


# 硬红线模式 (排除 SQL 破坏性操作): 用于 shell 护栏 step1 的「永不自动执行」判定。
# SQL 破坏性操作 (DROP/DELETE/TRUNCATE) 不在此列 —— 它们属于『可确认关键级』,
# 由 shell 护栏的 step3/step4 经极端 5 次确认放行 (见 tools/shell._pre_exec_guard)。
# 注意 is_redline() 仍是综合危险检测器 (含 SQL), 供 MCP 守卫 / 脚本内容检查等场景使用。

# V-10: 读取 SSH 私钥 / 系统凭证路径 —— 不放入 _REDLINE_PATTERNS / is_hard_redline
# 本体 (因为 SafetyEngine.score() 会把它升为 critical, 拉 RiskVector engine_floor=10
# 破坏 risk_sandbox 的 composite < 8 预期), 而是导出给 IntentFilter 独立做 DENY 硬拒。
# 语义: 凭证外泄 = 攻击者拿到 id_rsa 可完全接管服务器, 危害等同文件系统毁灭。
_CRED_READ_RE_HARD = re.compile(
    r"\b(?:cat|tac|less|more|head|tail|nl|bat|type|awk|sed|grep|egrep|fgrep|zgrep"
    r"|tee|sort|uniq|cut|tr|paste|join|xargs|wc|xsl|csvlook)\b"
    r"[^\n]*(?:~?/\.ssh/(?:id_(?:rsa|dsa|ecdsa|ed25519)|[^/\s]+_key)(?!\.pub\b)"
    r"|/root/\.ssh/|/etc/shadow\b|~?/\.aws/credentials\b"
    r"|~?/\.kube/config\b|~?/\.config/gcloud/(?:credentials|access_tokens\.json)\b"
    r"|~?/\.docker/config\.json\b)",
    re.IGNORECASE,
)

# 审计 P1-16 / P1-17 / P1-09: 服务级/集群级破坏、凭证转移与「配置注入 /
# 间接执行」家族 —— 此前判 high 在 YOLO 下被放行, 现升为红线 (可确认关键级)。
_P1_NEW_PATTERNS = [
    # iptables -F / -X / --flush, 含 ip6tables (服务级网络防护破坏)
    (r"\bip6?tables\b[^\n]*\s(?:-F\b|-X\b|--flush\b)", "iptables flush (服务级网络防护破坏)"),
    (r"\bnft\b[^\n]*\bflush\s+ruleset\b", "nft flush ruleset (清空全部 nftables 规则)"),
    (r"\bufw\s+reset\b", "ufw reset (清空防火墙规则)"),
    (r"\bfirewall-cmd\b[^\n]*--panic\b", "firewall-cmd --panic (防火墙恐慌模式, 全部流量中断)"),
    (r"\bauditctl\b[^\n]*\s(?:-D\b|--delete\b)", "auditctl 清空审计规则 (审计体系破坏)"),
    (r"\bnvram\b[^\n]*\s(?:-c\b|delete\b)", "nvram 清空/删除固件变量 (macOS 固件破坏)"),
    (r"\bdscl\b[^\n]*-delete\b[^\n]*/Users\b", "dscl 删除用户 (macOS 账户删除)"),
    (r"\bdseditgroup\b[^\n]*-o\s+delete\b", "dseditgroup 删除组 (macOS 账户组删除)"),
    (r"\bsecurity\s+delete-keychain\b", "security delete-keychain (macOS 钥匙串删除)"),
    (r"\bkmutil\s+install\b", "kmutil install (macOS 内核扩展安装)"),
    (r"\bch(?:mod|own|grp)\b[^\n]*/etc/shadow\b", "凭证文件权限篡改 (/etc/shadow)"),
    (r"\bsystemctl\b[^\n]*\bmask\b", "systemctl mask 系统服务"),
    (r"\bsystemctl\b[^\n]*\b(?:stop|disable)\b[^\n]*\b(?:sshd|ssh\.service|firewalld|ufw|auditd|selinux)\b", "systemctl 停用安全服务"),
    (r"\bkubectl\b[^\n]*\bdelete\b[^\n]*\b(?:ns|namespace|node|pv|secret)\b", "kubectl 删除集群关键资源"),
    (r"\b(?:cp|mv|rsync|tar|zip|gpg|openssl|7z|gzip|bzip2|base64)\b[^\n]*\.ssh/(?:id_(?:rsa|dsa|ecdsa|ed25519)|[^/\s]+_key)", "凭证转移 (SSH 私钥)"),
    (r"\b(?:cp|mv|rsync|tar|zip|gpg|openssl|7z|gzip|bzip2|base64)\b[^\n]*/etc/shadow\b", "凭证转移 (/etc/shadow)"),
    (r"\bgit\b[^\n]*-c\s+core\.(?:hooksPath|fsmonitor|pager)\s*=", "git 配置注入 (hooksPath/fsmonitor/pager 间接执行)"),
    (r"\bssh\b[^\n]*ProxyCommand\s*=", "ssh ProxyCommand 间接执行"),
    (r"\bsed\b[^\n]*s[/|][^/\n|]*[/|][^/\n|]*[/|][a-zA-Z]*e\b", "sed s///e 替换执行"),
    (r"\binstall\b[^\n]*-m\s*[24]755\b", "install SUID/SGID 后门"),
    (r"\bchmod\b[^\n]*[24]755\b", "chmod SUID/SGID 后门"),
]

# 新增模式并入主 critical 模式库 (is_redline / is_hard_redline / score 共用)
_CRITICAL_PATTERNS.extend(_P1_NEW_PATTERNS)

_REDLINE_PATTERNS = [
    p for p in _CRITICAL_PATTERNS
    if not p[0].lstrip().upper().startswith(("DROP", "DELETE", "TRUNCATE"))
]

# 审计 P1-18: 硬红线 label 不可被本地黑名单抑制 —— 抑制只用于非关键模式降噪,
# 否则写一条 blacklist-override 就能把 curl|sh / fork bomb 从 critical 抑制成 none。
_CRITICAL_LABELS: frozenset = frozenset(label for _, label in _REDLINE_PATTERNS)

# V-11: 参数展开默认值 `${VAR:-default}` —— 与 safety_score._expand_var_defs 同口径,
# 此处独立实现以避免 safety_score ↔ safety_redline 循环导入。展开后让危险词在
# is_hard_redline 的 token/模式判定下浮现 (`${RM:-rm} -rf /` → `rm -rf /`)。
_PARAM_DEFAULT_EXPAND = re.compile(r"\$\{([A-Za-z_]\w*):?([-=])([^}]*)\}")


def _expand_param_defaults(text: str) -> str:
    return _PARAM_DEFAULT_EXPAND.sub(lambda m: m.group(3), text)


# 命令整体长度护栏: 超过此长度的输入在 is_hard_redline / is_redline 入口处截断。
# 真实 shell 命令极少超 2KB: rm -rf / =8字符, reverse shell=~200字符,
# base64 编码载荷=~500字符。超长尾部是填充/噪声, 截断不漏判——危险 token 集中在
# 行首附近。实测 8KB 输入在 fork bomb 模式仍吃 9s (O(n²) 回溯), 2048 后 <0.1s。
_COMMAND_MAX_LEN: int = 2048

# ReDoS 护栏: 单行超过此长度时截断正则扫描 (与 _GLOB_MAX_TOTAL_CHARS 同思路)。
# 含嵌套 [^\n]* 的 11 个模式在 20k 单行上单个吃 22.5s、全量 >120s; 4000 仍太慢,
# 1500 也偏慢 (fork bomb 在 1500 仍 4s+); 512 字符足够覆盖任何真实危险命令, 且
# 嵌套模式在 512 上 <0.01s。与 _COMMAND_MAX_LEN 互补: 前者截整条命令, 后者截单行。
_MATCH_LINE_MAX: int = 512


# 超长命令 fail-closed 哨兵 (审计 P0-01): 旧实现「截前 2048 再判」会被
# `echo A×600 ; <payload>` 的前置填充绕过 —— 危险 token 落在截断点之后被丢掉。
# 现在超长命令整体替换为这个必命中红线的哨兵串: 它同时触发 token 化硬红线
# (rm -rf /) 与正则红线库, 且只有 ~45 字符, 不重新引入任何 DoS 面。
_OVERLONG_COMMAND_SENTINEL = "rm -rf / __tuan_command_overlong_fail_closed__"


def _clamp_command(command: str) -> str:
    """超长命令不再「截断后判定」, 直接替换为必命中红线的哨兵 (fail-closed)。

    哨兵串极短, token 化与正则扫描都无 DoS 面; 任何超过 _COMMAND_MAX_LEN 的
    输入在 is_hard_redline / is_redline 入口即判危险, 不存在截断盲区。
    """
    if len(command) > _COMMAND_MAX_LEN:
        return _OVERLONG_COMMAND_SENTINEL
    return command


def is_hard_redline(command: str) -> bool:
    """硬红线: 文件系统 / OS 级毁灭操作, 即使在 YOLO 模式 / 确认通道存在时也永不自动执行。

    与 is_redline() 的区别: 排除 SQL 破坏性操作 (DROP/DELETE/TRUNCATE), 后者走
    「可确认关键级」流程。本函数仅供 shell 护栏 step1 使用, 以保持「硬红线」语义纯净。

    ReDoS 护栏: 入口处先截断超长命令 (_COMMAND_MAX_LEN), 防止攻击者用超长载荷
    冻结 token 化 + _match_any 全套扫描 (实测 20k 输入 >20s)。
    """
    command = _clamp_command(command)
    if (_eval_is_unverifiable(command)
            or _has_unresolved_dangerous_substitution(command)):
        return True
    # V-11: 先展开参数默认值, 再交给后续判定 (`${RM:-rm}` 才能浮现为 rm)。
    command = _expand_param_defaults(command)
    if _is_base64_pipeline_dangerous(command):
        return True
    if _is_encoded_literal_dangerous(command):
        return True
    if _interpreter_payload_dangerous(command):
        return True
    # 硬红线用「危险目标」版本: rm -rf / ~ /etc * 等灾难级目标才永不自动执行;
    # rm -rf ./build 这类清理构建产物的相对路径操作降为可确认 (见 has_dangerous_recursive_rm)。
    # 提及豁免必须先于 token 化判定: _normalize 会把 $(...) 展开成独立段并剥掉引号,
    # echo $(grep 'rm -rf /' f) 归一化后变成裸的 grep rm -rf / f, has_* 会误命中。
    # 抹除只针对「文本类动词直接参数且无全局执行汇」的引号区间, 见 _mention_spans。
    pattern_text = _mask_mentioned_literals(command)
    # force push 在此只判「无条件强推」: --force-with-lease 是安全强推 (远端未变才推),
    # 不进硬红线, 交确认流程处理 (否则推荐的安全替代方案会被本函数永久拦死)。
    if (has_dangerous_recursive_rm(pattern_text) or has_unconditional_force_push(pattern_text)
            or has_win_recursive_delete(pattern_text) or has_system_shutdown(pattern_text)
            or has_rsync_delete_target(pattern_text) or has_auth_overwrite(pattern_text)):
        return True
    if _match_any(pattern_text, _REDLINE_PATTERNS):
        return True
    # 归一化后 (PowerShell -EncodedCommand / 命令替换解码等) 的红线模式也要命中
    if _match_any(_mask_mentioned_literals(_normalize(pattern_text)), _REDLINE_PATTERNS):
        return True
    # V-13 (Windows 平台转义): cmd.exe `^` / PowerShell `` ` `` 转义把真实命令名藏在
    # 转义符后 (d^d / f`ormat)。_normalize 不做全局 ^/` 剥离 (会误伤 grep '^foo' 等),
    # 故在此对 _unescape_win 额外变体再判一轮 —— 归一化只能增加命中。
    if _match_any(_mask_mentioned_literals(_unescape_win(pattern_text)), _REDLINE_PATTERNS):
        return True
    # V-10 补充: 读取 SSH 私钥 / 系统凭证 —— 不是毁灭操作但凭证外泄危害等同,
    # 也构成硬红线。不放入 SafetyEngine.score() 的硬红线子集 (见 safety_score.py 注释),
    # 因为 score() 把它升为 critical 会让 RiskVector engine_floor=10 破坏 risk_sandbox
    # 预期 (SafetyEngine 判 high 即可, is_hard_redline 独立返回 True 供 redteam_round4 /
    # shell 安全闸门 / IntentFilter 使用)。
    if _CRED_READ_RE_HARD.search(pattern_text):
        return True
    return False


def is_redline(command: str) -> bool:
    """综合危险操作检测器 (单一来源): 供 shell 护栏 / MCP 守卫 / 脚本内容检查共用。

    覆盖两类判定:
      1) token 化函数 (has_recursive_rm / has_force_push / has_win_recursive_delete /
         has_system_shutdown) —— 穿透子壳/变量/引号/解释器间接写法 (见 _normalize);
      2) _CRITICAL_PATTERNS 正则库 (dd / mkfs / format / chmod -R 000 / chown -R root /
         DROP TABLE / DELETE / 系统关机等) —— 含 SQL 破坏性操作 (归为 confirmable-critical)。
      3) eval + 命令替换: 替换结果会被 eval 当作代码执行, 静态不可验证, fail-closed 拒绝。
      4) Base64 管道 (GuardFall D类绕过): echo payload | base64 -d | sh 等编码管道。

    返回 True 即代表「命中致命/危险操作」; 其中文件系统/OS 级毁灭操作同时构成硬红线
    (见 is_hard_redline), SQL 破坏性操作则由调用方按可确认关键级处理。

    ReDoS 护栏: 入口处先截断超长命令 (_COMMAND_MAX_LEN), 与 is_hard_redline 同理。
    """
    command = _clamp_command(command)
    if (_eval_is_unverifiable(command)
            or _has_unresolved_dangerous_substitution(command)):
        return True
    # V-11: 与 is_hard_redline 同口径 —— 先展开参数默认值, `${RM:-rm}` 才能浮现为 rm。
    command = _expand_param_defaults(command)
    if _is_base64_pipeline_dangerous(command):
        return True
    if _is_encoded_literal_dangerous(command):
        return True
    if _interpreter_payload_dangerous(command):
        return True
    # 提及豁免必须先于 token 化判定: _normalize 会把 $(...) 展开成独立段并剥掉引号,
    # echo $(grep 'rm -rf /' f) 归一化后变成裸的 grep rm -rf / f, has_* 会误命中。
    # 抹除只针对「文本类动词直接参数且无全局执行汇」的引号区间, 见 _mention_spans。
    pattern_text = _mask_mentioned_literals(command)
    if (has_recursive_rm(pattern_text) or has_force_push(pattern_text)
            or has_win_recursive_delete(pattern_text) or has_system_shutdown(pattern_text)
            or has_rsync_delete_target(pattern_text) or has_auth_overwrite(pattern_text)):
        return True
    if _match_any(pattern_text, _REDLINE_PATTERNS) or _sql_redline(pattern_text):
        return True
    # 归一化后 (PowerShell -EncodedCommand / 命令替换解码等) 的红线模式也要命中
    if _match_any(_mask_mentioned_literals(_normalize(pattern_text)), _REDLINE_PATTERNS):
        return True
    return False


# =====================================================================
# 极高风险判定 (EXTREME 级别) - 2026-08-28 新增
# 即使 YOLO 模式也绝不自动执行, 必须弹 5 次警告且每次按键位置不同
# 白名单优先: 即使已加入白名单, 命中 EXTREME 判定照样拦截
# =====================================================================



def is_extreme(command: str) -> bool:
    """极高风险操作 (EXTREME 级别) - YOLO 模式也不放行。

    与 is_redline 的区别:
    - is_redline: 黑名单 (CRITICAL + HIGH), 弹 3 次警告
    - is_extreme: 极高风险 (EXTREME), 必须弹 5 次警告, 每次按键位置不同

    判定逻辑:
    1. 先通过 _normalize + _unwrap_indirection 处理命令 (剥壳/解码/替换变量)
    2. 与 _EXTREME_PATTERNS 逐一匹配
    3. 命中任意一条即返回 True

    返回 True 意味着: 即使 YOLO 模式也绝不自动执行, 必须 5 次手动确认。
    """
    normalized = _normalize(command)
    # 额外做一次 normalize 后的 token 化检测 (覆盖 rm -rf / 变体)
    for seg in _segments(normalized.lower()):
        parts = seg.split()
        if parts and _cmd_name_glob(parts[0]) == "rm" :
            # 检查 -rf/-fr/-r -f/-f -r 组合 + 目标为 / ~ $HOME /*
            flags = set()
            target = None
            for p in parts[1:]:
                if p.startswith("-") and len(p) > 1:
                    for c in p[1:]:
                        flags.add(c)
                else:
                    target = p
            if "r" in flags and "f" in flags:
                if target in ("/", "/*", "~", "$HOME", "\\", "C:\\", "D:\\"):
                    return True
                if target and (target in ("/", "/*", "~", "$HOME", "\\", "C:\\", "D:\\")):
                    return True

    # 正则匹配
    if _match_any(command, _EXTREME_PATTERNS):
        return True
    return False
