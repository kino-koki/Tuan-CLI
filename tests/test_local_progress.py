# -*- coding: utf-8 -*-
"""本地执行进度注册表 + 图执行进度回调测试。"""

from __future__ import annotations

import time

from tuan_cli.local import progress as pg
from tuan_cli.web.dataflow_graph import DataFlowGraph, GraphRunner, builtin_exec_fn
from tuan_cli.web.graph_api import run_graph


def test_set_get_list_clear():
    pg.clear_progress()
    pg.set_progress("k1", 2, 10, node_id="n1", message="sampling")
    item = pg.get_progress("k1")
    assert item["current"] == 2 and item["total"] == 10
    assert item["percent"] == 20.0 and item["node_id"] == "n1"
    assert any(x["key"] == "k1" for x in pg.list_progress())
    assert pg.clear_progress("k1") == 1
    assert pg.get_progress("k1") is None


def test_progress_clamped():
    pg.set_progress("k", 99, 10)
    item = pg.get_progress("k")
    assert item["current"] == 10 and item["percent"] == 100.0
    pg.set_progress("k", -5, 0)
    assert pg.get_progress("k")["current"] == 0


def test_graph_runner_progress_cb():
    g = DataFlowGraph()
    g.add_node("a", "text", params={"content": "hi"}, outputs=[("out", "any")])
    g.add_node("b", "identity", inputs=[("in", "any")], outputs=[("out", "any")])
    g.connect("a", "out", "b", "in")
    seen = []
    runner = GraphRunner(g, builtin_exec_fn,
                         progress_cb=lambda nid, i, total: seen.append((nid, i, total)))
    runner.run()
    assert seen == [("a", 0, 2), ("b", 1, 2)]


def test_run_graph_progress_key_reaches_ctx():
    seen = {}

    def fn(node, inputs, ctx):
        seen["key"] = ctx.get("progress_key")
        return "ok"

    data = {"nodes": [{"node_id": "a", "ntype": "text", "params": {},
                       "inputs": [], "outputs": [{"name": "out", "ptype": "any"}]}],
            "edges": []}
    run_graph(data, exec_fn=fn, progress_key="run_x")
    assert seen["key"] == "run_x"


def test_progress_prune_old_entries():
    pg.clear_progress()
    for i in range(pg._MAX_KEYS + 10):
        pg.set_progress(f"k{i}", 1, 1)
    assert len(pg.list_progress(limit=999)) <= pg._MAX_KEYS
    pg.clear_progress()
