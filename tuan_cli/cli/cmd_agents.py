"""任务执行 + 事务化回滚/影响分析 CLI 命令。

拆分自 commands.py:
- cmd_dev: 自主开发循环
- cmd_run: headless 一次性任务
- cmd_agent: 后台自主任务
- cmd_bg: 后台任务管理
- cmd_undo: 跨进程精确回滚
- cmd_impact: 操作账本影响半径展示
"""

from __future__ import annotations
from ..paths import default_workspace

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Optional, Union

from ..config import Config
from ..logging_conf import log
from ..ui.format import Table

# Lazy import to avoid circular dependency with commands.py
# The ui object is accessed via module attribute to support test mocking
from ._ui_singleton import ui, console

import logging
log = logging.getLogger(__name__)


# ---- app 链惰性加载: 仅真正执行 dev/run/agent/bg/undo/impact 时才构建内核 ----
def build_kernel(*a: Any, **k: Any) -> Any:
    from ..app import build_kernel as _f
    return _f(*a, **k)


def create_agent(*a: Any, **k: Any) -> Any:
    from ..app import create_agent as _f
    return _f(*a, **k)


# headless 退出码契约 (0=成功 / 1=失败) 需要按类型识别装配期错误。
# 惰性导入: 与 app 链一致, 避免模块加载期循环依赖。
def _error_classes() -> tuple:
    from ..core.errors import AuthError, ConfigError
    return ConfigError, AuthError


def seed_builtin_skills(*a: Any, **k: Any) -> Any:
    from ..app import seed_builtin_skills as _f
    return _f(*a, **k)




# ===================================================================== cmd_dev

def cmd_dev(args: Any) -> int:
    """自主开发循环 (分析→实现→自测→核实→汇报)。"""
    task = getattr(args, "task", "")
    if not task:
        console.print("请提供任务描述, 例如: tuan dev \"给项目加一个 CSV 导出功能\"")
        return 1
    try:
        kernel = build_kernel()
    except Exception as exc:
        console.print(f"启动失败: {exc}")
        return 1
    config = kernel.require("config")
    if getattr(args, "model", None):
        config.set_user("model.model", args.model)
    from .cmd_chat import _apply_mode_override
    mode = _apply_mode_override(kernel, getattr(args, "mode", None),
                                yes=getattr(args, "yolo", False))
    workspace = getattr(args, "workspace", None) or default_workspace()
    agent = create_agent(kernel, workspace)
    seed_builtin_skills(kernel)

    def on_checkpoint(result: Any) -> Any:
        console.print(f"\n检查点: {result[:200]}")
        try:
            reply = input("  继续 / 调整方向 / done: ").strip()
        except (EOFError, KeyboardInterrupt):
            reply = "done"
        return reply

    from ..core.devloop import DevLoop
    loop = DevLoop(agent, config, on_checkpoint=on_checkpoint)
    console.print(f"开始自主开发: {task}")
    out = loop.run(task, stream=config.get("model.stream", True))
    console.print(f"\n完成: {out[:500]}")
    return 0


# ===================================================================== cmd_run

def _read_stdin_task() -> str:
    """stdin 管道任务输入: stdin 不是 tty 时读取其内容作为任务描述。

    对标 `cat file | tuan run -p` / `cat file | claude -p "explain"`。
    """
    try:
        if not sys.stdin.isatty():
            return sys.stdin.read().strip()
    except Exception as exc:  # noqa: BLE001
        log.warning("_read_stdin_task(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
    return ""


class _NDJsonEmitter:
    """把 agent 流式回调转成 NDJSON 事件行 (对标 Kimi Code --output-format stream-json)。

    事件类型: text / thinking / tool_call / tool_result / finish, 每行一个 JSON 对象。
    sink 可替换为测试 buffer (默认 sys.stdout)。
    """

    def __init__(self, sink: Any = None) -> None:
        self.lines: list[str] = []
        self._sink = sink
        self._n = 0
        self._last_tid = ""

    def _emit(self, obj: dict) -> None:
        line = json.dumps(obj, ensure_ascii=False)
        self.lines.append(line)
        sink = self._sink if self._sink is not None else sys.stdout
        try:
            sink.write(line + "\n")
            sink.flush()
        except Exception as exc:  # noqa: BLE001
            log.warning("_NDJsonEmitter._emit(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)

    def on_token(self, delta: str) -> None:
        if delta:
            self._emit({"type": "text", "delta": delta})

    def on_reason(self, delta: str) -> None:
        if delta:
            self._emit({"type": "thinking", "delta": delta})

    def on_tool(self, name: str, args: Any) -> None:
        self._n += 1
        self._last_tid = f"call_{self._n}"
        if isinstance(args, str):
            try:
                parsed = json.loads(args)
            except Exception:  # noqa: BLE001
                parsed = {"raw": args}
        else:
            parsed = args
        if not isinstance(parsed, dict):
            parsed = {"raw": args}
        self._emit({"type": "tool_call", "id": self._last_tid,
                    "name": name, "arguments": parsed})

    def on_tool_result(self, name: str, result: Any) -> None:
        self._emit({"type": "tool_result", "id": self._last_tid or f"call_{self._n}",
                    "output": str(result)})

    def finish(self, reason: str, usage: Optional[dict] = None) -> None:
        self._emit({"type": "finish", "reason": reason, "usage": usage or {}})


class _StreamJsonEmitter:
    """消息级事件流 (stream-json 格式)。

    与 :class:`_NDJsonEmitter` 的区别:
    - NDJSON 是 **chunk 级** (text delta / thinking delta / tool_call / tool_result / finish),
      面向「逐 token 渲染」的下游;
    - stream-json 是 **消息级**: 每条 Anthropic 风格 message (role + content blocks)
      打包成一个完整事件一次性发出, 末尾跟一条 result 事件, 面向「按 role 拼装对话」的
      CI/外部脚本。事件序列: system/init → assistant(message[text/tool_use]) →
      user(message[tool_result]) → … → result(success|error)。

    sink 可替换为测试 buffer (默认 sys.stdout)。
    """

    def __init__(self, sink: Any = None, *, session_id: str = "", cwd: str = "",
                 model: str = "") -> None:
        self.lines: list[str] = []
        self._sink = sink
        self._n = 0
        self._last_tid = ""
        self._assistant_blocks: list[dict] = []  # 当前 assistant 消息的 content blocks
        self._text_buf = ""     # 累积 assistant 文本 delta
        self._reason_buf = ""   # 累积 thinking delta
        self._final_text = ""   # 最后一条 assistant 文本 (用作 result.result)
        # 启动即发 system/init (对标 Claude Code stream-json 的首事件)
        self._emit({
            "type": "system", "subtype": "init",
            "session_id": session_id, "cwd": cwd, "model": model,
        })

    def _emit(self, obj: dict) -> None:
        line = json.dumps(obj, ensure_ascii=False)
        self.lines.append(line)
        sink = self._sink if self._sink is not None else sys.stdout
        try:
            sink.write(line + "\n")
            sink.flush()
        except Exception as exc:  # noqa: BLE001
            log.warning("_StreamJsonEmitter._emit(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)

    # ---- 累积: 把 token delta 折进 assistant 消息的 content blocks ----
    def _drain_reason(self) -> None:
        if self._reason_buf:
            self._assistant_blocks.append({"type": "thinking", "thinking": self._reason_buf})
            self._reason_buf = ""

    def _drain_text(self) -> None:
        if self._text_buf:
            self._assistant_blocks.append({"type": "text", "text": self._text_buf})
            self._final_text = self._text_buf
            self._text_buf = ""

    def _emit_assistant_message(self) -> None:
        """把当前累积的 content blocks 打包成一条 assistant 消息事件发出。"""
        self._drain_reason()
        self._drain_text()
        if not self._assistant_blocks:
            return
        msg = {
            "id": f"msg_{len(self.lines)}",
            "type": "message",
            "role": "assistant",
            "content": list(self._assistant_blocks),
        }
        self._emit({"type": "assistant", "message": msg})
        self._assistant_blocks = []

    # ---- 回调: 与 agent.run 的 on_token/on_reason/on_tool/on_tool_result 对齐 ----
    def on_token(self, delta: str) -> None:
        if delta:
            self._text_buf += delta

    def on_reason(self, delta: str) -> None:
        if delta:
            self._reason_buf += delta

    def on_tool(self, name: str, args: Any) -> None:
        # 工具调用来临: 先把本轮文本/思考落成 blocks, 再追加 tool_use 块
        self._drain_reason()
        self._drain_text()
        self._n += 1
        self._last_tid = f"call_{self._n}"
        if isinstance(args, str):
            try:
                parsed = json.loads(args)
            except Exception:  # noqa: BLE001
                parsed = {"raw": args}
        else:
            parsed = args
        if not isinstance(parsed, dict):
            parsed = {"raw": args}
        self._assistant_blocks.append({
            "type": "tool_use", "id": self._last_tid, "name": name, "input": parsed,
        })

    def on_tool_result(self, name: str, result: Any) -> None:
        # 先发含 tool_use 的 assistant 消息, 再发 user/tool_result 消息
        self._emit_assistant_message()
        self._assistant_blocks = []
        block = {
            "type": "tool_result",
            "tool_use_id": self._last_tid or f"call_{self._n}",
            "content": str(result),
        }
        self._emit({"type": "user", "message": {"role": "user", "content": [block]}})

    def finish(self, reason: str, usage: Optional[dict] = None) -> None:
        # 收尾: 剩余 assistant 文本落成最后一条消息, 再发 result
        self._emit_assistant_message()
        subtype = "error" if reason == "error" else "success"
        self._emit({
            "type": "result", "subtype": subtype,
            "result": self._final_text, "usage": usage or {},
        })


def cmd_run(args: Any) -> int:
    """headless 一次性任务 (支持 -p/--print 简洁输出、--output-format json、--bare 纯净模式)。"""
    bare = bool(getattr(args, "bare", False))
    print_mode = bool(getattr(args, "print_mode", False))
    out_format = getattr(args, "output_format", "text") or "text"
    as_json = out_format == "json"
    as_stream = out_format == "stream-json"

    task = (getattr(args, "task", "") or "").strip()
    if not task:
        task = _read_stdin_task()
    # --append-user-prompt: 在任务末尾追加固定文本 (CI 流水线注入后缀指令)
    append_up = getattr(args, "append_user_prompt", None)
    if append_up:
        task = (task + "\n\n" + append_up.strip()).strip()
    if not task:
        sys.stderr.write("请提供任务描述 (命令行参数, 或将任务经 stdin 管道传入)\n")
        return 1

    def _err(msg: str) -> None:
        # 错误一律走 stderr, 保持 stdout 纯净 (print/json 模式下 stdout 是数据面)。
        sys.stderr.write(msg.rstrip() + "\n")

    try:
        kernel = build_kernel(
            bare=bare,
            safe_mode=bool(getattr(args, "safe_mode", False)),
        )
    except Exception as exc:  # noqa: BLE001
        _err(f"启动失败: {exc}")
        return 1
    config = kernel.require("config")
    if getattr(args, "yes", False):
        args.mode = "yolo"
    from .cmd_chat import (_apply_mode_override, resolve_mode_from_permission,
                           _run_json_schema, _run_session_hooks, _setup_security_alerts)
    # 显式 --mode 优先, 否则 fallback 到 --permission-mode 映射 (对齐 cmd_chat)
    eff_mode = getattr(args, "mode", None) or resolve_mode_from_permission(args)
    mode = _apply_mode_override(kernel, eff_mode, yes=getattr(args, "yes", False))
    if getattr(args, "effort", None):
        from .cmd_chat import clamp_effort
        clamped = clamp_effort(config, args.effort)
        if clamped:
            config.set_user("agent.effort", clamped)
    # --fallback-model: 接线到 model.fallbacks (对标 Claude Code fallbackModel)
    from .cmd_chat import _apply_fallback_model
    _apply_fallback_model(config, getattr(args, "fallback_model", None))
    if getattr(args, "model", None):
        config.set_user("model.model", args.model)
    workspace = getattr(args, "workspace", None) or default_workspace()
    # ---- 四层边界 · Project 层自动生效: headless 任务启动即确保 .tuan/ 存在 (幂等) ----
    # bare 模式仍初始化 (.tuan/ 落在工作区内, 不污染用户全局配置); 失败静默不阻断任务。
    try:
        from ..core.boundary_auto import ensure_project_context
        ensure_project_context(workspace, config=config, bare=bare)
    except Exception as exc:  # noqa: BLE001
        log.warning("cmd_run(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
    try:
        agent = create_agent(kernel, workspace)
    except _error_classes() as exc:  # noqa: E722  (由惰性工厂提供, 见 _error_classes)
        # headless 契约: 退出码 0=成功 / 1=失败 (docs/CHANGELOG-archive.md)。
        # 此前装配期配置/鉴权错误未被捕获, 由上层兜底渲染成「配置有误」后仍返回 0,
        # 导致 CI 脚本把失败当成功。错误文本仍走 stderr, stdout 保持纯净。
        _err(f"启动失败: {exc}")
        _err("建议: 请运行 tuan doctor 自动定位并修复配置问题; 或运行 tuan setup 重新初始化。")
        return 1
    # Auto 模式 (对标 Claude Code): 内部标记, 由 ToolExecutor 经分类器按风险分级决策。
    if mode == "auto":
        agent.ctx.auto_mode = True
    # ---- headless 续会话: --resume/--continue <id|编号|latest> 恢复历史上下文后再跑一轮 ----
    # CI/CD 多步流水线场景: --resume/--continue <id|编号|latest>
    resume_arg = getattr(args, "resume", None)
    if resume_arg:
        from .cmd_chat import _resume_session
        loaded = _resume_session(agent, str(resume_arg))
        if loaded is None:
            _err(f"无法恢复会话: {resume_arg} (用 tuan session list 查看可用会话)")
            return 1
    # 会话级 allowedTools (--allowed-tools): 命中者免确认, 仅本会话生效
    at = getattr(args, "allowed_tools", None)
    if at:
        from ..core.allowed_tools import AllowedTools
        agent.ctx.allowed_tools = AllowedTools.parse(at)
    # --append-system-prompt: 在系统提示末尾追加固定文本 (CI 注入额外约束/角色说明)。
    # agent 的系统消息是在 run() 启动时从 agent._system_prompt 惰性落进 messages 的;
    # 若 --resume 已把历史 (含 system 消息) 灌进 messages, 这里同步改写那条 system 消息,
    # 保证两种路径下追加内容都生效。
    append_sp = getattr(args, "append_system_prompt", None)
    if append_sp and append_sp.strip():
        extra = append_sp.strip()
        agent._system_prompt = (getattr(agent, "_system_prompt", "") or "").rstrip() + "\n\n" + extra
        for _m in getattr(agent, "messages", None) or []:
            if _m.get("role") == "system":
                _m["content"] = (_m.get("content") or "").rstrip() + "\n\n" + extra
                break
    # Plan 模式: 窗口 Agent 只读 (工具分发层硬拒写操作)
    if mode == "plan":
        agent.plan_mode = True
        agent.ctx.plan_mode = True
    if not print_mode and not as_json and not as_stream:
        _setup_security_alerts()
    _run_session_hooks(agent, "SessionStart", {
        "workspace": workspace,
        "model": config.get("model.model"),
        "provider": config.get("model.provider"),
    })
    # bare 模式 build_kernel 已跳过技能播种, 这里不再补种子 (保持纯净可复现)。
    if not bare:
        seed_builtin_skills(kernel)

    # 会话级上限: 只改内存视图, 不写盘 (一次 --max-cost 不应永久改全局预算)
    from ._limits import apply_run_limits
    _applied_limits = apply_run_limits(config, args)
    # 末尾预算摘要仍需读取本次生效值 (旧实现在这里直接引用局部 max_cost;
    # 改为统一入口后必须从 apply_run_limits 的返回值取, 否则 NameError)。
    max_cost = float(_applied_limits.get("router.budget_limit") or 0.0)
    max_turns = getattr(args, "max_turns", 0) or 0
    # --session-id: 允许 CI 手工命名会话; 缺省仍用时间戳+随机后缀
    cli_sid = getattr(args, "session_id", None)
    session_id = (str(cli_sid).strip() if cli_sid else "") or (
        time.strftime("%Y%m%d-%H%M%S") + "-" + os.urandom(3).hex()
    )

    if getattr(args, "bg", False):
        from ..core.background import submit_background
        job_id = submit_background(kernel, agent, task, workspace)
        console.print(f"已提交后台任务: {job_id}")
        return 0

    # ---- 输出面: print/json/stream-json 模式不打印任何横幅/状态行/装饰 ----
    emitter: Optional[Union[_NDJsonEmitter, _StreamJsonEmitter]] = None
    if as_json:
        emitter = _NDJsonEmitter()
    elif as_stream:
        # stream-json: 消息级事件流, init 事件携带会话/工作区/模型元信息
        emitter = _StreamJsonEmitter(
            session_id=session_id, cwd=workspace,
            model=str(config.get("model.model") or ""),
        )

    def on_token(t: str) -> None:
        if emitter is not None:
            emitter.on_token(t)
        else:
            sys.stdout.write(t)
            sys.stdout.flush()

    on_reason = emitter.on_reason if emitter else None
    on_tool = emitter.on_tool if emitter else None
    on_tool_result = emitter.on_tool_result if emitter else None

    def on_error(msg: str) -> None:
        # 已是 C-2 友好模板 (❌ 开头, 由 agent 层渲染) 则原样输出,
        # 避免 "[模型错误] ❌ ..." 双重前缀; 其余维持旧前缀。
        _err(msg if msg.lstrip().startswith("❌") else f"[模型错误] {msg}")

    json_schema_spec = getattr(args, "json_schema", None)
    if json_schema_spec:
        return _run_json_schema(agent, task, json_schema_spec, args, session_id)

    stream = not getattr(args, "no_stream", False)
    exit_code = 0
    try:
        answer = agent.run(
            task,
            stream=stream,
            on_token=on_token,
            on_reason=on_reason,
            on_tool=on_tool,
            on_tool_result=on_tool_result,
            on_error=on_error,
            session_id=session_id,
            max_iterations=max_turns if max_turns > 0 else None,
        )
    except Exception as exc:  # noqa: BLE001
        _err(f"执行失败: {exc}")
        answer = f"[模型错误] {exc}"
        exit_code = 1

    failed = bool(answer) and answer.startswith("[模型错误]")
    if failed:
        exit_code = 1

    if emitter is not None:
        emitter.finish("error" if failed else "stop", getattr(agent, "total_usage", None))
    elif not print_mode:
        # 交互式 headless 原行为: 流式结束后补打完整回答 + 预算行
        if answer:
            console.print(f"\n{answer}")
        if max_cost > 0:
            spent = agent._estimate_total_cost()
            print(f"\n[预算] 上限 ${max_cost:.2f} | 已用 ${spent:.4f} | 剩余 ${max_cost - spent:.4f}")
    else:
        # print 模式且非流式: on_token 未被调用, 需把完整回答写到 stdout (流式时已逐段写出)
        if not stream and answer:
            sys.stdout.write(answer + "\n")
            sys.stdout.flush()
    return exit_code


# ===================================================================== cmd_agent

def cmd_agent(args: Any) -> int:
    """后台自主任务。"""
    task = getattr(args, "task", "")
    if not task:
        console.print("请提供任务描述")
        return 1
    try:
        kernel = build_kernel()
    except Exception as exc:
        console.print(f"启动失败: {exc}")
        return 1
    config = kernel.require("config")
    if getattr(args, "yes", False):
        args.mode = "yolo"
    from .cmd_chat import _apply_mode_override
    mode = _apply_mode_override(kernel, getattr(args, "mode", None),
                                yes=getattr(args, "yes", False))
    workspace = getattr(args, "workspace", None) or default_workspace()
    agent = create_agent(kernel, workspace)

    from ..core.background import submit_background
    job_id = submit_background(kernel, agent, task, workspace)
    console.print(f"已提交后台任务: {job_id}")
    if getattr(args, "wait", False):
        from ..core.background import wait_for_job
        console.print("等待任务完成…")
        result = wait_for_job(kernel, job_id)
        console.print(f"任务完成: {result[:500]}")
    return 0


# ===================================================================== cmd_bg

def cmd_bg(args: Any) -> int:
    """后台任务管理。"""
    bg_cmd = getattr(args, "bg_cmd", None)
    if not bg_cmd:
        console.print("用法: tuan bg list|logs|cancel|wait")
        return 1
    try:
        kernel = build_kernel()
    except Exception as exc:
        console.print(f"启动失败: {exc}")
        return 1
    config = kernel.require("config")
    from ..core.background_store import BackgroundStore
    store = BackgroundStore(config.home)
    if bg_cmd == "list":
        jobs = store.list()
        if not jobs:
            console.print("没有后台任务")
        else:
            for j in jobs:
                console.print(f"  {j.get('job_id','?')[:8]}  {j.get('status','?')}  {j.get('task','')[:60]}")
    elif bg_cmd == "logs":
        job = store.get(getattr(args, "job_id", ""))
        if job:
            console.print(json.dumps(job, indent=2, ensure_ascii=False)[:2000])
        else:
            console.print("任务未找到")
    elif bg_cmd == "cancel":
        store.update(getattr(args, "job_id", ""), status="cancelled")
        console.print("已请求取消")
    elif bg_cmd == "wait":
        from ..core.background import wait_for_job
        result = wait_for_job(kernel, getattr(args, "job_id", ""), timeout=getattr(args, "timeout", 0))
        console.print(f"{result[:500]}")
    elif bg_cmd == "shell":
        _cli_bg_shell(args)
    return 0


def _cli_bg_shell(args: Any) -> None:
    """tuan bg shell <action> [job_id] — 管理用 `!` 启动的后台 shell 任务。"""
    from ..core.background_shell import BackgroundShellManager
    manager = BackgroundShellManager()
    action = getattr(args, "action", "list")
    job_id = getattr(args, "job_id", "") or ""
    tail = getattr(args, "tail", 20)
    offset = getattr(args, "offset", 0)
    timeout = getattr(args, "timeout", 0)
    if action == "list":
        view = manager.status_dict()
        if not view.get("ok"):
            console.print(f"[错误] {view.get('error')}")
            return
        console.print(f"后台 shell 任务共 {view['total']} 个 (按状态: {view['by_status']}):")
        for j in view["jobs"]:
            console.print(
                f"  {j['job_id']:<14} {j['status']:<9} "
                f"returncode={j.get('returncode')} elapsed={j['elapsed']}s  {j['command'][:60]}")
        return
    if not job_id:
        console.print("提示: bg shell status|logs|wait|cancel 需提供 job_id (先 bg shell list)")
        return
    if action == "status":
        view = manager.status_dict(job_id)
        if not view.get("ok"):
            console.print(f"[错误] {view.get('error')}")
            return
        console.print(f"job={view['job_id']} status={view['status']} "
                      f"returncode={view.get('returncode')} elapsed={view['elapsed']}s "
                      f"pid={view.get('pid')}\n命令: {view['command']}")
    elif action == "logs":
        if offset > 0:
            view = manager.tail_since(job_id, offset=offset, limit=tail)
            if not view.get("ok"):
                console.print(f"[错误] {view.get('error')}"); return
            console.print(f"(offset={offset} 之后新增, next_offset={view['next_offset']})")
            console.print(view["text"] or "(暂无新输出)")
        else:
            console.print(manager.tail(job_id, tail))
    elif action == "wait":
        try:
            job = manager.wait(job_id, timeout=timeout or None)
        except KeyError:
            console.print(f"[错误] 后台 shell 任务 {job_id} 未找到")
            return
        console.print(f"status={job.status} returncode={job.returncode}")
        console.print(job.tail(tail))
    elif action == "cancel":
        ok = manager.cancel(job_id)
        console.print(f"[已终止] {job_id}" if ok else f"[错误] job={job_id} 不存在或已结束")
    elif action == "prune":
        removed = manager.prune_disk()
        manager.prune_finished()
        console.print(f"[已清理] 移除了 {removed} 个已结束后台任务的磁盘占位")
    else:
        console.print(f"[错误] 未知操作: {action}")


# ===================================================================== cmd_undo / cmd_impact

def cmd_undo(args: Any) -> int:
    """CLI: tuan undo [target] [--impact] — 跨进程精确回滚 / 展示账本影响半径。"""
    # `--impact` (原顶级 tuan impact): 只展示操作账本与影响半径, 不执行回滚。
    if getattr(args, "impact", False):
        return cmd_impact(args)
    from ..core.ledger import MutationLedger
    workspace = str(Path(getattr(args, "workspace", None) or default_workspace()).resolve())
    kernel = build_kernel(getattr(args, "profile", "default"))
    config = kernel.require("config")
    ledger = MutationLedger(workspace, config)
    n = ledger.load_journal()
    if n == 0:
        ui.info("  没有可回滚的账本记录 (本次/上次会话未修改文件, 或账本为空)。")
        return 0
    os.chdir(workspace)
    target = getattr(args, "target", "") or ""
    if target == "all":
        for d in ledger.undo_all():
            ui.success(d)
        ui.info("  提示: 账本仅回滚其中记录的工具级变更; git 状态请按需自行执行 git 命令整理。")
        ledger.persist()
        return 0
    if target.isdigit():
        for d in ledger.undo_last(int(target)):
            ui.success(d)
        ledger.persist()
        return 0
    if target:
        res = ledger.undo_file(target)
        if res:
            ui.success(res)
            ledger.persist()
        else:
            ui.error(f"账本中未找到涉及 {target} 的变更。")
        return 0
    for d in ledger.undo_last(1):
        ui.success(d)
    ledger.persist()
    return 0


def cmd_impact(args: Any) -> int:
    """CLI: tuan impact — 展示操作账本与影响半径。"""
    from datetime import datetime
    from ..core.ledger import MutationLedger
    workspace = str(Path(getattr(args, "workspace", None) or default_workspace()).resolve())
    kernel = build_kernel(getattr(args, "profile", "default"))
    config = kernel.require("config")
    ledger = MutationLedger(workspace, config)
    ledger.load_journal()
    if ledger.empty():
        ui.info("  操作账本为空: 尚未修改任何文件。")
        return 0
    stats = ledger.stats()
    history = ledger.history()

    ui.info("")
    ui.info("  === 影响半径 (Blast Radius) ===")
    ui.info("")
    ui.info(f"  操作总数: {stats['records']}")
    ui.info(f"  受影响文件: {stats['files_touched']} 个")

    # 文件分类统计
    ext_counts: dict[str, int] = {}
    for f in stats["files"]:
        ext = Path(f).suffix or "(no ext)"
        ext_counts[ext] = ext_counts.get(ext, 0) + 1
    if ext_counts:
        ui.info("")
        ui.info("  文件类型分布:")
        for ext, count in sorted(ext_counts.items(), key=lambda x: -x[1]):
            bar = "#" * min(count, 30)
            ui.info(f"    {ext:12s} {count:3d}  {bar}")

    # 工具使用统计
    tool_counts: dict[str, int] = {}
    for rec in history:
        t = rec["tool"]
        tool_counts[t] = tool_counts.get(t, 0) + 1
    if tool_counts:
        ui.info("")
        ui.info("  工具使用分布:")
        for tool, count in sorted(tool_counts.items(), key=lambda x: -x[1]):
            bar = "#" * min(count, 30)
            ui.info(f"    {tool:24s} {count:3d}  {bar}")

    # 时间密度直方图
    if history:
        ui.info("")
        ui.info("  活动时间线 (每 5 分钟)")
        timestamps = [rec["ts"] for rec in history]
        t_min = min(timestamps)
        bucket_sec = 300
        buckets: dict[int, int] = {}
        for ts in timestamps:
            bid = int((ts - t_min) / bucket_sec)
            buckets[bid] = buckets.get(bid, 0) + 1
        if buckets:
            max_count = max(buckets.values())
            n_buckets = max(buckets.keys()) + 1
            width = 30
            for i in range(n_buckets):
                c = buckets.get(i, 0)
                bar = "_" if c == 0 else "#" * max(1, round(c / max_count * width))
                mins = int((t_min + i * bucket_sec) / 60) % 60
                ui.info(f"    {mins:02d}min  {bar} ({c})")

    if stats["files"]:
        ui.info("")
        ui.info("  受影响文件:")
        for f in stats["files"][:30]:
            ui.info(f"    {f}")
        if len(stats["files"]) > 30:
            ui.info(f"    ...还有 {len(stats['files']) - 30} 个")

    ui.info("")
    ui.info("  最近变更时间线:")
    for rec in history[-15:]:
        ts = datetime.fromtimestamp(rec["ts"]).strftime("%H:%M:%S")
        targets = ", ".join(rec["targets"][:3])
        if len(rec["targets"]) > 3:
            targets += f" +{len(rec['targets']) - 3}"
        ui.info(f"    [{rec['id']}] {ts} {rec['tool']}: {targets}")

    ui.info("")
    ui.info(f"  --- {stats['records']} 次操作 / {stats['files_touched']} 个文件 / {len(ext_counts)} 种类型 ---")
    return 0


# ===================================================================== /diff & /undo 内部实现

def _get_ledger(agent: Any) -> Any:
    """从 agent 取出事务化操作账本。"""
    ctx = getattr(agent, "ctx", None)
    return getattr(ctx, "ledger", None) if ctx is not None else None


def _git_run(args: Any, workspace: Any, timeout: int = 10) -> Any:
    """在工作区执行 git 子命令。"""
    return subprocess.run(
        ["git"] + list(args), cwd=workspace, capture_output=True, text=True, timeout=timeout,
    )


def _cmd_diff(workspace: str, arg: str) -> None:
    """展示工作区变更摘要。"""
    os.chdir(workspace)
    flag = arg.strip().lower()
    if flag and not flag.startswith("--"):
        try:
            result = subprocess.run(
                ["git", "diff", "--", flag], capture_output=True, text=True, timeout=5,
            )
            if result.returncode == 0 and result.stdout.strip():
                ui.info(f"  diff -- {flag}:")
                ui.answer_md("```diff\n" + result.stdout.strip()[:4000] + "\n```")
            else:
                ui.info(f"  {flag} 没有变更")
        except Exception as exc:  # noqa: BLE001
            ui.error(f"git diff 失败: {exc}")
        return
    if flag == "--full":
        try:
            result = subprocess.run(
                ["git", "diff"], capture_output=True, text=True, timeout=10,
            )
            if result.stdout.strip():
                ui.answer_md("```diff\n" + result.stdout.strip()[:8000] + "\n```")
            else:
                ui.info("  工作区没有变更")
        except Exception as exc:  # noqa: BLE001
            ui.error(f"git diff 失败: {exc}")
        return
    try:
        stat = subprocess.run(
            ["git", "diff", "--stat"], capture_output=True, text=True, timeout=5,
        )
        staged = subprocess.run(
            ["git", "diff", "--cached", "--stat"], capture_output=True, text=True, timeout=5,
        )
        untracked = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard"],
            capture_output=True, text=True, timeout=5,
        )
        parts = []
        if staged.stdout.strip():
            parts.append(f"[已暂存]\n{staged.stdout.strip()}")
        if stat.stdout.strip():
            parts.append(f"[未暂存]\n{stat.stdout.strip()}")
        if untracked.stdout.strip():
            files = untracked.stdout.strip().splitlines()
            preview = files[:15]
            suffix = f"\n  … 还有 {len(files) - 15} 个" if len(files) > 15 else ""
            parts.append(f"[未追踪] {len(files)} 个文件:\n  " + "\n  ".join(preview) + suffix)
        if parts:
            ui.info("\n".join(parts))
        else:
            # git 无变更时, 回退到操作账本里最近一次 edit_file 的 diff (REPL 彩色)
            try:
                from ..core.diff_view import last_edit_diff, format_no_diff
                last = last_edit_diff(workspace)
                if last:
                    path, colored = last
                    ui.info(f"  最近一次编辑 ({path}):")
                    sys.stdout.write(colored + "\n")
                else:
                    ui.info("  " + format_no_diff())
            except Exception:  # noqa: BLE001
                ui.info("  工作区干净, 没有变更。")
    except Exception as exc:  # noqa: BLE001
        ui.error(f"git 状态查询失败: {exc}")


def _cmd_undo(workspace: str, arg: str, agent: Any) -> None:
    """精细回滚工作区变更 (事务化账本优先, git 兜底)。"""
    import subprocess
    target = arg.strip()
    ledger = _get_ledger(agent)

    if target == "--safe":
        try:
            stash_msg = f"tuan-undo-{int(time.time())}"
            result = subprocess.run(
                ["git", "stash", "push", "-m", stash_msg, "--include-untracked"],
                cwd=workspace, capture_output=True, text=True, timeout=5,
            )
            if result.returncode == 0:
                ui.success(f"已 stash 变更 ({stash_msg})。可用 git stash pop 恢复。")
            else:
                ui.info("  没有可 stash 的变更。")
        except Exception as exc:  # noqa: BLE001
            ui.error(f"stash 失败: {exc}")
        return

    if ledger is not None and not ledger.empty():
        if target == "all":
            confirm = agent.ctx.confirm if agent and agent.ctx.confirm else None
            if confirm and not confirm("将撤销账本记录的全部变更, 不可恢复。确认?"):
                ui.info("  已取消。")
                return
            for d in ledger.undo_all():
                ui.success(d)
            _git_run(["reset", "--hard", "HEAD"], workspace)
            _git_run(["clean", "-fd"], workspace)
            ledger.persist()
            return
        if target.isdigit():
            for d in ledger.undo_last(int(target)):
                ui.success(d)
            ledger.persist()
            return
        if target:
            res = ledger.undo_file(target)
            if res:
                ui.success(res)
                ledger.persist()
            else:
                ui.info(f"  账本中未找到涉及 {target} 的变更, 尝试 git 回滚…")
                r = _git_run(["checkout", "--", target], workspace)
                if r.returncode == 0:
                    ui.success(f"已回滚: {target}")
                else:
                    ui.error(f"回滚失败: {r.stderr.strip() or '未知错误'}")
            return
        for d in ledger.undo_last(1):
            ui.success(d)
        ledger.persist()
        return

    # 无账本记录: 回落到 git
    if target == "all":
        confirm = agent.ctx.confirm if agent and agent.ctx.confirm else None
        if confirm and not confirm("将撤销所有变更 (含未追踪文件), 不可恢复。确认?"):
            ui.info("  已取消。")
            return
        _git_run(["reset", "--hard", "HEAD"], workspace)
        _git_run(["clean", "-fd"], workspace)
        ui.success("已回滚所有变更并清理未追踪文件。")
        return
    if target:
        r = _git_run(["checkout", "--", target], workspace)
        if r.returncode == 0:
            ui.success(f"已回滚: {target}")
        else:
            ui.error(f"回滚失败: {r.stderr.strip() or '未知错误'}")
        return
    r = _git_run(["checkout", "--", "."], workspace)
    if r.returncode == 0:
        ui.success("已回滚所有未暂存的变更。")
    else:
        ui.error(f"回滚失败: {r.stderr.strip() or '未知错误'}")


def _cmd_impact(workspace: str, arg: str, agent: Any) -> None:
    """展示事务化操作账本与当前影响半径。"""
    from datetime import datetime
    ledger = _get_ledger(agent)
    if ledger is None:
        ui.info("  当前会话未启用操作账本 (ledger.enabled=false)。")
        return
    if ledger.empty():
        ui.info("  操作账本为空: 本次会话尚未修改任何文件。")
        return
    stats = ledger.stats()
    history = ledger.history()

    ui.info("")
    ui.info("  === 影响半径 (Blast Radius) ===")
    ui.info("")
    ui.info(f"  操作总数: {stats['records']}")
    ui.info(f"  受影响文件: {stats['files_touched']} 个")

    ext_counts: dict[str, int] = {}
    for f in stats["files"]:
        ext = Path(f).suffix or "(no ext)"
        ext_counts[ext] = ext_counts.get(ext, 0) + 1
    if ext_counts:
        ui.info("")
        ui.info("  文件类型分布:")
        for ext, count in sorted(ext_counts.items(), key=lambda x: -x[1]):
            bar = "#" * min(count, 30)
            ui.info(f"    {ext:12s} {count:3d}  {bar}")

    tool_counts: dict[str, int] = {}
    for rec in history:
        t = rec["tool"]
        tool_counts[t] = tool_counts.get(t, 0) + 1
    if tool_counts:
        ui.info("")
        ui.info("  工具使用分布:")
        for tool, count in sorted(tool_counts.items(), key=lambda x: -x[1]):
            bar = "#" * min(count, 30)
            ui.info(f"    {tool:24s} {count:3d}  {bar}")

    if history:
        ui.info("")
        ui.info("  活动时间线 (每 5 分钟)")
        timestamps = [rec["ts"] for rec in history]
        t_min = min(timestamps)
        bucket_sec = 300
        buckets: dict[int, int] = {}
        for ts in timestamps:
            bid = int((ts - t_min) / bucket_sec)
            buckets[bid] = buckets.get(bid, 0) + 1
        if buckets:
            max_count = max(buckets.values())
            n_buckets = max(buckets.keys()) + 1
            width = 30
            for i in range(n_buckets):
                c = buckets.get(i, 0)
                bar = "_" if c == 0 else "#" * max(1, round(c / max_count * width))
                mins = int((t_min + i * bucket_sec) / 60) % 60
                ui.info(f"    {mins:02d}min  {bar} ({c})")

    if stats["files"]:
        ui.info("")
        ui.info("  受影响文件:")
        for f in stats["files"][:30]:
            ui.info(f"    {f}")
        if len(stats["files"]) > 30:
            ui.info(f"    ...还有 {len(stats['files']) - 30} 个")

    ui.info("")
    ui.info("  最近变更时间线:")
    for rec in history[-15:]:
        ts = datetime.fromtimestamp(rec["ts"]).strftime("%H:%M:%S")
        targets = ", ".join(rec["targets"][:3])
        if len(rec["targets"]) > 3:
            targets += f" +{len(rec['targets']) - 3}"
        ui.info(f"    [{rec['id']}] {ts} {rec['tool']}: {targets}")

    ui.info("")
    ui.info(f"  --- {stats['records']} 次操作 / {stats['files_touched']} 个文件 / {len(ext_counts)} 种类型 ---")
