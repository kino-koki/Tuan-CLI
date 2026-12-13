# -*- coding: utf-8 -*-

"""Web 前端 (内联 HTML/CSS/JS + 自研设计令牌表, 无外链 CDN, 断网可用)。



样式来源: **原创** `assets/tuan-web.css` —— 按前端实际引用的令牌逐个定义

(颜色/间距/圆角/字号/字重/版式/动效/层级), 深浅主题由 `[data-color-scheme]`

自动切换。此前的实现是从第三方 npm 包 dist 目录拷贝的 minified CSS (640KB),

对 MIT 项目属版权风险, 已移除; 现文件约 7KB 且来源干净。



主题机制: localStorage "tuan-web.color-scheme" + <html data-color-scheme> 属性;

首次启动会从旧键 "kimi-web.color-scheme" 迁移一次 (老用户主题偏好不丢)。



品牌: TUAN; 欢迎屏为 "TUAN" 呼吸粒子 (canvas 采样文字像素, 粒子呼吸脉动,

随鼠标移动被推开/回位)。



功能: 会话持久化 / 上传(拖拽) / Markdown 渲染(含表格) / 安全面板 /

主题切换 / 导出 / 快捷键 / SSE 流式 / 右侧文件树·Diff 面板 / @ 引用文件 /

! 执行 shell / 会话分支 / 上下文与 token 监控 / MCP 状态 / 权限审批弹窗 / i18n。

"""
from __future__ import annotations

# 巨型 FRONTEND_HTML 已按「文档头 / body 标记 / 主脚本」拆到三个子模块,
# 这里按原顺序拼接, 保证对外的 ``FRONTEND_HTML`` 逐字节与拆分前一致。
from ._frontend_body import _FRONTEND_BODY
from ._frontend_head import _FRONTEND_HEAD
from ._frontend_script import _FRONTEND_SCRIPT

FRONTEND_HTML = _FRONTEND_HEAD + _FRONTEND_BODY + _FRONTEND_SCRIPT

# 可选: 显式启用 docs/preview 的原型前端 (默认行为完全不变)。
# 用法: TUAN_WEB_PREVIEW=1 tuan web
import os as _os
if _os.environ.get("TUAN_WEB_PREVIEW") == "1":
    from ._frontend_preview import PREVIEW_FRONTEND_HTML as FRONTEND_HTML
