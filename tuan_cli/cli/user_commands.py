"""自定义斜杠命令 (<TUAN_HOME>/commands、<workspace>/.tuan/commands、<workspace>/.claude/commands)。

支持自定义 slash commands: 用户放一个 Markdown 文件即获得一条
/文件名 命令, 无需改 CLI 代码。frontmatter 支持 description / argument-hint;
正文是提示词模板, 支持占位符:
- $ARGUMENTS  → 整段参数原文
- $1..$9      → 按空白切分的第 N 个参数
- @<path>     → 工作区内文件的当前内容 (注入上下文, 单文件截断保护)
- !`command`  → 预执行 shell 命令, 用其 stdout 替换 (超时保护)

展开顺序固定为 @file → !`cmd` → $参数: 先解析模板级引用, 再执行动态命令,
且命令输出不再做二次展开 (防止命令结果被当作模板语法注入)。

安装 (install_user_commands): 把分发钩子包装进 cli.cmd_slash._handle_slash ——
commands.py 是禁改稳定面, 故用运行期包装注入; 命令表存模块级 _TABLE,
重复安装只刷新表格不叠加包装 (幂等)。命中用户命令则展开模板并作为一轮
新对话输入执行; 未命中回落原处理链。
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import logging
log = logging.getLogger(__name__)

# 与 SkillManager 同款 frontmatter 约定
_FRONT_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)

_MAX_FILE_INJECT = 50_000   # @file 注入的单文件字符上限 (防上下文被撑爆)
_SHELL_TIMEOUT = 15.0       # !`cmd` 预执行超时 (秒)


@dataclass(frozen=True)
class UserCommand:
    """一条用户自定义斜杠命令。"""

    name: str           # 不带斜杠的命令名 (= 文件名去 .md)
    description: str
    argument_hint: str
    body: str           # 提示词模板正文 (Markdown 命令) 或 ""
    path: Path
    kind: str = "md"    # md=提示词模板; py=Python 代码命令

    @property
    def is_py(self) -> bool:
        return self.kind == "py"


# 应用内置斜杠命令目录 (镜像 resources/skills/builtin; 解编译集成的 ZCode 等命令),
# 作为最低优先级层: 用户级/项目级命令可覆盖同名内置命令。
_BUILTIN_COMMANDS_DIR = Path(__file__).resolve().parent.parent / "resources" / "commands"


def command_dirs(config: Any, workspace: str = "") -> list[Path]:
    """指令来源: 内置 <pkg>/resources/commands → 用户级 <home>/commands → 项目级 .tuan/commands → 项目级 .claude/commands。

    末尾目录优先级最高 (加载时表[名称]被后续覆盖) —— Claude Code 的标准位置
    <workspace>/.claude/commands 放在最末, 使从 Claude Code 迁移的用户命令
    开箱即用且不违法既有 .tuan 语义。内置层放在最前, 用户/项目命令可覆盖。
    """
    dirs: list[Path] = []
    dirs.append(_BUILTIN_COMMANDS_DIR)
    home = getattr(config, "home", None)
    if home is None:
        from ..config.loader import home_dir
        home = home_dir()
    dirs.append(Path(home) / "commands")
    if workspace:
        # 审计 P1-08: 工作区级命令目录 (尤其 .claude/commands) 是
        # 「仓库内可写内容 -> 代码执行」的注入面 (clone 恶意仓库 + 一个看似
        # 无害的 slash 命令 = RCE), 默认**不加载**; 仅当用户显式开启
        # (TUAN_LOAD_WORKSPACE_COMMANDS=1 或 config commands.load_workspace=true)
        # 时才加载。用户级 <home>/commands 不受影响。
        enabled = os.environ.get("TUAN_LOAD_WORKSPACE_COMMANDS", "") == "1"
        if not enabled:
            try:
                enabled = bool(config.get("commands.load_workspace", False))
            except Exception as exc:  # noqa: BLE001
                log.debug("user_commands.command_dirs(): 非致命异常已忽略"
                          "(设计内降级, 不改控制流): %s", exc)
        if enabled:
            dirs.append(Path(workspace) / ".tuan" / "commands")
            dirs.append(Path(workspace) / ".claude" / "commands")
    return dirs


def parse_command(path: Path) -> Optional[UserCommand]:
    """解析单个 commands/*.md 或 commands/*.py; name 取 frontmatter 或回落文件名; 失败返回 None。"""
    kind = "py" if path.suffix.lower() == ".py" else "md"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    meta: dict[str, str] = {}
    body = text
    m = _FRONT_RE.match(text)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
        body = text[m.end():]
    name = meta.get("name", "").strip() or path.stem
    if not re.fullmatch(r"[a-zA-Z0-9_\-]+", name):
        return None  # 非法命令名 (会破坏 /name 匹配), 跳过
    return UserCommand(
        name=name,
        description=meta.get("description", "").strip() or f"自定义命令 /{name}",
        argument_hint=meta.get("argument-hint", "").strip(),
        body=body.strip() if kind == "md" else "",
        path=path,
        kind=kind,
    )


def load_user_commands(config: Any, workspace: str = "") -> dict[str, UserCommand]:
    """扫描两级目录构建命令表 (.md 模板 + .py 代码命令); 项目级覆盖同名用户级。"""
    table: dict[str, UserCommand] = {}
    for d in command_dirs(config, workspace):
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.md")) + sorted(d.glob("*.py")):
            uc = parse_command(p)
            if uc is not None:
                table[uc.name] = uc
    return table


def expand_command(uc: UserCommand, arg: str, workspace: str = "",
                   extra_env: Optional[dict[str, str]] = None) -> str:
    """把模板展开成最终提示词 (@file → !`cmd` → $ARGUMENTS/$N)。"""
    text = uc.body

    # 1) @<path>: 注入工作区文件内容 (相对路径; 不存在则原样保留)
    def _read_file(m: re.Match[str]) -> str:
        rel = m.group(1).strip()
        p = Path(rel)
        if not p.is_absolute():
            p = Path(workspace) / rel if workspace else p
        try:
            content = p.read_text(encoding="utf-8")
        except OSError:
            return m.group(0)
        if len(content) > _MAX_FILE_INJECT:
            content = content[:_MAX_FILE_INJECT] + f"\n…[截断, 原文 {len(content)} 字符]"
        return f"<file path=\"{rel}\">\n{content}\n</file>"

    text = re.sub(r"@([^\s`]+)", _read_file, text)

    # 2) !`cmd`: 预执行并嵌入 stdout (失败/超时以占位说明呈现, 不中断)
    def _run_shell(m: re.Match[str]) -> str:
        cmd = m.group(1).strip()
        if not cmd:
            return ""
        try:
            from ..core.proc import run_with_tree_kill
            proc = run_with_tree_kill(
                cmd, shell=True, capture_output=True, text=True,
                cwd=workspace or None, timeout=_SHELL_TIMEOUT,
                env={**os.environ, **(extra_env or {})},
            )
            out = (proc.stdout or "").strip()
            err = (proc.stderr or "").strip()
            if out:
                return out
            if err:
                return f"(stderr) {err}"
            return "(无输出)"
        except subprocess.TimeoutExpired:
            return f"(命令超时 {_SHELL_TIMEOUT:.0f}s)"
        except Exception as exc:  # noqa: BLE001
            return f"(命令执行失败: {exc})"

    text = re.sub(r"!`([^`]*)`", _run_shell, text)

    # 3) 参数替换 ($N 先于 $ARGUMENTS, 防止整段参数里出现 "$1" 字样被二次替换)
    parts = arg.split()
    for i in range(9, 0, -1):
        text = text.replace(f"${i}", parts[i - 1] if len(parts) >= i else "")
    text = text.replace("$ARGUMENTS", arg.strip())
    return text.strip()


# ------------------------------------------------------------------ 安装进分发链

_TABLE: dict[str, UserCommand] = {}
_DISABLED: set[str] = set()   # 运行期停用的命令名 (热插拔: disable 即拔出)


def _run_py_command(uc: UserCommand, arg: str, agent: Any, config: Any,
                    workspace: str) -> bool:
    """执行 Python 代码命令: 加载模块并调用 run(args, agent, config, workspace)。

    模块内可定义 __doc__ / description 覆盖 frontmatter; run 返回 False 表示
    命令未处理 (回落原分发链)。import 失败会向 ui 报错而非崩溃。
    """
    import types

    from tuan_cli.cli import commands as _cmds

    _ui = _cmds.ui

    try:
        text = uc.path.read_text(encoding="utf-8")
    except OSError as exc:
        _ui.error(f"/{uc.name}: 无法读取命令模块: {exc}")
        return True
    m = _FRONT_RE.match(text)
    if m:
        text = text[m.end():]
    mod = types.ModuleType(f"tuan_user_cmd_{uc.name}")
    mod.__file__ = str(uc.path)
    try:
        code = compile(text, str(uc.path), "exec")
        exec(code, mod.__dict__)  # noqa: S102 — 用户本机显式安装的命令
    except Exception as exc:  # noqa: BLE001
        _ui.error(f"/{uc.name}: 命令模块加载失败: {exc}")
        return True
    fn = getattr(mod, "run", None)
    if not callable(fn):
        _ui.error(f"/{uc.name}: 缺少可调用的 run(args, agent, config, workspace) 函数")
        return True
    try:
        return bool(fn(arg, agent, config, workspace))
    except Exception as exc:  # noqa: BLE001
        _ui.error(f"/{uc.name}: 执行出错: {exc}")
        return True


def install_user_commands(agent: Any, config: Any, workspace: str = "") -> int:
    """加载命令表并确保 _handle_slash 已被包装 (幂等)。返回装上的命令数。"""
    global _TABLE
    _TABLE = load_user_commands(config, workspace)

    # 双分派面修复: cli.commands 是 PEP 562 惰性门面, 给它赋值 _handle_slash
    # 只会落在门面模块的 __dict__ 上, cmd_slash 真身仍是未包装版本 ——
    # TUI 的 command_in_tui 又是从 cmd_slash 直接 import 的, 于是自定义命令
    # 在门面侧被包装展开一次、在真身侧再走一次, 表现为 "/" 命令重复执行。
    # 现在包装真身, 并让门面指向同一个已包装对象, 两条链收敛为单一分派面。
    import tuan_cli.cli.cmd_slash as _slash_mod

    orig = getattr(_slash_mod._handle_slash, "_tuan_orig", None) or _slash_mod._handle_slash
    if not getattr(_slash_mod._handle_slash, "_tuan_wrapped", False):
        def _patched(cmd_text: str, agent_: Any, config_: Any, workspace_: str) -> bool:
            parts = cmd_text.strip().split(None, 1)
            head = parts[0].lower() if parts else ""
            arg = parts[1] if len(parts) > 1 else ""
            name = head[1:] if head.startswith("/") else ""
            uc = _TABLE.get(name) if name else None
            if uc is None or name in _DISABLED:
                return bool(orig(cmd_text, agent_, config_, workspace_))
            if uc.is_py:
                return _run_py_command(uc, arg, agent_, config_, workspace_)
            expanded = expand_command(uc, arg, workspace_)
            # 复用主循环的 UI 实例与回合执行器: REPL 下与普通输入完全同路径;
            # TUI 下经 TuiUI 桥接进渲染层 (不再裸写 console 污染 alternate screen)。
            # 经惰性门面取回合执行器: 与旧实现同路径, 测试/宿主可在此注入替换。
            from . import commands as _cmds
            _run_turn = _cmds._run_turn
            _slash_mod.ui.info(f"/{uc.name} (自定义命令) 已展开, 开始执行…")
            _run_turn(agent_, expanded, config_)
            return True

        _patched._tuan_orig = orig          # type: ignore[attr-defined]
        _patched._tuan_wrapped = True       # type: ignore[attr-defined]
        _slash_mod._handle_slash = _patched  # type: ignore[assignment]
        import tuan_cli.cli.commands as _cmds
        _cmds._handle_slash = _patched

    _sync_ui_lists(_TABLE)
    return len(_TABLE)


# ------------------------------------------------------------------ 运行期管理 (热插拔)

def reload_user_commands(config: Any, workspace: str = "") -> int:
    """运行期重载命令表 (不重启 TUI): 新增/修改的 .md/.py 立即生效。"""
    global _TABLE
    _TABLE = load_user_commands(config, workspace)
    _sync_ui_lists(_TABLE)
    return len(_TABLE)


def set_command_enabled(name: str, enabled: bool) -> Optional[bool]:
    """启用/停用一条命令; 命令不存在返回 None。返回最新状态。"""
    if name not in _TABLE:
        return None
    if enabled:
        _DISABLED.discard(name)
    else:
        _DISABLED.add(name)
    return name not in _DISABLED


def describe_commands() -> list[dict[str, Any]]:
    """命令全景 (供 /commands list 渲染)。"""
    out: list[dict[str, Any]] = []
    for name, uc in sorted(_TABLE.items()):
        out.append({
            "name": name,
            "kind": uc.kind,
            "description": uc.description,
            "argument_hint": uc.argument_hint,
            "path": str(uc.path),
            "enabled": name not in _DISABLED,
        })
    return out


def _sync_ui_lists(table: dict[str, UserCommand]) -> None:
    """把用户命令追加进输入栏补全与 /help 帮助文本 (各一次性, 幂等)。"""
    names = [f"/{uc.name}" for uc in sorted(table.values(), key=lambda c: c.name)]
    if not names:
        return
    try:
        from ..ui import repl as _repl
        new = [n for n in names if n not in _repl._SLASH_COMMANDS]
        _repl._SLASH_COMMANDS.extend(new)
    except Exception as exc:  # noqa: BLE001
        log.warning("_sync_ui_lists(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
    # /help 追加段落 (只在首次安装时拼一次, 用标记防重复)
    import tuan_cli.cli.commands as _cmds
    marker = "\n\n## 自定义斜杠命令"
    if marker not in _cmds._HELP:
        lines = ["", "", "自定义斜杠命令 (<TUAN_HOME>/commands、<工作区>/.tuan/commands、<工作区>/.claude/commands 的 *.md):"]
        for n in names:
            uc = table[n[1:]]
            hint = f" [{uc.argument_hint}]" if uc.argument_hint else ""
            lines.append(f"  {n}{hint}  {uc.description}")
        _cmds._HELP += marker + "\n".join(lines)
