# -*- coding: utf-8 -*-
"""导出编码选项: Export 节点 codec 真正生效 (此前被忽略)。

覆盖:
  * ``_resolve_encoder``: h264 回退顺序 / hevc 缺失 fail-closed / prores pix_fmt /
    未知编码 ValueError;
  * ``render_video(codec=...)``: h264 mp4 与 prores mov 真实产出; hevc 缺失 fail-closed;
  * ``mh_runner.render`` 把 codec 透传给渲染层;
  * ``/api/mh/render`` 默认扩展名随编码走, prores+.mp4 被拒。
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from tuan_cli.web import code_anim_render as cr
from tuan_cli.web import mh_runner


def _proj() -> dict:
    return {"width": 160, "height": 96, "fps": 6, "duration": 0.5,
            "nodes": [{"type": "bg", "start": 0, "end": 0.5,
                       "props": {"type": "solid", "color": "#123456"}}]}


class TestResolveEncoder:
    def test_unknown_codec_fail_closed(self):
        with pytest.raises(ValueError, match="未知编码"):
            cr._resolve_encoder("ffmpeg", "av1")

    def test_h264_fallback_order(self, monkeypatch):
        monkeypatch.setattr(cr, "_ffmpeg_encoders", lambda _f: " h264_mf ")
        assert cr._resolve_encoder("ffmpeg", "h264") == ("h264_mf", [], "yuv420p")

    def test_libx264_gets_preset(self, monkeypatch):
        monkeypatch.setattr(cr, "_ffmpeg_encoders", lambda _f: " libx264 ")
        enc, args, pix = cr._resolve_encoder("ffmpeg", "h264")
        assert enc == "libx264" and args == ["-preset", "veryfast"] and pix == "yuv420p"

    def test_hevc_missing_fail_closed(self, monkeypatch):
        monkeypatch.setattr(cr, "_ffmpeg_encoders", lambda _f: " libx264 ")
        with pytest.raises(RuntimeError, match="hevc"):
            cr._resolve_encoder("ffmpeg", "hevc")

    def test_hevc_present(self, monkeypatch):
        monkeypatch.setattr(cr, "_ffmpeg_encoders", lambda _f: " libx265 ")
        enc, args, pix = cr._resolve_encoder("ffmpeg", "HEVC")
        assert enc == "libx265" and "-tag:v" in args and pix == "yuv420p"

    def test_prores_pix_fmt(self, monkeypatch):
        monkeypatch.setattr(cr, "_ffmpeg_encoders", lambda _f: " prores_ks ")
        enc, args, pix = cr._resolve_encoder("ffmpeg", "prores")
        assert enc == "prores_ks" and pix == "yuv422p10le"


class TestRenderVideoCodec:
    def test_h264_default_real(self, tmp_path):
        if not cr.find_ffmpeg():
            pytest.skip("ffmpeg 不可用")
        out = tmp_path / "v.mp4"
        cr.render_video(_proj(), str(out), codec="h264")
        assert out.is_file() and out.stat().st_size > 100

    def test_prores_real_mov(self, tmp_path):
        if not cr.find_ffmpeg():
            pytest.skip("ffmpeg 不可用")
        if "prores_ks" not in cr._ffmpeg_encoders(cr.find_ffmpeg() or ""):
            pytest.skip("本机 ffmpeg 无 prores_ks")
        out = tmp_path / "v.mov"
        cr.render_video(_proj(), str(out), codec="prores")
        assert out.is_file() and out.stat().st_size > 100

    def test_hevc_fail_closed_when_missing(self, tmp_path):
        if not cr.find_ffmpeg():
            pytest.skip("ffmpeg 不可用")
        if "libx265" in cr._ffmpeg_encoders(cr.find_ffmpeg() or ""):
            pytest.skip("本机 ffmpeg 支持 hevc, 不触发 fail-closed")
        with pytest.raises(RuntimeError, match="hevc"):
            cr.render_video(_proj(), str(tmp_path / "v.mp4"), codec="hevc")


class TestMhRenderForwardsCodec:
    def test_codec_reaches_renderer(self, tmp_path, monkeypatch):
        if not cr.find_ffmpeg():
            pytest.skip("ffmpeg 不可用 (scaffold 需要渲染后端)")
        created = mh_runner.scaffold_project(str(tmp_path), name="codec")
        captured: dict = {}

        def fake(project_json, out_path, **kw):
            captured.update(kw)
            captured["out"] = out_path
            return {"out_path": out_path}

        monkeypatch.setattr(mh_runner._renderer, "render_video", fake)
        res = mh_runner.render(created["project_dir"],
                               str(Path(created["project_dir"]) / "r.mp4"),
                               {"codec": "ProRes", "fps": 12})
        assert res["ok"]
        deadline = 10.0
        waited = 0.0
        while waited < deadline:
            job = mh_runner.get_job(res["job_id"])
            if job and job.get("status") in ("done", "error"):
                break
            time.sleep(0.02)
            waited += 0.02
        assert captured.get("codec") == "prores"
        assert captured.get("fps") == 12


class TestServerRenderContainer:
    def _server(self, tmp_path):
        from tuan_cli.web.server import WebServer
        return WebServer(kernel=None, workspace=str(tmp_path), port=0)

    def test_prores_defaults_to_mov(self, tmp_path):
        srv = self._server(tmp_path)
        created = mh_runner.scaffold_project(str(tmp_path), name="prores")
        res = srv.mh_render(project_id=created["project_id"], codec="prores")
        assert res["ok"] and res["out_rel"].endswith(".mov"), res

    def test_prores_with_mp4_rejected(self, tmp_path):
        srv = self._server(tmp_path)
        created = mh_runner.scaffold_project(str(tmp_path), name="prores2")
        res = srv.mh_render(project_id=created["project_id"], out="x.mp4",
                            codec="prores")
        assert res["ok"] is False and "mov" in res["error"].lower()
