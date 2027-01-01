import json
import os
import shutil
import signal
import sys
import threading

# 分支专属回归隔离: tests/test_security_audit_hardening.py 来自
# security/audit-hardening 分支, 其实现 (tuan_cli/core/command_risk.py 等)
# 尚未合入 main。实现缺失时该文件的 import 会在收集阶段整体崩掉全量套件;
# 这里按真实能力条件跳过, **不是按平台/环境放宽**: 实现一旦合入,
# import 成功即自动恢复收集, 无需再改本文件。
try:
    import tuan_cli.core.command_risk  # noqa: F401
except ImportError:
    collect_ignore = ["test_security_audit_hardening.py"]
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


# ------------------------------------------------------------------ Web /api/* 鉴权 (审计 P0-03)
# Web 工作台现在要求访问令牌 (Set-Cookie 随首页下发)。大量既有测试用裸 urlopen
# 打 /api/* —— 这里装一个全局 opener: 遇 401 自动 GET 一次同源首页拿令牌 cookie
# 再重放原请求 (等价于浏览器「先开页面再调接口」的自然流程)。
# 需要断言「无令牌必须 401」的安全测试请自建 opener (build_opener()) 直接 open(),
# 不要依赖全局 urlopen。
class _TuanAuthRetryHandler(urllib.request.BaseHandler):
    """http_error_401 钩子: 先取同源首页的令牌 cookie, 再重放一次原请求。"""

    def http_error_401(self, req, fp, code, msg, hdrs):
        import io
        if getattr(req, "_tuan_auth_retried", False):
            # 重放仍 401: 读出原始响应体后用 BytesIO 重建 HTTPError,
            # 避免上层 e.read() 拿到已关闭/耗尽的空流。
            body = b""
            try:
                body = fp.read()
            except Exception:  # noqa: BLE001
                pass
            raise urllib.error.HTTPError(
                req.full_url, code, msg, hdrs, io.BytesIO(body))
        try:
            fp.close()
        except Exception:  # noqa: BLE001
            pass
        host = getattr(req, "host", "") or ""
        try:
            self.parent.open(urllib.request.Request(f"http://{host}/"))
        except Exception:  # noqa: BLE001 - 拿令牌失败就让重放仍报原错误
            pass
        req._tuan_auth_retried = True
        try:
            # 丢弃首次尝试时附带的过期 Cookie 头: cookie processor 只在请求
            # 没有 Cookie 头时才附加, 旧头不摘掉重放会继续 401。
            req.unredirected_hdrs.pop("Cookie", None)
            req.headers.pop("Cookie", None)
            return self.parent.open(req)
        except urllib.error.HTTPError as e:
            # 重放的 HTTPError (如 400) 经多层传播后 body 可能被耗尽,
            # 读出后用 BytesIO 重建, 保证调用方 e.read() 拿得到原文。
            body = b""
            try:
                body = e.read()
            except Exception:  # noqa: BLE001
                pass
            raise urllib.error.HTTPError(
                e.url, e.code, e.msg, e.headers, io.BytesIO(body)) from None


def _install_web_auth_opener() -> None:
    import http.cookiejar
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(jar), _TuanAuthRetryHandler())
    urllib.request.install_opener(opener)


_install_web_auth_opener()


# Windows 并发负载下偶发 ConnectionAborted/Reset (WinError 10053: 服务器已 accept
# 但连接被中止)。对裸 urlopen 做有限重试, 避免把环境抖动误报成测试失败。
_orig_urlopen = urllib.request.urlopen


def _urlopen_with_retry(url, *args, **kwargs):
    last: Exception | None = None
    for attempt in range(3):
        try:
            return _orig_urlopen(url, *args, **kwargs)
        except (ConnectionAbortedError, ConnectionResetError) as exc:
            last = exc
            time.sleep(0.05 * (attempt + 1))
    assert last is not None
    raise last


urllib.request.urlopen = _urlopen_with_retry  # type: ignore[assignment]

# ------------------------------------------------------------------ safe-delete 沙箱守卫
# 部分测试会真实删除文件 (prune disk / delete session / ledger 回滚 / 移动删除文件 / gh 审计清理等)。
# 在注入了 genie-safe-delete shim 且回收站不可用的环境 (典型: 本平台 Windows 沙箱) 下,
# 这些删除会抛 OSError 导致测试失败 —— 但这是环境限制, 不是项目缺陷 (正常 CI 无 shim 时全部通过)。
# 做法: 运行时探测「能否真实删除一个非临时目录下的文件」。能删 → 守卫不生效, 测试照常跑;
# 不能删 → 自动跳过下面列出的破坏性测试, 保证 `pytest` 开箱即绿且自解释。
# 探测路径故意放在项目根 (非 os.gettempdir()), 因为 shim 对临时目录下的删除直接放行、无法反映真实拦截。
_DESTRUCTIVE_TESTS = {
    "tests/test_background_shell.py::test_prune_disk_removes_finished",
    "tests/test_bench_config_session.py::test_session_delete_by_number",
    "tests/test_bench_config_session.py::test_session_delete_all_with_confirm",
    "tests/test_bench_config_session.py::test_session_delete_by_id_prefix",
    "tests/test_gh_cmd.py::test_audit_clear_removes_records",
    "tests/test_ledger.py::test_delete_then_undo_restores",
    "tests/test_modes_and_tools.py::test_move_and_delete_file",
}


def _safe_delete_blocked() -> bool:
    # shim 只在存在 session id 时激活; 无 session id 的环境 (普通 CI / 本地 venv) 直接放行
    if not (os.environ.get("CODEBUDDY_SESSION_ID") or os.environ.get("CLAUDE_SESSION_ID")):
        return False
    probe_dir = os.path.join(os.getcwd(), ".tuan_sd_probe")
    try:
        os.makedirs(probe_dir, exist_ok=True)
        probe = os.path.join(probe_dir, "x")
        with open(probe, "w") as fh:
            fh.write("")
        try:
            os.remove(probe)  # 走 shim 的回收站路径; 若 fail-closed 会抛 OSError
            return False
        except Exception:
            return True
    finally:
        try:
            shutil.rmtree(probe_dir, ignore_errors=True)
        except Exception:
            pass


_SAFE_DELETE_BLOCKED = _safe_delete_blocked()


def pytest_collection_modifyitems(config, items):
    if not _SAFE_DELETE_BLOCKED:
        return
    skip = pytest.mark.skip(
        reason="safe-delete fail-closed sandbox: 真实删除被拦截 (环境限制, 非项目缺陷); "
               "正常 CI 无 shim 时此测试运行通过"
    )
    for item in items:
        if any(item.nodeid.endswith(t) for t in _DESTRUCTIVE_TESTS):
            item.add_marker(skip)


# ------------------------------------------------------------------ 进程级超时保护
# 如果操作系统支持 SIGALRM (POSIX), 注册一个全局看门狗防止单个测试无限挂起。
# Windows 不支持 SIGALRM, 依赖 pytest-timeout 的 thread 方法作为后备。
_GLOBAL_TIMEOUT = int(os.environ.get("PYTEST_GLOBAL_TIMEOUT", "1200"))
if hasattr(signal, "SIGALRM"):
    def _global_watchdog(signum, frame):
        pytest.exit(
            f"[FATAL] 全局超时 ({_GLOBAL_TIMEOUT}s) 触发, 强制退出 pytest。\n"
            "可能存在挂起的测试。请检查: pytest --timeout=120 --timeout-method=process",
            returncode=1,
        )
    signal.signal(signal.SIGALRM, _global_watchdog)
    signal.alarm(_GLOBAL_TIMEOUT)

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(session, exitstatus):
        """测试会话结束时取消全局超时闹钟。"""
        signal.alarm(0)

# ------------------------------------------------------------------ 依赖健康检查
# 注意区分两类依赖, 不要混为一谈:
#
# (1) rich —— **运行时核心依赖**, 唯一真·必需项 (ui/repl.py 模块级导入)。
#     缺了 `tuan` 入口直接起不来, 因此缺失必须硬失败。
#
# (2) httpx / pyyaml / openai —— **仅测试代码需要**, 不是运行时的东西。
#     运行期它们已被 tuan_cli 内部的零依赖实现替代:
#         httpx  -> tuan_cli._http          (stdlib socket/ssl)
#         pyyaml -> tuan_cli._yaml          (stdlib 子集解析器)
#         openai -> tuan_cli._openai_sdk    (stdlib 传输 + SSE)
#     测试里 import 它们是为了拿「真实第三方 SDK」当回归基准 (对照验证 shim),
#     或为了走「装了增强项」的路径。所以它们属于 dev extra, 不属于安装包本身。
#
# 历史上这里曾把 httpx/yaml 和 rich 并列要求, 而它们又没写进 pyproject 的核心
# 依赖 —— 等于文档说「可选」、测试又说「必需」, 是典型的双向误导。现在按真实
# 归属拆开, 提示语也指向正确的安装方式。
_missing_runtime, _missing_dev = [], []
for _mod in ("rich",):
    try:
        __import__(_mod)
    except (ImportError, TypeError):
        _missing_runtime.append(_mod)
for _mod in ("yaml", "httpx", "openai"):
    try:
        __import__(_mod)
    except (ImportError, TypeError):
        _missing_dev.append(_mod)
if _missing_runtime:
    pytest.exit(
        f"缺少运行时核心依赖: {', '.join(_missing_runtime)}\n"
        "请执行: pip install -e .\n",
        returncode=1,
    )
if _missing_dev:
    pytest.exit(
        f"缺少测试对照依赖: {', '.join(_missing_dev)} (仅测试需要, 运行时不需要)\n"
        "测试代码用真实第三方 SDK 作为自研 shim 的回归基准, 请执行:\n"
        "    pip install -e \".[dev]\"\n",
        returncode=1,
    )

from tuan_cli.core.ipc_client import close_all_managers


@pytest.fixture(autouse=True)
def _cleanup_ipc_managers():
    """每个测试后关闭所有长驻外部引擎进程, 避免跨测试 IPC 句柄泄漏 (Windows 敏感)。"""
    yield
    try:
        close_all_managers()
    except Exception:  # noqa: BLE001
        pass


@pytest.fixture(autouse=True)
def _refresh_global_alarm():
    """每个测试开始时刷新全局超时闹钟, 防止前一个测试的残留 alarm 干扰当前测试。"""
    if hasattr(signal, "SIGALRM"):
        signal.alarm(_GLOBAL_TIMEOUT)
    yield
    if hasattr(signal, "SIGALRM"):
        signal.alarm(_GLOBAL_TIMEOUT)  # 刷新为下一次测试重置


@pytest.fixture()
def tuan_home(tmp_path, monkeypatch):
    """每个测试使用独立的 TUAN_HOME, 不污染真实用户目录。"""
    home = tmp_path / ".tuan"
    monkeypatch.setenv("TUAN_HOME", str(home))
    yield home


@pytest.fixture(autouse=True)
def _isolated_environ(tmp_path, monkeypatch):
    """全局环境隔离: 让本机测试与 CI 行为一致。

    - TUAN_HOME 默认指向临时目录: config.loader 的 load_dotenv 不再读取真实
      用户目录下的 ~/.tuan/.env, 本机凭据不会泄漏进测试进程;
    - 清空所有 *API_KEY* 变量: 路由/供应商可用性只由各测试显式注入决定;
    - 清理可能泄漏的测试专用环境变量;
    - monkeypatch teardown 自动还原, 测试中途被灌进 os.environ 的变量一并回滚。
    需要特定变量的测试用 monkeypatch.setenv 自行覆盖即可。
    """
    monkeypatch.setenv("TUAN_HOME", str(tmp_path / ".tuan"))
    for key in [k for k in os.environ if "API_KEY" in k.upper()]:
        monkeypatch.delenv(key, raising=False)
    # Clean up test-specific env vars that might leak between tests
    for key in ("HOOK_AUDIT_LOG", "TUAN_MODE", "TUAN_WORKSPACE"):
        monkeypatch.delenv(key, raising=False)
    yield


@pytest.fixture(autouse=True)
def _reset_i18n_language():
    """每个测试前把 i18n 语言重置回默认 zh-CN。

    解释: i18n 的 `_current` 是模块级全局。全量测试按字母序运行, 前面某个用例
    会调用 set_language('en')/ensure_language 而不再还原, 泄漏到后面依赖中文文案
    的用例 (如 /resume 的「已恢复会话」、banner「Welcome to 青小团 CLI!」)。
    隔离运行时这些用例各自通过, 全量却失败 —— 故需在此兜底复位, 保证确定性。
    """
    from tuan_cli.i18n import _current, DEFAULT_LANGUAGE
    if _current != DEFAULT_LANGUAGE:
        from tuan_cli.i18n import set_language
        set_language(DEFAULT_LANGUAGE)
    yield


@pytest.fixture(autouse=True)
def _restore_ui_singleton():
    """每个测试后把 `_ui_singleton._ui` 还原为测试前的值。

    解释: QxtTUI 构造 / `set_ready` 会调用 `attach_ui()`, 把全局
    `_ui_singleton._ui` 替换为 `TuiUI` (走 TUI 日志区而非 stdout)。
    若不还原, 后续 CLI 测试 (如 test_slash_gaps) 的 `ui.info` 会被导向
    TUI 日志区, capsys 捕获为空、断言失败。任何 TUI 测试文件都可能触发
    此副作用, 故在全局 conftest 兜底恢复, 保证测试互不污染。
    """
    from tuan_cli.cli import _ui_singleton
    before = _ui_singleton._ui
    yield
    _ui_singleton._ui = before


@pytest.fixture(autouse=True)
def _reset_global_security_state():
    """每个测试后重置安全告警/标语映射/会话注册的进程级状态 (测试隔离)。

    SecurityAlerter 全局单例、slogans mapping 的分发日志/owner 桶、
    hooks.triggers 的会话注册表都是进程级状态 —— 前序测试的残留会让
    后续测试读到旧会话的 hooks/日志 (实测: 告警路由、底栏文案、会话
    注册冲突的顺序依赖失败)。每个测试后重置, 保证确定性。
    """
    yield
    try:
        from tuan_cli.core import security_alert
        security_alert._global_alerter = None
        security_alert._NOTIFY_LAST_START = 0.0
    except Exception:  # noqa: BLE001
        pass
    try:
        from tuan_cli.ui.slogans import mapping
        mapping.reset_dispatch_log()
        mapping.reset_runtime_counters(include_dispatch_log=True)
    except Exception:  # noqa: BLE001
        pass
    try:
        from tuan_cli.hooks import triggers
        with triggers._SESSION_LOCK:
            triggers._SESSIONS.clear()
            triggers._SESSION_REJECTIONS = 0
            triggers._SESSION_CONFLICTS = 0
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------------------
# 共享: 本地 OpenAI 兼容 mock 端点 (供模型/CLI/worker 端到端测试复用)
# ---------------------------------------------------------------------------


class MockOpenAIServer:
    """极简 OpenAI 兼容端点: 按脚本逐次返回, 记录收到的请求。

    脚本元素是「assistant 消息规格」: {"content": ..., "tool_calls": [...], "finish_reason": ...}。
    服务端根据请求里的 stream 标志自动序列化为 JSON 或 SSE —— 与真实端点行为一致,
    避免「请求流式却收到 JSON」导致的解析空结果。
    """

    def __init__(self, script):
        self.script = list(script)
        self.requests: list[dict] = []
        self._lock = threading.Lock()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler_cls())
        self.port = self._server.server_address[1]
        self.thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def _handler_cls(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # 静默
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length)
                req = json.loads(body)
                with server._lock:
                    server.requests.append(req)
                stream = bool(req.get("stream"))
                with server._lock:
                    if not server.script:
                        self.send_response(500)
                        self.end_headers()
                        self.wfile.write(b'{"error":"script exhausted"}')
                        return
                    spec = server.script.pop(0)
                if stream:
                    self._send_sse(_spec_to_chunks(spec))
                else:
                    self._send_json(_spec_to_payload(spec))

            def _send_json(self, payload):
                data = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _send_sse(self, chunks):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                for chunk in chunks:
                    line = json.dumps(chunk, ensure_ascii=False)
                    self.wfile.write(f"data: {line}\n\n".encode("utf-8"))
                    self.wfile.flush()
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()

        return Handler

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture()
def mock_server():
    servers = []

    def factory(script):
        s = MockOpenAIServer(script).start()
        servers.append(s)
        return s

    yield factory
    for s in servers:
        s.stop()


def _chat_payload(content="", tool_calls=None, finish="stop", usage=None):
    msg = {"role": "assistant", "content": content}
    if tool_calls:
        msg["tool_calls"] = tool_calls
    return {
        "id": "chatcmpl-mock",
        "object": "chat.completion",
        "created": 0,
        "model": "mock",
        "choices": [{"index": 0, "message": msg, "finish_reason": finish}],
        "usage": usage or {"prompt_tokens": 10, "completion_tokens": 5,
                           "prompt_cache_hit_tokens": 4, "prompt_cache_miss_tokens": 6},
    }


def _spec_to_payload(spec):
    """assistant 消息规格 → 非流式 JSON 响应。"""
    return _chat_payload(
        content=spec.get("content", ""),
        tool_calls=spec.get("tool_calls"),
        finish=spec.get("finish_reason", "stop"),
        usage=spec.get("usage"),
    )


def _spec_to_chunks(spec):
    """assistant 消息规格 → SSE chunk 序列 (工具调用分片累积, 内容逐字)。"""
    chunks = []
    tool_calls = spec.get("tool_calls") or []
    if tool_calls:
        for tc in tool_calls:
            fn = tc["function"]
            chunks.append({"id": "c1", "object": "chat.completion.chunk", "choices": [
                {"index": 0, "delta": {"tool_calls": [
                    {"index": 0, "id": tc.get("id", "call_1"), "type": "function",
                     "function": {"name": fn["name"], "arguments": ""}}]},
                 "finish_reason": None}]})
            args = fn.get("arguments", "")
            # 把 arguments 切成两半, 验证流式累积
            mid = max(1, len(args) // 2)
            for piece in (args[:mid], args[mid:]):
                if not piece:
                    continue
                chunks.append({"id": "c1", "object": "chat.completion.chunk", "choices": [
                    {"index": 0, "delta": {"tool_calls": [
                        {"index": 0, "function": {"arguments": piece}}]},
                     "finish_reason": None}]})
        chunks.append({"id": "c1", "object": "chat.completion.chunk", "choices": [
            {"index": 0, "delta": {}, "finish_reason": spec.get("finish_reason", "tool_calls")}]})
    else:
        content = spec.get("content", "")
        for piece in (content[:1], content[1:]):
            if not piece:
                continue
            chunks.append({"id": "c1", "object": "chat.completion.chunk", "choices": [
                {"index": 0, "delta": {"content": piece}, "finish_reason": None}]})
        chunks.append({"id": "c1", "object": "chat.completion.chunk", "choices": [
            {"index": 0, "delta": {}, "finish_reason": spec.get("finish_reason", "stop")}]})
    return chunks


def _tool_call(name, arguments, cid="call_1"):
    return {"id": cid, "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)}}


# ------------------------------------------------------------------ CWD 稳定性
# 大量测试用相对路径读源码 (``Path("tuan_cli/app.py")``)。若同 worker 里某个测试
# 或被测命令把 CWD 切走且未还原 (xdist 复用进程), 后续测试会 FileNotFoundError。
# 统一把每个测试的 CWD 钉到仓库根; 需要临时目录的测试用 monkeypatch.chdir 覆盖。
_REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _pin_cwd_to_repo_root():
    old = os.getcwd()
    try:
        os.chdir(_REPO_ROOT)
    except OSError:
        pass
    try:
        yield
    finally:
        try:
            os.chdir(old)
        except OSError:
            pass


# ------------------------------------------------------------------ Internet 总闸: 既有内层测试的显式豁免
# 本轮新增的`net_gate` 是**最外层**边界: 出厂 OFF 时, plan_egress /
# egress_proxy / SandboxManager 会先于原有的 claim 强绑定逻辑拒绝出网。
# 下面这些文件验证的是**内层** claim / env / 代理逻辑, 不是总闸本身;
# 让它们显式处在 "用户已用 `tuan Internet` 开启" 的姿态, 才能继续测原本的
# 契约。总闸关闭时的行为由 tests/test_internet_gate.py 与
# tests/test_security_setup.py 单独覆盖, 不在此豁免范围内。
# 这是白名单式豁免 (只列文件名), 不是全局放宽: 任何新测试默认仍处在 OFF。
_EGRESS_INNER_TEST_FILES = frozenset({
    "test_b2_boundaries.py", "test_b2_egress_strict.py",
    "test_b2s_egress_uniform.py", "test_b2se_background_side_door.py",
    "test_b2su_write_boundary.py", "test_sandbox_system.py",
    "test_egress_matrix_guard.py",
})


@pytest.fixture(autouse=True)
def _internet_on_for_egress_inner_tests(request):
    fname = Path(str(getattr(request.node, "fspath", ""))).name
    if fname not in _EGRESS_INNER_TEST_FILES:
        yield
        return
    from tuan_cli import net_gate as _ng
    saved = (_ng._RUNTIME_ENABLED, _ng._RUNTIME_SOURCE, _ng._RUNTIME_INITIALIZED)
    _ng._RUNTIME_INITIALIZED = True
    _ng._RUNTIME_ENABLED = True
    _ng._RUNTIME_SOURCE = "test-explicit-internet-on"
    try:
        yield
    finally:
        (_ng._RUNTIME_ENABLED, _ng._RUNTIME_SOURCE,
         _ng._RUNTIME_INITIALIZED) = saved
