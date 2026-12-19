# -*- coding: utf-8 -*-
"""motion_compose.py —— 声明式动态合成层 (对标 OpenMotion, 纯 Python 原生实现)。

背景: OpenMotion (nexu-io/openmotion) 的核心理念是 "video is code" —— 用声明式
场景/时间线 (HTML/CSS/JS + GSAP, 外加 Motion.md 镜头清单) 描述一段动态影像,
agent 生成/编辑源, 再渲染成 MP4。它本身是 TS/Node + MCP 服务, 非 Python 库。

本模块是这套理念的**纯 Python 原生重实现**: 用声明式 ``MotionSpec`` (场景时间线:
镜头顺序 / 时长 / 转场 / 文本 / 媒体 / 品牌色) 描述动态影像, 再转成 Tuan 现有
``code_anim_render`` 可渲染的 ``project_json`` (复用 title/subtitle/image/transition/
caption/bg 等已支持的节点, 以及 crossfade/slide/zoom/wipe 转场)。

价值: 让 AI agent 用**结构化场景描述** (而非逐帧代码) 快速产出动态影像, 且能
被 :class:`~tuan_cli.web.code_anim_render` 直接渲染成 MP4。契合 OpenMotion 的
"镜头清单 → 成片"工作流, 但零外部依赖、纯 stdlib。

设计 (与全仓一致): fail-safe (非法场景跳过并标注); 只产出合法 project_json;
无 ffmpeg 依赖 (渲染层自行决定是否降级)。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

__all__ = ["Scene", "MotionSpec", "parse_motion_md", "spec_to_project_json",
           "render_motion_md"]

#: 支持的转场类型 (与 code_anim_render 的 transition 节点对齐)。
TRANSITIONS = ("crossfade", "slide", "zoom", "wipe")

#: 默认品牌 (暖纸底 + 橄榄墨, 对齐 Tuan 品牌主色)。
_DEFAULT_BRAND = {
    "bg": "#F5F1E8",
    "fg": "#2B2B26",
    "accent": "#5F6B43",
    "font": "sans",
}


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


@dataclass
class MotionSpec:
    """一段声明式动态影像: 画布 + 品牌 + 场景序列。"""

    width: int = 1920
    height: int = 1080
    fps: int = 30
    brand: Dict[str, str] = field(default_factory=lambda: dict(_DEFAULT_BRAND))
    scenes: List[Scene] = field(default_factory=list)

    @property
    def duration(self) -> float:
        return sum(s.duration for s in self.scenes)

    def add_scene(self, scene: Scene) -> "MotionSpec":
        self.scenes.append(scene)
        return self


# ---------------------------------------------------------------------------
# 转换: MotionSpec → code_anim_render project_json
# ---------------------------------------------------------------------------

def spec_to_project_json(spec: MotionSpec) -> Dict[str, Any]:
    """把声明式 MotionSpec 转成 code_anim_render 可渲染的 project_json。

    每个场景转成一组节点:
      - bg 节点承载场景背景 (首场景) / transition 节点承载进场转场;
      - title / subtitle 节点承载文本 (带场景 start/end 时间窗);
      - 若场景有 media, 额外产出一个 image 节点。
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
        # 进场转场 (首场景不加, 避免黑屏过渡)
        if idx > 0:
            ttype = scene.transition if scene.transition in TRANSITIONS else "crossfade"
            nodes.append({
                "type": "transition",
                "start": start,
                "end": start + max(0.1, scene.transition_dur),
                "props": {"type": ttype, "color": brand.get("bg", "#000000")},
            })
        # 媒体 (可选)
        if scene.media:
            nodes.append({
                "type": "image",
                "start": start,
                "end": end,
                "props": {"src": scene.media, "fit": "cover"},
            })
        # 主标题
        if scene.text:
            nodes.append({
                "type": "title",
                "start": start,
                "end": end,
                "props": {"text": scene.text, "color": brand.get("fg", "#FFFFFF"),
                          "accent": accent},
            })
        # 副标题
        if scene.subtitle:
            nodes.append({
                "type": "subtitle",
                "start": start + 0.2,
                "end": end,
                "props": {"text": scene.subtitle, "color": brand.get("fg", "#FFFFFF")},
            })
        cursor = end
    return {
        "width": int(spec.width), "height": int(spec.height),
        "fps": int(spec.fps), "duration": max(0.1, spec.duration),
        "nodes": nodes,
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


def parse_motion_md(text: str, *, width: int = 1920, height: int = 1080,
                    fps: int = 30) -> MotionSpec:
    """解析 Motion.md 式镜头清单 → MotionSpec。

    格式 (轻量, 容错):
        # 我的成片
        ## 开场
        欢迎来到 Tuan
        时长: 2.5s
        转场: zoom
        ## 主体
        这是核心内容
        副标题: 第二行
        媒体: media/hero.png
        时长: 4s

    每个 "##/### 标题" 起一个场景; 标题下一行非指令文本 = 主标题; "副标题:"
    显式指定副标题。缺时长的场景默认 3s。解析失败的行安全跳过。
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
        if current is None:
            continue
        stripped = line.strip()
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
