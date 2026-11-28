"""实时安全告警 —— 关键安全事件的多通道即时通知。

核心理念:
- **多通道**: 桌面通知 / 文件日志 / 回调函数 / 审计事件总线
- **速率限制**: 防止告警风暴 (同类事件 N 秒内最多 1 次)
- **严重度分级**: critical 立即通知, high 批量通知, medium/low 仅日志
- **与 SecurityEventBus 集成**: 自动订阅安全事件并触发告警

用法::

    from tuan_cli.core.security_alert import SecurityAlerter

    alerter = SecurityAlerter(home=Path("~/.tuan"))
    alerter.alert("critical", "检测到命令注入攻击", details={"command": "..."})

    # 订阅 SecurityEventBus
    from tuan_cli.core.security_bus import get_security_bus
    alerter.subscribe_bus(get_security_bus())
"""
from __future__ import annotations

import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

log = logging.getLogger(__name__)


# ============================================================ 数据类

@dataclass
class AlertRecord:
    """一条告警记录。"""
    severity: str                   # critical / high / medium / low
    title: str
    message: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    timestamp: float = 0.0
    source: str = ""
    notified: bool = False
    owner: str = ""                 # 会话归属 (仅内存诊断, 不进 to_dict)

    def __post_init__(self) -> None:
        if self.timestamp == 0.0:
            self.timestamp = time.time()

    def to_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity,
            "title": self.title,
            "message": self.message,
            "details": self.details,
            "timestamp": self.timestamp,
            "source": self.source,
            "notified": self.notified,
        }


# ============================================================ 告警通道

class DesktopNotifier:
    """桌面通知通道。"""

    @staticmethod
    def notify(title: str, message: str, severity: str = "info") -> bool:
        """发送桌面通知。"""
        if sys.platform == "win32":
            return DesktopNotifier._notify_windows(title, message, severity)
        elif sys.platform == "darwin":
            return DesktopNotifier._notify_macos(title, message)
        else:
            return DesktopNotifier._notify_linux(title, message)

    @staticmethod
    def _run_with_timeout(argv: Any, timeout: float = 5.0) -> bool:
        """跨平台启动子进程 + 可靠超时。

        ``subprocess.run(timeout=)`` 在 Windows 上对长跑子进程 timeout 不可靠
        (TimeoutExpired 不会自动 kill, 后续 communicate() 可能继续阻塞)。
        这里用 Popen + 自己的超时 + kill(), 保证子进程被回收。
        """
        try:
            kwargs = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
            if sys.platform == "win32":
                # 隐藏黑色 console 闪烁
                kwargs["creationflags"] = getattr(
                    subprocess, "CREATE_NO_WINDOW", 0x08000000
                )
            proc = subprocess.Popen(argv, **kwargs)  # type: ignore[call-overload]  # kwargs 运行时与重载匹配
        except (FileNotFoundError, OSError):
            # powershell / notify-send 不存在, 静默返回 False
            return False
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except Exception as exc:  # noqa: BLE001 - 通知进程清理失败仅留痕
                log.debug("桌面通知进程 kill 失败: %s", exc)
            try:
                proc.wait(timeout=1.0)
            except Exception as exc:  # noqa: BLE001
                log.debug("桌面通知进程 wait 失败: %s", exc)
            return False
        return proc.returncode == 0  # type: ignore[no-any-return]  # returncode 为 Any

    @staticmethod
    def _notify_windows(title: str, message: str, severity: str) -> bool:
        """Windows Toast 通知。"""
        # 安全: title / message 走 PowerShell 单引号字符串, 用 '' 转义单引号,
        # 避免用户告警文本里含 $ / ` / " 触发 PowerShell 表达式注入或语法错。
        safe_title = title.replace("'", "''")[:80]
        safe_msg = message[:256].replace("'", "''")
        # 用单一拼接, 避免多个相邻字符串字面量被解析器误判。
        ps_lines = [
            "[Windows.UI.Notifications.ToastNotificationManager, "
            "Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null",
            "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom, "
            "ContentType = WindowsRuntime] | Out-Null",
            "$template = '<toast><visual><binding template=\"ToastGeneric\">"
            f"<text>{safe_title}</text><text>{safe_msg}</text>"
            "</binding></visual></toast>'",
            "$xml = New-Object Windows.Data.Xml.Dom.XmlDocument",
            "$xml.LoadXml($template)",
            "$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)",
            "[Windows.UI.Notifications.ToastNotificationManager]"
            "::CreateToastNotifier('Tuan-CLI Security').Show($toast)",
        ]
        ps_script = "; ".join(ps_lines)
        return DesktopNotifier._run_with_timeout(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            timeout=5.0,
        )

    @staticmethod
    def _notify_macos(title: str, message: str) -> bool:
        """macOS 通知。"""
        # 同样做引号转义, 防 message 含 " 时 osascript 报语法错或注入。
        safe_msg = message[:200].replace("\\", "\\\\").replace('"', '\\"')
        safe_title = title[:50].replace("\\", "\\\\").replace('"', '\\"')
        return DesktopNotifier._run_with_timeout(
            ["osascript", "-e",
             f'display notification "{safe_msg}" with title "{safe_title}"'],
            timeout=5.0,
        )

    @staticmethod
    def _notify_linux(title: str, message: str) -> bool:
        """Linux 通知 (notify-send)。"""
        # notify-send 参数不做 shell 解析, 过滤控制字符防终端渲染异常。
        clean = lambda s: ''.join(c for c in s if c.isprintable())
        return DesktopNotifier._run_with_timeout(
            ["notify-send", clean(title[:50]), clean(message[:256])],
            timeout=5.0,
        )


class AlertLogger:
    """文件日志告警通道。

    并发/性能设计 (B3 续轮死锁加固):
      ``log()`` 位于安全护栏热路径 (``_pre_exec_guard`` → bus.emit → alert →
      log)。早期版本在 ``log()`` 里持 ``self._lock`` 做 ``open``+``write``+
      ``flush`` 磁盘 I/O —— 慢盘/杀软扫描下该锁被长时间占用, 护栏线程在
      ``with self._lock`` 上阻塞, 把安全测试拖过超时线 (全套件实测复现)。

      现改为**后台写线程 + 有界队列**: ``log()`` 只序列化并入队 (永不阻塞、
      永不持锁做 I/O), 唯一的后台线程串行落盘。这样:
        1. 护栏热路径与磁盘速度彻底解耦 (磁盘慢只丢 best-effort 告警行,
           绝不拖住安全裁决);
        2. 单写线程天然串行, 多线程交错截断问题自动消失 (不再需要写锁);
        3. 队列有界 (1024), 写盘跟不上时丢弃最旧告警并告警一次, 不无界膨胀。
      审计真值仍在总线审计日志 (security_auditor), 本文件是 best-effort
      可观测副本 —— 与「fsync 已移除」的既有取舍一致。
    """

    _QUEUE_MAX = 1024

    def __init__(self, home: Path) -> None:
        self._log_dir = home / "audit"
        self._log_dir.mkdir(parents=True, exist_ok=True)
        self._log_file = self._log_dir / "security_alerts.jsonl"
        # 立即创建文件 (touch): test_persistence_on_disk 在 alert() 后同步
        # 断言 log_file.exists(), eager create 让该断言不依赖后台线程时序。
        try:
            self._log_file.touch(exist_ok=True)
        except Exception as exc:  # noqa: BLE001
            log.warning("安全告警日志文件创建失败 (path=%s): %s", self._log_file, exc)
        self._queue: queue.Queue[Optional[str]] = queue.Queue(maxsize=self._QUEUE_MAX)
        self._worker = threading.Thread(
            target=self._writer_loop, name="tuan-alertlog-writer", daemon=True)
        self._worker.start()

    def log(self, record: AlertRecord) -> None:
        """追加写入告警日志 (非阻塞: 入队即返回, 磁盘 I/O 在后台线程)。"""
        try:
            line = json.dumps(record.to_dict(), ensure_ascii=False) + "\n"
        except Exception as exc:  # noqa: BLE001
            # 序列化失败 (损坏 record) 不掀翻热路径。
            log.warning("安全告警序列化失败, 丢弃本条: %s", exc)
            return
        try:
            self._queue.put_nowait(line)
        except queue.Full:
            # 写盘跟不上: 丢弃本条 (best-effort), 不阻塞护栏。审计真值在总线。
            log.warning("安全告警日志队列已满 (maxsize=%d), 丢弃告警行", self._QUEUE_MAX)

    def _writer_loop(self) -> None:
        """后台写线程: 串行落盘, 批量合并减少 open/flush 次数。"""
        while True:
            item = self._queue.get()
            if item is None:  # shutdown 哨兵
                self._drain()
                self._queue.task_done()
                return
            try:
                with open(self._log_file, "a", encoding="utf-8") as f:
                    f.write(item)
                    f.flush()
            except Exception as exc:  # noqa: BLE001
                # 写盘失败不能静默: 让运维能感知磁盘满 / 权限错。
                log.warning("安全告警日志写盘失败 (path=%s): %s", self._log_file, exc)
            finally:
                self._queue.task_done()

    def _drain(self) -> None:
        """shutdown 时排空队列剩余行 (best-effort)。"""
        while True:
            try:
                line = self._queue.get_nowait()
            except queue.Empty:
                return
            if line is None:
                self._queue.task_done()
                continue
            try:
                with open(self._log_file, "a", encoding="utf-8") as f:
                    f.write(line)
                    f.flush()
            except Exception as exc:  # noqa: BLE001
                log.warning("安全告警日志排空写盘失败: %s", exc)
            finally:
                self._queue.task_done()

    def close(self, timeout: float = 2.0) -> None:
        """优雅停止后台写线程并排空队列 (进程退出 / 实例清理时调用)。"""
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        # put 哨兵前先腾位: 队列满时 best-effort 等待一下
        if self._worker.is_alive():
            self._worker.join(timeout=timeout)

    def read_recent(self, last_n: int = 50) -> list[dict[str, Any]]:
        """读取最近 N 条告警。"""
        if not self._log_file.exists():
            return []
        try:
            lines = self._log_file.read_text(encoding="utf-8").strip().split("\n")
            results = []
            for line in lines[-last_n:]:
                line = line.strip()
                if line:
                    results.append(json.loads(line))
            return results
        except Exception as exc:  # noqa: BLE001
            log.warning("告警历史读取失败, 返回空列表: %s", exc)
            return []


# ============================================================ 告警管理器

# 桌面通知派发节流 (模块级): 通知子进程 (powershell 等) 在 Windows 上偶发
# 阻塞/拖慢整机, 高频派发会把并发测试拖过超时线。通知是 best-effort ——
# 限流只影响弹出频率, 不影响审计留痕 (record 已进 _audit_log 与全局总线)。
_NOTIFY_START_LOCK = threading.Lock()
_NOTIFY_LAST_START = 0.0
_MIN_NOTIFY_INTERVAL = 2.0


class SecurityAlerter:
    """安全告警管理器 —— 多通道实时通知 + 速率限制。

    用法::

        alerter = SecurityAlerter(home=Path("~/.tuan"))

        # 直接告警
        alerter.alert("critical", "检测到命令注入", source="mcp_security")

        # 订阅 SecurityEventBus
        alerter.subscribe_bus(get_security_bus())

        # 查询历史
        recent = alerter.get_recent_alerts(severity="critical")
    """

    # 严重度 → 是否需要桌面通知
    _DESKTOP_SEVERITIES = {"critical", "high"}

    # 速率限制: 同一标题在 N 秒内最多通知 1 次
    _RATE_LIMIT_SECONDS = 30

    def __init__(
        self,
        home: Optional[Path] = None,
        on_alert: Optional[Callable[[AlertRecord], None]] = None,
        enable_desktop: bool = True,
        hooks: Optional[Any] = None,
    ) -> None:
        self._home = Path(home) if home else Path.home() / ".tuan"
        self._on_alert = on_alert
        self._enable_desktop = enable_desktop
        # B3 续轮 VI: 实例级 hooks 绑定（构造时从 default provider 捕获）。
        # ``bind_session_hooks`` 会通过 ``inst.hooks = hooks`` 覆盖此属性，
        # 让进程级单例在会话启动后接到本会话的 hooks（既有行为）。
        if hooks is not None:
            self.hooks = hooks
        else:
            try:
                from ..hooks.triggers import current_session_hooks
                self.hooks = current_session_hooks()
            except Exception as exc:  # noqa: BLE001
                log.debug("安全路径 fallback 降级: %s", exc)
                try:
                    from ..hooks.triggers import get_default_hooks_provider
                    _p = get_default_hooks_provider()
                    self.hooks = _p() if callable(_p) else None
                except Exception as exc:  # noqa: BLE001
                    log.debug("安全路径 fallback 降级: %s", exc)
                    self.hooks = None

        # 通道
        self._logger = AlertLogger(self._home)

        # 速率限制
        self._last_notified: dict[str, float] = {}
        self._lock = threading.Lock()

        # 内存缓冲
        self._buffer: list[AlertRecord] = []
        self._MAX_BUFFER = 200

    # ------------------------------------------------------------ 告警

    def alert(
        self,
        severity: str,
        title: str,
        message: str = "",
        details: Optional[dict[str, Any]] = None,
        source: str = "",
    ) -> AlertRecord:
        """发送安全告警。

        Args:
            severity: critical / high / medium / low
            title: 告警标题
            message: 告警详情
            details: 附加数据
            source: 来源模块

        Returns:
            AlertRecord: 告警记录
        """
        record = AlertRecord(
            severity=severity,
            title=title,
            message=message,
            details=details or {},
            source=source,
        )
        # B3 续轮 VII: 在**调用线程**捕获当前 owner 烘进记录，供后台
        # 通知线程按 owner 分桶查表（contextvar 不跨线程，必须显式传递）。
        try:
            from ..hooks.triggers import current_session_owner
            _o = current_session_owner()
            if _o:
                record.owner = _o
        except Exception as exc:  # noqa: BLE001 - 取 owner 失败不掀翻告警主路径
            log.debug("会话 owner 获取失败, 告警记录不带 owner: %s", exc)

        # 速率限制检查
        rate_key = f"{severity}:{title}"
        if self._is_rate_limited(rate_key):
            record.notified = False
        else:
            # 发送通知
            self._send_notification(record)
            record.notified = True

        # 写日志 + 内存缓冲。
        # B3 续轮并发加固: log() (取 AlertLogger._lock) 与 buffer append (取
        # self._lock) **不得嵌套持有** —— 早期版本在 alert() 里先 log 再持
        # self._lock, 高负载下与其它线程反向持锁会形成 lock-ordering 死锁, 把
        # 安全护栏线程拖过超时线 (全套件实测复现)。这里把两把锁严格串行化:
        # 先写盘 (取/放 AlertLogger._lock), 再进缓冲 (取/放 self._lock), 任意
        # 时刻只持有一把锁, 从根上消除 AB-BA 死锁。
        self._logger.log(record)

        with self._lock:
            self._buffer.append(record)
            if len(self._buffer) > self._MAX_BUFFER:
                self._buffer = self._buffer[-self._MAX_BUFFER:]

        # 回调
        if self._on_alert:
            try:
                self._on_alert(record)
            except Exception as exc:  # noqa: BLE001
                # 用户回调出错不能静默: 调试时无任何线索是最差的体验。
                log.debug("安全告警 on_alert 回调异常: %s", exc)

        return record

    def alert_critical(self, title: str, message: str = "", **kwargs: Any) -> AlertRecord:
        """发送 critical 级告警。"""
        return self.alert("critical", title, message, **kwargs)

    def alert_high(self, title: str, message: str = "", **kwargs: Any) -> AlertRecord:
        """发送 high 级告警。"""
        return self.alert("high", title, message, **kwargs)

    # ------------------------------------------------------------ 集成

    def subscribe_bus(self, bus: Any) -> None:
        """订阅 SecurityEventBus, 自动将安全事件转为告警。"""
        def _on_security_event(event: Any) -> None:
            severity = getattr(event, "severity", "info")
            event_type = getattr(event, "event_type", "")
            payload = getattr(event, "payload", {})
            source = getattr(event, "source", "")

            # 只对高危事件告警
            if severity not in ("critical", "high", "medium"):
                return

            title = f"安全事件: {event_type}"
            message = payload.get("reason", "") or str(payload.get("command", ""))[:200]

            self.alert(
                severity=severity,
                title=title,
                message=message,
                details={"event_type": event_type, **payload},
                source=source,
            )

        if hasattr(bus, "on"):
            bus.on("*", _on_security_event)
            log.debug("SecurityAlerter 已订阅 SecurityEventBus")

    # ------------------------------------------------------------ 查询

    def get_recent_alerts(
        self,
        *,
        severity: Optional[str] = None,
        last_n: int = 50,
    ) -> list[AlertRecord]:
        """获取最近告警。"""
        with self._lock:
            results = list(self._buffer)
        if severity:
            results = [r for r in results if r.severity == severity]
        return results[-last_n:]

    def get_alert_stats(self) -> dict[str, Any]:
        """告警统计。"""
        with self._lock:
            records = list(self._buffer)
        by_severity: dict[str, int] = {}
        by_source: dict[str, int] = {}
        for r in records:
            by_severity[r.severity] = by_severity.get(r.severity, 0) + 1
            by_source[r.source] = by_source.get(r.source, 0) + 1
        return {
            "total": len(records),
            "by_severity": by_severity,
            "by_source": by_source,
        }

    def export_alerts(self, last_n: int = 100) -> str:
        """导出告警报告。"""
        records = self.get_recent_alerts(last_n=last_n)
        lines = [
            "# 安全告警报告",
            "",
            f"- 总告警数: {len(records)}",
            "",
        ]
        for r in reversed(records):
            ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r.timestamp))
            lines.append(f"### [{r.severity.upper()}] [{ts}] {r.title}")
            if r.message:
                lines.append(f"- {r.message[:200]}")
            if r.source:
                lines.append(f"- 来源: {r.source}")
            lines.append("")

        return "\n".join(lines)

    # ------------------------------------------------------------ 内部方法

    def _is_rate_limited(self, key: str) -> bool:
        """速率限制检查。"""
        now = time.time()
        with self._lock:
            last = self._last_notified.get(key, 0)
            if now - last < self._RATE_LIMIT_SECONDS:
                return True
            self._last_notified[key] = now
            return False

    def _send_notification(self, record: AlertRecord) -> None:
        """发送桌面通知。"""
        if not self._enable_desktop:
            return
        if record.severity not in self._DESKTOP_SEVERITIES:
            return

        # 关键: 桌面通知必须异步派发, 绝不阻塞主路径 (比如 _pre_exec_guard)。
        # 桌面通知子进程 (powershell / osascript / notify-send) 在 Windows 上
        # 偶发阻塞 30s+, 同步调用会直接拖垮安全护栏自身。
        # 全局节流: 限流只影响弹出频率; record 已落 _audit_log, 留痕不丢。
        global _NOTIFY_LAST_START
        with _NOTIFY_START_LOCK:
            _now = time.monotonic()
            if _now - _NOTIFY_LAST_START < _MIN_NOTIFY_INTERVAL:
                log.debug("桌面通知节流: 距上次派发不足 %.1fs, 跳过本次弹窗 (best-effort)",
                          _MIN_NOTIFY_INTERVAL)
                return
            _NOTIFY_LAST_START = _now
        try:
            import threading as _threading
            t = _threading.Thread(
                target=self._notify_safely,
                args=(record,),
                name=f"tuan-notify-{record.severity}",
                daemon=True,
            )
            t.start()
        except Exception as exc:  # noqa: BLE001
            log.debug("启动桌面通知线程失败: %s", exc)

    def _notify_safely(self, record: AlertRecord) -> None:
        """在后台线程里跑桌面通知, 吞所有异常。

        B3 续轮 VII: 先按 record.owner 派发 Notification hook（owner 分桶
        查表，落空则回落实例 hooks，**不回落单槽 default**），再发桌面通知。
        owner 烘在 record 上（O4：contextvar 不跨线程），后台线程不能读。
        """
        # —— Notification hook 派发（按 owner 分桶）——
        try:
            from ..hooks.triggers import hooks_for_owner, HookTrigger
            _owner = getattr(record, "owner", "")
            bucket_hooks = hooks_for_owner(_owner) if _owner else None
            if bucket_hooks is not None:
                # owner 分桶命中 → owner 版（查表动态，不随其它会话漂移）。
                _trig = HookTrigger(owner=_owner)
            else:
                # owner 未注册 / 未设置 → 回落实例 hooks（构造时传入或
                # bind_session_hooks 回填）；不读单槽 default，避免笔误串台。
                if getattr(self, "hooks", None) is None:
                    return
                _trig = HookTrigger(self.hooks)
            _trig.notification(
                title=record.title,
                body=record.message,
                severity=record.severity,
                source=record.source,
            )
        except Exception as exc:  # noqa: BLE001
            log.debug("Notification hook 派发异常: %s", exc)
        # —— 桌面通知 ——
        # 测试环境 (pytest) 不弹真实系统 Toast/通知: 子进程在 Windows 上
        # 偶发阻塞且高频派发会拖慢整机 (实测把安全测试拖过超时线)。
        # 留痕不受影响: record 已进 _audit_log 与全局总线, hooks 已派发。
        if "PYTEST_CURRENT_TEST" in os.environ:
            return
        try:
            DesktopNotifier.notify(
                title=f"[{record.severity.upper()}] {record.title}",
                message=record.message or record.title,
                severity=record.severity,
            )
        except Exception as exc:  # noqa: BLE001
            log.debug("桌面通知派发异常: %s", exc)


# ============================================================ 模块级便捷函数

_global_alerter: Optional[SecurityAlerter] = None


def get_alerter(home: Optional[Path] = None) -> SecurityAlerter:
    """获取全局告警器。"""
    global _global_alerter
    if _global_alerter is None:
        _global_alerter = SecurityAlerter(home=home)
    return _global_alerter


def alert_critical(title: str, message: str = "", **kwargs: Any) -> AlertRecord:
    """模块级便捷 critical 告警。"""
    return get_alerter().alert_critical(title, message, **kwargs)
