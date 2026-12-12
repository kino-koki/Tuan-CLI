# -*- coding: utf-8 -*-
"""motion_compose.py —— 声明式动态合成层 (对标 OpenMotion, 纯 Python 原生实现)。

背景: OpenMotion (nexu-io/openmotion) 的核心理念是 "video is code" —— 用声明式
场景/时间线 (HTML/CSS/JS + GSAP, 外加 Motion.md 镜头清单) 描述一段动态影像,
agent 生成/编辑源, 再渲染成 MP4。它本身是 TS/Node + MCP 服务, 非 Python 库。

本模块是这套理念的**纯 Python 原生重实现**: 用声明式 ``MotionSpec`` (场景时间线:
镜头顺序 / 时长 / 转场 / 文本 / 媒体 / 品牌色) 描述动态影像, 再转成 Tuan 现有
``code_anim_render`` 可渲染的 ``project_json`` (复用 title/subtitle/image/transition/
caption/bg 等已支持的节点, 以及 crossfade/slide/zoom/wipe 转场)。

在 "镜头清单 → 成片" 之外, 本层原生补齐 OpenMotion 的几个招牌能力:

* **多轨叠加 (multi-track)**: ``Layer`` 图层按绝对时间窗平行叠在场景序列之上
  (水印 / 下三分之一 / 持续字幕 / 进度条), 不占用镜头时长;
* **品牌套件预设 (brand kit presets)**: ``BRAND_PRESETS`` 命名预设 (warm/dark/
  neon/paper/sunset/ocean), "品牌: dark" 一行整套应用, 亦可 key=value 局部覆盖;
* **逐镜头背景与缓动**: 场景可覆盖背景色, 并可指定文本进场缓动, 交由
  :mod:`tuan_cli.web.anime_engine` (anime.js 兼容引擎) 驱动 —— 全仓单一缓动事实源。

价值: 让 AI agent 用**结构化场景描述** (而非逐帧代码) 快速产出动态影像, 且能
被 :class:`~tuan_cli.web.code_anim_render` 直接渲染成 MP4。契合 OpenMotion 的
"镜头清单 → 成片"工作流, 但零外部依赖、纯 stdlib。

设计 (与全仓一致): fail-safe (非法场景跳过并标注); 只产出合法 project_json;
无 ffmpeg 依赖 (渲染层自行决定是否降级)。
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

__all__ = ["Scene", "Layer", "MotionSpec", "parse_motion_md", "spec_to_project_json",
           "render_motion_md", "validate_spec", "get_brand_preset", "BRAND_PRESETS"]

#: 支持的转场类型 (与 code_anim_render 的 transition 节点对齐)。
TRANSITIONS = ("crossfade", "slide", "zoom", "wipe")

#: 默认品牌 (暖纸底 + 橄榄墨, 对齐 Tuan 品牌主色)。品牌套件可被 parse 的
#: "品牌:" 指令覆盖, 支持 logo/字体等 (对标 OpenMotion 的 brand kit)。
_DEFAULT_BRAND = {
    "bg": "#F5F1E8",
    "fg": "#2B2B26",
    "accent": "#5F6B43",
    "font": "sans",
    "logo": "",          # 品牌 logo 路径 (可选)
}

#: 命名品牌套件 (对标 OpenMotion 的 brand kit 预设): 一行一个预设, 直接写
#: "品牌: preset-name" 即可整套应用。缺省 = _DEFAULT_BRAND (暖纸)。
BRAND_PRESETS: Dict[str, Dict[str, str]] = {
    "warm": {"bg": "#F5F1E8", "fg": "#2B2B26", "accent": "#5F6B43", "font": "sans", "logo": ""},
    "dark": {"bg": "#12141A", "fg": "#E2E8F0", "accent": "#4FC3F7", "font": "sans", "logo": ""},
    "neon": {"bg": "#0B0B14", "fg": "#F0F4FF", "accent": "#B026FF", "font": "sans", "logo": ""},
    "paper": {"bg": "#FAF6EF", "fg": "#3B3A35", "accent": "#C05A2E", "font": "serif", "logo": ""},
    "sunset": {"bg": "#2B1A2E", "fg": "#FFF3E0", "accent": "#FF8A50", "font": "sans", "logo": ""},
    "ocean": {"bg": "#0B1B2B", "fg": "#E6F4FF", "accent": "#3ED6C4", "font": "sans", "logo": ""},
}


def get_brand_preset(name: str) -> Dict[str, str]:
    """取命名品牌套件的副本; 未知名称回落默认品牌 (fail-safe)。"""
    key = str(name or "").strip().lower()
    kit = BRAND_PRESETS.get(key)
    if kit is None:
        return dict(_DEFAULT_BRAND)
    return dict(kit)


@dataclass
class Scene:
    """一个镜头/场景: 时长 + 文本 + 媒体 + 转场。"""

    text: str = ""                     # 主标题文本
    subtitle: str = ""                 # 副标题
    duration: float = 3.0              # 场景时长 (秒)
    transition: str = "crossfade"      # 进场转场类型
    transition_dur: float = 0.5        # 转场时长 (秒)
    media: str = ""                    # 图片/媒体路径 (可选, 渲染为 image 节点)
    accent: str = ""                   # 场景强调色 (缺省用品牌色)
    bg: str = ""                       # 场景背景覆盖色 (可选, 覆盖全局品牌底)
    easing: str = ""                   # 文本进场缓动 (可选, 交给 anime 引擎)


@dataclass
class Layer:
    """一条并行叠加图层 (multi-track): 绝对时间窗 + 节点类型 + props。

    对标 OpenMotion 的独立 layer/轨道 (水印 / 下三分之一 / 进度条 / 浮动文本),
    在场景序列之上**并行**渲染, 不占用镜头时间。``type`` 取 code_anim_render
    已知节点类型 (title/subtitle/caption/box/image/logo/chart/...); ``start``/``end``
    为绝对秒。其余键值直接进节点 ``props``。
    """

    type: str = "caption"              # 节点类型 (见 _KNOWN_NODE_TYPES)
    start: float = 0.0                 # 绝对开始时间 (秒)
    end: float = 3.0                   # 绝对结束时间 (秒)
    props: Dict[str, Any] = field(default_factory=dict)


@dataclass
class MotionSpec:
    """一段声明式动态影像: 画布 + 品牌 + 场景序列 + 并行叠加图层。"""

    width: int = 1920
    height: int = 1080
    fps: int = 30
    brand: Dict[str, str] = field(default_factory=lambda: dict(_DEFAULT_BRAND))
    scenes: List[Scene] = field(default_factory=list)
    layers: List[Layer] = field(default_factory=list)

    @property
    def duration(self) -> float:
        """成片总时长 = 镜头时长总和 (叠加图层在场景之上, 不额外加长)。"""
        return sum(s.duration for s in self.scenes)

    def add_scene(self, scene: Scene) -> "MotionSpec":
        self.scenes.append(scene)
        return self

    def add_layer(self, layer: Layer) -> "MotionSpec":
        self.layers.append(layer)
        return self


# ---------------------------------------------------------------------------
# 转换: MotionSpec → code_anim_render project_json
# ---------------------------------------------------------------------------

def spec_to_project_json(spec: MotionSpec) -> Dict[str, Any]:
    """把声明式 MotionSpec 转成 code_anim_render 可渲染的 project_json。

    每个场景转成一组节点:
      - bg 节点承载全局品牌底; 场景声明 ``bg`` 时额外产出**场景窗口内**的
        bg 节点覆盖 (渲染层按序绘制 bg, 后画者胜出, 天然实现逐镜头换底);
      - transition 节点承载进场转场;
      - title / subtitle 节点承载文本 (带场景 start/end 时间窗), 场景声明
        ``easing`` 时写入 ``ease`` 交由 anime 引擎驱动文本进场曲线;
      - 若场景有 media, 额外产出一个 image 节点。
    之后追加**并行叠加图层** (spec.layers): 按绝对时间窗叠在场景之上。
    返回 {width,height,fps,duration,nodes:[...]}, 直接喂 render_video。
    """
    nodes: List[Dict[str, Any]] = []
    cursor = 0.0
    brand = spec.brand or _DEFAULT_BRAND
    # 全局背景 (整片)
    nodes.append({
        "type": "bg",
        "start": 0.0,
        "end": max(0.1, spec.duration),
        "props": {"type": "solid", "color": brand.get("bg", "#F5F1E8")},
    })
    for idx, scene in enumerate(spec.scenes):
        start = cursor
        end = cursor + max(0.1, scene.duration)
        accent = scene.accent or brand.get("accent", "#5F6B43")
        fg = brand.get("fg", "#FFFFFF")
        # 场景级背景覆盖 (仅当声明, 画在该场景时间窗内)
        if scene.bg:
            nodes.append({
                "type": "bg",
                "start": start,
                "end": end,
                "props": {"type": "solid", "color": scene.bg},
            })
        # 进场转场 (首场景不加, 避免黑屏过渡)
        if idx > 0:
            ttype = scene.transition if scene.transition in TRANSITIONS else "crossfade"
            nodes.append({
                "type": "transition",
                "start": start,
                "end": start + max(0.1, scene.transition_dur),
                "props": {"type": ttype, "color": scene.bg or brand.get("bg", "#000000")},
            })
        # 媒体 (可选)
        if scene.media:
            nodes.append({
                "type": "image",
                "start": start,
                "end": end,
                "props": {"src": scene.media, "fit": "cover"},
            })
        # 文本缓动 (可选, 交给 anime 引擎: ease 是 title/subtitle 的进场曲线)
        ease_prop: Dict[str, Any] = {} if not scene.easing else {"ease": scene.easing}
        # 主标题
        if scene.text:
            nodes.append({
                "type": "title",
                "start": start,
                "end": end,
                "props": {"text": scene.text, "color": fg, "accent": accent, **ease_prop},
            })
        # 副标题
        if scene.subtitle:
            nodes.append({
                "type": "subtitle",
                "start": start + 0.2,
                "end": end,
                "props": {"text": scene.subtitle, "color": fg, **ease_prop},
            })
        cursor = end
    # 并行叠加图层 (multi-track): 按绝对时间窗叠在场景序列之上
    clip_dur = max(0.1, spec.duration)
    for layer in spec.layers:
        nodes.append(_layer_to_node(layer, clip_dur))
    return {
        "width": int(spec.width), "height": int(spec.height),
        "fps": int(spec.fps), "duration": clip_dur,
        "nodes": nodes,
    }


def _layer_to_node(layer: Layer, clip_duration: float) -> Dict[str, Any]:
    """把一条并行图层 (Layer) 转成 code_anim_render 节点 dict。

    ``start`` 取绝对时间窗 (≥0); ``end`` 收口到成片总长 (缺省铺满整片, 越界
    收敛)。``props`` 原样透传。类型与 props 的合法性由渲染层 fail-safe 兜底
    (未知类型跳过), 这里只保证结构正确。
    """
    start = max(0.0, float(layer.start))
    span = max(0.05, clip_duration)
    end = min(max(start + 0.05, float(layer.end)), span)
    return {
        "type": str(layer.type or "caption"),
        "start": start,
        "end": max(start + 0.05, end),
        "props": dict(layer.props or {}),
    }


# ---------------------------------------------------------------------------
# Motion.md 式解析: 简易镜头清单 markdown → MotionSpec
# ---------------------------------------------------------------------------

#: 场景分隔: 以 "## " 或 "### " 开头的行为一个场景标题 (镜头清单)。
_SCENE_HEADING_RE = re.compile(r"^#{2,3}\s+(.+?)\s*$")
#: 时长声明: "时长: 3.5s" / "duration: 3.5"
_DURATION_RE = re.compile(r"(?:时长|duration)\s*[:：]\s*([0-9]+(?:\.[0-9]+)?)")
#: 转场声明: "转场: zoom" / "transition: slide"
_TRANSITION_RE = re.compile(r"(?:转场|transition)\s*[:：]\s*(\w+)")
#: 媒体声明: "媒体: path/to.png" / "media: x.png"
_MEDIA_RE = re.compile(r"(?:媒体|media)\s*[:：]\s*(\S+)")
#: 场景背景覆盖: "背景: #1A1A2E" / "bg: #1A1A2E"
_BG_RE = re.compile(r"(?:背景|bg)\s*[:：]\s*(#?[0-9A-Fa-f]{3,8})\b")
#: 文本进场缓动: "缓动: easeOutBack" / "ease: easeInOutCubic"
_EASE_RE = re.compile(r"(?:缓动|ease)\s*[:：]\s*(\S+)")
#: 品牌套件声明: "品牌: bg=#FFF, fg=#000, accent=#5F6B43, logo=media/logo.png"
#: 或整套预设: "品牌: dark" / "品牌: neon" (BRAND_PRESETS 之一)。
_BRAND_RE = re.compile(r"(?:品牌|brand)\s*[:：]\s*(.+)$")
#: 并行叠加图层: "图层: type=title, start=1, end=3, text=你好" (绝对秒)。
_LAYER_RE = re.compile(r"(?:图层|layer)\s*[:：]\s*(.+)$")


def _apply_brand(spec: MotionSpec, body: str) -> None:
    """解析品牌套件指令体并写入 spec.brand。

    两种形式:
      * 命名预设: ``品牌: dark`` (裸名, 无 "=") → 整套应用 BRAND_PRESETS 副本;
      * 局部覆盖: ``品牌: bg=#FFF, accent=#5F6B43`` (key=value 逗号分隔) → 逐项写。
    容错: 未知键/空值跳过; 未知预设名回落默认品牌 (fail-safe)。
    """
    body = body.strip()
    if body and "=" not in body:
        # 裸预设名 → 整套应用 (从预设深拷贝, 避免别名共享可变 dict)
        spec.brand = get_brand_preset(body)
        return
    for pair in re.split(r"[,;，；]", body):
        if "=" not in pair:
            continue
        k, v = pair.split("=", 1)
        key = k.strip().lower()
        val = v.strip()
        if key and val:
            spec.brand[key] = val


def _apply_layer(spec: MotionSpec, body: str) -> None:
    """解析单行图层指令 (key=value, 逗号分隔) → spec.layers。

    约定键: ``type`` (节点类型), ``start`` / ``end`` (绝对秒); 其余键值进
    ``Layer.props``。未给 ``end`` 时默认铺满整片 (由转换层按总长收口);
    时间解析失败回落 0 → fail-safe, 不抛异常。
    """
    kw: Dict[str, str] = {}
    for pair in re.split(r"[,;，；]", body):
        if "=" not in pair:
            continue
        k, v = pair.split("=", 1)
        key = k.strip().lower()
        if key:
            kw[key] = v.strip()
    ltype = kw.pop("type", "") or "caption"
    props = {k: v for k, v in kw.items() if k not in ("start", "end")}

    def _f(k: str, default: float) -> float:
        raw = kw.get(k, "")
        if raw == "":
            return default
        try:
            return float(raw)
        except ValueError:
            return default

    start = _f("start", 0.0)
    end = _f("end", float("inf"))  # 缺省铺满整片
    spec.add_layer(Layer(type=ltype, start=start, end=end, props=props))


def parse_motion_md(text: str, *, width: int = 1920, height: int = 1080,
                    fps: int = 30) -> MotionSpec:
    """解析 Motion.md 式镜头清单 → MotionSpec。

    格式 (轻量, 容错):
        # 我的成片
        品牌: dark                      ← 命名预设 或 bg=#FFF, fg=#000
        图层: type=title, start=1, end=3, text=你好   ← 并行叠加图层
        ## 开场
        欢迎来到 Tuan
        时长: 2.5s
        转场: zoom
        背景: #1A1A2E                   ← 场景级背景覆盖
        缓动: easeOutBack               ← 文本进场缓动 (交给 anime 引擎)
        ## 主体
        这是核心内容
        副标题: 第二行
        媒体: media/hero.png
        时长: 4s

    每个 "##/### 标题" 起一个场景; 标题下一行非指令文本 = 主标题; "副标题:"
    显式指定副标题。"品牌:"/"图层:" 是全局指令 (可在场景前后声明)。缺时长的
    场景默认 3s。解析失败的行安全跳过。
    """
    spec = MotionSpec(width=width, height=height, fps=fps)
    current: Optional[Scene] = None
    lines = (text or "").splitlines()
    for raw in lines:
        line = raw.rstrip()
        m_head = _SCENE_HEADING_RE.match(line)
        if m_head:
            if current is not None:
                spec.add_scene(current)
            # 场景标题本身作为主标题初值
            current = Scene(text=m_head.group(1).strip(), duration=3.0)
            continue
        stripped = line.strip()
        # 品牌套件指令 (全局, 可在场景前声明): 品牌: bg=#FFF, fg=#000, logo=x.png
        m_brand = _BRAND_RE.search(stripped)
        if m_brand:
            _apply_brand(spec, m_brand.group(1))
            continue
        # 并行叠加图层 (全局, 可在场景前/后声明): 图层: type=title, start=1, end=3, text=你好
        m_layer = _LAYER_RE.search(stripped)
        if m_layer:
            _apply_layer(spec, m_layer.group(1))
            continue
        if current is None:
            continue
        if not stripped:
            continue
        # 指令行
        m_dur = _DURATION_RE.search(stripped)
        if m_dur:
            try:
                current.duration = max(0.1, float(m_dur.group(1)))
            except ValueError:
                pass
            continue
        m_tr = _TRANSITION_RE.search(stripped)
        if m_tr:
            current.transition = m_tr.group(1).lower()
            continue
        m_med = _MEDIA_RE.search(stripped)
        if m_med:
            current.media = m_med.group(1)
            continue
        m_bg = _BG_RE.search(stripped)
        if m_bg:
            current.bg = m_bg.group(1)
            continue
        m_ease = _EASE_RE.search(stripped)
        if m_ease:
            current.easing = m_ease.group(1)
            continue
        if stripped.startswith(("副标题", "subtitle")):
            # 副标题: xxx
            val = re.sub(r"^(?:副标题|subtitle)\s*[:：]\s*", "", stripped)
            current.subtitle = val.strip()
            continue
        # 普通文本行: 首个正文行替换标题标签 (标题只作场景名, 不混入正文),
        # 后续正文行追加。这样 "## 开场 / 欢迎来到 Tuan" → 正文="欢迎来到 Tuan"。
        if not getattr(current, "_has_body", False):
            current.text = stripped
            current._has_body = True  # type: ignore[attr-defined]
        else:
            current.text = f"{current.text} {stripped}" if current.text else stripped
    if current is not None:
        spec.add_scene(current)
    return spec


def render_motion_md(md_text: str, out_path: str, *,
                     width: int = 1920, height: int = 1080, fps: int = 30,
                     workspace: Optional[str] = None) -> Dict[str, Any]:
    """端到端: Motion.md 镜头清单 → 成片 (解析 → project_json → 渲染 MP4)。

    这是 OpenMotion "Motion.md → 成片" 工作流的原生实现入口: 给一段声明式镜头
    清单 markdown 和一个输出路径, 直接渲染成 MP4。复用 code_anim_render 的
    逐帧渲染 + ffmpeg 编码 (ffmpeg 缺失时抛 RuntimeError, fail-closed)。

    返回 render_video 的结果 dict (含 out_path/frames/fps/elapsed/size_bytes)。
    """
    from .code_anim_render import render_video

    spec = parse_motion_md(md_text, width=width, height=height, fps=fps)
    project_json = spec_to_project_json(spec)
    return render_video(project_json, out_path, fps=fps, workspace=workspace)


def validate_spec(spec: MotionSpec) -> List[str]:
    """校验镜头清单 (MotionSpec) 的合法性与完整性, 返回问题列表 (空=通过)。

    对标 OpenMotion 的镜头清单质检: 在渲染前拦下结构性问题, 而不是等
    project_json 校验或渲染阶段才炸。检查项:
      - 至少 1 个场景;
      - 每场景时长 > 0 且不超过上限 (60s);
      - 转场类型合法 (TRANSITIONS 之一), 非法给警告;
      - 转场时长不超过场景时长;
      - 无文本且无媒体的空场景 (会渲染成空帧) 给警告;
      - 叠加图层: 时间窗合法 (end > start), 越界到成片之后给警告;
      - 画布/fps 在合理范围。
    fail-safe: 只返回问题字符串, 绝不抛异常。
    """
    issues: List[str] = []
    if not spec.scenes:
        issues.append("镜头清单为空: 至少需要 1 个场景")
        return issues
    if spec.width <= 0 or spec.height <= 0:
        issues.append(f"画布尺寸非法: {spec.width}x{spec.height}")
    if spec.fps <= 0 or spec.fps > 240:
        issues.append(f"帧率非法: {spec.fps} (应在 1~240)")
    for idx, s in enumerate(spec.scenes):
        if s.duration <= 0:
            issues.append(f"场景 {idx}: 时长必须 > 0 (当前 {s.duration})")
        elif s.duration > 60:
            issues.append(f"场景 {idx}: 时长过长 {s.duration}s (上限 60s)")
        if s.transition and s.transition not in TRANSITIONS:
            issues.append(f"场景 {idx}: 未知转场 '{s.transition}' "
                          f"(可用: {', '.join(TRANSITIONS)})")
        if s.transition_dur > s.duration and s.duration > 0:
            issues.append(f"场景 {idx}: 转场时长 {s.transition_dur}s 超过场景时长 {s.duration}s")
        if not s.text.strip() and not s.media:
            issues.append(f"场景 {idx}: 既无文本也无媒体 (会渲染成空帧)")
    clip = spec.duration
    for idx, layer in enumerate(spec.layers):
        ltype = str(layer.type or "caption")
        try:
            ls, le = float(layer.start), float(layer.end)
        except (TypeError, ValueError):
            issues.append(f"图层 {idx}: 时间窗非数值 (start={layer.start}, end={layer.end})")
            continue
        if ls < 0:
            issues.append(f"图层 {idx}: 开始时间为负 ({ls}s)")
        if le <= ls:
            issues.append(f"图层 {idx}: 结束时间 {le}s 必须晚于开始时间 {ls}s")
        # 开放式结束 (inf = 铺满整片) 是有意为之, 不算越界
        if math.isfinite(le) and le > clip + 1e-6:
            issues.append(f"图层 {idx}: 结束时间 {le}s 超出成片总长 {clip}s (将收敛到片尾)")
    return issues
