"""Web 服务的**媒体 / 代码动画**能力 (从 ``server.py`` 拆出的 mixin)。

只承载媒体任务队列 (MotionHarness + code-anim) 相关方法:
``_MediaMixin`` 由 ``WebServer`` 继承, 依赖宿主提供的 ``self.workspace`` 属性
(mixin 本身不实现 ``__init__``)。

设计口径与原实现完全一致:
- ``_mh_runner`` / ``_codeanim`` 仍以模块级别名引用 (与 ``server.py`` 同一对象);
- 所有 ``mh_*`` / ``codeanim_*`` 方法都是 fail-closed (拿不到项目 / 路径越界
  直接返回 ``{"ok": False, ...}``), 不抛异常打断请求循环。
"""

from __future__ import annotations

import json
import logging
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Optional

from . import mh_runner as _mh_runner
from . import code_anim_render as _codeanim
from .media_queue import report_progress

log = logging.getLogger(__name__)


class _MediaMixin:
    """媒体任务队列 (Phase 3) + MotionHarness / code-anim 工作台的方法集合。"""

    # 由宿主 WebServer 提供的属性 (注解仅供类型检查, 不产生运行期字段)
    workspace: str

    # ---------------- 媒体任务队列 (Phase 3) ----------------
    def _build_media_fn(self, kind: str, params: dict[str, Any]) -> Callable[[dict[str, Any]], Any]:
        """根据 kind 构造后台执行函数 (供 MediaQueue.submit 使用)。

        返回 fn(params) -> result 的闭包; fn 在后台线程执行, 返回值存入 job.result。
        params 中的相对路径 (image_path / out_path) 会在 fn 内部解析为绝对路径
        (相对 workspace)。
        """
        workspace = self.workspace or "."

        def _abs(p: str) -> str:
            """把 params 里的相对/绝对路径解析为绝对路径, 且**必须落在工作区内**。

            实证缺陷: 旧实现只做 ``workspace / p`` 拼接, 无任何包含性检查 ——
            客户端可直接传 ``out_path: "../outside.mp4"`` (写越界) 或
            ``image_path: "../../etc/secret"`` (读越界), 在后台线程把文件写到
            工作区之外 / 读取工作区之外的文件。与 ``_resolve_in_workspace``
            (handler.py) 同口径 fail-closed: 越界一律抛 ValueError (由
            MediaQueue 记为该 job 的 error, 不写盘)。相对路径与工作区内的
            绝对路径 (如上传接口返回的绝对 ``<ws>/media/<name>``) 均放行。
            """
            if not p:
                return p
            from pathlib import Path as _P
            base = _P(workspace or ".").resolve()
            pp = _P(p)
            cand = pp.resolve() if pp.is_absolute() else (base / pp).resolve()
            try:
                cand.relative_to(base)
            except ValueError:
                raise ValueError(
                    f"路径越界, 拒绝访问工作区之外: {p!r} (fail-closed)") from None
            return str(cand)

        if kind == "t2i":
            def fn(p: dict[str, Any]) -> dict[str, Any]:
                from ..media.diffusion_client import DiffusionClient
                out = p.get("out_path") or "media/t2i_out.png"
                out_abs = _abs(out)
                Path(out_abs).parent.mkdir(parents=True, exist_ok=True)
                report_progress(0.05, "提交文生图请求")
                r = DiffusionClient().text_to_image(
                    prompt=p.get("prompt") or "",
                    provider=p.get("provider") or "auto",
                    model=p.get("model") or "",
                    width=int(p.get("width") or 1024),
                    height=int(p.get("height") or 1024),
                    steps=int(p.get("steps") or 0),
                    seed=int(p.get("seed") or 0) or None,
                )
                if "error" in r:
                    raise ValueError(r["error"])
                report_progress(0.9, "写入图片")
                Path(out_abs).write_bytes(r["data"])
                return {"out_path": out_abs, "provider": r.get("provider"),
                        "model": r.get("model")}
            return fn

        if kind in ("t2v", "i2v"):
            def fn(p: dict[str, Any]) -> dict[str, Any]:
                from ..media.diffusion_client import DiffusionClient
                out = p.get("out_path") or f"media/{kind}_out.mp4"
                out_abs = _abs(out)
                Path(out_abs).parent.mkdir(parents=True, exist_ok=True)
                image_path = _abs(p.get("image_path") or "") if kind == "i2v" else ""
                report_progress(0.05, "提交视频生成请求")
                r = DiffusionClient().image_to_video(
                    prompt=p.get("prompt") or "",
                    image_path=image_path,
                    provider=p.get("provider") or "auto",
                    model=p.get("model") or "",
                    duration=float(p.get("duration") or 5.0),
                    aspect_ratio=p.get("aspect_ratio") or "16:9",
                )
                if "error" in r:
                    raise ValueError(r["error"])
                report_progress(0.9, "写入视频")
                Path(out_abs).write_bytes(r["data"])
                return {"out_path": out_abs, "provider": r.get("provider"),
                        "model": r.get("model")}
            return fn

        if kind == "tts":
            def fn(p: dict[str, Any]) -> dict[str, Any]:
                from .narration_tts import synthesize_narration
                text = p.get("text") or ""
                out = p.get("out_path") or "media/tts_out.wav"
                out_abs = _abs(out)
                Path(out_abs).parent.mkdir(parents=True, exist_ok=True)
                report_progress(0.1, "合成语音")
                return synthesize_narration(text, out_abs,
                                            voice=p.get("voice") or "",
                                            lang=p.get("lang") or "zh",
                                            engine=p.get("engine") or "auto")
            return fn

        if kind == "music":
            def fn(p: dict[str, Any]) -> dict[str, Any]:
                import subprocess
                from .code_anim_render import find_ffmpeg
                ff = find_ffmpeg() or "ffmpeg"
                out = p.get("out_path") or "media/music_out.wav"
                out_abs = _abs(out)
                Path(out_abs).parent.mkdir(parents=True, exist_ok=True)
                dur = float(p.get("duration") or 5.0)
                freq = float(p.get("freq") or 440.0)
                wave = p.get("waveform") or "sine"
                vol = float(p.get("volume") or 0.5)
                cmd = [ff, "-y", "-f", "lavfi",
                       "-i", f"{wave}=frequency={freq}:duration={dur}",
                       "-af", f"volume={vol}", out_abs]
                report_progress(0.1, "合成音频")
                r = subprocess.run(cmd, capture_output=True, timeout=60)
                if r.returncode != 0:
                    raise RuntimeError(f"ffmpeg 合成失败: {r.stderr.decode('utf-8', 'replace')[:200]}")
                report_progress(0.95, "写入音频")
                return {"out_path": out_abs, "duration": dur, "freq": freq, "waveform": wave}
            return fn

        if kind == "encode":
            def fn(p: dict[str, Any]) -> dict[str, Any]:
                imgs = p.get("images") or p.get("image_paths") or []
                if isinstance(imgs, str):
                    imgs = [imgs]
                imgs = [_abs(str(x)) for x in imgs if x]
                if not imgs:
                    raise ValueError(
                        "encode 需要 images 列表 (至少 1 张图, fail-closed)")
                out_abs = _abs(p.get("out_path") or "media/encode_out.mp4")
                Path(out_abs).parent.mkdir(parents=True, exist_ok=True)
                ff = _codeanim.find_ffmpeg() or "ffmpeg"
                fps = float(p.get("fps") or 30)
                per = float(p.get("duration") or 1.0)  # 每图显示秒数
                import tempfile
                report_progress(0.1, f"准备 {len(imgs)} 帧")

                def _q(pth: str) -> str:
                    s = str(Path(pth).resolve()).replace("\\", "/")
                    return "'" + s.replace("'", "'\\''") + "'"

                with tempfile.TemporaryDirectory() as td:
                    listf = Path(td) / "list.txt"
                    lines: list[str] = []
                    for img in imgs:
                        lines.append(f"file {_q(img)}")
                        lines.append(f"duration {per}")
                    lines.append(f"file {_q(imgs[-1])}")  # 重复末帧令 duration 生效
                    listf.write_text("\n".join(lines) + "\n", encoding="utf-8")
                    report_progress(0.5, "ffmpeg 编码")
                    r = subprocess.run(
                        [ff, "-y", "-f", "concat", "-safe", "0", "-i", str(listf),
                         "-r", str(fps), "-pix_fmt", "yuv420p", out_abs],
                        capture_output=True, timeout=300)
                if r.returncode != 0:
                    raise RuntimeError(
                        "ffmpeg 编码失败: "
                        + r.stderr.decode("utf-8", "replace")[:200])
                report_progress(0.95, "写入视频")
                return {"out_path": out_abs, "images": len(imgs), "fps": fps}
            return fn

        if kind == "codeanim":
            def fn(p: dict[str, Any]) -> dict[str, Any]:
                proj = p.get("project_json") or p.get("project")
                if not isinstance(proj, dict):
                    raise ValueError(
                        "codeanim 需要 project_json (对象, fail-closed)")
                err = _codeanim.validate_project(proj)
                if err:
                    raise ValueError(f"codeanim project_json 非法: {err}")
                out_abs = _abs(p.get("out_path") or "media/codeanim_out.mp4")
                Path(out_abs).parent.mkdir(parents=True, exist_ok=True)
                report_progress(0.05, "校验项目")

                def _on_prog(done: int, total: int) -> None:
                    try:
                        frac = 0.05 + 0.9 * (float(done) / max(1, int(total)))
                    except (TypeError, ValueError, ZeroDivisionError):
                        frac = 0.5
                    report_progress(frac, f"渲染 {done}/{total} 帧")

                _codeanim.render_video(proj, out_abs, on_progress=_on_prog)
                report_progress(0.97, "写入视频")
                return {"out_path": out_abs}
            return fn

        if kind == "graph":
            def fn(p: dict[str, Any]) -> dict[str, Any]:
                """后台跑数据流图 (长耗时视频生成不阻塞 HTTP 请求线程)。

                params: ``data`` (序列化图) / ``graph_id`` / ``name`` / ``force``。
                返回 run_graph 的 {results, logs, nodes}; 失败由 MediaQueue 记为 error。
                """
                from .graph_api import run_graph

                data = p.get("data")
                if not isinstance(data, dict):
                    raise ValueError("graph 任务需要 data (序列化图对象, fail-closed)")
                report_progress(0.1, "执行数据流图")
                result = run_graph(data, force=bool(p.get("force")),
                                   workspace=workspace)
                report_progress(0.95, "收尾")
                return result
            return fn

        raise ValueError(f"未知任务类型: {kind}")

    # ---------------- MotionHarness 代码动画工作台 ----------------
    def mh_status(self) -> dict[str, Any]:
        """/api/mh/status: mh CLI + Node 22 可用性探测 (不硬依赖, 仅展示)。"""
        res = _mh_runner.resolve_mh()
        return {
            "available": bool(res.get("ok")),
            "mh_cmd": res.get("mh_cmd") or "",
            "node_dir": res.get("node_dir") or "",
            "mh_home": res.get("mh_home") or "",
            "reason": res.get("reason") or "",
        }

    def _mh_root(self) -> Path:
        """``<workspace>/.tuan/mh`` 项目根 (resolve)。"""
        return (Path(self.workspace or ".").resolve() / ".tuan" / "mh")

    def mh_create_project(self, name: str = "",
                          identity: Optional[dict[str, Any]] = None,
                          template: Optional[str] = None) -> dict[str, Any]:
        """POST /api/mh/project: 脚手架一个新 mh 项目, 返回初版 mh.json + scene.js。"""
        try:
            created = _mh_runner.scaffold_project(self.workspace, name=name or None,
                                                  template=template)
        except RuntimeError as exc:
            return {"ok": False, "error": str(exc)}
        except Exception as exc:  # noqa: BLE001
            log.debug("WebServer.mh_create_project(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return {"ok": False, "error": f"脚手架异常: {exc}"}
        pid = created["project_id"]
        proj_dir = created["project_dir"]
        read = _mh_runner.read_project(proj_dir)
        # 在 mh.json 里追加轻量元数据 (不覆盖 mh 自己的字段)
        meta = {
            "tuan": {
                "created_at": int(time.time()),
                "created_by": (identity or {}).get("login") or "anonymous",
                "name": name or pid,
            }
        }
        if isinstance(read.get("mh_json"), dict):
            merged = dict(read["mh_json"])
            merged.setdefault("tuan", meta["tuan"])
            _mh_runner.write_mh_json(proj_dir, merged)
            read["mh_json"] = merged
        return {
            "ok": True,
            "project_id": pid,
            "project_dir": proj_dir,
            "mh_json": read["mh_json"],
            "scene_js": read["scene_js"],
        }

    def mh_read_project(self, project_id: str) -> dict[str, Any]:
        """GET /api/mh/project?id=: 读当前 mh.json + scene.js。"""
        target = _mh_runner.resolve_project_dir(self.workspace, project_id)
        if target is None:
            return {"ok": False, "error": "invalid project_id"}
        if not target.is_dir():
            return {"ok": False, "error": "project not found"}
        read = _mh_runner.read_project(str(target))
        return {
            "ok": True,
            "project_id": target.name,
            "project_dir": str(target),
            "mh_json": read["mh_json"],
            "scene_js": read["scene_js"],
        }

    def mh_list_projects(self) -> list[dict[str, Any]]:
        """GET /api/mh/projects: 列出 mh 根目录下的所有项目 (按 updated_at 倒序)。"""
        root = self._mh_root()
        if not root.is_dir():
            return []
        items: list[dict[str, Any]] = []
        for child in root.iterdir():
            if not child.is_dir():
                continue
            try:
                stat = child.stat()
            except OSError:
                continue
            name = child.name
            read = _mh_runner.read_project(str(child))
            mh_json = read.get("mh_json") or {}
            tuan_meta = mh_json.get("tuan") or {}
            if isinstance(tuan_meta, dict) and tuan_meta.get("name"):
                name = str(tuan_meta["name"])
            items.append({
                "project_id": child.name,
                "name": name,
                "updated_at": int(stat.st_mtime),
                "created_by": tuan_meta.get("created_by") if isinstance(tuan_meta, dict) else "",
            })
        items.sort(key=lambda x: x["updated_at"], reverse=True)
        return items

    def mh_write_scene(self, project_id: str, scene_js: str,
                       identity: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """PUT /api/mh/scene: 静态校验 + 原子写 src/scene.js。"""
        target = _mh_runner.resolve_project_dir(self.workspace, project_id)
        if target is None:
            return {"ok": False, "error": "invalid project_id"}
        if not target.is_dir():
            return {"ok": False, "error": "project not found"}
        res = _mh_runner.write_scene_js(str(target), scene_js)
        if res.get("ok") and identity:
            # 写入归因 (谁改了 scene.js); 失败不影响主流程
            try:
                (target / ".tuan_last_editor").write_text(
                    json.dumps({"login": identity.get("login"),
                                "at": int(time.time())}, ensure_ascii=False),
                    encoding="utf-8")
            except OSError:
                pass
        return res

    def mh_write_mhjson(self, project_id: str, mh_json: dict[str, Any]) -> dict[str, Any]:
        """PUT /api/mh/mhjson: 基本字段校验 + 原子写 mh.json。"""
        target = _mh_runner.resolve_project_dir(self.workspace, project_id)
        if target is None:
            return {"ok": False, "error": "invalid project_id"}
        if not target.is_dir():
            return {"ok": False, "error": "project not found"}
        return _mh_runner.write_mh_json(str(target), mh_json)

    def mh_render(self, project_id: str, out: str = "", codec: str = "",
                  fps: Any = None) -> dict[str, Any]:
        """POST /api/mh/render: 启动后台渲染 job, 返回 job_id 供前端轮询。"""
        target = _mh_runner.resolve_project_dir(self.workspace, project_id)
        if target is None:
            return {"ok": False, "error": "invalid project_id"}
        if not target.is_dir():
            return {"ok": False, "error": "project not found"}
        # out 仅接受文件名 (无路径分隔符); 默认 render-<ts>.<ext>
        # prores 只能装进 .mov 容器, 故默认扩展名随编码走。
        codec_key = (codec or "h264").strip().lower()
        safe_out = (out or "").strip()
        if safe_out:
            if "/" in safe_out or "\\" in safe_out or ".." in safe_out:
                return {"ok": False, "error": "out 必须是文件名, 不含路径"}
            if not safe_out.lower().endswith((".mp4", ".mov", ".gif", ".webm")):
                return {"ok": False, "error": "out 必须以 .mp4/.mov/.gif/.webm 结尾"}
            if codec_key == "prores" and safe_out.lower().endswith(".mp4"):
                return {"ok": False, "error": "prores 需 .mov 容器 (out 改成 .mov)"}
        else:
            ext = ".mov" if codec_key == "prores" else ".mp4"
            safe_out = f"render-{int(time.time())}{ext}"
        out_abs = (target / safe_out).resolve()
        try:
            out_abs.relative_to(target)
        except ValueError:
            return {"ok": False, "error": "out 路径越界"}
        opts: dict[str, Any] = {}
        if codec:
            opts["codec"] = codec
        if fps is not None:
            opts["fps"] = fps
        res = _mh_runner.render(str(target), str(out_abs), opts)
        if res.get("ok"):
            res["out_rel"] = f"{target.name}/{safe_out}"  # 供前端拼 /api/mh/media
        return res

    def mh_preview(self, project_id: str, times: list[Any],
                   contact_sheet: bool = False) -> dict[str, Any]:
        """POST /api/mh/preview: 启动后台关键帧预览 job, 返回 job_id。"""
        target = _mh_runner.resolve_project_dir(self.workspace, project_id)
        if target is None:
            return {"ok": False, "error": "invalid project_id"}
        if not target.is_dir():
            return {"ok": False, "error": "project not found"}
        return _mh_runner.preview(str(target), times or [], contact_sheet=contact_sheet)

    # ---------------- Code-anim 渲染后端 (WebServer 方法) ----------------
    def codeanim_render(self, project_json: dict[str, Any], out: str = "",
                        profile: bool = False) -> dict[str, Any]:
        """POST /api/codeanim/render: 启动后台渲染视频 job, 返回 job_id。

        project_json 必须通过 validate_project; out 仅接受文件名 (无路径分隔符),
        默认 ``render-<ts>.mp4``, 输出落在 ``<workspace>/.tuan/codeanim/`` 下。
        profile=True 时渲染结果含逐节点/逐帧性能分析 (``perf``)。
        """
        err = _codeanim.validate_project(project_json)
        if err:
            return {"ok": False, "error": err}
        if not _codeanim.ffmpeg_available():
            return {"ok": False, "error": "ffmpeg 不可用, 无法渲染"}
        root = _codeanim.codeanim_root(self.workspace)
        safe_out = (out or "").strip()
        if safe_out:
            if "/" in safe_out or "\\" in safe_out or ".." in safe_out:
                return {"ok": False, "error": "out 必须是文件名, 不含路径"}
            if not safe_out.lower().endswith(".mp4"):
                return {"ok": False, "error": "out 必须以 .mp4 结尾"}
        else:
            safe_out = f"render-{int(time.time())}.mp4"
        out_abs = (root / safe_out).resolve()
        try:
            out_abs.relative_to(root)
        except ValueError:
            return {"ok": False, "error": "out 路径越界"}
        fps = int(project_json.get("fps") or 30)
        job_id = _codeanim.start_render_job(project_json, str(out_abs),
                                            fps=fps, profile=bool(profile),
                                            workspace=self.workspace)
        return {"ok": True, "job_id": job_id, "out_rel": safe_out}

    def codeanim_contact(self, project_json: dict[str, Any], times: list[Any]) -> dict[str, Any]:
        """POST /api/codeanim/contact: 启动后台接触表 job, 返回 job_id。"""
        err = _codeanim.validate_project(project_json)
        if err:
            return {"ok": False, "error": err}
        safe_times: list[float] = []
        for t in (times or []):
            if isinstance(t, (int, float)) and not isinstance(t, bool):
                safe_times.append(float(t))
        if not safe_times:
            return {"ok": False, "error": "times 必须是非空数字数组"}
        root = _codeanim.codeanim_root(self.workspace)
        safe_out = f"contact-{int(time.time())}.png"
        out_abs = (root / safe_out).resolve()
        try:
            out_abs.relative_to(root)
        except ValueError:
            return {"ok": False, "error": "out 路径越界"}
        job_id = _codeanim.start_contact_job(project_json, safe_times, str(out_abs))
        return {"ok": True, "job_id": job_id, "out_rel": safe_out}
