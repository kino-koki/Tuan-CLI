"""工具执行引擎 —— 从 Agent 拆出的独立组件。

职责:
- 批量工具调用的分批策略 (只读并行 + 写串行)
- 单工具串行执行 + 超时控制
- 只读工具并发执行 (ThreadPoolExecutor)
- 工具结果 → 消息的转换

拆出原因:
- Agent 723 行中约 200 行是工具执行逻辑, 职责边界与 Agent 主循环混杂
- DevLoop、Swarm Worker、Nudge 等调用方也需要工具执行, 共享同一实现避免重复
- 并行策略 (只读白名单 + 写串行) 是独立的调度决策, 与 ReAct 循环解耦
"""
from __future__ import annotations

import logging
import time as _time
from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError as FutureTimeout
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Set

if TYPE_CHECKING:
    from ..tools.base import ToolContext

log = logging.getLogger(__name__)


# ================================================================ MCP 安全守卫

def _is_mcp_dangerous(tool_name: str, fn_args: str) -> bool:
    """检查 MCP 工具参数是否含危险操作 (红线扫描层)。

    MCP server 不可信: 对参数的**所有**文本字段递归送 safety_engine 做红线检测,
    不依赖工具名是否含危险关键词 —— 与 ``SecurityGate.decide_mcp_tool`` 的覆盖
    完全一致, 保证"有无 gate 的兜底路径给出相同安全保证" (此前的关键词+白名单字段
    子集会让非关键词命名的恶意 MCP 工具漏过)。

    提示词注入是另一威胁类 (指令覆盖/角色劫持), 由
    ``tools/mcp/security.MCPSecurityGuard.scan_tool_params`` 承担, 与本函数互补。
    """
    if not tool_name.startswith('mcp__'):
        return False
    args = _parse_args(fn_args)
    try:
        from ..ext.safety_engine import is_redline as _engine_is_redline
        for text in _iter_text_values(args):
            if (text or "").strip() and _engine_is_redline(text):
                return True
    except Exception as exc:  # noqa: BLE001
        # 安全判定路径一律 fail-closed: 红线扫描器不可用/扫描抛错时, 无法证明参数
        # 安全, 因此按「危险」处理并拒绝执行。这与主干 shell 守卫
        # (shell.py::_pre_exec_guard) 的「闸门异常→DENY」语义保持一致。
        # 此前的 fail-open(吞异常后 return False)会让安全扫描崩溃时静默放行所有
        # MCP 工具参数, 与「安全优先」定位冲突。
        log.error(
            "_is_mcp_dangerous(): 红线扫描异常, fail-closed 按危险处理并拒绝: %s", exc
        )
        return True
    return False


# ================================================================ 参数/文本工具

def _parse_args(fn_args: Any) -> dict[str, Any]:
    """把工具参数统一成 dict (支持 JSON 字符串 / dict 直传)。"""
    if isinstance(fn_args, dict):
        return fn_args
    if isinstance(fn_args, str):
        s = fn_args.strip()
        if s[:1] in ("{", "["):
            try:
                import json as _json
                parsed = _json.loads(s)
                return parsed if isinstance(parsed, dict) else {}
            except Exception as exc:  # noqa: BLE001
                log.debug("_parse_args(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
                return {}
    return {}


def _iter_text_values(obj: Any) -> Any:
    """递归收集对象中的字符串值 (命令/脚本/代码等可执行文本字段)。"""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _iter_text_values(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _iter_text_values(v)


def _fail_closed_denied(label: str, exc: BaseException,
                        what: str = "安全判据") -> tuple[str, list[str]]:
    """判据不可用时的统一拒绝载荷: 无法证明安全, 就不放行。

    所有 fail-closed 拒绝共用同一 reasons 前缀 ``fail_closed:``, 便于审计检索、
    独立 review 与独立回滚, 不再把异常悄悄降级成「按无风险继续」。
    """
    log.error("%s不可用, fail-closed 拒绝 (%s): %s", what, label, exc)
    return ("[安全拦截] %s不可用, 安全降级拒绝: %s" % (what, label),
            ["fail_closed:" + label])


def _redline_in(text: str) -> bool:
    """文本是否命中红线 (懒导入, 避免顶层重依赖)。

    **fail-closed**: 红线引擎不可用/抛错时无法证明文本不含致命操作,
    按「命中红线」处理并拒绝。旧实现 ``return False`` 会让扫描器报错时
    静默放行所有写入内容与工具参数 —— 与 ``_is_mcp_dangerous`` 同类的
    「异常即放行」洞, 攻击者无需构造 payload, 只要让判据报错即可。
    """
    try:
        from ..ext.safety_engine import is_redline as _is_redline
        return bool(text) and _is_redline(text)
    except Exception as exc:  # noqa: BLE001
        log.error("_redline_in(): 红线扫描异常, fail-closed 按红线处理: %s", exc)
        return True


# ================================================================ 常量

# 只读工具白名单: 仅用于非注册表工具 (如 MCP) 的并行判定回退。
# 注册表内工具一律以各自的 read_only 标志为准 (见 _is_readonly_tool)。
PARALLEL_SAFE_TOOLS: set[str] = {
    "read_file", "search_files", "glob", "list_dir",
    "git_status", "web_fetch", "web_search",
    "memory_search", "skill_list", "pipeline_list_tools",
    "codebase_map", "find_symbol", "find_references",
}

# 单个工具执行超时 (秒); 0 表示不限超时
DEFAULT_TOOL_TIMEOUT: float = 120.0

# 并行执行最大线程数
MAX_PARALLEL_WORKERS: int = 4

# 工具级别速率限制: 每个工具名 → (最大调用次数, 时间窗口秒)
# 注意: 必须使用注册表中的真实工具名, 否则限制对实际工具不生效。
TOOL_RATE_LIMITS: dict[str, tuple[int, float]] = {
    "write_file": (30, 60.0),      # 1 分钟内最多 30 次写文件
    "edit_file": (60, 60.0),       # 1 分钟内最多 60 次编辑
    # run_shell: 快模型连续跑命令是常态 (每条 1~3s, 一分钟能跑 20-60 条),
    # 旧的 15/60s 会频繁打断模型工作流。提到 120/min 作为风暴兜底;
    # 真正的危险操作另有 安全引擎 + 写操作风暴检测(_check_write_storm) 把关。
    "run_shell": (120, 60.0),
    "web_fetch": (60, 60.0),       # 1 分钟内最多 60 次 fetch
    "web_search": (40, 60.0),      # 1 分钟内最多 40 次搜索
}


# ================================================================ 执行器


class _ToolRateLimiter:
    """工具级别速率限制器: 滑动窗口计数。"""

    def __init__(self, limits: Optional[dict[str, tuple[int, float]]] = None) -> None:
        self._limits = dict(limits or TOOL_RATE_LIMITS)
        self._counts: dict[str, list[float]] = {}  # tool_name → [timestamps]

    def check(self, tool_name: str,
              overrides: Optional[dict[str, Any]] = None) -> Optional[str]:
        """检查工具是否超过速率限制。返回 None=允许, 字符串=拒绝原因。

        overrides: ``tools.rate_limits`` 配置段, 支持按工具覆盖:
          - ``{"run_shell": 0}``            → 0 = **不限速**
          - ``{"run_shell": [60, 60.0]}``   → 60 次 / 60s
          - ``{"run_shell": {"max": 60, "window": 30}}``
        """
        limits = dict(self._limits)
        if overrides:
            for k, v in overrides.items():
                try:
                    if isinstance(v, (int, float)):
                        limits[k] = (int(v), 60.0) if float(v) > 0 else (0, 0.0)
                    elif isinstance(v, (list, tuple)) and len(v) >= 2:
                        limits[k] = (int(v[0]), float(v[1]))
                    elif isinstance(v, dict):
                        limits[k] = (int(v.get("max", 0)), float(v.get("window", 60.0)))
                except (TypeError, ValueError):
                    continue
        if tool_name not in limits:
            return None
        max_calls, window = limits[tool_name]
        if max_calls <= 0:
            return None                      # 显式关闭限速
        now = _time.monotonic()
        # 清理过期记录
        if tool_name in self._counts:
            self._counts[tool_name] = [
                t for t in self._counts[tool_name] if now - t < window
            ]
        else:
            self._counts[tool_name] = []
        # 检查限制
        if len(self._counts[tool_name]) >= max_calls:
            return f"工具 {tool_name} 速率限制: {window:.0f}s 内最多 {max_calls} 次调用"
        self._counts[tool_name].append(now)
        return None

    def reset(self, tool_name: Optional[str] = None) -> None:
        """重置速率限制计数。"""
        if tool_name:
            self._counts.pop(tool_name, None)
        else:
            self._counts.clear()


# ================================================================ 写操作风暴检测 (E5)

# 写操作工具名集合
_WRITE_TOOLS = frozenset({"write_file", "edit_file", "str_replace"})
_DELETE_TOOLS = frozenset({"run_shell"})  # shell 命令可能含 rm/del 等删除操作

# 风暴检测阈值
_STORM_WINDOW_SECONDS = 60.0      # 滑动窗口: 60 秒
_STORM_WRITE_THRESHOLD = 20       # 窗口内写操作次数阈值
_STORM_DELETE_THRESHOLD = 10      # 窗口内删除操作次数阈值 (需额外确认)
_STORM_UNIQUE_FILES_THRESHOLD = 15  # 窗口内不同文件数阈值 (防批量改写)


class _WriteStormDetector:
    """写操作风暴检测器: 单会话内高频率写/删除触发节流与告警。

    用途: 防止 Agent 误入循环导致批量文件损坏。
    实现: 滑动窗口记录写操作时间戳, 超过阈值时返回拦截信号。
    """

    def __init__(self) -> None:
        self._write_timestamps: list[float] = []
        self._delete_timestamps: list[float] = []
        self._write_events: list[tuple] = []      # (monotonic_ts, file_path)
        self._written_files: dict[str, int] = {}  # 窗口内 file_path -> count
        self._alerted = False  # 避免窗口内重复告警
        self._alerted_at = 0.0

    def record_write(self, file_path: str) -> Optional[str]:
        """记录一次写操作, 返回拦截消息 (None=允许)。"""
        now = _time.monotonic()
        self._write_timestamps.append(now)
        self._write_events.append((now, file_path))
        cutoff = now - _STORM_WINDOW_SECONDS
        # 修复: 唯一文件数此前按「整个会话累计」统计, 一旦改过 15 个不同文件
        # 就会永久告警且 reset() 之前不可恢复 —— 与 60 秒滑动窗口的语义矛盾。
        # 现在文件维度与次数维度共用同一窗口。
        self._write_timestamps = [t for t in self._write_timestamps if t >= cutoff]
        self._write_events = [(t, p) for t, p in self._write_events if t >= cutoff]
        self._written_files = {}
        for _t, _p in self._write_events:
            self._written_files[_p] = self._written_files.get(_p, 0) + 1
        # 告警态也随窗口过期复位, 避免风暴过后永久处于抑制分支
        if self._alerted and now - self._alerted_at > _STORM_WINDOW_SECONDS:
            self._alerted = False

        if len(self._write_timestamps) >= _STORM_WRITE_THRESHOLD:
            if not self._alerted:
                self._alerted = True
                self._alerted_at = now
                return (
                    f"[写操作风暴检测] {_STORM_WINDOW_SECONDS:.0f} 秒内写操作达 "
                    f"{len(self._write_timestamps)} 次 (阈值 {_STORM_WRITE_THRESHOLD}), "
                    f"可能误入循环。建议检查当前任务。"
                )
            return "[写操作风暴] 继续写操作, 请确认不会批量损坏文件。"
        unique_count = len([f for f, c in self._written_files.items() if c > 0])
        if unique_count >= _STORM_UNIQUE_FILES_THRESHOLD:
            return (
                f"[写操作风暴检测] {_STORM_WINDOW_SECONDS:.0f} 秒内已修改 "
                f"{unique_count} 个不同文件 (阈值 {_STORM_UNIQUE_FILES_THRESHOLD}), "
                f"可能批量改写超出预期。"
            )
        return None

    def record_delete(self, command: str) -> Optional[str]:
        """记录一次可能的删除操作 (shell 命令), 返回拦截消息 (None=允许)。

        仅对明显含删除意图的命令触发。
        """
        # 简单关键词检测: rm / del / rmdir / erase / format / mkfs
        import re as _re
        if not _re.search(r'\b(rm|del|rmdir|erase|format|mkfs|shred)\b', command, _re.IGNORECASE):
            return None
        now = _time.monotonic()
        self._delete_timestamps.append(now)
        cutoff = now - _STORM_WINDOW_SECONDS
        self._delete_timestamps = [t for t in self._delete_timestamps if t >= cutoff]
        if len(self._delete_timestamps) >= _STORM_DELETE_THRESHOLD:
            return (
                f"[删除风暴检测] {len(self._delete_timestamps)} 秒内删除命令达 "
                f"{len(self._delete_timestamps)} 次 (阈值 {_STORM_DELETE_THRESHOLD}), "
                f"可能误入删除循环。已暂停执行。"
            )
        return None

    def reset(self) -> None:
        """重置风暴检测状态 (新会话开始时调用)。"""
        self._write_timestamps.clear()
        self._delete_timestamps.clear()
        self._write_events.clear()
        self._written_files.clear()
        self._alerted = False
        self._alerted_at = 0.0


class ToolExecutor:
    """批量工具调用执行器: 只读并行 + 写串行 + 超时控制 + 速率限制 + diff hook。

    用法::

        executor = ToolExecutor(
            registry=kernel.require("tool_registry"),
            session_append=agent._session_append,
            tool_content_fn=agent._tool_content,
        )
        executor.execute_batch(tool_calls, exclude_tools, ctx, ...)
    """

    def __init__(
        self,
        registry: Any,
        messages: Optional[list[dict[str, Any]]] = None,
        session_append: Optional[Callable[..., None]] = None,
        tool_content_fn: Optional[Callable[[Any], Any]] = None,
        vision_ctx_fn: Optional[Callable[[], tuple]] = None,
        timeout: float = DEFAULT_TOOL_TIMEOUT,
        max_workers: int = MAX_PARALLEL_WORKERS,
        telemetry: Any = None,
        trace_id: str = "",
        on_write: Optional[Callable[[str, str], None]] = None,
        max_result_chars: int = 8000,
    ) -> None:
        self.registry = registry
        self.messages = messages  # Agent 的消息列表 (tool 结果写入此列表)
        self._session_append = session_append or (lambda *a, **kw: None)
        self._tool_content_fn = tool_content_fn or (lambda x: x)
        # Token 节流: 单个工具结果注入上下文的最大字符数 (大文件/长日志截断兜底)
        self.MAX_TOOL_RESULT_CHARS = max_result_chars
        # 视觉上下文: 返回 (vision_capable, provider), 工具结果带图片时用
        self._vision_ctx_fn = vision_ctx_fn or (lambda: (False, "openai"))
        # B3: 可选执行通道 (只读并行策略用)，schema 从 registry 解析
        from tuan_cli.arch.execution import ToolPipeline
        self.pipeline = ToolPipeline(
            bus=getattr(registry, "bus", None),
            schema_resolver=self._resolve_tool_schema,
        )
        self.timeout = timeout
        self.max_workers = max_workers
        self._telemetry = telemetry
        self._trace_id = trace_id
        # 写工具 hook: on_write(file_path, diff_text) → TUI 可挂载用于显示 diff
        self._on_write = on_write
        # 工具速率限制器
        self._rate_limiter = _ToolRateLimiter()
        # 系统级沙箱统一入口 (懒构建; False=不可用)
        self._sandbox: Any = None
        self._kernel_cache: Any = None
        # E5: 写操作风暴检测器
        self._write_storm = _WriteStormDetector()
        # v62: 执行决策闸门 (姿态预算 / 能力租约 / 委托链 / 彩排 / 决策证明包)
        # 懒构建: 只有第一次工具调用才实例化, 不改变冷启动链与既有构造签名。
        self._execution_gate: Any = None
        # v88: 多级闸门裁决序列账 (security -> execution -> dispatch)
        from .adjudication_ledger import AdjudicationLedger
        self.adjudication = AdjudicationLedger()

    # ------------------------------------------------------------ v62 执行决策闸门

    def _execution_gate_obj(self, ctx: Any) -> Any:
        """惰性取得会话级闸门; 构造失败按 guard_unwired 失血 fail-closed 拒绝。"""
        if self._execution_gate is not None:
            return self._execution_gate
        try:
            from .execution_gate import ExecutionGate
            sid = getattr(ctx, "session_id", "")
            ws = getattr(ctx, "workspace", "")
            self._execution_gate = ExecutionGate(
                sid if isinstance(sid, str) and sid else "default-session",
                workspace=ws if isinstance(ws, str) else "",
            )
            # 阶段违规喂回姿态预算 (传感器 -> 制动器), 不改主链控制流
            self.adjudication.bleed_sink = self._execution_gate.observe_bleed
            # v89: 把执行器侧账本登记进跨链纪元注册表 (只读 head/count)
            self._execution_gate.ledgers.register(
                "adjudication",
                lambda: str(self.adjudication.verify().digest),
                lambda: len(self.adjudication.chain),
                instance=lambda: str(id(self.adjudication)),
                lock=self.adjudication.lock)
        except Exception as exc:  # noqa: BLE001 - 闸门不可用是安全事件, 记日志
            log.error("ToolExecutor: 执行决策闸门构造失败: %s", exc)
            self._execution_gate = False
        return self._execution_gate

    def _adjudication_note(self, fn_name: str, stage: str,
                           allowed: bool, *, reason: str = "") -> None:
        """v88: 登记一级裁决; 证据层异常不阻断主链。"""
        try:
            self.adjudication.note(fn_name, stage, allowed, reason=reason)
        except Exception as exc:  # noqa: BLE001
            log.warning("ToolExecutor: 裁决账登记失败: %s", exc)

    def _argument_binding_check(self, fn_name: str, fn_args: Any
                                ) -> tuple[bool, str]:
        """v89: 裁决实参 vs 真实 dispatch 实参, 漂移即 fail-closed 拒绝。"""
        gate = self._execution_gate
        if gate is None or gate is False:
            return True, "[裁决实参绑定不可用] fail-closed 拒绝"
        try:
            denied, msg = gate.check_argument_binding(fn_name, fn_args)
            return bool(denied), str(msg)
        except Exception as exc:  # noqa: BLE001 - 绑定层异常一律拒绝
            log.warning("ToolExecutor: 实参绑定检查异常: %s", exc)
            return True, "[裁决实参绑定异常] fail-closed 拒绝"

    def _execution_gate_check(self, fn_name: str, fn_args: Any, ctx: Any) -> Any:
        """返回 ``(denied, message)``; 与 _security_gate_check 同形, 接在其后。"""
        gate = self._execution_gate_obj(ctx)
        if gate is False:
            return True, "[执行闸门不可用] fail-closed 拒绝 (guard_unwired)"
        try:
            d = gate.before_tool(fn_name, fn_args, ctx)
        except Exception as exc:  # noqa: BLE001 - 闸门异常一律拒绝
            return True, f"[执行闸门异常] fail-closed 拒绝: {type(exc).__name__}"
        if d.allowed:
            return False, ""
        hint = " (需重新确认/续租)" if d.renewal_required else ""
        return True, f"[执行决策闸门拦截] {d.reason}{hint}"

    def _execution_gate_after(self, fn_name: str, result: Any) -> None:
        gate = self._execution_gate
        if gate is None or gate is False:
            return
        try:
            gate.after_tool(fn_name, result)
        except Exception as exc:  # noqa: BLE001 - 证据层异常不阻断主流程
            log.warning("ToolExecutor: 执行回执失败: %s", exc)

    def _resolve_tool_schema(self, tool_name: str) -> Optional[dict[str, Any]]:
        """从 registry 取工具 schema (供 hook updatedInput 校验)。"""
        try:
            tool = self.registry.get(tool_name) if hasattr(self.registry, "get") else None
            if tool is None:
                return None
            params = getattr(tool, "parameters", None) or getattr(tool, "input_schema", None)
            if isinstance(params, dict):
                return params
        except Exception as exc:
            log.warning("ToolExecutor._resolve_tool_schema(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
        return None

    # -------------------------------------------------------- 批量执行

    def _is_readonly_tool(self, fn_name: str) -> bool:
        """判断工具是否只读、可并行执行。

        优先依据注册表中工具的 ``read_only`` 标志（权威来源），
        避免硬编码工具名列表与注册表漂移导致并行策略失效。
        MCP 等非注册表工具回退到静态白名单。
        """
        registry_get = getattr(self.registry, "get", None)
        if registry_get is not None:
            tool = registry_get(fn_name)
            if tool is not None:
                return bool(getattr(tool, "read_only", False))
        return fn_name in PARALLEL_SAFE_TOOLS

    # -------------------------------------------------------- 统一安全闸门

    @staticmethod
    def _shell_deny_msg(cmd: str, reasons: list) -> str:
        """构造 run_shell 硬拦截消息, 并附上命令感知的安全替代建议。

        被硬红线拦下时, 模型只看到"禁止执行"无法自校正; 附上安全替代
        (rm -rf → 回收站, git push --force → --force-with-lease 等) 让模型
        换安全路完成任务。suggest 失败时降级为纯拦截消息, 不阻断。
        """
        msg = f"[安全拦截] 命中致命红线, 禁止自动执行: {cmd}"
        try:
            from ..harden.safe_alternatives import format_suggestions
            tips = format_suggestions(cmd, list(reasons))
            if tips:
                msg += "\n安全替代 (改用即可完成任务):\n  - " + "\n  - ".join(tips[:3])
        except Exception as exc:  # noqa: BLE001 - 建议失败不阻断拦截
            log.debug("_shell_deny_msg(): 安全替代建议失败已忽略: %s", exc)
        return msg

    def _security_gate_check(self, fn_name: str, fn_args: Any, ctx: Any) -> Any:
        """统一安全闸门 (fail-closed) + 审计溯源。

        返回 ``(denied, message)``:
        - ``denied=True`` 时不应当 dispatch (message 为拦截说明);
        - ``denied=False`` 时 message 为空。

        设计: 所有产生副作用的工具调用 (shell / mcp / 文件写 / 其它内置工具)
        都经此闸门裁决; 危险操作默认拒绝, 审计溯源默认开启。无内核/无审计器时
        降级为基础红线扫描, 但绝不放开危险操作 (fail-closed)。
        """
        kernel = getattr(ctx, "kernel", None)
        auditor = None
        gate = None
        gate_error: BaseException | None = None
        if kernel is not None:
            try:
                auditor = kernel.get("security_auditor")
            except Exception:  # noqa: BLE001
                auditor = None
            try:
                from ..ext.security_gate import SecurityGate
                gate = SecurityGate(
                    yolo=bool(getattr(ctx, "yolo", False)),
                    trust_level=getattr(ctx, "trust_level", None),
                    remote=bool(getattr(ctx, "remote", False)),
                    auditor=auditor,
                )
            except Exception as exc:  # noqa: BLE001
                gate = None
                gate_error = exc

        args = _parse_args(fn_args)
        denied = None               # (message, reasons)
        recorded_via_gate = False

        # 安全策略引擎: YAML 声明式规则, deny 优先于一切
        try:
            from ..core.security_policy import get_policy_engine
            policy_engine = get_policy_engine(
                home=getattr(ctx, "home", None),
            )
            policy_verdict = policy_engine.evaluate_tool(fn_name, args)
            if policy_verdict.action == "deny":
                denied = (
                    f"[安全策略拦截] {policy_verdict.reason}",
                    [f"policy:{policy_verdict.rule_id}"],
                )
        except Exception as exc:  # noqa: BLE001
            if denied is None:
                denied = _fail_closed_denied("security_policy", exc, "安全策略引擎")

        # 安全闸门自身构造失败: 无 gate 时下面各判据各自有兜底, 但必须显式
        # 拒绝而不是当作「没有这道闸」继续走 (异常即放行)。
        if gate_error is not None and denied is None:
            denied = _fail_closed_denied("security_gate", gate_error, "安全闸门")

        if fn_name.startswith("mcp__"):
            # MCP 校验点分两种威胁类, 互补, 不是重复:
            #   A) 红线层 (命令级致命/危险操作)  —— SecurityGate.decide_mcp_tool;
            #      无 gate 时回退到 _is_mcp_dangerous, 两者覆盖一致 (全字段递归红线)。
            #   B) 注入层 (指令覆盖/角色劫持)     —— MCPSecurityGuard.scan_tool_params。
            # 1) 红线扫描 (统一闸门覆盖所有文本字段; 无 gate 用同覆盖兜底)
            if gate is not None:
                v = gate.decide("mcp_tool", fn_name, args=args)
                recorded_via_gate = True
                if v.blocks():
                    denied = (
                        f"[安全拦截] MCP 工具 {fn_name} 的参数含危险操作, 已阻止执行。",
                        list(v.reasons),
                    )
            if denied is None and _is_mcp_dangerous(fn_name, fn_args):
                denied = (
                    f"[安全拦截] MCP 工具 {fn_name} 的参数包含危险操作, 已阻止执行。请检查参数内容。",
                    ["mcp_redline"],
                )
            # 2) 提示词注入扫描 (MCP server 不可信, 必须做; 注入 ≠ 红线, 独立威胁类)
            if denied is None:
                try:
                    from ..tools.mcp.security import get_mcp_security_guard
                    guard = get_mcp_security_guard()
                    scan = guard.scan_tool_params(
                        fn_name, args if isinstance(args, dict) else {}
                    )
                    if not getattr(scan, "safe", True):
                        threats = ", ".join(
                            str(t.get("description", ""))
                            for t in (getattr(scan, "threats", []) or [])[:3]
                        )
                        denied = (
                            f"[安全拦截] MCP 工具 {fn_name} 参数注入检测: {threats}",
                            ["mcp_injection"],
                        )
                except Exception as exc:  # noqa: BLE001
                    if denied is None:
                        denied = _fail_closed_denied("mcp_injection_guard", exc,
                                                     "MCP 注入扫描")

        elif fn_name == "run_shell":
            cmd = args.get("command", "") if isinstance(args, dict) else str(fn_args)
            cmd = str(cmd)
            # run_shell 的完整闸门在 tools/shell.py (网络出口/白名单/信任级)。
            # 此处只做 fail-closed 兜底: 硬红线命中即拦截 (与 shell.py 一致),
            # confirm/allow 交给 shell.py, 避免重复确认。
            if gate is not None:
                v = gate.decide_shell(cmd)
                if v.blocks():
                    denied = (
                        self._shell_deny_msg(cmd, list(v.reasons)),
                        list(v.reasons),
                    )
            if denied is None:
                try:
                    from ..ext.safety_engine import is_hard_redline as _hard
                    if _hard(cmd):
                        denied = (
                            self._shell_deny_msg(cmd, ["hard_redline"]),
                            ["hard_redline"],
                        )
                except Exception as exc:  # noqa: BLE001
                    if denied is None:
                        denied = _fail_closed_denied("hard_redline_engine", exc,
                                                     "硬红线判据")

        elif fn_name in ("write_file", "edit_file", "str_replace"):
            path = ""
            content = ""
            if isinstance(args, dict):
                path = str(args.get("path", args.get("file_path", "")) or "")
                content = str(
                    args.get("content")
                    or args.get("new_string")
                    or args.get("new")
                    or ""
                )
            # 路径安全校验: 防目录遍历 / 敏感路径泄露 / 工作区越界
            if path and denied is None:
                try:
                    from ..core.path_safety import validate_path as _validate_path
                    workspace = getattr(ctx, "workspace", "") or ""
                    pv = _validate_path(path, action="write", workspace=workspace)
                    if pv.denied:
                        denied = (
                            f"[安全拦截] 路径安全校验失败: {pv.reason}",
                            pv.violations,
                        )
                except Exception as exc:  # noqa: BLE001
                    if denied is None:
                        denied = _fail_closed_denied("path_safety", exc, "路径安全校验")
            if gate is not None and content:
                v = gate.decide("file_write", content, path=path)
                recorded_via_gate = True
                if v.blocks():
                    denied = (
                        f"[安全拦截] 文件写入被安全闸门拒绝: "
                        f"{v.reasons[0] if v.reasons else '策略命中'}",
                        list(v.reasons),
                    )
            if denied is None and content and _redline_in(content):
                denied = ("[安全拦截] 写入内容含致命操作, 已阻止写入。", ["redline"])

        else:
            # 其它内置工具: 递归扫描所有文本参数红线 (纵深防御)
            for text in _iter_text_values(args):
                if text and _redline_in(text):
                    denied = (
                        f"[安全拦截] 工具 {fn_name} 的文本参数含危险操作, 已阻止执行。",
                        ["redline"],
                    )
                    break

        # 系统级沙箱: 统一 4 层滤网 (L0 意图 / L1 信任 / L2 资源 / L3 强隔离) 堵侧门。
        # 该闸门只做 DENY 短路与 CONFIRM 裁定; 不重复既有关键词/红线扫描, 而是用
        # 工作区信任分级 + 计划模式 + 域名白名单 + 强隔离可用性做纵深防御。
        if denied is None:
            denied = self._sandbox_gate_check(fn_name, fn_args, args, ctx)

        # 审计溯源: 拒绝默认记录 (允许记录在 gate.decide 覆盖的路径上完成)
        if denied is not None and not recorded_via_gate and auditor is not None:
            try:
                auditor.record(
                    module="tool_executor",
                    action="deny",
                    severity="critical",
                    input_summary=f"{fn_name}: {str(fn_args)[:400]}",
                    reasons=list(denied[1]),
                    context={"tool": fn_name, "via_gate": gate is not None},
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("ToolExecutor._security_gate_check(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)

        if denied is not None:
            msg = denied[0]
            # run_shell 命令被任何路径拦下时, 统一补命令感知的安全替代 —— 让模型
            # 自校正换安全路 (rm -rf → 回收站, git push --force → --force-with-lease)。
            # 放在出口处覆盖所有 deny 子路径 (策略引擎/gate/硬红线); 建议失败则降级。
            if fn_name == "run_shell":
                try:
                    from ..harden.safe_alternatives import format_suggestions
                    _cmd = args.get("command", "") if isinstance(args, dict) else str(fn_args)
                    tips = format_suggestions(str(_cmd), list(denied[1]) if len(denied) > 1 else None)
                    if tips and "安全替代" not in msg:
                        msg = msg + "\n安全替代 (改用即可完成任务):\n  - " + "\n  - ".join(tips[:3])
                except Exception as exc:  # noqa: BLE001 - 建议失败不阻断拦截
                    log.debug("_security_gate_check(): 安全替代建议失败已忽略: %s", exc)
            return True, msg
        return False, ""

    # -------------------------------------------------------- 系统级沙箱 (4 层统一滤网)

    def _sandbox_manager(self) -> Any:
        """懒构建沙箱统一入口 (从 ctx.kernel 配置读取 sandbox 策略并挂审计)。"""
        if self._sandbox is None:
            kernel = getattr(self, "_kernel_cache", None)
            try:
                from ..sandbox.manager import SandboxManager
                if kernel is not None:
                    # 统一走 from_kernel: 同一策略解析 + 挂接审计器/事件总线
                    self._sandbox = SandboxManager.from_kernel(kernel)
                else:
                    self._sandbox = SandboxManager()
            except Exception:  # noqa: BLE001 - 沙箱子系统故障不影响既有闸门
                self._sandbox = False
        return self._sandbox or None

    def _sandbox_gate_check(self, fn_name: str, fn_args: Any, args: dict[str, Any], ctx: Any) -> Any:
        """用 4 层沙箱滤网做统一纵深判定, 返回 ``(denied, message)``。

        只短路 DENY; CONFIRM 交由既有确认通道 (run_shell 由 shell.py 确认,
        其余工具走 ctx.confirm, 无通道则 fail-closed 拦截)。run_shell 的隔离执行
        选路由 shell 集成层消费 verdict.isolate, 此处不做隔离。
        """
        kernel = getattr(ctx, "kernel", None)
        if kernel is not None:
            self._kernel_cache = kernel
        manager = self._sandbox_manager()
        if manager is None:
            return None
        try:
            if fn_name == "run_shell":
                cmd = str(args.get("command", str(fn_args)) if isinstance(args, dict) else fn_args)
                verdict = manager.assess_command(cmd, ctx)
                if verdict.blocks:
                    return (
                        f"[沙箱拦截] {verdict.describe()}",
                        ["sandbox:" + verdict.layer],
                    )
                # 通知 shell 集成层这次命令需要隔离执行 (recorded on ctx.route_sandbox)
                if verdict.isolate:
                    try:
                        setattr(ctx, "_sandbox_verdict", verdict)
                    except Exception as exc:  # noqa: BLE001
                        log.warning("ToolExecutor._sandbox_gate_check(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
                return None
            # 非 shell 工具: 全工具统一过意图+信任滤网 (堵文件写/MCP 侧门)
            denied, msg = manager.assess_tool(fn_name, fn_args, ctx)
            if denied:
                return (f"[沙箱拦截] {msg}", ["sandbox"])
            return None
        except Exception as exc:  # noqa: BLE001 - 沙箱评估异常不阻断, 由既有闸门兜底
            log.debug("ToolExecutor._sandbox_gate_check(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return None

    def execute_batch(
        self,
        tool_calls: list[dict[str, Any]],
        ctx: Any,
        exclude_tools: Optional[set[str]] = None,
        on_tool: Optional[Callable[[str, str], None]] = None,
        on_tool_result: Optional[Callable[[str, str], None]] = None,
    ) -> None:
        """执行一批工具调用。

        并行策略:
        - 连续的只读工具 → ThreadPoolExecutor 并发 (减小延迟)
        - 写工具 / 危险工具 → 严格串行 (保证顺序与副作用可控)
        - 只读块和写块交替时, 先等并行块完成再串行执行写块
        """
        exclude = exclude_tools or set()
        batches: list[tuple[bool, list]] = []  # (parallel, calls)
        current_parallel: list = []

        for tc in tool_calls:
            fn_name = tc["function"]["name"]
            is_readonly = (
                fn_name not in exclude
                and self._is_readonly_tool(fn_name)
            )
            if is_readonly:
                current_parallel.append(tc)
            else:
                if current_parallel:
                    batches.append((True, current_parallel))
                    current_parallel = []
                batches.append((False, [tc]))
        if current_parallel:
            batches.append((True, current_parallel))

        for parallel, calls in batches:
            if parallel and len(calls) > 1:
                self._execute_parallel(calls, ctx, exclude, on_tool, on_tool_result)
            else:
                for tc in calls:
                    self._execute_single(tc, ctx, exclude, on_tool, on_tool_result)
        # PostToolBatch: 通知类，整个批次执行完后派发一次
        try:
            from ..hooks import lifecycle as _LC
            _LC.emit("PostToolBatch", {"count": len(tool_calls)})
        except Exception as exc:  # noqa: BLE001 - 通知类吞异常（动作已发生）
            log.warning("ToolExecutor.execute_batch(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)

    # -------------------------------------------------------- 并行执行

    def _execute_parallel(
        self,
        tool_calls: list[dict[str, Any]],
        ctx: Any,
        exclude: set[str],
        on_tool: Optional[Callable] = None,
        on_tool_result: Optional[Callable] = None,
    ) -> None:
        """并发执行多个只读工具。"""
        # v90: 批次前取一次跨账本计数快照, 批末做原子性归因 + 计数守恒。
        # 证据层审计不阻断主链, 但结果留在 last_concurrency_audit 供
        # 门禁 / 外部复核; 不传 before 时不编造守恒结论。
        from .chain_atomicity import counts
        gate = self._execution_gate_obj(ctx)
        before = counts(adjudication=self.adjudication,
                        arguments=getattr(gate, "arguments", None),
                        ledgers=getattr(gate, "ledgers", None))

        def _run_one(tc: dict) -> tuple:
            fn_name = tc["function"]["name"]
            fn_args = tc["function"].get("arguments", "{}")
            if on_tool:
                on_tool(fn_name, fn_args)
            self._session_append("tool_call", name=fn_name, arguments=fn_args)
            span = self._telemetry.start_span(f"tool.{fn_name}", trace_id=self._trace_id) if self._telemetry is not None else None
            st = _time.monotonic()
            denied, block_msg = self._security_gate_check(fn_name, fn_args, ctx)
            self._adjudication_note(fn_name, "security", not bool(denied),
                                    reason=str(block_msg or "")[:120])
            if denied:
                result_text = block_msg
                log.warning("统一安全闸门拦截 (parallel): %s", fn_name)
            else:
                ex_denied, ex_msg = self._execution_gate_check(fn_name, fn_args, ctx)
                self._adjudication_note(fn_name, "execution",
                                        not bool(ex_denied),
                                        reason=str(ex_msg or "")[:120])
                if ex_denied:
                    result_text = ex_msg
                    log.warning("执行决策闸门拦截 (parallel): %s", fn_name)
                else:
                    arg_denied, arg_msg = self._argument_binding_check(
                        fn_name, fn_args)
                    if arg_denied:
                        result_text = arg_msg
                        log.warning("裁决实参绑定拦截 (parallel): %s", fn_name)
                    else:
                        try:
                            # _dispatch: 优先 dispatch_result 保留富通道 (images 等)
                            result_text = self._dispatch(fn_name, fn_args, ctx)
                            self._adjudication_note(fn_name, "dispatch", True)
                        except Exception as exc:  # noqa: BLE001
                            # 带上异常类型名 (TimeoutError/FileNotFoundError/...): 模型据类型
                            # 精准自校正 (超时→重试/缩小, 不存在→改路径, 权限→换法), 比裸 "出错" 强。
                            result_text = f"[错误] {type(exc).__name__}: {fn_name}: {exc}"
                        self._execution_gate_after(fn_name, result_text)
            elapsed = (_time.monotonic() - st) * 1000
            if span is not None:
                self._telemetry.finish_span(span.span_id, status="ok")
            return (tc.get("id", ""), fn_name, result_text, elapsed)

        workers = min(len(tool_calls), self.max_workers)
        results: dict[str, tuple] = {}

        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_run_one, tc): tc for tc in tool_calls}
            for future in as_completed(futures):
                try:
                    if self.timeout > 0:
                        tc_id, fn_name, text, elapsed = future.result(timeout=self.timeout)
                    else:
                        tc_id, fn_name, text, elapsed = future.result()
                    results[tc_id] = (tc_id, fn_name, text, elapsed)
                except FutureTimeout:
                    tc = futures[future]
                    fn_name = tc["function"]["name"]
                    tc_id = tc.get("id", "")
                    results[tc_id] = (
                        tc_id, fn_name,
                        f"[超时] 工具 {fn_name} 在 {self.timeout}s 内未完成",
                        0.0,
                    )
                except Exception as exc:  # noqa: BLE001
                    tc = futures[future]
                    fn_name = tc["function"]["name"]
                    tc_id = tc.get("id", "")
                    # 同并行路径: 带异常类型名, 供模型据类型精准自校正
                    results[tc_id] = (
                        tc_id, fn_name,
                        f"[错误] {type(exc).__name__}: {fn_name}: {exc}", 0.0,
                    )

        # 按原始顺序写入消息 (保证 tool_call_id 与 assistant 消息的 tool_calls 对应)
        for tc in tool_calls:
            tc_id = tc.get("id", "")
            if tc_id in results:
                _, fn_name, result_text, elapsed = results[tc_id]
            else:
                fn_name = tc["function"]["name"]
                result_text = f"[错误] 工具 {fn_name} 结果丢失"
                elapsed = 0.0
            if on_tool_result:
                on_tool_result(fn_name, str(result_text))
            tool_msg = {
                "role": "tool",
                "tool_call_id": tc_id,
                "name": fn_name,
                "content": self._tool_msg_content(result_text),
                "status": _status_of(result_text),
            }
            if self.messages is not None:
                self.messages.append(tool_msg)
            self._session_append("tool", message=tool_msg, name=fn_name, content=str(result_text))
            # 可观测性: 记录工具调用指标 (含最终 status)
            if self._telemetry is not None:
                status = tool_msg.get("status", _status_of(result_text))
                self._telemetry.record_tool_call(fn_name, elapsed, success=(status == "ok"))
        # v90: 批次真接线 —— 并行结束后只读审计 (不改裁决、不改控制流)
        if gate is not None and gate is not False:
            try:
                gate.concurrency_audit(n_calls=len(tool_calls),
                                       before=before,
                                       adjudication=self.adjudication)
            except Exception as exc:  # noqa: BLE001 - 证据层异常不阻断主链
                log.warning("ToolExecutor: 并发审计失败: %s", exc)
        self.last_concurrency_audit = (
            getattr(gate, "last_concurrency_audit", None)
            if gate is not None and gate is not False else None)

    def _rate_overrides(self, ctx: ToolContext) -> dict[str, Any]:
        """读取 ``tools.rate_limits`` 配置 (按工具覆盖限速, 0 = 不限)。"""
        try:
            v = ctx.config("tools.rate_limits")
            return v if isinstance(v, dict) else {}
        except Exception as exc:  # noqa: BLE001
            log.debug("ToolExecutor._rate_overrides(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return {}

    def _execute_single(
        self,
        tc: dict[str, Any],
        ctx: Any,
        exclude: set[str],
        on_tool: Optional[Callable] = None,
        on_tool_result: Optional[Callable] = None,
    ) -> None:
        """串行执行单个工具 (写工具/危险工具)。"""
        fn_name = tc["function"]["name"]
        fn_args = tc["function"].get("arguments", "{}")
        if on_tool:
            on_tool(fn_name, fn_args)
        self._session_append("tool_call", name=fn_name, arguments=fn_args)

        # 速率限制检查
        rate_msg = self._rate_limiter.check(
            fn_name, self._rate_overrides(ctx))
        if rate_msg:
            result_text = f"[已限流] {rate_msg}"
            log.warning("工具速率限制: %s", fn_name)
            tool_msg = {
                "role": "tool", "tool_call_id": tc.get("id", ""),
                "name": fn_name, "content": result_text, "status": "denied",
            }
            if self.messages is not None:
                self.messages.append(tool_msg)
            if on_tool_result:
                on_tool_result(fn_name, result_text)
            return

        # E5: 写操作风暴检测
        storm_msg = self._check_write_storm(fn_name, fn_args)
        if storm_msg:
            result_text = storm_msg
            log.warning("写操作风暴检测: %s", fn_name)
            tool_msg = {
                "role": "tool", "tool_call_id": tc.get("id", ""),
                "name": fn_name, "content": result_text, "status": "denied",
            }
            if self.messages is not None:
                self.messages.append(tool_msg)
            if on_tool_result:
                on_tool_result(fn_name, result_text)
            return

        span = self._telemetry.start_span(f"tool.{fn_name}", trace_id=self._trace_id) if self._telemetry is not None else None
        _t0 = _time.monotonic()
        if fn_name in exclude:
            result_text = f"[已禁用] 工具 {fn_name} 已被 exclude_tools 排除"
        else:
            # 统一安全闸门 (fail-closed) + 审计溯源: 每个工具调用都过闸,
            # 危险操作默认拦截; 拒绝记录写入安全审计日志。
            denied, block_msg = self._security_gate_check(fn_name, fn_args, ctx)
            self._adjudication_note(fn_name, "security", not bool(denied),
                                    reason=str(block_msg or "")[:120])
            if denied:
                result_text = block_msg
                log.warning("统一安全闸门拦截: %s", fn_name)
                tool_msg = {
                    "role": "tool", "tool_call_id": tc.get("id", ""),
                    "name": fn_name, "content": result_text, "status": "denied",
                }
                if self.messages is not None:
                    self.messages.append(tool_msg)
                if on_tool_result:
                    on_tool_result(fn_name, result_text)
                return
            # v62: 姿态优先的执行决策闸门 (姿态预算 / 能力租约 / 委托链 / 彩排)
            ex_denied, ex_msg = self._execution_gate_check(fn_name, fn_args, ctx)
            self._adjudication_note(fn_name, "execution", not bool(ex_denied),
                                    reason=str(ex_msg or "")[:120])
            if ex_denied:
                result_text = ex_msg
                log.warning("执行决策闸门拦截: %s", fn_name)
                tool_msg = {
                    "role": "tool", "tool_call_id": tc.get("id", ""),
                    "name": fn_name, "content": result_text, "status": "denied",
                }
                if self.messages is not None:
                    self.messages.append(tool_msg)
                if on_tool_result:
                    on_tool_result(fn_name, result_text)
                return
            # v89: 真实 dispatch 前重算实参, 漂移即 fail-closed 拒绝
            arg_denied, arg_msg = self._argument_binding_check(
                fn_name, fn_args)
            if arg_denied:
                result_text = arg_msg
                log.warning("裁决实参绑定拦截: %s", fn_name)
                tool_msg = {
                    "role": "tool", "tool_call_id": tc.get("id", ""),
                    "name": fn_name, "content": result_text, "status": "denied",
                }
                if self.messages is not None:
                    self.messages.append(tool_msg)
                if on_tool_result:
                    on_tool_result(fn_name, result_text)
                return
            # _dispatch: 优先 dispatch_result 保留 ToolResult 富通道 (images 等)
            result_text = self._dispatch(fn_name, fn_args, ctx)
            self._adjudication_note(fn_name, "dispatch", True)
            self._execution_gate_after(fn_name, result_text)
        _elapsed = _time.monotonic() - _t0
        if _elapsed > 0.5:
            log.debug("tool %s completed in %.2fs", fn_name, _elapsed)
        if span is not None:
            self._telemetry.finish_span(span.span_id, status="ok")

        # Diff hook: 写工具执行成功后生成 diff 供 TUI 展示
        if self._on_write and fn_name in ("write_file", "edit_file", "str_replace"):
            try:
                import json as _json
                args_dict = _json.loads(fn_args) if isinstance(fn_args, str) else fn_args
                if isinstance(args_dict, dict):
                    file_path = args_dict.get("path", args_dict.get("file_path", ""))
                    if file_path and str(result_text).startswith(("已写入", "已修改", "编辑成功")):
                        # 生成简化 diff
                        diff = _make_diff_summary(fn_name, args_dict, str(result_text))
                        if diff:
                            self._on_write(file_path, diff)
            except Exception as exc:  # noqa: BLE001
                log.warning("ToolExecutor._execute_single(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
                # diff 生成失败不阻断主流程

        # 自动检查点: 写工具成功后, 若注册了 checkpoint_store 服务则自动落一个检查点
        if fn_name in ("write_file", "edit_file", "str_replace") and _is_ok(result_text):
            try:
                cp = self._auto_checkpoint(fn_name, fn_args, ctx)
            except Exception:  # noqa: BLE001
                log.warning("自动检查点失败: %s", fn_name)
        # ----

        if on_tool_result:
            on_tool_result(fn_name, str(result_text))

        tool_msg = {
            "role": "tool",
            "tool_call_id": tc.get("id", ""),
            "name": fn_name,
            "content": self._tool_msg_content(result_text),
            "status": _status_of(result_text),
        }
        if self.messages is not None:
            self.messages.append(tool_msg)
        self._session_append("tool", message=tool_msg, name=fn_name, content=str(result_text))
        # 可观测性: 记录工具调用指标
        if self._telemetry is not None:
            status = tool_msg.get("status", _status_of(result_text))
            self._telemetry.record_tool_call(fn_name, _elapsed * 1000, success=(status == "ok"))

    def _dispatch(self, fn_name: str, fn_args: str, ctx: Any) -> Any:
        """统一分发入口: 优先 dispatch_result (保留 images 等富通道)。

        旧测试桩/极简 registry 可能只实现 dispatch() —— 此时回退,
        保证执行链永不因缺少富通道接口而中断。注意 MagicMock 会为任意
        属性生成子 Mock, 所以这里要求 dispatch_result 真实定义在类或
        实例上 (vars 检查), 而不是仅凭 getattr 探测。
        """
        reg = self.registry
        dr = getattr(reg, "dispatch_result", None)
        if callable(dr) and ("dispatch_result" in vars(type(reg))
                             or "dispatch_result" in getattr(reg, "__dict__", {})):
            return dr(fn_name, fn_args, ctx)
        return reg.dispatch(fn_name, fn_args, ctx)

    def _tool_msg_content(self, result_text: Any) -> Any:
        """工具结果 → tool 消息 content。

        默认走 tool_content_fn (Agent 的既有文本管线); 当结果携带图片
        (ToolResult.images) 时, 按 模型视觉能力 经 build_tool_content 转成
        文本块+图片块 —— 打通「工具回传图片 → 视觉模型看图」的多模态通道。
        """
        content = self._tool_content_fn(result_text)
        try:
            imgs = getattr(result_text, "images", None)
            if imgs:
                from ..vision.builder import build_tool_content
                vision, _provider = self._vision_ctx_fn()
                text = getattr(result_text, "content", None)
                if not isinstance(text, str):
                    text = str(result_text)
                content = build_tool_content(text, imgs, vision)
        except Exception as exc:  # noqa: BLE001 - 富通道失败降级为纯文本, 不炸主流程
            log.debug("_tool_msg_content(): 图片通道降级: %s", exc)
        # 兜底: tool 消息 content 必须可 JSON 序列化 (str 或内容块列表)。
        # 自定义 tool_content_fn 若原样放行 ToolResult, 在此收敛为文本。
        if type(content).__name__ == "ToolResult":
            content = str(content)
        # Token 节流: 超长文本工具输出 (大文件/长日志) 截断, 避免单次注入
        # 数千 token 冲爆上下文预算。图片内容块列表不在此截断 (视觉数据走专用通道)。
        if isinstance(content, str) and len(content) > self.MAX_TOOL_RESULT_CHARS:
            content = (
                content[: self.MAX_TOOL_RESULT_CHARS]
                + "\n…[工具输出已截断, 完整结果 %d 字符见调用记录]" % len(content)
            )
        return content

    def _check_write_storm(self, fn_name: str, fn_args: Any) -> Optional[str]:
        """E5: 检查写操作风暴。返回拦截消息 (None=允许)。"""
        try:
            import json as _json
            args_dict = _json.loads(fn_args) if isinstance(fn_args, str) else fn_args
        except Exception:  # noqa: BLE001
            args_dict = {}

        if fn_name in _WRITE_TOOLS:
            file_path = ""
            if isinstance(args_dict, dict):
                file_path = str(args_dict.get("path", args_dict.get("file_path", "")) or "")
            return self._write_storm.record_write(file_path)
        elif fn_name in _DELETE_TOOLS:
            command = ""
            if isinstance(args_dict, dict):
                command = str(args_dict.get("command", "") or "")
            if command:
                return self._write_storm.record_delete(command)
        return None

    def _auto_checkpoint(self, fn_name: str, fn_args: Any, ctx: Any) -> Any:
        """写工具成功后自动建检查点 (从 ctx.kernel 取 checkpoint_store 服务)。"""
        kernel = getattr(ctx, "kernel", None)
        if kernel is None:
            return None
        store = kernel.get("checkpoint_store")
        if store is None:
            try:
                store = getattr(ctx, "checkpoint_store", None)
            except Exception:  # noqa: BLE001
                store = None
        if store is None:
            return None
        files: list[str] = []
        try:
            import json as _json
            args_dict = _json.loads(fn_args) if isinstance(fn_args, str) else fn_args
            if isinstance(args_dict, dict):
                path = args_dict.get("path", args_dict.get("file_path", ""))
                if path:
                    files.append(str(path))
        except Exception as exc:  # noqa: BLE001
            log.warning("ToolExecutor._auto_checkpoint(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
        auto = getattr(store, "auto", True)
        if not auto:
            return None
        try:
            return store.auto_checkpoint(files, summary=f"自动: {fn_name} 修改 {', '.join(files) or '(未知文件)'}")
        except Exception as exc:  # noqa: BLE001
            log.debug("ToolExecutor._auto_checkpoint(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return None


def _make_diff_summary(fn_name: str, args: dict[str, Any], result: str) -> Optional[str]:
    """为写工具生成简化的 diff 摘要, 供 TUI 内联展示。"""
    try:
        if fn_name == "write_file":
            content = args.get("content", "")
            lines = content.split("\n")
            added = len([l for l in lines if l.strip()])
            return f"+ {added} 行写入"
        elif fn_name in ("edit_file", "str_replace"):
            old = args.get("old_string", args.get("old", ""))
            new = args.get("new_string", args.get("new", ""))
            old_lines = old.split("\n") if old else []
            new_lines = new.split("\n") if new else []
            diff_lines = []
            for line in old_lines:
                diff_lines.append(f"- {line}")
            for line in new_lines:
                diff_lines.append(f"+ {line}")
            return "\n".join(diff_lines[:30])  # 最多 30 行
    except Exception as exc:  # noqa: BLE001
        log.warning("_make_diff_summary(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
    return None


def _status_of(result_text: Any) -> str:
    """从工具执行结果推断 status 字符串 (ok|error|denied|timeout|cached)。

    优先用 ToolResult.status; 若结果是文本 (异常分支/包装), 用项目约定的错误前缀
    '[错误]/[拒绝]/[超时]' 推断。该 status 写入 tool 消息, 供 agent 程序化判断成败
    (如自动路由的卡住升级), 不改动原来的 content 文本。
    """
    status = getattr(result_text, "status", None)
    if isinstance(status, str) and status:
        return status
    text = str(result_text)
    # 拒绝/拦截类前缀 (含 shell.py 硬拦截 "[已拦截]"、策略引擎 "[安全拦截]/[安全策略拦截]")
    # 必须归为 denied —— 否则被误判 "ok", 模型以为命令成功、auto_route 不计入卡住。
    for marker, st in (("[错误]", "error"), ("[拒绝", "denied"),
                        ("[已拦截]", "denied"), ("[安全拦截]", "denied"),
                        ("[安全策略拦截]", "denied"),
                        ("[超时]", "timeout"),
                        ("[已禁用]", "denied"), ("[denied]", "denied")):
        if text.startswith(marker):
            return st
    return "ok"


def _is_ok(result_text: Any) -> bool:
    return _status_of(result_text) in ("ok", "cached")
