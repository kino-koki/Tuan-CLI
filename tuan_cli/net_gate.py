"""进程级出网总闸 (Internet Gate) —— 「没开启就一定连不出去」的最终强制点。

为什么需要这一层
----------------
前几轮的 ``plan_egress`` / ``egress_proxy`` / ``NetworkClaim`` 只覆盖**经过
SandboxManager 裁决的执行路径**。但 tuan 里还有大量各自发起连接的系统：
Web 工作台、浏览器/CDP、MCP/ACP 客户端、媒体与知识库客户端、provider
适配器、工具插件、后台任务……它们中任何一处直接 ``urllib`` / ``httpx`` /
``socket.create_connection`` 都能绕开文本层与裁决层。

用户要求：「没有开启时，就一定无法通过 tuan 的**任何系统**对供应商以外的
地址联网」。唯一能给出这种保证的位置是**进程级 socket 出口**：Python 的
所有同步网络栈最终都落到 ``socket.getaddrinfo`` + ``socket.connect``。
本模块安装这两个钩子，对每一次出站连接做一次权威判定。

判定规则（只收紧，不放宽）
--------------------------
1. ``AF_UNIX``、``bind`` / ``listen`` / ``accept``：不管（不是出站联网）。
2. 回环 / 链路本地：允许。这不算「对供应商以外的地址联网」，且
   Ollama、本地 Web 工作台、回环出网代理都依赖它；单独记为 ``local``。
3. **供应商地址**：恒允许 —— 模型调用是 tuan 的本职功能，不能被
   ``Internet off`` 误伤。清单**由 ``models/provider_catalog.py`` 的
   63 个 preset 代码生成**（54 个 host），不手写第二份；用户配置里显式
   声明的 provider ``base_url`` 主机也纳入。
4. 其它外部地址：只有 ``Internet`` 开关为 on 时才允许；否则拒绝，
   抛 ``PermissionError`` 并留审计。
5. ``Internet on`` 时仍可叠加 ``allowed_domains`` 白名单（只收窄）。

开关的唯一入口
--------------
``tuan Internet`` / ``tuan Internet on|off|status`` 与 TUI ``/Internet``，
以及显式环境变量 ``TUAN_INTERNET=1``。状态落在
``~/.tuan/internet.json``（``TUAN_HOME`` 可覆盖），保证 CLI 短进程开启后
后续所有 tuan 进程都读到同一姿态。环境变量只是**显式开启**渠道之一，
不是绕过：``TUAN_INTERNET=0`` 不能覆盖已开启的状态文件为 on 的情况
（取 OR，只放宽到"两份声明里任一为 on"）。

如实边界
--------
- 这是**当前 Python 进程**的强制点。``subprocess`` 拉起的子进程不走此钩子,
  由 ``plan_egress`` / ``egress_proxy`` / ``build_child_env`` 与融合内核
  沙箱的 netns/seccomp 承担（本模块同时给它们提供 ``gate_allows_host``）。
- DNS 走 ``getaddrinfo`` 钩子；已批准的域名解析结果进短时 IP 集合，
  ``connect`` 到该 IP 才放行。直接硬编码 IP 连外部且无已批准解析记录时
  一律拒绝（Internet off 下无法证明目标合规）。
- 不做 TLS 中间人；不拦截监听入站；不替代 OS 级 netns 隔离。
"""
from __future__ import annotations

import ipaddress
import json
import logging
import os
import socket
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Mapping, Optional
from urllib.parse import urlsplit

log = logging.getLogger(__name__)

STATE_FILENAME = "internet.json"
ENV_SWITCH = "TUAN_INTERNET"
ENV_HOME = "TUAN_HOME"
APP_DIR_NAME = ".tuan"

# 已批准域名 → IP 的短时映射（getaddrinfo 钩子写入, connect 钩子消费）。
_RESOLVED_IPS: dict[str, tuple[float, int, str]] = {}
_RESOLVED_LOCK = threading.Lock()
_RESOLVED_TTL = 300.0
_RESOLVED_MAX = 4096
# getaddrinfo 阶段拿不到真实 connect 端口 ( sockaddr port = 0 ); 此时只允许
# 供应商 API 的常规端口, 避免「批准域名解析到某 IP」把该 IP 的 :22 / :6379
# 一并放行 (审计 P1), 同时不误伤正常的 https://provider/v1 调用。
_DEFAULT_PROVIDER_PORTS = frozenset({80, 443, 8443})

_INSTALL_LOCK = threading.Lock()
_ORIG_CONNECT: Any = None
_ORIG_CREATE_CONNECTION: Any = None
_ORIG_GETADDRINFO: Any = None
_INSTALLED = False

# 进程内计数, 供 doctor / 审计查看 (不落盘, 不含目标原文以外信息)。
_STATS = {"allowed_provider": 0, "allowed_local": 0, "allowed_internet": 0,
          "denied": 0, "installed": False}
_STATS_LOCK = threading.Lock()

# 代理受控出口标记 (thread-local): 仅 egress_proxy 在策略通过后使用。
_TLS = threading.local()


def _bump(key: str) -> None:
    with _STATS_LOCK:
        _STATS[key] = _STATS.get(key, 0) + 1


def stats() -> dict[str, Any]:
    with _STATS_LOCK:
        return dict(_STATS)


# ------------------------------------------------------------------ 供应商清单
_CATALOG_HOSTS: Optional[frozenset[str]] = None


def _normalize_host(raw: Any) -> Optional[str]:
    """把 base_url / host 归一成可匹配形式; 占位符转后缀通配。"""
    if not isinstance(raw, str) or not raw.strip():
        return None
    s = raw.strip().lower()
    if "://" in s:
        try:
            s = (urlsplit(s).hostname or "").lower()
        except ValueError:
            return None
    s = s.split(":")[0].rstrip(".").strip("[]")
    if not s or any(c.isspace() for c in s) or "/" in s:
        return None
    # catalog 里的 <account>.snowflakecomputing.com / <region>... 这类占位符
    # 是模板而非真实主机; 转成后缀通配, 不放宽成任意域。
    if s.startswith("<") and ">" in s:
        s = s.split(">", 1)[1].lstrip(".")
        return "*." + s if s else None
    if s.startswith("*."):
        return s
    return s


def provider_hosts() -> frozenset[str]:
    """供应商主机清单 —— 由 63 个 preset 的 base_url 代码生成, 无手写副本。"""
    global _CATALOG_HOSTS
    if _CATALOG_HOSTS is not None:
        return _CATALOG_HOSTS
    out: set[str] = set()
    try:
        from .models import provider_catalog as pc
        presets = getattr(pc, "PROVIDER_BY_NAME", None) or getattr(pc, "ALL_PROVIDERS", None)
        items = presets.values() if isinstance(presets, Mapping) else (presets or ())
        for p in items:
            base = p.get("base_url", "") if isinstance(p, Mapping) else getattr(p, "base_url", "")
            h = _normalize_host(base)
            if h:
                out.add(h)
    except Exception as exc:  # 宽异常兜底 (fail-closed): 清单不可用绝不放宽, 记日志继续
        log.warning("provider catalog 不可用, 供应商白名单按空集处理: %s", exc)
    _CATALOG_HOSTS = frozenset(out)
    return _CATALOG_HOSTS


_CONFIGURED_HOSTS: Optional[frozenset[str]] = None
_CONFIGURED_LOCK = threading.Lock()


def _configured_provider_hosts() -> frozenset[str]:
    """用户配置里、且同时属于 preset 供应商清单的 base_url 主机。

    旧逻辑把任何用户可写的 ``model.base_url`` 直接当「供应商地址」恒允许,
    写一行 config.yaml 就能把攻击者域名变成精确放行的白名单 (审计 P0-8)。
    现在只采信与 63 家 preset 清单交集内的主机, 其余交回 Internet 总闸。

    缓存: ``Config()`` 会读 YAML, 绝不能在每次 connect 上重跑。
    ``invalidate_configured_hosts()`` 供配置变更后显式失效。
    """
    global _CONFIGURED_HOSTS
    if _CONFIGURED_HOSTS is not None:
        return _CONFIGURED_HOSTS
    with _CONFIGURED_LOCK:
        if _CONFIGURED_HOSTS is not None:
            return _CONFIGURED_HOSTS
    out: set[str] = set()
    try:
        from .config.loader import Config
        cfg = Config()
        for dotted in ("model.base_url", "provider.base_url", "model.api_base",
                       "provider.api_base"):
            h = _normalize_host(cfg.get(dotted, ""))
            # 用户可写配置里的 base_url 不能享有「供应商地址恒允许」待遇:
            # 只接受同时也在 63 个 preset 生成清单中的主机 (防 provider 白名单污染)。
            if h and _host_matches(h, provider_hosts()):
                out.add(h)
    except Exception as exc:  # 宽异常兜底 (fail-closed): 配置读取失败不阻断, 也不放宽
        log.debug("配置 provider host 读取失败: %s", exc)
    with _CONFIGURED_LOCK:
        _CONFIGURED_HOSTS = frozenset(out)
        return _CONFIGURED_HOSTS


def invalidate_configured_hosts() -> None:
    """配置变更后显式失效缓存 (下一次判定重算)。"""
    global _CONFIGURED_HOSTS
    with _CONFIGURED_LOCK:
        _CONFIGURED_HOSTS = None


def _host_matches(host: str, patterns: frozenset[str]) -> bool:
    for p in patterns:
        if p.startswith("*."):
            base = p[2:]
            if host == base or host.endswith("." + base):
                return True
        elif host == p:
            return True
    return False


def _is_loopback(host: str) -> bool:
    """仅真回环; 链路本地/未指定地址不再混入回环豁免 (169.254.169.254 是 IMDS)。"""
    try:
        ip = ipaddress.ip_address(host)
        return bool(ip.is_loopback)
    except ValueError:
        return host in ("localhost", "localhost.localdomain") or host.endswith(".localhost")


def _is_link_local(host: str) -> bool:
    try:
        ip = ipaddress.ip_address(host)
        return bool(ip.is_link_local or ip.is_unspecified)
    except ValueError:
        return False


# ------------------------------------------------------------------ 开关状态
def _state_path() -> Path:
    override = os.environ.get(ENV_HOME)
    home = Path(override) if override else Path.home() / APP_DIR_NAME
    return home / STATE_FILENAME


def read_state() -> dict[str, Any]:
    """读开关状态; 缺失/损坏一律按 **off** (fail-closed)。"""
    try:
        p = _state_path()
        if not p.is_file():
            return {"enabled": False, "source": "default"}
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {"enabled": False, "source": "corrupt"}
        enabled = data.get("enabled") is True
        expires = data.get("expires_at")
        if enabled and isinstance(expires, (int, float)) and expires > 0 and time.time() > expires:
            return {"enabled": False, "source": "expired", **{
                k: v for k, v in data.items() if k != "enabled"}}
        return {"enabled": bool(enabled), "source": str(data.get("source", "file")),
                "updated_at": data.get("updated_at"), "expires_at": expires,
                "reason": data.get("reason", "")}
    except Exception as exc:  # 宽异常兜底 (fail-closed): 状态不可信时闭合
        log.debug("internet 状态读取失败 (按 off): %s", exc)
        return {"enabled": False, "source": "unreadable"}


def write_state(enabled: bool, *, source: str = "cli", reason: str = "",
                ttl_seconds: float = 0.0, persist: bool = True) -> dict[str, Any]:
    """设置开关。``persist=False`` 只改当前进程 (供 --session / TUI 临时态)。"""
    state = {"enabled": bool(enabled), "source": source,
             "updated_at": time.time(),
             "expires_at": (time.time() + ttl_seconds) if ttl_seconds > 0 else None,
             "reason": reason}
    if persist:
        try:
            p = _state_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
            os.replace(tmp, p)
        except Exception as exc:  # 宽异常兜底 (fail-closed): 落盘失败必须显式报错, 不谎称已开启
            raise RuntimeError(f"Internet 开关落盘失败 (未开启): {exc}") from exc
    _apply_runtime(state)
    return state


def _apply_runtime(state: Mapping[str, Any]) -> None:
    global _RUNTIME_ENABLED, _RUNTIME_SOURCE, _RUNTIME_INITIALIZED
    # 显式 write_state 后, 运行时以这次操作为真源; 否则 _init_runtime 会用
    # 磁盘状态覆盖掉 --session 的仅进程内开启 (实测回归)。
    _RUNTIME_INITIALIZED = True
    _RUNTIME_ENABLED = state.get("enabled") is True
    _RUNTIME_SOURCE = str(state.get("source", "default"))
    # 收紧时清掉已解析 IP, 防止旧解析结果继续放行。
    if not _RUNTIME_ENABLED:
        with _RESOLVED_LOCK:
            _RESOLVED_IPS.clear()


_RUNTIME_ENABLED: bool = False
_RUNTIME_SOURCE: str = "default"
_RUNTIME_INITIALIZED = False


def _init_runtime() -> None:
    global _RUNTIME_INITIALIZED
    if _RUNTIME_INITIALIZED:
        return
    _RUNTIME_INITIALIZED = True
    st = read_state()
    env = os.environ.get(ENV_SWITCH, "").strip().lower() in ("1", "true", "on", "yes")
    # OR 语义: 状态文件与显式环境变量任一为 on 即开启; 不提供"静默关闭"后门。
    _apply_runtime({**st, "enabled": bool(st.get("enabled")) or env,
                    "source": "env" if env and not st.get("enabled") else st.get("source", "default")})


def invalidate_runtime() -> None:
    """状态文件被外部改动后显式重读 (下一次判定生效)。"""
    global _RUNTIME_INITIALIZED
    _RUNTIME_INITIALIZED = False


def is_enabled() -> bool:
    _init_runtime()
    return _RUNTIME_ENABLED


def status() -> dict[str, Any]:
    _init_runtime()
    st = read_state()
    return {
        "enabled": _RUNTIME_ENABLED,
        "source": _RUNTIME_SOURCE,
        "file_enabled": bool(st.get("enabled")),
        "env_switch": os.environ.get(ENV_SWITCH, ""),
        "state_path": str(_state_path()),
        "expires_at": st.get("expires_at"),
        "provider_host_count": len(provider_hosts()),
        "installed": _INSTALLED,
        "stats": stats(),
    }


# ------------------------------------------------------------------ 权威判定
def classify_host(host: Any) -> tuple[str, bool, str]:
    """返回 (类别, 是否允许, 原因)。类别: local | provider | internet | unknown。"""
    _init_runtime()
    if not isinstance(host, str) or not host:
        return "unknown", False, "空主机, fail-closed"
    h = host.strip().lower().rstrip(".").strip("[]")
    if _is_loopback(h):
        _bump("allowed_local")
        return "local", True, "回环 (不是外部联网)"
    if _is_link_local(h):
        if _RUNTIME_ENABLED:
            _bump("allowed_internet")
            return "internet", True, "Internet 开关已开启 (链路本地)"
        _bump("denied")
        return "internet", False, "链路本地/云元数据地址不属于回环豁免: " + (
            "Internet 未开启: 禁止对供应商以外的地址联网 "
            "(用 `tuan Internet` 或 TUI /Internet 显式开启)")
    patterns = provider_hosts() | _configured_provider_hosts()
    if _host_matches(h, patterns):
        _bump("allowed_provider")
        return "provider", True, "供应商地址 (模型调用本职路径)"
    if _RUNTIME_ENABLED:
        _bump("allowed_internet")
        return "internet", True, "Internet 开关已开启"
    _bump("denied")
    return "internet", False, (
        "Internet 未开启: 禁止对供应商以外的地址联网 "
        "(用 `tuan Internet` 或 TUI /Internet 显式开启)")


def gate_allows_host(host: Any) -> bool:
    """给 egress_proxy / plan_egress / 子进程 env 用的布尔门面。"""
    return classify_host(host)[1]


def _extra_allowlist() -> tuple[str, ...]:
    """用户显式配置的域名白名单 (Internet on 时只收窄, 不扩大)。"""
    try:
        from .sandbox.egress_allowlist import normalize_domain
        raw = os.environ.get("TUAN_INTERNET_ALLOW", "")
        out = []
        for x in raw.split(","):
            n = normalize_domain(x)
            if n:
                out.append(n)
        return tuple(out)
    except Exception:  # 宽异常兜底 (fail-closed)
        return ()


def check_connect(address: Any) -> tuple[bool, str]:
    """对一次 connect 做判定。返回 (允许, 原因)。"""
    try:
        if not isinstance(address, (tuple, list)) or len(address) < 2:
            return True, "非 (host,port) 形态 / AF_UNIX, 不属出站联网"
        host, _port = address[0], address[1]
        if not isinstance(host, str) or not host:
            return True, "非字符串主机, 由内核自行处理"
        # IP 字面量: 只有「已批准域名的近期解析结果」或回环才放行。
        try:
            ipaddress.ip_address(host)
            is_ip = True
        except ValueError:
            is_ip = False
        if is_ip:
            if _is_loopback(host):
                _bump("allowed_local")
                return True, "回环 IP"
            if _is_link_local(host):
                if _RUNTIME_ENABLED:
                    _bump("allowed_internet")
                    return True, "Internet 开关已开启 (链路本地 IP)"
                _bump("denied")
                return False, "链路本地/云元数据 IP 不属于回环豁免, Internet 未开启"
            if _RUNTIME_ENABLED:
                _bump("allowed_internet")
                return True, "Internet 开关已开启 (IP 直连)"
            with _RESOLVED_LOCK:
                now = time.time()
                entry = _RESOLVED_IPS.get(host)
                # (过期时间, 端口, 来源域名): 端口已知则严格匹配; 端口未知
                # (getaddrinfo 返回 0) 时只允许供应商常规端口, 且来源域名
                # 必须仍是当前判定为允许的地址。不再让该 IP 的任意端口搭便车。
                ok = False
                if entry and entry[0] > now:
                    exp, known_port, hostname = entry
                    port = int(_port or 0)
                    if known_port:
                        ok = port == int(known_port)
                    else:
                        kind, allowed, _why = classify_host(hostname)
                        # 只认「供应商地址」的解析结果; local (localhost 等)
                        # 类别被允许只是因为回环豁免, 不是批准过的出网目的地,
                        # 不能让它把任意外部 IP 的常规端口搭便车放行。
                        ok = bool(kind == "provider" and allowed
                                  and port in _DEFAULT_PROVIDER_PORTS)
            if ok:
                _bump("allowed_provider")
                return True, "已批准域名的近期解析结果"
            _bump("denied")
            return False, ("Internet 未开启且该 IP 无已批准域名解析记录: "
                           "禁止对供应商以外的地址联网")
        kind, allowed, reason = classify_host(host)
        if allowed and kind == "internet":
            allow = _extra_allowlist()
            if allow:
                from .sandbox.egress_allowlist import claim_matches
                if not any(claim_matches(d, host) for d in allow):
                    _bump("denied")
                    return False, "Internet 已开启但目标不在 TUAN_INTERNET_ALLOW 白名单"
        return allowed, reason
    except Exception as exc:  # 宽异常兜底 (fail-closed): 闸门自身异常必须闭合
        _bump("denied")
        return False, f"出网闸门异常 fail-closed: {type(exc).__name__}"


@contextmanager
def authorized_scope(reason: str = "") -> Iterator[None]:
    """标记「本次 connect 已由上层策略通过」—— 仅 egress_proxy 转发路径使用。

    这不是绕过开关的通用后门: 调用方必须已经过了 ``NetworkClaim`` /
    ``gate_allows_host`` 的判定, 且只能包住**一次**代理转发连接。
    """
    prev = getattr(_TLS, "authorized", False)
    _TLS.authorized = True
    _TLS.reason = reason
    try:
        yield
    finally:
        _TLS.authorized = prev


def _in_scope() -> bool:
    return getattr(_TLS, "authorized", False) is True


# ------------------------------------------------------------------ 安装钩子
def _patched_connect(self: Any, address: Any) -> Any:
    if _in_scope():
        return _ORIG_CONNECT(self, address)
    ok, reason = check_connect(address)
    if not ok:
        _audit_denial(address, reason, "connect")
        raise PermissionError(f"[tuan net-gate] {reason}")
    return _ORIG_CONNECT(self, address)


def _patched_getaddrinfo(host: Any, port: Any, *args: Any, **kwargs: Any) -> Any:
    # 只允许「域名解析」层做校验; 数字端口 / None host 直接透传。
    if isinstance(host, str) and host and not _in_scope():
        try:
            ipaddress.ip_address(host)
            is_ip = True
        except ValueError:
            is_ip = False
        if not is_ip:
            ok, reason = check_connect((host, port or 0))
            if not ok:
                _audit_denial((host, port), reason, "getaddrinfo")
                raise socket.gaierror(socket.EAI_NONAME, f"[tuan net-gate] {reason}")
    result = _ORIG_GETADDRINFO(host, port, *args, **kwargs)
    if isinstance(host, str) and not _in_scope():
        _remember_resolved(host, result)
    return result


def _remember_resolved(host: str, result: Any) -> None:
    """把已批准域名的解析 IP 记入短时集合, 供 connect(IP) 形态放行。"""
    try:
        kind, allowed, _ = classify_host(host)
        # 只记供应商域名的解析结果。local 域名的解析 IP 无需记忆:
        # 真回环由 _is_loopback 直接放行, 外部 IP 不该借 local 名义出网。
        if kind != "provider" or not allowed:
            return
        with _RESOLVED_LOCK:
            now = time.time()
            for key in [k for k, v in _RESOLVED_IPS.items() if v[0] <= now]:
                _RESOLVED_IPS.pop(key, None)
            if len(_RESOLVED_IPS) > _RESOLVED_MAX:
                for k in list(_RESOLVED_IPS)[:_RESOLVED_MAX // 4]:
                    _RESOLVED_IPS.pop(k, None)
            exp = now + _RESOLVED_TTL
            for item in result:
                sa = item[4] if isinstance(item, (tuple, list)) and len(item) > 4 else None
                if isinstance(sa, (tuple, list)) and sa and isinstance(sa[0], str):
                    port = sa[1] if len(sa) > 1 and isinstance(sa[1], int) else 0
                    _RESOLVED_IPS[sa[0]] = (exp, port, host)
    except Exception as exc:  # 宽异常兜底 (fail-closed): 记账失败不阻断, 只会更严
        log.debug("resolved-ip 记账失败: %s", exc)


def _patched_create_connection(address: Any, *args: Any, **kwargs: Any) -> Any:
    # create_connection 内部调 getaddrinfo + connect, 两个钩子已覆盖;
    # 这里只补一道「成对地址」的显式判定, 防止将来标准库改实现。
    if not _in_scope():
        ok, reason = check_connect(address)
        if not ok:
            _audit_denial(address, reason, "create_connection")
            raise PermissionError(f"[tuan net-gate] {reason}")
    return _ORIG_CREATE_CONNECTION(address, *args, **kwargs)


def _audit_denial(address: Any, reason: str, where: str) -> None:
    host: Any = ""
    try:
        host = address[0] if isinstance(address, (tuple, list)) and address else ""
        log.warning("net-gate DENY (%s) host=%s reason=%s", where, host, reason)
    except Exception:  # 宽异常兜底 (fail-closed)
        log.warning("net-gate DENY (%s): %s", where, reason)
    try:
        from .core.security_bus import SecurityEventBus
        SecurityEventBus().emit_network_blocked(
            f"net-gate:{where}:{host if isinstance(host, str) else ''}", [reason])
    except Exception:  # 宽异常兜底 (fail-closed): 审计绝不反噬闸门
        pass


def install() -> bool:
    """安装进程级出网钩子 (幂等)。返回是否已安装。"""
    global _INSTALLED, _ORIG_CONNECT, _ORIG_CREATE_CONNECTION, _ORIG_GETADDRINFO
    if _INSTALLED:
        return True
    with _INSTALL_LOCK:
        if _INSTALLED:
            return True
        _init_runtime()
        _ORIG_CONNECT = socket.socket.connect
        _ORIG_CREATE_CONNECTION = socket.create_connection
        _ORIG_GETADDRINFO = socket.getaddrinfo
        socket.socket.connect = _patched_connect  # type: ignore[method-assign]
        socket.create_connection = _patched_create_connection  # type: ignore[method-assign]
        socket.getaddrinfo = _patched_getaddrinfo  # type: ignore[method-assign]
        _INSTALLED = True
        with _STATS_LOCK:
            _STATS["installed"] = True
        # 刻意不在这里调 provider_hosts(): catalog 导入实测 ~600ms, 会直接
        # 毁掉 docs/perf-cold-start.md 的冷启动优化。清单在第一次真实
        # 出站判定时才惰性加载 (那时本来就要做网络 I/O)。
        log.debug("net-gate installed (internet=%s, source=%s)",
                  _RUNTIME_ENABLED, _RUNTIME_SOURCE)
    return True


def uninstall() -> None:
    """仅供测试/受控回退; 生产路径不调用。"""
    global _INSTALLED
    if not _INSTALLED:
        return
    with _INSTALL_LOCK:
        if not _INSTALLED:
            return
        socket.socket.connect = _ORIG_CONNECT  # type: ignore[method-assign]
        socket.create_connection = _ORIG_CREATE_CONNECTION  # type: ignore[method-assign]
        socket.getaddrinfo = _ORIG_GETADDRINFO  # type: ignore[method-assign]
        _INSTALLED = False
        with _STATS_LOCK:
            _STATS["installed"] = False


__all__ = ["install", "uninstall", "is_enabled", "status", "write_state",
           "read_state", "classify_host", "gate_allows_host", "check_connect",
           "provider_hosts", "stats", "authorized_scope", "ENV_SWITCH"]
