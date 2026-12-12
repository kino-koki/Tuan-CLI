"""Web 工作台页面的 **body 标记** (<body ...> 与其内部结构), 到主 <script> 之前。

从 frontend.py 的巨型 FRONTEND_HTML 拆出 (纯结构拆分, 内容逐字节不变)。"""

from __future__ import annotations

_FRONTEND_BODY = r"""<body data-view="chat">
  <!-- 全局视图切换器: 右上角悬浮, 在所有视图上可见 -->
  <nav id="viewnav" aria-label="视图切换">
    <button class="vn-btn active" data-view-target="chat" type="button">对话</button>
    <button class="vn-btn" data-view-target="mh" type="button">动画</button>
    <button class="vn-btn" data-view-target="team" type="button">团队</button>
    <button class="vn-btn" data-view-target="media" type="button">媒体</button>
    <a class="vn-btn" href="/web/graph" title="数据流图工作台">数据流图</a>
  </nav>

  <!-- Claude App 布局对齐 · 56dp 固定顶栏 (仅几何, 不动设计语言)
       背景条 + 居中会话标题; 左把手 / 右动作沿用现有两个 .tb-btn。
       必须放在 #sidebar **之外**: 手机端侧栏默认 display:none,
       子元素即使 position:fixed 也不会显示。桌面端隐藏。 -->
  <header id="mobile-topbar" aria-hidden="true"></header>
  <div id="mobile-title" aria-label="当前会话"></div>
  <!-- 手机端顶部把手: 必须放在 #sidebar **之外** —— 手机端侧栏默认
       display:none, 子元素即使 position:fixed 也不会显示。桌面端隐藏。 -->
  <button id="menu-toggle" type="button" aria-label="展开会话列表" aria-expanded="false" title="展开会话列表">
    <svg viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M2.5 4h11M2.5 8h11M2.5 12h11"/></svg>
  </button>
  <!-- 手机端主题入口: 主题按钮原本在侧栏 .foot 里, 而手机端侧栏默认
       display:none, 用户得先开抽屉才够得着。这里放一个 body 直属的同款
       .tb-btn, 点击转发给 #btn-theme 复用 setTheme, 不复制一份逻辑。 -->
  <button id="mobile-theme-btn" class="tb-btn" type="button" aria-label="切换深浅主题" title="切换深浅主题">
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 1 0 18z" fill="currentColor" stroke="none"/></svg>
  </button>
  <aside id="sidebar">
    <div class="brand"><span class="mark"></span><span class="tuan">TUAN</span></div>
    <button id="newbtn">
      <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M8 2.5v11M2.5 8h11"/></svg>
      <span class="lbl" data-i18n="web.new_session">新建会话</span>
    </button>
    <input id="searchbox" type="text" data-i18n-ph="web.search" placeholder="搜索会话… (Ctrl+K)">
    <div class="ws-label" data-i18n="web.sessions">会话</div>
    <div id="ws-name"></div>
    <div id="sessions"></div>
    <div class="foot">
      <button class="tb-btn" id="btn-theme" title="切换主题">
        <svg class="ico-sun" viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><circle cx="12" cy="12" r="4.2"/><path d="M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M4.9 19.1l1.8-1.8M17.3 6.7l1.8-1.8"/></svg>
        <svg class="ico-moon" viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" style="display:none"><path d="M20.5 14.5A8.5 8.5 0 0 1 9.5 3.5a8.5 8.5 0 1 0 11 11z"/></svg>
      </button>
      <button class="tb-btn" id="btn-export" title="导出 Markdown (Ctrl+E)">
        <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2v8.5M4.5 7l3.5 3.5L11.5 7"/><path d="M2.5 13.5h11"/></svg>
        <span data-i18n="web.export">导出</span>
      </button>
      <button class="tb-btn" id="btn-panel" title="工作面板 (Ctrl+B)">
        <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="1.8" y="2.5" width="12.4" height="11" rx="1.6"/><path d="M10 2.5v11"/></svg>
        <span data-i18n="web.panel">面板</span>
      </button>
      <button class="tb-btn" id="btn-settings" title="设置">
        <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.09a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51h.09a1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.09a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>
        <span data-i18n="web.settings">设置</span>
      </button>
      <a class="tb-btn" id="btn-graph" href="/web/graph" title="数据流图工作台">
        <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="3" cy="3" r="1.4"/><circle cx="13" cy="3" r="1.4"/><circle cx="8" cy="8" r="1.4"/><circle cx="3" cy="13" r="1.4"/><circle cx="13" cy="13" r="1.4"/><path d="M4.3 3.6 6.7 7M9.3 7l2.4-3.4M4.3 11.6 6.7 9M9.3 9l2.4 2.6"/></svg>
        <span data-i18n="web.graph_workbench">数据流图</span>
      </a>
      <span class="sp"></span>
    </div>
    <div class="foot" style="padding-top:var(--space-05,2px)"><div id="sidefoot">…</div></div>
  </aside>
  <div id="side-scrim" aria-hidden="true"></div>
  <main id="main">
    <div id="msgs">
      <div id="welcome">
        <canvas id="tuan-canvas"></canvas>
        <div id="greet"></div>
        <div id="greet-sub">从一条消息开始 · 支持 @ 引用文件 / ! 执行命令 / 拖拽上传</div>
      </div>
    </div>
    <div id="inputbar">
      <!-- 连接状态: 仅在「底层 Agent 未连接 / 演示模式」时出现, 默认隐藏 -->
      <div id="agent-badge" role="status">未连接底层 Agent · 界面可离线预览</div>
      <!-- 模式切换: 一行四色分段按键; 点其它模式直选, 点当前模式循环下一个 -->
      <div id="mode-row" aria-label="模式切换">
        <div id="mode-cycle" class="mode-keys" role="group" aria-label="模式切换" data-mode="chat">
          <button class="mode-key active" data-mode="chat" type="button" aria-pressed="true" title="当前模式 chat"></button>
          <button class="mode-key" data-mode="sync" type="button" aria-pressed="false" title="切换到 sync"></button>
          <button class="mode-key" data-mode="auto" type="button" aria-pressed="false" title="切换到 auto"></button>
          <button class="mode-key" data-mode="yolo" type="button" aria-pressed="false" title="切换到 yolo"></button>
        </div>
        <button id="model-chip" class="chip" type="button" title="切换模型"><span class="ml">?</span></button>
        <span id="t-effort" class="chip" title="推理投入 (effort)"></span>
        <span id="git-chip" class="chip" title="git 分支"></span>
        <span id="mode-hint"></span>
      </div>
      <div id="think-pill"><span class="dot"></span><span id="think-label" data-i18n="web.thinking">思考中</span><span class="tt" id="think-time">0.0s</span></div>
      <div id="slash"><div class="sl-head" data-i18n="web.cmd_palette">命令面板 · 输入筛选, ↑↓ 选择, 回车插入</div><div id="slash-list"></div></div>
      <div id="composer">
        <div id="file-area"></div>
        <textarea id="inp" rows="1" data-i18n-ph="web.input" placeholder="输入消息..."></textarea>
        <input type="file" id="file-input" multiple accept="image/*,.txt,.md,.py,.js,.ts,.json,.yaml,.yml,.csv,.log">
        <button class="composer-btn" id="upload-btn" title="上传文件">
          <svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M7.5 1.5v8.5M4.5 3.5l3-2.5 3 2.5"/><path d="M2.5 9v4a1.5 1.5 0 0 0 1.5 1.5h8a1.5 1.5 0 0 0 1.5-1.5V9"/></svg>
        </button>
        <button id="send" title="发送">
          <svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2.5 8L14 2.5 8 13.5V8.5"/><path d="M2.5 8l5.5.5"/></svg>
        </button>
        <button id="stop">■ 停止</button>
      </div>
      <!-- 首屏一键示例: 沿用 .chip 语言; 点一下填入输入框, 立刻可编辑/发送 -->
      <div id="starter-row" aria-label="快捷开始">
        <button class="starter" type="button" data-prompt="介绍一下这个仓库的结构和主要模块">了解这个仓库</button>
        <button class="starter" type="button" data-prompt="审查当前改动，指出潜在问题并给出修复建议">审查当前改动</button>
        <button class="starter" type="button" data-prompt="把 README 整理得更清晰，补充快速开始">整理文档</button>
        <button class="starter" type="button" data-prompt="@">引用一个文件</button>
        <button class="starter" type="button" data-prompt="!">执行一条命令</button>
      </div>
    </div>
  </main>
  <aside id="rpanel">
    <div class="rp-tabs">
      <button class="rp-tab active" data-tab="files" data-i18n="web.tab_files">文件</button>
      <button class="rp-tab" data-tab="diff" data-i18n="web.tab_diff">Diff</button>
      <button class="rp-tab" data-tab="ctx" data-i18n="web.tab_ctx">上下文</button>
      <button class="rp-tab" data-tab="mcp" data-i18n="web.tab_mcp">MCP</button>
      <button class="rp-tab" data-tab="plugins" data-i18n="web.tab_plugins">插件</button>
      <button class="rp-tab" data-tab="sec" data-i18n="web.tab_sec">安全</button>
    </div>
    <div class="rp-body" id="rp-files"><div class="rp-empty">加载中…</div></div>
    <div class="rp-body hidden" id="rp-diff"><div class="rp-empty">加载中…</div></div>
    <div class="rp-body hidden" id="rp-ctx"><div class="rp-empty">加载中…</div></div>
    <div class="rp-body hidden" id="rp-mcp"><div class="rp-empty">加载中…</div></div>
    <div class="rp-body hidden" id="rp-plugins"><div class="rp-empty">加载中…</div></div>
    <div class="rp-body hidden" id="rp-sec"><div class="rp-empty">加载中…</div></div>
  </aside>

<div id="approve"><div class="box">
  <div class="hd" data-i18n="web.approve_title">需要你确认</div>
  <div id="ap-risk"></div>
  <div class="cmd" id="ap-cmd"></div>
  <div id="ap-reasons"></div>
  <div id="ap-blast"></div>
  <div id="ap-sugg"></div>
  <div class="acts">
    <button id="ap-deny" data-i18n="web.approve_deny">拒绝</button>
    <button id="ap-allow" class="allow" data-i18n="web.approve_allow">允许执行</button>
  </div>
</div></div>

<!-- Agent ask_user 提问弹窗 -->
<div id="ask"><div class="box">
  <div class="hd">Agent 想问你</div>
  <div class="q" id="ask-q"></div>
  <div class="opts" id="ask-opts"></div>
  <div class="free"><input id="ask-input" type="text" placeholder="自定义回答…" /></div>
  <div class="acts">
    <button id="ask-skip">跳过</button>
    <button id="ask-submit" class="primary">回答</button>
  </div>
</div></div>

<div id="mention"></div>

<div id="trust"><div class="box">
  <div class="hd" data-i18n="web.trust_title">信任此工作区？</div>
  <div id="trust-path" class="cmd"></div>
  <div id="trust-desc" class="rp-empty">首次打开该目录，请选择信任级别。信任级别决定 Agent 在此目录的权限边界。</div>
  <div class="lvls">
    <button class="lvl" data-lvl="trusted"><h4 data-i18n="web.trust_trusted">完全信任</h4><p data-i18n="web.trust_trusted_d">完整权限（仍受安全引擎约束），可执行 shell 与写操作。</p></button>
    <button class="lvl" data-lvl="limited"><h4 data-i18n="web.trust_limited">受限</h4><p data-i18n="web.trust_limited_d">只读与规划可用，shell 需每次确认。</p></button>
    <button class="lvl" data-lvl="untrusted"><h4 data-i18n="web.trust_untrusted">不信任</h4><p data-i18n="web.trust_untrusted_d">只读，禁止执行 shell 命令。</p></button>
  </div>
</div></div>

<div id="settings"><div class="sbox">
  <div class="shead"><span class="stitle" data-i18n="web.settings">设置</span><button class="sclose" id="settings-close" title="关闭">✕</button></div>
  <div class="sbody">
    <nav class="snav" id="settings-nav"></nav>
    <div class="scontent" id="settings-content"><div class="rp-empty">加载中…</div></div>
  </div>
</div></div>

<!-- ================= 视图容器 (full-area, 与 chat 三件套互斥) ================= -->
<!-- MotionHarness 节点编辑器: 左调色板 / 中画布 / 右检查器+项目面板 -->
<section id="view-mh" class="app-view" hidden>
  <div id="mh-banner" role="status" aria-live="polite"></div>
  <div id="mh-main">
    <aside id="mh-palette">
      <h3>节点调色板</h3>
      <div class="mh-pal-group">基础</div>
      <div class="mh-pal" data-type="Code" draggable="true"><span class="pn">Code</span><span class="pd">源代码片段</span></div>
      <div class="mh-pal" data-type="Highlight" draggable="true"><span class="pn">Highlight</span><span class="pd">高亮指定行</span></div>
      <div class="mh-pal" data-type="Typewriter" draggable="true"><span class="pn">Typewriter</span><span class="pd">逐字显示</span></div>
      <div class="mh-pal" data-type="DataFlow" draggable="true"><span class="pn">DataFlow</span><span class="pd">数据流箭头</span></div>
      <div class="mh-pal-group">媒体 / 可视化</div>
      <div class="mh-pal" data-type="Caption" draggable="true"><span class="pn">Caption</span><span class="pd">字幕 / 标注</span></div>
      <div class="mh-pal" data-type="Image" draggable="true"><span class="pn">Image</span><span class="pd">图片叠加</span></div>
      <div class="mh-pal" data-type="Chart" draggable="true"><span class="pn">Chart</span><span class="pd">柱/折线图</span></div>
      <div class="mh-pal" data-type="Caption2" draggable="true"><span class="pn">CaptionBar</span><span class="pd">底部字幕栏</span></div>
      <div class="mh-pal" data-type="Logo" draggable="true"><span class="pn">Logo</span><span class="pd">品牌水印</span></div>
      <div class="mh-pal-group">组合</div>
      <div class="mh-pal" data-type="Transition" draggable="true"><span class="pn">Transition</span><span class="pd">过渡 (淡入/滑动)</span></div>
      <div class="mh-pal" data-type="Background" draggable="true"><span class="pn">Background</span><span class="pd">背景渐变</span></div>
      <div class="mh-pal" data-type="Export" draggable="true"><span class="pn">Export</span><span class="pd">分辨率/帧率/编码</span></div>
      <div class="mh-pal-group">动效</div>
      <div class="mh-pal" data-type="Particles" draggable="true"><span class="pn">Particles</span><span class="pd">粒子爆发 (可错峰)</span></div>
      <div class="mh-pal" data-type="Kinetic" draggable="true"><span class="pn">Kinetic</span><span class="pd">动能排版 (逐字错峰)</span></div>
      <div class="mh-pal-group">模板</div>
      <div id="mh-template-list" style="font-size:11px;color:var(--muted);padding:4px 0;">加载中…</div>
    </aside>

    <div id="mh-canvas-wrap">
      <div id="mh-canvas-inner">
        <svg id="mh-svg"></svg>
        <!-- 节点 DOM 由 JS 动态注入 -->
      </div>
    </div>

    <aside id="mh-right">
      <div class="mh-rp-section" id="mh-inspector">
        <h3>检查器</h3>
        <div id="mh-inspector-body"><div class="mh-empty">未选中节点</div></div>
      </div>

      <div class="mh-rp-section" id="mh-project-panel">
        <h3>项目</h3>
        <div style="margin-bottom:6px;display:flex;gap:4px;flex-wrap:wrap">
          <button class="mh-btn" id="mh-btn-new-project" type="button">新建项目</button>
          <button class="mh-btn" id="mh-btn-refresh" type="button">刷新</button>
        </div>
        <ul id="mh-projects"></ul>
        <div id="mh-mhjson-info" class="mh-empty" style="margin-top:6px">未加载项目</div>
      </div>

      <div class="mh-rp-section" id="mh-timeline-panel">
        <h3>时间线</h3>
        <div style="display:flex;align-items:center;gap:6px;margin-bottom:6px">
          <span id="mh-tl-time" class="mh-tl-time">0.00s</span>
          <button class="mh-btn sm" id="mh-btn-tl-play" type="button" title="实时播放/暂停播放头">▶ 播放</button>
          <button class="mh-btn sm" id="mh-btn-tl-preview" type="button" title="按当前播放头时间渲染单帧">预览此帧</button>
        </div>
        <div id="mh-tl-tracks" class="mh-tl-tracks"></div>
        <input type="range" id="mh-tl-scrub" min="0" max="10" step="0.05" value="0" style="width:100%" />
      </div>

      <div class="mh-rp-section" id="mh-scene-section" style="flex:1;display:flex;flex-direction:column;min-height:0">
        <h3>场景代码 (src/scene.js)</h3>
        <div style="margin-bottom:6px;display:flex;gap:4px;flex-wrap:wrap">
          <button class="mh-btn primary" id="mh-btn-compile" type="button" title="从节点图生成 scene.js">生成 scene.js</button>
          <button class="mh-btn" id="mh-btn-save" type="button" title="保存到当前项目">保存场景</button>
        </div>
        <textarea id="mh-scene-js" spellcheck="false" placeholder="// 点击「生成 scene.js」从节点图编译; 或直接手写。&#10;// 必须 export default ({root,width,height,pixelRatio}) => ({ prepareFrame(time){}, dispose(){} })"></textarea>
        <div style="margin-top:8px;display:flex;gap:4px;flex-wrap:wrap">
          <button class="mh-btn primary" id="mh-btn-preview" type="button">预览 (关键帧)</button>
          <button class="mh-btn" id="mh-btn-render" type="button">渲染 MP4</button>
        </div>
        <div id="mh-job-status"></div>
        <div id="mh-media-out"></div>
      </div>
    </aside>
  </div>
</section>

<!-- 团队视图: GitHub 登录 + 协作黑板 -->
<section id="view-team" class="app-view" hidden>
  <div class="team-wrap">
    <aside class="team-side">
      <div class="team-card">
        <div class="tc-title">GitHub 账号</div>
        <div id="gh-status" class="gh-status">检测中…</div>
        <div id="gh-user" class="gh-user" style="display:none">
          <img id="gh-avatar" class="gh-avatar" alt="avatar" />
          <div class="gh-meta">
            <div id="gh-login" class="gh-login"></div>
            <div id="gh-id" class="gh-id"></div>
          </div>
        </div>
        <button id="gh-btn-login" class="rp-btn primary" style="display:none" type="button">使用 GitHub 登录</button>
        <button id="gh-btn-logout" class="rp-btn" style="display:none" type="button">登出</button>
      </div>
      <div class="team-card">
        <div class="tc-title">发布更新</div>
        <div class="field-row"><label>类型</label>
          <select id="tm-type">
            <option value="status">状态</option>
            <option value="artifact">产出物</option>
            <option value="result">结果</option>
            <option value="request">请求</option>
            <option value="feedback">反馈</option>
            <option value="progress">进度</option>
          </select></div>
        <div class="field-row"><label>接收者</label>
          <input id="tm-recipient" type="text" placeholder="* (广播) 或成员 id" /></div>
        <div class="field-row"><label>键</label>
          <input id="tm-key" type="text" placeholder="如 status:T1" /></div>
        <div class="field-row"><label>内容</label>
          <textarea id="tm-value" rows="4" placeholder="要共享的笔记/状态/结果…"></textarea></div>
        <button id="tm-btn-post" class="rp-btn primary" type="button">发布到黑板</button>
        <button id="tm-btn-clear" class="rp-btn danger" type="button">清空黑板</button>
        <div id="tm-banner" class="team-banner" style="display:none"></div>
      </div>
    </aside>
    <main class="team-main">
      <div class="team-main-head">
        <div class="tc-title">协作黑板</div>
        <div class="tm-meta"><span id="tm-count">0 条</span>
          <button id="tg-btn-open" class="rp-btn sm" type="button">团组</button>
          <button id="tm-btn-refresh" class="rp-btn sm" type="button">刷新</button>
          <label class="tm-auto"><input id="tm-auto" type="checkbox" checked /> 自动刷新</label></div>
      </div>
      <!-- 子视图切换: 协作黑板 / 共享任务板 (kanban) -->
      <div class="tm-tabs">
        <button id="tm-tab-board" class="rp-btn sm tm-tab active" type="button">协作黑板</button>
        <button id="tm-tab-tasks" class="rp-btn sm tm-tab" type="button">共享任务板</button>
        <button id="tb-btn-audit" class="rp-btn sm" type="button">审计</button>
        <span id="tb-stats" class="tm-meta"></span>
      </div>
      <div id="tm-pane">
        <div id="tm-messages" class="tm-messages"><div class="rp-empty">加载中…</div></div>
      </div>
      <!-- 共享任务板: 4 列状态 (todo/in_progress/review/done) + 新建表单 -->
      <div id="tb-pane" hidden>
        <div class="tb-new">
          <input id="tb-title" type="text" placeholder="任务标题" />
          <input id="tb-assignee" type="text" placeholder="被指派者 member_id" />
          <select id="tb-priority">
            <option value="low">低</option>
            <option value="normal" selected>普通</option>
            <option value="high">高</option>
            <option value="urgent">紧急</option>
          </select>
          <input id="tb-due" type="text" placeholder="截止 (如 2026-12-31)" />
          <button id="tb-btn-create" class="rp-btn sm primary" type="button">新建任务</button>
        </div>
        <div id="tb-banner" class="team-banner" style="display:none"></div>
        <div id="tb-cols" class="tb-cols"><div class="rp-empty">加载中…</div></div>
        <div id="tb-audit-pane" class="tb-audit" hidden></div>
      </div>
    </main>
  </div>
</section>

<!-- 媒体视图: Comfy-UI 式工作流队列 (t2i/t2v/i2v/tts/music 后台排队) -->
<section id="view-media" class="app-view" hidden>
  <div class="md-wrap">
    <aside class="md-side">
      <div class="team-card">
        <div class="tc-title">工作流</div>
        <div id="md-kinds" class="md-kinds">
          <button class="md-kind active" data-kind="t2i" type="button">文生图</button>
          <button class="md-kind" data-kind="t2v" type="button">文生视频</button>
          <button class="md-kind" data-kind="i2v" type="button">图生视频</button>
          <button class="md-kind" data-kind="tts" type="button">语音合成</button>
          <button class="md-kind" data-kind="music" type="button">音乐合成</button>
        </div>
        <div class="md-fields">
          <div class="field-row"><label>提示词</label>
            <textarea id="md-prompt" rows="3" placeholder="描述要生成的内容…"></textarea></div>
          <div class="field-row" id="md-fld-image" hidden><label>源图片 (i2v)</label>
            <input id="md-image" type="text" placeholder="media/seed.png 或绝对路径" /></div>
          <div class="field-row" id="md-fld-text" hidden><label>文本 (tts)</label>
            <textarea id="md-text" rows="2" placeholder="要朗读的文本…"></textarea></div>
          <div class="field-row" id="md-fld-freq" hidden><label>频率 Hz (music)</label>
            <input id="md-freq" type="number" value="440" /></div>
          <div class="field-row" id="md-fld-wave" hidden><label>波形 (music)</label>
            <select id="md-wave">
              <option value="sine">sine</option><option value="square">square</option>
              <option value="sawtooth">sawtooth</option><option value="triangle">triangle</option>
            </select></div>
          <div class="field-row" id="md-fld-dur"><label>时长 (秒)</label>
            <input id="md-duration" type="number" value="5.0" step="0.5" min="1" max="30" /></div>
          <div class="field-row" id="md-fld-ar" hidden><label>画幅</label>
            <select id="md-ar"><option value="16:9">16:9</option><option value="9:16">9:16</option>
              <option value="1:1">1:1</option><option value="4:3">4:3</option></select></div>
          <div class="field-row" id="md-fld-wh" hidden><label>分辨率</label>
            <input id="md-width" type="number" value="1024" style="width:46%" />
            <input id="md-height" type="number" value="1024" style="width:46%" /></div>
          <div class="field-row"><label>Provider / 模型</label>
            <div style="display:flex;gap:6px">
              <input id="md-provider" type="text" placeholder="auto" />
              <input id="md-model" type="text" placeholder="可选" /></div></div>
        </div>
        <button id="md-btn-submit" class="rp-btn primary" type="button">提交到队列</button>
        <button id="md-btn-graph" class="rp-btn" type="button" style="margin-top:6px;width:100%"
          title="在节点图编辑器中用连线搭建 Comfy-UI 风格工作流 (左调色板/中画布连线/右检查器)">打开节点图编辑器 ↗</button>
        <div id="md-banner" class="team-banner" style="display:none"></div>
      </div>
      <div class="team-card">
        <div class="tc-title">队列 <span id="md-stats" class="tm-meta"></span></div>
        <button id="md-btn-clear" class="rp-btn sm" type="button">清理已完成</button>
      </div>
    </aside>
    <main class="md-main">
      <div id="md-queue" class="md-queue"><div class="rp-empty">加载中…</div></div>
    </main>
  </div>
</section>

<!-- GitHub 登录弹窗 -->
<div id="gh-modal" class="gh-modal" hidden>
  <div class="gh-modal-card">
    <div class="gh-modal-title">GitHub 设备授权</div>
    <div id="gh-modal-body" class="gh-modal-body">正在申请设备码…</div>
    <div class="gh-modal-actions">
      <button id="gh-modal-close" class="rp-btn" type="button">关闭</button>
    </div>
  </div>
</div>

<!-- 团组面板 (v0.4.2): 本地团队 + 供应商/模型授权互通 -->
<div id="tg-panel" class="tg-panel" hidden>
  <div class="tg-head">
    <div class="tg-title">团组 <span class="tg-badge">v0.4.2 · 纯本地</span></div>
    <button id="tg-btn-close" class="rp-btn sm" type="button">收起</button>
  </div>
  <!-- 未创建态 -->
  <div id="tg-empty" class="tg-empty">
    <div class="rp-empty">还没有团组。创建一个团组, 最多 100 人共享供应商/模型 (授权需 key 所有者批准, 时限≤3月)。</div>
    <div class="tg-create-row">
      <input id="tg-name" type="text" placeholder="团组名称" />
      <input id="tg-owner" type="text" placeholder="团主 member_id" />
      <button id="tg-btn-create" class="rp-btn primary" type="button">创建团组</button>
    </div>
    <div id="tg-banner" class="team-banner" style="display:none"></div>
  </div>
  <!-- 已创建态 -->
  <div id="tg-body" class="tg-body" hidden>
    <div class="tg-cols">
      <!-- 成员 -->
      <div class="team-card">
        <div class="tc-title">成员 <span id="tg-mcount" class="tg-mcount"></span></div>
        <div id="tg-members" class="tg-list"></div>
        <div class="tg-add-row">
          <input id="tg-m-id" type="text" placeholder="member_id" />
          <input id="tg-m-role" type="text" placeholder="role (member/admin)" />
          <button id="tg-btn-addmember" class="rp-btn sm" type="button">添加</button>
        </div>
      </div>
      <!-- 供应商 -->
      <div class="team-card">
        <div class="tc-title">供应商凭证 (团主登记, 仅存指纹)</div>
        <div id="tg-providers" class="tg-list"></div>
        <div class="tg-add-row">
          <input id="tg-p-id" type="text" placeholder="provider_id" />
          <input id="tg-p-fp" type="text" placeholder="key 指纹" />
          <button id="tg-btn-regprovider" class="rp-btn sm" type="button">登记</button>
        </div>
      </div>
      <!-- 授权 -->
      <div class="team-card">
        <div class="tc-title">供应商授权 (≤90天)</div>
        <div id="tg-grants" class="tg-list"></div>
        <div class="tg-add-row">
          <input id="tg-g-prov" type="text" placeholder="provider_id" />
          <input id="tg-g-member" type="text" placeholder="member" />
          <input id="tg-g-days" type="number" placeholder="天数" min="1" max="90" />
          <button id="tg-btn-issuegrant" class="rp-btn sm" type="button">签发</button>
        </div>
      </div>
    </div>
    <!-- 能力矩阵 -->
    <div class="team-card">
      <div class="tc-title">Agent 能力矩阵 <span class="tg-mcount" id="tg-ccount"></span> <span class="tg-hint">融合多家 Agent 核心理念</span></div>
      <div id="tg-caps" class="tg-caps"></div>
    </div>
    <!-- 今日新增: 专家团 (ZCode 风格图标+动画) + Agent-of-Agents 图标 -->
    <div class="team-card">
      <div class="tc-title">今日新增 <span class="tg-hint">专家团 · 借鉴 ZCode 图标动画 · 各后端 Agent 图标</span></div>
      <div class="tg-caps">
        <div class="tg-cap" style="grid-column:1/-1">
          <div class="tg-cap-name" style="margin-bottom:6px">🧩 专家团 (12 位预置专家)</div>
          <div id="nx-experts" class="nx-row"></div>
        </div>
        <div class="tg-cap" style="grid-column:1/-1">
          <div class="tg-cap-name" style="margin-bottom:6px">🤖 Agent-of-Agents 后端 (10 家适配器)</div>
          <div id="nx-agents" class="nx-row"></div>
        </div>
      </div>
    </div>
  </div>
</div>

"""
