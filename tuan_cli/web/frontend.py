# -*- coding: utf-8 -*-
"""Web 工作台前端 (内联 HTML/CSS/JS, 零外链 CDN, 断网可用)。

默认前端即最新横屏/桌面工作台 (``tuan web`` / TUI ``/web``), 由
``_frontend_preview.py`` 提供; 竖屏手机工作台 (``tuan webphone`` /
TUI ``/webphone``) 由 ``_frontend_phone.py`` 提供, 二者同源不同页。

历史上这里按「文档头 / body 标记 / 主脚本」拼接三个子模块
(``_frontend_head.py`` / ``_frontend_body.py`` / ``_frontend_script.py``)
并外挂 ``assets/tuan-web.css``; 该初版实现已被最新设计稿整体取代,
相关文件与 TUAN_WEB_PREVIEW 开关一并移除。``FRONTEND_HTML`` 作为对外
兼容名保留, 现在直接指向最新版, 不再有第二套页面。

v14 起欢迎屏撤掉背景光斑 / 焦散光晕 / 粒子画布; v18 只把 TUAN 呼吸
粒子请回来, 背后的光效一律不恢复, 粒子点阵即唯一主视觉。
"""
from __future__ import annotations

from ._frontend_preview import PREVIEW_FRONTEND_HTML as FRONTEND_HTML
from ._frontend_preview import PREVIEW_FRONTEND_HTML as DESKTOP_FRONTEND_HTML
from ._frontend_phone import PHONE_FRONTEND_HTML as _PHONE
from ._frontend_cua import CUA_PANEL_HTML
from ._frontend_iteration import apply_iteration
from ._frontend_iteration_v2 import apply_iteration_v2
from ._frontend_layout_motion import apply_layout_motion
from ._frontend_motion_depth import apply_motion_depth
from ._frontend_choreography import apply_choreography
from ._frontend_particle_guard import apply_particle_guard


def _inject_panel(html: str) -> str:
    """把后台 CUA 面板挂到 </body> 前; 找不到锚点则追加 (绝不抛)。"""
    if CUA_PANEL_HTML in html:
        return html
    anchor = "</body>"
    if anchor in html:
        return html.replace(anchor, CUA_PANEL_HTML + "\n" + anchor, 1)
    return html + CUA_PANEL_HTML


# 迭代层先落到桌面页, 再注入 CUA 面板: 后者仍是最后一个裸 <script> 块。
# 竖屏页 (_frontend_phone.py) 是另一套同源页面, 本轮不注入, 避免破坏既有适配。
# v2 交互转写、v3 布局与动画、v4 动效深度、v5 布局编排、v6 原版粒子守护
# 依次接在 v1 之后、CUA 面板之前; 七者都保持幂等与单一真源,
# CUA 面板仍是最后一个裸 <script> 块。
FRONTEND_HTML = _inject_panel(apply_particle_guard(apply_choreography(
    apply_motion_depth(apply_layout_motion(apply_iteration_v2(apply_iteration(
        str(globals().get("_DESKTOP") or DESKTOP_FRONTEND_HTML))))))))
DESKTOP_FRONTEND_HTML = FRONTEND_HTML
PHONE_FRONTEND_HTML = _inject_panel(_PHONE)

__all__ = ["FRONTEND_HTML", "DESKTOP_FRONTEND_HTML", "PHONE_FRONTEND_HTML"]
