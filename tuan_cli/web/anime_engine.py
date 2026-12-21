# -*- coding: utf-8 -*-
"""anime_engine.py —— anime.js 兼容动画引擎 (纯 Python 原生实现, 零依赖)。

背景: Anime.js Editor 的「原生体验」核心不是 UI, 而是它背后那套**确定性动画数学**:
一整套命名缓动 (easeInQuad … easeInOutBounce) + ``cubicBezier()`` +
``stagger(value, {start, from, grid, axis, ease})`` + 声明式 keyframes +
``timeline()`` / ``animate()`` 两层序列模型 + ``seek()`` 随机访问。
anime.js 本体是 TS/浏览器库 (依赖 rAF + DOM), 无法被 Python 渲染层
(:mod:`~tuan_cli.web.code_anim_render`, 逐帧 Pillow 渲染) 直接调用。

本模块是这套数学的**纯 Python 原生重实现**: 不依赖浏览器/DOM/rAF, 只做
「给定绝对时间 t → 给定当前值」的纯函数映射, 因此可以被

  * 逐帧渲染器 (:func:`code_anim_render.draw_frame`) 用作唯一缓动来源;
  * Web 编辑器前端 (浏览器侧同形 API) 用做同一套语义的对照实现;
  * AI agent 用做**可编程时序** (写出 timeline 描述, 而不是逐帧猜时间)。

价值: 让 Tuan 的动画能力与 anime.js 原生一致 (同名缓动 / 同 stagger 语义 /
同 timeline 组合规则), 且可离线、可单测、可复现 (seek 任意时刻得到确定值)。

fail-safe 原则 (与全仓一致): 非法缓动名回落 linear; 非法 stagger 参数回落
等距; 空 keyframes 返回边界值; 任何路径都不抛异常给调用方 (除显式断言)。
"""

from __future__ import annotations

import math
import random as _random
import re as _RE
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union, cast

__all__ = [
    # 缓动
    "EASINGS", "EASING_ALIASES", "ease", "cubic_bezier", "resolve_easing",
    "EasingFn",
    # 插值
    "interpolate", "interpolate_color", "parse_color", "format_rgb",
    "interpolate_keyframes", "keyframes",
    # stagger
    "StaggerFn", "stagger", "stagger_delay", "stagger_grid",
    # 动画对象
    "Animation", "Timeline", "animate", "timeline", "to_keyframes",
    "sample", "NumberLike",
]

NumberLike = Union[int, float]
EasingFn = Callable[[float], float]
StaggerFn = Callable[..., float]


# ---------------------------------------------------------------------------
# 缓动函数库 (Penner 方程 + anime.js 命名)
# ---------------------------------------------------------------------------

_TWO_PI = 2.0 * math.pi
_BACK_C1 = 1.70158
_BACK_C2 = _BACK_C1 * 1.525
_BACK_C3 = _BACK_C1 + 1.0
_ELASTIC_C4 = _TWO_PI / 3.0


def _clamp01(t: float) -> float:
    return 0.0 if t <= 0.0 else (1.0 if t >= 1.0 else float(t))


def _bounce_out(t: float) -> float:
    """弹跳出场 (anime.js easeOutBounce 同款分段抛物线)。"""
    n1, d1 = 7.5625, 2.75
    if t < 1.0 / d1:
        return n1 * t * t
    if t < 2.0 / d1:
        return n1 * (t - 1.5 / d1) ** 2 + 0.75
    if t < 2.5 / d1:
        return n1 * (t - 2.25 / d1) ** 2 + 0.9375
    return n1 * (t - 2.625 / d1) ** 2 + 0.984375


def _bounce_in(t: float) -> float:
    return 1.0 - _bounce_out(1.0 - t)


def _bounce_inout(t: float) -> float:
    if t < 0.5:
        return (1.0 - _bounce_out(1.0 - 2.0 * t)) / 2.0
    return (1.0 + _bounce_out(2.0 * t - 1.0)) / 2.0


def _elastic_in(t: float) -> float:
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    return float(-(2.0 ** (10.0 * t - 10.0)) * math.sin((t * 10.0 - 10.75) * _ELASTIC_C4))


def _elastic_out(t: float) -> float:
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    return float((2.0 ** (-10.0 * t)) * math.sin((t * 10.0 - 0.75) * _ELASTIC_C4) + 1.0)


def _elastic_inout(t: float) -> float:
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    if t < 0.5:
        return float(-(2.0 ** (20.0 * t - 10.0)) * math.sin((t * 20.0 - 10.75) * _ELASTIC_C4) / 2.0)
    return float((2.0 ** (-20.0 * t + 10.0)) * math.sin((t * 20.0 - 10.75) * _ELASTIC_C4) / 2.0 + 1.0)


def _back_in(t: float) -> float:
    return _BACK_C3 * t ** 3 - _BACK_C1 * t * t


def _back_out(t: float) -> float:
    p = t - 1.0
    return 1.0 + _BACK_C3 * p ** 3 + _BACK_C1 * p * p


def _back_inout(t: float) -> float:
    if t < 0.5:
        return ((2.0 * t) ** 2 * ((_BACK_C2 + 1.0) * 2.0 * t - _BACK_C2)) / 2.0
    return ((2.0 * t - 2.0) ** 2 * ((_BACK_C2 + 1.0) * (t * 2.0 - 2.0) + _BACK_C2) + 2.0) / 2.0


def _make_family(power: float) -> Tuple[Callable[[float], float], Callable[[float], float],
                                      Callable[[float], float]]:
    """生成 in/out/inout 三向幂缓动 (quad=2, cubic=3, quart=4, quint=5)。"""
    def _in(t: float) -> float:
        return float(t ** power)

    def _out(t: float) -> float:
        return float(1.0 - (1.0 - t) ** power)

    def _inout(t: float) -> float:
        if t < 0.5:
            # 正确首段: 2**(p-1) * t**p (Penner easeInOut), 而非 t**p ——
            # 旧式 "2.0 * t ** power / 2.0" 化简成 t**power, 使首段慢一半且
            # 在 t=0.5 处跳变 (左侧极限 2**(p-1)*0.5**p = 0.5, 右侧 0.5,
            # 本应连续)。修复后 t=0.5 处左极限 = 2**(p-1)*2**-p = 0.5 = 右值。
            return float((2.0 ** (power - 1.0)) * t ** power)
        return float(1.0 - ((-2.0 * t + 2.0) ** power) / 2.0)

    return _in, _out, _inout


def _expo_in(t: float) -> float:
    return 0.0 if t <= 0.0 else 2.0 ** (10.0 * (t - 1.0))


def _expo_out(t: float) -> float:
    return 1.0 if t >= 1.0 else 1.0 - 2.0 ** (-10.0 * t)


def _expo_inout(t: float) -> float:
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    return float((2.0 ** (20.0 * t - 10.0)) / 2.0 if t < 0.5 else (2.0 ** (-20.0 * t + 10.0)) / 2.0 + 1.0)


def _sine_in(t: float) -> float:
    return 1.0 - math.cos(t * math.pi / 2.0)


def _sine_out(t: float) -> float:
    return math.sin(t * math.pi / 2.0)


def _sine_inout(t: float) -> float:
    return -(math.cos(math.pi * t) - 1.0) / 2.0


def _circ_in(t: float) -> float:
    return 1.0 - math.sqrt(1.0 - t * t)


def _circ_out(t: float) -> float:
    return math.sqrt(1.0 - (1.0 - t) * (1.0 - t))


def _circ_inout(t: float) -> float:
    if t < 0.5:
        return (1.0 - math.sqrt(1.0 - (2.0 * t) ** 2)) / 2.0
    return (math.sqrt(1.0 - (2.0 * t - 2.0) ** 2) + 1.0) / 2.0


def _linear(t: float) -> float:
    return t


#: 全部命名缓动。族名 (quad/cubic/…) 与方向 (In/Out/InOut) 与 anime.js 对齐;
#: 同时登记 CSS 风格驼峰别名与 Tuan 渲染层历史别名 (见 EASING_ALIASES)。
EASINGS: Dict[str, EasingFn] = {}

# 幂族 (2~5) —— 生成 in/out/inout
for _p in (2, 3, 4, 5):
    _name = {2: "Quad", 3: "Cubic", 4: "Quart", 5: "Quint"}[_p]
    _i, _o, _io = _make_family(float(_p))
    EASINGS[f"easeIn{_name}"] = _i
    EASINGS[f"easeOut{_name}"] = _o
    EASINGS[f"easeInOut{_name}"] = _io

EASINGS.update({
    "linear": _linear,
    "easeInSine": _sine_in, "easeOutSine": _sine_out, "easeInOutSine": _sine_inout,
    "easeInExpo": _expo_in, "easeOutExpo": _expo_out, "easeInOutExpo": _expo_inout,
    "easeInCirc": _circ_in, "easeOutCirc": _circ_out, "easeInOutCirc": _circ_inout,
    "easeInBack": _back_in, "easeOutBack": _back_out, "easeInOutBack": _back_inout,
    "easeInElastic": _elastic_in, "easeOutElastic": _elastic_out,
    "easeInOutElastic": _elastic_inout,
    "easeInBounce": _bounce_in, "easeOutBounce": _bounce_out,
    "easeInOutBounce": _bounce_inout,
    # 平滑阶跃 (渲染层历史 "easeinout" 语义, 与 smoothstep 一致)
    "smoothstep": lambda t: t * t * (3.0 - 2.0 * t),
})

#: 历史 / 简写别名 → 规范名。渲染层过去用 "easein"/"out(back)"/"easeoutback"
#: 这类短名; 全部映射到 EASINGS 键, 保持向后兼容。
EASING_ALIASES: Dict[str, str] = {
    # 无方向缩写 → 幂族 (与旧 _ease_kind 语义逐字对齐)
    "easein": "easeInQuad", "easeout": "easeOutQuad", "easeinout": "easeInOutCubic",
    "in": "easeInQuad", "out": "easeOutQuad", "inout": "easeInOutCubic",
    # 方向 + 族缩写
    "inquad": "easeInQuad", "outquad": "easeOutQuad", "inoutquad": "easeInOutQuad",
    "incubic": "easeInCubic", "outcubic": "easeOutCubic", "inoutcubic": "easeInOutCubic",
    "inquart": "easeInQuart", "outquart": "easeOutQuart", "inoutquart": "easeInOutQuart",
    "inquint": "easeInQuint", "outquint": "easeOutQuint", "inoutquint": "easeInOutQuint",
    "insine": "easeInSine", "outsine": "easeOutSine", "inoutsine": "easeInOutSine",
    "inexpo": "easeInExpo", "outexpo": "easeOutExpo", "inoutexpo": "easeInOutExpo",
    "incirc": "easeInCirc", "outcirc": "easeOutCirc", "incircout": "easeInOutCirc",
    "inback": "easeInBack", "outback": "easeOutBack", "inoutback": "easeInOutBack",
    "inelastic": "easeInElastic", "outelastic": "easeOutElastic",
    "inoutelastic": "easeInOutElastic",
    "inbounce": "easeInBounce", "outbounce": "easeOutBounce",
    "inoutbounce": "easeInOutBounce",
    # 旧渲染层的历史写法 (easeinback / easeoutexpo / inexpo2 / outexpo2)
    "easeinback": "easeInBack", "easeoutback": "easeOutBack",
    "easeinoutback": "easeInOutBack", "easeinelastic": "easeInElastic",
    "easeoutelastic": "easeOutElastic", "easeinoutelastic": "easeInOutElastic",
    "easeoutbounce": "easeOutBounce", "easeoutexpo": "easeOutExpo",
    "easeinexpo": "easeInExpo", "inexpo2": "easeInExpo", "outexpo2": "easeOutExpo",
    "smooth": "smoothstep",
}


#: 归一化查找表 (键 = 全小写、去空格/括号) → 缓动函数。一次性构建, 查询零成本。
#: 同时覆盖 anime.js 全名空间 (easeInQuad…easeInOutBounce 共 30 种) 与历史别名。
_FAMILY_NAMES: Tuple[str, ...] = ("Quad", "Cubic", "Quart", "Quint", "Sine",
                                 "Expo", "Circ", "Back", "Elastic", "Bounce")
_NORMALIZED_EASINGS: Dict[str, EasingFn] = {k.lower(): v for k, v in EASINGS.items()}
for _fam in _FAMILY_NAMES:
    _NORMALIZED_EASINGS.setdefault(f"easein{_fam}", EASINGS.get(f"easeIn{_fam}", _linear))
    _NORMALIZED_EASINGS.setdefault(f"easeout{_fam}", EASINGS.get(f"easeOut{_fam}", _linear))
    _NORMALIZED_EASINGS.setdefault(f"easeinout{_fam}", EASINGS.get(f"easeInOut{_fam}", _linear))
for _k, _v in EASING_ALIASES.items():
    _NORMALIZED_EASINGS.setdefault(_k.lower(), EASINGS.get(_v, _linear))


def resolve_easing(spec: Any) -> EasingFn:
    """把任意缓动规格解析成 ``fn(t)->eased``。

    支持:

    * 命名缓动: ``"easeOutCubic"`` / ``"easeout"`` / ``"out(back)"`` /
      ``"easeOutBack"`` (anime.js 与 CSS 两套命名都认);
    * cubic-bezier: ``[x1,y1,x2,y2]`` 或 ``"cubicBezier(x1,y1,x2,y2)"`` /
      ``"cubic-bezier(…)"``;
    * 已是可调用对象则原样返回;
    * 无法识别时**回落 linear** (fail-safe, 绝不抛异常)。
    """
    if callable(spec):
        return cast('EasingFn', spec)
    if isinstance(spec, (list, tuple)) and len(spec) >= 4:
        try:
            return cubic_bezier(float(spec[0]), float(spec[1]),
                                 float(spec[2]), float(spec[3]))
        except (TypeError, ValueError):
            return _linear
    s = str(spec or "").strip()
    if not s:
        return _linear
    low = s.lower()
    if "bezier" in low or low.split("(")[0] == "cubic":
        nums = _BEZIER_NUMS.findall(s)
        if len(nums) >= 4:
            return cubic_bezier(float(nums[0]), float(nums[1]),
                                float(nums[2]), float(nums[3]))
        return _linear
    # 归一: 去空格/括号, 全小写 → "out(back)" → "outback", "easeOutCubic" → "easeoutcubic"
    return _NORMALIZED_EASINGS.get(
        low.replace(" ", "").replace("(", "").replace(")", ""), _linear)


#: 解析 cubic-bezier 参数的数字 (带符号 / 小数)。
_BEZIER_NUMS = _RE.compile(r"[-+]?[0-9]*\.?[0-9]+")

_BEZIER_CACHE: Dict[Tuple[float, float, float, float], EasingFn] = {}


def cubic_bezier(x1: float, y1: float, x2: float, y2: float) -> EasingFn:
    """CSS ``cubic-bezier(x1,y1,x2,y2)`` → 缓动函数 (对标 anime.js cubicBezier)。

    二分求解 x 轴参数再取 y, 与浏览器实现一致 (24 次二分 ≈ 6e-8 精度)。
    结果按参数缓存, 同一曲线重复构建零成本。
    """
    key = (x1, y1, x2, y2)
    hit = _BEZIER_CACHE.get(key)
    if hit is not None:
        return hit

    def _bez(p1: float, p2: float, t: float) -> float:
        return 3.0 * (1.0 - t) ** 2 * t * p1 + 3.0 * (1.0 - t) * t * t * p2 + t ** 3

    def _solve_x(x: float) -> float:
        lo, hi = 0.0, 1.0
        for _ in range(24):
            mid = (lo + hi) / 2.0
            if _bez(x1, x2, mid) < x:
                lo = mid
            else:
                hi = mid
        return (lo + hi) / 2.0

    def _fn(t: float) -> float:
        tt = _clamp01(t)
        if tt <= 0.0:
            return 0.0
        if tt >= 1.0:
            return 1.0
        return _bez(y1, y2, _solve_x(tt))

    _BEZIER_CACHE[key] = _fn
    return _fn


def ease(t: float, name: Any = "linear") -> float:
    """按名应用缓动: ``ease(t, "easeOutBack")`` → 归一化后的 eased 值。"""
    return resolve_easing(name)(t)


# ---------------------------------------------------------------------------
# 数值 / 颜色插值
# ---------------------------------------------------------------------------

def interpolate(a: Any, b: Any, t: float, *, round_: int = 0) -> Any:
    """在 ``a`` 与 ``b`` 之间按 ``t``∈[0,1] 插值。

    数值 → 数值; 颜色字符串 (#hex / rgb() / CSS 名) → 颜色字符串;
    其它类型 t<0.5 取 ``a``, 否则取 ``b`` (anime.js 的类型感知插值语义)。
    ``round_`` 指定小数位 (0 = 整数, anime.js 的 ``round`` 参数)。
    """
    t = _clamp01(t)
    na, nb = _as_number(a), _as_number(b)
    if na is not None and nb is not None:
        v = na + (nb - na) * t
        if round_ > 0:
            v = round(v, round_)
        elif round_ == 0:
            v = int(round(v))
        return v
    ca, cb = parse_color(a), parse_color(b)
    if ca is not None and cb is not None:
        return interpolate_color(ca, cb, t)
    return a if t < 0.5 else b


def interpolate_keyframes(frames: Sequence[Any], t: float,
                          easing: Any = "linear") -> float:
    """关键帧插值 (对标 anime.js 的 keyframes)。

    两种形状都支持:

    * 带时间轴: ``[{"t":0.0,"v":0}, {"t":0.5,"v":100}, {"t":1.0,"v":0}]``;
    * 等距序列: ``[0, 100, 0]`` (anime.js 默认等距分布)。

    在相邻关键帧之间按 ``easing`` 插值; 空/单帧安全返回边界值。
    """
    if frames is None:
        return 0.0
    timed: List[Tuple[float, float]] = []
    for f in frames:
        if isinstance(f, dict):
            timed.append((_num(f.get("t"), 0.0), _num(f.get("v"), 0.0)))
    if timed:
        if len(timed) == 1:
            return timed[0][1]
        timed.sort(key=lambda kv: kv[0])
        tt = _clamp01(t)
        fn = resolve_easing(easing)
        for i in range(len(timed) - 1):
            t0, v0 = timed[i]
            t1, v1 = timed[i + 1]
            if t0 <= tt <= t1 and t1 > t0:
                return v0 + (v1 - v0) * fn((tt - t0) / (t1 - t0))
        return timed[-1][1]
    # 等距序列
    vals: List[float] = []
    for f in frames:
        nv = _as_number(f)
        if nv is not None:
            vals.append(nv)
    if not vals:
        return 0.0
    if len(vals) == 1:
        return vals[0]
    fn = resolve_easing(easing)
    tt = _clamp01(t)
    pos = tt * (len(vals) - 1)
    i = min(int(pos), len(vals) - 2)
    local = pos - i
    return vals[i] + (vals[i + 1] - vals[i]) * fn(local)


#: 供 :func:`keyframes` 复用的别名 (与渲染层旧签名兼容)。
keyframes = interpolate_keyframes


def _num(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return float(default)


def _as_number(v: Any) -> Optional[float]:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip().rstrip("%").strip()
        try:
            return float(s)
        except ValueError:
            return None
    return None


#: 少量常用 CSS 颜色名 (渲染层/前端对齐用, 不全量内联避免臃肿)。
_NAMED_COLORS: Dict[str, Tuple[int, int, int]] = {
    "black": (0, 0, 0), "white": (255, 255, 255),
    "red": (255, 0, 0), "green": (0, 128, 0), "blue": (0, 0, 255),
    "yellow": (255, 255, 0), "cyan": (0, 255, 255), "magenta": (255, 0, 255),
    "transparent": (0, 0, 0),
}


def parse_color(v: Any) -> Optional[Tuple[int, int, int]]:
    """解析颜色字符串 → ``(r,g,b)``; 支持 #rgb / #rrggbb / rgb() / rgba() / 名称。"""
    if isinstance(v, (list, tuple)) and len(v) >= 3:
        try:
            return (int(v[0]), int(v[1]), int(v[2]))
        except (TypeError, ValueError):
            return None
    if not isinstance(v, str):
        return None
    s = v.strip().lower()
    if s in _NAMED_COLORS:
        return _NAMED_COLORS[s]
    if s.startswith("#"):
        h = s[1:]
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        if len(h) == 6 and all(c in "0123456789abcdef" for c in h):
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
        return None
    m = _RE_RGB.match(s)
    if m:
        parts = m.group(1).split(",")
        out: List[int] = []
        for p in parts[:3]:
            pv = p.strip()
            try:
                out.append(max(0, min(255, int(round(float(pv))))))
            except ValueError:
                return None
        if len(out) == 3:
            return (out[0], out[1], out[2])
    return None


_RE_RGB = _RE.compile(r"rgba?\(\s*([^)]+)\)")


def format_rgb(rgb: Tuple[int, int, int], *, alpha: Optional[float] = None) -> str:
    """``(r,g,b)`` → CSS 颜色字符串 (带透明度时用 rgba)。"""
    r, g, b = (max(0, min(255, int(round(c)))) for c in rgb)
    if alpha is None:
        return f"#{r:02x}{g:02x}{b:02x}"
    return f"rgba({r},{g},{b},{max(0.0, min(1.0, float(alpha))):.3f})"


def interpolate_color(a: Any, b: Any, t: float, *,
                      alpha: Optional[float] = None) -> str:
    """两色按 ``t`` 插值 (输出 CSS 字符串)。非法颜色时回落 ``b``。"""
    ca, cb = parse_color(a), parse_color(b)
    if ca is None and cb is None:
        return str(b)
    ca = ca or (0, 0, 0)
    cb = cb or (0, 0, 0)
    t = _clamp01(t)
    return format_rgb(cast('Tuple[int, int, int]', (ca[0] + (cb[0] - ca[0]) * t,
                       ca[1] + (cb[1] - ca[1]) * t,
                       ca[2] + (cb[2] - ca[2]) * t)), alpha=alpha)


# ---------------------------------------------------------------------------
# stagger (错峰)
# ---------------------------------------------------------------------------


class Stagger:
    """一次 stagger 描述 (可复用为函数)。

    anime.js: ``anime.stagger(value, {start, first, from, to, reverse, grid,
    axis, ease, random})``。这里返回一个 ``(index, total) -> 延迟值`` 的函数。
    """

    def __init__(self, value: Any, *, start: float = 0.0, first: float = 0.0,
                 frm: str = "first", to: Optional[float] = None,
                 reverse: bool = False, grid: Optional[Sequence[int]] = None,
                 axis: str = "both", ease: Any = "linear", random: bool = False,
                 rng: Optional["_random.Random"] = None) -> None:
        self.value = value
        self.start = float(start)
        self.first = float(first)
        self.from_ = str(frm or "first").lower()
        self.to = float(to) if to is not None else None
        self.reverse = bool(reverse)
        self.axis = str(axis or "both")
        self.random = bool(random)
        self.rng = rng or _random.Random(0xC0FFEE)  # 确定性随机 (可复现)
        # grid 解析: [cols, rows] 或 [cols, rows, axis]
        self.grid: Optional[Tuple[int, int]] = None
        if grid is not None:
            g = list(grid)
            if len(g) >= 2:
                self.axis = str(g[2]) if len(g) >= 3 else self.axis
                self.grid = (max(1, int(g[0])), max(1, int(g[1])))
        # 随机顺序与缓动 (一次性固定, 保证 seek 确定性)
        self._order: Optional[List[int]] = None
        self._ease = resolve_easing(ease)

    # -- 距离/序号解析 -----------------------------------------------------
    def _axis_step(self, col: float, row: float, dist: float) -> float:
        """axis 过滤: 'x' 只用列, 'y' 只用行, 'both' 用总距离。"""
        if self.axis == "x":
            return col
        if self.axis == "y":
            return row
        return dist

    def delay(self, index: int, total: int) -> float:
        """第 ``index`` 个元素 (共 ``total`` 个) 的 stagger 延迟量 (秒)。

        anime.js 语义:

        * ``value`` 为**数值**时 = 每步增量, 延迟 = ``value * 距起点距离``;
        * ``value`` 为**可调用**时 = 该元素的直接延迟 (不再乘距离);
        * ``reverse=True`` 反射起点 (first↔last), 延迟恒为非负 (对齐 anime.js);
        * ``from`` 为 ``first``/``last``/``center`` 控制距起点距离。
        """
        if total <= 1:
            return 0.0
        index = max(0, min(total - 1, int(index)))
        per_item = self._value_at(index, total)
        # 可调用 value: 直接给出该元素延迟 (anime.js 的 (i, total) => delay 语义)
        if callable(self.value):
            delay_val = per_item
            if self.random:
                delay_val = self._randomized(delay_val, total)
            return max(0.0, delay_val)
        # 数值 value: 按「距起点距离 × 每步增量」计算
        frm = self.from_
        if self.reverse:
            # 反射起点 (first↔last, center 对称不变), 顺序颠倒但延迟仍为正
            if frm in ("first", "start"):
                frm = "last"
            elif frm in ("last", "end"):
                frm = "first"
        if self.grid is not None:
            cols, rows = self.grid
            idx = max(0, min(cols * rows - 1, index))
            col, row = float(idx % cols), float(idx // cols)
            if frm in ("last", "end"):
                dist = (cols - 1 - col) + (rows - 1 - row)
            elif frm == "center":
                dist = math.hypot(col - (cols - 1) / 2.0, row - (rows - 1) / 2.0)
            else:  # first / start (左上起)
                dist = col + row
            step = self._axis_step(col, row, dist)
        else:
            if frm in ("last", "end"):
                dist = (total - 1) - index
            elif frm == "center":
                mid = self.start if self.start else (total - 1) / 2.0
                dist = abs(index - mid)
            else:  # first / start
                dist = index - self.start
            step = dist
        distance = max(0.0, step)
        if self.random:
            # 确定性打散 (rng 固定种子, seek 可复现)
            distance = self._randomized(distance, total)
        elif self._ease is not _linear:
            # anime.js 的 stagger {ease}: 把距离按最大值归一后过缓动, 间距按曲线分布
            md = self._max_distance(total)
            if md > 0:
                distance = self._ease(distance / md) * md
        return per_item * distance

    def _max_distance(self, total: int) -> float:
        """当前 ``from``/grid 下「距起点距离」的最大值 (供 ease 归一化)。"""
        if self.grid is not None:
            cols, rows = self.grid
            if self.from_ in ("last", "end"):
                return float((cols - 1) + (rows - 1))
            if self.from_ == "center":
                return math.hypot((cols - 1) / 2.0, (rows - 1) / 2.0)
            return float((cols - 1) + (rows - 1))
        if self.from_ == "center":
            return max(0.0, (total - 1) / 2.0)
        return max(0.0, float(total - 1))

    def _randomized(self, distance: float, total: int) -> float:
        """随机错峰: 按固定种子打散距离 (可复现, 不引入运行期时钟)。"""
        seed_key = (self.value if isinstance(self.value, (int, float)) else 0, total)
        rng = _random.Random(hash(seed_key) & 0xFFFFFFFF)
        order = list(range(total))
        rng.shuffle(order)
        rank = order.index(min(range(total), key=lambda i: abs(i - distance)))
        return float(rank) / max(1, total - 1) * distance

    def _value_at(self, index: int, total: int) -> float:
        v = self.value
        if callable(v):
            try:
                return float(v(index, total))
            except (TypeError, ValueError):
                return 0.0
        return _num(v, 0.0)

    def __call__(self, index: int, total: Optional[int] = None) -> float:
        if total is None:
            total = 1
        return self.delay(index, int(total))


def stagger(value: Any = 0.0, *, start: float = 0.0, first: float = 0.0,
            frm: str = "first", to: Optional[float] = None, reverse: bool = False,
            grid: Optional[Sequence[int]] = None, axis: str = "both",
            ease: Any = "linear", random: bool = False,
            rng: Optional["_random.Random"] = None) -> Stagger:
    """构造 stagger (对标 anime.js ``anime.stagger()``)。

    ``value`` 是**每个步进单位**的延迟量; 返回对象可当函数用:
    ``stagger(0.05)(i, total)`` → 第 ``i`` 个元素的延迟。

    * ``from``: ``first`` / ``last`` / ``center`` / ``random``;
    * ``grid=[cols, rows]`` + ``axis="x"|"y"|"both"``: 二维网格错峰;
    * ``value`` 可写函数 ``(index, total) -> 步长`` (变步长波浪)。
    """
    return Stagger(value, start=start, first=first, frm=frm, to=to,
                   reverse=reverse, grid=grid, axis=axis, ease=ease,
                   random=random, rng=rng)


def stagger_delay(index: int, total: int, *, from_: str = "start",
                  each: float = 0.05) -> float:
    """一维错峰延迟 (渲染层旧签名, 保持语义不变)。"""
    return stagger(each, frm=_norm_from(from_)).delay(index, total)


def stagger_grid(index: int, cols: int, rows: int, *, from_: str = "start",
                 each: float = 0.05) -> float:
    """二维网格错峰 (渲染层旧签名, 保持语义不变)。"""
    return stagger(each, grid=[max(1, int(cols)), max(1, int(rows))],
                    frm=_norm_from(from_)).delay(index, max(1, cols * rows))


def _norm_from(from_: str) -> str:
    f = str(from_ or "start").lower()
    return {"start": "first", "end": "last", "last": "last"}.get(f, "center")


# ---------------------------------------------------------------------------
# Animation / Timeline (声明式序列, 可 seek)
# ---------------------------------------------------------------------------

class Animation:
    """一个声明式动画: ``animate(targets, params)`` 的返回值。

    与 anime.js 对齐的参数:

    * ``property`` + ``from``/``to`` (或 ``keyframes``): 被驱动的属性;
    * ``duration`` (秒, 渲染层时间基)、``delay`` (数字或 stagger 函数);
    * ``easing``; ``loop`` (``True``/次数); ``direction`` (normal/reverse/alternate);
    * ``round`` (取整), ``begin``/``update``/``complete`` 回调 (host 自决)。

    纯函数语义: ``value(time)`` / ``values(time)`` 可**任意 seek**, 无内部时钟。
    """

    def __init__(self, targets: Any = None, params: Optional[Dict[str, Any]] = None) -> None:
        p = dict(params or {})
        self.targets: List[Any] = []
        if isinstance(targets, (list, tuple)):
            self.targets = list(targets)
        elif targets is not None:
            self.targets = [targets]
        # 参数名兼容: anime.js 用 "easing"/"duration"/"delay"
        self.property: Optional[str] = p.get("property")
        self.duration: float = _num(p.get("duration"), 0.4)
        self.delay: Any = p.get("delay", 0.0)
        self.easing: Any = p.get("easing", "linear")
        self.loop: Any = p.get("loop", False)
        self.direction: str = str(p.get("direction", "normal")).lower()
        self.round: int = int(_num(p.get("round"), -1.0)) if "round" in p else -1
        self.begin: Optional[Callable[[Any], None]] = p.get("begin")
        self.update: Optional[Callable[[Any], None]] = p.get("update")
        self.complete: Optional[Callable[[Any], None]] = p.get("complete")
        self._keyframes: Optional[Sequence[Any]] = p.get("keyframes")
        # from/to: 支持标量, 或 dict 覆盖 per-target
        self._from = p.get("from")
        self._to = p.get("to")
        self.autoplay: bool = bool(p.get("autoplay", True))
        self.paused: bool = not self.autoplay
        self._reversed: bool = False
        if self.duration <= 0:
            self.duration = 0.1

    # -- 起止值解析 -------------------------------------------------------
    def _pair(self, index: int, bag: Any) -> Tuple[float, float]:
        a, b = self._from, self._to
        if isinstance(a, dict) or isinstance(b, dict):
            key = self.property or ""
            av = _as_number(a.get(key) if isinstance(a, dict) else a)
            bv = _as_number(b.get(key) if isinstance(b, dict) else b)
        else:
            av, bv = _as_number(a), _as_number(b)
        _ = bag, index
        return (0.0 if av is None else av), (1.0 if bv is None else bv)

    def _delay_for(self, index: int, total: int) -> float:
        d = self.delay
        if callable(d):
            try:
                return max(0.0, float(d(index, total)))
            except (TypeError, ValueError):
                return 0.0
        return max(0.0, _num(d, 0.0))

    def _loop_wrap(self, local: float) -> float:
        """把「延迟已扣除」的局部时间映射到单次播放进度 [0,1] (含 loop/direction)。

        * ``direction="normal"``: 前进 0→1, 播完停在 1;
        * ``direction="reverse"``: 后退 1→0, 播完停在 0 (未开始时也报 1);
        * ``direction="alternate"``: 奇偶次往返 (anime.js 语义, 需 loop 才往返);
        * ``loop`` 为 bool True 时**无限循环** (纯函数可确定采样, 无需内部时钟);
        * ``loop`` 为 int 时重复该次数后停在周期末 (按方向决定 0 或 1)。
        """
        d = self.duration
        if d <= 0:
            return 0.0
        infinite = self.loop is True
        k = 0
        if local <= 0.0:
            return 1.0 if self.direction == "reverse" else 0.0
        if not infinite:
            reps = 1
            if isinstance(self.loop, (int, float)) and not isinstance(self.loop, bool):
                reps = max(1, int(self.loop))
            if local >= d * reps:
                # 播完: 停在周期末 (按方向决定落在哪一端)
                if self.direction == "reverse":
                    return 0.0
                if self.direction == "alternate":
                    return 1.0 if (reps - 1) % 2 == 0 else 0.0
                return 1.0
            k = int(local // d)
        else:
            k = int(local // d)
        phase = (local - k * d) / d
        if self.direction == "reverse":
            phase = 1.0 - phase
        elif self.direction == "alternate":
            phase = phase if k % 2 == 0 else 1.0 - phase
        return max(0.0, min(1.0, phase))

    def value(self, time: float = 0.0, index: int = 0, total: int = 1) -> float:
        """在绝对时间 ``time`` 处第 ``index`` 个元素的属性值 (可任意 seek)。

        时间轴语义: ``delay`` 之前保持起始态; 之后按缓动推进;
        ``loop``/``direction`` 按 :meth:`_loop_wrap` 重复/往返。
        """
        delay = self._delay_for(index, total)
        phase = self._loop_wrap(max(0.0, time - delay))
        if self._keyframes is not None:
            return interpolate_keyframes(self._keyframes, phase, self.easing)
        a, b = self._pair(index, None)
        eased = resolve_easing(self.easing)(phase)
        v = a + (b - a) * eased
        if self.round >= 0:
            return round(v, self.round)
        return v

    def progress(self, time: float = 0.0, index: int = 0, total: int = 1) -> float:
        delay = self._delay_for(index, total)
        return self._loop_wrap(max(0.0, time - delay))

    def finished(self, total_duration: float) -> bool:
        return total_duration >= self.duration + self._delay_for(0, 1)

    def reverse(self) -> "Animation":
        self._reversed = not self._reversed
        self.direction = "reverse" if self._reversed else "normal"
        return self

    def pause(self) -> "Animation":
        self.paused = True
        return self

    def play(self) -> "Animation":
        self.paused = False
        return self


class Timeline:
    """声明式时间线: 多个 :class:`Animation` 的有序组合 (对标 ``anime.timeline()``)。

    ``tl.add(params, offset)`` —— ``offset`` 支持:

    * 绝对秒数;
    * ``"+0.2"`` / ``"-0.2"`` 相对游标;
    * ``"<"`` 相对上一个动画的开始;
    * ``None`` → 接在上一个动画**结束后** (anime.js 默认串联语义)。
    """

    def __init__(self, params: Optional[Dict[str, Any]] = None) -> None:
        p = dict(params or {})
        self.duration: float = _num(p.get("duration"), 0.0)
        self.loop: Any = p.get("loop", False)
        self.direction: str = str(p.get("direction", "normal")).lower()
        self.paused: bool = not bool(p.get("autoplay", True))
        self._items: List[Animation] = []
        self._offsets: List[float] = []

    def add(self, item: Any, offset: Any = None) -> "Timeline":
        if isinstance(item, Animation):
            anim = item
        elif isinstance(item, dict):
            anim = Animation(None, dict(item))
        else:
            raise TypeError("Timeline.add() 需要 Animation 或 params dict")
        start = self._resolve_offset(offset, anim)
        self._items.append(anim)
        self._offsets.append(start)
        return self

    def _resolve_offset(self, offset: Any, anim: Animation) -> float:
        """把 ``offset`` 解析成绝对起始秒 (animjs 游标语义)。

        * 数字 → 绝对秒;
        * ``"<"`` → 上一个动画的**开始**;
        * ``">"`` / ``None`` → 上一个动画的**结束** (默认串联);
        * ``"+0.5"`` / ``"-0.5"`` → 相对上一个动画的**结束** (游标)。
        """
        if not self._items:
            if offset is None or offset in ("<", ">"):
                return 0.0
            if isinstance(offset, str):
                try:
                    return max(0.0, float(offset.strip()))
                except ValueError:
                    return 0.0
            return max(0.0, float(offset))
        prev_start = self._offsets[-1]
        prev = self._items[-1]
        prev_end = prev_start + prev._delay_for(0, 1) + prev.duration
        if offset is None or offset == ">":
            return prev_end
        if offset == "<":
            return prev_start
        if isinstance(offset, str):
            try:
                num = float(offset.strip())
            except ValueError:
                return 0.0
            return max(0.0, prev_end + num)
        return max(0.0, float(offset))

    @property
    def duration_total(self) -> float:
        """时间线总长 (末段结束时刻)。"""
        end = 0.0
        for anim, off in zip(self._items, self._offsets):
            end = max(end, off + anim._delay_for(0, 1) + anim.duration)
        return end

    def progress(self, time: float = 0.0) -> float:
        d = self.duration_total
        if d <= 0:
            return 0.0
        return max(0.0, min(1.0, time / d))

    def values(self, time: float = 0.0) -> List[float]:
        """时间线在 ``time`` 处各动画的当前值 (逐元素, 便于渲染/调试)。

        各动画按其**挂载偏移**取局部时间 ``time - offset`` (偏移前保持起始态)。
        """
        return [a.value(time - off, 0, 1) for a, off in zip(self._items, self._offsets)]

    def seek(self, time: float) -> List[float]:
        return self.values(time)

    def pause(self) -> "Timeline":
        self.paused = True
        return self

    def play(self) -> "Timeline":
        self.paused = False
        return self


def animate(targets: Any = None, params: Optional[Dict[str, Any]] = None) -> Animation:
    """``animate(targets, params)`` → :class:`Animation` (对标 anime.js ``animate()``)。"""
    return Animation(targets, params)


def timeline(params: Optional[Dict[str, Any]] = None) -> Timeline:
    """``timeline(params)`` → :class:`Timeline` (对标 anime.js ``timeline()``)。"""
    return Timeline(params)


def sample(anim: Union[Animation, Timeline], times: Sequence[float]) -> List[Any]:
    """把动画在给定时刻序列上采样 (编辑器预览 / 生成关键帧)。

    单个 :class:`Animation` → 每时刻一个标量值; :class:`Timeline` → 每时刻
    各子动画值的列表 (保持与 ``values()`` 形状一致)。
    """
    if isinstance(anim, Timeline):
        return [anim.values(t) for t in times]
    return [anim.value(t, 0, 1) for t in times]


def to_keyframes(anim: Union[Animation, Timeline], samples: int = 32,
                 index: int = 0) -> List[Dict[str, float]]:
    """把动画离散成归一化 keyframes 列表, 供渲染层 ``props.keyframes`` 直接消费。

    输出 ``t`` 恒在 [0,1] (渲染层关键帧归一化约定); 采样域取对象自身时长
    (``Animation.duration`` / ``Timeline.duration_total``), 因此任意时长都能
    覆盖完整生命周期。这是「编辑器时间线 → 渲染器」的桥: 先声明 anime 式动画,
    再由 :func:`code_anim_render` 按这些关键帧逐帧插值 (引擎与渲染共享同一数学)。

    ``index`` 用于 :class:`Timeline`: 取第 ``index`` 个子动画的值序列。
    """
    n = max(2, int(samples))
    span = anim.duration if isinstance(anim, Animation) else anim.duration_total
    out: List[Dict[str, float]] = []
    for i in range(n):
        t = i / (n - 1)
        if isinstance(anim, Animation):
            v = anim.value(t * span, index, max(1, len(anim.targets)))
        else:
            vals = anim.values(t * span)
            v = vals[index] if 0 <= index < len(vals) else (vals[0] if vals else 0.0)
        out.append({"t": round(t, 6), "v": float(v)})
    return out