# Tuan Web 工作台 · 迭代轮（样式 / 手感 / 交互 / 动画）

**一句话**：保留 Tuan 自身设计语言、能力、logo 与 CLI 接线，只把表现层重做一遍——
空间按一条阅读轨重排，控件共用一套曲线，逻辑交互补上 Claude Desktop 式操作语义，
动画按 DeepSeek Harness 0.4 那套「长出来 / 收回去」的节奏标定。

## 交付物

| 文件 | 作用 |
|---|---|
| `tuan_cli/web/_frontend_iteration.py` | 迭代层：`ITERATION_CSS` + `ITERATION_JS` + `apply_iteration()` |
| `tuan_cli/web/frontend.py` | 注入链接入（仅两行改动） |
| `docs/preview/工作台_迭代优化.html` | 注入后的完整页面，双击即可离线查看 |
| `tests/test_web_workbench_iteration.py` | 本轮静态契约守护 |

## 保留项（明确不动）

- **设计语言**：和纸玻璃、`--r-brand:3px` 雕版方框、中国红 `--danger:#C8161D`、
  墨色四级 `--ink-*`、`--glass-*` 液态玻璃叠层、三套字体骨架。
  `:root` 与 `html[data-scheme="dark"]` 两块冻结令牌**逐字节未动**；
  迭代层只在 `html` 上挂派生 `--tm-*`，不新增 `:root{` 定义。
- **能力**：四块看板、会话三能力（分叉 / 暂存 / 删除）、审批 / 提问 / `/undo`、
  转录密度、工作模式、斜杠命令、CUA 面板、粒子主视觉，一律沿用宿主逻辑。
- **logo**：`--tuan-logo` / `--tuan-logo-raw` 的 base64 与字标不碰。
- **CLI 接线**：不注册、不调用、不伪造任何 `/api/*` 端点；迭代层脚本里
  `/api/` 出现次数为 0。所有操作通过点击宿主既有控件复用到原有链路。
- **单一真源**：`FRONTEND_HTML == DESKTOP_FRONTEND_HTML`，CUA 面板仍是
  最后一个裸 `<script>` 块；竖屏页 `_frontend_phone.py` 本轮不注入。

## 一、样式与空间布局再设计

保留 `display:flex` 的 `.app` 骨架，只重排「列内节奏」：

- **一条阅读轨** `--tm-rail`：`convo-inner` 与 `composer` 共用同一宽度与中心线，
  消除此前消息列与输入框的错位；滚动区补 `scroll-padding-block`。
- **控件分组**：顶栏用间距与发丝边分层，`mode-seg` 收成 2px 内衬的分段控件；
  侧栏分组、会话行、页脚按 4px 倍数阶梯重排呼吸。
- **可拖拽右栏**：dock 增加 6px 拖拽柄（`role="separator"`，支持方向键 ±16px），
  宽度 288–560px 只写内联宽度，不改宿主 `dock-closed` 等 class 契约；
  拖动停手 150ms 后落盘，窄屏（<900px）自动跳过。
- **3px 雕版方框** `.tm-seal` 供新控件复用，不引入新圆角语言。
- 暗色下 `--tm-ring` / `--tm-ink-hi` 走 `--moss` 与 `--surface` 派生，
  不出现黑色分隔线。

## 二、操作手感（微交互 / 控件）

全部控件共用一套曲线，零特异性 `:where()` 只补过渡、不覆盖宿主高优先级状态：

| 动作 | 时长与曲线 |
|---|---|
| 颜色 / 位移 | 130ms `--tm-ease` |
| 阴影 / 缩放 | 230ms `--tm-ease` |
| 按下回弹 | `scale(.985)`，130ms 弹簧 |
| 焦点环 | 墨绿发丝双环 `--tm-ring`（非陶土色） |

补的微交互：侧栏行 / 菜单行 hover 右移 1px，图标 hover 上浮 1px，
pill hover 抬一层阴影，composer 聚焦时上缘扫一次墨绿光边（380ms，只扫一次）。

## 三、逻辑交互：Claude Desktop 操作语义映射

只**补缺**，不重复宿主已占用的 `mod+N/B/I/K/L/?` 与 `mod+/`，
且尊重 `defaultPrevented`；全部经 `.click()` 落到宿主控件上。

| Claude Desktop 操作 | 本轮落点 |
|---|---|
| 多会话并列、`Ctrl+Tab` 循环 | `Ctrl+Tab` / `Ctrl+Shift+Tab` 在 `.sess` 间循环，复筛选暂存档 |
| 旁聊分支 `⌘;`（带上下文、不回写主线程） | `mod+;` 走宿主「从此分叉」：新增会话，原会话不动 |
| Verbose / Normal / Summary 三视图 | `mod+Shift+D` 循环 `densityPill`（正常 / 详细 / 摘要），只改可见程度 |
| 拖拽布局 / 右侧 Workspace 面板 | dock 宽度拖拽 + 页签切换错峰与 240ms 会话上浮 |
| 视图直达与回到输入 | `mod+1..4` 工作模式，`mod+E` 聚焦 composer |
| 快捷键总览 `⌘/` | 宿主 `?` 与 `#hk` 已有，不重复注册 |

## 四、动画细节：DSH 0.4 节奏标定

参考 0.4 系列的「长会话流畅度」与社区动效层的参数口径，**只借节奏与物理，
不引入 dsh 契约符号**（无 `data-chat-motion` / `__DSH_*` / `@scope`）。

| 场景 | 标定 |
|---|---|
| 对话行生长 | 0 高度沿曲线长出（首帧 0px），340ms；只在活跃轮次播放，历史 / 上翻 / 切回旧会话不重播 |
| 行内横向归位 | 220ms，用户行右 6px / 其余左 6px；不做淡入、不做纵向位移与缩放 |
| 折叠 | 开 340ms / 关 260ms，内容淡到 .3；高度差 <1.5px 直接落位 |
| 浮层 | 上浮 + 缩放入场 200–260ms，150ms 幽灵克隆退场；宿主已有动画时让位，同层 500ms 不重播 |
| 发送 | 草稿沿曲线滑出、光边扫一次、呼吸占位行等待第一个字、回答行由生长曲线揭示 |
| 等待第一个字 | 1.9s 呼吸占位行，真正开始输出即摘除，12s 兜底 |
| 会话切换 | 对话区 240ms 上浮（只 `translate`，不整树淡入） |
| 平滑跟随 | 只改 `convo-inner` 的视觉 `translate`，不改真实 `scrollTop`；90ms 时间常数、位移上限 360px，用户上滚 / 滚轮 / 触摸立刻中止，回合结束还原 |
| 模型标签换字 | 2.5px 模糊位移，下拉逐行错峰（18ms 递增） |
| 全局 | `--tm-scale` 动效强度 0.5–1.5；`prefers-reduced-motion` 或关总开关时只留静态外观 |

工程约束与 0.4 社区实践一致：能力（WAAPI / ResizeObserver / rAF / matchMedia）
挂监听前先探测；宿主选择器改名只会降级为「没有动画」，不报错不坏布局；
诊断默认零成本（不采样、不留环形缓冲、不写存储），仅 `M.diagnose(true)` 时开启。

## 五、注入链与降级

```
_frontend_preview.PREVIEW_FRONTEND_HTML
  → apply_iteration()          # 样式进 </head> 前，控制器进 </body> 前
  → _inject_panel(CUA_PANEL_HTML)
  → frontend.FRONTEND_HTML     # server.py GET / 下发
```

两份内容带 `data-tm="iteration"` 属性，因此不进入既有守护测试的
`<style>` / `<script>` 裸标签切片与 `rfind("<script>")` 约定；
`apply_iteration` 幂等、锚点缺失时按最保守方式追加、绝不抛。

## 六、验证

- 迭代层脚本 `node --check` 通过；注入后 2 个裸 `<script>` 块同样通过。
- CSS 花括号平衡（114/114）；迭代层 `:root{` 计数 0；CSS 265 行 / 控制器 490 行。
- 真实 Chromium（`file://` 离线态，1600×1000）实测：
  `window.__TUAN_ITERATION__` 激活，10 个控制器全部挂载，`.tm-stage`、
  `--tm-rail`、拖拽柄生效；`pageerror` 0（只有离线预览固有的 `file:///api/*`
  CORS console 提示，基线与迭代页一致）；`Ctrl+E` 焦点回到输入框、
  `Ctrl+Shift+D` 密度「正常 → 详细」、`Ctrl+3` 经宿主控件触发（离线态宿主
  不开放非 Chat 模式，属既有能力边界）；搜索面板浮层正常，
  交互后 `.tm-ghost` / `.tm-breath` / `.tm-pop-in` 残留均为 0。
- 冻结令牌哈希、`FRONTEND_HTML == DESKTOP_FRONTEND_HTML`、CUA 面板末位、
  `__SESS__` / `__PANELS__` / 端点冻结面等既有契约无回归
  （改动前后 61 通过 / 113 失败完全一致；这 113 项是 main 分支上
  `test_web_ui_audit_hardening.py` 等套件守护旧版原型的**既有基线失败**，
  与本轮无关，未做任何改动以掩盖）。
- 迭代层内 `__DSH_` / `@scope(` / `data-chat-motion` / `/api/` / 外链 URL 均为 0。
