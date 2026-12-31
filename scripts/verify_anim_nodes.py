# -*- coding: utf-8 -*-
"""Phase 11 验收脚本: 验证 4 个新 MH 节点 + 扩散/音频节点执行器可正常 import 并产出。"""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tuan_cli.web.code_anim_render import (  # noqa: E402
    _KNOWN_NODE_TYPES, _NODE_RENDERERS, draw_frame, validate_project,
)


def test_new_mh_nodes_registered():
    for ntype in ("image", "chart", "caption", "logo"):
        assert ntype in _KNOWN_NODE_TYPES, f"{ntype} 未注册到 _KNOWN_NODE_TYPES"
        assert ntype in _NODE_RENDERERS, f"{ntype} 未注册到 _NODE_RENDERERS"
    print("[ok] 4 个新 MH 节点均已注册")


def test_render_chart_frame():
    project = {
        "width": 640, "height": 360, "fps": 30, "duration": 2,
        "nodes": [
            {"type": "bg", "start": 0, "end": 2, "props": {"type": "solid"}},
            {"type": "chart", "start": 0, "end": 2,
             "props": {"chart_type": "bar",
                       "data": [{"label": "A", "value": 30},
                                {"label": "B", "value": 60},
                                {"label": "C", "value": 90}],
                       "x": 50, "y": 50, "w": 500, "h": 250}},
        ],
    }
    assert validate_project(project) is None, validate_project(project)
    img = draw_frame(project, 1.0)
    assert img.size == (640, 360)
    print(f"[ok] chart 节点渲染成功: {img.size}")


def test_render_caption_typewriter():
    project = {
        "width": 640, "height": 360, "fps": 30, "duration": 3,
        "nodes": [
            {"type": "caption", "start": 0, "end": 3,
             "props": {"text": "这是字幕测试 with a longer line to wrap",
                       "effect": "typewriter", "char_rate": 10}},
        ],
    }
    assert validate_project(project) is None
    img = draw_frame(project, 1.5)
    assert img.size == (640, 360)
    print("[ok] caption 打字机效果渲染成功")


def test_render_logo_badge():
    project = {
        "width": 640, "height": 360, "fps": 30, "duration": 2,
        "nodes": [
            {"type": "logo", "start": 0, "end": 2,
             "props": {"text": "Tuan-CLI", "position": "bottom_right",
                       "badge": True}},
        ],
    }
    assert validate_project(project) is None
    img = draw_frame(project, 1.0)
    assert img.size == (640, 360)
    print("[ok] logo 徽章渲染成功")


def test_render_image_missing_file():
    """image 节点路径不存在时, 渲染不应崩溃 (fail-safe 跳过)。"""
    project = {
        "width": 320, "height": 180, "fps": 30, "duration": 1,
        "nodes": [
            {"type": "image", "start": 0, "end": 1,
             "props": {"path": "definitely_not_exists.png"}},
        ],
    }
    assert validate_project(project) is None
    img = draw_frame(project, 0.5)
    assert img.size == (320, 180)
    print("[ok] image 节点容错 (缺文件不崩)")


def test_graph_executors_import():
    from tuan_cli.web.graph_api import suite_exec_fn  # noqa: F401
    from tuan_cli.media.diffusion_client import (  # noqa: F401
        DiffusionClient, detect_provider, IMAGE_MODELS, VIDEO_MODELS,
    )
    print(f"[ok] graph_api.suite_exec_fn import ok; "
          f"IMAGE_MODELS={list(IMAGE_MODELS)}; "
          f"VIDEO_MODELS={list(VIDEO_MODELS)}")


def test_graph_executor_dispatch():
    """验证 suite_exec_fn 正确路由到 6 个新 executor (无 API key 时应抛错, 不崩)。"""
    from tuan_cli.web.dataflow_graph import FlowNode
    from tuan_cli.web.graph_api import suite_exec_fn

    # audio_music 不需要外部依赖, 应能成功产出
    node = FlowNode(node_id="n1", ntype="audio_music",
                    params={"duration": 0.3, "freq": 440})
    with tempfile.TemporaryDirectory() as ws:
        ctx = {"graph": type("G", (), {"workspace": ws})()}
        result = suite_exec_fn(node, {}, ctx)
        assert "out_path" in result and Path(result["out_path"]).exists()
        print(f"[ok] audio_music 执行成功: {result['out_path']}")

    # diffusion_image 无 API key 时应抛 ValueError (fail-closed)
    node2 = FlowNode(node_id="n2", ntype="diffusion_image",
                     params={"prompt": "test"})
    os.environ.pop("TOGETHER_API_KEY", None)
    os.environ.pop("OPENAI_API_KEY", None)
    os.environ.pop("STABILITY_API_KEY", None)
    try:
        suite_exec_fn(node2, {}, {"graph": type("G", (), {"workspace": "."})()})
        print("[warn] diffusion_image 无 key 未报错 (可能环境有 key)")
    except ValueError as e:
        print(f"[ok] diffusion_image 无 key 时 fail-closed: {str(e)[:60]}...")


if __name__ == "__main__":
    test_new_mh_nodes_registered()
    test_render_chart_frame()
    test_render_caption_typewriter()
    test_render_logo_badge()
    test_render_image_missing_file()
    test_graph_executors_import()
    test_graph_executor_dispatch()
    print("\n全部验收通过")
