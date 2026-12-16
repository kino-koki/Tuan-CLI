"""本轮完善项回归: 真去噪数学 / WAV / GLB / safetensors / WebSocket 服务端。"""
from __future__ import annotations

import json
import socket
import struct
import time
from pathlib import Path

import pytest

from tuan_cli.mediaengine import (MediaEngine, MediaEngineWebSocketServer,
                                  TemplateLibrary, accept_key,
                                  capability_matrix, decode_wav, guided_denoise, grid_sha256, sigma_schedule,
                                  synth_pcm, validate_glb, write_demo_safetensors,
                                  write_glb, write_wav)
from tuan_cli.mediaengine import audio_codec, diffusion, mesh_codec, weights
from tuan_cli.mediaengine.types import NodeInstance, Workflow


def _wait(j, limit: int = 400) -> str:
    for _ in range(limit):
        if j.status in ("done", "error", "interrupted"):
            return j.status
        time.sleep(0.02)
    return j.status


# ---------------------------------------------------------------- sigma 调度与真去噪

def test_sigma_schedules_real_values():
    n = sigma_schedule(10, scheduler="normal")
    assert len(n) == 11 and n[-1] == 0.0 and n[0] > n[1]
    k = sigma_schedule(10, scheduler="karras")
    assert k[0] > k[1] and abs(k[0] - 14.614642) < 1e-4
    e = sigma_schedule(10, scheduler="exponential")
    assert e[0] > e[1]
    assert len(sigma_schedule(10, denoise=0.5)) < 11


def test_sigma_schedule_deterministic():
    assert sigma_schedule(12, scheduler="karras") == sigma_schedule(12, scheduler="karras")


def test_guided_denoise_is_real_iteration():
    """steps / cfg / seed / prompt / precision 全部真实改变结果, 且可复现。"""
    kw = dict(width=128, height=128, seed=3, positive="olive", negative="blur", cfg=7.0,
              steps=8, scheduler="normal", precision="fp32")
    g1, t1 = guided_denoise(**kw)
    g2, _ = guided_denoise(**kw)
    assert g1 == g2 and grid_sha256(g1) == grid_sha256(g2)
    assert t1[-1] == 0.0 and len(t1) == 9
    g3, _ = guided_denoise(**{**kw, "steps": 16})
    assert len(t1) != len(guided_denoise(**{**kw, "steps": 16})[1])
    assert grid_sha256(g3) != grid_sha256(g1)
    for key, val in [("cfg", 1.0), ("seed", 9), ("positive", "other"),
                     ("negative", "dark"), ("precision", "fp8"), ("scheduler", "karras")]:
        g, _ = guided_denoise(**{**kw, key: val})
        assert grid_sha256(g) != grid_sha256(g1), key


def test_denoise_progress_and_cancel():
    seen = []
    g, _ = guided_denoise(width=64, height=64, seed=1, positive="x", steps=5,
                          progress=lambda v, m, n: seen.append((v, m, n)))
    assert len(seen) == 5 and seen[-1][0] == 5
    calls = []
    guided_denoise(width=64, height=64, seed=1, positive="x", steps=3,
                   check=lambda: calls.append(1))
    assert len(calls) == 3


def test_grid_to_frame_and_backend_uses_math(tmp_path: Path):
    g, _ = guided_denoise(width=64, height=48, seed=2, positive="paper", steps=4)
    fr = diffusion.grid_to_frame(g, 8, 8, 64, 48, prompt="paper")
    assert (fr.width, fr.height) == (64, 48) and fr.sha256()
    e = MediaEngine(workdir=tmp_path, max_workers=1)
    wf = TemplateLibrary().get("text_to_image")
    for n in wf.nodes.values():
        if "width" in n.inputs: n.inputs["width"] = 64
        if "height" in n.inputs: n.inputs["height"] = 48
        if "steps" in n.inputs: n.inputs["steps"] = 3
    j = e.submit(wf)
    assert _wait(j) == "done", j.error
    ev = e.events(j.id)
    assert any(x["event"] == "progress" and "guided_denoise" in str(x["data"].get("name", ""))
               for x in ev)
    e.shutdown()


# ---------------------------------------------------------------- PCM / WAV

def test_pcm_synth_deterministic_and_sha():
    a = synth_pcm(duration=0.05, sample_rate=8000, seed=1, text="ambient")
    b = synth_pcm(duration=0.05, sample_rate=8000, seed=1, text="ambient")
    c = synth_pcm(duration=0.05, sample_rate=8000, seed=2, text="ambient")
    assert a.samples == b.samples and a.sha256() == b.sha256()
    assert a.sha256() != c.sha256()
    assert len(a.samples) == 400 and abs(a.duration - 0.05) < 1e-9
    assert all(-32768 <= x <= 32767 for x in a.samples)


def test_wav_roundtrip(tmp_path: Path):
    a = synth_pcm(duration=0.08, sample_rate=16000, seed=4, text="tone")
    p = write_wav(tmp_path / "a.wav", a)
    assert Path(p).read_bytes()[:4] == b"RIFF"
    back = decode_wav(p)
    assert back.sample_rate == 16000 and back.samples == a.samples


def test_pcm_ops():
    a = synth_pcm(duration=0.02, sample_rate=8000, seed=1)
    b = audio_codec.concat_pcm(a, a)
    assert len(b.samples) == 2 * len(a.samples)
    assert len(audio_codec.trim_pcm(b, 0.01, 0.03).samples) > 0
    g = audio_codec.gain_pcm(a, 0.0)
    assert all(x == 0 for x in g.samples)
    f = audio_codec.fade_pcm(a, 0.05)
    assert f.samples[0] == 0


def test_audio_nodes_real_wav(tmp_path: Path):
    e = MediaEngine(workdir=tmp_path, max_workers=1)
    wf = Workflow(nodes={
        "1": NodeInstance("1", "audio_structure",
                          {"duration": 0.03, "sample_rate": 8000, "text": "ambient"}),
        "2": NodeInstance("2", "audio_volume", {"audio": ["1", 0], "volume": 0.5}),
        "3": NodeInstance("3", "audio_fade", {"audio": ["2", 0], "fade": 0.02}),
        "4": NodeInstance("4", "save_audio", {"audio": ["3", 0],
                                               "filename_prefix": "out"}),
    })
    j = e.submit(wf)
    assert _wait(j) == "done", j.error
    a = j.result["assets"][0]
    assert a["kind"] == "audio" and Path(a["path"]).exists()
    assert Path(a["path"]).read_bytes()[:4] == b"RIFF" and a["sha256"]
    # 用同一路径接 load_audio, 验证真实解码节点
    wf2 = Workflow(nodes={
        "1": NodeInstance("1", "load_audio", {"audio": a["path"]}),
        "2": NodeInstance("2", "audio_trim", {"audio": ["1", 0],
                                               "start": 0.0, "end": 0.02}),
        "3": NodeInstance("3", "save_audio", {"audio": ["2", 0],
                                               "filename_prefix": "trimmed"}),
    })
    j2 = e.submit(wf2)
    assert _wait(j2) == "done", j2.error
    assert j2.result["assets"][0]["metadata"]["duration"] <= 0.021
    e.shutdown()


# ---------------------------------------------------------------- GLB

def test_glb_real_bytes_and_validate(tmp_path: Path):
    from tuan_cli.mediaengine.nodes_ext import Mesh
    m = Mesh(format="glb", vertices=64, faces=0, textures=())
    raw = mesh_codec.build_glb(m)
    assert raw[:4] == b"glTF" and struct.unpack("<I", raw[8:12])[0] == len(raw)
    assert b"JSON" in raw[:24] and b"BIN\x00" in raw
    p, sha = write_glb(tmp_path / "m.glb", m)
    d = validate_glb(p)
    assert d["version"] == 2 and d["total"] == Path(p).stat().st_size
    assert d["vertices"] == 64 and d["generator"] == "tuan-mediaengine"
    assert d["has_bin"] and len(sha) == 64


def test_mesh_export_node_real_glb(tmp_path: Path):
    e = MediaEngine(workdir=tmp_path, max_workers=1)
    wf = Workflow(nodes={
        "1": NodeInstance("1", "mesh_structure", {"format": "glb", "vertices": 36}),
        "2": NodeInstance("2", "mesh_export", {"mesh": ["1", 0],
                                                "filename_prefix": "unit"}),
    })
    j = e.submit(wf)
    assert _wait(j) == "done", j.error
    a = j.result["assets"][0]
    assert a["kind"] == "mesh" and Path(a["path"]).read_bytes()[:4] == b"glTF"
    assert a["metadata"]["vertices"] == 36
    e.shutdown()


# ---------------------------------------------------------------- safetensors

def test_safetensors_manifest_real(tmp_path: Path):
    p = write_demo_safetensors(tmp_path / "demo.safetensors")
    m = weights.parse_safetensors_header(p)
    assert m.tensor_count == 2 and m.declared_bytes > 0
    assert m.metadata["format"] == "pt" and m.sha256_head
    d = m.to_dict()
    assert d["dtypes"] == ["F16", "F32"] and d["tensors"][0]["shape"] == [16, 16]


def test_safetensors_rejects_bad_header(tmp_path: Path):
    with pytest.raises(ValueError):
        weights.parse_safetensors_header(tmp_path / "missing.st")
    bad = tmp_path / "bad.st"; bad.write_bytes(struct.pack("<Q", 999) + b"{}")
    with pytest.raises(ValueError):
        weights.parse_safetensors_header(bad)


def test_weight_registry_and_loader_integration(tmp_path: Path):
    p = write_demo_safetensors(tmp_path / "model.st")
    e = MediaEngine(workdir=tmp_path, max_workers=1)
    m = e.models.register_weight_file(p, alias="real-model")
    assert m["tensor_count"] == 2 and "weights" in e.models.stats()
    wf = Workflow(nodes={
        "1": NodeInstance("1", "unet_loader", {"unet_name": "real-model"}),
        "2": NodeInstance("2", "clip_text_encode", {"text": "x"}),
        "3": NodeInstance("3", "empty_latent_image", {"width": 32, "height": 32}),
        "4": NodeInstance("4", "ksampler", {"model": ["1", 0], "positive": ["2", 0],
                                             "latent_image": ["3", 0], "steps": 2}),
        "5": NodeInstance("5", "save_image", {"images": ["4", 0]}),
    })
    j = e.submit(wf)
    assert _wait(j) == "done", j.error
    # loader 输出升级为带真实指纹的 ModelRef
    refs = [n for n in e.models.list_models("diffusion") if n["name"] == "real-model"]
    assert refs and refs[0]["revision"] == m["sha256_head"]
    e.shutdown()


# ---------------------------------------------------------------- WebSocket 服务端

def _ws_connect(port: int) -> socket.socket:
    s = socket.create_connection(("127.0.0.1", port), timeout=3)
    key = "dGhlIHNhbXBsZSBub25jZQ=="
    req = ("GET /ws HTTP/1.1\r\nHost: 127.0.0.1\r\nUpgrade: websocket\r\n"
           "Connection: Upgrade\r\nSec-WebSocket-Key: " + key +
           "\r\nSec-WebSocket-Version: 13\r\n\r\n")
    s.sendall(req.encode("latin-1"))
    buf = b""
    while b"\r\n\r\n" not in buf:
        buf += s.recv(4096)
    assert b"101 Switching Protocols" in buf
    assert accept_key(key).encode() in buf
    return s, buf.split(b"\r\n\r\n", 1)[1]


def _read_frame(s: socket.socket, rest: bytes = b""):
    def take(n: int):
        nonlocal rest
        while len(rest) < n:
            rest += s.recv(4096)
        out, rest = rest[:n], rest[n:]
        return out
    b0, b1 = take(2)
    ln = b1 & 0x7F
    if ln == 126: ln = struct.unpack(">H", take(2))[0]
    elif ln == 127: ln = struct.unpack(">Q", take(8))[0]
    data = take(ln) if ln else b""
    return (b0 & 0x0F), data, rest


def test_ws_server_real_push(tmp_path: Path):
    e = MediaEngine(workdir=tmp_path, max_workers=1)
    srv = MediaEngineWebSocketServer(e)
    port = srv.start()
    try:
        s, rest = _ws_connect(port)
        types = []
        rest = rest
        wf = TemplateLibrary().get("upscale_chain")
        for n in wf.nodes.values():
            if "scale_by" in n.inputs: n.inputs["scale_by"] = 1.0
        e.submit(wf)
        deadline = time.time() + 8
        while time.time() < deadline and "execution_success" not in types:
            try:
                op, data, rest = _read_frame(s, rest)
                if op == 1:
                    types.append(json.loads(data.decode())["type"])
            except socket.timeout:
                break
        assert "status" in types
        assert "execution_start" in types and "execution_success" in types
        assert "progress" in types or "executing" in types
        assert srv.stats()["frames_sent"] >= 5
        assert srv.stats()["connections"] >= 1
        s.close()
    finally:
        srv.stop()
        e.shutdown()
    assert srv.stats()["running"] is False


def test_ws_frame_encoding_and_reject_bad_path(tmp_path: Path):
    e = MediaEngine(workdir=tmp_path, max_workers=1)
    srv = MediaEngineWebSocketServer(e); port = srv.start()
    try:
        fr = srv and __import__("tuan_cli.mediaengine.transport", fromlist=["encode_text_frame"]).encode_text_frame("hi")
        assert fr[0] == 0x81 and fr[1] == 2 and fr[2:] == b"hi"
        s = socket.create_connection(("127.0.0.1", port), timeout=3)
        s.sendall(b"GET /nope HTTP/1.1\r\n\r\n")
        assert b"404" in s.recv(1024)
        s.close()
    finally:
        srv.stop(); e.shutdown()


# ---------------------------------------------------------------- 能力矩阵

def test_capability_matrix_improved():
    m = capability_matrix()
    assert m["architecture_coverage_pct"] >= 90.0
    assert m["counts"]["slot"] <= 4
    assert m["counts"]["aligned"] >= 31
    assert any("分数函数不是训练好的 UNet" in x for x in m["honest_caveats"])
    assert m["internal_items"] >= 42
