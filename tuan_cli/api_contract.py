"""API 冻结候选面的机器可读契约 (v0.5.x → 1.0 准备)。

为什么存在:
    ``docs/API_FREEZE.md`` 用自然语言声明了冻结范围, 但**自然语言不会在 CI
    里报警**。一个端点被删、一个插件方法被改名、一个配置键被挪走, 都可能
    静默通过全部功能测试。冻结的前提是能回答三个问题:

      1. 我的对外契约面到底是什么?      -> :func:`collect_contract`
      2. 它有没有被破坏性改动?          -> :func:`compare_contract`
      3. 变了以后旧客户端还能不能活?    -> ``tests/test_api_contract.py``

    本模块只做**静态提取 + 快照比对**, 不 import Web 服务、不起线程、不联网,
    因此可以被 ``scripts/``、``tuan doctor``、pytest、CI 同时消费。
    顶层常量 (API_VERSION / CONTRACT_SCHEMA_VERSION) 刻意保持极轻,
    ``tuan_cli.web.server`` 会 import 它们, 不得在这里放重依赖。

治理口径 (与 docs/API_FREEZE.md 一致):
    * **只增不改**: 新增端点 / 导出 / 配置键 / 方法一律允许;
    * **删除或改签名 = 破坏性**: 必须走 deprecation window (>= 1 个小版本),
      并在显式 ``--update`` 更新快照时于 CHANGELOG 记录, CI 才放行;
    * 快照文件 ``bench/api-contract.json`` 是冻结基线, 随仓库版本一起走。

用法::

    from tuan_cli.api_contract import collect_contract, compare_contract
    report = compare_contract(collect_contract())
    if not report["ok"]:
        raise SystemExit(report["breaking"])

    python scripts/api_contract.py --check      # CI 门禁
    python scripts/api_contract.py --update     # 显式推进基线
"""
from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any, Iterable

# Web API 的主版本。冻结后: 只增端点、不改既有语义; 破坏性变更必须升 v2。
# 这是响应头 ``X-Tuan-API-Version`` 与 ``/api/meta`` 的单一来源。
API_VERSION = "1"
# 契约快照格式版本。只有提取逻辑/字段结构变化时才 +1, 且必须走 --update。
CONTRACT_SCHEMA_VERSION = 1
# 端点清单文档 (人读), 由本模块生成并被 --check 校验, 防止文档漂移。
ENDPOINTS_DOC = "docs/API_ENDPOINTS.md"
BASELINE = "bench/api-contract.json"
# 弃用登记: 删除冻结条目前的唯一合法通道 (docs/API_FREEZE.md 的 deprecation window)。
DEPRECATIONS = "bench/api-deprecations.json"

#: 参与冻结比对的契约面。新增面必须同步加进 collect_contract 与 compare_contract。
FACES: tuple[str, ...] = (
    "web_api",
    "package_exports",
    "config_schema",
    "plugin_contract",
    "safety_redline",
    "cli_surface",
    # ROADMAP §2 / API_FREEZE_REVIEW.md D 组: 冻结前补齐的三个面。
    "tool_protocol",
    "persistence_formats",
    "ecosystem_bridge",
)

#: docs/API_FREEZE.md 第 2 节声明冻结的判定函数, 缺一个就是契约破坏。
SAFETY_REDLINE_FROZEN: tuple[str, ...] = (
    "is_hard_redline", "is_redline", "is_extreme",
    "has_dangerous_recursive_rm", "has_recursive_rm", "has_force_push",
    "has_win_recursive_delete", "has_system_shutdown",
    "has_rsync_delete_target", "has_auth_overwrite",
    "is_benign_dev_command",
)

#: docs/API_FREEZE.md 第 1 节声明冻结的包级导出。
PACKAGE_EXPORTS_FROZEN: tuple[str, ...] = (
    "__version__", "APP_NAME", "CLI_NAME",
    "Kernel", "Plugin", "plugin", "ServiceContainer", "MiddlewareEventBus",
)

_METHODS = {"do_GET": "GET", "do_POST": "POST", "do_PUT": "PUT",
            "do_DELETE": "DELETE"}


def repo_root() -> Path:
    """返回仓库根目录 (本文件位于 <root>/tuan_cli/api_contract.py)。"""
    return Path(__file__).resolve().parent.parent


def _parse(path: Path) -> ast.Module:
    if not path.is_file():
        raise FileNotFoundError(f"契约源文件缺失: {path}")
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _signature(name: str, node: ast.FunctionDef) -> str:
    """把函数签名归一为 ``name(arg,arg)`` (参数名与顺序是冻结面)。"""
    args = [a.arg for a in node.args.posonlyargs] + [a.arg for a in node.args.args]
    return f"{name}({','.join(args)})"


def _web_api(root: Path) -> list[str]:
    """从 ``web/server.py`` 的 do_* 分派里静态抽 ``METHOD /api/path``。

    只认 ``if path == "/api/..."`` 的字面量比较: 这种写法正是当前 94 个端点
    的权威来源, 不需要起服务、不需要 import 任何 Web 模块。新增端点只要
    沿用同一写法就会自动进入快照; 换成动态路由而不更新提取逻辑会让端点
    从快照里消失, 被 --check 判为破坏性 —— 这是刻意的 fail-closed。
    """
    tree = _parse(root / "tuan_cli" / "web" / "server.py")
    found: set[str] = set()
    for node in ast.walk(tree):
        if not (isinstance(node, ast.ClassDef) and node.name == "_WebHandler"):
            continue
        for meth in node.body:
            if not isinstance(meth, ast.FunctionDef) or meth.name not in _METHODS:
                continue
            verb = _METHODS[meth.name]
            for sub in ast.walk(meth):
                if not (isinstance(sub, ast.Compare)
                        and isinstance(sub.left, ast.Name)
                        and sub.left.id == "path"):
                    continue
                for op, cmp in zip(sub.ops, sub.comparators):
                    if (isinstance(op, ast.Eq)
                            and isinstance(cmp, ast.Constant)
                            and isinstance(cmp.value, str)
                            and cmp.value.startswith("/api/")):
                        found.add(f"{verb} {cmp.value}")
    return sorted(found)


def _package_exports(root: Path) -> list[str]:
    tree = _parse(root / "tuan_cli" / "__init__.py")
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
            return sorted(ast.literal_eval(node.value))
    raise ValueError("tuan_cli/__init__.py 缺少 __all__ —— 冻结面不可为空")


def _config_schema(root: Path) -> list[str]:
    path = root / "config.schema.json"
    if not path.is_file():
        raise FileNotFoundError(f"契约源文件缺失: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    props = data.get("properties")
    if not isinstance(props, dict) or not props:
        raise ValueError("config.schema.json 的 properties 为空 —— 冻结面不可为空")
    return sorted(props)


def _plugin_contract(root: Path) -> list[str]:
    tree = _parse(root / "tuan_cli" / "core" / "kernel.py")
    out: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
            out.add(_signature(node.name, node))
        elif isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            out.add(node.name)
            for meth in node.body:
                if isinstance(meth, ast.FunctionDef) and not meth.name.startswith("_"):
                    out.add(_signature(f"{node.name}.{meth.name}", meth))
    return sorted(out)


def _safety_redline(root: Path) -> list[str]:
    tree = _parse(root / "tuan_cli" / "ext" / "safety_redline.py")
    funcs = {n.name: _signature(n.name, n) for n in tree.body
             if isinstance(n, ast.FunctionDef)}
    missing = [n for n in SAFETY_REDLINE_FROZEN if n not in funcs]
    if missing:
        raise ValueError(f"冻结的判定函数缺失: {missing}")
    return sorted(funcs[n] for n in SAFETY_REDLINE_FROZEN)


def _cli_surface(root: Path) -> dict[str, list[str]]:
    """CLI 表面: 斜杠命令名 + 子命令名 (与 verify_doc_numbers 同一权威源)。

    这里的 import 是**惰性**的 (放在函数内), 保证 ``tuan_cli.web.server``
    只 import 本模块的常量时不会连带拉起整套 CLI 注册。
    """
    import sys
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from tuan_cli.cli.cmd_slash import SLASH_COMMAND_NAMES  # noqa: WPS433
    from tuan_cli.cli import parser as cli_parser  # noqa: WPS433
    slash = sorted(set(SLASH_COMMAND_NAMES))
    top = cli_parser.build_parser()
    subs: set[str] = set()
    for action in top._actions:  # noqa: SLF001 - argparse 无公开 API
        sp = getattr(action, "_name_parser_map", None)
        if isinstance(sp, dict):
            subs.update(sp.keys())
    if not slash or not subs:
        raise ValueError("CLI 表面为空 —— 冻结面不可为空")
    return {"slash_commands": slash, "subcommands": sorted(subs)}


def _tool_protocol(root: Path) -> list[str]:
    """内置工具名与暴露档位 (``tuan_cli/tools/tiers.py`` 是权威清单)。

    ``CORE_TOOLS`` / ``DEFERRED_TOOLS`` 是模型可见的工具名集合,
    ``EXPOSURE_MODES`` 是 ``--tools`` 的档位键 —— 改名/删除会破坏调用方脚本,
    因此纳入冻结。extended 档运行时派生, 不静态列 (注释里已说明)。
    """
    tree = _parse(root / "tuan_cli" / "tools" / "tiers.py")
    out: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            name, value = node.target.id, node.value
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name):
            name, value = node.targets[0].id, node.value
        else:
            continue
        if (isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
                and value.func.id == "frozenset" and value.args
                and isinstance(value.args[0], ast.Set)
                and name in ("CORE_TOOLS", "DEFERRED_TOOLS")):
            prefix = "core_tool" if name == "CORE_TOOLS" else "deferred_tool"
            for el in value.args[0].elts:
                if isinstance(el, ast.Constant) and isinstance(el.value, str):
                    out.add(f"{prefix}:{el.value}")
        if name == "EXPOSURE_MODES" and isinstance(value, ast.Dict):
            for key in value.keys:
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    out.add(f"exposure:{key.value}")
        if name == "DEFAULT_EXPOSURE" and isinstance(value, ast.Constant) \
                and isinstance(value.value, str):
            out.add(f"default_exposure:{value.value}")
    if len(out) < 20:
        raise ValueError("tools/tiers.py 的工具名提取为空 —— 冻结面不可为空")
    return sorted(out)


def _persistence_formats(root: Path) -> list[str]:
    """``~/.tuan`` 下三种磁盘格式的字段清单 (静态抽 dict 字面量的键)。

    - ``sessions/<id>.jsonl``: ``SessionStore.append`` 的固定列
    - ``security-audit.jsonl``: ``AuditRecord.to_dict`` 的全部列 (HMAC 链字段)
    - ``web_sessions.json``: ``_serializable()`` 返回字典的键 —— **这才是落盘格式**。
      内存里的 ``_SESSIONS[sid]`` 还带 ``lock`` / ``agent`` / ``forked_from``,
      但 ``save_sessions()`` 会把它们过滤掉; 以内存结构为口径会把
      ``forked_from`` 误列成磁盘字段 (实测修正)。

    删字段 = 旧文件读不出来 = 破坏性, 因此按 ``来源:字段`` 逐条快照。
    """
    out: set[str] = set()

    def dict_keys(node: ast.AST) -> list[str]:
        keys: list[str] = []
        for sub in ast.walk(node):
            if isinstance(sub, ast.Dict):
                keys = [k.value for k in sub.keys
                        if isinstance(k, ast.Constant)
                        and isinstance(k.value, str)]
                break
        return keys

    # 1) session JSONL
    tree = _parse(root / "tuan_cli" / "memory" / "sessions.py")
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "append":
            keys = [k for k in dict_keys(node) if k in ("ts", "type")]
            if keys:
                out.update(f"session.jsonl:{k}" for k in keys)
    # 2) 安全审计 JSONL
    tree = _parse(root / "tuan_cli" / "core" / "security_auditor.py")
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "to_dict":
            keys = dict_keys(node)
            if "seq" in keys and "record_hash" in keys:
                out.update(f"audit.jsonl:{k}" for k in keys)
    # 3) Web 会话快照: 以 _serializable 的返回字段为权威 (落盘格式)
    tree = _parse(root / "tuan_cli" / "web" / "_common.py")
    for node in ast.walk(tree):
        if not (isinstance(node, ast.FunctionDef)
                and node.name == "_serializable"):
            continue
        for sub in ast.walk(node):
            if not (isinstance(sub, ast.Return)
                    and isinstance(sub.value, ast.Dict)):
                continue
            keys = [k.value for k in sub.value.keys
                    if isinstance(k, ast.Constant)
                    and isinstance(k.value, str)]
            if "id" in keys and "messages" in keys:
                out.update(f"web_sessions.json:{key}" for key in keys)
    if len(out) < 15:
        raise ValueError(f"持久化格式字段提取过少 ({len(out)}) —— 提取逻辑可能失效")
    return sorted(out)


#: 生态桥接格式里参与冻结的固定文件名 (从实现里的字符串常量提取)。
_ECOSYSTEM_FILE_MARKERS: tuple[str, ...] = (
    "SKILL.md", "SOUL.md", ".mcp.json", "config.yaml",
    ".claude", ".claude-plugin", ".hermes",
    ".claude/skills", ".claude/agents", ".claude/commands",
)


def _ecosystem_bridge(root: Path) -> list[str]:
    """``tuan ecosystem`` 双向搬运的目录/文件名契约。

    来源: ``ecosystem/detect.py`` 的模块级路径/键名常量 (``const:`` 前缀)
    + 三个桥接模块里出现的
    固定文件名。改目录名会让第三方按旧标准放的技能/Agent/MCP 配置读不到,
    所以纳入冻结; 新增格式允许, 删除/改名走 deprecation window。
    """
    out: set[str] = set()
    tree = _parse(root / "tuan_cli" / "ecosystem" / "detect.py")
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            name, value = node.target.id, node.value
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name):
            name, value = node.targets[0].id, node.value
        else:
            continue
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            out.add(f"const:{name}={value.value}")
    for rel in ("ecosystem/skills_bridge.py", "ecosystem/agents_bridge.py",
                "ecosystem/mcp_import.py"):
        # 用 AST 取精确的字符串常量, 不用正则: 三引号 docstring 会让正则
        # 吞掉整段文本, 把文件名误判成命中 (实测过, 改为 AST 后确定)。
        tree = _parse(root / "tuan_cli" / rel)
        # 变量名别复用上面 ``for node in tree.body`` 的 node: 那里是 stmt,
        # ast.walk 产出的是 AST, mypy 会判成类型冲突。
        for subnode in ast.walk(tree):
            if (isinstance(subnode, ast.Constant)
                    and isinstance(subnode.value, str)
                    and subnode.value in _ECOSYSTEM_FILE_MARKERS):
                out.add(f"file:{Path(rel).name}:{subnode.value}")
    if len(out) < 12:
        raise ValueError(f"生态桥接格式提取过少 ({len(out)}) —— 提取逻辑可能失效")
    return sorted(out)


def collect_contract(root: Path | None = None) -> dict[str, Any]:
    """静态收集全部冻结候选面, 输出确定性 (排序后) 的字典。"""
    r = root or repo_root()
    from . import __version__  # 顶层不 import, 避免循环
    return {
        "schema_version": CONTRACT_SCHEMA_VERSION,
        "api_version": API_VERSION,
        "server_version": __version__,
        "faces": {
            "web_api": _web_api(r),
            "package_exports": _package_exports(r),
            "config_schema": _config_schema(r),
            "plugin_contract": _plugin_contract(r),
            "safety_redline": _safety_redline(r),
            "cli_surface": _cli_surface(r),
            "tool_protocol": _tool_protocol(r),
            "persistence_formats": _persistence_formats(r),
            "ecosystem_bridge": _ecosystem_bridge(r),
        },
    }


def _flat(faces: dict[str, Any], prefix: str = "") -> dict[str, list[str]]:
    """把嵌套面摊平成 ``name -> sorted list``, 便于统一做子集比对。"""
    out: dict[str, list[str]] = {}
    for key, value in faces.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict):
            out.update(_flat(value, name + "."))
        elif isinstance(value, list):
            out[name] = list(value)
        else:
            raise ValueError(f"契约面 {name} 类型异常: {type(value).__name__}")
    return out


def version_tuple(text: str) -> tuple[int, int, int]:
    """解析 ``MAJOR.MINOR[.PATCH]`` (0.5 / 0.5.5 都接受)。"""
    parts = (text or "").strip().split(".")
    if len(parts) not in (2, 3) or not all(x.isdigit() for x in parts):
        raise ValueError(f"非法版本号: {text!r}")
    nums = [int(x) for x in parts]
    return nums[0], nums[1], nums[2] if len(nums) == 3 else 0


def load_deprecations(root: Path | None = None) -> dict[str, Any]:
    """读弃用登记; 文件不存在视为空登记 (新仓库默认零弃用)。"""
    r = root or repo_root()
    path = r / DEPRECATIONS
    if not path.is_file():
        return {"schema_version": 1, "entries": []}
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    entries = data.get("entries")
    if not isinstance(entries, list):
        raise ValueError(f"{DEPRECATIONS} 的 entries 不是列表")
    return data


def deprecation_index(
        root: Path | None = None) -> dict[tuple[str, str], dict[str, Any]]:
    """把弃用登记摊成 ``{(face, item): entry}`` 索引, 供运行时 O(1) 查询。

    登记文件在源码树里存在; 作为 wheel 安装后若不在包内则降级为空索引
    (发布包不应带着未清理的弃用条目), 不影响任何请求。
    """
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for entry in load_deprecations(root).get("entries", []):
        face, item = entry.get("face"), entry.get("item")
        if isinstance(face, str) and isinstance(item, str):
            out[(face, item)] = entry
    return out


def deprecation_headers(
        face: str,
        item: str,
        index: dict[tuple[str, str], dict[str, Any]] | None = None,
        root: Path | None = None,
        current_version: str | None = None) -> dict[str, str]:
    """若 ``(face, item)`` 已登记弃用, 返回应附加到响应的头。

    这让「登记弃用」自动闭环: 不用逐个端点手写 ``DeprecationWarning``,
    客户端也能从 ``X-Tuan-Deprecated`` 读到 since / remove_in 与窗口状态。
    只增响应头, **不改任何载荷**, 因此对既有客户端零破坏。
    """
    idx = deprecation_index(root) if index is None else index
    entry = idx.get((face, item))
    if not entry:
        return {}
    if current_version is None:
        from . import __version__  # 顶层不 import, 避免循环
        current_version = __version__
    expired = deprecation_window_satisfied(entry, current_version)
    return {
        "X-Tuan-Deprecated": (
            f"since={entry.get('since', '')}; "
            f"remove_in={entry.get('remove_in', '')}"),
        "X-Tuan-Deprecation-Window": "expired" if expired else "active",
    }


def save_deprecations(data: dict[str, Any], root: Path | None = None) -> Path:
    r = root or repo_root()
    path = r / DEPRECATIONS
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2,
                               sort_keys=True) + "\n", encoding="utf-8")
    return path


def deprecation_window_satisfied(entry: dict[str, Any],
                                 current_version: str) -> bool:
    """至少跨一个**小版本** (0.3.x -> 0.4.x)、且已到 remove_in 才允许移除。

    同时要求登记带 reason 与 CHANGELOG 锚点 —— 没有公告的弃用不算数。
    """
    try:
        since = version_tuple(entry.get("since", ""))
        remove_in = version_tuple(entry.get("remove_in", ""))
        cur = version_tuple(current_version)
    except (ValueError, TypeError):
        return False
    if not entry.get("reason") or not entry.get("changelog"):
        return False
    if since >= remove_in:
        return False
    if (since[0], since[1]) >= (cur[0], cur[1]):
        return False   # 同一个 0.5.x 周期内不能删
    return cur >= remove_in


def _removal_permitted(face: str, item: str,
                       deprecations: dict[str, Any] | None,
                       current_version: str | None) -> bool:
    if not deprecations or not current_version:
        return False
    for entry in deprecations.get("entries", []):
        if (entry.get("face") == face and entry.get("item") == item
                and deprecation_window_satisfied(entry, current_version)):
            return True
    return False


def compare_contract(current: dict[str, Any],
                     baseline: dict[str, Any],
                     deprecations: dict[str, Any] | None = None,
                     current_version: str | None = None) -> dict[str, Any]:
    """只增不改: 快照里任何条目消失/改签名 = 破坏性, 新增 = 允许。

    返回 ``{"ok", "breaking", "additions", "unchanged"}``; breaking 非空即
    应让 CI 失败。``schema_version`` 变化单独报, 不混进 breaking (它要求
    显式 --update 重建基线)。
    """
    breaking: list[str] = []
    additions: list[str] = []
    deprecated_removals: list[str] = []
    deprecated_pairs: list[list[str]] = []
    if baseline.get("schema_version") != current.get("schema_version"):
        breaking.append(
            f"schema_version {baseline.get('schema_version')} -> "
            f"{current.get('schema_version')}: 需显式 --update 重建基线")
    if baseline.get("api_version") != current.get("api_version"):
        breaking.append(
            f"api_version {baseline.get('api_version')} -> "
            f"{current.get('api_version')}: 主版本变更必须走 deprecation window")
    cur, base = _flat(current.get("faces", {})), _flat(baseline.get("faces", {}))
    for name, old_items in base.items():
        new_items = cur.get(name)
        if new_items is None:
            breaking.append(f"契约面 {name} 整体消失")
            continue
        old_set, new_set = set(old_items), set(new_items)
        for item in sorted(old_set - new_set):
            if _removal_permitted(name, item, deprecations, current_version):
                deprecated_removals.append(
                    f"{name}: 已弃用且窗口届满 -> {item}")
                deprecated_pairs.append([name, item])
                continue
            breaking.append(f"{name}: 删除/改签名 -> {item}")
        for item in sorted(new_set - old_set):
            additions.append(f"{name}: + {item}")
    for name in sorted(set(cur) - set(base)):
        additions.append(f"{name}: 新增契约面 ({len(cur[name])} 条)")
    unchanged = sum(len(v) for v in base.values()) - len(breaking)
    return {"ok": not breaking, "breaking": breaking,
            "additions": additions, "deprecated_removals": deprecated_removals,
            "deprecated_pairs": deprecated_pairs,
            "unchanged": max(0, unchanged)}


def load_baseline(root: Path | None = None) -> dict[str, Any]:
    r = root or repo_root()
    path = r / BASELINE
    if not path.is_file():
        raise FileNotFoundError(f"契约基线缺失: {path} (先跑 --update)")
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def save_baseline(contract: dict[str, Any], root: Path | None = None) -> Path:
    r = root or repo_root()
    path = r / BASELINE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(contract, ensure_ascii=False, indent=2,
                               sort_keys=True) + "\n", encoding="utf-8")
    return path


def render_endpoints_doc(contract: dict[str, Any]) -> str:
    """生成人读端点清单。内容由契约快照决定, --check 会校验它没漂移。"""
    routes = contract["faces"]["web_api"]
    by_verb: dict[str, list[str]] = {}
    for entry in routes:
        verb, path = entry.split(" ", 1)
        by_verb.setdefault(verb, []).append(path)
    lines = [
        "# Web API 端点清单 (冻结候选面)",
        "",
        "> 本文件由 `scripts/api_contract.py --update` 从 `tuan_cli/web/server.py`",
        "> 的 `do_*` 分派**自动生成**, 不要手改。`--check` 会比对内容与契约快照,",
        "> 漂移即失败。基线见 `bench/api-contract.json`, 治理规则见",
        "> `docs/API_FREEZE.md`。",
        "",
        f"- API 版本: `v{contract['api_version']}` (响应头 `X-Tuan-API-Version`)",
        f"- 契约格式版本: `{contract['schema_version']}`",
        f"- 端点总数: **{len(routes)}**",
        f"- 探测端点: `GET /api/meta`",
        "",
        "所有 `/api/*` 响应统一携带 `X-Tuan-API-Version`、`X-Tuan-Contract` 与",
        "`X-Tuan-Request-Id` 头; 错误统一为",
        '`{"ok": false, "error": "...", "code": "...", "request_id": "..."}`',
        "(`code` / `request_id` 为只增字段, `ok` / `error` 形状不变);",
        "未知端点返回 JSON 404 而非 HTML。已登记弃用的端点额外带",
        "`X-Tuan-Deprecated` 与 `X-Tuan-Deprecation-Window` 头。",
        "",
    ]
    for verb in ("GET", "POST", "PUT", "DELETE", "PATCH"):
        paths = sorted(by_verb.get(verb, []))
        if not paths:
            continue
        lines += [f"## {verb} ({len(paths)})", "", "| 路径 |", "| --- |"]
        lines += [f"| `{p}` |" for p in paths]
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def check_endpoints_doc(contract: dict[str, Any],
                        root: Path | None = None) -> list[str]:
    r = root or repo_root()
    path = r / ENDPOINTS_DOC
    if not path.is_file():
        return [f"{ENDPOINTS_DOC} 缺失 (跑 --update 生成)"]
    want = render_endpoints_doc(contract)
    got = path.read_text(encoding="utf-8")
    return [] if got == want else [f"{ENDPOINTS_DOC} 与契约快照漂移 (跑 --update)"]


def compatibility_report(root: Path | None = None) -> dict[str, Any]:
    """``tuan doctor`` 用: 现场收集 + 比对, 异常也转成结构化 finding。"""
    try:
        current = collect_contract(root)
        report = compare_contract(
            current, load_baseline(root),
            deprecations=load_deprecations(root),
            current_version=current.get("server_version"))
        report["doc_drift"] = check_endpoints_doc(current, root)
        report["faces"] = {k: len(v) if isinstance(v, list) else v
                           for k, v in _flat(current["faces"]).items()}
        report["top_faces"] = len(current["faces"])
        report["total_items"] = sum(len(v) for v in _flat(current["faces"]).values())
        report["deprecations"] = len(deprecation_index(root))
        report["ok"] = report["ok"] and not report["doc_drift"]
        return report
    except Exception as exc:  # noqa: BLE001 - doctor 不能因契约工具崩掉
        return {"ok": False, "breaking": [f"契约体检异常: {exc}"],
                "additions": [], "doc_drift": [], "faces": {}}


__all__ = [
    "API_VERSION", "CONTRACT_SCHEMA_VERSION", "BASELINE", "DEPRECATIONS",
    "ENDPOINTS_DOC", "version_tuple", "load_deprecations", "save_deprecations",
    "deprecation_index", "deprecation_headers",
    "deprecation_window_satisfied",
    "FACES", "SAFETY_REDLINE_FROZEN", "PACKAGE_EXPORTS_FROZEN",
    "repo_root", "collect_contract", "compare_contract", "load_baseline",
    "save_baseline", "render_endpoints_doc", "check_endpoints_doc",
    "compatibility_report",
]
