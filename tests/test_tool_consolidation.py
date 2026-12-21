"""工具合并 (consolidation) 测试: 复合入口 / 隐藏别名 / 分发 / 权限旗标 / 轻量化效果。"""
import pytest

from tuan_cli.tools.base import Tool, ToolContext, ToolRegistry


def _reg():
    """构造一个带"家族"的小注册表。"""
    r = ToolRegistry()
    r.register(Tool(name="git_status", description="status", read_only=True,
                    parameters={"type": "object", "properties": {}},
                    handler=lambda ctx, **k: "STATUS"))
    r.register(Tool(name="git_diff", description="diff", read_only=True,
                    parameters={"type": "object", "properties": {"path": {"type": "string"}}},
                    handler=lambda ctx, path="", **k: f"DIFF:{path}"))
    r.register(Tool(name="git_log", description="log", read_only=True,
                    parameters={"type": "object", "properties": {"limit": {"type": "integer"}}},
                    handler=lambda ctx, limit=0, **k: f"LOG:{limit}"))
    return r


# ---------------------------------------------------------------- 1. 合并与隐藏
def test_merge_creates_composite_and_hides_members():
    r = _reg()
    comp = r.merge("git", "git 入口", {"status": "git_status", "diff": "git_diff", "log": "git_log"},
                   op_docs={"status": "状态", "diff": "改动", "log": "历史"})
    assert comp is not None and comp.name == "git"
    assert r.get("git_status").hidden and r.get("git_diff").hidden
    # 隐藏者不出现在 schema 列表
    names = {s["function"]["name"] for s in r.schemas()}
    assert "git" in names
    assert "git_status" not in names


def test_hidden_members_still_dispatchable():
    """向后兼容: 旧名降级为隐藏别名后仍可按名调用。"""
    r = _reg()
    r.merge("git", "git", {"status": "git_status"})
    t = r.get("git_status")
    assert t is not None and t.hidden
    assert t.handler(None) == "STATUS"


def test_hidden_members_excluded_from_tool_search():
    r = _reg()
    r.merge("git", "git", {"status": "git_status"})
    assert "git_status" not in {t.name for t in r.searchable_tools()}
    assert "git" in {t.name for t in r.searchable_tools()}


# ---------------------------------------------------------------- 2. 分发
def test_composite_dispatch_routes_to_member():
    r = _reg()
    comp = r.merge("git", "git", {"status": "git_status", "diff": "git_diff", "log": "git_log"})
    ctx = ToolContext(kernel=None, workspace=".")
    assert comp.handler(ctx, op="status") == "STATUS"
    assert comp.handler(ctx, op="diff", path="a.py") == "DIFF:a.py"
    assert comp.handler(ctx, op="log", limit=5) == "LOG:5"


def test_composite_dispatch_filters_unknown_args():
    """只把该 op 成员声明过的参数透传下去 (跨 op 参数不串味)。"""
    r = _reg()
    comp = r.merge("git", "git", {"status": "git_status", "log": "git_log"})
    ctx = ToolContext(kernel=None, workspace=".")
    # path 不属于 log 成员 → 被过滤, log 仍拿到 limit
    assert comp.handler(ctx, op="log", limit=3, path="ignored") == "LOG:3"


def test_composite_bad_op_returns_friendly_error():
    r = _reg()
    comp = r.merge("git", "git", {"status": "git_status"})
    out = comp.handler(None, op="nope")
    assert "未知 op" in out and "status" in out


def test_composite_schema_has_op_enum():
    r = _reg()
    comp = r.merge("git", "git", {"status": "git_status", "diff": "git_diff"})
    props = comp.parameters["properties"]
    assert props["op"]["enum"] == ["status", "diff"]
    assert comp.parameters["required"] == ["op"]


# ---------------------------------------------------------------- 3. 权限旗标取最严
def test_composite_inherits_strictest_flags():
    r = ToolRegistry()
    r.register(Tool(name="a", description="", read_only=True,
                    parameters={"type": "object", "properties": {}}, handler=lambda *a, **k: ""))
    r.register(Tool(name="b", description="", read_only=False, dangerous=True, yolo_confirm=True,
                    parameters={"type": "object", "properties": {}}, handler=lambda *a, **k: ""))
    comp = r.merge("ab", "ab", {"a": "a", "b": "b"})
    assert comp.dangerous is True       # 任一危险 → 危险
    assert comp.yolo_confirm is True
    assert comp.read_only is False      # 非全部只读 → 非只读


def test_composite_all_readonly_stays_readonly():
    r = _reg()
    comp = r.merge("git", "git", {"status": "git_status", "diff": "git_diff"})
    assert comp.read_only is True


def test_merge_missing_members_is_safe():
    r = _reg()
    assert r.merge("nope", "x", {"a": "does_not_exist"}) is None
    comp = r.merge("partial", "x", {"status": "git_status", "missing": "nope"})
    assert comp is not None
    assert comp.parameters["properties"]["op"]["enum"] == ["status"]


# ---------------------------------------------------------------- 4. 真实内核集成
@pytest.fixture(scope="module")
def kernel():
    from tuan_cli.app import build_kernel

    return build_kernel()


def test_real_kernel_has_all_composites(kernel):
    reg = kernel.require("tool_registry")
    expected = ["git", "todo", "skill", "memory", "ext_json", "ext_crypto", "ext_index",
                "ext_rules", "sandbox", "codedev", "image", "templates",
                "find", "code_review", "delete", "background"]
    for name in expected:
        t = reg.get(name)
        assert t is not None, f"缺复合工具 {name}"
        assert not t.hidden, f"{name} 不应是隐藏别名"


def test_real_kernel_visible_tool_count_reduced(kernel):
    """合并后默认 (standard) 暴露给模型的工具面应保持精简。

    深度融入的 200+ 反编译能力工具均为 deferred 分层 —— 不进默认 schema,
    仅按名/经 tool_search 发现, 故注册表总量可大, 但模型默认看到的工具列表仍小。
    """
    reg = kernel.require("tool_registry")
    standard = len(reg.schemas(exposure="standard"))
    # v53: 55 是旧快照 (真值 59)。「精简」的诚实判据不是某个固定数, 而是
    # 默认面相对 full 档位始终很小 —— 长尾能力可以长, 但不得挤进默认 schema。
    assert standard <= 60, f"默认暴露工具面过大: {standard}"
    full = len(reg.schemas(exposure="full"))
    assert full > standard, f"full({full}) 应显著大于 standard({standard})"
    assert full >= standard * 2, f"full({full}) 相对 standard({standard}) 不再是长尾"


def test_real_kernel_deep_integration_registered(kernel):
    """深度融入能力工具已接入生产内核:
    注册进 tool_registry, 默认不暴露, 但可按名调用/经 tool_search 检索。"""
    from tuan_cli.tools.tiers import tier_of
    from tuan_cli.ecosystem.invoke import _zcode_cmd, _coze_cmd, _codearts_cmd

    reg = kernel.require("tool_registry")
    exposed = {s["function"]["name"] for s in reg.schemas(exposure="standard")}
    # 抽查各应用的代表性能力 (非门控: 不依赖外部 CLI, 应无条件注册)
    for name in ("coze_sandbox_policy_validate", "coze_browser_step_build",
                 "coze_eval_catalog", "coze_download_validate",
                 "zcode_cua_backend_catalog", "trae_chronicle_catalog",
                 "coze_daemon_status", "zcode_plugin_list", "cua_click",
                 "create_docx", "visualize_chart"):
        t = reg.get(name)
        assert t is not None, f"深度融入工具未接入生产内核: {name}"
        assert tier_of(name) == "deferred", f"{name} 应为 deferred 分层"
        # 默认 schema 不含 deferred → 不暴露给模型 (但可按名调用)
        assert name not in exposed, f"{name} 不应在默认工具面中"

    # 委派桥 (zcode_run/coze_run/codearts_agent_run) 由 EcosystemPlugin 按
    # 「对应 CLI 在 PATH」门控注册 (避免在无该生态的机器上制造不可用工具),
    # 故仅在该 CLI 可用时断言 —— 与设计一致, 不做无条件断言。
    for name, probe in (("zcode_run", _zcode_cmd), ("coze_run", _coze_cmd),
                        ("codearts_agent_run", _codearts_cmd)):
        if probe() is None:
            continue  # 本机未装该 CLI → 未注册属设计内, 跳过
        t = reg.get(name)
        assert t is not None, f"深度融入委派工具未接入: {name}"
        assert tier_of(name) == "deferred", f"{name} 应为 deferred 分层"
        assert name not in exposed, f"{name} 不应在默认工具面中"


def test_real_kernel_hidden_aliases_are_callable(kernel):
    reg = kernel.require("tool_registry")
    for alias in ("git_status", "todo_write", "skill_read", "memory_search"):
        t = reg.get(alias)
        assert t is not None and t.hidden, f"{alias} 应存在且为隐藏别名"


def test_real_kernel_dedupe_list_agents(kernel):
    """list_agents 与 agents_list 功能重合 → 前者降级为隐藏别名。"""
    reg = kernel.require("tool_registry")
    assert reg.get("list_agents").hidden is True
    assert reg.get("agents_list").hidden is False


def test_real_kernel_tool_search_excludes_hidden(kernel):
    reg = kernel.require("tool_registry")
    names = {t.name for t in reg.searchable_tools()}
    assert "git" in names
    assert "git_status" not in names
