"""video 命令 —— 自研原生视频工作台的 CLI 一等入口。

把 mediaengine 的能力从「库 / Web 画布」推到命令行, 全程**不启动 ComfyUI**、
不依赖 8188 端口、不转发 /prompt, 只调用自研节点族与图引擎:

  tuan video status [--json]                       # 工作台真值汇总
  tuan video faces [--json]                        # 六能力面 × 实现位置
  tuan video nodes [--json]                        # 节点目录
  tuan video templates [--json]                    # 内建工作流模板
  tuan video run [--spec F.json] [一等参数...] [--snapshot]
                                                   # 真建图 → 真执行 → 真核验
                                                   # 一等参数: --prompt / --seed /
                                                   # --width/--height/--length /
                                                   # --reuse-container (AVI/Y4M/清单) /
                                                   # --reuse-manifest / --concat-manifest /
                                                   # --trim-start/--trim-end /
                                                   # --reverse / --retime-fps
                                                   # 显式参数覆盖 --spec 同名字段
  tuan video undo [--n N] [--force]                 # 后悔药还原视频工作台产物
  tuan video validate WF.json [--json]             # 提交期 node_errors
  tuan video diff A.json B.json [--json]           # 工作流 diff
  tuan video canvas --output PATH [--json]         # 导出离线可编辑画布
  tuan video queue|history [--json]                # 队列 / 历史 (进程内实例)

所有输出由现场真值生成; 失败返回非零并给出结构化原因, 不假成功。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict

from ._ui_singleton import console
from .parser import _register_command

_register_command("cmd_video", ".cmd_video")


# video run 的一等参数 → EditSpec 字段。门禁 check_cli_surface 会实检
# build_parser() 能解析且真跑通, 防止「参数注册了但没接进 spec」的假接线。
RUN_SPEC_OVERRIDES = (
    "prompt", "seed", "width", "height", "length", "fps", "output_fps",
    "filename_prefix", "reuse_container", "reuse_manifest", "concat_manifest",
    "trim_start", "trim_end", "reverse", "retime_fps", "pingpong",
)


def _emit(data: Any, json_mode: bool, text: str = "") -> None:
    if json_mode:
        print(json.dumps(data, ensure_ascii=False, indent=2, default=str))
    elif text:
        console.print(text)


def _load_json(path: str) -> Dict[str, Any]:
    p = Path(path).expanduser()
    if not p.is_file():
        raise FileNotFoundError(str(p))
    d = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(d, dict):
        raise ValueError("期望 JSON object")
    return d


def cmd_video(args: Any) -> int:
    """自研原生视频工作台入口。"""
    from ..mediaengine.api import MediaEngineAPI
    from ..mediaengine.graph import diff_workflows, validate_workflow
    from ..mediaengine.templates import BUILTIN_TEMPLATES, import_workflow
    from ..mediaengine.types import Workflow
    from ..mediaengine.video_workbench import (
        VIDEO_FACES, EditSpec, build_edit_workflow, export_canvas,
        rewind_edit_chain, run_edit_chain, workbench_status,
    )

    sub = getattr(args, "video_cmd", None) or "status"
    j = bool(getattr(args, "json", False))
    api = MediaEngineAPI()

    if sub == "status":
        s = workbench_status()
        _emit(s, j, "[bold]自研原生视频工作台[/bold] · %s\n"
              "能力面 %d 项 / 节点 %d 类 / 模板 %d / 架构覆盖 %.1f%%\n"
              "Comfy 桥接: 否 · 外部进程: 否 · 开放 slot: %d (如实登记)"
              % (s["baseline"], s["video_face_items"], s["node_types"],
                 s["templates"], s["architecture_coverage_pct"], len(s["open_slots"])))
        return 0

    if sub == "faces":
        d = {k: [{"item": a, "proof": b} for a, b in v]
             for k, v in VIDEO_FACES.items()}
        _emit({"engine": "tuan-mediaengine", "faces": d,
               "total": sum(len(v) for v in VIDEO_FACES.values())}, j,
              "六个能力面，逐项给出自研实现位置")
        return 0

    if sub == "nodes":
        cat = api.object_info()
        _emit({"count": len(cat), "nodes": cat}, j, "节点目录 %d 类" % len(cat))
        return 0

    if sub == "templates":
        names = sorted(BUILTIN_TEMPLATES)
        _emit({"count": len(names), "templates": names}, j,
              "内建工作流模板 %d 个" % len(names))
        return 0

    if sub == "run":
        raw = getattr(args, "spec", None)
        try:
            spec = EditSpec.from_dict(_load_json(raw)) if raw else EditSpec()
            # 一等参数显式覆盖 --spec 同名字段 (SUPPRESS 让未传的不出现);
            # replace 会重跑 __post_init__, 互斥/边界非法组合照样判红。
            overrides = {k: getattr(args, k) for k in RUN_SPEC_OVERRIDES
                         if hasattr(args, k)}
            if overrides:
                from dataclasses import replace
                spec = replace(spec, **overrides)
        except (ValueError, TypeError, OSError, json.JSONDecodeError) as e:
            _emit({"ok": False, "error": "bad_spec: %s" % e}, j)
            return 2
        r = run_edit_chain(spec, workdir=getattr(args, "workdir", None),
                           timeout=float(getattr(args, "timeout", 120) or 120),
                           container_check=not bool(getattr(args, "no_container_check", False)),
                           snapshot=bool(getattr(args, "snapshot", False)),
                           snapshot_workspace=getattr(args, "snapshot_workspace", None))
        _emit(r, j, "执行 %s · %d 节点 / %d 事件 / %d 资产 · 核验 %s"
              % (r.get("status"), r.get("node_count", 0), r.get("execution_events", 0),
                 len(r.get("assets", [])), r.get("verification", {}).get("ok")))
        return 0 if r["ok"] else 1

    if sub == "validate":
        try:
            wf = import_workflow(_load_json(args.file))
        except Exception as e:
            _emit({"ok": False, "error": "import_failed: %s" % e}, j)
            return 2
        errs = validate_workflow(wf, api.engine.registry)
        out = {"ok": not errs, "node_count": len(wf.nodes), "node_errors": errs}
        _emit(out, j, "校验 %s · %d 节点 / %d 处错误"
              % ("通过" if out["ok"] else "失败", out["node_count"], len(errs)))
        return 0 if out["ok"] else 1

    if sub == "diff":
        try:
            d = diff_workflows(import_workflow(_load_json(args.a)),
                               import_workflow(_load_json(args.b)))
        except Exception as e:
            _emit({"ok": False, "error": "diff_failed: %s" % e}, j)
            return 2
        _emit(d, j, "工作流 diff 完成")
        return 0

    if sub == "canvas":
        target = str(getattr(args, "output", None) or "video-canvas.html")
        try:
            info = export_canvas(target)
        except Exception as e:
            _emit({"ok": False, "error": "canvas_failed: %s" % e}, j)
            return 2
        _emit({"ok": True, **info}, j, "离线画布已导出: %s" % target)
        return 0

    if sub == "undo":
        undo_out: Any = rewind_edit_chain(snapshot_workspace=getattr(args, "workspace", None),
                                n=int(getattr(args, "n", 1) or 1),
                                force=bool(getattr(args, "force", False)))
        _emit(undo_out, j, "视频工作台还原: %s · 撤销 %d 条 / 改回 %d 个文件"
              % ("成功" if undo_out.get("ok") else "失败", undo_out.get("undone", 0),
                 len(undo_out.get("changed", []))))
        return 0 if undo_out.get("ok") else 1

    if sub == "queue":
        _emit(api.queue(), j, "队列状态")
        return 0

    if sub == "history":
        _emit(api.history(), j, "历史记录")
        return 0

    _emit({"ok": False, "error": "unknown_video_cmd: %s" % sub}, j)
    return 2


def register_video(sub: Any) -> None:
    """供 parser_commands 调用的子解析器注册 (与 cmd_image 同风格)。"""
    v = sub.add_parser("video", help="自研原生视频工作台: 状态/节点/建图/执行/画布/核验")
    v.add_argument("--json", action="store_true", help="输出 JSON")
    v.set_defaults(func="cmd_video", video_cmd="status")
    vs = v.add_subparsers(dest="video_cmd", required=False)

    p = vs.add_parser("status", help="工作台真值汇总 (能力矩阵/节点/模板/开放 slot)")
    p.add_argument("--json", action="store_true"); p.set_defaults(func="cmd_video", video_cmd="status")
    p = vs.add_parser("faces", help="六个视频能力面 × 自研实现位置")
    p.add_argument("--json", action="store_true"); p.set_defaults(func="cmd_video", video_cmd="faces")
    p = vs.add_parser("nodes", help="节点目录 (object_info)")
    p.add_argument("--json", action="store_true"); p.set_defaults(func="cmd_video", video_cmd="nodes")
    p = vs.add_parser("templates", help="内建工作流模板")
    p.add_argument("--json", action="store_true"); p.set_defaults(func="cmd_video", video_cmd="templates")

    p = vs.add_parser("run", help="真建图 → 真执行 → 真核验 (自研后端)")
    p.add_argument("--spec", default=None, help="EditSpec JSON 文件 (缺省用内置规格)")
    # 一等参数: 缺省用 SUPPRESS, 只有显式给出才覆盖 spec, 不与 --spec 默认值打架
    S = argparse.SUPPRESS
    p.add_argument("--prompt", default=S, help="镜头描述 (写入条件文本; 参考后端不做权重推理)")
    p.add_argument("--seed", type=int, default=S)
    p.add_argument("--width", type=int, default=S)
    p.add_argument("--height", type=int, default=S)
    p.add_argument("--length", type=int, default=S, help="生成帧数")
    p.add_argument("--fps", type=float, default=S)
    p.add_argument("--output-fps", type=float, default=S)
    p.add_argument("--filename-prefix", default=S)
    p.add_argument("--reuse-container", default=S,
                   help="载入自研 .avi / .y4m / .container.json 真解码回帧再剪辑")
    p.add_argument("--reuse-manifest", default=S, help="载入 PNG 帧目录清单再剪辑")
    p.add_argument("--concat-manifest", default=S, help="再载入一段拼接到尾部")
    p.add_argument("--trim-start", type=int, default=S)
    p.add_argument("--trim-end", type=int, default=S)
    p.add_argument("--reverse", action="store_true", default=S)
    p.add_argument("--retime-fps", type=float, default=S)
    p.add_argument("--pingpong", action=argparse.BooleanOptionalAction, default=S,
                   help="回环 (默认开启; --no-pingpong 关闭)")
    p.add_argument("--workdir", default=None, help="产物目录")
    p.add_argument("--timeout", type=float, default=120, help="等待上限秒")
    p.add_argument("--no-container-check", action="store_true", help="跳过容器头解析")
    p.add_argument("--snapshot", action="store_true",
                   help="接自研后悔药: 执行前拍产物前像, 之后可 tuan video undo 原子还原")
    p.add_argument("--snapshot-workspace", default=None,
                   help="后悔药纳管根 (默认当前目录; 产物目录须在其内)")
    p.add_argument("--json", action="store_true"); p.set_defaults(func="cmd_video", video_cmd="run")

    p = vs.add_parser("validate", help="提交期校验 node_errors")
    p.add_argument("file", help="工作流 JSON")
    p.add_argument("--json", action="store_true"); p.set_defaults(func="cmd_video", video_cmd="validate")
    p = vs.add_parser("diff", help="两份工作流 diff")
    p.add_argument("a"); p.add_argument("b")
    p.add_argument("--json", action="store_true"); p.set_defaults(func="cmd_video", video_cmd="diff")
    p = vs.add_parser("canvas", help="导出离线可编辑节点图画布")
    p.add_argument("--output", default="video-canvas.html")
    p.add_argument("--json", action="store_true"); p.set_defaults(func="cmd_video", video_cmd="canvas")
    p = vs.add_parser("undo", help="原子还原视频工作台产物 (provenance 隔离 / 漂移 fail-closed)")
    p.add_argument("--n", type=int, default=1, help="撤销最近 N 条 (默认 1)")
    p.add_argument("--workspace", default=None, help="后悔药纳管根")
    p.add_argument("--force", action="store_true", help="跳过漂移检测 (默认 fail-closed)")
    p.add_argument("--json", action="store_true"); p.set_defaults(func="cmd_video", video_cmd="undo")
    p = vs.add_parser("queue", help="队列状态")
    p.add_argument("--json", action="store_true"); p.set_defaults(func="cmd_video", video_cmd="queue")
    p = vs.add_parser("history", help="历史记录")
    p.add_argument("--json", action="store_true"); p.set_defaults(func="cmd_video", video_cmd="history")
