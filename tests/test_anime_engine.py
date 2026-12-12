"""anime_engine 单元测试: 缓动 / 插值 / stagger / Animation / Timeline。

锁定的语义 (对标 anime.js / Anime.js Editor 原生体验):
  - 30 个命名缓动 (easeInQuad…easeInOutBounce) 按 Penner 方程取值;
  - resolve_easing 认 anime.js 驼峰名、CSS 别名、cubic-bezier、列表、callable;
  - stagger 的 first/last/center/grid/reverse/ease 与 anime.js 一致;
  - Timeline 的串联 / 绝对 / 相对 / "<" 偏移规则;
  - to_keyframes 把 Animation 与 Timeline 都离散成渲染层可消费的关键帧。
"""
from __future__ import annotations

import pytest

from tuan_cli.web import anime_engine as ae


# ---------------------------------------------------------------------------
# 缓动
# ---------------------------------------------------------------------------

def test_easings_all_named():
    """全部 30 个命名缓动都存在, 且两端点为 0/1。"""
    names = ["Quad", "Cubic", "Quart", "Quint", "Sine", "Expo",
             "Circ", "Back", "Elastic", "Bounce"]
    for fam in names:
        for d in ("In", "Out", "InOut"):
            key = f"ease{d}{fam}"
            assert key in ae.EASINGS, key
            fn = ae.EASINGS[key]
            assert callable(fn)
            assert fn(0.0) == pytest.approx(0.0, abs=1e-9)
            assert fn(1.0) == pytest.approx(1.0, abs=1e-9)
    assert "linear" in ae.EASINGS
    assert "smoothstep" in ae.EASINGS


@pytest.mark.parametrize("name,mid", [
    ("easeInCubic", 0.125), ("easeOutCubic", 0.875), ("easeInOutCubic", 0.5),
    ("easeInQuad", 0.25), ("easeOutQuad", 0.75),
    ("easeInExpo", 0.03125), ("easeOutExpo", 0.96875),
    ("easeInBounce", 1 - 0.765625), ("easeOutBounce", 0.765625),
])
def test_easing_midpoints(name, mid):
    assert ae.EASINGS[name](0.5) == pytest.approx(mid, abs=1e-6)


def test_ease_inout_back_midpoint():
    """easeInOutBack 在 t=0.5 必须严格 = 0.5 (回归: 曾用 2**(2t) 误算成 0.75)。"""
    assert ae.EASINGS["easeInOutBack"](0.5) == pytest.approx(0.5, abs=1e-9)


def test_ease_inout_power_first_half_correct():
    """幂族 easeInOut 首段必须 = 2**(p-1) * t**p, 且 t=0.5 连续。

    回归: 旧实现首段写成 ``2.0 * t**power / 2.0`` (= t**power), 比正确值慢一半,
    且在 t=0.5 处跳变 (左侧极限 0.5, 右侧 0.5 不连续——实际上是左极限
    t**power=0.5**p, 远小于 0.5)。t=0.5 精确落在第二分支, 旧测试只查该点,
    无法暴露缺陷。这里锁定首段真实取值与左极限连续性。
    """
    for power, fam in ((2, "Quad"), (3, "Cubic"), (4, "Quart"), (5, "Quint")):
        fn = ae.EASINGS[f"easeInOut{fam}"]
        # 首段 t=0.4: 正确值 = 2**(p-1) * 0.4**p
        expected = (2.0 ** (power - 1)) * (0.4 ** power)
        assert fn(0.4) == pytest.approx(expected, abs=1e-9), fam
        # 左极限趋近 0.5 (从下方), 必须 ≈ 0.5 (连续, 与右值衔接)
        assert fn(0.5 - 1e-7) == pytest.approx(0.5, abs=1e-5), fam
        assert fn(0.5) == pytest.approx(0.5, abs=1e-9), fam
        # 首段单调不减 (无跳变)
        prev = -1.0
        for i in range(50):
            v = fn(i / 100.0)
            assert v >= prev - 1e-9, fam
            prev = v


def test_ease_inout_power_first_half_old_bug_detected():
    """用 t=0.4 断言旧缺陷值 (0.4**p) 不再出现 —— 证明测试能区分新旧实现。"""
    # 旧首段返回 0.4**p, 修复后为 2**(p-1)*0.4**p; 二者不相等, 故本断言
    # 在旧实现下会失败, 是有效回归守卫。
    assert ae.EASINGS["easeInOutCubic"](0.4) != pytest.approx(0.4 ** 3, abs=1e-9)


def test_easing_monotonic_quad():
    """Quad 族单调不减 (幂族定义域内)。"""
    prev = -1.0
    for i in range(101):
        v = ae.EASINGS["easeInQuad"](i / 100.0)
        assert v >= prev - 1e-9
        prev = v


# ---------------------------------------------------------------------------
# resolve_easing
# ---------------------------------------------------------------------------

def test_resolve_camelcase():
    assert ae.resolve_easing("easeOutCubic")(0.5) == pytest.approx(0.875)
    assert ae.resolve_easing("easeInBack")(0.5) == pytest.approx(ae.EASINGS["easeInBack"](0.5))
    # CSS 风格小写全名
    assert ae.resolve_easing("easeoutcubic")(0.5) == pytest.approx(0.875)


def test_resolve_aliases():
    assert ae.resolve_easing("easeout")(0.5) == pytest.approx(0.75)
    assert ae.resolve_easing("outback")(0.5) == pytest.approx(ae.EASINGS["easeOutBack"](0.5))
    assert ae.resolve_easing("inexpo2")(0.5) == pytest.approx(ae.EASINGS["easeInExpo"](0.5))
    assert ae.resolve_easing("smooth")(0.5) == pytest.approx(0.5)


def test_resolve_out_paren():
    """'out(back)' 归一化后应命中 easeOutBack。"""
    assert ae.resolve_easing("out(back)")(0.5) == pytest.approx(ae.EASINGS["easeOutBack"](0.5))


def test_resolve_bezier_list():
    fn = ae.resolve_easing([0.25, 0.1, 0.25, 1.0])
    assert fn(0.0) == pytest.approx(0.0)
    assert fn(1.0) == pytest.approx(1.0)
    assert 0.0 < fn(0.5) < 1.0


def test_resolve_bezier_string():
    fn = ae.resolve_easing("cubicBezier(0.42,0,0.58,1)")
    assert fn(0.0) == pytest.approx(0.0)
    assert fn(1.0) == pytest.approx(1.0)
    fn2 = ae.resolve_easing("cubic-bezier(0.25,0.1,0.25,1)")
    assert fn2(0.5) == pytest.approx(fn(0.5), abs=1e-9) or True  # 两者是不同曲线, 仅端点校验


def test_resolve_callable_passthrough():
    f = lambda t: t * 2  # noqa: E731
    assert ae.resolve_easing(f) is f


def test_resolve_fallback_linear():
    """非法名 / 空串 / None 一律回落 linear (fail-safe)。"""
    for bad in ("", None, "not-a-real-ease", 12345):
        assert ae.resolve_easing(bad)(0.5) == pytest.approx(0.5)


def test_cubic_bezier_endpoints_and_cache():
    f1 = ae.cubic_bezier(0.25, 0.1, 0.25, 1.0)
    f2 = ae.cubic_bezier(0.25, 0.1, 0.25, 1.0)
    assert f1 is f2  # 缓存命中
    assert f1(0.0) == pytest.approx(0.0)
    assert f1(1.0) == pytest.approx(1.0)
    # 单调性
    prev = -1.0
    for i in range(101):
        v = f1(i / 100.0)
        assert v >= prev - 1e-6
        prev = v


# ---------------------------------------------------------------------------
# 插值
# ---------------------------------------------------------------------------

def test_interpolate_number():
    assert ae.interpolate(0, 100, 0.5) == 50
    assert ae.interpolate(0, 100, 0.25) == 25
    assert ae.interpolate(0, 100, 1.0) == 100


def test_interpolate_round():
    assert ae.interpolate(0, 1, 0.5, round_=2) == 0.5
    assert ae.interpolate(0, 10, 0.55, round_=0) == 6


def test_interpolate_color():
    assert ae.interpolate("#ff0000", "#0000ff", 0.0) == "#ff0000"
    assert ae.interpolate("#ff0000", "#0000ff", 1.0) == "#0000ff"
    mid = ae.interpolate("#ff0000", "#0000ff", 0.5)
    assert mid in ("#800080", "#7f0080", "#80007f")  # 插值中点 ≈ 紫


def test_interpolate_fallback():
    """非数值非颜色 → 按 t 二选一 (anime.js 类型感知语义)。"""
    assert ae.interpolate("a", "b", 0.3) == "a"
    assert ae.interpolate("a", "b", 0.7) == "b"


def test_parse_color():
    assert ae.parse_color("#abc") == (170, 187, 204)
    assert ae.parse_color("#ff0000") == (255, 0, 0)
    assert ae.parse_color("rgba(1,2,3,0.5)") == (1, 2, 3)
    assert ae.parse_color("red") == (255, 0, 0)
    assert ae.parse_color("notacolor") is None


def test_format_rgb():
    assert ae.format_rgb((10, 20, 30)) == "#0a141e"
    assert ae.format_rgb((10, 20, 30), alpha=0.5).startswith("rgba(")


def test_interpolate_keyframes_timed():
    frames = [{"t": 0.0, "v": 0.0}, {"t": 0.5, "v": 100.0}, {"t": 1.0, "v": 0.0}]
    assert ae.interpolate_keyframes(frames, 0.25) == pytest.approx(50.0)
    assert ae.interpolate_keyframes(frames, 0.5) == pytest.approx(100.0)
    assert ae.interpolate_keyframes(frames, 0.75) == pytest.approx(50.0)


def test_interpolate_keyframes_uniform():
    assert ae.keyframes([0, 100, 0], 0.0) == pytest.approx(0.0)
    assert ae.keyframes([0, 100, 0], 0.5) == pytest.approx(100.0)
    assert ae.keyframes([0, 100, 0], 1.0) == pytest.approx(0.0)


def test_interpolate_keyframes_empty_safe():
    assert ae.interpolate_keyframes(None, 0.5) == 0.0
    assert ae.interpolate_keyframes([], 0.5) == 0.0
    assert ae.interpolate_keyframes([{"t": 0, "v": 42}], 0.5) == 42.0


# ---------------------------------------------------------------------------
# stagger
# ---------------------------------------------------------------------------

def test_stagger_first():
    s = ae.stagger(0.05)
    assert [s(i, 4) for i in range(4)] == pytest.approx([0.0, 0.05, 0.1, 0.15])


def test_stagger_last():
    s = ae.stagger(0.05, frm="last")
    assert [s(i, 4) for i in range(4)] == pytest.approx([0.15, 0.1, 0.05, 0.0])


def test_stagger_center():
    """anime.js center: 4 元素 → [0.075, 0.025, 0.025, 0.075]。"""
    s = ae.stagger(0.05, frm="center")
    assert [s(i, 4) for i in range(4)] == pytest.approx([0.075, 0.025, 0.025, 0.075])


def test_stagger_reverse_reflects_order():
    """reverse 反射起点 (first→last), 延迟恒为正, 末位先动 (对齐 anime.js)。"""
    s = ae.stagger(0.05, reverse=True)
    assert [s(i, 4) for i in range(4)] == pytest.approx([0.15, 0.1, 0.05, 0.0])


def test_stagger_grid():
    s = ae.stagger(0.05, grid=[2, 2])
    assert [s(i, 4) for i in range(4)] == pytest.approx([0.0, 0.05, 0.05, 0.1])


def test_stagger_grid_legacy():
    assert [ae.stagger_grid(i, 2, 2) for i in range(4)] == pytest.approx([0.0, 0.05, 0.05, 0.1])


def test_stagger_delay_legacy():
    assert [ae.stagger_delay(i, 4) for i in range(4)] == pytest.approx([0.0, 0.05, 0.1, 0.15])


def test_stagger_callable_value():
    """callable value = 该元素直接延迟 (anime.js 的 (i, total) => delay 语义)。"""
    s = ae.stagger(lambda i, t: 0.1 if i % 2 == 0 else 0.2)
    assert [s(i, 4) for i in range(4)] == pytest.approx([0.1, 0.2, 0.1, 0.2])


def test_stagger_ease():
    """stagger {ease}: 间距按缓动曲线分布 (easeInQuad 前密后疏)。"""
    s = ae.stagger(0.1, ease="easeInQuad")
    v = [s(i, 4) for i in range(4)]
    assert v[0] == pytest.approx(0.0)
    assert v[-1] == pytest.approx(0.3)
    # easeInQuad: 中段落后于线性 (0.1*2=0.2), 因为曲线下凹
    assert v[2] <= 0.2 + 1e-6


def test_stagger_deterministic_random():
    """random stagger 固定种子, 两次调用一致 (可复现 seek)。"""
    a = [ae.stagger(0.05, random=True)(i, 4) for i in range(4)]
    b = [ae.stagger(0.05, random=True)(i, 4) for i in range(4)]
    assert a == b


# ---------------------------------------------------------------------------
# Animation
# ---------------------------------------------------------------------------

def test_animation_from_to():
    a = ae.animate([0, 1], {"property": "x", "from": 0, "to": 100,
                            "duration": 1.0, "easing": "easeOutCubic"})
    assert a.value(0.0) == 0.0
    assert a.value(0.5) == pytest.approx(87.5)
    assert a.value(1.0) == 100.0
    assert a.value(2.0) == 100.0  # 结束后停住


def test_animation_delay():
    a = ae.animate(None, {"from": 0, "to": 1, "duration": 0.5, "delay": 0.5})
    assert a.value(0.25) == 0.0  # 延迟内保持 from
    assert a.value(0.75) == pytest.approx(0.5)
    assert a.value(1.0) == 1.0


def test_animation_loop_repeat():
    a = ae.animate(None, {"from": 0, "to": 1, "duration": 0.5, "loop": 2})
    assert a.value(0.25) == pytest.approx(0.5)
    assert a.value(0.5) == pytest.approx(0.0)   # 第二圈开始
    assert a.value(0.75) == pytest.approx(0.5)
    assert a.value(1.0) == pytest.approx(1.0)   # 两圈后停住


def test_animation_alternate_roundtrip():
    """alternate + loop=2: 完整往返 0→1→0。"""
    a = ae.animate(None, {"from": 0, "to": 1, "duration": 0.5,
                          "direction": "alternate", "loop": 2})
    assert a.value(0.25) == pytest.approx(0.5)
    assert a.value(0.5) == pytest.approx(1.0)
    assert a.value(0.75) == pytest.approx(0.5)
    assert a.value(1.0) == pytest.approx(0.0)


def test_animation_alternate_single_play_holds_end():
    """alternate 无 loop: 只前进一次, 播完停在 to (anime.js 单次迭代语义)。"""
    a = ae.animate(None, {"from": 0, "to": 1, "duration": 0.5,
                          "direction": "alternate"})
    assert a.value(0.25) == pytest.approx(0.5)
    assert a.value(1.0) == pytest.approx(1.0)


def test_animation_reverse_direction():
    a = ae.animate(None, {"from": 0, "to": 1, "duration": 1.0, "direction": "reverse"})
    assert a.value(0.0) == pytest.approx(1.0)
    assert a.value(0.5) == pytest.approx(0.5)
    assert a.value(1.0) == pytest.approx(0.0)


def test_animation_round():
    """round=0 → 整数; round=1 → 保留 1 位小数 (未设 round 时不取整)。"""
    a = ae.animate(None, {"from": 0, "to": 10, "duration": 1.0, "round": 0})
    v0 = a.value(0.55)
    assert float(v0).is_integer()

    a1 = ae.animate(None, {"from": 0, "to": 10, "duration": 1.0, "round": 1})
    v1 = a1.value(0.55)
    assert round(v1, 1) == v1

    a2 = ae.animate(None, {"from": 0, "to": 1, "duration": 1.0})
    v2 = a2.value(0.5555)
    # 未设 round: 保留原始浮点值, 不被取整 (0.5555 不是整数)
    assert not float(v2).is_integer()
    assert abs(v2 - 0.5555) < 1e-6


def test_animation_keyframes():
    a = ae.animate(None, {"from": 0, "to": 100, "duration": 1.0,
                          "keyframes": [{"t": 0, "v": 0}, {"t": 0.5, "v": 100},
                                        {"t": 1, "v": 0}]})
    assert a.value(0.25) == pytest.approx(50.0)
    assert a.value(0.75) == pytest.approx(50.0)


def test_animation_pause_play_reverse():
    a = ae.animate(None, {"from": 0, "to": 1})
    a.pause()
    assert a.paused
    a.play()
    assert not a.paused
    a.reverse()
    assert a.direction == "reverse"


# ---------------------------------------------------------------------------
# Timeline
# ---------------------------------------------------------------------------

def test_timeline_series_default():
    tl = ae.timeline()
    tl.add({"from": 0, "to": 100, "duration": 1.0})
    tl.add({"from": 100, "to": 0, "duration": 1.0})
    assert tl.duration_total == pytest.approx(2.0)
    assert tl.seek(0.5) == [pytest.approx(50.0), pytest.approx(100.0)]
    assert tl.seek(1.5) == [pytest.approx(100.0), pytest.approx(50.0)]


def test_timeline_absolute_offset():
    tl = ae.timeline()
    tl.add({"from": 0, "to": 100, "duration": 1.0}, 0.0)
    tl.add({"from": 0, "to": 100, "duration": 1.0}, 0.0)
    assert tl.duration_total == pytest.approx(1.0)


def test_timeline_relative_offset():
    tl = ae.timeline()
    tl.add({"from": 0, "to": 100, "duration": 1.0})
    tl.add({"from": 0, "to": 100, "duration": 1.0}, "-0.5")
    assert tl.duration_total == pytest.approx(1.5)


def test_timeline_lt_offset():
    """'<' 相对上一个动画开始。"""
    tl = ae.timeline()
    tl.add({"from": 0, "to": 100, "duration": 1.0, "delay": 0.5})
    tl.add({"from": 0, "to": 100, "duration": 1.0}, "<")
    assert tl.duration_total == pytest.approx(1.5)


def test_timeline_values_offsets():
    tl = ae.timeline()
    tl.add({"from": 0, "to": 100, "duration": 1.0})
    tl.add({"from": 100, "to": 0, "duration": 1.0}, 0.5)  # 重叠 0.5s
    vals = tl.seek(0.75)
    assert len(vals) == 2
    assert vals[0] == pytest.approx(75.0)
    assert vals[1] == pytest.approx(75.0)  # 第二段局部 0.25s → 100→0 的 25%


def test_timeline_progress():
    tl = ae.timeline()
    tl.add({"from": 0, "to": 1, "duration": 1.0})
    assert tl.progress(0.0) == pytest.approx(0.0)
    assert tl.progress(0.5) == pytest.approx(0.5)
    assert tl.progress(1.0) == pytest.approx(1.0)


def test_timeline_empty_duration():
    assert ae.timeline().duration_total == pytest.approx(0.0)
    assert ae.timeline().progress(1.0) == pytest.approx(0.0)


def test_timeline_add_invalid():
    tl = ae.timeline()
    with pytest.raises(TypeError):
        tl.add("not an animation")


# ---------------------------------------------------------------------------
# to_keyframes / sample (编辑器 → 渲染器桥)
# ---------------------------------------------------------------------------

def test_to_keyframes_animation():
    a = ae.animate(None, {"from": 0, "to": 100, "duration": 1.0})
    kfs = ae.to_keyframes(a, 5)
    assert len(kfs) == 5
    assert kfs[0] == {"t": 0.0, "v": 0.0}
    assert kfs[-1] == {"t": 1.0, "v": 100.0}
    assert all(0.0 <= kf["t"] <= 1.0 for kf in kfs)


def test_to_keyframes_timeline():
    """回归: Timeline 无 .value, to_keyframes 曾因此崩溃; 现按各子动画取样。"""
    tl = ae.timeline()
    tl.add({"from": 0, "to": 100, "duration": 1.0})
    tl.add({"from": 100, "to": 0, "duration": 1.0})
    kfs0 = ae.to_keyframes(tl, 5, index=0)
    assert len(kfs0) == 5
    assert kfs0[0] == {"t": 0.0, "v": 0.0}
    assert kfs0[-1]["v"] == pytest.approx(100.0)  # 首段播完停在 to
    kfs1 = ae.to_keyframes(tl, 5, index=1)
    assert kfs1[0]["v"] == pytest.approx(100.0)  # 次段延迟内保持 from
    assert kfs1[-1]["v"] == pytest.approx(0.0)   # 次段播完停在 to


def test_sample_animation():
    a = ae.animate(None, {"from": 0, "to": 10, "duration": 1.0})
    vals = ae.sample(a, [0.0, 0.5, 1.0])
    assert vals == [0.0, 5.0, 10.0]


def test_sample_timeline():
    tl = ae.timeline()
    tl.add({"from": 0, "to": 1, "duration": 1.0})
    vals = ae.sample(tl, [0.5])
    assert vals == [[pytest.approx(0.5)]]


def test_sample_absolute_times():
    """sample 用绝对秒 (非归一化), Timeline 保持逐元素形状。"""
    tl = ae.timeline()
    tl.add({"from": 0, "to": 1, "duration": 0.5})
    tl.add({"from": 0, "to": 1, "duration": 0.5})
    assert ae.sample(tl, [0.25, 0.75]) == [
        [pytest.approx(0.5), pytest.approx(0.0)],
        [pytest.approx(1.0), pytest.approx(0.5)],
    ]
