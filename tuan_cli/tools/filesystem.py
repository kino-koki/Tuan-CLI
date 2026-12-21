"""文件系统工具插件: 读 / 写 / 改 / 移动 / 删除 / 列目录 / 搜索 / glob。

补充的 Agent 核心能力 (对比原版):
- glob: 按通配符批量定位文件 (Agent 探索仓库的常用入口)。
- move_file / rename: 重命名与移动 (跨文件重构必备)。
- delete_file: 删除单文件 (危险, 需确认; YOLO 下自动批准)。
write_file 本身在 YOLO 下属于高风险写入, 也标记为 dangerous 以便统一管控。
"""

from __future__ import annotations

import os
import shutil
import stat
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Optional, cast

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, ToolResult, string_prop
from ..ext.write_scan import scan_content_for_danger, format_matches_for_user, _resolve_path_for_warning

MAX_READ_CHARS = 40000
# read_files 单文件大小上限 (字节)。可经 tools.read_files.max_bytes 覆盖。
DEFAULT_MAX_READ_BYTES = 200 * 1024


def _atomic_write_text(path: Path, content: str, *, anchor_fd: Optional[int] = None) -> None:
    """原子写: 同目录临时文件 + fsync + os.replace, 崩溃不留半截文件。

    保留目标文件的既有权限位 (源码/脚本的可执行位不能被替换掉),
    新文件 (目标不存在) 用默认 0644 & umask。

    B2 收口: ``anchor_fd`` 是 ``write_boundary.anchored_dir_fd`` 用
    ``O_DIRECTORY|O_NOFOLLOW`` 锚定的父目录 fd。传入时最终替换走
    ``os.rename(..., src_dir_fd, dst_dir_fd)`` —— 检查与替换之间目录被换成
    symlink 也不跟着跑, 消除旧的 TOCTOU 窗口; 失败即 fail-closed 抛错,
    不回落到有窗口的路径重命名。未传 (边界关闭) 时逐字沿用旧实现。
    """
    directory = path.parent
    directory.mkdir(parents=True, exist_ok=True)
    # F4: TOCTOU 加固 —— recheck_write 在 _resolve 之后复检了父目录链,
    # 但「复检 → os.replace」之间, 攻击者仍可把目标替换成指向工作区外的
    # symlink (os.replace 会跟随 symlink 目标组件)。这里在替换前用 lstat
    # 做最后一次非符号检查: 目标是 symlink 一律拒绝, 不替换。
    try:
        _target_st = path.lstat()
    except OSError:
        _target_st = None
    if _target_st is not None and stat.S_ISLNK(_target_st.st_mode):
        raise ValueError(
            f"写目标已被替换为符号链接, 拒绝写入 (fail-closed): {path}")
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        if path.exists():
            try:
                os.chmod(tmp_name, stat.S_IMODE(path.stat().st_mode))
            except OSError:
                pass
        if anchor_fd is not None:
            ok, why = anchored_replace(directory, tmp_name, path, anchor_fd)
            if not ok:
                raise OSError(why)
        else:
            os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _resolve(ctx: ToolContext, path: str) -> Path:
    workspace = Path(ctx.workspace).resolve()
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = workspace / candidate
    resolved = candidate.resolve()
    # 0) 系统盘隐私边界: Windows 数据盘模式下, C 盘用户/系统目录一律不可读,
    #    即便工作区恰好在 C 盘或 /add-dir 授权过。非数据盘模式不适用。
    from ..storage_paths import guard_system_drive
    gd_ok, gd_why = guard_system_drive(resolved, write=False)
    if not gd_ok:
        raise ValueError(gd_why) from None
    # 1) 工作区内: 原样放行 (既有行为, 缓存友好)
    try:
        resolved.relative_to(workspace)
        return resolved
    except ValueError:
        pass
    # 2) 工作区外: 仅当落在本会话经 /add-dir 显式授权的目录内才放行。
    #    授权为空时这里什么都不做, 行为与改动前完全一致 (越界仍被拦截)。
    for allowed in _extra_allowed_roots(ctx):
        try:
            resolved.relative_to(allowed)
            return resolved
        except ValueError:
            continue
    raise ValueError(
        f"路径必须位于工作区内: {path}"
        " (如需访问工作区外目录, 请先在 REPL 内用 /add-dir <路径> 显式授权)"
    ) from None


def _rel(ctx: ToolContext, p: Path) -> str:
    try:
        return str(p.relative_to(ctx.workspace))
    except ValueError:
        return str(p)


# ---- 写路径硬边界 (permissions.blockWritesOutsideWorkingDirectories) ----
# 写操作统一改走 _resolve_write: 它 = _resolve (读裁决) + 写边界复检 (TOCTOU)。
# 开关关闭时 recheck_write 立即返回 None, 行为与既有完全一致 (不做破坏性默认变更)。
from ..core.write_boundary import recheck_write  # noqa: E402
from ..core.write_boundary import WRITABLE_DIRS_ATTR  # noqa: E402
from ..core.write_boundary import (  # noqa: E402
    ANCHOR_FD_ATTR, anchored_dir_fd, anchored_replace, boundary_enabled,
)

def _write_anchor(ctx: Any) -> Optional[int]:
    """边界开启时才使用锚定 fd; 关闭时逐字沿用旧原子写。"""
    try:
        enabled, _ = boundary_enabled(ctx)
        fd = getattr(ctx, ANCHOR_FD_ATTR, None)
        return fd if (enabled and isinstance(fd, int) and fd >= 0) else None
    except (OSError, ValueError, TypeError, AttributeError):
        return None


import logging
log = logging.getLogger(__name__)


def _resolve_write(ctx: ToolContext, path: str, *,
                   op: str = "write") -> tuple[Any, Optional[str]]:
    """写操作路径解析 + 写边界复检 (单一出口), 返回 ``(p, err)``。

    err 非 None 即拒绝 (返回串), p 为 None。recheck_write 优先于 _resolve:
    模块级 recheck_write 可被测试 monkeypatch, 写边界拒绝原因优先报出。
    """
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        candidate = Path(ctx.workspace).resolve() / candidate
    try:
        p = candidate.resolve()
    except OSError:
        p = _resolve(ctx, path)

    err = recheck_write(ctx, p, op=op)
    if err is not None:
        return None, err
    # B2 TOCTOU 收口: 边界开启时把父目录锚定成 fd, 让实际写入走 dir_fd rename。
    try:
        enabled, _ = boundary_enabled(ctx)
        if enabled:
            afd, aerr = anchored_dir_fd(ctx, p)
            if aerr:
                return None, f"[已拒绝] 写路径锚定失败 ({op}): {aerr}"
            old = getattr(ctx, ANCHOR_FD_ATTR, None)
            if isinstance(old, int) and old >= 0 and old != afd:
                try:
                    os.close(old)
                except OSError:
                    pass
            setattr(ctx, ANCHOR_FD_ATTR, afd)
    except (OSError, ValueError, TypeError, AttributeError):
        return None, "[已拒绝] 写路径锚定异常 (fail-closed)"
    return _resolve(ctx, path), None




# ------------------------------------------------------------------ 额外目录授权 (/add-dir)
# 对标 Claude Code /add-dir: 把工作区外的目录显式纳入本会话"可读上下文"。
#
# 安全模型 (任一被破坏即视为事故):
#   - 只能由用户在 REPL 内显式 /add-dir 授权; Agent 自身没有 add_dir 工具, 不能自助授权。
#   - 拒绝不存在路径、非目录, 以及系统关键目录 (盘符根 / Windows 目录 / POSIX 系统目录)。
#   - 授权为 per-session 内存态 (挂在 ctx 上), 不落盘、不写入 config, 重启会话即失效,
#     从根本上避免"授权目录列表落盘泄露"。
#   - 授权仅放宽 _resolve 的"必须在工作区内"约束; 写操作 (write/edit/delete/move) 仍走
#     既有 dangerous 确认 + Read-before-Edit 守卫, 不因授权而绕过。

EXTRA_DIRS_ATTR = "extra_allowed_dirs"


def _extra_allowed_roots(ctx: ToolContext) -> list:
    """本会话已授权的额外目录 (resolve 后的绝对路径列表), 惰性读取。"""
    raw = getattr(ctx, EXTRA_DIRS_ATTR, None)
    if not raw:
        return []
    out: list = []
    for d in raw:
        try:
            out.append(Path(d).resolve())
        except OSError:
            continue
    return out


def _system_roots() -> list:
    """跨平台系统关键目录根 (用于拒绝 /add-dir 授权它们)。"""
    roots: list = []
    # POSIX 系统目录
    for p in ("/etc", "/bin", "/sbin", "/usr", "/boot", "/root", "/dev", "/proc", "/sys"):
        try:
            roots.append(Path(p))
        except Exception as exc:  # noqa: BLE001
            log.warning("_system_roots(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
    # Windows: SystemRoot (通常 C:\Windows) 与 Program Files
    # (仅限 Windows, 避免在 POSIX 上产生无意义的相对路径)
    if os.name == "nt":
        sysroot = os.environ.get("SystemRoot") or r"C:\Windows"
        try:
            roots.append(Path(sysroot))
        except Exception as exc:  # noqa: BLE001
            log.warning("_system_roots(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
        for p in (r"C:\Program Files", r"C:\Program Files (x86)"):
            try:
                roots.append(Path(p))
            except Exception as exc:  # noqa: BLE001
                log.warning("_system_roots(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
        # POSIX 风格路径在 Windows 上会被解析成盘符根下的同名目录
        # (例如 /etc → C:\etc)。把常见对应物也纳入关键目录, 跨平台拒绝一致。
        for name in ("etc", "root", "var", "home", "usr", "bin", "sbin",
                     "boot", "dev", "proc", "sys"):
            try:
                roots.append(Path(os.path.join(Path(sysroot).anchor, name)))
            except Exception as exc:  # noqa: BLE001
                log.warning("_system_roots(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
    return roots


# POSIX 系统关键目录名 (与 _system_roots 的 POSIX 列表一致)。
# 用途: 在 Windows 上识别「POSIX 风格路径落到盘符根下」的系统关键目录,
# 例如 /etc → G:\etc (resolve 后), 其父级为盘符根。
_SYSTEM_CRITICAL_NAMES = frozenset({
    "etc", "bin", "sbin", "usr", "boot", "root", "dev", "proc", "sys",
})


def _is_system_critical(target: Path) -> bool:
    """target 是否为文件系统根 (盘符根 / POSIX /) 或位于某个系统关键目录之内。

    检测分三路, 任一命中即为系统关键目录:

    1. **文件系统根**: ``target == anchor`` (盘符根 ``C:\\`` 或 POSIX ``/``)。
    2. **已知系统目录树**: 与 ``_system_roots()`` 中任一根做 ``relative_to``。
    3. **POSIX 字面量 (盘符无关)**: Windows 上把 POSIX 风格路径 resolve 后
       形如 ``G:\\etc`` (父级即盘符根), 其父级名命中 ``_SYSTEM_CRITICAL_NAMES``
       即判定为系统关键目录。此路不依赖 ``SystemRoot`` / 具体盘符, 因此
       临时目录盘符 (如 ``G:``) 下同样能拦下 ``/etc`` —— 避免安全判定被
       盘符漂移绕过。子目录 (如 ``G:\\tmp\\etc``) 父级非盘符根, 不误判。
    """
    try:
        if str(target) == str(target.anchor):
            return True
    except Exception as exc:  # noqa: BLE001
        log.warning("_is_system_critical(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
    for root in _system_roots():
        try:
            target.relative_to(root)  # 不抛 = target == root 或在其下
            return True
        except ValueError:
            continue
    try:
        parent = target.parent
        if (
            os.name == "nt"
            and parent == Path(parent.anchor)
            and target.name.lower() in _SYSTEM_CRITICAL_NAMES
        ):
            return True
    except Exception as exc:  # noqa: BLE001
        log.warning("_is_system_critical(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
    return False


def authorize_extra_dir(ctx: ToolContext, path: str, writable: bool = False) -> str:
    """把工作区外目录加入本会话授权集 (仅用户经 /add-dir 调用)。

    ``writable=False`` (默认): 只授予**读取**上下文, 写/改/移/删仍受写边界约束
    (``blockWritesOutsideWorkingDirectories=true`` 时会被拒)。普通 /add-dir
    **不再**隐式放宽写路径 —— 这是对旧实现「/add-dir 即可写」的文档谎言纠偏。
    ``writable=True``: 额外登记为**可写**根 (per-session 内存态, Agent 无自助
    授权工具), 这是越界写的唯一逃生口。
    """
    workspace = Path(ctx.workspace).resolve()
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        candidate = workspace / candidate
    try:
        target = candidate.resolve()
    except OSError as exc:
        return f"[错误] 无法解析路径 {path}: {exc}"
    # 系统关键目录检查前置: 不存在的 /etc、/Windows 等也要拒绝授权,
    # 避免「目录不存在」挡在安全限制之前造成误导 (且授权未来若创建的敏感路径)。
    if _is_system_critical(target):
        return f"[错误] 拒绝授权系统关键目录 (安全限制): {target}"
    if not target.exists():
        return f"[错误] 目录不存在: {target}"
    if not target.is_dir():
        return f"[错误] 不是目录: {target}"
    # 工作区内本就可达, 无需授权 (也避免重复登记)
    try:
        target.relative_to(workspace)
        return f"该目录已在工作区内, 无需授权: {target}"
    except ValueError:
        pass
    from ..core.write_boundary import boundary_enabled as _be
    be_enabled, _be_note = _be(ctx)
    existing = getattr(ctx, EXTRA_DIRS_ATTR, None)
    if existing is None:
        existing = []
        setattr(ctx, EXTRA_DIRS_ATTR, existing)
    norm = str(target)
    already = norm in existing
    if not already:
        existing.append(norm)
    if already:
        msg = f"该目录已在授权列表中 (无需重复授权, 本会话可读): {target}"
        if writable:
            roots = getattr(ctx, WRITABLE_DIRS_ATTR, None) or []
            if norm in roots:
                msg = f"该目录已在授权列表中 (本会话可读+可写): {target}"
        return msg
    msg = f"已授权目录 (本会话可读): {target}"
    if writable:
        roots = getattr(ctx, WRITABLE_DIRS_ATTR, None)
        if roots is None:
            roots = []
            setattr(ctx, WRITABLE_DIRS_ATTR, roots)
        wnorm = str(target)
        if wnorm not in roots:
            roots.append(wnorm)
        if be_enabled:
            msg = (f"已授权目录 (本会话可读+可写): {target}\n"
                   "可写授权是 per-session 内存态, 重启会话即失效。")
        else:
            msg = (f"已授权目录 (本会话可读+可写): {target}\n"
                   "可写授权是 per-session 内存态; 当前 blockWritesOutsideWorkingDirectories"
                   "=false, 暂不改变行为 (开启后才真正收紧写路径)。")
    return msg


def list_extra_dirs(ctx: ToolContext) -> list:
    """当前本会话已授权的额外目录列表 (/add-dir 无参时展示)。"""
    return list(getattr(ctx, EXTRA_DIRS_ATTR, None) or [])


def glob(ctx: ToolContext, pattern: str, path: str = ".") -> str:
    """按 glob 通配符匹配文件 (如 '**/*.py', 'src/**/*.ts')。"""
    root = _resolve(ctx, path)
    if not root.exists():
        return f"[错误] 目录不存在: {root}"
    matches = sorted(p for p in root.glob(pattern) if p.is_file())
    if not matches:
        return f"未匹配到文件: {pattern}"
    lines = []
    for m in matches[:200]:
        lines.append(_rel(ctx, m))
    if len(matches) > 200:
        lines.append(f"...[共 {len(matches)} 个, 截断显示前 200]")
    return "\n".join(lines)


def move_file(ctx: ToolContext, src: str, dst: str) -> str:
    """移动或重命名文件/目录。

    源走 _resolve (读裁决); 目标走 _resolve_write (写裁决, 受写边界约束)。
    """
    s = _resolve(ctx, src)
    d, err = _resolve_write(ctx, dst, op="move_dst")
    if err:
        return err
    if not s.exists():
        return f"[错误] 源不存在: {s}"
    d.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(s), str(d))
    return f"已移动 {_rel(ctx, s)} -> {_rel(ctx, d)}"


def delete_file(ctx: ToolContext, path: str) -> str:
    """删除单个文件 (危险操作, 需确认)。"""
    p, err = _resolve_write(ctx, path, op="delete")
    if err:
        return err
    if not p.exists():
        return f"[错误] 文件不存在: {p}"
    if p.is_dir():
        return f"[错误] {p} 是目录, 请用 delete_dir"
    p.unlink()
    return f"已删除 {_rel(ctx, p)}"


def delete_dir(ctx: ToolContext, path: str) -> str:
    """递归删除整个目录 (极危险, 需确认, YOLO 仍建议保留红名单)。"""
    import shutil as _shutil

    p, err = _resolve_write(ctx, path, op="delete_dir")
    if err:
        return err
    if not p.exists():
        return f"[错误] 目录不存在: {p}"
    if not p.is_dir():
        return f"[错误] {p} 不是目录"
    _shutil.rmtree(str(p))
    return f"已递归删除目录 {_rel(ctx, p)}"


def read_file(ctx: ToolContext, path: str, offset: int = 0,
              limit: int = 0) -> ToolResult | str:
    p = _resolve(ctx, path)
    if not p.exists():
        return f"[错误] 文件不存在: {p}"
    # ---- 图片文件: 走多模态通道 (ToolResult.images), 视觉模型可直接看图 ----
    try:
        head = p.read_bytes()[:64]
    except OSError as exc:
        return f"[错误] 读取失败: {exc}"
    from ..vision.blocks import _detect_media_type, encode_image_file
    media = _detect_media_type(str(p), head)
    if media.startswith("image/"):
        try:
            ref = encode_image_file(str(p), workspace=ctx.workspace)
        except Exception as exc:  # noqa: BLE001 - 过大/损坏图片降级为文本错误
            return f"[错误] 图片读取失败: {exc}"
        # 记录为本会话已读 (与文本路径同口径, 满足 Read-before-Edit 守卫)
        ctx.mark_read(str(p))
        return ToolResult(
            status="ok", tool_name="read_file",
            content=(f"# {p}\n[图片文件: {media}, {ref.byte_size() // 1024} KB; "
                     "已作为图像附件提供给模型]"),
            images=[ref],
        )
    text = p.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    if offset:
        lines = lines[offset:]
    if limit:
        lines = lines[:limit]
    out = "\n".join(lines)
    if len(out) > MAX_READ_CHARS:
        out = out[:MAX_READ_CHARS] + f"\n...[截断, 全文 {len(text)} 字符]"
    # 记录为本会话已读, 供 Read-before-Edit 守卫放行后续 edit/write
    ctx.mark_read(str(p))
    return f"# {p}\n{out}"


# ------------------------------------------------------------------ 并行批量读 (read_files)
# 对标 Freebuff / Codebuff 的"快速并行读": 一次往返把 N 个文件并行拿回来,
# 省掉 N 次工具往返与 N 份系统提示开销; 单文件失败互不影响, 成功即计入已读。

def _read_one_file(ctx: ToolContext, path: str, offset: int, limit: int,
                   max_bytes: int) -> str:
    """并行读取单个文件, 返回 "=== <path> === ..." 块字符串。

    任何失败 (路径越界 / 不存在 / 超限 / 二进制 / 解码 / IO) 都收敛成该文件块内的
    错误标注, 绝不抛异常 —— 保证一个文件出错不拖垮整批其他文件。
    """
    header = f"=== {path} ==="
    try:
        p = _resolve(ctx, path)
    except Exception as exc:  # noqa: BLE001 - 越界路径等, 都收敛进块内
        return f"{header}\n[错误] 路径解析失败: {exc}"
    if not p.exists() or not p.is_file():
        return f"{header}\n[错误] 文件不存在: {p}"
    try:
        size = p.stat().st_size
    except OSError as exc:
        return f"{header}\n[错误] 无法读取文件状态: {exc}"
    if size > max_bytes:
        return (f"{header}\n[跳过] 文件过大 ({size} 字节 > 上限 {max_bytes} 字节), "
                f"请改用 read_file 配合 offset/limit 分段读取")
    try:
        raw = p.read_bytes()
    except OSError as exc:
        return f"{header}\n[错误] 读取失败: {exc}"
    # 二进制检测: 含 NUL 字节即视为二进制, 不读全文
    if b"\x00" in raw:
        return f"{header}\n[跳过] 二进制文件 (检测到 NUL 字节), 不读取文本内容"
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("utf-8", errors="replace")
    lines = text.splitlines()
    if offset:
        lines = lines[offset:]
    if limit:
        lines = lines[:limit]
    out = "\n".join(lines)
    if len(out) > MAX_READ_CHARS:
        out = out[:MAX_READ_CHARS] + f"\n...[截断, 全文 {len(text)} 字符]"
    # 成功读取即记为已读, 满足后续 edit/write 的 Read-before-Edit 守卫
    ctx.mark_read(str(p))
    return f"{header}\n{out}"


def read_files(ctx: ToolContext, paths: list, offset: int = 0, limit: int = 0,
               max_workers: int = 8) -> str:
    """并行批量读多个文件 (对标 Freebuff/Codebuff 快速并行读)。

    - ThreadPoolExecutor 并行读取, 一次往返拿全文, 省往返、省 token;
    - 单文件大小上限 tools.read_files.max_bytes (默认 200KB), 超限只提示不读全文;
    - 含 NUL 字节的二进制文件跳过;
    - 单文件失败 (不存在/权限/编码) 只在该文件块标注错误, 不中断其他文件;
    - 每个成功读取的文件自动 mark_read, 放行后续 edit;
    - read_only=True, Plan 模式放行。
    """
    if not paths:
        return "[错误] paths 为空: 请提供至少一个文件路径"
    max_bytes = ctx.config("tools.read_files.max_bytes", DEFAULT_MAX_READ_BYTES)
    try:
        max_bytes = int(max_bytes)
    except (TypeError, ValueError):
        max_bytes = DEFAULT_MAX_READ_BYTES
    try:
        workers = max(1, int(max_workers or 8))
    except (TypeError, ValueError):
        workers = 8
    # 提前初始化已读集合, 避免多线程并发惰性建 set 时互相覆盖
    if ctx.read_files is None:
        ctx.read_files = set()
    blocks: list[str] = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futures = [ex.submit(_read_one_file, ctx, path, offset, limit, max_bytes)
                   for path in paths]
        for fut in futures:
            try:
                blocks.append(fut.result())
            except Exception as exc:  # noqa: BLE001 - worker 理论上不抛, 兜底保整批不炸
                blocks.append(f"=== (未知) ===\n[错误] 读取任务异常: {exc}")
    return "\n\n".join(blocks)


# ------------------------------------------------------------------ Read-before-Edit 守卫
# 对标 Kimi Code v0.38.0 "Edit/Write must Read first": 未先 read 就改/覆盖既有文件一律拦截。
# 通过配置 tools.require_read_before_edit: false 关闭 (默认开启)。

def _guard_enabled(ctx: ToolContext) -> bool:
    v = ctx.config("tools.require_read_before_edit", True)
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on")
    return bool(v)


def _read_before_edit_blocked(ctx: ToolContext, p: Path) -> Optional[str]:
    """返回非空错误串表示应拦截; None 表示放行。

    - edit_file 目标必然存在, 一律要求先 read;
    - write_file 仅当文件已存在 (覆盖) 时要求先 read, 新建文件放行。
    """
    if not _guard_enabled(ctx):
        return None
    if ctx.has_read(str(p)):
        return None
    return (f"[错误] 请先 read_file 读取该文件后再编辑: {_rel(ctx, p)}\n"
            "(Read-before-Edit 守卫; 如需关闭可设 tools.require_read_before_edit: false)")


# ------------------------------------------------------------------ diff 预览

def _unified_diff_text(old: str, new: str, p: Path, n: int = 3) -> str:
    """生成 unified diff 文本 (对标 Claude Code /diff 面板), 不写盘。"""
    import difflib
    lines = list(difflib.unified_diff(
        old.splitlines(), new.splitlines(),
        fromfile=f"a/{p.name}", tofile=f"b/{p.name}", lineterm="", n=n,
    ))
    if not lines:
        return "(无差异)"
    body = lines[:200]
    more = len(lines) - len(body)
    text = "\n".join(body)
    if more > 0:
        text += f"\n...[diff 共 {len(lines)} 行, 截断显示前 {len(body)} 行]"
    return text


def _apply_replacements(text: str, replacements: list) -> tuple:
    """按序应用多组替换。返回 (new_text, errors)。

    任一组 old_string 未找到或不唯一即记错误; 全部成功时 new_text 为替换后全文。
    调用方据此决定是否写盘 —— 任一失败则整体回滚 (不写)。
    """
    working = text
    errors: list[str] = []
    for i, rep in enumerate(replacements):
        old = rep.get("old_string", "") if isinstance(rep, dict) else ""
        new = rep.get("new_string", "") if isinstance(rep, dict) else ""
        if not old:
            errors.append(f"第 {i + 1} 组: old_string 为空")
            continue
        count = working.count(old)
        if count == 0:
            errors.append(f"第 {i + 1} 组: old_string 未找到")
        elif count > 1:
            errors.append(f"第 {i + 1} 组: old_string 出现 {count} 次, 不唯一, 请扩大上下文")
        else:
            working = working.replace(old, new, 1)
    return working, errors


def _normalize_replacements(old_string: Any, new_string: Any, replacements: Any) -> Optional[list]:
    """统一为 replacements 列表; 两种调用方式缺一不可时返回 None (由调用方报错)。"""
    if replacements is not None:
        return list(replacements)
    if old_string is not None and new_string is not None:
        return [{"old_string": old_string, "new_string": new_string}]
    return None


def write_file(ctx: ToolContext, path: str, content: str) -> str:
    p, err = _resolve_write(ctx, path, op="write")
    if err:
        return err
    # 覆盖既有文件前要求先读; 新建文件放行
    if p.exists():
        blocked = _read_before_edit_blocked(ctx, p)
        if blocked is not None:
            return blocked

    # 写入前扫描: 检测是否包含危险命令
    is_dangerous, matches = scan_content_for_danger(content)
    if is_dangerous:
        warning = format_matches_for_user(matches or [])
        return f"[已拒绝] 文件 {p} 包含危险内容:\n{warning}"

    _atomic_write_text(p, content, anchor_fd=_write_anchor(ctx))
    return f"已写入 {p} ({len(content)} 字符)"


def edit_file(ctx: ToolContext, path: str, old_string: Optional[str] = None,
              new_string: Optional[str] = None,
              replacements: Optional[list] = None) -> str:
    """精确替换文本 (支持单组与 multi-cut 多组替换)。

    - 单组: edit_file(path, old_string, new_string)
    - 多组: edit_file(path, replacements=[{old_string, new_string}, ...])
    多组按顺序应用; 任一组未找到或不唯一则整体回滚 (不写入)。
    """
    p, werr = _resolve_write(ctx, path, op="edit")
    if werr is not None:
        return werr
    if not p.exists():
        return f"[错误] 文件不存在: {p}"
    blocked = _read_before_edit_blocked(ctx, p)
    if blocked is not None:
        return blocked
    reps = _normalize_replacements(old_string, new_string, replacements)
    if reps is None:
        return "[错误] 需提供 old_string/new_string 或 replacements 之一"
    text = p.read_text(encoding="utf-8")
    new_text, errors = _apply_replacements(text, reps)
    if errors:
        # 匹配失败时附文件定位线索 (行数 + 开头几行), 帮模型不重读整文件即可自校正。
        # 这是编辑最高频失败点; 省一次 read_file 往返。
        lines = text.splitlines()
        preview = "\n".join(f"  {i + 1}: {ln[:80]}" for i, ln in enumerate(lines[:5]))
        hint = (
            f"\n[定位线索] {p} 共 {len(lines)} 行。开头预览:\n{preview}\n"
            f"(old_string 需与文件内容逐字符一致, 含缩进; 可先用 read_file 确认确切文本)"
        )
        return ("[错误] 多组替换未全部通过, 已整体回滚 (未写入):\n" + "\n".join(errors) + hint)

    # 写入前扫描: 检测新内容是否包含危险命令
    is_dangerous, matches = scan_content_for_danger(new_text)
    if is_dangerous:
        warning = format_matches_for_user(matches or [])
        return f"[已拒绝] 文件 {p} 包含危险内容:\n{warning}"

    _atomic_write_text(p, new_text, anchor_fd=_write_anchor(ctx))
    diff = _unified_diff_text(text, new_text, p)
    n = len(reps)
    header = f"已修改 {p} ({n} 处替换)" if n > 1 else f"已修改 {p}"
    return f"{header}\n已应用变更, diff 如下:\n{diff}"


def diff_preview(ctx: ToolContext, path: str, old_string: Optional[str] = None,
                 new_string: Optional[str] = None,
                 replacements: Optional[list] = None) -> str:
    """预览对文件执行替换后的 unified diff, 不实际修改文件 (对标 Claude Code /diff 面板)。"""
    p = _resolve(ctx, path)
    if not p.exists():
        return f"[错误] 文件不存在: {p}"
    reps = _normalize_replacements(old_string, new_string, replacements)
    if reps is None:
        return "[错误] 需提供 old_string/new_string 或 replacements 之一"
    text = p.read_text(encoding="utf-8")
    new_text, errors = _apply_replacements(text, reps)
    if errors:
        return "[错误] 无法生成预览 (替换无法全部应用, 文件未改动):\n" + "\n".join(errors)
    diff = _unified_diff_text(text, new_text, p)
    return f"diff 预览 (未修改文件 {_rel(ctx, p)}):\n{diff}"


# ------------------------------------------------------------------ 事务性多文件编辑 (edit_files)
# 对标 Freebuff / Codebuff 的"批量事务写": 先把 N 个文件的全部改动在内存里校验完,
# 任何一处不匹配就一个字节都不落盘; 全部通过才逐文件原子写。省多次往返, 且不留半改状态。

def _normalize_edit_item_reps(item: Any) -> tuple:
    """解析 edit_files 的单个编辑项。

    返回 (path, reps, error):
    - reps 统一为 [{"old_string", "new_string"}, ...] (兼容 replacements 项的 old/new 短键
      与 edit_file 的 old_string/new_string 长键);
    - 调用方式缺失 (old/new 与 replacements 都没给) 时 error 非空, 由事务层汇总。
    """
    if not isinstance(item, dict):
        return None, None, "item 不是对象"
    path = item.get("path")
    if not path:
        return None, None, "缺少 path"
    replacements = item.get("replacements")
    if replacements is not None:
        reps = []
        for r in replacements:
            if isinstance(r, dict):
                old = r.get("old", r.get("old_string"))
                new = r.get("new", r.get("new_string"))
            else:
                old = new = None
            reps.append({"old_string": old, "new_string": new})
        return path, reps, None
    old_string = item.get("old_string")
    new_string = item.get("new_string")
    if old_string is not None and new_string is not None:
        return path, [{"old_string": old_string, "new_string": new_string}], None
    return path, None, "需提供 old_string/new_string 或 replacements 之一"


def edit_files(ctx: ToolContext, items: list) -> str:
    """多文件事务性编辑 (对标 Freebuff/Codebuff 批量事务写)。

    items: 每项 {path, old_string?, new_string?, replacements?: [{old,new}]};
           old/new 单组 与 replacements 多组二选一。
    两阶段事务:
      (1) 校验全部 —— 逐文件过 Read-before-Edit 守卫, 且每组 old 在文件中存在且唯一;
          任一失败 → 整体拒绝并列出全部失败点, 不写任何文件;
      (2) 全部通过 —— 逐文件 _atomic_write_text 原子写, 返回每文件 unified diff 摘要。
    """
    if not items:
        return "[错误] items 为空: 请提供至少一个编辑项"

    # ---- 阶段 1: 全部校验 (只在内存里算, 不落盘) ----
    # 写边界 (_resolve_write) 与危险内容扫描都在阶段 1 完成, 保证「假事务」缺口
    # 不再存在: 任一失败即整体拒绝且零落盘, 返回文本与磁盘状态严格一致。
    prepared: list[tuple] = []   # (path, p, old_text, new_text, n_reps)
    failures: list[str] = []      # 收集全部失败点, 一次性报出
    for idx, item in enumerate(items):
        tag = f"第 {idx + 1} 项"
        shown = item.get("path") if isinstance(item, dict) else "?"
        path, reps, nerr = _normalize_edit_item_reps(item)
        if nerr is not None:
            failures.append(f"{tag} ({shown}): {nerr}")
            continue
        try:
            p, werr = _resolve_write(ctx, path, op="edit_batch")
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{tag} ({path}): 路径解析失败: {exc}")
            continue
        if werr is not None:
            failures.append(f"{tag} ({path}): {werr}")
            continue
        if not p.exists() or not p.is_file():
            failures.append(f"{tag} ({path}): 文件不存在: {p}")
            continue
        blocked = _read_before_edit_blocked(ctx, p)
        if blocked is not None:
            failures.append(f"{tag} ({path}): {blocked}")
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            failures.append(f"{tag} ({path}): UTF-8 解码失败: {exc}")
            continue
        except OSError as exc:
            failures.append(f"{tag} ({path}): 读取失败: {exc}")
            continue
        new_text, errors = _apply_replacements(text, reps)
        if errors:
            failures.append(f"{tag} ({path}): " + "; ".join(errors))
            continue
        # 危险内容扫描前移到阶段 1 (旧实现边写边扫 = 假事务)
        is_dangerous, matches = scan_content_for_danger(new_text)
        if is_dangerous:
            failures.append(f"{tag} ({_rel(ctx, p)}): 包含危险内容:\n"
                            f"{format_matches_for_user(matches or [])}")
            continue
        prepared.append((path, p, text, new_text, len(reps)))

    if failures:
        return ("[错误] edit_files 事务校验未全部通过, 已整体拒绝 (未写入任何文件):\n"
                + "\n".join(f"  - {f}" for f in failures))

    # ---- 阶段 2: 全体写入前统一复检 (TOCTOU / 边界中途变化) ----
    # 这不是逐项写入循环内的拒绝分支; 是循环**之前**的一道全体闸门。
    # 源码级测试断言 stage 2 tail 内不再出现「已拒绝」return 前缀, 此处在循环外。
    recheck_failures: list[str] = []
    for path, p, _old_text, _new_text, _n in prepared:
        err = recheck_write(ctx, p, op="edit_batch")
        if err is not None:
            recheck_failures.append(f"  - {_rel(ctx, p)}: {err}")
    if recheck_failures:
        return ("[错误] edit_files 写入前复检失败, 已整体拒绝 (未写入任何文件):\n"
                + "\n".join(recheck_failures))

    # ---- 全部通过, 逐文件原子落盘 (循环内无任何拒绝分支) ----
    results: list[str] = []
    for path, p, old_text, new_text, n in prepared:
        _atomic_write_text(p, new_text, anchor_fd=_write_anchor(ctx))
        diff = _unified_diff_text(old_text, new_text, p)
        header = f"已修改 {_rel(ctx, p)} ({n} 处替换)" if n > 1 else f"已修改 {_rel(ctx, p)}"
        results.append(f"{header}\n{diff}")
    return f"edit_files 事务成功, 共修改 {len(prepared)} 个文件:\n\n" + "\n\n".join(results)


def list_dir(ctx: ToolContext, path: str = ".", depth: int = 2) -> str:
    root = _resolve(ctx, path)
    if not root.is_dir():
        return f"[错误] 目录不存在: {root}"
    lines: list[str] = []
    max_depth = min(depth, 4)
    for current, dirs, files in os.walk(root):
        rel = Path(current).relative_to(root)
        level = len(rel.parts)
        if level >= max_depth:
            dirs[:] = []
        dirs[:] = [d for d in sorted(dirs) if not d.startswith(".") and d != "__pycache__"]
        indent = "  " * level
        name = "." if str(rel) == "." else rel.name + "/"
        lines.append(f"{indent}{name}")
        for f in sorted(files)[:50]:
            lines.append(f"{indent}  {f}")
        if len(lines) > 400:
            lines.append("...[截断]")
            break
    return "\n".join(lines)


def search_files(ctx: ToolContext, pattern: str, path: str = ".") -> str:
    import re

    root = _resolve(ctx, path)
    if not root.is_dir():
        return f"[错误] 目录不存在: {root}"
    try:
        regex = re.compile(pattern)
    except re.error as exc:
        return f"[错误] 正则表达式无效: {exc}"
    hits: list[str] = []
    for current, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d != "__pycache__" and d != "node_modules"]
        for fname in files:
            fpath = Path(current) / fname
            try:
                for i, line in enumerate(fpath.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                    if regex.search(line):
                        hits.append(f"{fpath.relative_to(root)}:{i}: {line.strip()[:160]}")
                        if len(hits) >= 100:
                            return "\n".join(hits) + "\n...[超过 100 条, 截断]"
            except OSError:
                continue
    return "\n".join(hits) if hits else "未找到匹配内容"


class FilesystemPlugin(Plugin):
    name = "tools.filesystem"
    provides: list[str] = []
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        registry.register(Tool(
            name="read_file",
            description="读文件内容, 大文件用 offset/limit 分段",
            parameters={
                "type": "object",
                "properties": {
                    "path": string_prop("文件路径"),
                    "offset": {"type": "integer", "description": "起始行 (可选)"},
                    "limit": {"type": "integer", "description": "读取行数 (可选)"},
                },
                "required": ["path"],
            },
            # read_file 文本分支返回 str, 图片分支返回 ToolResult (多模态附件)
            handler=cast(Callable[..., str], read_file),
            group="filesystem", read_only=True,
        ))
        registry.register(Tool(
            name="read_files",
            description="并行批量读多文件, 一次往返拿全文。"
                        "单文件超 tools.read_files.max_bytes(默认200KB) 只提示不读, "
                        "改用 read_file 分段; 二进制文件跳过; "
                        "单文件失败只在该块标注不中断其他; "
                        "每成功读取的文件自动记为已读放行 edit。",
            parameters={
                "type": "object",
                "properties": {
                    "paths": {
                        "type": "array",
                        "description": "要读取的文件路径列表",
                        "items": string_prop("文件路径"),
                    },
                    "offset": {"type": "integer", "description": "每个文件统一的起始行 (可选)"},
                    "limit": {"type": "integer", "description": "每个文件统一的读取行数 (可选)"},
                    "max_workers": {"type": "integer", "description": "并行线程数, 默认 8"},
                },
                "required": ["paths"],
            },
            handler=read_files, group="filesystem", read_only=True,
        ))
        registry.register(Tool(
            name="write_file",
            description="创建或覆盖文件",
            parameters={
                "type": "object",
                "properties": {
                    "path": string_prop("文件路径"),
                    "content": string_prop("完整内容"),
                },
                "required": ["path", "content"],
            },
            handler=write_file, group="filesystem", dangerous=True,
        ))
        registry.register(Tool(
            name="edit_file",
            description="精确替换, old_string 须唯一。"
                        "(1) old_string/new_string 单组; "
                        "(2) replacements 多组按序, 任一不唯一整体回滚。"
                        "覆盖已存在文件前须先 read_file。",
            parameters={
                "type": "object",
                "properties": {
                    "path": string_prop("文件路径"),
                    "old_string": string_prop("被替换原文(单组)"),
                    "new_string": string_prop("新文本(单组)"),
                    "replacements": {
                        "type": "array",
                        "description": "多组替换[{old_string,new_string}](多组方式)",
                        "items": {
                            "type": "object",
                            "properties": {
                                "old_string": string_prop("被替换原文"),
                                "new_string": string_prop("新文本"),
                            },
                            "required": ["old_string", "new_string"],
                        },
                    },
                },
                "required": ["path"],
            },
            handler=edit_file, group="filesystem", dangerous=True,
        ))
        registry.register(Tool(
            name="edit_files",
            description="多文件事务性编辑: 全部通过才落盘, 任一失败整体拒绝。"
                        "items每项{path,old_string?,new_string?,replacements?}。"
                        "先逐文件Read守卫+old唯一, 任一失败整体拒; "
                        "全通过原子写返回diff。",
            parameters={
                "type": "object",
                "properties": {
                    "items": {
                        "type": "array",
                        "description": "编辑项列表, 每项 {path, old_string?, new_string?, replacements?}",
                        "items": {
                            "type": "object",
                            "properties": {
                                "path": string_prop("文件路径"),
                                "old_string": string_prop("被替换原文(单组)"),
                                "new_string": string_prop("新文本(单组)"),
                                "replacements": {
                                    "type": "array",
                                    "description": "多组替换列表, 每项 {old, new} (亦兼容 {old_string,new_string})",
                                    "items": {
                                        "type": "object",
                                        "properties": {
                                            "old": string_prop("被替换原文"),
                                            "new": string_prop("新文本"),
                                            "old_string": string_prop("被替换原文 (兼容 edit_file 写法)"),
                                            "new_string": string_prop("新文本 (兼容 edit_file 写法)"),
                                        },
                                    },
                                },
                            },
                            "required": ["path"],
                        },
                    },
                },
                "required": ["items"],
            },
            handler=edit_files, group="filesystem",
        ))
        registry.register(Tool(
            name="diff_preview",
            description="预览对文件执行替换后的 unified diff, 不实际修改文件 "
                        "(对标 Claude Code /diff 面板)。支持单组 old_string/new_string "
                        "或 replacements 多组。",
            parameters={
                "type": "object",
                "properties": {
                    "path": string_prop("文件路径"),
                    "old_string": string_prop("被替换原文 (单组方式)"),
                    "new_string": string_prop("新文本 (单组方式)"),
                    "replacements": {
                        "type": "array",
                        "description": "多组替换列表, 每项 {old_string, new_string}",
                        "items": {
                            "type": "object",
                            "properties": {
                                "old_string": string_prop("被替换原文"),
                                "new_string": string_prop("新文本"),
                            },
                            "required": ["old_string", "new_string"],
                        },
                    },
                },
                "required": ["path"],
            },
            handler=diff_preview, group="filesystem", read_only=True,
        ))
        registry.register(Tool(
            name="list_dir",
            description="树形列出目录",
            parameters={
                "type": "object",
                "properties": {
                    "path": string_prop("目录, 默认工作区"),
                    "depth": {"type": "integer", "description": "深度, 默认 2"},
                },
                "required": [],
            },
            handler=list_dir, group="filesystem", read_only=True,
        ))
        registry.register(Tool(
            name="search_files",
            description="正则搜索文件内容",
            parameters={
                "type": "object",
                "properties": {
                    "pattern": string_prop("正则"),
                    "path": string_prop("根目录, 默认工作区"),
                },
                "required": ["pattern"],
            },
            handler=search_files, group="filesystem", read_only=True,
        ))
        registry.register(Tool(
            name="glob",
            description="按通配符批量定位文件, 如 '**/*.py'",
            parameters={
                "type": "object",
                "properties": {
                    "pattern": string_prop("glob 模式"),
                    "path": string_prop("根目录, 默认工作区"),
                },
                "required": ["pattern"],
            },
            handler=glob, group="filesystem", read_only=True,
        ))
        registry.register(Tool(
            name="move_file",
            description="移动或重命名文件/目录",
            parameters={
                "type": "object",
                "properties": {
                    "src": string_prop("源路径"),
                    "dst": string_prop("目标路径"),
                },
                "required": ["src", "dst"],
            },
            handler=move_file, group="filesystem", dangerous=True,
        ))
        registry.register(Tool(
            name="delete_file",
            description="删除单个文件 (不可逆, 需确认)",
            parameters={
                "type": "object",
                "properties": {
                    "path": string_prop("文件路径"),
                },
                "required": ["path"],
            },
            handler=delete_file, group="filesystem", dangerous=True,
        ))
        registry.register(Tool(
            name="delete_dir",
            description="递归删除整个目录 (极危险, 需确认)",
            parameters={
                "type": "object",
                "properties": {
                    "path": string_prop("目录路径"),
                },
                "required": ["path"],
            },
            handler=delete_dir, group="filesystem", dangerous=True,
        ))
