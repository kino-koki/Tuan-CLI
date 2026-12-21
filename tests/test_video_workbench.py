"""自研原生视频工作台: 真跑 / 参数敏感性 / 容器核验 / 门禁变异判红。"""
from __future__ import annotations

import json
from argparse import Namespace
from pathlib import Path

import pytest

from tuan_cli.mediaengine.graph import validate_workflow
from tuan_cli.mediaengine.templates import import_workflow
from tuan_cli.mediaengine.video_workbench import (
    VIDEO_FACES, EditSpec, build_edit_workflow, export_canvas, run_edit_chain,
    verify_assets, workbench_status,
)

ROOT = Path(__file__).resolve().parent.parent
SMALL = dict(seed=3, length=4, steps=2, width=48, height=32)


@pytest.fixture(scope="module")
def run_result():
    return run_edit_chain(EditSpec(**SMALL), timeout=180)


# --- 规格 fail-closed ---
@pytest.mark.parametrize("kw", [
    {"width": 0}, {"length": 0}, {"steps": 0}, {"interpolate": 99},
    {"speed": 0}, {"fps": -1}, {"width": 4096}, {"length": 999},
])
def test_spec_rejects_invalid(kw):
    with pytest.raises(ValueError):
        EditSpec(**kw)


def test_spec_unknown_field_is_rejected():
    with pytest.raises(ValueError, match="未知规格字段"):
        EditSpec.from_dict({"seed": 1, "magic_quality": 999})


# --- 真建图 ---
def test_build_edit_workflow_shape():
    wf = build_edit_workflow(EditSpec(**SMALL))
    assert len(wf.nodes) == 12
    assert "13" in wf.nodes and wf.nodes["13"].ntype == "video_container_save"
    assert wf.metadata["template"] == "video_workbench_edit"
    from tuan_cli.mediaengine.engine import MediaEngine
    e = MediaEngine()
    try:
        assert validate_workflow(wf, e.registry) == {}
    finally:
        e.shutdown()
    # 链接引用必须指向已存在的节点
    for n in wf.nodes.values():
        for v in n.inputs.values():
            if isinstance(v, (list, tuple)) and len(v) == 2 and isinstance(v[0], str):
                assert v[0] in wf.nodes


def test_build_without_container_node():
    wf = build_edit_workflow(EditSpec(**SMALL, emit_container=False))
    assert "13" not in wf.nodes


# --- 真跑链 ---
def test_run_edit_chain_real(run_result):
    r = run_result
    assert r["ok"] is True and r["status"] == "done" and not r["error"]
    assert r["engine"] == "tuan-mediaengine" and r["external_process"] is False
    assert len(r["assets"]) >= 3
    assert r["execution_events"] >= 10
    assert "execution_start" in r["events"] and "execution_success" in r["events"]
    assert "executing" in r["events"] and "executed" in r["events"]
    v = r["verification"]
    assert v["ok"] and v["verified"] >= 3 and not v["failed"]
    assert len(v["containers"]) >= 2
    fmts = {c.get("format") for c in v["containers"]}
    assert "AVI/DIB" in fmts and "YUV4MPEG2" in fmts


def test_seed_changes_output_bytes():
    a = run_edit_chain(EditSpec(**SMALL), timeout=180)
    b = run_edit_chain(EditSpec(**dict(SMALL, seed=11)), timeout=180)
    assert a["ok"] and b["ok"]
    assert a["assets"][0]["sha256"] != b["assets"][0]["sha256"]


def test_prompt_and_interpolate_change_output_bytes():
    a = run_edit_chain(EditSpec(**SMALL), timeout=180)
    for kw in ({"prompt": "另一段描述"}, {"interpolate": 3}, {"deflicker": 0.8}):
        b = run_edit_chain(EditSpec(**dict(SMALL, **kw)), timeout=180)
        assert b["ok"]
        assert a["assets"][0]["sha256"] != b["assets"][0]["sha256"], kw


def test_steps_cfg_forwarded_but_honestly_not_weight_inference():
    wf = build_edit_workflow(EditSpec(**dict(SMALL, steps=9, cfg=2.0)))
    assert wf.nodes["4"].inputs["steps"] == 9
    assert wf.nodes["4"].inputs["cfg"] == 2.0
    s = workbench_status()
    assert any("steps / cfg" in c for c in s["workbench_caveats"])


# --- 核验器对抗 ---
def test_verify_assets_detects_hash_drift(run_result):
    assets = [dict(a) for a in run_result["assets"]]
    assets[0]["sha256"] = "0" * 64
    out = verify_assets(assets)
    assert not out["ok"]
    assert any(x["reason"] == "sha256_drift" for x in out["failed"])


def test_verify_assets_detects_missing(run_result):
    fake = [{"path": "/nonexistent/tuan-video/gone.png", "sha256": "0" * 64}]
    assert verify_assets(fake)["failed"][0]["reason"] == "missing"


def test_verify_assets_detects_bad_manifest(tmp_path, run_result):
    man = next(a for a in run_result["assets"]
               if a["path"].endswith(".container.json"))
    d = json.loads(Path(man["path"]).read_text(encoding="utf-8"))
    d["avi"]["sha256"] = "f" * 64
    bad = tmp_path / "bad.container.json"
    bad.write_text(json.dumps(d), encoding="utf-8")
    out = verify_assets([{"path": str(bad), "sha256": ""}])
    assert not out["ok"]
    assert any("container_manifest_invalid" in x["reason"] for x in out["failed"])


# --- 能力面 / 门禁变异 ---
def test_faces_have_real_proofs():
    rows = [(f, item, proof) for f, v in VIDEO_FACES.items() for item, proof in v]
    assert len(rows) == 30
    for face, item, proof in rows:
        mod = proof.split(":", 1)[0]
        p = ((ROOT / "tuan_cli" / mod) if mod.startswith("cli/")
             else (ROOT / "tuan_cli/mediaengine" / mod))
        assert p.is_file(), (face, item, proof)


def test_gate_faces_mutation_is_red():
    from scripts.check_video_workbench import check_faces
    faces = {k: [list(x) for x in v] for k, v in VIDEO_FACES.items()}
    assert check_faces(faces)["ok"] is True
    faces["output"][0][1] = "nowhere.py:ghost"
    assert check_faces(faces)["ok"] is False
    faces2 = {k: v for k, v in faces.items() if k != "interop"}
    assert check_faces(faces2)["ok"] is False


def test_gate_self_check():
    from scripts.check_video_workbench import run_check
    d = run_check()
    assert d["ok"] is True
    assert d["truth"]["items"]["slots_declared"] is True
    assert d["runtime"]["items"]["seed_sensitivity"] is True


# --- 真值 / CLI ---
def test_workbench_status_honest():
    s = workbench_status()
    assert s["self_developed"] and not s["comfy_bridge"] and not s["external_process"]
    assert len(s["open_slots"]) == s["capability_counts"]["slot"]
    assert len(s["video_faces"]) == 6
    assert s["node_types"] >= 150 and s["templates"] >= 9
    assert s["honest_caveats"]


def test_cli_parser_accepts_video():
    from tuan_cli.cli.parser import build_parser
    p = build_parser()
    assert p.parse_args(["video", "run", "--json"]).video_cmd == "run"
    assert p.parse_args(["video", "faces"]).func == "cmd_video"
    assert p.parse_args(["video", "canvas", "--output", "x.html"]).output == "x.html"


def test_cli_status_and_faces_json(capsys):
    from tuan_cli.cli.cmd_video import cmd_video
    assert cmd_video(Namespace(video_cmd="status", json=True)) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["engine"] == "tuan-mediaengine" and d["comfy_bridge"] is False
    assert cmd_video(Namespace(video_cmd="faces", json=True)) == 0
    assert json.loads(capsys.readouterr().out)["total"] == 30


def test_cli_run_json(capsys, tmp_path):
    from tuan_cli.cli.cmd_video import cmd_video
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps(SMALL), encoding="utf-8")
    rc = cmd_video(Namespace(video_cmd="run", json=True, spec=str(spec),
                             workdir=str(tmp_path), timeout=180,
                             no_container_check=False))
    assert rc == 0
    d = json.loads(capsys.readouterr().out)
    assert d["ok"] and d["verification"]["ok"]


def test_cli_validate_and_diff(tmp_path, capsys):
    from tuan_cli.cli.cmd_video import cmd_video
    from tuan_cli.mediaengine.engine import MediaEngine
    from tuan_cli.mediaengine.templates import export_workflow
    eng = MediaEngine()
    try:
        a = tmp_path / "a.json"; b = tmp_path / "b.json"
        a.write_text(json.dumps(export_workflow(
            build_edit_workflow(EditSpec(**SMALL)), eng.registry)), encoding="utf-8")
        b.write_text(json.dumps(export_workflow(
            build_edit_workflow(EditSpec(**dict(SMALL, seed=99))), eng.registry)),
            encoding="utf-8")
    finally:
        eng.shutdown()
    assert cmd_video(Namespace(video_cmd="validate", json=True, file=str(a))) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert cmd_video(Namespace(video_cmd="diff", json=True, a=str(a), b=str(b))) == 0
    assert isinstance(json.loads(capsys.readouterr().out), dict)


def test_snapshot_undo_removes_all_products(tmp_path):
    from tuan_cli.mediaengine.video_workbench import rewind_edit_chain
    out = tmp_path / ".tuan" / "mediaengine"
    r = run_edit_chain(EditSpec(**SMALL), workdir=str(out), timeout=180,
                       snapshot=True, snapshot_workspace=str(tmp_path))
    assert r["ok"] and r["snapshot"] is True
    assert r["snapshot_scope"] == ".tuan/mediaengine"
    assert r["snapshot_checkpoint"] and r["snapshot_record"]
    assert r["snapshot_new_files"] >= 3
    before = [p for p in out.rglob("*") if p.is_file()]
    assert len(before) >= 3
    u = rewind_edit_chain(snapshot_workspace=str(tmp_path))
    assert u["ok"] and u["undone"] == 1
    assert len(u["changed"]) >= len(before)
    assert not [p for p in out.rglob("*") if p.is_file()]


def test_snapshot_undo_restores_old_products(tmp_path):
    import hashlib
    from tuan_cli.mediaengine.video_workbench import rewind_edit_chain
    out = tmp_path / ".tuan" / "mediaengine"
    assert run_edit_chain(EditSpec(**SMALL), workdir=str(out), timeout=180)["ok"]
    old = {p: hashlib.sha256(p.read_bytes()).hexdigest()
           for p in out.rglob("*") if p.is_file()}
    r = run_edit_chain(EditSpec(**dict(SMALL, prompt="新镜头")), workdir=str(out),
                       timeout=180, snapshot=True, snapshot_workspace=str(tmp_path))
    assert r["ok"] and r["snapshot_pre_files"] == len(old)
    assert r["snapshot_new_files"] >= 3
    assert rewind_edit_chain(snapshot_workspace=str(tmp_path))["ok"]
    now = {p: hashlib.sha256(p.read_bytes()).hexdigest()
           for p in out.rglob("*") if p.is_file()}
    assert now == old


def test_snapshot_out_of_scope_fails_closed(tmp_path):
    outside = tmp_path.parent / "outside_video_products"
    r = run_edit_chain(EditSpec(**SMALL), workdir=str(outside), timeout=180,
                       snapshot=True, snapshot_workspace=str(tmp_path))
    assert r["ok"] is False
    assert "snapshot_error" in r and "不在后悔药纳管根内" in r["snapshot_error"]


def test_cli_undo_branch(tmp_path, capsys):
    from tuan_cli.cli.cmd_video import cmd_video
    out = tmp_path / ".tuan" / "mediaengine"
    rc = cmd_video(Namespace(video_cmd="run", json=True, spec=None,
                             workdir=str(out), timeout=180, no_container_check=False,
                             snapshot=True, snapshot_workspace=str(tmp_path)))
    assert rc == 0 and json.loads(capsys.readouterr().out)["snapshot_new_files"] >= 3
    rc2 = cmd_video(Namespace(video_cmd="undo", json=True, workspace=str(tmp_path),
                              n=1, force=False))
    assert rc2 == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True


def test_canvas_export(tmp_path):
    out = tmp_path / "canvas.html"
    info = export_canvas(str(out))
    assert out.is_file() and out.stat().st_size > 1000
    html = out.read_text(encoding="utf-8")
    assert "object_info" in html or "节点" in html or "node" in html.lower()
    assert info


# --------------------------------------------------- 非线性编辑 (transform 真接线)
def test_edit_spec_nonlinear_validation():
    """非法剪辑参数直接 ValueError, 不静默裁剪。"""
    for kw in (dict(trim_start=-1), dict(trim_end=2, trim_start=5),
               dict(retime_fps=-1), dict(concat_manifest="x.json"),
               dict(trim_end=-3)):
        try:
            EditSpec(**dict(SMALL, **kw))
        except ValueError:
            continue
        raise AssertionError("应当拒绝: %r" % kw)


def test_build_edit_workflow_wires_all_transform_nodes():
    """清单里声明的 transform 节点必须真进 DAG, 不能只写在 VIDEO_FACES。"""
    w = build_edit_workflow(EditSpec(**dict(
        SMALL, reuse_manifest="a.json", concat_manifest="b.json",
        trim_start=1, trim_end=6, reverse=True, retime_fps=24.0)))
    types = {v.ntype for v in w.nodes.values()}
    assert {"video_load", "video_concat", "video_trim", "video_reverse",
            "video_fps"} <= types
    assert w.metadata["mode"] == "nonlinear_reedit"
    # 生成段不该出现 (载入既有产物后跳过)
    assert "empty_video_latent" not in types
    # 默认规格的 DAG 形状不因新字段增加而改变
    base = build_edit_workflow(EditSpec(**SMALL))
    assert sorted(base.nodes, key=int) == [
        "1", "2", "3", "4", "5", "6", "7", "8", "9", "11", "12", "13"]


def test_reuse_manifest_byte_exact_reload_and_cuts(tmp_path):
    """真跑 A/B: 逐字节精确重建 + 每个 cut 参数真改变产物。"""
    out = tmp_path / ".tuan" / "mediaengine"
    small = dict(SMALL, pingpong=False, speed=1.0)
    base = run_edit_chain(EditSpec(**small), workdir=str(out), timeout=180)
    assert base["ok"]
    man = [a["metadata"]["manifest"] for a in base["assets"]
           if "manifest" in a.get("metadata", {})][0]

    def gif(r):
        return [a for a in r["assets"]
                if "APNG-as-GIF" in a.get("metadata", {}).get("format", "")][0]

    def run(**kw):
        return run_edit_chain(EditSpec(**dict(small, reuse_manifest=man, **kw)),
                              workdir=str(out), timeout=180)

    g = gif(base)
    plain = run()
    assert plain["ok"] and "video_load" in plain["node_types"]
    # 逐帧精确重建: 不带任何剪辑参数时产物与原产物哈希全同
    assert gif(plain)["sha256"] == g["sha256"]
    assert gif(run(reverse=True))["sha256"] != g["sha256"]
    assert gif(run(trim_start=1, trim_end=6))["frames"] != g["frames"]
    assert gif(run(retime_fps=24.0))["fps"] == 24.0
    cat = run(concat_manifest=man)
    assert "video_concat" in cat["node_types"]
    assert gif(cat)["frames"] > g["frames"]


def test_gate_nonlinear_group_is_green():
    from scripts.check_video_workbench import check_nonlinear
    d = check_nonlinear()
    assert d["ok"] is True, d
    assert d["items"]["byte_exact_reload"] is True
    assert d["items"]["reverse_changes_sha"] is True


# --------------------------------------------------- 真容器回读 (写出来的也能读回来)
def test_container_roundtrip_is_byte_exact_for_avi_and_lossy_for_y4m():
    """AVI (RGB DIB) 无损往返; Y4M (I420) 色度下采样有损, 如实不冒充。"""
    import tempfile
    from pathlib import Path
    from tuan_cli.mediaengine.container import (
        encode_avi, encode_y4m, load_video_container, write_video_container)
    from tuan_cli.mediaengine.pixels import Frame
    w, h = 32, 24
    fr = []
    for k in range(4):
        d = bytearray(w * h * 3)
        for j in range(h):
            for i in range(w):
                o = (j * w + i) * 3
                d[o:o + 3] = bytes(((i * 5 + k * 17) % 256,
                                    (j * 9 + k * 13) % 256, (i + j + k * 29) % 256))
        fr.append(Frame(w, h, bytes(d)))
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        (d / "x.avi").write_bytes(encode_avi(fr, fps=12.0))
        (d / "x.y4m").write_bytes(encode_y4m(fr, fps=12.0))
        a, fa, fmt_a = load_video_container(d / "x.avi")
        assert fa == 12.0 and fmt_a == "AVI/DIB" and len(a) == len(fr)
        assert all(x.data == y.data for x, y in zip(a, fr))   # 无损
        b, fb, fmt_b = load_video_container(d / "x.y4m")
        assert fb == 12.0 and fmt_b == "YUV4MPEG2" and len(b) == len(fr)
        assert any(x.data != y.data for x, y in zip(b, fr))   # 有损, 如实
        out = write_video_container(d / "c", fr, prefix="v", fps=12.0)
        m, fm, fmt = load_video_container(out["manifest"])
        assert fmt == "AVI/DIB" and fm == 12.0                # 清单优先无损侧
        assert all(x.data == y.data for x, y in zip(m, fr))
        import json
        man = json.loads(Path(out["manifest"]).read_text(encoding="utf-8"))
        man["avi"]["path"] = str(d / "gone.avi")
        Path(out["manifest"]).write_text(json.dumps(man), encoding="utf-8")
        y, _, fmt2 = load_video_container(out["manifest"])
        assert fmt2 == "YUV4MPEG2" and len(y) == len(fr)      # AVI 缺失才降级


def test_reuse_container_wires_load_node_and_cuts(tmp_path):
    """真跑 A/B: 三条容器入口进 DAG, 无损侧逐字节相同, 剪辑真改产物。"""
    out = tmp_path / ".tuan" / "mediaengine"
    small = dict(SMALL, pingpong=False, speed=1.0)
    base = run_edit_chain(EditSpec(**small), workdir=str(out), timeout=180)
    cm = [a["path"] for a in base["assets"] if a.get("metadata", {}).get("avi")][0]

    def gif(r):
        return [a for a in r["assets"]
                if "APNG-as-GIF" in a.get("metadata", {}).get("format", "")][0]

    def run(**kw):
        return run_edit_chain(EditSpec(**dict(small, **kw)),
                              workdir=str(out), timeout=180)

    g = gif(base)
    m = run(reuse_container=cm)
    assert m["ok"] and "video_container_load" in m["node_types"]
    assert gif(m)["sha256"] == g["sha256"]                    # 清单→AVI 无损
    a = run(reuse_container=cm.replace(".container.json", ".avi"))
    assert gif(a)["sha256"] == g["sha256"]                    # 裸 AVI 无损
    y = run(reuse_container=cm.replace(".container.json", ".y4m"))
    assert gif(y)["sha256"] != g["sha256"]                    # 裸 Y4M 有损
    assert gif(y)["frames"] == g["frames"]
    assert gif(run(reuse_container=cm, trim_start=1, trim_end=5))["sha256"] != g["sha256"]


def test_reuse_container_spec_validation():
    for kw in (dict(reuse_manifest="a.json", reuse_container="b.avi"),
               dict(concat_manifest="c.json")):
        try:
            EditSpec(**dict(SMALL, **kw))
        except ValueError:
            continue
        raise AssertionError("应当拒绝: %r" % kw)
    w = build_edit_workflow(EditSpec(**dict(SMALL, reuse_container="b.avi")))
    assert w.metadata["mode"] == "nonlinear_container_reedit"
    assert "empty_video_latent" not in {v.ntype for v in w.nodes.values()}


# --------------------------------------------- video run 一等入口 (CLI 真接线)
def test_video_run_first_class_args_are_parseable():
    """build_parser 真解析全部一等参数, 且不污染默认值 (SUPPRESS)。"""
    from tuan_cli.cli.cmd_video import RUN_SPEC_OVERRIDES
    from tuan_cli.cli.parser import build_parser
    p = build_parser()
    a = p.parse_args(["video", "run", "--reuse-container", "c.avi", "--reverse",
                      "--no-pingpong", "--trim-start", "1", "--retime-fps", "24",
                      "--prompt", "x", "--seed", "3", "--width", "48",
                      "--height", "32", "--length", "4", "--fps", "8",
                      "--output-fps", "16", "--filename-prefix", "p",
                      "--reuse-manifest", "m.json", "--concat-manifest", "n.json",
                      "--trim-end", "6"])
    assert a.video_cmd == "run" and a.func == "cmd_video"
    assert all(hasattr(a, k) for k in RUN_SPEC_OVERRIDES)
    assert a.reuse_container == "c.avi" and a.pingpong is False
    assert a.retime_fps == 24.0 and a.trim_start == 1
    b = p.parse_args(["video", "run"])
    assert not any(hasattr(b, k) for k in RUN_SPEC_OVERRIDES)


def test_gate_cli_surface_is_green():
    from scripts.check_video_workbench import check_cli_surface
    d = check_cli_surface()
    assert d["ok"] is True, d["items"]
    assert d["items"]["cli_matches_engine"] is True
    assert d["items"]["mutex_is_red"] is True


def test_cli_surface_mutant_dropped_override_is_red(monkeypatch):
    """变异: 合并逻辑漏接 reuse_container → 门禁必须判红 (不是只看参数存在)。"""
    import tuan_cli.cli.cmd_video as cv
    import scripts.check_video_workbench as gate
    monkeypatch.setattr(cv, "RUN_SPEC_OVERRIDES", ())
    d = gate.check_cli_surface()
    assert d["ok"] is False
    assert any(not v for k, v in d["items"].items() if k != "_exc")


def test_cli_surface_mutant_dead_run_is_red(monkeypatch):
    """变异: cmd_video 假装成功但不接 spec → 门禁必须判红。"""
    import tuan_cli.cli.cmd_video as cv
    import scripts.check_video_workbench as gate
    import json as _json

    def dead(args):
        print(_json.dumps({"ok": True, "assets": [], "node_types": []}))
        return 0

    monkeypatch.setattr(cv, "cmd_video", dead)
    d = gate.check_cli_surface()
    assert d["ok"] is False
