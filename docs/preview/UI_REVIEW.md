# Web 工作台评审：回退记录与保留项

> 状态：**评审驱动的整轮视觉改造已回退**，`docs/preview/工作台_优化设计.html`
> 以「用户发评审意见之前的原版」（提交 `a98c0a3` 的版本）为基底。
> 本文件取代此前那份声称「七条改法全部落地」的记录。

## 为什么回退

上一轮按评审逐条改了全局 token 与欢迎屏几何，结果出现严重错位，根因两条：

1. **粒子字标被压扁并压到 H1 上**。桌面路径把 760×240 的 "TUAN" 采样字形
   按 `#welcome` 的宽高做拉伸映射（`scaleX=W/S, scaleY=H/SH`）。把 welcome
   从 268px 砍到 140px，等于把字形纵向压到 52%，同时 `#greet`/`#greet-sub`
   仍以 `justify-content:flex-end` 贴在同一容器底部，字形与标题重叠。
2. **四级文字层级塌成两级**。把 `--muted` 设成与 `--ink-2` 同色
   (#4E4C3B)、`--faint` 设成贴近的 #5A5A52，原本靠「墨 / 次墨 / 灰 / 浅灰」
   建立的层级全部同重，界面看起来像没排完。

外加 `.ic-sm/.ic-lg` 统一 16px 撑开紧凑容器、`.starter` 从玻璃胶囊变透明细边框、
`.sb-new` 从深橄榄块变描边，与既有设计语言冲突。结论：**在改坏的版本上继续
打补丁风险高于收益**，按用户给的兜底回到原版。

## 回退后保留的四项（最小 diff，不动任何既有 CSS 规则）

原版 CSS 是新版 CSS 的**严格前缀**，只在 `</style>` 前追加 1449 字节新类；
DOM/JS 只动办公面板、四个 chips 文本与侧栏空态 fallback。

- **右栏「正常就闭嘴」**：办公面板默认只露「回归 / 自动任务 / 异常」三个数，
  能力明细、连接与工具、回归明细、不包含的能力、说明放进六个默认折叠的
  `<details>`；异常项仅在真有异常时自动展开（正常态六项全关）。
- **状态色**：新增 `.ok/.warn/.bad` 三个类（绿 / 琥珀 / 红），回归逐行着色、
  异常格加红边；不改 `.cp-row b` 等既有规则。
- **去内部黑话、文案统一**：面板改「协作空间 · 状态」「连接与工具」等；
  `qwen_office`→「协作空间 已连接」、`office_protocol bridge`→「连接服务 正常」、
  `team_* 已注册`→「协作工具 4 个就绪」，英文套件 id 换中文分组名；
  四个 chips 统一「动词 + 对象」并修掉「想理」笔误。
- **左栏空态**：「暂无会话」下挂 3 个可点击示例任务，点击填入 composer。

## 已撤销（回到原版）

对比度 token 改动、H1 24px、welcome 140px、图标统一 16px/1.5px、
starter 透明描边、新建会话降为描边、单 primary 调整、深色 token 改动。

## 验证

浅色 / 深色 / 390dp / 320dp / 844×390 横屏五视口：`docW` 均等于视口宽，
零横向溢出、零 JS 报错；`--faint=#A29B80`、`--muted=#7C7861`、
welcome 268px（手机 216 / 320dp 186 / 横屏 132）、新建会话橄榄实色均恢复。

注入 `failed=2` + 1 个工具缺失：异常=2 红、异常项自动展开、自动任务琥珀、
「协作工具 3 个就绪」；正常态六项折叠全关。空态点击填入「梳理四道闸门」。
既有 CSS 逐字未变（严格前缀），因此粒子、层级、间距、主按钮行为与发意见前一致。

## 未动

12 个 dock tab 的数量与分组、`server.py` 的 95 端点冻结面、API 契约快照、
README 机器生成数字、十语种 key、`frontend.py` 的默认拼装。
本轮验证基于同源协议服务 + 无头浏览器实拍，不是真实 `tuan web` 跑模型。

## 后续轮次：在回退基底上继续完善（纯信息/逻辑）

仍以「既有 CSS 是新版 CSS 的严格前缀」为硬约束，只追加 1149 字节新类；
DOM 只加一个默认 `hidden` 的 `<details id="feedBar">`（隐藏时不占空间）；
几何、粒子、层级、色板、主按钮、间距刻度一行未动。

- **异常要说话**：`refreshPanels` 的 20 处静默 `.catch(function(){})` 与
  `bootLink` 的 3 处改为 `feedFail(path)`，`feedApi()` 在成功时清账。
  端点失败聚合到右栏标签下方一条琥珀色状态条，点击展开逐项列出中文名称
  与原因（「端点未注册 / 未授权 / 服务出错 / 无法连接后端」）。命中预览扩展
  端点时附「未注册进 server.py 的 95 端点冻结面，需按 docs/preview/README.md 接线」。
  **正常态整条隐藏**——与「正常就闭嘴」一致，反面才是「异常要说话」。
- **状态色贯通全工作台**：7 个面板的回归数字（沙箱 / 后端 / 薄档位 / 组织 /
  收口 / 团队沙箱 / 办公）统一按 `passed/total/failed` 落 `.ok/.warn/.bad`
  （绿 / 琥珀 / 红），不再只有办公面板有状态。
- **黑话清理扩到其余面板**：`ready/n/a`→可用/不可用、`ON/OFF`→启用/拦截、
  `pass@1`→通过率、`enforced/derived-only`→已生效/仅派生规则、
  `applied/not enforced`→已落地/未落地、`grant required/ecs linked`→
  需要授权/沙箱联动、`observe_only on/off`→开/关、`MODE_ID`→第五个模式、
  `candidate_only`→仅构造请求、`tier/platform`→隔离档位/运行平台。
- **真实缺陷**：`api()` 原先 404 会抛 `HTTP 404`、`fetch` 拒绝会抛
  `Failed to fetch`，用户看到的是英文网络错误；现在按状态码映射成中文短因，
  并保留服务端自带 `error` 文本优先。

验证：五视口 `docW` 与回退后逐项一致（welcome 268/216/186/132、canvas 同尺寸、
`--faint=#A29B80`、`--muted=#7C7861`、橄榄新建按钮、H1 18/19/17px），零 JS 报错；
正常态 feed 隐藏、六项折叠、回归 106/106；注入两个 404 后显示「2 项数据未就绪」、
中文原因与扩展端点说明、展开两行且办公面板业务异常项不被污染；注入回归部分失败
后办公与薄档位数字变红、其余保持绿。

## 再一轮：交互闭环与竞态（纯 JS，CSS 严格前缀不变，本轮零 CSS 追加）

沿用「不动几何/粒子/层级/色板/主按钮/间距」约束，只改 JS 逻辑与离线占位文本。

- **会话切换竞态**：`/api/history` 是异步的，回调里 `inner.innerHTML=''` 会
  清空当前对话。快速 A→B 时 A 的迟到响应会覆盖 B；在途期间发消息，迟到
  响应会抹掉刚生成的流式内容（工具调用、审批卡一起消失）。引入
  `LINK.openSeq` 与 `LINK.sentSinceOpen`：回调检查
  `seq===openSeq && sid===LINK.sid && !busy && !sentSinceOpen` 才应用历史，
  `linkNew` 递增序号让在途回调失效，失败 toast 也只针对当前会话。
- **收尾幂等**：`stopLive` 与 fetch 的 `AbortError` 都会走到 `endLive`，
  原先重复发 `/api/sessions` 与 `refreshPanels()`；`endLive` 开头加
  `if(!LINK.busy)return`。实测一次完整流式 `/api/sessions` 恰好 3 次。
- **模式切换不再撒谎**：`setMode` 先改 UI 再 POST，失败时原本静默，
  UI 显示已切而后端没切。现提示「模式未同步到后端，已恢复」并拉
  `/api/info` 真值回填 `syncModeUI`。
- **静默 catch 清零**：`onEvent('session')`、`endLive`、`/api/stop`、
  `/undo`、`/compact`、`/api/mcp`、模式 POST 共 7 处改为可见反馈或 feed 记账，
  全文 `.catch(function(){})` 残留 0。
- **SSE 稳健性**：`data:` 多行按规范用 `\n` 连接（原先 `.trim()` 直接拼接会
  粘成非法 JSON）；单行帧行为不变，心跳 `: hb` 仍被忽略。
- **离线预览占位**：`file://` 早退分支原先直接 return，面板永远停在
  「等待体检…」。抽成 `offlinePlaceholders()`，早退与探测失败两条路径都调用，
  占位改为「离线预览 · 未连接 Agent」。

验证：正常流式（SSE 逐字、工具栈、审批回填「已提交 allow」、feed 隐藏）、
A→B 快速切换（标题/激活态归 B、hero 保留、msgs 0）、在途发消息（新用户消息
与助手回复保留、注入的「历史快照标记」未出现）、linkNew 在途（hero 与
「新会话」标题保留）、模式 POST 500（提示且 UI 回到 `auto`）、`file://`
（6 处占位、0 处「等待体检」、徽标离线预览）全部通过，零 JS 报错；
五视口 `docW`/welcome/canvas/H1/token/主按钮/六折叠/106·106 与回退基底逐项一致。

## 顶栏语义纠正 + 三套差异化工作台

用户口径：**顶栏是工作模式划分（Team / Cowork / Comfy），真正的权限切换是输入栏
那个 `/approvals` pill**。此前原型把 `/mode` 四档（chat/sync/auto/yolo）放在顶栏，
语义给错了位置。本轮归位，并把三种模式做成真正不同的工作台，不是同一张占位卡换标题。

- **顶栏**：`#modeSeg` 改为 对话 / Team / Cowork / Comfy 四段（后三段即用户所指的三模式），
  `aria-label`/title 写明「工作模式划分，权限由输入栏控制」；`/mode` 四档 L0–L4 保留在
  设置页「安全边界」的 `#segMode` 与斜杠命令，`syncModeUI` 不再同步顶栏。
- **输入栏**：`#permPill` 明确为「唯一权限切换入口」，`data-role="permission"` +
  aria/title 写明 read-only / auto / full-access；实测切到 full-access 时 `data-workmode`
  仍为 comfy、顶栏 active 不变，两者正交。
- **Team**（`/api/team/board` + `/api/teamgroup/snapshot`，**均为 server.py 冻结面真端点**）：
  4 张卡「成员与授权 / 能力矩阵 / 黑板消息·定向路由 / 冲突与一致性」，三指标
  成员 / 黑板消息 / 未解决冲突，右栏自动切「空间」。
- **Cowork**（`/api/office/doctor`，**标 `*` 预览扩展面，看板脚注如实说明**）：
  4 张卡「资料空间·多选发起对话 / 人机共创·指哪改哪 / 自动任务·事件闭环 / 说明」，
  三指标 资料 / 自动任务 / 共创意见，右栏自动切「办公」。
- **Comfy**（`/api/mh/status`、`/mh/projects`、`/mh/templates`、`/mh/jobs`，
  **全部冻结面真端点**）：4 张卡「渲染后端·可用性探测 / 项目·按更新时间 /
  节点模板·分辨率与时长 / 渲染任务队列」，三指标 项目 / 模板 / 渲染任务，右栏切「任务」。
- **窄屏入口**：既有 `.mode-seg{display:none}` 不动，改在视图菜单加「工作模式」分组
  （`data-wm`），并删掉重复的「动画 / 团队」两项；手机从顶栏方块按钮进菜单切模式。
  菜单与顶栏 seg 的 active 双向同步，`setWorkMode` 统一驱动。
- **收尾交互**：发消息时移除看板回对话骨架；切回「对话」时粒子与几何完整恢复。

验证：LIVE 三模式分别拉到 7 个真端点（team/board、teamgroup/snapshot、office/doctor、
mh/status、mh/projects、mh/templates、mh/jobs），卡片 4/4/4、行 18/9/10、三指标均有真值，
feed 全隐藏；五视口 × 三模式共 15 组 `docW` 全等于视口宽、零 JS 报错；注入 404 后
Team 显示「2 项数据未就绪」、Comfy 连同前次共 6 项，看板给「端点不可用」空态；
正常流式、A→B 竞态、设置页 `/mode` POST 500 恢复、feed 归因四项既有回归仍通过。
离线 `file://` 三模式均给「离线预览 · 未连接 Agent」骨架，不伪造数据。
既有 CSS 仍是严格前缀（本轮追加 2045 字符新类），几何/粒子/色板/主按钮/间距未动。
