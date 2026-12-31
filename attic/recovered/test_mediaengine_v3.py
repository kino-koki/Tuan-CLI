"""本轮完善项回归: 缓存/后端协商/合作节点/HDR/扩展管理/可视化/新路由。"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from tuan_cli.mediaengine import (ExecutionCache, Extension, ExtensionManager,
                                  LocalPartnerAdapter, MediaEngine,
                                  MediaEngineProtocol, TemplateLibrary, capability_matrix,
                                  decode_png16_meta, encode_png16, hdr10_metadata,
                                  layout, render_apng, render_html,
                                  write_hdr_master, write_showreel)
from tuan_cli.mediaengine.backends import (BackendCaps, ReferenceBackend, negotiate_caps)
from tuan_cli.mediaengine.nodes import NodeRegistry, NodeSpec
from tuan_cli.mediaengine.types import (BackendError, NodeInstance,
                                        PortType, Workflow)


def _wait(j, limit: int = 600) -> str:
    for _ in range(limit):
        if j.status in ("done", "error", "interrupted"):
            return j.status
        time.sleep(0.02)
    return j.status


def _engine(tmp_path: Path, workers: int = 1) -> MediaEngine:
    return MediaEngine(workdir=tmp_path, max_workers=workers)


# ---------------------------------------------------------------- 执行缓存

def test_execution_cache_lru_byte_budget():
    from tuan_cli.mediaengine.pixels import Frame
    c = ExecutionCache(max_bytes=1200, max_entries=10)
    big = Frame(20, 20, bytes(20 * 20 * 3))
    for i in range(8):
        c.put("k%d" % i, (big,))
    st = c.stats()
    assert st["entries"] <= 2 and st["bytes"] <= 1200
    assert st["evictions"] >= 6 and st["stores"] == 8
    assert c.get("k7") is not None and c.stats()["hits"] == 1
    assert c.stats()["hit_rate"] > 0
    assert c.clear() >= 1 and len(c) == 0


def test_execution_cache_persist_and_reject_corrupt(tmp_path: Path):
    from tuan_cli.mediaengine.pixels import Frame
    p = tmp_path / "cache.bin"
    c = ExecutionCache(persist_path=p)
    c.put("key", (Frame(4, 4, bytes(48)),))
    r = c.save()
    assert r["saved"] and r["entries"] == 1 and Path(r["path"]).exists()
    c2 = ExecutionCache(persist_path=p)
    assert c2.stats()["loaded"] == 1 and c2.get("key") is not None
    p.write_bytes(b"garbage")
    c3 = ExecutionCache(persist_path=p)
    assert c3.stats()["loaded"] == 0 and "MAGIC" in c3.stats()["last_error"]
    p.write_bytes(ExecutionCache.MAGIC + b"badsum" + b"blob")
    c4 = ExecutionCache(persist_path=p)
    assert "校验和" in c4.stats()["last_error"]


def test_engine_cache_stats_and_cross_restart(tmp_path: Path):
    e = _engine(tmp_path)
    wf = TemplateLibrary().get("upscale_chain")
    for n in wf.nodes.values():
        if "scale_by" in n.inputs: n.inputs["scale_by"] = 1.0
    j = e.submit(wf)
    assert _wait(j) == "done", j.error
    st = e.stats()["execution_cache"]
    assert st["entries"] >= 4 and st["bytes"] > 0
    assert j.result["execution_cache"]["entries"] == st["entries"]
    assert e.save_cache()["saved"]
    e.shutdown()
    e2 = _engine(tmp_path)
    assert e2.cache.stats()["loaded"] >= 4
    # 同参数再跑: 全部命中缓存
    j2 = e2.submit(wf)
    assert _wait(j2) == "done", j2.error
    assert j2.result["cached_nodes"]
    e2.shutdown()


# ---------------------------------------------------------------- 后端协商

class _CustomBackend(ReferenceBackend):
    def __init__(self) -> None:
        super().__init__()
        self.caps = BackendCaps(name="unit-test", device="cpu", supports_audio=True,
                                native_weights=True, max_side=256)


def test_negotiate_caps_and_set_backend(tmp_path: Path):
    with pytest.raises(BackendError):
        negotiate_caps(ReferenceBackend().caps, required=("native_weights",))
    ok = negotiate_caps(_CustomBackend().caps, required=("native_weights", "supports_t2i"))
    assert ok["backend"] == "unit-test" and not ok["missing"]
    e = _engine(tmp_path)
    assert e.set_backend(_CustomBackend(), required_caps=("native_weights",))["native_weights"]
    assert e.backend.capabilities()["name"] == "unit-test"
    with pytest.raises(BackendError):
        e.set_backend(ReferenceBackend(), required_caps=("native_weights",))
    assert e.backend.capabilities()["name"] == "unit-test"  # 拒绝切换, 不静默降级
    e.shutdown()


# ---------------------------------------------------------------- 合作节点

def test_partner_registry_switch_and_fail_closed():
    from tuan_cli.mediaengine.partner import PartnerRegistry
    r = PartnerRegistry()
    assert r.stats()["active"] == "local-deterministic"
    assert len(r.list()) == 1 and r.list()[0]["local"] is True
    assert r.unregister("local-deterministic")
    with pytest.raises(BackendError):
        r.current()
    with pytest.raises(BackendError):
        r.activate("missing")
    r.register(LocalPartnerAdapter(), activate=True)
    assert r.current().name == "local-deterministic"


@pytest.mark.parametrize("ntype,extra", [
    ("api_text_to_image", {"prompt": "olive"}),
    ("api_llm_text", {"prompt": "hello"}),
    ("api_sound_effects", {"text": "beep", "duration": 0.05}),
])
def test_partner_nodes_run(tmp_path, ntype, extra):
    e = _engine(tmp_path)
    j = e.submit(Workflow(nodes={"1": NodeInstance("1", ntype, extra)}))
    assert _wait(j) == "done", j.error
    e.shutdown()


def test_partner_nodes_chain_and_unregister(tmp_path: Path):
    e = _engine(tmp_path)
    wf = Workflow(nodes={
        "1": NodeInstance("1", "api_text_to_image", {"prompt": "a"}),
        "2": NodeInstance("2", "api_image_edit", {"image": ["1", 0], "prompt": "b"}),
        "3": NodeInstance("3", "api_upscale_exact", {"image": ["2", 0], "factor": 2}),
        "4": NodeInstance("4", "save_image", {"images": ["3", 0]}),
    })
    j = e.submit(wf)
    assert _wait(j) == "done", j.error
    assert j.result["assets"][0]["width"] == 128
    e.models.partners.unregister("local-deterministic")
    j2 = e.submit(Workflow(nodes={"1": NodeInstance("1", "api_llm_text",
                                                      {"prompt": "x"})}))
    assert _wait(j2) == "error" and "后端" in (j2.error or "")
    e.shutdown()


def test_api_video_nodes_and_save_audio(tmp_path: Path):
    e = _engine(tmp_path)
    wf = Workflow(nodes={
        "1": NodeInstance("1", "api_text_to_video", {"prompt": "p", "duration": 0.5}),
        "2": NodeInstance("2", "api_video_remix", {"video": ["1", 0], "image": ["3", 0]}),
        "3": NodeInstance("3", "api_text_to_image", {"prompt": "ref"}),
        "4": NodeInstance("4", "video_gif", {"video": ["2", 0]}),
        "5": NodeInstance("5", "api_sound_effects", {"text": "sfx", "duration": 0.05}),
        "6": NodeInstance("6", "save_audio", {"audio": ["5", 0], "filename_prefix": "sfx"}),
    })
    j = e.submit(wf)
    assert _wait(j) == "done", j.error
    kinds = {a["kind"] for a in j.result["assets"]}
    assert "audio" in kinds and "video" in kinds
    e.shutdown()


# ---------------------------------------------------------------- HDR

def test_png16_real_encoding(tmp_path: Path):
    w, h = 4, 3
    rgb = bytes((i * 7) % 256 for i in range(w * h * 3 * 2))
    p = tmp_path / "a.png"
    p.write_bytes(encode_png16(w, h, rgb))
    m = decode_png16_meta(p)
    assert m["bit_depth"] == 16 and (m["width"], m["height"]) == (w, h)
    assert m["max_cll"] >= 0 and m["sha256"]
    (tmp_path / "bad.png").write_bytes(b"x")
    with pytest.raises(ValueError):
        decode_png16_meta(tmp_path / "bad.png")


def test_hdr_metadata_and_master(tmp_path: Path):
    from tuan_cli.mediaengine.pixels import Frame
    m = hdr10_metadata(transfer="PQ", frames=3, max_cll=800, fps=24)
    assert m["color_primaries"] == "BT.2020" and "2084" in m["transfer_characteristics"]
    with pytest.raises(ValueError):
        hdr10_metadata(transfer="WRONG")
    fr = Frame(8, 8, bytes((i * 11) % 256 for i in range(8 * 8 * 3)))
    out = write_hdr_master(tmp_path / "m", [fr, fr], prefix="unit",
                           transfer="HLG", fps=8.0)
    assert out["frames"] == 2 and Path(out["manifest"]).exists()
    assert json.loads(Path(out["metadata"]).read_text())["frame_count"] == 2
    assert Path(out["first_frame"]["path"]).read_bytes()[24] == 16


def test_video_save_hdr_still_and_hevc_fail_closed(tmp_path: Path):
    e = _engine(tmp_path)
    base = {
        "1": NodeInstance("1", "checkpoint_loader", {}),
        "2": NodeInstance("2", "clip_text_encode", {"text": "hdr"}),
        "3": NodeInstance("3", "empty_video_latent",
                          {"width": 24, "height": 16, "length": 2}),
        "4": NodeInstance("4", "video_sampler", {"model": ["1", 0], "positive": ["2", 0],
                                                  "video_latent": ["3", 0],
                                                  "fps": 8.0, "steps": 2}),
        "5": NodeInstance("5", "create_video", {"frames": ["4", 0], "fps": 8.0}),
    }
    wf = Workflow(nodes={**base, "6": NodeInstance("6", "video_save_hdr",
                                                    {"video": ["5", 0],
                                                     "transfer": "PQ"})})
    j = e.submit(wf)
    assert _wait(j) == "done", j.error
    a = j.result["assets"][0]
    assert a["kind"] == "hdr" and a["metadata"]["transfer"] == "PQ"
    assert Path(a["path"]).exists() and a["metadata"]["frames"] >= 2
    wf2 = Workflow(nodes={**base, "6": NodeInstance("6", "video_save_hdr",
                                                     {"video": ["5", 0], "mode": "hevc"})})
    j2 = e.submit(wf2)
    assert _wait(j2) == "error" and "HEVC" in (j2.error or "")
    e.shutdown()


# ---------------------------------------------------------------- 扩展管理

def test_extension_manager_register_and_self_check(tmp_path: Path):
    reg = NodeRegistry()
    mgr = ExtensionManager(registry=reg)
    spec = NodeSpec(ntype="unit_ext_node", inputs={"v": PortType.INT},
                    outputs=("INT",), out_types=(PortType.INT,),
                    defaults={"v": 1}, category="primitives")
    wf = Workflow(nodes={"1": NodeInstance("1", "unit_ext_node", {"v": 2})})
    b = LocalPartnerAdapter()
    b.name = "unit-ext-adapter"
    ext = Extension(name="unit-ext", version="1.2",
                    node_specs=[(spec, lambda r, c: (r["v"],))],
                    templates={"unit_tpl": wf}, partner_backends=[b],
                    routes=[{"method": "GET", "path": "/unit"}],
                    check=lambda: (True, "ok"))
    r = mgr.register(ext)
    assert r["ok"] and reg.get("unit_ext_node") is not None
    assert "unit_tpl" in mgr.templates.names()
    assert "unit-ext-adapter" in mgr.partners.stats()["registered"]
    assert mgr.self_check()["ok"] and mgr.self_check()["checked"] >= 4
    assert mgr.stats()["nodes"] == 1
    assert {"method": "GET", "path": "/unit", "ext": "unit-ext"} in mgr.routes()
    with pytest.raises(BackendError):
        mgr.register(ext)
    dup = Extension(name="unit-dup", node_specs=[(spec, lambda r, c: (r["v"],))],
                    routes=[{"method": "GET", "path": "/unit"}])
    r2 = mgr.register(dup)
    assert not r2["ok"] and mgr.rejections
    assert mgr.unregister("unit-ext") and mgr.unregister("unit-dup")


def test_bad_extension_check_reported():
    mgr = ExtensionManager()
    ext = Extension(name="bad", check=lambda: (False, "deliberate"))
    mgr.register(ext)
    r = mgr.self_check()
    assert not r["ok"] and any("deliberate" in p for p in r["problems"])


# ---------------------------------------------------------------- 可视化

def test_layout_and_showreel(tmp_path: Path):
    wf = TemplateLibrary().get("upscale_chain")
    lay = layout(wf)
    assert lay["cols"] >= 3 and len(lay["boxes"]) == len(wf.nodes)
    assert len(lay["links"]) >= 4 and lay["order"]
    apng = render_apng(wf, [])
    assert apng[:8] == b"\x89PNG\r\n\x1a\n" and b"acTL" in apng[:200]
    h = render_html(wf, [])
    assert "自研媒体引擎" in h and "<script>" in h
    assert "http://" not in h and "https://" not in h
    assert "@keyframes" in h and "TUAN MEDIAENGINE" not in h
    out = write_showreel(tmp_path / "viz", wf, [])
    assert Path(out["apng"]).exists() and Path(out["html"]).exists()
    assert out["nodes"] == len(wf.nodes) and out["apng_bytes"] > 1000


def test_showreel_from_real_events(tmp_path: Path):
    e = _engine(tmp_path)
    wf = TemplateLibrary().get("upscale_chain")
    for n in wf.nodes.values():
        if "scale_by" in n.inputs: n.inputs["scale_by"] = 1.0
    j = e.submit(wf)
    assert _wait(j) == "done", j.error
    out = write_showreel(tmp_path / "viz2", wf, e.events(j.id))
    assert out["frames"] >= 5 and out["apng_sha256"]
    assert "execution_success" in Path(out["html"]).read_text(encoding="utf-8")
    e.shutdown()


# ---------------------------------------------------------------- 协议新路由

def test_protocol_new_routes(tmp_path: Path):
    p = MediaEngineProtocol()
    for path in ("/stats", "/partners", "/cache", "/extensions"):
        code, d = p.dispatch("GET", path)
        assert code == 200, (path, d)
    assert p.dispatch("GET", "/stats")[1]["execution_cache"]["entries"] >= 0
    assert p.dispatch("GET", "/partners")[1]["stats"]["active"] == "local-deterministic"
    assert "self_check" in p.dispatch("GET", "/extensions")[1]
    assert p.dispatch("POST", "/cache/save")[1]["saved"] is True
    assert p.dispatch("POST", "/visualize", body={"prompt_id": "nope"})[0] == 404
    assert len(p.routes()) >= 33
    p.engine.shutdown()


def test_protocol_visualize_real(tmp_path: Path):
    from tuan_cli.mediaengine import MediaEngineAPI
    p = MediaEngineProtocol(MediaEngineAPI(_engine(tmp_path)))
    wf = TemplateLibrary().get("upscale_chain")
    for n in wf.nodes.values():
        if "scale_by" in n.inputs: n.inputs["scale_by"] = 1.0
    code, r = p.dispatch("POST", "/prompt", body=wf.to_dict())
    assert code == 200
    assert _wait(p.engine.get(r["prompt_id"])) == "done"
    code, v = p.dispatch("POST", "/visualize", body={"prompt_id": r["prompt_id"]})
    assert code == 200 and Path(v["html"]).exists() and v["frames"] >= 5
    p.engine.shutdown()


# ---------------------------------------------------------------- 能力矩阵

def test_capability_matrix_v3():
    m = capability_matrix()
    assert m["architecture_coverage_pct"] >= 93.0
    assert m["counts"]["aligned"] >= 38 and m["counts"]["slot"] <= 3
    assert m["internal_items"] >= 48
    assert any("本地确定性适配器" in x for x in m["honest_caveats"])
    assert any("HEVC" in x for x in m["honest_caveats"])
