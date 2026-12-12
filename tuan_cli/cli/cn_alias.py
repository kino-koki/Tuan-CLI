"""简体中文快捷命令别名 (~汉字)。

设计目标 (按维护者要求): 让简体中文用户用**最短的中文词**直达命令, 格式为
``~`` + 官方中文快捷词, 例如 ``~帮助`` → ``/help``、``~模型`` → ``/model``。

约定
----
1. **仅简体中文生效**: UI 语言不是 ``zh-CN`` 时, 本模块一律不翻译, 把输入原样
   交回调用方 (英文/其他语种仍用 ``/command``), 避免出现"英文界面里 ``~`` 也被
   吞掉"的意外。
2. **前缀固定为 ``~``**: 中文输入法下 ``~`` (波浪号) 易输入、且不会与普通对话
   冲突; 只有 ``~`` 紧跟一个已知中文词时才翻译, 其余原样返回。
3. **纯映射, 无副作用**: 本模块只做字符串 → 斜杠命令的转换, 不执行命令、不
   导入重量级模块, 便于被 REPL / TUI / 测试共用。

用法::

    >>> from tuan_cli.cli.cn_alias import expand_cn_alias, is_cn_alias_candidate
    >>> is_cn_alias_candidate("~帮助")           # 简体中文下为 True
    True
    >>> expand_cn_alias("~模型 gpt-4o")
    '/model gpt-4o'
    >>> expand_cn_alias("~未知词")                # 未知: 原样返回, 调用方提示
    '~未知词'
"""

from __future__ import annotations

# 官方中文快捷词 -> 规范斜杠命令名 (不含前导 `/`)。
# 只收录高频/核心命令; 覆盖 CORE_SLASH_COMMANDS 并适当补充常用专家命令。
# 词条保持简短 (1~4 字), 便于记忆与敲击。
_ALIASES: dict[str, str] = {
    # —— 核心层 ——
    "帮助": "help",
    "模型": "model",
    "模式": "mode",
    "记忆": "memory",
    "清屏": "clear",
    "清空": "clear",
    "新": "new",
    "新会话": "new",
    "压缩": "compact",
    "上下文": "context",
    "花费": "cost",
    "成本": "cost",
    "用量": "usage",
    "撤销": "undo",
    "差异": "diff",
    "导出": "export",
    "退出": "exit",
    "状态": "status",
    "工具": "tools",
    "技能": "skills",
    "计划": "plan",
    "网页": "web",
    # —— 常用专家层 ——
    "恢复": "resume",
    "继续": "resume",
    "检查": "doctor",
    "权限": "permissions",
    "沙箱": "sandbox",
    "安全审查": "security-review",
    "代码审查": "code-review",
    "审查": "review",
    "子代理": "subagent",
    "任务": "tasks",
    "后台": "background",
    "主题": "theme",
    "语言": "language",
    "初始化": "init",
    "日志": "log",
    "调试": "debug",
    "提供方": "provider",
    "统计": "stats",
    "路线": "route",
    "简化": "simplify",
    "检查点": "checkpoint",
    "交接": "handoff",
}

# 别名表只读视图, 供帮助/补全/文档生成使用。
CN_ALIASES: dict[str, str] = dict(_ALIASES)


def _current_language_is_zh_cn() -> bool:
    """当前 UI 语言是否为简体中文 (别名仅在 zh-CN 下生效)。"""
    try:
        from ..i18n import get_language, normalize_language
        return normalize_language(get_language()) == "zh-CN"
    except Exception:  # noqa: BLE001 - i18n 不可用时保守地不启用
        return False


def is_cn_alias_active() -> bool:
    """别名机制是否对当前会话生效 (简体中文界面)。"""
    return _current_language_is_zh_cn()


def is_cn_alias_candidate(line: str) -> bool:
    """line 是否「看起来像」一个中文别名输入 (以 ``~`` 开头且界面为简体中文)。

    注意: 只判断形状, 不保证词条已知; 未知词由 ``expand_cn_alias`` 原样返回,
    调用方据此提示用户。
    """
    s = line.strip()
    return s.startswith("~") and len(s) > 1 and is_cn_alias_active()


def expand_cn_alias(line: str) -> str:
    """把 ``~中文词 [参数...]`` 翻译成 ``/命令 [参数...]``。

    - 不是 ``~`` 输入, 或界面非简体中文 → 原样返回 ``line``。
    - 已知词条 → 返回规范斜杠命令 (保留其后的参数)。
    - 未知词条 → 原样返回 ``line`` (仍以 ``~`` 开头, 供调用方识别并提示)。
    """
    s = line.strip()
    if not s.startswith("~") or not is_cn_alias_active():
        return line
    body = s[1:].strip()
    if not body:
        return line
    # 首个空白前是中文词, 其后是参数 (可含空格)。
    word, _, arg = body.partition(" ")
    canonical = _ALIASES.get(word)
    if canonical is None:
        return line
    arg = arg.strip()
    return f"/{canonical} {arg}" if arg else f"/{canonical}"


def alias_help_text() -> str:
    """生成中文快捷命令一览 (供 ``~帮助``/文档引用)。"""
    lines = ["简体中文快捷命令 (输入 ~词 即可, 例: ~帮助):"]
    items = sorted(_ALIASES.items(), key=lambda kv: kv[1])
    for word, cmd in items:
        lines.append(f"  ~{word:<4} → /{cmd}")
    return "\n".join(lines)
