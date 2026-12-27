# Web 工作台界面审计修复（截图硬清单）

**范围**：`tuan web` 呼出的横屏/桌面工作台（`tuan_cli/web/_frontend_preview.py`）与注入的后台 CUA 胶囊（`tuan_cli/web/_frontend_cua.py`）。
**硬约束**：设计令牌冻结——`:root{}` 与 `html[data-scheme="dark"]{}` 两大真源块与修复前字节一致（`tests/test_web_ui_audit_hardening.py` 用 SHA 固定），未新增 `:root` 定义；只做页面布局、样式、字体微调、文案与交互修复。

## 一、状态源统一（P0，最高优先级）

新增 **统一状态中心** `#statusCenter`（顶栏下方）：连接态、Git 状态、待审批、未就绪项、后台任务、状态明细，全部由单一 `ST` 对象渲染。主区 `#greet` 直接复用状态中心的标题，不再各说各话。

| 清单项 | 处置 |
|---|---|
| 1 暂无会话 vs 继续上次·4 个会话 | 会话数从侧栏 `.sess` 实时采集；为 0 时欢迎卡改「暂无历史会话 · 可新建」，并禁用归档按钮 |
| 2 工作区已就绪 vs 16 项未就绪 | 未就绪数从右栏状态条聚合，状态中心与 `#greet` 同步显示「部分数据未就绪 · N 项」 |
| 3 0 / 1M 与「已连接 · 1」语义 | cfoot 改「上下文 0 / 1M token（本会话）」；文件面板 `ctxUsed` 同源；纯数字 api_version 规范成「已连接 · API v1」 |
| 4 后台胶囊与已就绪冲突 | 后台任务数由 CUA 徽标驱动，纳入状态中心；胶囊点击直接打开后台面板 |
| 5 空态垃圾桶可点 | 无会话时 `#sbArchive` 禁用 + 提示「暂无会话可归档」 |

## 二、安全卖点站 C 位（P1）

- 中央重复胶囊组删除，换成 **安全 CTA**：待审批确认（带数量角标）、聚焦改动面板·宽 diff、撤销整轮·3 个文件、运行本地安全基准。
- 审批 / 安全页签加待办角标；状态中心有待审批 chip 可直达。
- `auto` → 「权限 auto」、`high` → 「思考 high」、`L0` → 「L0（无隔离）」；薄Harness → 「模型可见面」。
- 发送键空输入置灰（流式停止态不禁用），视觉焦点从绿色箭头移到安全入口。
- diff 删除行补「风险降低 · 已移除 yolo 绕过检查」语义说明。

## 三、右侧改动 / 安全面板（P1）

- 页签溢出：7 个低频页签收进「更多 ▾」下拉，窄栏自动折叠；黑话页签改名并加 tooltip。
- 明确标注「**变更摘要**（自然语言概述，非逐行代码 diff）」；行号 + `+`/`−` 文本标记 + 左侧色条，不再只靠颜色；字号 11→12px。
- 每张文件卡加展开/收起、复制路径；`ledger.py` 默认折叠但给摘要，不再是空卡片。
- 「一键撤销整轮」主按钮 + 可逆性区第二个按钮，均触发 `/undo` 并明示**回滚范围**：3 个文件 / 3 次写入；「撤销不了什么」写清 shell 副作用不做字节快照、远端副作用标 EXTERNALLY_IRREVERSIBLE、/undo 非密码学防篡改。
- 「宽 diff 审阅」把右栏从 340px 拉到 760px（中央让位），宽模式下顶栏/状态条/cfoot 自适应，页签自动展开。
- 未就绪提示升级为状态横幅 + 可展开明细（逐条端点 + 是否阻塞安全判断的口径）。

## 四、信息架构、可读性与输入区（P2）

- 路径重复：中央 `greet-sub` 去掉路径，cfoot 改显示 Git 分支与未提交改动，状态中心也带 Git chip。
- `⌄` 换 chevron 图标；`⌘K` 按平台自适应 `Ctrl K`；demo 文案分工（状态中心=连接态、cfoot=不调用模型、model pill=无模型）。
- 设置齿轮两处加「同一入口」说明；顶栏图标补可读 title / aria-label；模式选中态加强。
- 关闭右栏给出去哪恢复的明确提示。
- 次级信息字号/颜色微调（`--muted`/`--ink-2` 引用令牌，不修改令牌值）；图标按钮补 title；输入 placeholder 提示 `/` 与 `@`。
- 演示模式横幅说明「不会调用模型、不写入账本」；基准按钮有结果承接提示并聚焦安全页签。

## 五、后台 CUA 胶囊

胶囊文本由 `badge()` 随状态刷新：显示运行中的任务名与进度（`step/total` 或 `progress%`），忙碌时出现「急停」可直接取消（键盘可聚焦），不再只有一个状态点。

## 六、验证

- 新增契约测试 **25 passed**（令牌冻结哈希、状态中心、CTA、宽 diff、页签、术语、composer、CUA 胶囊）。
- 合并串行（18 文件）**709 passed, 2 skipped, 1 既有红项**（`_run_fused`，main 与分支都缺该方法）。
- Web 相关集合 **210 passed, 5 skipped, 6 failed**：6 项在修复前树上逐条复现为既有红项（粒子算法取 `_scripts()[-1]` 命中注入的 CUA script、生成器 self_check、api_contract 新增 `ultrareview`、契约快照、`[::1]` 两份 `is_loopback` 实现不一致），非本轮回归。
- 无头 Chrome 交互复验：状态中心/greet 一致、发送禁用与启用、宽 diff 759px 且中央让位、更多菜单切面板、状态明细展开、卡片展开收起、撤销范围提示、页签折叠与展开，均通过；`file://` 下 CUA `/api/cua/status` 的 CORS 报错是离线预览既有行为。
- `node --check` 主脚本与 CUA 脚本通过；CSS 花括号平衡；静态 DOM ID 唯一。

## 七、完善轮（UI-audit 2）

在首轮基础上继续收紧交互风险与信息密度，**设计令牌仍零改动**：

- **中央空态改安全信息卡**：点阵 TUAN 之下增「安全基线 / 待办与风险 / 本轮可逆性」三卡，数值全部从状态中心 DOM 读取（不建第二状态源）；营销式落地页变为可读的安全态势摘要。
- **专注审阅模式**：改动栏吃掉剩余宽度（实测 875px），中央只留 300px 对话列；隐藏空态信息卡与 CTA，Esc 或「退出专注审阅」还原；顶栏在窄列下隐藏工作模式/主题等次要控件并 `overflow:hidden`，修掉内容溢出到改动栏的实锤。
- **更多菜单当前面板指示**：选中低频面板时「更多 ▾」变为该面板名并高亮，菜单项同步 active，切回主栏页签自动复位；Esc 分层关闭菜单再退审阅。
- **完整响应式阶梯**：1100 / 900 / 640 / 420 四档；窄屏侧栏变抽屉、首次进入自动收起一次、顶栏汉堡出现，dock 继续交给主脚本既有固定抽屉逻辑（不抢语义），状态中心与 CTA 逐级精简。五档视口实测 `scrollWidth == innerWidth`，无横向溢出。
- **窄栏 diff 折行**：默认 340px 栏下长行不再硬截断（`pre-wrap` + `anywhere`），文件名上限放宽；改动栏底部留白避免后台胶囊压住「撤销不了什么」。
- **可访问性**：chip/btn/tab 补 `focus-visible` 轮廓与 aria 标签；状态明细附「状态源」脚注。
- **后台胶囊降级**：后端缺 `step/total/progress` 时如实写「进度未知」，不把缺失伪装成 0%。
- **观察器自触发修复**：完善轮第一版因无条件 `textContent=` 回写配合 `MutationObserver` 造成页面挂死（无头 Chrome 导航超时），改为等值 guard + 回调自锁后恢复；此为该轮自身回归，已补契约断言。

**验证**：契约测试 **38 passed**（首轮 25 + 完善轮 13）；完善轮交互复验 22 项全通过、无 `pageerror`；`node --check`、CSS 花括号、静态 DOM ID 唯一均通过。

## 八、交互可达性轮（UI-audit 3）

用无头 Chrome 做**几何级**交互审计（此前两轮只验 class，没验元素是不是真的在视口里），找到 15 个问题：

**P0 更多菜单在任何视口都点不出来**：`#dtabMenu` 是 `.dock-tabs` 的**兄弟节点**，`position:absolute;top:100%` 相对全高祖先 → 1440×900 下 `top=900`（正好视口底）、`bottom=1115`；窄屏更被 dock 的 `transform` 带出视口（`left=550 > vw=390`），即使 dock 打开仍在 `top=780 = vh`。改 `position:fixed` 后发现第二层根因——`.dock` 自身的 `backdrop-filter` 会创建 containing block，fixed 子元素仍被按 dock 左上角偏移（`left=2362`）。最终把菜单**挂到 body**，打开时按 `#dtabMore` 的 rect 计算并 clamp 到视口，补 `max-height` / 滚动 / `z-index:9600`。三档视口（1440 / 390 dock-open / 1000×420 矮视口）实测全部 `inView=true`。

**其余 14 个**：菜单无 `max-height`/滚动、`z-index:40` 低于后台胶囊 9200；6 个状态 chip 热区仅 20–21px（WCAG 2.5.8 要求 24×24）；13 个设置开关无 `role="switch"`/`aria-checked`/`aria-label`；`#statusCenter` 以 `role=status aria-live=polite` 全量播报 114 字符，任何子树变更都重复播报；窄屏/深色下 `.sc-chip` 10px、`.sc-src` 10.5px 过小；119 个按钮无 `type`；卡片 toggle/copy 只有 `title` 无 `aria-label`；`#dtabMore` 缺 `aria-haspopup`/`aria-controls`、Esc 关闭不还原焦点；`.sc-src` 深色下 `--muted` 对比度偏低；`#scDetail` 缺 `aria-expanded` 初值；菜单缺 `role=menu` 与方向键循环（本轮第一版还因分支顺序写错让 ArrowDown 被 Escape 的早退挡掉，已修）；**上一轮本地的三处视觉微调（`.dock-scroll` 底部留白 / cbar 换行 / 卡片名 130px 上限）实际未随分支落地**，本轮补回。

**修法**：一个独立 IIFE 完成菜单 hoist + 定位 clamp + 焦点/键盘 + a11y 属性批量补齐（全部从既有 DOM 读，不建状态源），CSS 只追加规则、覆盖新增层自身规则，**设计令牌仍零改动**。

**验证**：契约测试 **50 passed**（前两轮 38 + 本轮 12）；UI3 交互复验 22 项全通过、0 `pageerror`；首轮 21 项 + 完善轮 18 项复验零回归；`node --check` / CSS 括号 / 静态 DOM ID 唯一均通过。核实「撤销不了什么」在滚动到底后与后台胶囊不重叠（`bottom=819.8 < fab.top=838`），非遮挡缺陷。

## 九、浮层可达性轮（UI-audit 4）

把审计面从「改动栏浮层」扩到**全部浮层**（会话搜索、视图菜单、快捷键帮助、斜杠命令、状态明细），用无头 Chrome 逐档量几何、层级与可访问性树，确认 **13 个问题**：

**P0 斜杠命令面板永远看不全**：23 项、881px 高、`overflow:hidden`、无 `max-height`，`bottom:calc(100% + 8px)` 上浮后 1440×900 下 `top=-132`（顶部 3 项被切，第一可见项是 `/plan`），390×780 下 `top=-272` 更严重。已加 `max-height:min(52vh,420px)` + 滚动 + sticky 表头，三档视口实测 `inView=true`、`hidden=0`、可滚动。

**P0 层级倒挂**：`#dtabMenu`(9600) 与后台胶囊(9200) 反盖在 `.hk`(52) / `#viewMenu`(31) / `#palette`(30) 之上；实测先开更多菜单再按 `?`，菜单仍 `display:grid` 且盖在快捷键遮罩上。已建单一层级真源：`hk 9800 > viewMenu 9760 > palette 9750 > dtabMenu 9550 > fab 9200`，并在打开任一模态时收起不该并存的浮层。

**P0 隐藏浮层仍在可访问性树里**：三个 `opacity:0;pointer-events:none` 浮层（含 `aria-modal="true"` 的会话搜索）都缺 `aria-hidden` / `visibility`，屏幕阅读器会读到未打开的内容。已补 `visibility:hidden` + 由 body class 单向推导的 `aria-hidden` 同步。

**P1**：420 矮视口下 `#viewMenu` 452px(`bottom=504`) 与填充后的 `#palette` 429px(`bottom=472`) 溢出视口，已加高度上限与滚动；`.hk` 缺 `role=dialog`/`aria-modal`/标签、`#viewMenu` 缺 `role=menu` 与 6 个 `menuitem`；`.hb-t`/`.vm-label`/`.sl-head` 10.5px 过小（深色下 `.hb-t` 对比度仅 4.62）统一提到 11px 并换 `--ink-2`；左上 `v0.5.5` 与 README / `pyproject.toml` 的 `0.5.6` 漂移，改为 `v0.5.6`。

**如实撤回**：状态明细 139 字符 / 84px 实测 `scrollHeight==clientHeight`，`#scList` 已有 168px 上限与滚动，不是缺陷；基准按钮已有 `#benchResult` 承接（如实写「离线预览无实测数据，运行 `tuan safe bench` 可在本地复现」），清单 43 已闭合；palette 连续 6 次 Tab 未逃逸出模态，焦点管理已足够；后台胶囊与右栏文本几何上无重叠（`.dock-scroll` 底部留白生效），截图里的"嵌字"是相邻行视觉错觉。

**验证**：契约测试 **62 passed**（前三轮 50 + 本轮 12）；UI4 交互复验 24 项全通过、0 `pageerror`；前三轮复验零回归；`node --check` / CSS 括号 / 静态 DOM ID 唯一均通过。**设计令牌仍零改动**。

## 十、多轮对抗审计收口（攻击轮 A–G）

连续做了 7 轮无头 Chrome 攻击（状态源篡改、浮层/键盘组合、极端内容/极小视口、输入区注入、真实状态链路、精确复核、干净序列），**确认 12 个真问题并统一修掉**。先说打不动的部分：批准一次 → 待办归零、16 项未就绪 → 全链路同步、会话清空 → 归档禁用、后台 busy → 计数与标题同步、XSS 形状注入斜杠/搜索 → 无 innerHTML 注入、主题切换后菜单 clamp、连续开关 20 次菜单、六档视口无溢出——前四轮的状态源与浮层收口**确实有效**，多处「疑似分裂」经精确诊断为探针形状错误（`data-ap` 实际是 `allow`、panel 名是 `approve`、DOM 篡改与闭包 ST 的对抗最终收敛），如实撤回。

**P0 320×480 横向溢出 40px**：`.cbar` 内 `modelPill`(120) + `send` 把右沿撑到 360（`docSW=360 > vw=320`），浅色/深色双态同样。420 断点下 cbar 改换行、模型 pill 可伸缩省略、send 右对齐、容器 `overflow-x:hidden`；修复后 `docSW=320`、`cbarSW==cbarCW==302`。README 自称 320dp 支持，这条最实。

**P0 模态互斥与背景 inert**：斜杠面板开着用 Ctrl+K 打开会话搜索，两浮层同时 `visible`（`enforceExclusive` 只管 hk/palette）；且 `aria-modal="true"` 的模态打开时 fab/顶栏/侧栏仍 `pointer-events:auto`。新增由 body class 单向派生的 `modal-open`，禁用背景容器指针事件、同时收起斜杠面板；模态自身是 body 直接子元素不受影响，Esc 后自动恢复。

**P1**：Esc 在输入框内被 UI3 capture handler 抢焦点（实测焦点从 `#inp` 被移到 `#dtabMore`），补输入控件判断；320 下斜杠面板顶部盖住状态中心 31px，窄屏高度上限收到 `min(38vh,210px)`（实测 `slashT=113 == statusB=113`，重叠 0）；600 字符任务名把胶囊撑到 270px，`max-width:min(60vw,240px)` + 文本省略（实测 240px、ellipsis）；状态明细超长文本 `scrollWidth=7952` 只能横向滚，改为折行 + 隐藏横向滚动（320 下 `sw==cw==320`）；Linux 下 7 处 `⌘` 硬编码（palette 页脚 + 6 个 kbd），页脚改中性 `Esc 关闭`、kbd 按平台运行时替换（实测 mac=0 / ctrl=6 / `⌘K` 残留 0）。

**P2**：`.sess-sub` 10.5px / 对比度 4.58 贴 AA 下限，提到 11px 并换 `--ink-2`；320 状态中心折行两行、`scDetail` 独占第二行，补 `row-gap` 与 `.sc-sp` 折行占位；**验证轮新发现**：专注审阅/宽 diff 改变 dock 宽度但不触发 `resize`，`fold()` 不重算 → 退出审阅后 `tabs-folded` 丢失、7 个低频页签回到窄栏（清单 13 的硬伤复活）。给 `fold()` 加等值 guard + 观察 body class，干净序列实测 `tabs-folded` 全程保持。

**验证**：契约测试 **74 passed**（前四轮 62 + 本轮 12）；收口轮复验 22 项全通过、0 `pageerror`；前四轮 21+18+22+20 项零回归；干净序列复核宽 diff 759 / 专注审阅 875 / Esc 一次退出；`node --check` / CSS 括号 / 静态 DOM ID 唯一均通过。**设计令牌仍零改动**。

**如实标注**：`verify_atk` 里「回归 宽 diff」读到 1139 是探针顺序（前一步 Esc 被分层菜单消费，专注审阅未退出）造成的视错觉，干净序列已证明功能正常；`ST.bg` 从 CUA 注入面板的 `#tcBadge` 读、FAB 文本只读不写，属既有设计而非双状态源；模态互斥是 body-class 级收口，不等价于完整 focus-trap。

## 十一、攻击收口第二轮（H–L 轮）

又做了 5 轮攻击（三状态叠加与审批 deny/suggest、9 档极端视口矩阵、内容注入与卡片全展开、键盘导航深度、精确复核），**确认 4 个真问题**并修掉。打不动的部分：三状态叠加（16 未就绪 + 1 待审批 + 1 后台）标题/明细/角标/优先级全对；deny/suggest 链路把待办归零；9 档视口（280×600 ~ 2560×1440，含 640 横 / 1920 矮）无横向溢出、菜单全 `inView`；审批命令 900 字符正常折行不溢出；深色下六类新增文本对比度 6.63–14.42；模态与专注审阅叠加、Esc 分层、`scDetail` aria 同步均正常。

**P0 未就绪清单撑破整页**：16 项里有一条 900 字符的长项，`.feed-row` 无折行也无溢出裁剪，`scrollWidth=6210` 层层冒泡到 `.dock` / `.main` / `.app`，最终 `documentElement.scrollWidth=7323`（整页横向滚 7323px）。这是清单 20「可展开清单」的真实缺陷。给 `.feed-bar` / `#feedList` / `.feed-row` 加 `overflow-wrap:anywhere;overflow-x:hidden;min-width:0`，实测 `docSW=1440`、`feedSW==feedCW==339`、`rowSW==rowCW==315`，明细仍 584/167 可滚。

**P1 后台真源变化后 FAB 不同步**：`#tcBadge` 是 `collect()` 的 bg 唯一真源；离线降级时 CUA 面板的 `badge(s)` 不会跑，真源变「后台执行中」后状态中心已是「后台任务 1」，胶囊仍「空闲」、急停 `none`、`busy` class 与 dot 全无 —— 状态分裂的实锤。新增单向同步器：只在 FAB 文本仍是离线默认串时按真源派生「运行中 · 进度未知」/「降级 · 进度未知」/「空闲」并同步急停、busy、dot、title；一旦 CUA 面板写过任务名/进度就交还控制权。**验证轮抓到自身回归**：第一版用「FAB 文本不含空闲/就绪」判定面板接管，结果同步器写完「运行中」后把自己锁死，真源恢复仍显示运行中；改为 `lastOwn` 去重游标区分「自己写的」与「面板写的」，实测恢复后 `后台操作 · 空闲`、急停 none、busy false，降级态文案正确，面板接管场景不被覆盖。

**P2 `role=menu` 缺键盘语义**：`#dtabMenu` 内 Tab 遍历 6 项后逃逸到 `navToggle`/`newSession`/`openPalette`；`#viewMenu` 方向键完全无效（焦点留在「更多 ▾」）。补菜单内 Tab/Shift+Tab 循环（触发按钮也在循环池内）、视图菜单打开时焦点进第一项与方向键循环；实测 Tab 10 次 / Shift+Tab / 9 次 Tab 均只在菜单与触发按钮间循环，视图菜单方向键依次命中 Chat → Team · 多 Agent → Cowork · 人机共创 → Comfy · 视频与动画。

**验证**：契约测试 **83 passed**（前五轮 74 + 本轮 9）；第二轮复验 16 组全通过、0 `pageerror`；既有五轮 21+18+22+20+22 项零回归；`node --check` / CSS 括号 / 静态 DOM ID 唯一均通过。**设计令牌仍零改动**。

**如实标注**：`escaped:1` 的几处是焦点落在循环池内的触发按钮「更多 ▾」/「视图」，不是逃逸到背景；`H7` 模态时用 DOM click 展开状态明细属于绕过 `pointer-events` 的程序性调用，真实用户点不到；`L1` 审批命令 900 字符正常折行，`J2` 早先读到 `sw=0` 是探针没切到 approve 面板。

## 十二、攻击收口第三轮（M–O 轮）

再做 3 轮攻击（动态消息/会话操作/主题/后台面板组合、焦点与语义精确复核、focus trap 全貌），**确认 5 个真问题**。打不动的部分：发送消息与流式生成、连续 8 条消息、新建/归档会话、主题双态、后台面板 320 适应、9 档视口、斜杠方向键与 Enter（真实焦点下 `cur 0→1`、激活 `/approvals`）、hk 内 Tab 20 次不逃逸、视图菜单方向键、卡片折叠 `display:none` 有效——均正常。

**P1 `aria-modal=true` 的会话搜索没有焦点闭环**：`#palette` 里 Tab 遍历 8 项后跑到分类设置弹窗的「账号与用量」按钮，Enter 能激活背景并把搜索关掉、焦点留在背景按钮。`body.modal-open` 的 inert 列表此前只覆盖 sidebar / topbar / center / dock / fab，漏了同样是背景浮层的 `#modal`（`role=dialog`）与 `#tuanCuaPanel`。已补 inert，并给 `palette-open` 加 capture 阶段 Tab/Shift+Tab 循环（池 = `#plInput` + 8 个 `.pl-item`）；实测 Tab 20 次、Shift+Tab 12 次 `escaped=0`，模态打开时 `#modal` / `#tuanCuaPanel` / `.center` 均 `pointer-events:none`，Esc 后恢复。

**P1 结果承接区对屏幕阅读器静默**：`#benchResult` 承载「已复制路径」「回滚范围：本轮 3 个文件…」「本地安全基准…离线预览无实测数据」三处关键反馈，却无 `role` / `aria-live`。已补 `role=status aria-live=polite aria-atomic=true`。

**P2 命令面板缺 combobox/listbox 语义**：`#plInput` / `#inp` 无 role、无 `aria-expanded` / `aria-controls` / `aria-activedescendant`，`#plList` / `#slList` 无 `role=listbox`，`.pl-item` / `.sl-item` 无 `role=option` / `aria-selected`。已由既有 DOM class 单向派生：常态 `#inp` 仍是普通消息输入框，仅斜杠列表打开时呈现 combobox 语义并回收；实测 23 个 option、方向键 `aria-activedescendant` 从 `slOpt0` 同步到 `slOpt1`、`aria-selected` 唯一。

**P2 卡片折叠态对 AT 不可见**：`.card [data-card="toggle"]` 无 `aria-expanded` / `aria-controls`。已给 `.diff-box` 分配 id 并与折叠 class 同步（含 `aria-hidden`）；实测折叠后 `exp=false`、body `aria-hidden=true`、其余卡片保持 `true`。第三个卡片本就没有 `.diff-box`（安全替代建议），不强行造控件。

**P2 后台面板在模态打开时留在可访问性树里**：面板打开时按 `?`，`modal-open` 的 CSS 不覆盖它、`aria-hidden` 也为空。已由 body class 派生同步；实测 `panelPE=none`、`panelAria=true`、焦点 `hkClose`，Esc 后 `pe=auto`、`aria=null`。

**验证**：契约测试 **92 passed**（前六轮 83 + 本轮 9）；第三轮复验 18 组全通过、0 `pageerror`；既有六轮 21+18+22+20+22+16 项零回归；`node --check` / CSS 括号 / 静态 DOM ID 唯一均通过。**设计令牌仍零改动**。

**如实撤回**：发消息后 `#recentSess` / `#hbSessions` 消失是 hero 被对话流替换的设计，探针假设元素常存导致 `ERR`；斜杠方向键早先读到 `cur=0` 是没 focus 输入框；`palette Tab 后 Enter 关掉搜索` 是激活会话项的预期行为；`#modal` 常态 `pointer-events:none` 是隐藏态而非 inert 残留；`escaped=1` 仍是循环池内触发按钮。

## 十三、攻击收口第四轮（P–Q 轮）

再做 2 轮攻击（dtab tablist / 审批链路 / 设置弹窗 / 媒体轨 / chip 承接 / 快捷键冲突，精确复核真实入口），**确认 12 个真问题**。打不动的部分：斜杠打开时 Ctrl+K 正确互斥（slash 收起、palette 打开）、`?` 在输入框内不抢焦点、shell/`@` 模式横幅、媒体轨增删内容、审批三种链路的角标与待办归零、9 档视口与深色对比度均正常。

**P0-A 设置弹窗完全打不开（第三轮自伤回归）**：真实入口 `#settingsBtn` 点击后 `body` 仍是 `tabs-folded`、`#modal` opacity=0 / pe=none。根因是 `openModal()` 给 body 加 `modal-open`，而 UI4 的 `syncModal()` 把同一个 class 派生为「hk-open 或 palette-open」，观察者一触发就把它移除。

**P0-B 第三轮 inert 误伤设置弹窗自身**：`body.modal-open #modal{pointer-events:none}` 特异性高于 `body.modal-open .modal{pointer-events:auto}`，即便 class 短暂存在，弹窗也被自己禁掉。前几轮验证用 `classList.add('open')` 的错形状（真实打开靠 body class）没发现；V4 把 `modalPE:none` 当作修复成功，实际是打不开。

**根因修法是真源分离，不是再加一道门**：`openModal`/`closeModal` 改用独立 `settings-open`；隐藏态给 `.modal` 加 `visibility:hidden`（这才是「palette 里 Tab 跑到设置弹窗按钮」的正解，隐藏按钮不再进 Tab 序列）；`body.settings-open` 派生背景 inert 与弹窗显示；既有焦点陷阱改认 `settings-open`；第三轮 inert 只留 `#tuanCuaPanel`。实测真实入口打开后 `opacity=1 / pe=auto / vis=visible / focus=mnTab0`，弹窗内 7 项导航可点、Tab 20 次零逃逸、Escape 关闭后焦点回 `#settingsBtn`；palette 打开时 `#modal` `vis=hidden / pe=none`。

**P1 审批结果区静默 + 焦点丢失**：`#apResult` 承载「已处理 · 结果写入事务账本 / 可用 /undo 回滚本轮」却无 `role`/`aria-live`；处理后 `#approvalCard` 隐藏，焦点落到 `BODY`。补 `role=status aria-live=polite tabindex=-1`，按钮点击后把焦点交给结果区；实测 `focus=apResult`、角标与待办同步归零。

**P2 八项语义/键盘补齐**：
- `#dockTabs` 无 `role=tablist`、12 个 `.dtab` 无 `aria-controls`/roving tabindex、方向键完全无效；12 个 `.panel` 无 `role=tabpanel`/`aria-labelledby`。由既有 `.active`/`.panel` 单向派生，补方向键/Home/End；实测 ArrowRight `diff→tasks` 且面板/aria-selected/tabindex 同步，End 到「更多」并聚焦菜单首项、Home 从菜单归位 `files`。
- `#modalNav` / 7 个 `.mn-item` 缺 tablist 语义与方向键；一并补齐。
- `#scUnready` 是状态明细的第二入口，直接 toggle `#scList.open` 却绕过 `#scDetail` 的 `aria-expanded`（实测展开后仍 false）；改为由 `#scList` class 同源派生。
- `#scBg` 打开后台面板后焦点 BODY → 焦点进 `#tcClose`（补 tabindex）。
- 媒体轨 `.x` 无 `aria-label`、移除后焦点 BODY → 补标签并回 `#attach`。
- `#dtabMore` 作为 tablist 成员补齐 `tabindex=-1` / `aria-selected=false`；`body.modal-open .modal{pointer-events:none}` 恢复第三轮口径且不再误伤（设置弹窗用独立真源）。

**验证**：契约测试 **102 passed**（前七轮 92 + 本轮 10）；第四轮复验 25 组全通过、0 `pageerror`；既有七轮 21+18+22+20+22+21+18 项零回归；`node --check` / CSS 括号 / 静态 DOM ID 唯一均通过。**设计令牌仍零改动**。

**如实撤回**：Q3/P7 的「设置弹窗 Tab 逃逸 9/10 次」是弹窗根本没打开导致的伪问题；P3/P9 的 `ERR` 是探针用了不存在的 `.a-panel[data-panel=...]` 选择器（实际是 `.panel[data-panel=...]`）；P11 斜杠+Ctrl+K 是正确互斥而非冲突。另外 `End` 落在「更多」触发器并打开菜单是 tablist 的合理键盘流，不是方向键失效。

## 十四、攻击收口第五轮（R–S 轮）

再做 2 轮攻击（pill 循环 / toast 反悔 / 会话项 / 顶栏 aria / 后台面板 / mode-seg / 拖拽 / 明细 / 极端视口设置弹窗，再精确复核），**确认 12 个真问题**。打不动的部分：pill 三档循环、离线模式下工作模式回落 Chat（既有设计）、拖拽反馈、280×600 设置弹窗无溢出、宽 diff 与设置弹窗叠加、深色对比度、9 档视口均正常。

**P1-A `viewBtn` 的 `aria-expanded` 永不同步**：其 click 带 `e.stopPropagation()`，`document.addEventListener('click',syncAria)` 永远收不到，打开 `view-open` 时仍 `false`、关闭也 `false`。改由 body class 单向派生，连同 `hamb` 一起不再依赖事件顺序；实测开 `true` / 关 `false`。

**P1-B `hamb` 单向 open 与 toggle 语义不符**：点第二次不关闭抽屉（只有 scrim 能关），`aria-expanded` 却宣称可展开。改成 `classList.toggle('drawer-open')`；实测第二次点击后 `false` 且抽屉关闭。

**P1-C 后台面板关闭控件键盘不可用（第四轮补丁引入）**：第四轮把焦点交接给 `#tcClose`，但它是 `DIV` 无 `role`/`tabindex`/键盘处理，Enter 关不掉。补 `role=button`/`aria-label`/`tabindex=0` 与 Enter/Space 处理；实测聚焦 `tcClose` 后 Enter 使 `.open` 落回 false。

**P1-D 急停在离线预览下抛未捕获异常、且零反馈**：`tcStop.click()` 的 `req('/api/cua/stop')` 在 `file://` 下必然 `Failed to fetch`，`.then` 无 catch 产生 `pageerror`，badge 仍「后台执行中」。离线分支直接写本地反馈（badge「已急停（离线预览）」、胶囊「已请求急停（离线预览）」、日志说明），在线 `.then` 补 catch。实测 `0 pageerror` 且反馈可见。

**P1-E 状态播报链静默**：`/approvals`、思考档位、模型、工作模式、反悔按钮全靠 `#toast`，但容器无 `role`/`aria-live`；`#tcBadge` 状态变化也无播报。补 `role=status aria-live=polite aria-atomic=true` 与 badge 的 live；不重复给 pill 加 live，避免双播报。

**P2 七项**：
- 右键菜单 `#pop` / 6 个 `.pop-item` 无 `menu`/`menuitem` 语义。
- `#modeSeg` 改 `radiogroup`、4 个 `.mode-key` 派生 `role=radio`/`aria-checked`/roving tabindex 与方向键 Home/End。
- `#scList` 补 `role=region`、`#scDetail` 补 `aria-label`、`#navReopen` 补 `aria-expanded="false"`（恒定，不反向派生以免与「展开侧栏」动作语义相反）。
- 会话项切换后焦点留在旧控件 → 交回 `#inp`。
- `#tuanCuaFabStop` 补 `aria-label`。
- **`#tuanCuaPanel` 显隐真源修正**：面板靠 `.open` + `transform` 移出屏幕，`visibility` 始终 `visible`；第三轮 `syncPanelInert` 与第四轮 `#scBg` 焦点交接却用 `getComputedStyle(...).visibility` 判断，注释也写错。统一改读 `.open` class，CUA 脚本自己在 `toggle()` 里同步 `aria-hidden`（关闭态也退出可访问性树），实测打开 `false` / 模态叠加 `true` / Esc 恢复 `false`。
- 第三轮契约断言按新真源升级（如实标注契约变更，非回归）。

**验证**：契约测试 **113 passed**（前八轮 102 + 本轮 11）；第五轮复验 26 组 + 面板真源 5 组全通过、0 `pageerror`；既有八轮 21+18+22+20+22+21+24+25 项零回归；`node --check`（主脚本与 CUA 片段各一次）/ CSS 括号 / 静态 DOM ID 唯一均通过。**设计令牌仍零改动**。

**如实撤回**：R5b「模式切换不生效」是离线预览回落 Chat 的既有设计；R7 会话项探针用了 `:nth-child(2)` 错形状；R4「抽屉没关」是探针没点 scrim；`End` 落「更多」并开菜单是 tablist 合理键盘流；AA5 按 Enter 未关面板是 Esc 后焦点已离开 `tcClose` 的探针形状问题（Z8 已证聚焦时有效）。Z10 日志里残留的 `TypeError: Failed to fetch` 来自既有 `refresh()` 的 catch 日志，不是未捕获异常。

## 十五、攻击收口第六轮（T–V 轮）

再做 3 轮攻击（设置弹窗 7 页 / 语言与配色段 / 卡片工具 / palette 查询 / toast 反悔 / 长状态 / 多图 / 存储拒绝，再精确复核与长文本载体扩展），**确认 12 个真问题**。打不动的部分：pill 三档循环、离线模式下工作模式回落 Chat、拖拽反馈、280×600 设置弹窗、宽 diff 与设置弹窗叠加、深色对比度、8 张媒体轨窄屏、存储拒绝下的主题切换、9 档视口均正常。

**P0-A 状态中心长标题整页溢出**：`#scLead` 注入 600 字符后 `docSW=6393`（vw 1440），`white-space:normal / overflow:visible` 让 `scrollWidth` 一路冒泡到 `.app`。此前只修过 `.feed-row` 的长端点名，状态条自身没处理。补 `min-width:0` + `overflow:hidden` + `text-overflow:ellipsis` + `overflow-wrap:anywhere`；实测 `docSW=1440`、`leadCW=789` 且标题内部裁剪。

**P0-B 五个状态 chip 长文本溢出**：`#scGit`/`#scConn`/`#scApN`/`#scUrN`/`#scBg` 各 400 字符时 `docSW=2938~2975`。`.sc-chip` 是 `white-space:nowrap` 且无 `min-width:0`；同一组 CSS 规则收口，五项逐条复测 `docSW=1440`。

**P0-C 脚注两处长文本溢出**：`.cfoot .ws` 400 字符 `docSW=3061`、`.cfoot .demo-tag` `docSW=3312`。同一规则补齐，两处逐条复测 `docSW=1440`。

**P1-D 设置页 7 个 `.mpage` 无 tabpanel 语义**：第四轮补齐了 `#modalNav` 的 tablist 侧，但 7 个页面没有 `role=tabpanel`/id/`aria-labelledby`，7 个 `.mn-item` 也没有 `aria-controls`。由既有 `.dataset.page` 与 `.mn-item` id 单向派生，补 `mpage-<pg>` / `aria-controls` / `aria-labelledby` / 非当前页 `aria-hidden=true`；实测 7 页与 7 个 tab 全部配对。

**P1-E 设置页切换不播报**：`#modal [aria-live]` 为 0。只给当前 active 页设 `aria-live="polite"`，非当前页移除，避免七页同时进 live 区；实测 `liveCount=1`、方向键切页后焦点 `mnTab1`、active/live/role 同步。

**P1-F 26 个 `.field` 无可访问名称**：由 `.field-t1` 文本派生 `fieldT<i>` + `aria-labelledby` + `aria-label`，只覆盖独立控件（`input/select/textarea/button.switch`）。**本轮自身回归**：初版用了 `$('input,select,textarea,button',f)`，把 `.seg` 里的 radio 也打了 `aria-label="界面语言"`，同组两个 radio 同名、语义被破坏；精确复核抓到后收窄到 `button.switch`，复测 radio 的 `aria-label`/`aria-labelledby` 均为空、13 个独立开关有名称、26 个 field 中其余是纯文本或自带文本的 radio。

**P2 六项**：
- `#segMode`/`#segScheme`/`#segLang` 三个分段控件无 `radiogroup`/`radio`/`aria-checked`/roving tabindex 与方向键；一并补齐，实测 4/3/2 个 radio、各 1 个 checked、方向键与 Home 正确切换（切到 en 时 `html lang=en`、切回 zh 时 `zh-CN`）。
- `html lang` 不随 UI 语言切换（切 English 仍 `zh-CN`）；在 `applyLang()` 同步，实测往返 `en` / `zh-CN`。
- 第三张卡片（`ledger.py`）用 `.card-body`，`syncCardSem` 只找 `.diff-box`，导致 `aria-expanded` 按钮的 `aria-controls` 悬空；改成两者皆认，实测三个 toggle 的控制目标全部存在。
- palette「没有匹配的会话」与斜杠「没有匹配的命令」无播报；给两个列表容器补 `aria-live="polite"`。
- toast 反悔按钮「撤销」无 `aria-label`；在 `toast()` 里由 `action.label` 派生。
- 契约断言按新真源升级，设计令牌仍冻结。

**验证**：契约测试 **123 passed**（前九轮 113 + 本轮 10）；第六轮复验 20 组 + 分段控件 4 组全通过、0 `pageerror`；既有九轮 21+18+22+20+22+21+24+27+26 项零回归；`node --check` / CSS 括号 / 静态 DOM ID 唯一均通过。

**如实撤回**：U2「删除没有反悔按钮」是探针用了 `data-a='del'`（实际是 `delete`），正确触发后按钮、pe、live 均在；U9「斜杠长过滤后失 combobox 语义」是面板关闭后的既有设计；U10「页切换焦点不在 mnTab0」是 evaluate click 不聚焦的探针形状（方向键切页实测焦点跟随）；R7 会话项 `:nth-child(2)` 错形状；W7b 初版探针在 `mpage-general` 下聚焦 `mpage-appearance` 里的隐藏 radio，focus 必然失败，改正确探针后方向键有效。

## 十六、如实保留的边界

- 变更摘要采用「明确标注」方案，**未接入真实逐行 diff 数据**；逐文件回滚、真实 Git 分支/dirty 读取、真实效应清单未接后端。
- 后台进度依赖 CUA 状态里的 `step/total/progress` 字段，离线预览只显示状态文本。
- 点阵 TUAN 粒子字标是既有设计语言（v18「只有粒子」），仅压缩空态高度，未移除。
- 「运行本地安全基准」承接区是提示 + 聚焦，无实测数据；离线预览不写账本。
- 响应式补齐 1100/900/640/420 四档阶梯并实测五档视口无横向溢出；仍非移动端专用页（竖屏另有 `tuan webphone`）。
- 左上版本号已在本轮对齐为 `v0.5.6`。
- 设计令牌零改动：修复前后 `:root` 与 `dark` 块 SHA 一致（见契约测试常量）。
