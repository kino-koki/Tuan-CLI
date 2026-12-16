"""节点图执行可视化: 真 APNG 动画 + 自绘交互演示页 (纯 stdlib)。

把一次 DAG 执行的真实事件流变成「操作流程丝滑演示、交互逻辑秒级理解」的画面:
  * ``layout()`` 按拓扑层级给节点排布 (与画布坐标无关的确定性布局)
  * ``render_apng()`` 逐事件绘制状态帧 (待执行/执行中/已缓存/已完成/失败),
    节点框、连线、进度条、ASCII 字模标签全部由本模块真画像素
  * ``render_html()`` 输出 self-contained 演示页 (CSS 时间轴动画 + 事件流),
    不引用任何外部 JS/CSS/字体资源

设计语言沿用项目自己的暖纸底 / 橄榄墨 / lime 强调; 不复用任何前端框架代码。
"""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import pixels
from .graph import topological_order
from .nodes import NodeRegistry
from .web_tokens import full_css
from .types import Workflow

# 5x7 ASCII 字模 (仅本演示所需字符)
_FONT: Dict[str, Tuple[str, ...]] = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01111", "10000", "10000", "10000", "10000", "10000", "01111"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01111", "10000", "10000", "10111", "10001", "10001", "01111"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("11111", "00100", "00100", "00100", "00100", "00100", "11111"),
    "J": ("00111", "00010", "00010", "00010", "10010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "11011", "10001"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    "0": ("01110", "10011", "10101", "10101", "10101", "11001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00110", "01000", "10000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("01110", "10000", "11110", "10001", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00001", "01110"),
    "_": ("00000", "00000", "00000", "00000", "00000", "00000", "11111"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    ".": ("00000", "00000", "00000", "00000", "00000", "00110", "00110"),
    ":": ("00000", "00110", "00110", "00000", "00110", "00110", "00000"),
    "|": ("00100", "00100", "00100", "00100", "00100", "00100", "00100"),
    ">": ("01000", "00100", "00010", "00001", "00010", "00100", "01000"),
    "+": ("00000", "00100", "00100", "11111", "00100", "00100", "00000"),
    "#": ("01010", "01010", "11111", "01010", "11111", "01010", "01010"),
    "/": ("00001", "00010", "00010", "00100", "01000", "01000", "10000"),
    " ": ("00000",) * 7,
}

PAPER = (242, 239, 230)
INK = (95, 107, 67)
LIME = (167, 201, 87)
AMBER = (214, 139, 63)
BLUE = (98, 142, 181)
GREY = (206, 204, 194)
RED = (190, 80, 70)


def layout(wf: Workflow, registry: Optional[NodeRegistry] = None) -> Dict[str, Any]:
    """按拓扑层级分列的确定性布局, 返回节点框与连线。"""
    order = topological_order(wf) or []
    depth: Dict[str, int] = {}
    for nid in order:
        d = 0
        for v in wf.nodes[nid].inputs.values():
            if isinstance(v, (list, tuple)) and len(v) == 2 and v[0] in depth:
                d = max(d, depth[v[0]] + 1)
        depth[nid] = d
    cols: Dict[int, List[str]] = {}
    for nid in sorted(wf.nodes, key=lambda x: (depth.get(x, 0), str(x))):
        cols.setdefault(depth.get(nid, 0), []).append(nid)
    bw, bh, gx, gy, margin = 132, 54, 56, 22, 26
    boxes: Dict[str, Dict[str, Any]] = {}
    for c, ids in sorted(cols.items()):
        for r, nid in enumerate(ids):
            boxes[nid] = {"x": margin + c * (bw + gx), "y": margin + 46 + r * (bh + gy),
                          "w": bw, "h": bh, "col": c, "row": r,
                          "type": wf.nodes[nid].ntype.upper()[:14]}
    links: List[Dict[str, Any]] = []
    for nid, node in wf.nodes.items():
        for v in node.inputs.values():
            if isinstance(v, (list, tuple)) and len(v) == 2 and v[0] in boxes:
                links.append({"src": v[0], "dst": nid, "slot": v[1]})
    width = margin * 2 + (max(cols) + 1) * (bw + gx) - gx if cols else 320
    height = margin + 46 + max((len(v) for v in cols.values()), default=1) * (bh + gy) + 30
    return {"boxes": boxes, "links": links, "width": max(320, width),
            "height": max(180, height), "cols": len(cols), "order": order}


def _fill(buf: bytearray, w: int, x: int, y: int, rw: int, rh: int,
          color: Tuple[int, int, int]) -> None:
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(w, x + rw), min(_height_of(buf, w), y + rh)
    row = bytes(color) * max(0, x1 - x0)
    for yy in range(y0, y1):
        buf[yy * w * 3 + x0 * 3:yy * w * 3 + x1 * 3] = row


def _height_of(buf: bytearray, w: int) -> int:
    return len(buf) // (w * 3)


def _text(buf: bytearray, w: int, s: str, x: int, y: int, scale: int,
          color: Tuple[int, int, int]) -> None:
    for ch in s.upper():
        glyph = _FONT.get(ch, _FONT[" "])
        for ry, row in enumerate(glyph):
            for rx, bit in enumerate(row):
                if bit == "1":
                    _fill(buf, w, x + rx * scale, y + ry * scale, scale, scale, color)
        x += 6 * scale


def _timeline(events: Sequence[Dict[str, Any]],
              order: Sequence[str]) -> List[Dict[str, Any]]:
    """把事件流折叠成逐帧状态快照。"""
    states: Dict[str, str] = {n: "idle" for n in order}
    frames: List[Dict[str, Any]] = [
        {"status": dict(states), "active": None, "progress": 0.0, "label": "READY"}]
    total = max(1, len(order))
    done = 0
    for e in events:
        ev = e.get("event", "")
        nid = e.get("node") or e.get("node_id")
        if ev == "executing" and nid in states:
            states[nid] = "running"
            frames.append({"status": dict(states), "active": nid,
                           "progress": done / total, "label": "RUN " + str(nid)[:6]})
        elif ev == "progress":
            v, m = e.get("data", {}).get("value", 0), e.get("data", {}).get("max", 1)
            p = (done + min(1.0, v / max(1, m))) / total
            frames.append({"status": dict(states), "active": nid,
                           "progress": min(1.0, p), "label": "PROGRESS"})
        elif ev in ("executed", "execution_cached") and nid in states:
            states[nid] = "cached" if ev == "execution_cached" else "done"
            done += 1
            frames.append({"status": dict(states), "active": nid,
                           "progress": done / total, "label": ev.upper()[:12]})
        elif ev in ("execution_success", "execution_error", "execution_interrupted"):
            for k in states:
                if states[k] in ("running",): states[k] = "done"
            frames.append({"status": dict(states), "active": nid,
                           "progress": 1.0 if ev == "execution_success" else done / total,
                           "label": ev.upper().replace("EXECUTION_", "")[:12]})
    return frames


def render_apng(wf: Workflow, events: Sequence[Dict[str, Any]],
                *, fps: float = 6.0, max_frames: int = 90) -> bytes:
    """真画像素的执行动画 (APNG); 返回 PNG 字节。"""
    lay = layout(wf)
    w, h = lay["width"], lay["height"]
    tl = _timeline(events, lay["order"])
    if len(tl) > max_frames:
        step = (len(tl) - 1) / (max_frames - 1)
        tl = [tl[int(i * step)] for i in range(max_frames)]
    out: List[pixels.Frame] = []
    for f in tl:
        buf = bytearray(bytes(PAPER) * (w * h))
        _fill(buf, w, 0, 0, w, 34, INK)
        _text(buf, w, "TUAN MEDIAENGINE / EXECUTION", 12, 11, 2, PAPER)
        # 连线
        for l in lay["links"]:
            a, b = lay["boxes"][l["src"]], lay["boxes"][l["dst"]]
            x1, y1 = a["x"] + a["w"], a["y"] + a["h"] // 2
            x2, y2 = b["x"], b["y"] + b["h"] // 2
            steps = max(2, abs(x2 - x1) + abs(y2 - y1) // 2)
            for i in range(steps + 1):
                t = i / steps
                _fill(buf, w, int(x1 + (x2 - x1) * t), int(y1 + (y2 - y1) * t),
                      2, 2, GREY)
        for nid, box in lay["boxes"].items():
            st = f["status"].get(nid, "idle")
            col = {"idle": GREY, "running": AMBER, "done": LIME,
                   "cached": BLUE, "error": RED}.get(st, GREY)
            x, y, bw, bh = box["x"], box["y"], box["w"], box["h"]
            _fill(buf, w, x - 2, y - 2, bw + 4, bh + 4, INK)
            _fill(buf, w, x, y, bw, bh, PAPER)
            _fill(buf, w, x, y, bw, 5, col)
            _text(buf, w, str(nid)[:8], x + 6, y + 10, 1, INK)
            _text(buf, w, box["type"][:12], x + 6, y + 24, 1, INK)
            _text(buf, w, st.upper()[:8], x + 6, y + 38, 1, col)
        # 进度条
        _fill(buf, w, 0, h - 12, w, 12, INK)
        _fill(buf, w, 0, h - 10, int(w * min(1.0, f["progress"])), 8, LIME)
        out.append(pixels.Frame(w, h, bytes(buf)))
    return pixels.encode_apng(out, fps=fps)


def render_html(wf: Workflow, events: Sequence[Dict[str, Any]]) -> str:
    """self-contained 演示页: CSS 时间轴点亮节点 + 进度条 + 事件流。"""
    lay = layout(wf)
    tl = _timeline(events, lay["order"])
    span = 8.0
    kf = []
    for i, f in enumerate(tl):
        t = round(span * i / max(1, len(tl) - 1), 3)
        kf.append({"t": t, **f})
    nodes = [{"id": n, **b, "depth": b["col"]} for n, b in lay["boxes"].items()]
    data = {"nodes": nodes, "links": lay["links"], "frames": kf,
            "events": [{"event": e.get("event", ""), "node": e.get("node") or e.get("node_id")}
                       for e in events][:120], "span": span}
    payload = json.dumps(data, ensure_ascii=False)
    tokens = full_css()
    boxes_html = []
    for n in nodes:
        boxes_html.append(
            '<div class="node" id="n_%s" style="grid-column:%d;grid-row:%d">'
            '<b>%s</b><span>%s</span><i class="dot"></i></div>'
            % (html.escape(n["id"]), n["col"] + 1, n["row"] + 1,
               html.escape(n["id"]), html.escape(n["type"])))
    return """<!doctype html><html lang="zh"><head><meta charset="utf-8">
<title>自研媒体引擎 · 执行演示</title><style>

*{box-sizing:border-box}body{margin:0;background:var(--canvas);color:var(--ink);
font:14px/1.5 var(--font-ui)}
%s
body.lang-3px{--paper:var(--canvas);--panel:var(--surface);--line:var(--line-2);
--r:var(--r-sm);--amber:var(--warn);--blue:var(--info);--red:var(--danger)}
header{background:var(--olive);color:var(--canvas);padding:18px 26px;display:flex;
justify-content:space-between;align-items:center;gap:12px}
header h1{margin:0;font-size:19px;letter-spacing:.5px}
header small{opacity:.8}main{padding:26px}
.bar{height:10px;background:var(--line-2);border-radius:var(--r-sm);overflow:hidden;
margin:14px 0 26px}
.bar>i{display:block;height:100%%;width:0;background:var(--lime);
animation:fill %fs linear forwards}
@keyframes fill{to{width:100%%}}
.grid{display:grid;gap:22px 56px;align-items:start}
.node{background:var(--surface);border:2px solid var(--olive);border-radius:var(--r-sm);
padding:10px 12px;min-width:140px;position:relative;box-shadow:var(--shadow-1);transition:.35s}
.node b{display:block;font-size:11px;opacity:.65}.node span{font-size:12px}
.dot{position:absolute;right:9px;top:9px;width:10px;height:10px;border-radius:50%%;
background:var(--line-2)}
.node.run{border-color:var(--warn);transform:translateY(-3px);box-shadow:var(--shadow-2)}
.node.run .dot{background:var(--warn);animation:pulse .6s infinite alternate}
.node.done{border-color:var(--lime)}.node.done .dot{background:var(--lime)}
.node.cached{border-color:var(--info)}.node.cached .dot{background:var(--info)}
@keyframes pulse{to{transform:scale(1.7);opacity:.5}}
h2{font-size:14px;margin:26px 0 10px;letter-spacing:.4px}
#ev{font:12px/1.7 var(--font-mono);background:var(--surface);
border:1px solid var(--line-2);border-radius:var(--r-sm);padding:12px 16px;
max-height:210px;overflow:auto}
#ev div{border-bottom:1px dashed var(--line);padding:2px 0}
footer{padding:18px 26px;font-size:12px;opacity:.7}
</style></head><body class="lang-3px">
<header><i class="brand-mark" title="团字 Logo · 与 Web 工作台同源"></i>
<h1>自研媒体引擎 · 节点图执行演示</h1>
<small>DAG / 缓存命中 / 进度事件 · 纯自研 · Web 同源令牌</small></header>
<main><div class="bar"><i></i></div>
<div class="grid" style="grid-template-columns:repeat(%d,minmax(140px,1fr))">%s</div>
<h2>事件流</h2><div id="ev"></div></main>
<footer>事件帧由引擎真实执行事件生成 · 无外部 JS / CSS / 字体依赖</footer>
<script>
const D=%s;
const st={};D.nodes.forEach(n=>st[n.id]='');
function paint(f){for(const id in st){const el=document.getElementById('n_'+id);
if(!el)continue;el.className='node'+(f.status[id]&&f.status[id]!=='idle'?' '+f.status[id]:'');}
}
let i=0;const t0=performance.now();
function tick(){const now=(performance.now()-t0)/1000;
while(i<D.frames.length&&D.frames[i].t<=now){paint(D.frames[i]);i++;}
if(i<D.frames.length)requestAnimationFrame(tick);}
requestAnimationFrame(tick);
D.events.forEach((e,k)=>{const d=document.createElement('div');
d.textContent=String(k+1).padStart(3,'0')+'  '+(e.event||'')+'  '+(e.node||'');
document.getElementById('ev').appendChild(d);});
</script></body></html>""" % (tokens, span, lay["cols"], "".join(boxes_html), payload)


def write_showreel(out_dir: str | Path, wf: Workflow,
                   events: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """输出演示动画与页面, 返回真实文件摘要。"""
    d = Path(out_dir); d.mkdir(parents=True, exist_ok=True)
    ap = d / "showreel.png"; ap.write_bytes(render_apng(wf, events))
    hp = d / "showreel.html"; hp.write_text(render_html(wf, events), encoding="utf-8")
    lay = layout(wf)
    return {"apng": str(ap), "html": str(hp),
            "frames": len(_timeline(events, lay["order"])),
            "nodes": len(lay["boxes"]), "links": len(lay["links"]),
            "apng_bytes": ap.stat().st_size, "html_bytes": hp.stat().st_size,
            "apng_sha256": pixels.file_sha256(ap)}
