"""本地审批代理: 一个地址 + 一张令牌, 所有子 agent 共用同一套裁决。

为什么是 TCP 127.0.0.1 而不是 unix socket: bash 内建的 ``/dev/tcp`` 只能连
TCP, 而 shell 钩子必须零依赖 (目标机器上不保证有 curl/socat)。监听地址绑定
在回环, 并对每个请求做令牌校验, 令牌文件 0600、目录 0700。

失败语义: 连不上/令牌错/请求超长/读不到文件 —— 子进程侧一律按"拒绝"处理;
代理自身出问题时 ``decide`` 也会抛成 deny (见 policy.py)。不存在"因为网络
不通所以放行"。
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import socket
import socketserver
import threading
import time
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

_MAX_REQUEST = 4096
_MAX_COMMAND_FILE = 1 << 20
_CONN_TIMEOUT = 3.0


def _home() -> Path:
    from ..config.loader import home_dir

    return Path(home_dir())


def runtime_dir() -> Path:
    d = _home() / "guard"
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    return d


def runtime_path() -> Path:
    return runtime_dir() / "runtime.json"


def read_runtime() -> dict[str, Any] | None:
    """读运行时信息; 文件权限不对或内容不合法就当不存在 (fail-closed)。"""
    p = runtime_path()
    try:
        st = p.stat()
    except OSError:
        return None
    try:
        # POSIX 权限位检查只用于类 Unix: Windows 的 st_mode 权限位无 POSIX 语义
        # (NTFS ACL 不映射到 0o077, 普通文件就会命中), 照搬会让 guard 在 Windows
        # 上永远「权限过宽、不可用」—— 误报。跨平台正确性优先: Windows 跳过。
        if os.name != "nt" and st.st_mode & 0o077:
            log.warning("guard runtime.json 权限过宽 (%o), 按不可用处理", st.st_mode & 0o777)
            return None
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not data.get("token") or not data.get("port"):
        return None
    return data


def _uid() -> str:
    """跨平台用户标识: POSIX 用 uid, Windows 用用户名 (无 os.getuid)。"""
    if os.name == "nt":
        return os.environ.get("USERNAME", "default")
    return str(os.getuid())


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # 进程存在但不是我的 (比如 root): 视为活着
    except OSError:
        # Windows: 不存在的 PID 抛 WinError 87 (ERROR_INVALID_PARAMETER),
        # 不是 ProcessLookupError。旧实现让异常逃逸 → ensure_broker 整条失败
        # → guard_env 退化成「不注入任何 guard 环境」(静默失去保护)。
        return False
    return True


def _audit(record: dict[str, Any]) -> None:
    """落一条审计。审计写不进去不能影响裁决本身, 但必须留下痕迹。"""
    try:
        from ..core.security_utils import ensure_private_dir

        d = _home() / "audit"
        ensure_private_dir(d, 0o700)
        fp = d / "guard.jsonl"
        line = json.dumps(record, ensure_ascii=False)[:2000]
        with open(fp, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        try:
            os.chmod(fp, 0o600)
        except OSError:
            pass
    except Exception as exc:  # noqa: BLE001
        log.warning("guard 审计写入失败 (裁决不受影响): %s", exc)


_MAX_INFLIGHT = 32   # 同时处理的请求上限: 子 agent 再多也不至于把代理拖垮


class _Handler(socketserver.StreamRequestHandler):
    """一行请求, 一行响应。刻意不实现任何"富协议": 少一层就是少一个面。"""

    def handle(self) -> None:
        srv = self.server
        if not srv.slot_acquire():  # type: ignore[attr-defined]
            # 排队满了: 与其无限堆积线程, 不如让这一条按"拒绝"处理 (fail-closed)
            try:
                self.wfile.write(b"DENY G-BUSY \xe5\xae\xa1\xe6\x89\xb9\xe4\xbb\xa3\xe7\x90\x86\xe6\x8b\xa5\xe6\x8b\x9c\n")
            except OSError:
                pass
            return
        try:
            self._handle_inner()
        finally:
            srv.slot_release()  # type: ignore[attr-defined]

    def _handle_inner(self) -> None:
        try:
            self.connection.settimeout(_CONN_TIMEOUT)
            raw = self.rfile.readline(_MAX_REQUEST)
            if not raw:
                return
            parts = raw.decode("utf-8", "replace").strip().split(" ", 3)
            if len(parts) < 2:
                self._reply("DENY G-BAD-REQUEST 请求格式非法")
                return
            verb, token = parts[0].upper(), parts[1]
            broker: GuardBroker = self.server.broker  # type: ignore[attr-defined]
            if not secrets.compare_digest(token, broker.token):
                # 令牌错就是"不是我们家的子进程": 拒绝, 并留痕
                _audit({"ts": time.time(), "event": "bad_token", "peer": self.client_address[0]})
                self._reply("DENY G-BAD-TOKEN 令牌无效: 该进程不是本会话批准的")
                return
            if verb == "PING":
                self._reply("PONG")
                return
            if verb == "CHECK":
                self._handle_check(parts, broker)
                return
            self._reply("DENY G-UNKNOWN-VERB 未知请求")
        except socket.timeout:
            log.warning("guard 请求超时 (客户端未按时发完)")
        except Exception as exc:  # noqa: BLE001
            log.warning("guard 处理请求异常: %s", exc)
            try:
                self._reply(f"DENY G-BROKER-ERROR 代理异常: {type(exc).__name__}")
            except OSError:
                pass

    def _handle_check(self, parts: list[str], broker: "GuardBroker") -> None:
        if len(parts) < 3:
            self._reply("DENY G-BAD-REQUEST 缺少命令文件")
            return
        path = parts[2].strip()
        cwd = parts[3].strip() if len(parts) > 3 else ""
        if not broker.allow_path(path):
            self._reply("DENY G-BAD-PATH 命令文件不在允许目录")
            return
        try:
            st = os.stat(path)
            if st.st_size > _MAX_COMMAND_FILE:
                self._reply("DENY G-TOO-LONG 命令文件过大")
                return
            cmd = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            self._reply(f"DENY G-UNREADABLE 读不到命令: {type(exc).__name__}")
            return
        verdict = broker.judge(cmd, cwd)
        _audit({
            "ts": time.time(), "event": "check", "cmd": cmd[:1000],
            "cwd": cwd, "decision": verdict.decision.value,
            "rule": verdict.rule, "severity": verdict.severity,
            "source": verdict.source, "pid": self.client_address[1],
        })
        self._reply(verdict.line())

    def _reply(self, text: str) -> None:
        self.wfile.write((text.replace("\n", " ") + "\n").encode("utf-8"))
        self.wfile.flush()


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr: tuple[str, int], broker: "GuardBroker") -> None:
        self.broker = broker
        self._slots = threading.BoundedSemaphore(_MAX_INFLIGHT)
        super().__init__(addr, _Handler)

    def slot_acquire(self) -> bool:
        return self._slots.acquire(blocking=False)

    def slot_release(self) -> None:
        try:
            self._slots.release()
        except ValueError:
            pass


class GuardBroker:
    """进程内单例。``ensure_broker()`` 负责发现已有实例或拉起一个新实例。"""

    def __init__(self, *, ask_policy: str = "deny",
                 allow_hosts: list[str] | None = None,
                 writable_roots: list[str] | None = None,
                 allow_dirs: list[str] | None = None) -> None:
        self.token = secrets.token_hex(24)
        self.ask_policy = ask_policy
        self.allow_hosts = allow_hosts or []
        self.writable_roots = writable_roots or []
        self._allow_dirs = [str(Path(d).resolve()) for d in (allow_dirs or [])]
        self._srv: _Server | None = None
        self._thread: threading.Thread | None = None
        self.port = 0

    # ------------------------------------------------------------ 生命周期
    def start(self, host: str = "127.0.0.1", port: int = 0) -> int:
        self._srv = _Server((host, port), self)
        self.port = self._srv.server_address[1]
        self._thread = threading.Thread(target=self._srv.serve_forever,
                                        name="tuan-guard-broker", daemon=True)
        self._thread.start()
        self._write_runtime(host)
        log.info("guard broker 已启动: %s:%s", host, self.port)
        return self.port

    def stop(self) -> None:
        if self._srv is not None:
            try:
                self._srv.shutdown()
                self._srv.server_close()
            except Exception as exc:  # noqa: BLE001
                log.warning("guard broker 关闭异常 (不影响退出): %s", exc)
            self._srv = None
        try:
            rt = read_runtime()
            if rt and int(rt.get("pid", -1)) == os.getpid():
                runtime_path().unlink()
        except OSError:
            pass

    def _write_runtime(self, host: str) -> None:
        data = {
            "host": host, "port": self.port, "token": self.token,
            "pid": os.getpid(), "started_at": time.time(),
            "ask_policy": self.ask_policy,
        }
        p = runtime_path()
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(p)

    # ------------------------------------------------------------ 判定
    def allow_path(self, path: str) -> bool:
        """只接受"我们自己的临时目录"里的命令文件, 不开放任意读。"""
        try:
            rp = str(Path(path).resolve())
        except (OSError, ValueError):
            return False
        roots = list(self._allow_dirs)
        # 钩子的命令落地目录永远允许 (它就是为此而生)。默认值必须与
        # client.guard_dir() 完全一致: Windows 上 /tmp 与 %TEMP% 不是同一目录,
        # 旧实现用 "/tmp/tuan-guard-<user>", 而客户端写到 %TEMP%, 于是每条
        # CHECK 都被判 G-BAD-PATH。
        gd = os.environ.get("TUAN_GUARD_DIR")
        if not gd:
            if os.name == "nt":
                import tempfile
                gd = str(Path(tempfile.gettempdir()) / f"tuan-guard-{_uid()}")
            else:
                gd = f"/tmp/tuan-guard-{_uid()}"
        roots.append(str(Path(gd).resolve()))
        if not roots:
            roots = [str(Path(os.environ.get("TMPDIR") or "/tmp").resolve())]

        def _key(p: str) -> str:
            return os.path.normcase(os.path.normpath(p))

        rk = _key(rp)
        return any(rk == _key(r) or rk.startswith(_key(r) + os.sep) for r in roots)

    def judge(self, command: str, cwd: str) -> Any:
        from .policy import decide

        return decide(
            command, cwd or os.getcwd(),
            ask_policy=self.ask_policy,
            allow_hosts=self.allow_hosts,
            writable_roots=self.writable_roots,
        )


# ---------------------------------------------------------------- 单例管理

_broker: GuardBroker | None = None
_broker_lock = threading.Lock()


def ensure_broker(
    *,
    ask_policy: str | None = None,
    allow_hosts: list[str] | None = None,
    writable_roots: list[str] | None = None,
    allow_dirs: list[str] | None = None,
    reuse: bool = True,
) -> dict[str, Any]:
    """返回可用的运行时信息 (host/port/token)。

    - 本进程已有实例 → 直接复用;
    - 磁盘上有活着的实例 (别的进程起的) → 复用它的地址与令牌;
    - 都没有 → 起一个, 并写 runtime.json (0600)。
    """
    global _broker
    with _broker_lock:
        if _broker is not None and _broker.port:
            return {"host": "127.0.0.1", "port": _broker.port, "token": _broker.token}

        if reuse:
            rt = read_runtime()
            if rt is not None:
                try:
                    pid = int(rt.get("pid", 0) or 0)
                    host = str(rt.get("host") or "127.0.0.1")
                    port = int(rt.get("port") or 0)
                    token = str(rt.get("token") or "")
                except (TypeError, ValueError):
                    pid = 0
                if pid and _pid_alive(pid) and pid != os.getpid():
                    if _probe(host, port, token):
                        return rt

        _broker = GuardBroker(
            ask_policy=ask_policy or "deny",
            allow_hosts=allow_hosts or [],
            writable_roots=writable_roots or [],
            allow_dirs=allow_dirs or [],
        )
        _broker.start()
        return {"host": "127.0.0.1", "port": _broker.port, "token": _broker.token}


def _probe(host: str, port: int, token: str, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            s.sendall(f"PING {token}\n".encode())
            line = s.recv(64).decode("utf-8", "replace")
        return line.startswith("DENY G-BAD-TOKEN") is False and "PONG" in line
    except OSError:
        return False


def stop_broker() -> None:
    global _broker
    if _broker is not None:
        _broker.stop()
        _broker = None
