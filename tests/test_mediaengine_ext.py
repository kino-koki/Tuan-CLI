"""自研媒体引擎扩展能力回归 (节点族 / 模板 / 协议 / 能力矩阵)。"""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from tuan_cli.mediaengine import (BUILTIN_TEMPLATES, EXT_NODE_TYPES,
                                  FAIL_CLOSED_TYPES, MediaEngine,
                                  MediaEngineAPI, MediaEngineProtocol,
                                  TemplateLibrary, capability_markdown,
                                  capability_matrix, default_registry,
                                  expand_subgraphs, export_workflow,
                                  import_workflow, roundtrip)
from tuan_cli.mediaengine.graph import topological_order, validate_workflow
from tuan_cli.mediaengine.types import NodeInstance, Workflow


def _engine(tmp_path: Path, workers: int = 2) -> MediaEngine:
    return MediaEngine(workdir=tmp_path, max_workers=workers)


def _wait(j, limit: int = 400) -> str:
    for _ in range(limit):
        if j.status in ("done", "error", "interrupted"):
            return j.status
        time.sleep(0.02)
    return j.status


# ---------------------------------------------------------------- 节点族

def test_registry_covers_comfyui_partitions():
    r = default_registry()
    cats = {c["category"] for c in r.catalog()}
    assert {"loaders", "conditioning", "latent", "sampling", "image", "mask",
            "video", "audio", "3d", "model", "primitives", "api", "subgraph",
            "output"} <= cats
    assert len(r.catalog()) >= 150
    assert len(EXT_NODE_TYPES) >= 140


def test_all_node_specs_have_valid_signatures():
    r = default_registry()
    for n, spec in r.specs().items():
        assert len(spec.out_types) == len(spec.outputs), n
        assert all(k in spec.inputs for k in spec.optional), n
        assert r.fn(n) is not None


def test_fail_closed_types_declared():
    assert "api_text_to_video" not in FAIL_CLOSED_TYPES  # 已升级为可插拔协议+本地适配器
    assert "video_save_hdr" not in FAIL_CLOSED_TYPES     # 已升级为 16-bit PNG 静态母版
    assert "text_to_3d" in FAIL_CLOSED_TYPES
    assert "save_audio" not in FAIL_CLOSED_TYPES   # 已升级为真实 WAV 编码
    assert "mesh_export" not in FAIL_CLOSED_TYPES  # 已升级为真实 GLB 导出


def test_fail_closed_node_really_fails(tmp_path: Path):
    e = _engine(tmp_path, 1)
    wf = Workflow(nodes={"1": NodeInstance("1", "text_to_3d",
                                            {"text": "x"})})
    j = e.submit(wf)
    assert _wait(j) == "error"
    assert "需本地权重后端" in (j.error or "")
    e.shutdown()


def test_image_and_mask_nodes_real_pixels(tmp_path: Path):
    e = _engine(tmp_path, 1)
    wf = Workflow(nodes={
        "1": NodeInstance("1", "solid_mask", {"value": 0.8, "width": 16, "height": 12}),
        "2": NodeInstance("2", "invert_mask", {"mask": ["1", 0]}),
        "3": NodeInstance("3", "threshold_mask", {"mask": ["2", 0], "threshold": 0.5}),
        "4": NodeInstance("4", "mask_to_image", {"mask": ["3", 0]}),
        "5": NodeInstance("5", "image_invert", {"image": ["4", 0]}),
        "6": NodeInstance("6", "image_scale", {"image": ["5", 0],
                                                "width": 32, "height": 24}),
        "7": NodeInstance("7", "save_image", {"images": ["6", 0]}),
    })
    j = e.submit(wf)
    assert _wait(j) == "done", j.error
    a = j.result["assets"][0]
    assert Path(a["path"]).exists() and a["width"] == 32 and a["height"] == 24
    e.shutdown()


def test_math_and_primitives(tmp_path: Path):
    e = _engine(tmp_path, 1)
    wf = Workflow(nodes={
        "1": NodeInstance("1", "math_add", {"a": 2.0, "b": 3.0}),
        "2": NodeInstance("2", "math_multiply", {"a": ["1", 0], "b": 4.0}),
        "3": NodeInstance("3", "float_to_int", {"value": ["2", 0]}),
        "4": NodeInstance("4", "string_concat", {"a": "v", "b": "alue"}),
    })
    j = e.submit(wf)
    assert _wait(j) == "done", j.error
    e.shutdown()


def test_scheduler_sigmas_structural(tmp_path: Path):
    e = _engine(tmp_path, 1)
    wf = Workflow(nodes={
        "1": NodeInstance("1", "karras_scheduler", {"steps": 12}),
        "2": NodeInstance("2", "split_sigmas", {"sigmas": ["1", 0], "step": 6}),
        "3": NodeInstance("3", "sampler_euler", {}),
        "4": NodeInstance("4", "cfg_guider", {"model": "m", "positive": "p",
                                               "negative": "n", "cfg": 5.0}),
    })
    j = e.submit(wf)
    assert _wait(j) == "done", j.error
    ev = e.events(j.id)
    assert any(x["event"] == "execution_cached" or x["event"] == "executed" for x in ev)
    e.shutdown()


def test_model_merge_and_quantize(tmp_path: Path):
    e = _engine(tmp_path, 1)
    wf = Workflow(nodes={
        "1": NodeInstance("1", "unet_loader", {"unet_name": "m1"}),
        "2": NodeInstance("2", "unet_loader", {"unet_name": "m2"}),
        "3": NodeInstance("3", "model_merge_blocks",
                          {"model1": ["1", 0], "model2": ["2", 0],
                           "input": 1.0, "middle": 0.5, "out": 1.0}),
        "4": NodeInstance("4", "fp8_quantize", {"model": ["3", 0]}),
        "5": NodeInstance("5", "attention_backend", {"model": ["4", 0]}),
    })
    j = e.submit(wf)
    assert _wait(j) == "done", j.error
    assert len(e.models.list_models(kind="diffusion")) >= 3
    e.shutdown()


def test_video_chain_nodes(tmp_path: Path):
    e = _engine(tmp_path, 1)
    wf = Workflow(nodes={
        "1": NodeInstance("1", "empty_video_latent",
                          {"width": 24, "height": 16, "length": 4}),
        "2": NodeInstance("2", "video_latent_upscale",
                          {"samples": ["1", 0], "scale_by": 2.0}),
        "3": NodeInstance("3", "video_latent_select",
                          {"latents": ["2", 0], "start_index": 0, "end_index": 2}),
        "4": NodeInstance("4", "checkpoint_loader", {}),
        "10": NodeInstance("10", "clip_text_encode", {"text": "slow pan"}),
        "5": NodeInstance("5", "video_sampler", {"model": ["4", 0], "positive": ["10", 0],
                                                  "video_latent": ["3", 0],
                                                  "fps": 8.0, "steps": 2}),
        "6": NodeInstance("6", "create_video", {"frames": ["5", 0], "fps": 8.0}),
        "7": NodeInstance("7", "video_components", {"video": ["6", 0]}),
        "8": NodeInstance("8", "video_pingpong", {"video": ["6", 0]}),
        "9": NodeInstance("9", "video_gif", {"video": ["8", 0]}),
    })
    j = e.submit(wf)
    assert _wait(j) == "done", j.error
    assert j.result["assets"]
    e.shutdown()


def test_subgraph_structural_nodes(tmp_path: Path):
    e = _engine(tmp_path, 1)
    wf = Workflow(nodes={
        "1": NodeInstance("1", "subgraph_input", {"name": "src", "type": "IMAGE"}),
        "2": NodeInstance("2", "subgraph_output", {"subgraph": ["1", 0], "name": "out"}),
        "3": NodeInstance("3", "subgraph_instance", {"definition": ["2", 0]}),
    })
    assert _wait(e.submit(wf)) == "done"
    e.shutdown()


# ---------------------------------------------------------------- 模板

def test_all_templates_validate():
    r = default_registry()
    assert TemplateLibrary().validate_all(r) == {}


def test_template_catalog_and_get():
    lib = TemplateLibrary()
    assert set(lib.names()) == set(BUILTIN_TEMPLATES)
    for n in lib.names():
        wf = lib.get(n)
        assert wf.nodes and topological_order(wf) is not None
    cat = lib.catalog()
    assert all(x["nodes"] > 0 for x in cat)


def test_custom_template_registration():
    lib = TemplateLibrary()
    wf = Workflow(nodes={"1": NodeInstance("1", "int_primitive", {"value": 3})})
    lib.register("mine", wf)
    assert "mine" in lib.names() and lib.get("mine").nodes["1"].ntype == "int_primitive"
    with pytest.raises(Exception):
        lib.get("nope")


@pytest.mark.parametrize("name", ["text_to_image", "text_to_video", "image_to_video",
                                   "upscale_chain", "conditioning_stack",
                                   "quantized_sampling", "video_edit_chain"])
def test_templates_execute_end_to_end(name, tmp_path: Path):
    e = _engine(tmp_path, 1)
    wf = TemplateLibrary().get(name)
    # 收紧尺寸, 让测试在秒级完成 (不改变拓扑)
    for n in wf.nodes.values():
        for k in ("width", "height"):
            if k in n.inputs and isinstance(n.inputs[k], int) and n.inputs[k] > 128:
                n.inputs[k] = 64
        if "length" in n.inputs and n.inputs["length"] > 8:
            n.inputs["length"] = 4
    j = e.submit(wf)
    assert _wait(j) == "done", "%s: %s" % (name, j.error)
    e.shutdown()


def test_export_import_roundtrip():
    r = default_registry()
    wf = TemplateLibrary().get("text_to_video")
    graph = export_workflow(wf, r)
    assert {"nodes", "links", "last_node_id", "last_link_id", "version"} <= set(graph)
    assert len(graph["nodes"]) == len(wf.nodes)
    assert graph["links"]
    back = roundtrip(wf, r)
    assert set(back.nodes) == set(wf.nodes)
    assert all(back.nodes[k].ntype == wf.nodes[k].ntype for k in wf.nodes)
    assert validate_workflow(back, r) == {}


def test_import_rejects_garbage():
    with pytest.raises(Exception):
        import_workflow({"foo": 1})


def test_expand_subgraphs():
    lib = TemplateLibrary()
    wf = Workflow(nodes={
        "r": NodeInstance("r", "workflow_template_ref", {"name": "text_to_video"}),
    })
    out = expand_subgraphs(wf, lib)
    assert out.metadata["expanded_subgraphs"] == 1
    assert "r" not in out.nodes
    assert any(k.startswith("r__") for k in out.nodes)
    assert validate_workflow(out, default_registry()) == {}


# ---------------------------------------------------------------- 协议

def test_protocol_routes_and_features():
    p = MediaEngineProtocol()
    routes = p.routes()
    assert len(routes) >= 28
    assert {x["path"] for x in routes} >= {"/prompt", "/interrupt", "/ws",
                                           "/workflow_templates", "/capabilities"}
    code, d = p.dispatch("GET", "/features")
    assert code == 200 and d["self_developed"] and d["comfy_bridge"] is False
    assert d["node_types"] >= 150
    p.engine.shutdown()


def test_protocol_object_info_and_models():
    p = MediaEngineProtocol()
    code, d = p.dispatch("GET", "/object_info")
    assert code == 200 and len(d["nodes"]) >= 150
    code, d = p.dispatch("GET", "/models")
    assert code == 200 and "diffusion" in d["folders"]
    code, d = p.dispatch("GET", "/models/vae")
    assert code == 200 and d["folder"] == "vae"
    assert p.dispatch("GET", "/models/nope")[0] == 404
    p.engine.shutdown()


def test_protocol_prompt_history_events_ws(tmp_path: Path):
    p = MediaEngineProtocol(MediaEngineAPI(_engine(tmp_path, 1)))
    wf = TemplateLibrary().get("upscale_chain")
    for n in wf.nodes.values():
        if "scale_by" in n.inputs:
            n.inputs["scale_by"] = 1.0
    code, r = p.dispatch("POST", "/prompt", body=wf.to_dict())
    assert code == 200 and "prompt_id" in r, r
    j = p.engine.get(r["prompt_id"])
    assert _wait(j) == "done", j.error
    assert p.dispatch("GET", "/history")[1]
    assert p.dispatch("GET", "/history/" + j.id)[1]
    assert p.dispatch("GET", "/events", query={"prompt_id": j.id})[1]["events"]
    frames = p.dispatch("GET", "/ws")[1]["frames"]
    assert any(f["type"] == "execution_success" for f in frames)
    assert all("type" in f and "data" in f for f in frames)
    p.engine.shutdown()


def test_protocol_upload_userdata_view(tmp_path: Path):
    p = MediaEngineProtocol(MediaEngineAPI(_engine(tmp_path, 1)))
    code, d = p.dispatch("POST", "/upload/image", body={"name": "a.png", "data": "abc"})
    assert code == 200 and d["size"] == 3
    assert p.dispatch("POST", "/upload/mask", body={"name": "m.png", "data": "z"})[1]["type"] == "mask"
    assert p.dispatch("POST", "/userdata/a.json", body={"content": "{}"})[1]["written"]
    assert p.dispatch("DELETE", "/userdata/a.json")[1]["deleted"]
    assert p.dispatch("GET", "/view", query={"filename": "/etc/passwd"})[1]["error"]
    assert p.dispatch("GET", "/nope")[0] == 404
    assert p.dispatch("PATCH", "/features")[0] == 405
    p.engine.shutdown()


def test_protocol_workflow_ops():
    p = MediaEngineProtocol()
    a, b = TemplateLibrary().get("text_to_video"), TemplateLibrary().get("text_to_video")
    b.nodes["3"].inputs["text"] = "changed"
    code, d = p.dispatch("POST", "/workflow/diff", body={"a": a.to_dict(), "b": b.to_dict()})
    assert code == 200 and "3" in d["changed"]
    assert p.dispatch("POST", "/workflow/validate", body=a.to_dict())[1]["valid"]
    g = p.dispatch("POST", "/workflow/export", body=a.to_dict())[1]
    assert g["nodes"]
    imp = p.dispatch("POST", "/workflow/import", body=g)[1]
    assert imp["errors"] == {}
    assert p.dispatch("POST", "/workflow/validate",
                      body={"prompt": {"x": {"class_type": "unknown"}}})[1]["node_errors"]
    p.engine.shutdown()


def test_protocol_template_submit_and_batch(tmp_path: Path):
    p = MediaEngineProtocol(MediaEngineAPI(_engine(tmp_path, 2)))
    code, r = p.dispatch("POST", "/template/upscale_chain/submit")
    assert code == 200 and "prompt_id" in r
    assert _wait(p.engine.get(r["prompt_id"])) == "done"
    code, d = p.dispatch("POST", "/queue/batch", body={"op": "rerun", "ids": [r["prompt_id"]]})
    assert code == 200 and d["affected"] == 1 and len(d["submitted"]) == 1
    assert _wait(p.engine.get(d["submitted"][0])) == "done"
    assert p.dispatch("POST", "/queue/batch", body={"op": "clear_history"})[1]["affected"] >= 1
    assert p.dispatch("POST", "/queue/batch", body={"op": "bad"})[0] == 400
    assert p.dispatch("POST", "/queue/batch", body={"op": "interrupt_all"})[1]["affected"] >= 0
    p.engine.shutdown()


def test_engine_clear_pending(tmp_path: Path):
    e = _engine(tmp_path, 1)
    assert e.clear_pending() == 0
    assert e.clear_history() == 0
    e.shutdown()


# ---------------------------------------------------------------- 能力矩阵

def test_capability_matrix_counts_and_honesty():
    m = capability_matrix()
    assert m["engine"] == "tuan-mediaengine"
    assert m["node_types"] >= 150 and m["templates"] >= 9 and m["routes"] >= 28
    assert m["counts"]["aligned"] > 0 and m["counts"]["slot"] > 0
    assert m["counts"]["external"] > 0
    assert 0 < m["architecture_coverage_pct"] < 100
    assert any("不桥接" in x for x in m["honest_caveats"])
    md = capability_markdown()
    assert "能力矩阵" in md and "架构面覆盖率" in md and "诚实边界" in md


def test_no_comfy_bridge_anywhere():
    from tuan_cli.mediaengine import api, engine, protocol, capability
    import inspect
    for mod in (api, engine, protocol, capability):
        src = inspect.getsource(mod)
        assert "import comfy" not in src.lower()
        assert "localhost:8188" not in src
