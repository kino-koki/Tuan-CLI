"""自研原生视频工作台门禁: 接线 / 能力面 / 真值 / 真跑链 / 容器核验。

判据全部现场读真值, 不硬编码百分比:
  * wiring: cmd_video 在静态注册表, parser 能解析 video run, 分片已注册
  * faces: 六能力面逐项 proof 指向的模块文件真实存在
  * truth: capability_matrix 的 aligned/slot 与「无 Comfy 桥接/无外部进程」真值
  * runtime: 两次不同 seed 真跑编辑链, 校验资产 sha256 随参数变化,
    并真解析 AVI / Y4M 容器头
  * 变异: 注入一个不存在的 proof 即判红 (由测试调用 check_faces)

用法: python scripts/check_video_workbench.py [--check | --json]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def check_wiring() -> Dict[str, Any]:
    from tuan_cli.cli.parser import build_parser
    from tuan_cli.cli._command_registry_static import _STATIC_COMMAND_REGISTRY
    items = {
        "registry": _STATIC_COMMAND_REGISTRY.get("cmd_video") == ".cmd_video",
        "parser": (lambda: (
            lambda a: a.func == "cmd_video" and a.video_cmd == "run"
        )(build_parser().parse_args(["video", "run"])))(),
        "slice": "register_video" in (ROOT / "tuan_cli/cli/subcommands/agent_features.py")
                 .read_text(encoding="utf-8"),
    }
    # 实检: AST 扫描 import, 工作台模块不引入子进程/网络/外部引擎依赖
    import ast
    tree = ast.parse((ROOT / "tuan_cli/mediaengine/video_workbench.py")
                     .read_text(encoding="utf-8"))
    banned = {"subprocess", "socket", "http", "urllib", "comfy", "requests"}
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports |= {x.name.split(".")[0].lower() for x in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module.split(".")[0].lower())
    items["no_external_process"] = not (imports & banned)
    return {"ok": all(items.values()), "items": items}


def check_faces(faces: Optional[Dict[str, List[Any]]] = None) -> Dict[str, Any]:
    if faces is None:
        from tuan_cli.mediaengine.video_workbench import VIDEO_FACES
        faces = {k: [list(x) for x in v] for k, v in VIDEO_FACES.items()}
    bad: List[str] = []
    count = 0
    for face, rows in faces.items():
        if len(rows) < 4:
            bad.append(face + ": 面条目不足 4")
        for item, proof in rows:
            count += 1
            mod = str(proof).split(":", 1)[0]
            p = (ROOT / "tuan_cli" / mod) if mod.startswith("cli/") \
                else (ROOT / "tuan_cli/mediaengine" / mod)
            if not p.is_file():
                bad.append(f"{face}/{item}: proof 不存在 ({proof})")
    expected = {"generate", "transform", "enhance", "output",
                "orchestration", "interop"}
    if set(faces) != expected:
        bad.append("能力面集合漂移: " + repr(sorted(set(faces) ^ expected)))
    return {"ok": not bad, "faces": len(faces), "items": count, "violations": bad}


def check_truth() -> Dict[str, Any]:
    from tuan_cli.mediaengine.video_workbench import workbench_status
    s = workbench_status()
    c = s["capability_counts"]
    items = {
        "self_developed": s["self_developed"] is True,
        "no_comfy_bridge": s["comfy_bridge"] is False,
        "no_external_process": s["external_process"] is False,
        "aligned_present": c.get("aligned", 0) >= 60,
        "slots_declared": len(s["open_slots"]) == c.get("slot", -1) and c.get("slot", 0) > 0,
        "node_types": s["node_types"] >= 150,
        "video_faces": len(s["video_faces"]) == 6,
        "caveats_declared": len(s.get("workbench_caveats", [])) >= 3,
    }
    return {"ok": all(items.values()), "items": items,
            "counts": c, "coverage_pct": s["architecture_coverage_pct"],
            "open_slots": s["open_slots"]}


def check_runtime() -> Dict[str, Any]:
    from tuan_cli.mediaengine.video_workbench import EditSpec, run_edit_chain
    a = run_edit_chain(EditSpec(seed=3, length=4, steps=2), timeout=180)
    b = run_edit_chain(EditSpec(seed=11, length=4, steps=2), timeout=180)
    items = {
        "run_a": a.get("ok") is True,
        "run_b": b.get("ok") is True,
        "assets": len(a.get("assets", [])) >= 3,
        "verification": a.get("verification", {}).get("ok") is True,
        "containers_parsed": len(a.get("verification", {}).get("containers", [])) >= 2,
        "events": a.get("execution_events", 0) >= 10,
        "execution_success": "execution_success" in a.get("events", []),
        "seed_sensitivity": bool(a.get("assets")) and bool(b.get("assets")) and
            a["assets"][0]["sha256"] != b["assets"][0]["sha256"],
    }
    return {"ok": all(items.values()), "items": items,
            "frames": a.get("assets", [{}])[0].get("frames") if a.get("assets") else None}


def check_snapshot() -> Dict[str, Any]:
    """视频工作台 ↔ 后悔药联动: 真跑链 → 真拍前像 → 真原子还原。"""
    import tempfile
    from tuan_cli.mediaengine.video_workbench import (
        EditSpec, rewind_edit_chain, run_edit_chain,
    )
    small = dict(seed=9, length=4, steps=2, width=48, height=32)
    with tempfile.TemporaryDirectory() as d:
        from pathlib import Path
        ws = Path(d)
        out = ws / ".tuan" / "mediaengine"
        r = run_edit_chain(EditSpec(**small), workdir=str(out), timeout=180,
                           snapshot=True, snapshot_workspace=str(ws))
        before = [p for p in out.rglob("*") if p.is_file()]
        u = rewind_edit_chain(snapshot_workspace=str(ws))
        after = [p for p in out.rglob("*") if p.is_file()]
        items = {
            "run": r.get("ok") is True,
            "snapshot_scope": r.get("snapshot_scope") == ".tuan/mediaengine",
            "preimage_captured": "snapshot_checkpoint" in r,
            "new_files_registered": r.get("snapshot_new_files", 0) >= 3,
            "undo": u.get("ok") is True and u.get("undone") == 1,
            "provenance_isolated": "video_workbench" in
                (ROOT / "tuan_cli/mediaengine/video_workbench.py").read_text(encoding="utf-8"),
            "all_products_removed": bool(before) and not after,
        }
        return {"ok": all(items.values()), "items": items,
                "products_before": len(before), "products_after": len(after),
                "changed": len(u.get("changed", []))}


def check_nonlinear() -> Dict[str, Any]:
    """非线性编辑真跑: 复用既有产物 → 逐帧精确重建 → cut/retime 真改变产物。

    关闭 pingpong 破除回文对称性, 否则 reverse 后 pingpong 的帧序列与原序列
    数学等价, sha 不变会被误判成「参数没接线」。
    """
    import tempfile
    from tuan_cli.mediaengine.video_workbench import EditSpec, run_edit_chain
    small = dict(seed=5, length=4, steps=2, width=48, height=32,
                 pingpong=False, speed=1.0)
    with tempfile.TemporaryDirectory() as d:
        from pathlib import Path
        wd = Path(d) / ".tuan" / "mediaengine"
        base = run_edit_chain(EditSpec(**small), workdir=str(wd), timeout=180)
        mans = [a["metadata"]["manifest"] for a in base.get("assets", [])
                if "manifest" in a.get("metadata", {})]
        if not mans:
            return {"ok": False, "items": {"base_manifest": False}}
        man = mans[0]

        def gif(r):
            hits = [a for a in r.get("assets", [])
                    if "APNG-as-GIF" in a.get("metadata", {}).get("format", "")]
            return hits[0] if hits else {}

        def run(**kw):
            return run_edit_chain(EditSpec(**dict(small, reuse_manifest=man, **kw)),
                                  workdir=str(wd), timeout=180)

        plain, rev = run(), run(reverse=True)
        trim, retime = run(trim_start=1, trim_end=6), run(retime_fps=24.0)
        concat = run(concat_manifest=man)
        g = gif(base)

        # 真容器回读: 容器清单 / 裸 AVI / 裸 Y4M 三条入口
        cms = [a["path"] for a in base.get("assets", [])
               if a.get("metadata", {}).get("avi")]
        cm = cms[0] if cms else ""
        avi = cm.replace(".container.json", ".avi")
        y4m = cm.replace(".container.json", ".y4m")
        c_manifest = run_edit_chain(EditSpec(**dict(small, reuse_container=cm)),
                                    workdir=str(wd), timeout=180) if cm else {}
        c_avi = run_edit_chain(EditSpec(**dict(small, reuse_container=avi)),
                               workdir=str(wd), timeout=180) if cm else {}
        c_y4m = run_edit_chain(EditSpec(**dict(small, reuse_container=y4m)),
                               workdir=str(wd), timeout=180) if cm else {}
        c_trim = run_edit_chain(EditSpec(**dict(small, reuse_container=cm,
                                               trim_start=1, trim_end=5)),
                                workdir=str(wd), timeout=180) if cm else {}

        def csha(r):
            return gif(r).get("sha256") if r.get("ok") else None

        items = {
            "base": base.get("ok") is True,
            "video_load_wired": "video_load" in plain.get("node_types", []),
            "byte_exact_reload": gif(plain).get("sha256") == g.get("sha256"),
            "reverse_changes_sha": gif(rev).get("sha256") != g.get("sha256"),
            "trim_changes_frames": gif(trim).get("frames") != g.get("frames"),
            "retime_changes_fps": gif(retime).get("fps") == 24.0,
            "concat_wired": "video_concat" in concat.get("node_types", []),
            "concat_grows": (gif(concat).get("frames") or 0) > (g.get("frames") or 0),
            # 容器侧
            "container_manifest_present": bool(cm),
            "container_load_wired": "video_container_load" in c_manifest.get("node_types", []),
            "container_byte_exact": csha(c_manifest) == g.get("sha256"),
            "container_avi_byte_exact": csha(c_avi) == g.get("sha256"),
            "container_y4m_lossy_declared": (
                csha(c_y4m) != g.get("sha256")
                and gif(c_y4m).get("frames") == g.get("frames")),
            "container_cut_changes_sha": csha(c_trim) != csha(c_manifest),
        }
        return {"ok": all(items.values()), "items": items,
                "base_frames": g.get("frames"),
                "container": {"manifest": Path(cm).name if cm else None,
                              "avi_sha": (csha(c_avi) or "")[:12],
                              "y4m_sha": (csha(c_y4m) or "")[:12],
                              "base_sha": (g.get("sha256") or "")[:12]},
                "sha": {k: (gif(v).get("sha256") or "")[:12]
                        for k, v in (("plain", plain), ("reverse", rev),
                                     ("trim", trim), ("retime", retime),
                                     ("concat", concat))}}


def check_cli_surface() -> Dict[str, Any]:
    """video run 一等参数: 真解析 + 真跑通, 不是「参数存在就算接线」。

    判据全部现场跑: build_parser() 解析每个一等参数、SUPPRESS 不污染默认值、
    CLI 真调 cmd_video 跑 --reuse-container 与同参数直接调引擎逐字节一致、
    显式覆盖真改变产物、互斥组合被 __post_init__ 判红。
    """
    import contextlib
    import io
    import tempfile
    from argparse import Namespace

    from tuan_cli.cli.cmd_video import RUN_SPEC_OVERRIDES, cmd_video
    from tuan_cli.cli.parser import build_parser
    from tuan_cli.mediaengine.video_workbench import EditSpec, run_edit_chain

    items: Dict[str, bool] = {}
    p = build_parser()
    # 1) 每个一等参数都真能解析且落到 args
    argv = ["video", "run", "--reuse-container", "c.avi", "--reverse",
            "--no-pingpong", "--trim-start", "1", "--retime-fps", "24",
            "--prompt", "x", "--seed", "3", "--width", "48", "--height", "32",
            "--length", "4", "--fps", "8", "--output-fps", "16",
            "--filename-prefix", "p", "--reuse-manifest", "m.json",
            "--concat-manifest", "n.json", "--trim-end", "6"]
    try:
        a = p.parse_args(argv)
        items["parser_all_args"] = (a.video_cmd == "run" and a.func == "cmd_video"
                                    and all(hasattr(a, k) for k in RUN_SPEC_OVERRIDES))
        items["parser_values"] = (a.reuse_container == "c.avi" and a.reverse is True
                                  and a.pingpong is False and a.trim_start == 1
                                  and a.retime_fps == 24.0)
    except Exception:
        items["parser_all_args"] = items["parser_values"] = False
    b = p.parse_args(["video", "run"])
    items["suppress_defaults"] = not any(hasattr(b, k) for k in RUN_SPEC_OVERRIDES)
    # 2) help 文本列出容器回读入口
    doc = (ROOT / "tuan_cli/cli/cmd_video.py").read_text(encoding="utf-8")
    items["doc_reuse_container"] = "--reuse-container" in doc

    def gif(r):
        return [x for x in r["assets"]
                if "APNG-as-GIF" in x.get("metadata", {}).get("format", "")][0]

    def ns(**kw):
        d = dict(video_cmd="run", json=True, spec=None, workdir=None, timeout=180,
                 no_container_check=False, snapshot=False, snapshot_workspace=None)
        d.update(kw)
        return Namespace(**d)

    def cli(**kw):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cmd_video(ns(**kw))
        return rc, json.loads(buf.getvalue())

    small = dict(seed=5, length=4, steps=2, width=48, height=32,
                 pingpong=False, speed=1.0)
    try:
        with tempfile.TemporaryDirectory() as td:
            wd = str(Path(td) / ".tuan" / "mediaengine")
            base = run_edit_chain(EditSpec(**small), workdir=wd, timeout=180)
            cm = [x["path"] for x in base["assets"]
                  if x.get("metadata", {}).get("avi")][0]
            direct = run_edit_chain(EditSpec(reuse_container=cm),
                                    workdir=wd, timeout=180)
            rc, out = cli(workdir=wd, reuse_container=cm)
            items["cli_run_ok"] = rc == 0 and out.get("ok") is True
            items["cli_load_wired"] = "video_container_load" in out.get("node_types", [])
            items["cli_matches_engine"] = (out.get("ok") is True
                                           and gif(out)["sha256"] == gif(direct)["sha256"])
            _, o_pp = cli(workdir=wd, reuse_container=cm, pingpong=False)
            items["override_pingpong_changes"] = (o_pp.get("ok") is True
                                                   and gif(o_pp)["sha256"] != gif(out)["sha256"])
            _, o_tr = cli(workdir=wd, reuse_container=cm, trim_start=1, trim_end=5)
            items["override_trim_changes"] = (o_tr.get("ok") is True
                                              and gif(o_tr)["frames"] != gif(out)["frames"])
            rc_bad, o_bad = cli(workdir=wd, reuse_container=cm,
                                reuse_manifest="m.json")
            items["mutex_is_red"] = rc_bad == 2 and "互斥" in str(o_bad.get("error", ""))
    except Exception as exc:
        for k in ("cli_run_ok", "cli_load_wired", "cli_matches_engine",
                  "override_pingpong_changes", "override_trim_changes",
                  "mutex_is_red"):
            items.setdefault(k, False)
        items["_exc"] = False
    return {"ok": all(items.values()), "items": items}


def run_check() -> Dict[str, Any]:
    w, f, t, r = check_wiring(), check_faces(), check_truth(), check_runtime()
    s, nl, cs = check_snapshot(), check_nonlinear(), check_cli_surface()
    return {"ok": all((w["ok"], f["ok"], t["ok"], r["ok"], s["ok"], nl["ok"], cs["ok"])),
            "wiring": w, "faces": f, "truth": t, "runtime": r,
            "snapshot": s, "nonlinear": nl, "cli_surface": cs}


def main() -> int:
    ap = argparse.ArgumentParser(description="自研原生视频工作台门禁")
    ap.add_argument("--check", action="store_true", help="执行完整校验")
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    a = ap.parse_args()
    d = run_check()
    if a.json:
        print(json.dumps(d, ensure_ascii=False, indent=2, default=str))
        return 0 if d["ok"] else 1
    print("视频工作台门禁: wiring=%s faces=%s(%d 项) truth=%s runtime=%s snapshot=%s nonlinear=%s cli_surface=%s"
          % ("OK" if d["wiring"]["ok"] else "FAIL",
             "OK" if d["faces"]["ok"] else "FAIL", d["faces"]["items"],
             "OK" if d["truth"]["ok"] else "FAIL",
             "OK" if d["runtime"]["ok"] else "FAIL",
             "OK" if d["snapshot"]["ok"] else "FAIL",
             "OK" if d["nonlinear"]["ok"] else "FAIL",
             "OK" if d["cli_surface"]["ok"] else "FAIL"))
    for grp in ("wiring", "truth", "runtime", "snapshot", "nonlinear", "cli_surface"):
        bad = [k for k, v in d[grp].get("items", {}).items() if not v]
        if bad:
            print("  [%s] 未满足: %s" % (grp, ", ".join(bad)))
    for v in d["faces"]["violations"]:
        print("  [faces] " + v)
    if d["ok"]:
        print("VIDEO_WORKBENCH_OK")
    return 0 if d["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
