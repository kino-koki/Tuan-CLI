# -*- coding: utf-8 -*-
"""graphify 式图谱导出层测试 (graph.json schema / surprise / SVG/HTML 可视化)。

覆盖:
  * to_graph_json: 版本化 schema (schema/version/generated_at/stats), 稳定键。
  * validate_graph_json: 合法通过; 坏 schema/version/悬空边被点名。
  * load_graph_json: round-trip 回读 (节点/边/社区一致)。
  * detect_surprises: 跨社区低度数边被识破; 同社区/无跨社边为空。
  * force_layout: 确定性 (同种子 → 同位), 全部节点有坐标且在界内。
  * to_svg / to_html: 自包含 (无外链), 空图安全。
"""

from __future__ import annotations

import json

from tuan_cli.context.graph_export import (
    GRAPH_SCHEMA_ID,
    GRAPH_SCHEMA_VERSION,
    detect_surprises,
    force_layout,
    load_graph_json,
    to_graph_json,
    to_html,
    to_svg,
    validate_graph_json,
)
from tuan_cli.context.knowledge_graph import KGEdge, KGNode, KnowledgeGraph
from tuan_cli.tools.base import ToolContext, ToolRegistry


class _FakeKernel:
    """极简 kernel: 只需 require("tool_registry") 返回注册表。"""

    def __init__(self, registry: ToolRegistry) -> None:
        self._registry = registry

    def require(self, name: str):
        if name == "tool_registry":
            return self._registry
        raise KeyError(name)


def _two_community_graph() -> KnowledgeGraph:
    """两个清晰子系统 (A: a1/a2, B: b1/b2) + 一条跨社桥 (a2→b1)。"""
    g = KnowledgeGraph()
    g.add_node(KGNode(node_id="pkg.a.a1", kind="function", name="a1"))
    g.add_node(KGNode(node_id="pkg.a.a2", kind="function", name="a2"))
    g.add_node(KGNode(node_id="pkg.b.b1", kind="function", name="b1"))
    g.add_node(KGNode(node_id="pkg.b.b2", kind="function", name="b2"))
    g.add_edge(KGEdge(src="pkg.a.a1", dst="pkg.a.a2", kind="calls"))
    g.add_edge(KGEdge(src="pkg.b.b1", dst="pkg.b.b2", kind="calls"))
    g.add_edge(KGEdge(src="pkg.a.a2", dst="pkg.b.b1", kind="imports"))
    # 预置社区 (不重算, 保证桥边跨社区)
    g.communities = {"pkg.a.a1": 0, "pkg.a.a2": 0, "pkg.b.b1": 1, "pkg.b.b2": 1}
    return g


class TestGraphJsonSchema:
    def test_schema_version_present(self):
        j = to_graph_json(_two_community_graph())
        assert j["schema"] == GRAPH_SCHEMA_ID
        assert j["version"] == GRAPH_SCHEMA_VERSION
        assert "generated_at" in j
        assert set(j) == {"schema", "version", "generated_at", "stats",
                          "nodes", "edges", "communities"}

    def test_stats_shape(self):
        j = to_graph_json(_two_community_graph())
        assert j["stats"]["node_count"] == 4
        assert j["stats"]["edge_count"] == 3
        assert j["stats"]["community_count"] == 2

    def test_nodes_carry_id(self):
        j = to_graph_json(_two_community_graph())
        ids = {n["id"] for n in j["nodes"]}
        assert ids == {"pkg.a.a1", "pkg.a.a2", "pkg.b.b1", "pkg.b.b2"}

    def test_communities_grouped(self):
        j = to_graph_json(_two_community_graph())
        by_id = {c["id"]: c["members"] for c in j["communities"]}
        assert sorted(by_id[0]) == ["pkg.a.a1", "pkg.a.a2"]
        assert sorted(by_id[1]) == ["pkg.b.b1", "pkg.b.b2"]

    def test_layout_embedded_when_given(self):
        g = _two_community_graph()
        pos = force_layout(g)
        j = to_graph_json(g, layout=pos)
        assert all("pos" in n for n in j["nodes"])
        assert all(len(n["pos"]) == 2 for n in j["nodes"])

    def test_validate_ok(self):
        j = to_graph_json(_two_community_graph())
        assert validate_graph_json(j) == []
        assert validate_graph_json(json.dumps(j)) == []  # JSON 文本也可

    def test_validate_bad_schema(self):
        j = to_graph_json(_two_community_graph())
        j["schema"] = "compat.bogus"
        assert any("schema" in i for i in validate_graph_json(j))

    def test_validate_bad_version(self):
        j = to_graph_json(_two_community_graph())
        j["version"] = 99
        assert any("version" in i for i in validate_graph_json(j))

    def test_validate_dangling_edge(self):
        j = to_graph_json(_two_community_graph())
        j["edges"].append({"src": "pkg.a.a1", "dst": "ghost", "kind": "calls"})
        assert any("端点" in i for i in validate_graph_json(j))

    def test_validate_not_json(self):
        assert validate_graph_json("{oops")  # 非 JSON → 问题列表


class TestLoadGraphJson:
    def test_roundtrip(self):
        g = _two_community_graph()
        g2 = load_graph_json(to_graph_json(g))
        assert set(g2.nodes) == set(g.nodes)
        assert len(g2.edges) == len(g.edges)
        assert g2.communities == g.communities

    def test_roundtrip_from_text(self):
        g = _two_community_graph()
        g2 = load_graph_json(json.dumps(to_graph_json(g)))
        assert len(g2.nodes) == 4

    def test_invalid_raises(self):
        import pytest
        with pytest.raises(ValueError, match="校验失败"):
            load_graph_json({"schema": GRAPH_SCHEMA_ID, "version": 1,
                             "stats": {}, "nodes": [], "edges": [{"src": "x",
                             "dst": "y"}], "communities": []})


class TestDetectSurprises:
    def test_cross_community_bridge_found(self):
        g = _two_community_graph()
        sur = detect_surprises(g)
        assert sur, "跨社桥应被识别为惊喜边"
        s = sur[0]
        assert {s.src, s.dst} == {"pkg.a.a2", "pkg.b.b1"}
        assert s.src_community != s.dst_community
        assert 0.0 < s.score <= 1.0
        assert "跨子系统" in s.reason

    def test_no_cross_edges_empty(self):
        g = KnowledgeGraph()
        g.add_node(KGNode(node_id="x", kind="function", name="x"))
        g.add_node(KGNode(node_id="y", kind="function", name="y"))
        g.add_edge(KGEdge(src="x", dst="y", kind="calls"))
        g.communities = {"x": 0, "y": 0}
        assert detect_surprises(g) == []

    def test_empty_graph_empty(self):
        assert detect_surprises(KnowledgeGraph()) == []

    def test_never_exceeds_top_n(self):
        g = _two_community_graph()
        assert len(detect_surprises(g, top_n=1)) <= 1

    def test_low_degree_scores_higher(self):
        # 两条跨社边: 一条两端低度 (更意外), 一条一端高度 (不意外)
        g = KnowledgeGraph()
        for nid in ("a", "b", "c", "d", "e", "f", "hub"):
            g.add_node(KGNode(node_id=nid, kind="function", name=nid))
        # 低度桥: a↔b (各自度 1)
        g.add_edge(KGEdge(src="a", dst="b", kind="imports"))
        # 高度桥: hub↔c, 其中 hub 连 d,e,f → 度高
        g.add_edge(KGEdge(src="hub", dst="c", kind="imports"))
        g.add_edge(KGEdge(src="hub", dst="d", kind="calls"))
        g.add_edge(KGEdge(src="hub", dst="e", kind="calls"))
        g.add_edge(KGEdge(src="hub", dst="f", kind="calls"))
        g.communities = {"a": 0, "b": 1, "hub": 2, "c": 3, "d": 2, "e": 2, "f": 2}
        scores = {frozenset((s.src, s.dst)): s.score for s in detect_surprises(g)}
        assert scores[frozenset(("a", "b"))] > scores[frozenset(("hub", "c"))]


class TestForceLayout:
    def test_all_nodes_placed(self):
        g = _two_community_graph()
        pos = force_layout(g)
        assert set(pos) == set(g.nodes)
        assert all(len(v) == 2 for v in pos.values())

    def test_deterministic_same_seed(self):
        g = _two_community_graph()
        assert force_layout(g, seed=7) == force_layout(g, seed=7)

    def test_positions_in_bounds(self):
        g = _two_community_graph()
        pos = force_layout(g, width=500, height=400)
        for x, y in pos.values():
            assert 0 <= x <= 500 and 0 <= y <= 400

    def test_empty_graph(self):
        assert force_layout(KnowledgeGraph()) == {}


class TestSvgExport:
    def test_svg_structure(self):
        svg = to_svg(_two_community_graph())
        assert svg.startswith("<svg")
        assert svg.count("<circle") == 4
        assert svg.count("<line") == 3
        assert "</svg>" in svg

    def test_community_colors_used(self):
        svg = to_svg(_two_community_graph())
        assert "#4C72B0" in svg and "#DD8452" in svg  # 两社区两色

    def test_empty_graph_safe(self):
        svg = to_svg(KnowledgeGraph())
        assert svg.startswith("<svg")
        assert "图谱为空" in svg

    def test_no_external_refs(self):
        # SVG xmlns 是命名空间标识而非网络加载; 只禁真实资源引用
        svg = to_svg(_two_community_graph())
        assert "src=" not in svg and "<link" not in svg and "@import" not in svg
        assert "href=" not in svg


class TestHtmlExport:
    def test_self_contained(self):
        html = to_html(_two_community_graph(), title="Tuan 图谱")
        assert html.startswith("<!DOCTYPE html>")
        assert "<script>" in html
        assert "</html>" in html

    def test_no_cdn(self):
        # 自包含: 绝不引外部资源 (脚本/样式/图片全内联)
        html = to_html(_two_community_graph())
        assert "<script src" not in html and "<link" not in html
        assert "@import" not in html and "fetch(" not in html
        assert "navigator.sendBeacon" not in html

    def test_title_escaped(self):
        html = to_html(_two_community_graph(), title="<b>X</b>")
        assert "&lt;b&gt;X&lt;/b&gt;" in html

    def test_surprises_panel(self):
        g = _two_community_graph()
        sur = detect_surprises(g)
        html = to_html(g, surprises=sur)
        assert "惊喜边" in html


class TestExportTool:
    """工具层: knowledge_graph_export 把导出层接成真入口 (非死代码)。"""

    @staticmethod
    def _ctx(ws):
        return ToolContext(kernel=None, workspace=str(ws))

    def test_export_json_writes_file(self, tmp_path):
        from tuan_cli.tools.code_graph import knowledge_graph_export

        out = knowledge_graph_export(self._ctx(tmp_path), fmt="graph.json")
        assert "已导出" in out and "graph.json" in out
        p = tmp_path / "graph.json"
        assert p.exists()
        data = json.loads(p.read_text(encoding="utf-8"))
        assert data["schema"] == GRAPH_SCHEMA_ID
        assert validate_graph_json(data) == []

    def test_export_json_includes_layout_and_surprises(self, tmp_path):
        """graph.json 渲染就绪: 带力导向 pos + 意外连接 surprises (对齐 graphify)。"""
        (tmp_path / "a.py").write_text(
            "def f():\n    return 1\n", encoding="utf-8")
        (tmp_path / "b.py").write_text(
            "from a import f\n\ndef g():\n    return f()\n", encoding="utf-8")
        from tuan_cli.tools.code_graph import knowledge_graph_export

        out = knowledge_graph_export(self._ctx(tmp_path), fmt="json")
        assert "布局" in out and "意外连接" in out
        data = json.loads((tmp_path / "graph.json").read_text(encoding="utf-8"))
        assert "surprises" in data
        nodes = data["nodes"]
        assert nodes, "应至少解析出节点"
        assert all("pos" in n for n in nodes), "每个节点应带 pos (渲染就绪)"
        assert validate_graph_json(data) == []

    def test_export_svg_and_html_write_files(self, tmp_path):
        from tuan_cli.tools.code_graph import knowledge_graph_export

        assert "已生成自包含 SVG" in knowledge_graph_export(
            self._ctx(tmp_path), fmt="graph.svg")
        assert "已生成单文件交互式 HTML" in knowledge_graph_export(
            self._ctx(tmp_path), fmt="graph.html")
        assert (tmp_path / "graph.svg").read_text(encoding="utf-8").startswith("<svg")
        html = (tmp_path / "graph.html").read_text(encoding="utf-8")
        assert "<!DOCTYPE html>" in html and "<link" not in html and "fetch(" not in html

    def test_export_custom_filename_and_reject_path_escape(self, tmp_path):
        from tuan_cli.tools.code_graph import knowledge_graph_export

        knowledge_graph_export(self._ctx(tmp_path), fmt="json", filename="my_graph.json")
        assert (tmp_path / "my_graph.json").exists()
        # 产物名含路径分隔 → 越界, 必须拒绝且不写盘
        try:
            knowledge_graph_export(self._ctx(tmp_path), fmt="json",
                                   filename="../escape.json")
        except ValueError:
            pass
        else:
            raise AssertionError("路径穿越的产物名应被拒绝")
        assert not (tmp_path.parent / "escape.json").exists()

    def test_export_unknown_format(self, tmp_path):
        from tuan_cli.tools.code_graph import knowledge_graph_export

        out = knowledge_graph_export(self._ctx(tmp_path), fmt="dot")
        assert "未知格式" in out

    def test_surprises_mode_is_read_only_query(self, tmp_path):
        from tuan_cli.tools.code_graph import knowledge_graph_query

        out = knowledge_graph_query(self._ctx(tmp_path), mode="surprises")
        # 空目录无图谱 → fail-safe 提示, 不抛异常
        assert "惊喜边" in out

    def test_export_tool_is_not_read_only(self):
        """契约: 写产物的工具必须 read_only=False (Plan 模式不放行)。"""
        from tuan_cli.tools.code_graph import CodeGraphPlugin
        from tuan_cli.tools.base import ToolRegistry

        reg = ToolRegistry()
        CodeGraphPlugin().activate(_FakeKernel(reg))
        exp = reg.get("knowledge_graph_export")
        qry = reg.get("knowledge_graph_query")
        assert exp is not None and qry is not None
        assert exp.read_only is False, "写产物的工具不能标 read_only=True"
        assert qry.read_only is True, "查询工具应保持只读"
        # surprises 属查询契约, 仍在只读工具的模式清单内
        assert "surprises" in exp.description or "惊喜" in qry.description
