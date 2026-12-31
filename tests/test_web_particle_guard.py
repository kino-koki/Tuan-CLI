# -*- coding: utf-8 -*-
"""Web 工作台 · TUAN 原版粒子守护层 v6 守护。

核对原版粒子算法逐字未动、画布-容器不变量、ResizeObserver 重算、
注入链与保留项。静态契约核对, 不依赖浏览器。
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.web._frontend_particle_guard import (  # noqa: E402
    PARTICLE_GUARD_CSS, PARTICLE_GUARD_JS, PARTICLE_GUARD_MARK, apply_particle_guard,
)
from tuan_cli.web._frontend_layout_motion import LAYOUT_MOTION_CSS  # noqa: E402
from tuan_cli.web._frontend_preview import PREVIEW_FRONTEND_HTML  # noqa: E402
from tuan_cli.web.frontend import (  # noqa: E402
    DESKTOP_FRONTEND_HTML, FRONTEND_HTML, PHONE_FRONTEND_HTML,
)

H = DESKTOP_FRONTEND_HTML
C, J = PARTICLE_GUARD_CSS, PARTICLE_GUARD_JS


def _bare_scripts(html: str) -> list[str]:
    return re.findall(r"<script>(.*?)</script>", html, re.S)


def _particle_algorithm(html: str) -> str:
    """取出原版粒子算法全文(从注释头到 startParticles 调用), 用于逐字比对。"""
    a = html.find('TUAN 呼吸粒子 —— 移植自')
    b = html.find('/* --- 键盘与极端视口生存 --- */')
    return html[a:b] if a >= 0 and b > a else ''


# ---------------------------------------------------------------- 注入链
class TestV6InjectionChain:
    def test_six_layers_injected_once_and_idempotent(self):
        for mark in ('data-tm="iteration"', 'data-tm2="iteration"',
                     'data-tm3="layout-motion"', 'data-tm4="motion-depth"',
                     'data-tm5="choreography"', PARTICLE_GUARD_MARK):
            assert mark in H, mark
        assert H.count('<style ' + PARTICLE_GUARD_MARK + '>') == 1
        assert H.count('<script ' + PARTICLE_GUARD_MARK + '>') == 1
        assert apply_particle_guard(H) == H
        assert FRONTEND_HTML == DESKTOP_FRONTEND_HTML

    def test_cua_panel_remains_last_bare_script(self):
        assert "tuanCuaFab" in H[H.rfind("<script>"):]
        assert len(_bare_scripts(H)) == len(_bare_scripts(PREVIEW_FRONTEND_HTML)) + 1

    def test_phone_page_untouched(self):
        assert PARTICLE_GUARD_MARK not in PHONE_FRONTEND_HTML

    def test_order_v1_to_v6_then_cua(self):
        marks = [H.find('<style ' + m + '>') for m in (
            'data-tm="iteration"', 'data-tm2="iteration"',
            'data-tm3="layout-motion"', 'data-tm4="motion-depth"',
            'data-tm5="choreography"', PARTICLE_GUARD_MARK)]
        assert all(x > 0 for x in marks)
        assert marks == sorted(marks)
        assert marks[-1] < H.find("</head>") < H.rfind('<script>')


# ---------------------------------------------------------------- 原版算法
class TestV6OriginalAlgorithmUntouched:
    def test_particle_algorithm_is_byte_identical(self):
        a, b = _particle_algorithm(PREVIEW_FRONTEND_HTML), _particle_algorithm(H)
        assert a and b
        assert a == b, '原版粒子算法被改动'

    def test_upstream_constants_present(self):
        a = _particle_algorithm(H)
        for token in ('function buildParticleTargets', 'var S=760,SH=240',
                      'var fs=Math.min(92,S/7.6)', 'var targets=[],step=3',
                      'if(data[(y*S+x)*4+3]>110)', 'var scaleX=W/S,scaleY=H/SH',
                      'function startParticles()', 'function frame()',
                      ',MR=140;', ',TR=96;', "while(trail.length&&tn-trail[0].t>260)",
                      'p.vx*=.88;p.vy*=.88', "var alpha=.55+Math.sin(t*p.sp+p.ph)*.21",
                      'var isBrand=(i%9===0)', 'function resizeParticles()',
                      'function stopParticles()', "window.addEventListener('touchmove'",
                      'startParticles();'):
            assert token in a, token

    def test_original_theme_colors_present(self):
        a = _particle_algorithm(H)
        assert "var base=dark?'243,240,226':'35,36,27'" in a
        assert "var brand=dark?'169,185,138':'95,107,67'" in a
        assert '旧版字标柔光已删除' in a     # v18「只有粒子」, 背后不铺光晕
        assert '.ambient' not in C and '.flux' not in C

    def test_no_dsh_whale_or_atlas(self):
        for bad in ('attachPixelWhale', 'breach-atlas', 'createCodeFill',
                    'PixelWhale', 'rippleDurationMs'):
            assert bad not in C and bad not in J, bad


# ---------------------------------------------------------------- 根因修复
class TestV6RootCause:
    def test_v3_no_longer_squeezes_welcome(self):
        """v3 的 360px 卡宽曾把 #welcome 压窄, 使 clearRect 只清半张位图。"""
        assert 'html[data-tm3-layout="1"] #welcome{width:' not in LAYOUT_MOTION_CSS
        assert '不套到 #welcome' in LAYOUT_MOTION_CSS

    def test_guard_locks_full_width_welcome(self):
        assert 'html[data-tm6="particle-guard"] #welcome{width:100%}' in C
        assert 'html[data-tm6="particle-guard"] #tuan-canvas{' in C
        for token in ('position:absolute;inset:0;width:100%;height:100%;display:block',
                      'pointer-events:none;z-index:1',
                      'filter:contrast(1.12) saturate(1.06)'):
            assert token in C, token

    def test_invariant_is_bitmap_equals_container_times_dpr(self):
        for token in ("var ew=Math.round(cw*dpr), eh=Math.round(ch*dpr)",
                      "ratioOk:!applicable || (Math.abs(bw-ew)<=1 && Math.abs(bh-eh)<=1)",
                      'clearRectCoversBitmap', "clearRect 口径"):
            assert token in J or token in PARTICLE_GUARD_JS, token

    def test_repair_dispatches_existing_resize_handler(self):
        """不接管算法, 只派发主 IIFE 已监听的 window.resize。"""
        assert "window.dispatchEvent(new Event('resize'))" in J
        assert 'function repair()' in J and 'G.repair=repair' in J
        assert 'function buildParticleTargets' not in J
        assert 'requestAnimationFrame(frame)' not in J

    def test_resize_observer_on_welcome(self):
        assert "new ResizeObserver(schedule)" in J
        assert "ro.observe(w)" in J
        assert "ResizeObserver:#welcome" in J
        assert 'fallback:window.resize' in J
        assert 'var pending=0' in J

    def test_static_fallback_not_misreported(self):
        for token in ('var applicable=!staticFallback && !reduce.matches',
                      '画布适用 ', '不适用', '静态字标降级'):
            assert token in J, token


# ---------------------------------------------------------------- 控制台与诊断
class TestV6LabAndDiagnostics:
    def test_appends_to_v3_lab_without_new_overlay(self):
        for token in ("var lab=$('.tm3-lab-body')", 'tm6-guard-group',
                      'tm6-guard-readout', 'lab:particle-guard', '重算'):
            assert token in J, token

    def test_readout_fields(self):
        for token in ('容器 ', '位图 ', 'DPR ', '核对 ', '重算 ',
                      'function refresh()', 'G.refresh=refresh'):
            assert token in J, token

    def test_visibility_and_reduced_motion_hooks(self):
        for token in ("visibilitychange", "reduce.addEventListener('change',schedule)",
                      "visibility+reduced-motion"):
            assert token in J, token

    def test_diagnostics_opt_in(self):
        assert 'G.diagnose' in J and 'G.trace' in J
        assert 'checks:0, repairs:0' in J

    def test_constants_object(self):
        assert "target:'TUAN 原版 buildParticleTargets / startParticles'" in J


# ---------------------------------------------------------------- 保留项
class TestV6PreservedAssets:
    def test_design_token_blocks_unchanged(self):
        def blocks(html):
            root = re.search(r":root\{(.*?)\n\}", html, re.S)
            dark = re.search(r'html\[data-scheme="dark"\]\{\n(.*?)\n\}', html, re.S)
            return (root.group(0) if root else None, dark.group(0) if dark else None)
        assert blocks(H) == blocks(PREVIEW_FRONTEND_HTML)
        assert H.count(":root{") == 7

    def test_logo_base64_unchanged(self):
        pat = re.compile(r"--tuan-logo(?:-raw)?:url\(data:image/png;base64,[A-Za-z0-9+/=]+\)")
        assert pat.findall(PREVIEW_FRONTEND_HTML) == pat.findall(H)

    def test_all_layers_intact(self):
        for token in ("__TUAN_ITERATION__", "__TUAN_ITERATION_V2__",
                      "__TUAN_LAYOUT_MOTION__", "__TUAN_MOTION_DEPTH__",
                      "__TUAN_CHOREOGRAPHY__", "__TUAN_PARTICLE_GUARD__",
                      "__SESS__", "__PANELS__", "tuanCuaFab", "linkOpen"):
            assert token in H, token

    def test_endpoints_unchanged(self):
        pat = r"(?:api|fetch)\(\s*['\"](`/api/[^`]*|/api/[^'\"?]*)"
        assert re.findall(pat, H) == re.findall(pat, PREVIEW_FRONTEND_HTML)


# ---------------------------------------------------------------- 边界
class TestV6Boundary:
    def test_no_api_no_external(self):
        blob = C + J
        assert "/api/" not in blob
        assert "http://" not in blob and "https://" not in blob

    def test_no_upstream_contract_symbols(self):
        for bad in ("__DSH_", "@scope(", "data-chat-motion"):
            assert bad not in C and bad not in J, bad

    def test_no_new_root_definition(self):
        assert ":root{" not in C

    def test_css_braces_balanced(self):
        assert C.count("{") == C.count("}")

    def test_scripts_pass_node_check(self):
        for js in [J] + _bare_scripts(H):
            with tempfile.NamedTemporaryFile(suffix=".js", mode="w",
                                             encoding="utf-8", delete=False) as f:
                f.write(js)
                path = f.name
            try:
                r = subprocess.run(["node", "--check", path],
                                   capture_output=True, text=True, timeout=60)
                assert r.returncode == 0, r.stderr[:300]
            finally:
                Path(path).unlink(missing_ok=True)
