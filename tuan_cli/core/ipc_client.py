"""JSONL IPC 客户端 - 纯 Python 引擎适配

通过统一 JSONL IPC 协议与 Python 引擎通信。
支持: 请求/响应/流式/首帧 ready。
"""
import json
import logging
import subprocess
import sys
import threading
import queue
import os
import time
from collections import deque
from typing import Any, Dict, Optional

log = logging.getLogger(__name__)

# 所有存活的外部引擎管理器实例。测试/工具若创建局部 ExternalEngineManager
# 而忘记 close(), 其 IpcClient 子进程会泄漏 (Windows 上句柄 + 管道不释放,
# 全量套件后期管道积压导致 pytest 挂起)。由 close_all_managers() 统一回收。
_live_managers: set["ExternalEngineManager"] = set()
_manager_lock = threading.Lock()


class IpcError(Exception):
    """IPC 通信错误"""


class IpcClient:
    """JSONL IPC 客户端, 与 Python 引擎对话"""

    def __init__(self, engine_name: str, engine_path: Optional[str] = None) -> None:
        self.engine_name = engine_name
        self.engine_path = engine_path
        self.proc: Optional[subprocess.Popen] = None
        self._write_lock = threading.Lock()
        self._read_thread: Optional[threading.Thread] = None
        # stderr 必须持续排空: 引擎崩溃前若向 stderr 写了足够多内容,
        # 管道缓冲填满会让子进程阻塞在 write 上, 永远发不出 ready。
        # 同时保留尾部若干行, 让「启动即退出」的错误信息可诊断。
        self._stderr_thread: Optional[threading.Thread] = None
        self._stderr_tail: deque[str] = deque(maxlen=40)
        self._responses: dict[int, queue.Queue] = {}
        self._streams: dict[int, queue.Queue] = {}
        self._request_stream: dict[int, Any] = {}
        self._ready = threading.Event()
        self._closed = False
        self._seq = 0

    def _next_id(self) -> int:
        """协议要求 id 为数字, 用递增计数器。"""
        self._seq += 1
        return self._seq

    def start(self, retries: int = 3) -> "IpcClient":
        """启动引擎进程 (带重试)。

        全量套件长跑 (数千用例、频繁 spawn 子进程) 在 Windows 上可能偶发:
        - 子进程 spawn 失败 (句柄/资源紧张, Popen 抛 OSError);
        - 引擎冷启动 (pyc 编译 + 杀软扫描) 超过默认就绪窗口。
        任一次尝试失败都自动回收残留进程/读线程并重试, 提升全量套件下的稳定性。
        """
        last_exc: Optional[Exception] = None
        for attempt in range(1, retries + 1):
            try:
                self._spawn_once()
                return self
            except IpcError as exc:
                last_exc = exc
                log.warning(
                    "引擎 %s 第 %d/%d 次启动失败: %s",
                    self.engine_name, attempt, retries, exc,
                )
                self._cleanup_partial()
        raise IpcError(
            f"Engine {self.engine_name} 启动失败 (重试 {retries} 次): {last_exc}"
        )

    def _spawn_once(self) -> None:
        """单次 spawn + 就绪等待; 任何失败抛 IpcError。"""
        if self.engine_path:
            cmd = [sys.executable, self.engine_path]
        else:
            from tuan_cli.ext.registry import ENGINE_MAP
            entry = ENGINE_MAP.get(self.engine_name)
            if entry is not None:
                module = entry[0]
            else:
                module = f"tuan_cli.ext.{self.engine_name}_engine"
            cmd = [sys.executable, "-m", module]

        try:
            # 强制管道两端都用 UTF-8: 引擎响应里含中文 (如「强制推送」「硬红线」),
            # 若依赖 locale 默认编码, 子进程继承 PYTHONIOENCODING=utf-8 而父端按
            # cp936 解码会抛 UnicodeDecodeError, 被 _read_loop 吞掉后误报
            # 「engine closed」(实际引擎仍存活)。显式编码 + 同步子进程环境变量,
            # 使任何 locale / 任何 PYTHONIOENCODING 设置下都稳定可读写。
            env = dict(os.environ)
            env["PYTHONIOENCODING"] = "utf-8"
            self.proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as exc:
            raise IpcError(f"启动引擎 {self.engine_name} 子进程失败: {exc}")

        self._read_thread = threading.Thread(
            target=self._read_loop, name=f"tuan-engine-read-{self.engine_name}",
            daemon=True)
        self._read_thread.start()
        self._stderr_thread = threading.Thread(
            target=self._drain_stderr, name=f"tuan-engine-stderr-{self.engine_name}",
            daemon=True)
        self._stderr_thread.start()

        # 就绪窗口放宽到 60s: 重型引擎首次 spawn 时 (pyc 编译 + 杀软扫描) 可能
        # 远超 5s; 全量套件长跑负载下进一步放宽, 避免冷启动误报 "未就绪"。
        #
        # 但「进程已经退出」必须立即失败: 旧实现无论子进程是崩溃退出还是
        # 卡住都干等满 60s, 3 次重试 = 180s, 直接把整套件拖过 120s 超时线
        # (实测 test_external_engines 在长跑中触发整套件中止)。现在每 200ms
        # 检查一次进程状态, 早退时把 stderr 尾部带进异常, 失败原因可诊断。
        deadline = time.monotonic() + self.READY_TIMEOUT
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            if self._ready.wait(timeout=min(0.2, remaining)):
                return
            proc = self.proc
            if proc is None:
                raise IpcError(f"Engine {self.engine_name} 子进程句柄丢失")
            rc = proc.poll()
            if rc is not None:
                # 进程已退出: 等排空线程收尾 (管道 EOF 后立即结束), 让诊断
                # 信息包含崩溃前写出的 stderr 尾部。
                err_thread = self._stderr_thread
                if err_thread is not None and err_thread.is_alive():
                    err_thread.join(timeout=0.5)
                detail = self._stderr_summary()
                suffix = f"; stderr: {detail}" if detail else ""
                raise IpcError(
                    f"Engine {self.engine_name} exited before ready "
                    f"(rc={rc}){suffix}")
        raise IpcError(f"Engine {self.engine_name} did not become ready")

    # 引擎就绪窗口 (秒)。测试可 monkeypatch 该常量缩短失败路径。
    READY_TIMEOUT = 60.0

    def _drain_stderr(self) -> None:
        """持续排空子进程 stderr, 保留尾部用于失败诊断。

        不排空会让 stderr 管道缓冲 (Windows 约 4-64KB) 填满, 子进程阻塞在
        写 stderr 上, 永远发不出 ready —— 表现为「引擎未就绪」而不是真正的
        错误。本线程随进程管道关闭自然退出。
        """
        proc = self.proc
        stream = getattr(proc, "stderr", None) if proc is not None else None
        if stream is None:
            return
        try:
            for line in stream:
                text = line.rstrip("\r\n")
                if text:
                    self._stderr_tail.append(text)
        except Exception as exc:  # noqa: BLE001 - 管道关闭属正常退出路径
            log.debug("ipc_client: stderr 读取提前结束 (管道关闭, 正常): %s", exc)

    def _stderr_summary(self, limit: int = 600) -> str:
        """stderr 尾部摘要: 脱敏 + 去控制字符 + 限长, 供错误信息展示。"""
        try:
            raw = " | ".join(self._stderr_tail)
        except Exception as exc:  # noqa: BLE001
            log.debug("ipc_client: stderr 摘要拼接失败, 回落空: %s", exc)
            return ""
        if not raw:
            return ""
        try:
            from .security_utils import safe_error_text
            return safe_error_text(raw, limit=limit)
        except Exception:  # noqa: BLE001
            return raw[-limit:]

    def _cleanup_partial(self) -> None:
        """回收 _spawn_once 可能残留的子进程/读线程, 避免跨重试泄漏。"""
        proc, self.proc = self.proc, None
        if proc is not None:
            try:
                proc.kill()
            except Exception as exc:  # noqa: BLE001
                log.warning("IpcClient._cleanup_partial(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            try:
                proc.wait(timeout=3)
            except Exception as exc:  # noqa: BLE001
                log.warning("IpcClient._cleanup_partial(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
        thread, self._read_thread = self._read_thread, None
        if thread is not None and thread.is_alive():
            thread.join(timeout=3)
        err_thread, self._stderr_thread = self._stderr_thread, None
        if err_thread is not None and err_thread.is_alive():
            err_thread.join(timeout=3)
        # 为下一次尝试重置就绪事件与诊断缓冲
        self._ready = threading.Event()
        self._stderr_tail.clear()

    def _read_loop(self) -> None:
        """后台读取循环"""
        read_error: Optional[str] = None
        try:
            proc = self.proc
            if proc is None or proc.stdout is None:
                raise IpcError("引擎子进程不存在或输出管道未就绪")
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue

                if msg.get("ready"):
                    self._ready.set()
                    continue

                msg_id = msg.get("id")
                if msg.get("stream"):
                    cb = self._request_stream.get(msg_id)
                    if cb is not None:
                        cb(msg.get("chunk"))
                    elif msg_id in self._streams:
                        self._streams[msg_id].put(msg)
                elif msg_id in self._responses:
                    self._responses[msg_id].put(msg)
        except Exception as exc:  # noqa: BLE001
            # 读取循环异常 ≠ 引擎崩溃: 解码失败时引擎可能仍在运行。记录真实原因,
            # 并把它带进错误信息, 否则调用方只会看到误导性的「engine closed」。
            log.warning("引擎读取循环异常 (%s): %s", self.engine_name, exc)
            read_error = f"{type(exc).__name__}: {exc}"
        else:
            read_error = None
        finally:
            # 管道已断 (引擎退出/崩溃, 或读取循环自身失败): 让所有挂起的请求/流
            # 立即失败, 避免 request() 永久阻塞在队列等待上。
            detail = f" ({read_error})" if read_error else ""
            for q in list(self._responses.values()):
                q.put({"ok": False, "error": "engine closed" + detail})
            for q in list(self._streams.values()):
                q.put({"ok": False, "error": "engine closed" + detail})

    def request(self, method: str, params: Optional[dict[str, Any]] = None, timeout: float = 60.0,
                on_stream: Any = None) -> Any:
        """发送请求并等待响应; on_stream 回调接收流式 chunk。"""
        req_id = self._next_id()
        if params is None:
            params = {}

        msg = {"id": req_id, "method": method, "params": params}
        if on_stream is not None:
            msg["stream"] = True
            self._request_stream[req_id] = on_stream
        resp_queue: queue.Queue = queue.Queue()
        self._responses[req_id] = resp_queue

        with self._write_lock:
            proc = self.proc
            if proc is None or proc.stdin is None:
                raise IpcError(f"Engine {self.engine_name} 未启动")
            proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
            proc.stdin.flush()

        try:
            resp = resp_queue.get(timeout=timeout)
        except queue.Empty:
            self._responses.pop(req_id, None)
            self._request_stream.pop(req_id, None)
            raise IpcError(f"Request {method} timed out")
        finally:
            self._responses.pop(req_id, None)
            self._request_stream.pop(req_id, None)

        if resp.get("ok"):
            return resp.get("result")
        else:
            raise IpcError(resp.get("error", f"Engine error: {method}"))

    def stream(self, method: str, params: Optional[dict[str, Any]] = None) -> queue.Queue:
        """发送流式请求"""
        req_id = self._next_id()
        if params is None:
            params = {}

        msg = {"id": req_id, "method": method, "params": params, "stream": True}
        stream_queue: queue.Queue = queue.Queue()
        self._streams[req_id] = stream_queue

        with self._write_lock:
            proc = self.proc
            if proc is None or proc.stdin is None:
                raise IpcError(f"Engine {self.engine_name} 未启动")
            proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
            proc.stdin.flush()

        return stream_queue

    def close(self) -> None:
        """关闭引擎进程并回收读线程, 避免残留 _read_loop 线程与子进程。"""
        if self._closed:
            return
        self._closed = True
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except Exception as exc:
            log.debug("关闭引擎 stdin 失败: %s", exc)
        try:
            proc.terminate()
        except Exception as exc:
            log.debug("终止引擎进程失败: %s", exc)
        try:
            proc.wait(timeout=3)
        except Exception as exc:
            log.debug("等待引擎进程退出失败: %s", exc)
        if proc.poll() is None:
            # terminate 未生效 (引擎线程不响应), 升级为强制终止。
            try:
                proc.kill()
            except Exception as exc:
                log.debug("强杀引擎进程失败: %s", exc)
            try:
                proc.wait(timeout=3)
            except Exception as exc:
                log.debug("等待引擎进程强杀退出失败: %s", exc)
        if proc.poll() is None and os.name == "nt":
            # Windows 上 kill 也可能无效, 用 taskkill /T 连根拔起。
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except Exception as exc:
                log.debug("taskkill 清理引擎进程失败: %s", exc)
        # 关闭 stdout 让 _read_loop 的 for 循环自然结束, 再回收线程
        for stream in (proc.stdout, proc.stderr):
            try:
                if stream:
                    stream.close()
            except Exception as exc:
                log.debug("关闭引擎输出流失败: %s", exc)
        thread, self._read_thread = self._read_thread, None
        if thread is not None and thread.is_alive():
            thread.join(timeout=3)
        err_thread, self._stderr_thread = self._stderr_thread, None
        if err_thread is not None and err_thread.is_alive():
            err_thread.join(timeout=3)

    def __enter__(self) -> "IpcClient":
        return self.start()

    def __exit__(self, *args: Any) -> None:
        self.close()


class ExternalEngineManager:
    """外部引擎管理器 - 供 CLI 和工具层使用"""

    def __init__(self, config: Optional[dict[str, Any]] = None) -> None:
        self.clients: dict[str, IpcClient] = {}
        self.config = config or {}
        with _manager_lock:
            _live_managers.add(self)

    def _ensure_client(self, name: str) -> IpcClient:
        """获取或创建引擎客户端"""
        if name not in self.clients:
            client = IpcClient(name)
            client.start()
            self.clients[name] = client
        return self.clients[name]

    def call(self, engine: str, method: str, params: Optional[dict[str, Any]] = None, timeout: float = 60.0) -> Any:
        """调用引擎方法"""
        client = self._ensure_client(engine)
        return client.request(method, params, timeout=timeout)

    def list_engines(self) -> list:
        """列出所有可用引擎"""
        from tuan_cli.ext.registry import ENGINE_NAMES
        return ENGINE_NAMES

    def healthcheck(self) -> dict:
        """健康检查"""
        from tuan_cli.ext.registry import engine_healthcheck
        return engine_healthcheck()

    def close_all(self) -> None:
        """关闭所有客户端"""
        for client in self.clients.values():
            client.close()
        self.clients.clear()
        with _manager_lock:
            _live_managers.discard(self)


# 单例
_engine_manager: Optional[ExternalEngineManager] = None


def get_engine_manager() -> ExternalEngineManager:
    """获取引擎管理器单例"""
    global _engine_manager
    if _engine_manager is None:
        _engine_manager = ExternalEngineManager()
    return _engine_manager


def close_all_managers() -> None:
    """关闭所有外部引擎进程 (测试后清理, 防止跨测试 IPC 句柄泄漏)。

    供 tests/conftest.py 的 autouse fixture 调用; 管理器的单例在进程内常驻,
    测试间若不显式关闭, Windows 上子进程句柄会泄漏并拖慢后续用例。
    同时回收所有存活的局部 ExternalEngineManager 实例 (含测试直接 new 且
    忘记 close() 的), 否则其 json_engine 等子进程会残留并阻塞管道。
    """
    with _manager_lock:
        all_managers = list(_live_managers)
    for mgr in all_managers:
        try:
            mgr.close_all()
        except Exception:  # noqa: BLE001
            log.debug("关闭外部引擎管理器失败", exc_info=True)
    with _manager_lock:
        _live_managers.clear()
    if _engine_manager is not None:
        _engine_manager.close_all()
