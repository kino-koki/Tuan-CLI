# -*- coding: utf-8 -*-
"""Web 工作台 UI 审计修复契约（截图硬清单的回归护栏）。

约束：设计令牌冻结；状态源统一；安全入口前置；宽 diff 与页签折叠；
术语消歧；演示态与发送态明确。只做静态断言，不依赖浏览器。
"""
from __future__ import annotations

import hashlib
import re

from tuan_cli.web.frontend import DESKTOP_FRONTEND_HTML as H
from tuan_cli.web.frontend import PHONE_FRONTEND_HTML as P

# 设计令牌两大真源块的冻结哈希（修复前分支 a4a100e 的值）
_ROOT_SHA = "6db6696fc4a0c37d"
_DARK_SHA = "d208f81adb2f559a"


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def _css() -> str:
    return H.split("<style>", 1)[1].split("</style>", 1)[0]


def _js() -> str:
    return H.split("<script>", 1)[1].split("</script>", 1)[0]


def _cua_js() -> str:
    """CUA 面板片段由 frontend.py 注入为最后一个 <script> 块。"""
    i = H.rfind("<script>")
    return H[i:].split("</script>", 1)[0]


class TestDesignTokensFrozen:
    def test_root_and_dark_token_blocks_byte_identical(self):
        root = re.search(r":root\{(.*?)\n\}", H, re.S)
        dark = re.search(r'html\[data-scheme="dark"\]\{\n(.*?)\n\}', H, re.S)
        assert root and dark
        assert _sha(root.group(0)) == _ROOT_SHA, "浅色设计令牌被改动"
        assert _sha(dark.group(0)) == _DARK_SHA, "深色设计令牌被改动"

    def test_no_new_root_definition(self):
        # 审计修复层只加 CSS 规则，不新增/改写 :root 定义
        assert H.count(":root{") == 7

    def test_css_braces_still_balanced(self):
        css = _css()
        assert css.count("{") == css.count("}")


class TestUnifiedStatusSource:
    def test_status_center_exists(self):
        for token in ('id="statusCenter"', 'id="scList"', 'id="scApprove"',
                      'id="scUnready"', 'id="scBg"', 'id="scGit"', 'id="scDetail"'):
            assert token in H, token

    def test_greet_driven_by_status_center(self):
        js = _js()
        assert "setText('#greet',headline)" in js
        assert "var ST={sessions:" in js
        assert "window.MutationObserver" in js or "MutationObserver" in js

    def test_status_chips_cover_connection_sessions_unready_pending_bg(self):
        js = _js()
        for token in ("setText('#scConn'", "setText('#recentSess'",
                      "setText('#scUrN'", "setText('#scApN'",
                      "setText('#scBg'", "setText('#ctxFoot'"):
            assert token in js, token

    def test_context_single_source(self):
        assert 'id="ctxFoot"' in H and 'id="ctxUsed"' in H
        assert "setText('#ctxUsed',ST.context" in _js()

    def test_empty_state_archive_disabled(self):
        assert "arch.disabled=ST.sessions===0" in _js()

    def test_demo_mode_explained(self):
        assert "离线预览 · 不调用模型" in H
        assert "离线预览不调用模型、不写入账本" in _js()


class TestSafetyFirstCTA:
    def test_safety_cta_group(self):
        for w in ("approve", "diff", "undo", "bench"):
            assert 'data-focus="%s"' % w in H, w
        assert 'id="heroSafe"' in H

    def test_pending_badges(self):
        assert 'id="apBadge"' in H and 'id="safeBadge"' in H
        assert 'id="heroApN"' in H

    def test_no_duplicate_starter_capsules(self):
        # 中央胶囊组已删除；左侧「空会话态」的快捷按钮只在无会话时出现，不算重复入口
        assert '<div class="starter-row">' not in H
        static = H.split("<body", 1)[1].split("<script>", 1)[0]
        assert 'class="starter" data-fill' not in static

    def test_approval_tab_and_undo_are_actionable(self):
        for token in ('id="undoRound"', 'id="undoRound2"', 'id="wideDiff"',
                      "function doUndo()", "function focusPanel("):
            assert token in H, token

    def test_undo_boundary_explained(self):
        assert "撤销不了什么" in H
        assert "EXTERNALLY_IRREVERSIBLE" in H
        assert "3 个文件 / 3 次写入" in H


class TestWideDiffAndTabs:
    def test_wide_diff_css_and_fold(self):
        assert "body.dock-wide .dock" in _css()
        assert "body.tabs-folded .dtab.extra{display:none}" in _css()
        assert "setTimeout(fold,300)" in _js()

    def test_more_menu_and_no_jargon_tab(self):
        assert 'id="dtabMore"' in H and 'id="dtabMenu"' in H
        assert "模型可见面" in H
        assert "薄Harn" not in H and "薄Harness</button>" not in H

    def test_diff_marked_as_summary_with_risk_semantics(self):
        assert "变更摘要" in H
        assert "风险降低" in H
        assert "已移除 yolo 绕过检查" in H
        assert 'class="mk">+</span>' in H and 'class="mk">−</span>' in H

    def test_card_tools(self):
        assert H.count('data-card="toggle"') >= 3
        assert H.count('data-card="copy"') >= 3
        assert 'class="card-body"' in H


class TestTerminologyAndComposer:
    def test_l0_explained(self):
        assert "L0（无隔离）" in H

    def test_permission_and_effort_labels(self):
        assert 'class="pill-k">权限' in H
        assert 'class="pill-k">思考' in H

    def test_send_disabled_on_empty_input(self):
        assert 'id="send" title="先输入消息再发送" aria-label="发送" disabled' in H
        assert "send.disabled=!inp.value.trim()" in _js()

    def test_platform_adaptive_shortcut(self):
        assert 'id="kbdHint"' in H
        assert "k.textContent=mac?'⌘K':'Ctrl K'" in _js()

    def test_git_state_and_chevron(self):
        assert 'id="wsGit"' in H and "main · 3 个改动未提交" in H
        assert "~/dev/tuan-cli ⌄" not in H

    def test_input_placeholder_hints(self):
        assert "/ 唤起斜杠命令，@ 引用文件" in H


class TestCuaFab:
    def test_fab_shows_task_and_cancel_entry(self):
        for html, name in ((H, "desktop"), (P, "phone")):
            assert 'id="tuanCuaFabText"' in html, name
            assert 'id="tuanCuaFabStop"' in html, name
            assert "取消当前后台任务" in html, name


class TestUiRefinement:
    """完善轮：中央信息密度 / 专注审阅 / 响应式 / 菜单指示 / 可访问性。"""

    def test_central_info_cards(self):
        for token in ('id="heroBrief"', 'id="hbPosture"', 'id="hbPending"',
                      'id="hbUnready"', 'id="hbSessions"', 'id="hbBench"'):
            assert token in H, token
        assert H.count('class="hb-card') == 3

    def test_info_cards_read_from_status_center(self):
        js = _js()
        for token in ("txt('#scApN'", "txt('#scUrN'", "txt('#recentSess'",
                      "txt('#ecsBench'", "txt('#secPosture'"):
            assert token in js, token
        assert "function syncBrief()" in js

    def test_review_mode(self):
        assert 'id="reviewMode"' in H
        assert "body.review-mode .center" in _css()
        assert "body.review-mode .dock" in _css()
        assert "exitReview()" in _js()
        assert "classList.toggle('review-mode')" in _js()

    def test_review_mode_no_topbar_overflow(self):
        assert "body.review-mode .topbar{gap:var(--sp-1);padding:0 var(--sp-2);overflow:hidden}" in _css()

    def test_mode_button_text_sync(self):
        assert "function syncMode()" in _js()
        assert "set('#wideDiff'" in _js()
        assert "set('#reviewMode'" in _js()

    def test_menu_current_panel_indicator(self):
        assert "function syncMenu()" in _js()
        assert "#dtabMenu button.active" in _css()
        assert "#dtabMore.on" in _css()
        assert "b.dataset.panel=t.dataset.panel" in _js()

    def test_observer_is_loop_safe(self):
        """所有 DOM 回写都带等值 guard，观察器有自锁。"""
        js = _js()
        assert "var locked=false;" in js
        assert "if(e&&e.textContent!==v)e.textContent=v" in js
        assert "more.textContent=" not in js and "w.textContent=" not in js

    def test_responsive_staircase(self):
        css = _css()
        for bp in ("@media (max-width:1100px)", "@media (max-width:900px)",
                   "@media (max-width:640px)", "@media (max-width:420px)"):
            assert bp in css, bp
        assert "function adapt()" in _js()
        assert "window.addEventListener('resize',function(){adapt()})" in _js()

    def test_narrow_dock_left_to_main_drawer(self):
        css = _css()
        assert "窄屏 dock 由主脚本的固定抽屉接管" in css
        assert "body.dock-wide .dock,body.review-mode .dock{" not in css

    def test_narrow_diff_wraps_instead_of_clipping(self):
        assert "body:not(.dock-wide):not(.review-mode) .diff-line" in _css()
        assert "overflow-wrap:anywhere" in _css()

    def test_focus_visible_and_status_source_footnote(self):
        assert ":where(.sc-chip,.dtab,.btn,.mini" in _css()
        assert 'class="sc-src"' in H
        assert "#scList.open + .sc-src" in _css()

    def test_escape_keys(self):
        js = _js()
        assert "menu.classList.remove('open')" in js
        assert "exitReview();e.preventDefault()" in js

    def test_cua_progress_unknown_fallback(self):
        for html, name in ((H, "desktop"), (P, "phone")):
            assert "进度未知" in html, name
            assert "不把缺失伪装成 0%" in html, name


class TestUiReachability:
    """UI-audit 3: 更多菜单可达性根因 / 热区 / a11y 角色 / 字号 / 焦点。"""

    def test_menu_is_hoisted_to_body(self):
        """#dock 的 backdrop-filter 会创建 containing block, 菜单必须挂 body 才是视口 fixed。"""
        js = _js()
        assert "function hoistMenu()" in js
        assert "document.body.appendChild(m)" in js
        assert "position:fixed;right:auto;top:auto;z-index:9600" in _css()

    def test_menu_positioned_from_trigger_and_clamped(self):
        js = _js()
        assert "function placeMenu()" in js
        assert "getBoundingClientRect()" in js
        assert "innerWidth-w-pad" in js
        assert "innerHeight*0.56" in js

    def test_menu_bounded_and_scrollable(self):
        css = _css()
        assert "max-height:min(56vh,336px)" in css
        assert "overflow-y:auto;overscroll-behavior:contain" in css

    def test_menu_aria_linkage(self):
        js = _js()
        for token in ("aria-haspopup','menu'", "'aria-controls'," ):
            assert token in js, token
        assert "'role','menu'" in js and "'role','menuitem'" in js

    def test_menu_focus_and_keyboard(self):
        js = _js()
        assert "function closeMenu(restore)" in js
        assert "more.focus({preventScroll:true})" in js
        assert "ArrowDown" in js and "(i+1)%bs.length" in js
        assert "e.stopPropagation()" in js

    def test_minimum_touch_targets(self):
        css = _css()
        assert ".sc-chip,.sc-more{min-height:24px" in css
        assert ".sc-lead{min-height:24px" in css

    def test_switch_roles_filled(self):
        js = _js()
        assert "'role','switch'" in js
        assert "aria-checked" in js
        assert ".field-t" in js or '[class*="field-t"]' in js

    def test_aria_live_narrowed_to_lead(self):
        js = _js()
        assert "'aria-live','off'" in js
        assert "'aria-live','polite'" in js
        assert "'role','status'" in js

    def test_buttons_typed_and_card_controls_labeled(self):
        js = _js()
        assert "button:not([type])" in js
        assert "'type','button'" in js
        assert ".card [data-card]" in js

    def test_secondary_font_sizes_raised(self):
        css = _css()
        assert ".sc-chip{font-size:11px}" in css
        assert ".sc-src{font-size:11px;color:var(--ink-2)}" in css

    def test_dock_scroll_bottom_clearance_restored(self):
        """上一轮本地微调未进分支, 本轮补回。"""
        css = _css()
        assert ".dock-scroll{padding-bottom:64px}" in css
        assert "body.review-mode .cbar{flex-wrap:wrap" in css
        assert "max-width:130px" in css

    def test_design_tokens_still_frozen(self):
        root = re.search(r":root\{(.*?)\n\}", H, re.S)
        dark = re.search(r'html\[data-scheme="dark"\]\{\n(.*?)\n\}', H, re.S)
        assert root and dark
        assert _sha(root.group(0)) == _ROOT_SHA
        assert _sha(dark.group(0)) == _DARK_SHA


class TestUiOverlayReachability:
    """UI-audit 4: 浮层高度上限 / 层级真源 / aria-hidden / 角色 / 版本号。"""

    def test_slash_bounded_and_scrollable(self):
        css = _css()
        assert "#slash{max-height:min(52vh,420px);overflow-y:auto" in css
        assert "overscroll-behavior:contain" in css
        assert "#slash .sl-head{position:sticky" in css

    def test_view_menu_and_palette_bounded(self):
        css = _css()
        assert ".view-menu{max-height:min(72vh,460px)" in css
        assert ".palette{max-height:min(80vh,520px);display:flex" in css
        assert ".palette .pl-list{min-height:0;flex:1}" in css

    def test_overlay_z_index_order(self):
        css = _css()
        for token in ("#hk{z-index:9800}", "#viewMenu{z-index:9760}",
                      "#palette{z-index:9750}", "#dtabMenu{z-index:9550}",
                      "#tuanCuaFab{z-index:9200}"):
            assert token in css, token

    def test_hidden_overlays_out_of_accessibility_tree(self):
        css, js = _css(), _js()
        assert ".palette,.view-menu,.hk{visibility:hidden}" in css
        assert "body.palette-open .palette,body.view-open .view-menu,body.hk-open .hk{visibility:visible}" in css
        assert "function syncHidden()" in js
        assert "setHidden($('#palette'),!b.classList.contains('palette-open'))" in js
        assert "setHidden(m,!open)" in js

    def test_modal_exclusivity(self):
        js = _js()
        assert "function enforceExclusive()" in js
        assert "function closeMore()" in js
        assert "b.classList.contains('hk-open')" in js
        assert "m.classList.remove('open')" in js

    def test_hk_and_view_menu_roles(self):
        js = _js()
        assert "'role','dialog'" in js and "'aria-modal','true'" in js
        assert "'aria-label','快捷键帮助'" in js
        assert "'role','menu'" in js and "'role','menuitem'" in js

    def test_aria_hidden_observer_is_loop_safe(self):
        js = _js()
        assert "var locked=false;" in js
        assert "finally{locked=false}" in js

    def test_secondary_labels_raised(self):
        css = _css()
        assert ".sl-head,.vm-label,.hb-t{font-size:11px;color:var(--ink-2)}" in css

    def test_version_label_aligned(self):
        assert '<span class="brand-ver">v0.5.6</span>' in H
        assert '<span class="brand-ver">v0.5.5</span>' not in H

    def test_benchmark_result_takeover_exists(self):
        """清单 43 的结果承接区: 点击后显示如实降级文案。"""
        assert 'id="benchResult"' in H
        assert "运行 tuan safe bench 可在本地复现" in H

    def test_no_state_source_duplication(self):
        """UI4 只读 body class / 既有 DOM, 不新建 ST 之类状态对象。"""
        js = _js()
        tail = js[js.find("UI-audit 4"):]
        assert "var ST=" not in tail
        assert "window.UI4" not in tail

    def test_design_tokens_still_frozen(self):
        root = re.search(r":root\{(.*?)\n\}", H, re.S)
        dark = re.search(r'html\[data-scheme="dark"\]\{\n(.*?)\n\}', H, re.S)
        assert root and dark
        assert _sha(root.group(0)) == _ROOT_SHA
        assert _sha(dark.group(0)) == _DARK_SHA


class TestAttackRoundsClosure:
    """多轮对抗审计收口: 320 溢出 / 模态背景 / Esc / 互斥 / 平台文案 / 折叠同步。"""

    def test_modal_background_is_inert(self):
        css, js = _css(), _js()
        assert "body.modal-open .sidebar,body.modal-open .topbar,body.modal-open .center," in css
        assert "function syncModal()" in js
        assert "b.classList.toggle('modal-open',modal)" in js

    def test_slash_closed_when_modal_opens(self):
        js = _js()
        assert "if(s&&s.classList.contains('open'))s.classList.remove('open')" in js

    def test_escape_does_not_steal_focus_from_input(self):
        js = _js()
        assert "输入框/文本域/选择框内的 Escape" in js
        assert "if(a&&/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName))return;" in js

    def test_320_composer_wraps_instead_of_overflowing(self):
        css = _css()
        assert "@media (max-width:420px){" in css
        assert ".cbar{flex-wrap:wrap;gap:var(--sp-1)}" in css
        assert ".cbar .pill.model-pill{flex:1 1 auto;min-width:0;max-width:100%" in css
        assert ".cbox,.cbar{overflow-x:hidden}" in css

    def test_320_slash_does_not_cover_status_center(self):
        assert "#slash{max-height:min(38vh,210px)}" in _css()

    def test_fab_long_task_name_bounded(self):
        css = _css()
        assert "#tuanCuaFab{max-width:min(60vw,240px);overflow:hidden}" in css
        assert "text-overflow:ellipsis;white-space:nowrap" in css

    def test_long_status_detail_wraps(self):
        css = _css()
        assert "#scList{overflow-wrap:anywhere;overflow-x:hidden}" in css

    def test_secondary_session_text_raised(self):
        assert ".sess-sub{font-size:11px;color:var(--ink-2)}" in _css()

    def test_platform_shortcut_labels(self):
        assert "<span>Esc 关闭</span>" in H
        assert "<span>⌘K 关闭</span>" not in H
        js = _js()
        assert "function platformKeys()" in js
        assert "navigator.platform||navigator.userAgent" in js
        assert "k.textContent='Ctrl'" in js

    def test_tab_folding_recomputed_on_layout_change(self):
        js = _js()
        assert "var need=w<460,has=document.body.classList.contains('tabs-folded');" in js
        assert "if(has!==need)document.body.classList.toggle('tabs-folded',need);" in js
        assert "new MutationObserver(fold).observe(document.body" in js

    def test_no_second_state_source_in_closure(self):
        tail = _js()
        tail = tail[tail.find("攻击收口轮 · 模态背景"):]
        assert "var ST=" not in tail
        assert "window.ATK" not in tail

    def test_design_tokens_still_frozen(self):
        root = re.search(r":root\{(.*?)\n\}", H, re.S)
        dark = re.search(r'html\[data-scheme="dark"\]\{\n(.*?)\n\}', H, re.S)
        assert root and dark
        assert _sha(root.group(0)) == _ROOT_SHA
        assert _sha(dark.group(0)) == _DARK_SHA
        assert H.count(":root{") == 7


class TestSecondAttackClosure:
    """攻击收口第二轮: 未就绪清单折行 / bg 真源对齐 / menu 键盘语义。"""

    def test_feed_list_wraps_instead_of_breaking_viewport(self):
        css = _css()
        assert ".feed-bar,#feedList{overflow-wrap:anywhere;overflow-x:hidden;max-width:100%}" in css
        assert ".feed-row{overflow-wrap:anywhere;overflow-x:hidden;min-width:0;max-width:100%}" in css
        assert ".feed-row *{overflow-wrap:anywhere;min-width:0}" in css

    def test_fab_aligned_from_badge_truth(self):
        js = _js()
        tail = js[js.find("攻击收口第二轮 · 后台真源对齐"):]
        assert "function syncFabFromBadge()" in tail
        assert "$('#tcBadge')" in tail
        assert "lastOwn" in tail
        assert "cur!==lastOwn" in tail
        assert "进度未知" in tail
        assert "st.style.display!==d" in tail
        assert "fab.classList.toggle('busy',busy)" in tail

    def test_cua_panel_keeps_control(self):
        """面板写过任务名后, 同步器不再覆盖 (不产生双向回写循环)。"""
        js = _js()
        tail = js[js.find("function syncFabFromBadge"):]
        head = tail[:tail.find("function menuLoop")]
        assert "if(owned)return;" in head

    def test_menu_tab_loop(self):
        js = _js()
        assert "function menuLoop(sel,triggerSel,arrows)" in js
        assert "function onKey(e)" in js
        assert "e.shiftKey?(i-1+pool.length)%pool.length:(i+1)%pool.length" in js
        assert "menu.classList.contains('open')&&k==='Tab'" in js

    def test_view_menu_keyboard_navigation(self):
        js = _js()
        assert "function focusViewMenu()" in js
        assert "$('#viewMenu .vm-item')" in js
        assert "k==='ArrowDown'||k==='ArrowUp'||k==='Tab'" in js

    def test_edit_controls_still_priority(self):
        js = _js()
        tail = js[js.find("function onKey(e)"):]
        assert "/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)" in tail

    def test_observer_loop_guards(self):
        js = _js()
        tail = js[js.find("攻击收口第二轮 · 后台真源对齐"):]
        assert "var locked=false;" in tail
        assert "finally{locked=false}" in tail

    def test_no_business_state_source_added(self):
        tail = _js()
        tail = tail[tail.find("攻击收口第二轮 · 后台真源对齐"):]
        assert "var ST=" not in tail
        assert "window.ATK2" not in tail

    def test_design_tokens_still_frozen(self):
        root = re.search(r":root\{(.*?)\n\}", H, re.S)
        dark = re.search(r'html\[data-scheme="dark"\]\{\n(.*?)\n\}', H, re.S)
        assert root and dark
        assert _sha(root.group(0)) == _ROOT_SHA
        assert _sha(dark.group(0)) == _DARK_SHA
        assert H.count(":root{") == 7


class TestThirdAttackClosure:
    """攻击收口第三轮: 模态焦点闭环 / live 语义 / combobox / 折叠态 / inert。"""

    def test_bench_result_is_live_region(self):
        assert '<div class="bench-result" id="benchResult" role="status" aria-live="polite" aria-atomic="true" hidden></div>' in H

    def test_modal_open_inert_covers_background_overlays(self):
        css = _css()
        assert "body.modal-open #tuanCuaPanel{pointer-events:none}" in css
        assert "body.modal-open .modal{pointer-events:none}" in css
        assert ".modal{visibility:hidden}" in css

    def test_palette_focus_trap(self):
        js = _js()
        tail = js[js.find("攻击收口第三轮 · 模态焦点闭环"):]
        assert "function palettePool()" in tail
        assert "function onTab(e)" in tail
        assert "e.shiftKey?(i-1+pool.length)%pool.length:(i+1)%pool.length" in tail
        assert "document.addEventListener('keydown',onTab,true)" in tail

    def test_combobox_listbox_semantics(self):
        js = _js()
        tail = js[js.find("function syncListSem"):]
        head = tail[:tail.find("function syncCardSem")]
        for token in ("'role','combobox'", "'aria-autocomplete','list'",
                      "'aria-controls','plList'", "'aria-expanded',pOpen?'true':'false'",
                      "'role','listbox'", "'aria-label','会话搜索结果'",
                      "'role','option'", "setA(x,'id','plOpt'+i)",
                      "'aria-selected',x.classList.contains('cur')?'true':'false'",
                      "'aria-activedescendant'", "'aria-controls',sOpen?'slList':null",
                      "'aria-label','斜杠命令'", "setA(x,'id','slOpt'+i)",
                      "setA(inp,'role',sOpen?'combobox':null)"):
            assert token in head, token

    def test_card_collapse_semantics(self):
        js = _js()
        tail = js[js.find("function syncCardSem"):]
        head = tail[:tail.find("function syncPanelInert")]
        assert "setA(body,'id','cardBody'+i)" in head
        assert "setA(t,'aria-controls','cardBody'+i)" in head
        assert "setA(t,'aria-expanded',c.classList.contains('collapsed')?'false':'true')" in head

    def test_panel_out_of_accessibility_tree_when_modal(self):
        js = _js()
        tail = js[js.find("function syncPanelInert"):]
        head = tail[:tail.find("var locked=false;")]
        assert "(!shown||modal)" in head
        assert "panel.classList.contains('open')" in head
        assert "setA(panel,'aria-hidden'" in head

    def test_observer_is_loop_safe(self):
        js = _js()
        tail = js[js.find("攻击收口第三轮 · 模态焦点闭环"):]
        assert "var locked=false;" in tail
        assert "finally{locked=false}" in tail

    def test_semantics_derived_from_existing_dom(self):
        """第三轮只读 body class / 既有 DOM, 不新建业务状态源。"""
        tail = _js()
        tail = tail[tail.find("攻击收口第三轮 · 模态焦点闭环"):]
        assert "var ST=" not in tail
        assert "window.ATK3" not in tail
        assert "document.body.classList.contains('palette-open')" in tail

    def test_design_tokens_still_frozen(self):
        root = re.search(r":root\{(.*?)\n\}", H, re.S)
        dark = re.search(r'html\[data-scheme="dark"\]\{\n(.*?)\n\}', H, re.S)
        assert root and dark
        assert _sha(root.group(0)) == _ROOT_SHA
        assert _sha(dark.group(0)) == _DARK_SHA
        assert H.count(":root{") == 7


class TestFourthAttackClosure:
    """攻击收口第四轮: 设置弹窗真源分离 / tablist / 审批焦点 / aria 同源。"""

    def test_settings_modal_has_own_body_class(self):
        js = _js()
        assert "body.classList.add('settings-open')" in js
        assert "function closeModal(){body.classList.remove('settings-open')}" in js
        assert "body.classList.contains('settings-open')?$('#modal .modal-card')" in js
        assert "b.classList.toggle('modal-open',modal)" in js  # hk/palette 派生保持

    def test_hidden_modal_exits_accessibility_tree(self):
        css = _css()
        assert ".modal{visibility:hidden}" in css
        assert "body.settings-open .modal{opacity:1;pointer-events:auto;visibility:visible}" in css
        assert "body.modal-open .modal{pointer-events:none}" in css

    def test_settings_open_background_is_inert(self):
        css = _css()
        assert "body.settings-open .sidebar,body.settings-open .topbar,body.settings-open .center," in css
        assert "body.settings-open #tuanCuaPanel,body.settings-open #slash{pointer-events:none}" in css

    def test_approval_result_is_live_and_focusable(self):
        assert '<div id="apResult" class="empty" role="status" aria-live="polite" tabindex="-1" style="display:none">' in H
        js = _js()
        tail = js[js.find("攻击收口第四轮 · tablist 键盘语义"):]
        assert "$('#apResult')" in tail
        assert "r.focus({preventScroll:true})" in tail

    def test_tablist_semantics_from_existing_dom(self):
        js = _js()
        tail = js[js.find("function syncTabs"):]
        head = tail[:tail.find("function syncDetail")]
        for token in ("setA(wrap,'role','tablist')", "setA(wrap,'aria-label','右侧工作面板')",
                      "setA(p,'id','panel-'+n)", "setA(p,'role','tabpanel')",
                      "setA(p,'aria-labelledby','tab-'+n)", "setA(t,'id','tab-'+n)",
                      "setA(t,'aria-controls','panel-'+n)", "setA(t,'tabindex',on?'0':'-1')",
                      "setA(nav,'role','tablist')", "setA(nav,'aria-label','设置分类')",
                      "setA(m,'role','tab')", "setA(m,'tabindex',on?'0':'-1')",
                      "setA(more,'tabindex','-1')", "setA(tc,'tabindex','0')",
                      "setA(x,'aria-label','移除媒体')"):
            assert token in head, token

    def test_tab_arrow_navigation(self):
        js = _js()
        tail = js[js.find("function onArrow"):]
        head = tail[:tail.find("function syncSettingsFocus")]
        assert "['ArrowRight','ArrowLeft','ArrowDown','ArrowUp','Home','End']" in head
        assert "a.closest('[role=\"tablist\"]')" in head
        assert "wrap.id==='dockTabs'" in head
        assert "items[n].click()" in head
        assert "a.closest('#dtabMenu')" in head  # 菜单内 Home/End 归位

    def test_detail_aria_is_derived_not_click_only(self):
        js = _js()
        tail = js[js.find("function syncDetail"):]
        head = tail[:tail.find("function onArrow")]
        assert "l.classList.contains('open')?'true':'false'" in head

    def test_focus_handoffs(self):
        js = _js()
        tail = js[js.find("攻击收口第四轮 · tablist 键盘语义"):]
        assert "function syncSettingsFocus()" in tail
        assert "prevSettings" in tail
        assert "a===document.body" in tail  # visibility:hidden 后焦点甩到 BODY
        assert "var c=$('#tcClose')" in tail
        assert "var a=$('#attach');if(a)" in tail

    def test_observer_is_loop_safe_and_no_new_state_source(self):
        js = _js()
        tail = js[js.find("攻击收口第四轮 · tablist 键盘语义"):]
        assert "var locked=false,prevSettings=false;" in tail
        assert "finally{locked=false}" in tail
        assert "var ST=" not in tail
        assert "window.ATK4" not in tail

    def test_design_tokens_still_frozen(self):
        root = re.search(r":root\{(.*?)\n\}", H, re.S)
        dark = re.search(r'html\[data-scheme="dark"\]\{\n(.*?)\n\}', H, re.S)
        assert root and dark
        assert _sha(root.group(0)) == _ROOT_SHA
        assert _sha(dark.group(0)) == _DARK_SHA
        assert H.count(":root{") == 7


class TestFifthAttackClosure:
    """攻击收口第五轮: 顶栏 aria 同源 / 语义播报 / 后台面板键盘与离线急停。"""

    def test_toast_and_pop_are_announced(self):
        assert '<div class="toast" id="toast" role="status" aria-live="polite" aria-atomic="true"></div>' in H
        assert '<div class="pop" id="pop" role="menu" aria-label="会话操作"></div>' in H

    def test_mode_seg_radiogroup_and_detail_semantics(self):
        assert '<div class="mode-seg" id="modeSeg" role="radiogroup"' in H
        assert '<div id="scList" role="region" aria-label="未就绪数据明细"></div>' in H
        assert 'id="scDetail" title="展开/收起状态明细" aria-label="展开/收起状态明细"' in H
        assert 'id="navReopen" title="展开侧栏" aria-label="展开侧栏" aria-expanded="false"' in H

    def test_hamb_is_a_real_toggle(self):
        js = _js()
        assert "body.classList.remove('dock-open');body.classList.toggle('drawer-open')" in js

    def test_session_switch_hands_focus_to_input(self):
        js = _js()
        assert "var i=$('#inp');if(i)try{i.focus({preventScroll:true})}catch(x){}" in js

    def test_topbar_aria_derived_from_body_class(self):
        js = _js()
        tail = js[js.find("攻击收口第五轮 · 顶栏 aria 同源派生"):]
        head = tail[:tail.find("function syncPop")]
        assert "b.classList.contains('drawer-open')" in head
        assert "b.classList.contains('view-open')" in head
        assert "setA($('#viewBtn'),'aria-expanded'" in head
        assert "恒定 false" in tail  # navReopen 不反向派生

    def test_radiogroup_keyboard_and_derived_semantics(self):
        js = _js()
        tail = js[js.find("攻击收口第五轮 · 顶栏 aria 同源派生"):]
        assert "function syncPop()" in tail
        assert "setA(x,'role','menuitem')" in tail
        assert "function syncMode()" in tail
        assert "setA(k,'role','radio')" in tail
        assert "setA(k,'aria-checked',on?'true':'false')" in tail
        assert "function onModeKey(e)" in tail
        assert "ks[n].click()" in tail
        assert "var locked=false;" in tail

    def test_cua_panel_open_class_is_the_only_visibility_source(self):
        js = _cua_js()
        assert "panel.classList.toggle('open',open);" in js
        assert "panel.setAttribute('aria-hidden',open?'false':'true');" in js
        assert 'id="tuanCuaPanel" aria-label="后台可视操作面板" role="complementary" aria-hidden="true"' in H
        main = _js()
        assert "var shown=panel.classList.contains('open');" in main
        assert "setA(panel,'aria-hidden',(!shown||modal)?'true':'false');" in main
        assert "if(c&&p&&p.classList.contains('open'))" in main

    def test_cua_close_is_keyboard_operable(self):
        assert 'id="tcClose" title="关闭" role="button" aria-label="关闭后台可视操作面板" tabindex="0"' in H
        js = _cua_js()
        assert "$('tcClose').onkeydown=function(e){if(e.key==='Enter'||e.key===' ')" in js

    def test_cua_status_and_stop_labels(self):
        assert 'id="tcBadge" role="status" aria-live="polite"' in H
        assert 'aria-label="取消当前后台任务（急停）"' in H

    def test_offline_stop_has_local_feedback_and_no_fetch(self):
        js = _cua_js()
        tail = js[js.find("function cancelFromFab"):]
        assert "if(!/^https?:$/.test(location.protocol))" in tail
        assert "'后台操作 · 已请求急停（离线预览）'" in tail
        assert "'已急停（离线预览）'" in tail
        assert "return;" in tail
        assert ".catch(function(e){log('急停失败 '+(e&&e.message||e))})" in js

    def test_design_tokens_still_frozen(self):
        root = re.search(r":root\{(.*?)\n\}", H, re.S)
        dark = re.search(r'html\[data-scheme="dark"\]\{\n(.*?)\n\}', H, re.S)
        assert root and dark
        assert _sha(root.group(0)) == _ROOT_SHA
        assert _sha(dark.group(0)) == _DARK_SHA
        assert H.count(":root{") == 7


class TestSixthAttackClosure:
    """攻击收口第六轮: 状态条长文本 / 设置页 tabpanel / 分段控件 / 播报 / 引用闭合。"""

    def test_status_center_long_text_cannot_overflow_page(self):
        css = _css()
        for token in (".status-center,.cfoot{min-width:0;max-width:100%}",
                      ".sc-lead,.sc-chip,.cfoot .ws,.demo-tag{min-width:0;max-width:100%;overflow-wrap:anywhere}",
                      "#scLead,.sc-chip,.cfoot .ws,.demo-tag{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}",
                      ".sc-lead{flex:0 1 auto;min-width:0}"):
            assert token in css, token

    def test_settings_panels_are_tabpanels(self):
        js = _js()
        tail = js[js.find("攻击收口第六轮 · 设置页 tabpanel"):]
        head = tail[:tail.find("function syncFields")]
        for token in ("setA(pg,'id','mpage-'+n)", "setA(pg,'role','tabpanel')",
                      "setA(pg,'aria-labelledby',tab.id)", "setA(tab,'aria-controls','mpage-'+n)",
                      "setA(pg,'aria-live',on?'polite':null)", "setA(pg,'aria-hidden',on?null:'true')"):
            assert token in head, token

    def test_field_names_do_not_pollute_radios(self):
        js = _js()
        tail = js[js.find("function syncFields"):]
        head = tail[:tail.find("var SEGS=")]
        assert "var ctrl=$('input,select,textarea,button.switch',f);" in head
        assert ".seg 里的 radio 自带文本" in head
        assert "setA(ctrl,'aria-labelledby','fieldT'+i)" in head

    def test_settings_segs_are_radiogroups_with_keyboard(self):
        js = _js()
        tail = js[js.find("攻击收口第六轮 · 设置页 tabpanel"):]
        assert "var SEGS=[['#segMode','运行模式'],['#segScheme','配色方案'],['#segLang','界面语言']]" in tail
        assert "setA(seg,'role','radiogroup')" in tail
        assert "setA(b,'role','radio')" in tail
        assert "setA(b,'tabindex',on?'0':'-1')" in tail
        assert "function onSegKey(e)" in tail
        assert "ks[n].click()" in tail
        assert "var locked=false;" in tail

    def test_html_lang_follows_ui_language(self):
        js = _js()
        assert "document.documentElement.setAttribute('lang',l==='en'?'en':'zh-CN');" in js

    def test_card_toggle_controls_existing_body(self):
        js = _js()
        assert "body=$('.diff-box',c)||$('.card-body',c)" in js

    def test_empty_states_are_announced(self):
        assert '<div class="pl-list" id="plList" aria-live="polite"></div>' in H
        assert '<div id="slList" aria-live="polite"></div>' in H

    def test_toast_action_button_has_label(self):
        js = _js()
        assert "b.setAttribute('aria-label',action.label);" in js

    def test_observer_is_loop_safe_and_no_new_state_source(self):
        js = _js()
        tail = js[js.find("攻击收口第六轮 · 设置页 tabpanel"):]
        assert "function syncAll(){" in tail
        assert "finally{locked=false}" in tail
        assert "var ST=" not in tail
        assert "window.ATK6" not in tail

    def test_design_tokens_still_frozen(self):
        root = re.search(r":root\{(.*?)\n\}", H, re.S)
        dark = re.search(r'html\[data-scheme="dark"\]\{\n(.*?)\n\}', H, re.S)
        assert root and dark
        assert _sha(root.group(0)) == _ROOT_SHA
        assert _sha(dark.group(0)) == _DARK_SHA
        assert H.count(":root{") == 7
