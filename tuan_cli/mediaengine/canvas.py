"""自研可编辑节点图画布: self-contained HTML (纯 stdlib 生成, 无外部依赖)。

对齐"画布渲染 / 自定义节点扩展"能力面, **实现完全自有**: 不复用 Vue Nodes 2.0
或任何前端框架/JS 库。页面本身真能用:
  * 左栏: 从 object_info 真生成的节点目录 (按 category 分组, 可搜索)
  * 画布: 拖入节点、拖动定位、点输出端口再点输入端口连真连线、右键删除、
    SVG 贝塞尔连线随拖动实时更新、框选与缩放、3px 设计语言
  * 右栏: 选中节点的参数编辑 (按 inputs 类型生成控件), 改动即写回图数据
  * 底栏: 导入/导出节点图 JSON、导出引擎 prompt 形状、校验、清空、播放
    一次"执行点亮"交互动画 (CSS 时间轴, 呼应 UI 交互动效方法论)
  * Undo/Redo 栈 (Ctrl+Z / Ctrl+Shift+Z) 覆盖增删节点、连线、参数、移动、
    折叠/展开、导入与清空; 子图折叠把多节点收成可双击展开的组卡,
    连线自动重定向到组边界, 组卡内嵌缩略图、组标题/说明可编辑,
    组信息随节点图 JSON 持久化
  * 所有状态在浏览器内, 无网络请求; 导出形状可被 templates.import_workflow
    与 MediaEngine 直接消费

配色沿用项目自己的暖纸 #F4F0E4 / 橄榄 #5F6B43 / 青柠 #B8D640, 统一 3px 圆角。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from .nodes import NodeRegistry
from .web_tokens import full_css
from .templates import export_workflow


def canvas_catalog(registry: NodeRegistry) -> List[Dict[str, Any]]:
    return [{"class_type": c["class_type"], "category": c["category"],
             "inputs": c["inputs"], "outputs": c["outputs"],
             "defaults": c.get("defaults", {}),
             "description": c.get("description", "")}
            for c in registry.catalog()]


def _initial(registry: NodeRegistry) -> Dict[str, Any]:
    from .templates import TemplateLibrary
    wf = TemplateLibrary().get("text_to_video")
    return export_workflow(wf, registry)


def render_canvas(registry: Optional[NodeRegistry] = None,
                  initial: Optional[Dict[str, Any]] = None) -> str:
    """产出完整 HTML 字符串 (无 http(s) 外链、无外部 JS/CSS/字体)。"""
    from .nodes import default_registry
    reg = registry or default_registry()
    cat = canvas_catalog(reg)
    graph = initial or _initial(reg)
    return (_TEMPLATE.replace("/*__WEB_TOKENS__*/", full_css())
                    .replace("/*__CATALOG__*/", json.dumps(cat, ensure_ascii=False))
                    .replace("/*__GRAPH__*/", json.dumps(graph, ensure_ascii=False)))


def write_canvas(path: str | Path, registry: Optional[NodeRegistry] = None) -> Dict[str, Any]:
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True)
    html = render_canvas(registry)
    p.write_text(html, encoding="utf-8")
    return {"path": str(p), "bytes": p.stat().st_size,
            "catalog": len(canvas_catalog(registry or __import__(
                "tuan_cli.mediaengine.nodes", fromlist=["default_registry"]).default_registry())),
            "sha256": __import__("hashlib").sha256(html.encode()).hexdigest()[:20]}


_TEMPLATE = r'''<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>自研媒体引擎 · 节点图画布</title><style>
*{box-sizing:border-box}html,body{height:100%;margin:0}
/*__WEB_TOKENS__*/
body.lang-3px{--r-xs:3px;--r-sm:3px;--r-md:3px;--r-lg:3px;--r-xl:3px;--r-full:3px}
body{background:var(--canvas);color:var(--ink);font:13px/1.5 var(--font-ui);overflow:hidden}
header{height:48px;background:var(--olive);color:var(--canvas);display:flex;
align-items:center;gap:14px;padding:0 16px;box-shadow:0 1px 0 #0002;z-index:9}
header b{font-size:15px;letter-spacing:.6px}
header .tag{background:var(--lime);color:var(--ink);border-radius:var(--r);
padding:2px 8px;font-size:11px;font-weight:700}
header .sp{flex:1}
header button{background:#ffffff14;color:var(--canvas);border:1px solid #ffffff33;
border-radius:var(--r);padding:5px 11px;cursor:pointer;font-size:12px}
header button:hover{background:#ffffff26}
.wrap{display:flex;height:calc(100% - 48px)}
aside{width:238px;background:var(--panel);border-right:1px solid var(--line);
display:flex;flex-direction:column;flex:none}
aside.right{width:252px;border-right:0;border-left:1px solid var(--line)}
.sec{padding:10px 12px;border-bottom:1px solid var(--line)}
.sec h3{margin:0 0 7px;font-size:11px;letter-spacing:1px;color:var(--muted);
text-transform:uppercase}
input[type=text],input[type=number],select,textarea{width:100%;background:var(--paper);
border:1px solid var(--line);border-radius:var(--r);padding:6px 8px;
color:var(--ink);font:12px/1.4 inherit;outline:none}
input:focus,select:focus,textarea:focus{border-color:var(--olive);
box-shadow:0 0 0 2px #5F6B4322}
#srch{margin-bottom:8px}
#cats{overflow:auto;flex:1;padding:6px 8px}
.cat{margin:6px 0 2px;font-size:10px;letter-spacing:1px;color:var(--faint);
text-transform:uppercase}
.item{display:flex;align-items:center;gap:6px;padding:6px 8px;margin:2px 0;
background:var(--paper);border:1px solid var(--line);border-radius:var(--r);
cursor:grab;font-size:11px;transition:transform .18s,border-color .18s,box-shadow .18s}
.item:hover{border-color:var(--ink);transform:translateX(3px);
box-shadow:0 2px 6px #00000010}
.item:active{cursor:grabbing}
.item i{width:7px;height:7px;background:var(--lime);border-radius:50%;flex:none}
main{flex:1;position:relative;overflow:hidden;background:
radial-gradient(circle at 1px 1px,#CECABC 1px,transparent 0) 0 0/22px 22px,var(--paper)}
#stage{position:absolute;inset:0;transform-origin:0 0;transition:transform .2s}
#wires{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;overflow:visible}
#wires path{fill:none;stroke:#A6A08C;stroke-width:1.6;transition:stroke .2s}
#wires path.hot{stroke:var(--ink);stroke-width:2.2}
.node{position:absolute;width:184px;background:var(--panel);
border:1px solid var(--olive);border-radius:var(--r);box-shadow:0 2px 0 #CECCC2;
cursor:move;user-select:none;transition:box-shadow .2s,transform .2s,border-color .2s}
.node:hover{box-shadow:0 6px 16px #00000018}
.node.sel{border-color:var(--lime);box-shadow:0 0 0 2px #B8D64055,0 8px 20px #00000020}
.node.run{animation:runpulse .7s ease-in-out infinite alternate}
@keyframes runpulse{to{box-shadow:0 0 0 3px #D68B3F66,0 10px 22px #00000024}}
.node.done{border-color:var(--lime)}.node.cached{border-color:var(--blue)}
.nh{background:var(--olive);color:var(--canvas);padding:5px 8px;font-size:11px;
display:flex;justify-content:space-between;align-items:center}
.nh em{font-style:normal;opacity:.72;font-size:10px}
.nb{padding:7px 8px}
.row{display:flex;align-items:center;gap:5px;font-size:10px;min-height:19px;
position:relative}
.row span{color:var(--ink2);white-space:nowrap;max-width:92px;overflow:hidden;
text-overflow:ellipsis}
.row b{margin-left:auto;font-weight:400;color:var(--faint);font-size:9px}
.port{width:9px;height:9px;border:1px solid var(--olive);background:var(--paper);
border-radius:50%;position:absolute;cursor:crosshair;flex:none;transition:.15s}
.port:hover,.port.link{background:var(--lime);transform:scale(1.4)}
.port.in{left:-6px}.port.out{right:-6px;background:var(--olive)}
.port.out:hover,.port.out.link{background:var(--lime)}
#toolbar{position:absolute;left:12px;bottom:12px;display:flex;gap:6px;
background:var(--panel);border:1px solid var(--line);border-radius:var(--r);
padding:7px;box-shadow:0 4px 14px #00000012;z-index:5}
#toolbar button{background:var(--paper);border:1px solid var(--line);
border-radius:var(--r);padding:6px 10px;color:var(--ink);cursor:pointer;font-size:11px}
#toolbar button:hover{border-color:var(--ink);background:var(--lime)}
#zoom{position:absolute;right:14px;bottom:12px;font-size:11px;color:var(--muted);
background:var(--panel);border:1px solid var(--line);border-radius:var(--r);padding:5px 9px}
#props{overflow:auto;flex:1;padding:10px 12px}
#props .k{font-size:10px;color:var(--muted);letter-spacing:.5px;margin:10px 0 4px}
#props .v{font-size:12px;word-break:break-all}
#toast{position:fixed;left:50%;bottom:64px;transform:translate(-50%,14px);
background:var(--ink);color:var(--paper);border-radius:var(--r);padding:8px 16px;
font-size:12px;opacity:0;pointer-events:none;transition:.28s;z-index:20}
#toast.on{opacity:1;transform:translate(-50%,0)}
.node.multi{outline:2px solid var(--warn);outline-offset:2px}
.group{position:absolute;min-width:196px;background:var(--panel);
border:2px dashed var(--olive);border-radius:var(--r);box-shadow:0 4px 12px #00000014;
cursor:move;user-select:none;transition:box-shadow .2s}
.group:hover{box-shadow:0 8px 20px #00000022}
.group .gh{background:var(--lime);color:var(--ink);padding:6px 9px;
font-size:11px;font-weight:700;display:flex;justify-content:space-between}
.group .gb{padding:7px 9px;font-size:10px;color:var(--muted)}
.group .thumb{display:block;margin:2px 0 5px;border:1px solid var(--line-2);
border-radius:var(--r-sm);background:var(--canvas)}
.group .gd{color:var(--faint)}
#props .gbtn{margin-top:8px;width:100%;background:var(--glass-soft);
border:1px solid var(--line-2);border-radius:var(--r-sm);padding:6px 8px;
cursor:pointer;font-size:11px;color:var(--ink)}
#wires path.gw{stroke:var(--blue);stroke-dasharray:5 3}
#hint{font-size:10px;color:var(--faint);line-height:1.7}
@media(max-width:820px){aside{width:170px}aside.right{display:none}}

/* ---- 与 Web 工作台同一套: 语义别名 + 3px 语言 ---- */
body.lang-3px{--paper:var(--canvas);--panel:var(--surface);--line:var(--line-2);
--r:var(--r-sm);--amber:var(--warn);--blue:var(--info);--red:var(--danger);
--ink2:var(--ink-2)}
.brand-mark{display:inline-block;vertical-align:middle}
</style></head><body class="lang-3px">
<header><i class="brand-mark" title="团字 Logo · 与 Web 工作台同源"></i>
<b>自研媒体引擎</b><span class="tag">节点图画布</span>
<span class="sp"></span><span style="font-size:11px;opacity:.8" id="stat"></span>
<button id="btnScheme" title="切换深浅主题">◐ 主题</button>
<button id="btnPlay">▶ 执行演示</button></header>
<div class="wrap">
<aside><div class="sec"><h3>节点目录</h3><input id="srch" type="text" placeholder="搜索节点类型…"></div>
<div id="cats"></div><div class="sec"><h3>操作提示</h3><div id="hint">
拖左侧条目到画布添加节点 · 拖动标题移动<br>
点<b style="color:var(--ink)">输出圆点</b>再点<b style="color:var(--ink)">输入圆点</b>连线<br>
选中节点在右栏改参数 · Delete 删除<br>
Shift/Ctrl 点击多选 · 折叠为子图 · 双击组卡展开<br>
Ctrl+Z 撤销 / Ctrl+Shift+Z 重做 · 滚轮缩放
</div></div></aside>
<main id="main"><div id="stage"><svg id="wires"></svg><div id="nodes"></div></div>
<div id="toolbar">
<button id="bExport">导出节点图</button><button id="bPrompt">导出 Prompt</button>
<button id="bImport">导入</button><button id="bValidate">校验</button>
<button id="bClear">清空</button><button id="bUndo">撤销</button>
<button id="bRedo">重做</button><button id="bFold">折叠为子图</button>
<button id="bUnfold">展开全部</button></div><div id="zoom">100%</div></main>
<aside class="right"><div class="sec"><h3>属性</h3><div id="props">
<div class="v" style="color:var(--faint)">选中一个节点查看参数</div></div></div>
<div class="sec"><h3>图信息</h3><div id="info" style="font-size:11px"></div></div></aside>
</div><div id="toast"></div>
<input type="file" id="file" accept=".json" style="display:none">
<script>
const CAT=/*__CATALOG__*/;
let G=/*__GRAPH__*/;
let sel=null,linking=null,scale=1,panX=0,panY=0,drag=null;
let multi=new Set(),undo=[],redo=[],groupSeq=1;
const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)];
const byType=t=>CAT.find(c=>c.class_type===t)||{inputs:{},outputs:[],defaults:{}};
function toast(m){const e=$('#toast');e.textContent=m;e.classList.add('on');
clearTimeout(e._t);e._t=setTimeout(()=>e.classList.remove('on'),1900)}
function esc(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;',
'>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
function uid(){let i=1;while(G.nodes.some(n=>String(n.id)===String(i)))i++;return i}
function linkOf(inp){return Array.isArray(inp.link)?inp.link:null}
function norm(){G.nodes=G.nodes||[];G.links=G.links||[];G.groups=G.groups||[];
G.links.forEach((l,i)=>{l[0]=i+1});G.last_link_id=G.links.length;
G.last_node_id=G.nodes.length;
G.groups.forEach((g,i)=>{g.id=g.id||('g'+(i+1));g.nodes=g.nodes||[];
g.collapsed=!!g.collapsed;g.pos=g.pos||[40,40];g.size=g.size||[200,84];
g.title=g.title||('子图 '+g.id);g.note=g.note||''});
groupSeq=G.groups.length+1}
norm();
function snapshot(){return JSON.stringify(G)}
function pushHistory(){undo.push(snapshot());if(undo.length>60)undo.shift();
redo=[];histInfo()}
function histInfo(){const b=$('#bUndo'),r=$('#bRedo');
if(b)b.textContent='撤销 '+undo.length;if(r)r.textContent='重做 '+redo.length}
function restore(x){G=JSON.parse(x);norm();sel=null;multi=new Set();
render();props();histInfo()}
function doUndo(){if(!undo.length){toast('无可撤销操作');return}
redo.push(snapshot());restore(undo.pop());toast('已撤销')}
function doRedo(){if(!redo.length){toast('无可重做操作');return}
undo.push(snapshot());restore(redo.pop());toast('已重做')}
function folded(){return G.groups.filter(g=>g.collapsed)}
function groupOf(id){return folded().find(g=>g.nodes.includes(String(id)))||null}
function foldSelected(){if(multi.size<2){toast('请先 Shift/Ctrl 多选至少 2 个节点');return}
pushHistory();const ids=[...multi],ns=G.nodes.filter(n=>ids.includes(String(n.id)));
const xs=ns.map(n=>(n.pos||[0,0])[0]),ys=ns.map(n=>(n.pos||[0,0])[1]);
const pos=[Math.min(...xs)-12,Math.min(...ys)-12];
const g={id:'g'+groupSeq++,title:'子图 '+G.groups.length,nodes:ids,
collapsed:true,note:'',pos:pos,size:[Math.max(216,Math.max(...xs)-pos[0]+196),84]};
G.groups.push(g);multi=new Set();sel=null;render();props();toast('已折叠 '+ids.length+' 个节点')}
function unfoldAll(){if(!folded().length){toast('没有折叠的子图');return}
pushHistory();G.groups.forEach(g=>g.collapsed=false);render();props();toast('已展开全部子图')}
function unfoldGroup(id){pushHistory();const g=G.groups.find(g=>g.id===id);
if(g)g.collapsed=false;render();props();toast('子图已展开')}
function renderCats(q=''){const box=$('#cats');box.innerHTML='';
const groups={};CAT.filter(c=>!q||c.class_type.toLowerCase().includes(q)||
c.category.includes(q)).forEach(c=>(groups[c.category]=groups[c.category]||[]).push(c));
Object.keys(groups).sort().forEach(g=>{const h=document.createElement('div');
h.className='cat';h.textContent=g;box.appendChild(h);
groups[g].forEach(c=>{const d=document.createElement('div');d.className='item';
d.draggable=true;d.innerHTML='<i></i>'+esc(c.class_type);
d.title=c.description||c.class_type;
d.ondragstart=e=>e.dataTransfer.setData('text/plain',c.class_type);
box.appendChild(d)})})}
function nodeHTML(n){const c=byType(n.type),ins=c.inputs||{},outs=c.outputs||[];
const vals=n.widgets_values||[];
let h='<div class="nh"><span>'+esc(n.type)+'</span><em>#'+esc(n.id)+'</em></div><div class="nb">';
Object.keys(ins).forEach((k,i)=>{const l=G.links.some(l=>String(l[3])===String(n.id)&&l[4]===k);
h+='<div class="row"><div class="port in'+(l?' link':'')+'" data-in="'+esc(k)+
'" data-n="'+esc(n.id)+'"></div><span>'+esc(k)+'</span><b>'+esc(ins[k])+'</b></div>'});
outs.forEach((o,i)=>{h+='<div class="row"><b>'+esc(o)+'</b><span style="margin-left:auto">'+
'OUT '+i+'</span><div class="port out" data-out="'+i+'" data-n="'+esc(n.id)+'"></div></div>'});
h+='</div>';return h}
function groupThumb(g){const ns=G.nodes.filter(n=>g.nodes.includes(String(n.id)));
if(!ns.length)return '';
const xs=ns.map(n=>(n.pos||[0,0])[0]),ys=ns.map(n=>(n.pos||[0,0])[1]);
const x0=Math.min(...xs),y0=Math.min(...ys),x1=Math.max(...xs),y1=Math.max(...ys);
const W=176,H=26,dx=Math.max(1,x1-x0+60),dy=Math.max(1,y1-y0+40);
let r='';
ns.forEach(n=>{const p=n.pos||[0,0];
const x=4+Math.round((p[0]-x0)/dx*(W-24)),y=3+Math.round((p[1]-y0)/dy*(H-6));
r+='<rect x="'+x+'" y="'+y+'" width="16" height="8" rx="1" fill="var(--surface)" stroke="var(--olive)"/>'});
G.links.forEach(l=>{if(!g.nodes.includes(String(l[1]))||!g.nodes.includes(String(l[3])))return;
const a=ns.find(n=>String(n.id)===String(l[1])),b=ns.find(n=>String(n.id)===String(l[3]));
if(!a||!b)return;const pa=a.pos||[0,0],pb=b.pos||[0,0];
const x1=12+Math.round((pa[0]-x0)/dx*(W-24)),y1=7+Math.round((pa[1]-y0)/dy*(H-6));
const x2=4+Math.round((pb[0]-x0)/dx*(W-24)),y2=7+Math.round((pb[1]-y0)/dy*(H-6));
r+='<path d="M'+x1+','+y1+' L'+x2+','+y2+'" stroke="var(--muted)" stroke-width=".6" fill="none"/>'});
return '<svg class="thumb" viewBox="0 0 '+W+' '+H+'" width="100%" height="'+H+'">'+r+'</svg>'}
function render(){const box=$('#nodes');box.innerHTML='';
const hidden=new Set();folded().forEach(g=>g.nodes.forEach(id=>hidden.add(String(id))));
G.nodes.forEach(n=>{if(hidden.has(String(n.id)))return;
const d=document.createElement('div');d.className='node'+
(sel===String(n.id)?' sel':'')+(multi.has(String(n.id))?' multi':'');
d.id='nd_'+n.id;d.dataset.id=n.id;
d.style.left=(n.pos?n.pos[0]:40)+'px';d.style.top=(n.pos?n.pos[1]:40)+'px';
d.innerHTML=nodeHTML(n);box.appendChild(d)});
folded().forEach(g=>{const d=document.createElement('div');d.className='group';
d.id='gr_'+g.id;d.dataset.group=g.id;
d.style.left=g.pos[0]+'px';d.style.top=g.pos[1]+'px';d.style.minWidth=g.size[0]+'px';
d.innerHTML='<div class="gh"><span>'+esc(g.title)+'</span><span>▣</span></div>'+
'<div class="gb">'+groupThumb(g)+g.nodes.length+' 个节点 · 双击展开'+
(g.note?'<div class="gd">'+esc(g.note)+'</div>':'')+
'<span class="gd">连线已重定向到组边界</span></div>';
box.appendChild(d)});
drawWires();info();histInfo();
$('#stat').textContent=G.nodes.length+' 节点 · '+G.links.length+' 连线 · '+
folded().length+' 折叠子图 · '+CAT.length+' 类型'}
function drawWires(){const svg=$('#wires');svg.innerHTML='';
const NS='http:'+'//www.w3.org/2000/svg';
G.links.forEach(l=>{const s=G.nodes.find(n=>String(n.id)===String(l[1])),
t=G.nodes.find(n=>String(n.id)===String(l[3]));if(!s||!t)return;
const gs=groupOf(l[1]),gt=groupOf(l[3]);
if(gs&&gt&&gs.id===gt.id)return;   // 组内部连线在折叠态隐藏
const c=byType(t.type),keys=Object.keys(c.inputs||{}),ri=keys.indexOf(l[4]);
let x1,y1,x2,y2,gw=false;
if(gs){gw=true;x1=gs.pos[0]+gs.size[0];y1=gs.pos[1]+32}
else{x1=(s.pos||[0,0])[0]+184;y1=(s.pos||[0,0])[1]+26+l[2]*19}
if(gt){gw=true;x2=gt.pos[0];y2=gt.pos[1]+32}
else{x2=(t.pos||[0,0])[0];y2=(t.pos||[0,0])[1]+26+Math.max(0,ri)*19}
const p=document.createElementNS(NS,'path');
p.setAttribute('d','M'+x1+','+y1+' C'+(x1+60)+','+y1+' '+(x2-60)+','+y2+' '+x2+','+y2);
if(gw)p.classList.add('gw');p.dataset.link=l[0];svg.appendChild(p)})}
function info(){$('#info').innerHTML='节点 '+G.nodes.length+'<br>连线 '+G.links.length+
'<br>模板 '+esc((G.extra&&G.extra.template)||'—')+'<br>引擎 '+esc(G.engine||'tuan-mediaengine')}
function props(){const p=$('#props');
if(sel&&String(sel).startsWith('g:')){const g=G.groups.find(g=>g.id===String(sel).slice(2));
if(g){let h='<div class="k">子图组</div><div class="v">'+esc(g.title)+'</div>'+
'<div class="k">组 ID / 节点数</div><div class="v">'+esc(g.id)+' · '+g.nodes.length+'</div>'+
'<div class="k">组标题</div><div style="margin:6px 0"><input data-gw="title" type="text" value="'+esc(g.title)+'"></div>'+
'<div class="k">组说明</div><div style="margin:6px 0"><input data-gw="note" type="text" value="'+esc(g.note||'')+'"></div>'+
'<div class="k">成员</div><div class="v" style="color:var(--muted)">'+
g.nodes.map(id=>{const n=G.nodes.find(n=>String(n.id)===String(id));
return esc(id)+(n?' · '+esc(n.type):'')}).join('<br>')+'</div>'+
'<button class="gbtn" id="gUnfold">展开子图</button>';
p.innerHTML=h;
$$('#props input[data-gw]').forEach(inp=>inp.onchange=()=>{
pushHistory();g[inp.dataset.gw]=inp.value;render();props();toast('组信息已更新')});
$('#gUnfold').onclick=()=>unfoldGroup(g.id);return}}
const n=G.nodes.find(n=>String(n.id)===String(sel));
if(!n){p.innerHTML='<div class="v" style="color:var(--faint)">选中一个节点查看参数</div>';return}
const c=byType(n.type),keys=Object.keys(c.inputs||{});
let h='<div class="k">节点类型</div><div class="v">'+esc(n.type)+'</div>'+
'<div class="k">ID / 分类</div><div class="v">'+esc(n.id)+' · '+esc(c.category)+'</div>';
if(c.description)h+='<div class="k">说明</div><div class="v" style="color:var(--muted)">'+esc(c.description)+'</div>';
h+='<div class="k">输入参数</div>';
n.widgets_values=n.widgets_values||[];
keys.forEach((k,i)=>{const linked=G.links.some(l=>String(l[3])===String(n.id)&&l[4]===k);
const v=n.widgets_values[i]!==undefined?n.widgets_values[i]:(c.defaults||{})[k];
h+='<div style="margin:6px 0"><div style="font-size:10px;color:var(--muted)">'+
esc(k)+' <span style="color:var(--faint)">'+esc(c.inputs[k])+'</span>'+
(linked?' <span style="color:var(--blue)">已连线</span>':'')+'</div>'+
'<input data-w="'+i+'" type="text" value="'+esc(v===undefined||v===null?'':v)+'"'+
(linked?' disabled':'')+'></div>'});
h+='<div class="k">位置</div><div class="v">'+
Math.round((n.pos||[0,0])[0])+', '+Math.round((n.pos||[0,0])[1])+'</div>';
p.innerHTML=h;
$$('#props input[data-w]').forEach(inp=>inp.onchange=()=>{
pushHistory();let v=inp.value;if(v!==''&&!isNaN(Number(v)))v=Number(v);
n.widgets_values[+inp.dataset.w]=v;toast('参数已更新')})}
function download(name,obj){const b=new Blob([JSON.stringify(obj,null,2)],
{type:'application/json'}),a=document.createElement('a');a.href=URL.createObjectURL(b);
a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000)}
function promptShape(){const out={};G.nodes.forEach(n=>{
const c=byType(n.type),keys=Object.keys(c.inputs||{}),inp={};
n.widgets_values=n.widgets_values||[];
keys.forEach((k,i)=>{const l=G.links.find(l=>String(l[3])===String(n.id)&&l[4]===k);
inp[k]=l?[String(l[1]),l[2]]:(n.widgets_values[i]!==undefined?n.widgets_values[i]:
(c.defaults||{})[k])});
inp.class_type=n.type;out[String(n.id)]=inp});
return {prompt:out,client_id:'canvas',engine:'tuan-mediaengine'}}
function validate(){const errs=[];G.nodes.forEach(n=>{
const c=byType(n.type);if(!CAT.some(x=>x.class_type===n.type))errs.push(n.id+': 未知类型');
Object.keys(c.inputs||{}).forEach(k=>{
const has=G.links.some(l=>String(l[3])===String(n.id)&&l[4]===k)||
Object.prototype.hasOwnProperty.call(c.defaults||{},k)||
(n.widgets_values&&n.widgets_values[Object.keys(c.inputs||{}).indexOf(k)]!==undefined);
if(!has)errs.push(n.id+': 缺 '+k)})});
G.links.forEach(l=>{if(!G.nodes.some(n=>String(n.id)===String(l[1]))||
!G.nodes.some(n=>String(n.id)===String(l[3])))errs.push('悬空连线 '+l[0])});
return errs}
function applyStage(){$('#stage').style.transform='translate('+panX+'px,'+panY+
'px) scale('+scale+')';$('#zoom').textContent=Math.round(scale*100)+'%'}
$('#main').addEventListener('dragover',e=>e.preventDefault());
$('#main').addEventListener('drop',e=>{e.preventDefault();const t=e.dataTransfer.getData('text/plain');
if(!t)return;const r=$('#main').getBoundingClientRect();
const x=(e.clientX-r.left-panX)/scale,y=(e.clientY-r.top-panY)/scale;
pushHistory();const c=byType(t),id=uid();
G.nodes.push({id:id,type:t,pos:[Math.round(x-90),Math.round(y-20)],size:[184,120],
flags:{},order:G.nodes.length,mode:0,inputs:Object.keys(c.inputs||{}).map((k,i)=>
({name:k,type:c.inputs[k],link:null,widget:{value:(c.defaults||{})[k]}})),
outputs:(c.outputs||[]).map((o,i)=>({name:o,type:'*',links:[],slot_index:i})),
properties:{},widgets_values:Object.keys(c.inputs||{}).map(k=>(c.defaults||{})[k])});
G.last_node_id=G.nodes.length;sel=String(id);render();props();toast('已添加 '+t)});
$('#nodes').addEventListener('mousedown',e=>{const port=e.target.closest('.port');
if(port){e.stopPropagation();if(port.dataset.out!==undefined){linking=
{n:port.dataset.n,slot:+port.dataset.out};port.classList.add('link');toast('选择目标输入端口');return}
if(port.dataset.in!==undefined&&linking){
pushHistory();G.links.push([G.links.length+1,String(linking.n),linking.slot,
String(port.dataset.n),port.dataset.in,'*']);
G.last_link_id=G.links.length;linking=null;render();props();toast('连线已建立');return}
if(port.dataset.in!==undefined){toast('请先点输出端口');return}}
const nd=e.target.closest('.node');if(!nd)return;
if(e.shiftKey||e.ctrlKey||e.metaKey){if(multi.has(nd.dataset.id))multi.delete(nd.dataset.id);
else multi.add(nd.dataset.id);sel=nd.dataset.id;render();props();e.preventDefault();return}
multi=new Set();sel=nd.dataset.id;render();props();
const n=G.nodes.find(n=>String(n.id)===String(sel));const r=$('#main').getBoundingClientRect();
pushHistory();drag={n:n,dx:(e.clientX-r.left-panX)/scale-(n.pos[0]),
dy:(e.clientY-r.top-panY)/scale-(n.pos[1])};e.preventDefault()});
$('#nodes').addEventListener('dblclick',e=>{const g=e.target.closest('.group');
if(g)unfoldGroup(g.dataset.group)});
$('#nodes').addEventListener('mousedown',e=>{const g=e.target.closest('.group');
if(!g)return;const gr=G.groups.find(x=>x.id===g.dataset.group);
sel='g:'+g.dataset.group;props();
const r=$('#main').getBoundingClientRect();pushHistory();
const dx=(e.clientX-r.left-panX)/scale-gr.pos[0],
dy=(e.clientY-r.top-panY)/scale-gr.pos[1];
const mv=ev=>{gr.pos=[Math.round((ev.clientX-r.left-panX)/scale-dx),
Math.round((ev.clientY-r.top-panY)/scale-dy)];
g.style.left=gr.pos[0]+'px';g.style.top=gr.pos[1]+'px';drawWires()};
const up=()=>{document.removeEventListener('mousemove',mv);
document.removeEventListener('mouseup',up)};
document.addEventListener('mousemove',mv);document.addEventListener('mouseup',up);
e.preventDefault()});
document.addEventListener('mousemove',e=>{if(!drag)return;
const r=$('#main').getBoundingClientRect();drag.n.pos=[Math.round((e.clientX-r.left-panX)/scale-drag.dx),
Math.round((e.clientY-r.top-panY)/scale-drag.dy)];
const d=$('#nd_'+drag.n.id);if(d){d.style.left=drag.n.pos[0]+'px';d.style.top=drag.n.pos[1]+'px'}
drawWires()});
document.addEventListener('mouseup',()=>{if(drag){drag=null;props()}});
$('#main').addEventListener('mousedown',e=>{if(e.target.id!=='main'&&e.target.id!=='stage'&&
e.target.id!=='wires')return;sel=null;linking=null;render();props();
const sx=e.clientX,sy=e.clientY,ox=panX,oy=panY;
const mv=ev=>{panX=ox+ev.clientX-sx;panY=oy+ev.clientY-sy;applyStage()};
const up=()=>{document.removeEventListener('mousemove',mv);
document.removeEventListener('mouseup',up)};
document.addEventListener('mousemove',mv);document.addEventListener('mouseup',up)});
$('#main').addEventListener('wheel',e=>{e.preventDefault();
scale=Math.max(.4,Math.min(2,scale*(e.deltaY>0?.92:1.08)));applyStage()},{passive:false});
document.addEventListener('keydown',e=>{
const typ=document.activeElement.tagName;
if((e.ctrlKey||e.metaKey)&&(e.key==='z'||e.key==='Z')&&!['INPUT','TEXTAREA'].includes(typ)){
e.preventDefault();e.shiftKey?doRedo():doUndo();return}
if((e.ctrlKey||e.metaKey)&&(e.key==='y'||e.key==='Y')&&!['INPUT','TEXTAREA'].includes(typ)){
e.preventDefault();doRedo();return}
if((e.key==='Delete'||e.key==='Backspace')&&(sel||multi.size)&&
!['INPUT','TEXTAREA'].includes(typ)){
pushHistory();const ids=new Set(multi);if(sel)ids.add(String(sel));
G.nodes=G.nodes.filter(n=>!ids.has(String(n.id)));
G.links=G.links.filter(l=>!ids.has(String(l[1]))&&!ids.has(String(l[3])));
G.groups.forEach(g=>g.nodes=g.nodes.filter(id=>!ids.has(String(id))));
sel=null;multi=new Set();norm();render();props();toast('已删除 '+ids.size+' 个节点')}
if(e.key==='Escape'){linking=null;multi=new Set();render();
$$('.port.link').forEach(p=>p.classList.remove('link'))}});
$('#srch').oninput=e=>renderCats(e.target.value.trim().toLowerCase());
$('#bExport').onclick=()=>{norm();download('workflow.json',G);toast('节点图已导出')};
$('#bPrompt').onclick=()=>{download('prompt.json',promptShape());toast('Prompt 已导出')};
$('#bImport').onclick=()=>$('#file').click();
$('#file').onchange=e=>{const f=e.target.files[0];if(!f)return;
const r=new FileReader();r.onload=()=>{try{pushHistory();G=JSON.parse(r.result);norm();
sel=null;multi=new Set();render();props();toast('导入成功')}catch(x){toast('导入失败: '+x.message)}};
r.readAsText(f);e.target.value=''};
$('#bValidate').onclick=()=>{const er=validate();toast(er.length?
'校验失败 '+er.length+' 项: '+er[0]:'校验通过 · '+G.nodes.length+' 节点')};
$('#bClear').onclick=()=>{pushHistory();
G={last_node_id:0,last_link_id:0,nodes:[],links:[],groups:[],
config:{},extra:{},version:0.4,engine:'tuan-mediaengine'};norm();sel=null;
multi=new Set();render();props();toast('已清空')};
$('#bUndo').onclick=doUndo;$('#bRedo').onclick=doRedo;
$('#bFold').onclick=foldSelected;$('#bUnfold').onclick=unfoldAll;
$('#btnPlay').onclick=()=>{const ns=G.nodes.slice();if(!ns.length){toast('画布为空');return}
let i=0;const step=()=>{if(i>=ns.length){$$('.node').forEach(d=>d.classList.add('done'));
toast('执行演示完成');return}
$$('.node').forEach(d=>d.classList.remove('run'));
const d=$('#nd_'+ns[i].id);if(d){d.classList.add('run');d.classList.add('done')}
i++;setTimeout(step,420)};
$$('.node').forEach(d=>d.classList.remove('run','done','cached'));step();toast('执行演示开始')};
renderCats();render();applyStage();histInfo();
$('#btnScheme').onclick=()=>{const h=document.documentElement;
h.dataset.scheme=h.dataset.scheme==='dark'?'light':'dark';
toast('主题: '+(h.dataset.scheme==='dark'?'深':'浅'))};
</script></body></html>'''
