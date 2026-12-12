# -*- coding: utf-8 -*-
"""知识图谱测试 (对标 graphify 的原生重实现)。

覆盖:
  * 图构建: 模块/类/函数节点、contains/inherits/imports 边、跨文件 calls 解析。
  * 查询: search / explain / path / god_nodes / community。
  * 社区检测: 标签传播产出非空社区。
  * 导出: to_dict / to_dot / to_mermaid。
  * 工具层: knowledge_graph_query 各模式端到端。
  * fail-safe: 语法错误文件跳过、空工作区、不存在路径。
"""

from __future__ import annotations

from pathlib import Path

from tuan_cli.context.knowledge_graph import (
    EDGE_CONTAINS,
    EDGE_IMPORTS,
    KGNode,
    KnowledgeGraph,
    build_graph,
)
from tuan_cli.tools.base import ToolContext
from tuan_cli.tools.code_graph import knowledge_graph_query


def _mini_repo(tmp: Path) -> Path:
    (tmp / "base.py").write_text(
        "class Base:\n    '''基类'''\n    def ping(self):\n        pass\n", encoding="utf-8")
    (tmp / "child.py").write_text(
        "from base import Base\n"
        "import util\n\n"
        "class Child(Base):\n"
        "    '''子类'''\n"
        "    def run(self):\n"
        "        return util.helper()\n", encoding="utf-8")
    (tmp / "util.py").write_text(
        "def helper():\n    '''工具函数'''\n    return 42\n", encoding="utf-8")
    return tmp


# ---------------------------------------------------------------------------
# 图构建
# ---------------------------------------------------------------------------

class TestBuildGraph:
    def test_nodes_and_edges(self, tmp_path):
        _mini_repo(tmp_path)
        kg = build_graph(str(tmp_path))
        ids = set(kg.nodes)
        # 模块节点
        assert "base" in ids and "child" in ids and "util" in ids
        # 类 / 函数 / 方法节点
        assert "base.Base" in ids
        assert "child.Child" in ids
        assert "util.helper" in ids
        assert "child.Child.run" in ids
        assert len(kg.edges) > 0

    def test_contains_edges(self, tmp_path):
        _mini_repo(tmp_path)
        kg = build_graph(str(tmp_path))
        kinds = {e.kind for e in kg.edges}
        assert EDGE_CONTAINS in kinds
        assert EDGE_IMPORTS in kinds

    def test_inherits_inferred(self, tmp_path):
        _mini_repo(tmp_path)
        kg = build_graph(str(tmp_path))
        inherits = [e for e in kg.edges if e.kind == "inherits"]
        assert inherits, "应有继承边"
        assert all(e.confidence == "INFERRED" for e in inherits)

    def test_calls_resolved_cross_file(self, tmp_path):
        _mini_repo(tmp_path)
        kg = build_graph(str(tmp_path))
        calls = [e for e in kg.edges if e.kind == "calls"]
        # child.Child.run 调用 util.helper → 应解析出 calls 边到 util.helper
        assert any(e.dst == "util.helper" for e in calls)

    def test_syntax_error_skipped_failsafe(self, tmp_path):
        (tmp_path / "good.py").write_text("def ok():\n    pass\n", encoding="utf-8")
        (tmp_path / "bad.py").write_text("def broken(:\n", encoding="utf-8")  # 语法错
        kg = build_graph(str(tmp_path))
        assert "good.ok" in kg.nodes  # 好文件仍解析
        assert "bad" not in kg.nodes  # 坏文件跳过, 不整体崩

    def test_empty_workspace(self, tmp_path):
        kg = build_graph(str(tmp_path))
        assert len(kg.nodes) == 0

    def test_nonexistent_path(self, tmp_path):
        kg = build_graph(str(tmp_path / "nope"))
        assert len(kg.nodes) == 0


# ---------------------------------------------------------------------------
# 查询
# ---------------------------------------------------------------------------

class TestQuery:
    def test_search(self, tmp_path):
        _mini_repo(tmp_path)
        kg = build_graph(str(tmp_path))
        hits = kg.search("helper")
        assert any(n.name == "helper" for n in hits)

    def test_search_empty_keyword(self, tmp_path):
        _mini_repo(tmp_path)
        kg = build_graph(str(tmp_path))
        assert kg.search("") == []

    def test_explain_found(self, tmp_path):
        _mini_repo(tmp_path)
        kg = build_graph(str(tmp_path))
        r = kg.explain("helper")
        assert r["found"] is True
        assert r["nodes"][0]["node"]["name"] == "helper"

    def test_explain_not_found(self, tmp_path):
        _mini_repo(tmp_path)
        kg = build_graph(str(tmp_path))
        assert kg.explain("nonexistent_symbol_xyz")["found"] is False

    def test_path_between_modules(self, tmp_path):
        _mini_repo(tmp_path)
        kg = build_graph(str(tmp_path))
        p = kg.path("child", "util")
        assert p is not None and len(p) >= 2

    def test_god_nodes(self, tmp_path):
        _mini_repo(tmp_path)
        kg = build_graph(str(tmp_path))
        gods = kg.god_nodes(5)
        assert gods and all(deg > 0 for _nid, deg in gods)


# ---------------------------------------------------------------------------
# 社区检测 / 导出
# ---------------------------------------------------------------------------

class TestCommunityAndExport:
    def test_communities_nonempty(self, tmp_path):
        _mini_repo(tmp_path)
        kg = build_graph(str(tmp_path))
        assert kg.communities, "应有社区划分"
        # 社区号应连续从 0 开始
        assert min(kg.communities.values()) == 0

    def test_to_dict_shape(self, tmp_path):
        _mini_repo(tmp_path)
        kg = build_graph(str(tmp_path))
        d = kg.to_dict()
        assert set(d) >= {"nodes", "edges", "communities", "stats"}
        assert d["stats"]["node_count"] == len(kg.nodes)

    def test_to_dot_and_mermaid(self, tmp_path):
        _mini_repo(tmp_path)
        kg = build_graph(str(tmp_path))
        assert kg.to_dot().startswith("digraph")
        assert kg.to_mermaid().startswith("graph")


# ---------------------------------------------------------------------------
# 工具层端到端
# ---------------------------------------------------------------------------

class TestKnowledgeGraphTool:
    def _ctx(self, ws: Path) -> ToolContext:
        return ToolContext(kernel=None, workspace=str(ws))

    def test_stats_mode(self, tmp_path):
        _mini_repo(tmp_path)
        out = knowledge_graph_query(self._ctx(tmp_path), mode="stats")
        assert "节点" in out and "边" in out

    def test_god_nodes_mode(self, tmp_path):
        _mini_repo(tmp_path)
        out = knowledge_graph_query(self._ctx(tmp_path), mode="god_nodes")
        assert "枢纽" in out or "无枢纽" in out

    def test_search_mode(self, tmp_path):
        _mini_repo(tmp_path)
        out = knowledge_graph_query(self._ctx(tmp_path), query="helper", mode="search")
        assert "helper" in out

    def test_explain_mode(self, tmp_path):
        _mini_repo(tmp_path)
        out = knowledge_graph_query(self._ctx(tmp_path), query="Child", mode="explain")
        assert "Child" in out

    def test_path_mode(self, tmp_path):
        _mini_repo(tmp_path)
        out = knowledge_graph_query(self._ctx(tmp_path), query="child",
                                    target="util", mode="path")
        assert "路径" in out or "可达" in out

    def test_unknown_mode(self, tmp_path):
        _mini_repo(tmp_path)
        out = knowledge_graph_query(self._ctx(tmp_path), mode="bogus")
        assert "未知模式" in out

class TestPathConfidence:
    """path confidence = 最弱一跳 (对标 graphify)。"""

    def test_cross_file_call_is_inferred(self, tmp_path):
        _mini_repo(tmp_path)
        kg = build_graph(str(tmp_path))
        r = kg.path_with_confidence("child", "util")
        assert r is not None
        # 跨文件 calls 边是 INFERRED → 整条路径 INFERRED
        assert r["confidence"] == "INFERRED"
        assert r["weakest_hop"]["confidence"] == "INFERRED"
        assert r["hops"]

    def test_no_path_returns_none(self, tmp_path):
        _mini_repo(tmp_path)
        kg = build_graph(str(tmp_path))
        assert kg.path_with_confidence("nonexistent_xyz", "util") is None


class TestModularity:
    def test_modularity_in_range(self, tmp_path):
        _mini_repo(tmp_path)
        kg = build_graph(str(tmp_path))
        q = kg.modularity()
        assert -1.0 <= q <= 1.0

    def test_modularity_in_stats(self, tmp_path):
        _mini_repo(tmp_path)
        kg = build_graph(str(tmp_path))
        assert "modularity" in kg.to_dict()["stats"]

    def test_empty_graph_zero_modularity(self, tmp_path):
        kg = build_graph(str(tmp_path))
        assert kg.modularity() == 0.0


class TestPathConfToolMode:
    def test_path_conf_mode(self, tmp_path):
        _mini_repo(tmp_path)
        ctx = ToolContext(kernel=None, workspace=str(tmp_path))
        out = knowledge_graph_query(ctx, query="child", target="util", mode="path_conf")
        assert "confidence" in out
        assert "weakest_hop" in out

    def test_stats_shows_modularity(self, tmp_path):
        _mini_repo(tmp_path)
        ctx = ToolContext(kernel=None, workspace=str(tmp_path))
        out = knowledge_graph_query(ctx, mode="stats")
        assert "模块度" in out
