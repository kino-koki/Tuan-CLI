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
  端点时附「未注册进 server.py 的 115 端点冻结面，需按 docs/preview/README.md 接线」。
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

## Comfy 从「只读看板」升级为真正可操作的节点视频工作台

用户要求：Comfy 必须真正接入 Tuan 的视频编辑能力，做类似 ComfyUI 的东西，不能是空气。
上一轮的 Comfy 只是展示 `/api/mh/status`、`/projects`、`/templates`、`/jobs` 四张只读卡，
确实只是仪表盘。本轮替换成可编辑、可执行、可落盘的 ComfyUI 式节点画布。

**节点族**：32 种，取自仓库 `tuan_cli/web/comfy_nodes.py::COMFY_NODE_TYPES` 与
`graph_api.py::suite_exec_fn` 分发类型（text/identity/concat/codeanim/diffusion_*/
video_encode、checkpoint_loader/clip_text_encode/ksampler/vae_decode/upscale/
image_blend、video_load/video_frames/video_concat/video_trim/video_speed/
video_reverse/video_pingpong/video_fps/video_gif 等），分 6 组调色板。
`vae_encode`/`controlnet` 等需本地 SD 的节点保留注册（后端执行时 fail-closed 报
「需本地 SD 后端」，绝不假成功），与仓库诚实边界一致。

**真操作**（全部 `server.py` 冻结面内端点，无一个本地假动作）：
- 画布：点调色板加节点、拖标题移动、点输出口→点输入口连边、点连线删除、
  选中节点在检查器编辑 params JSON（应用/删除节点）、SVG 贝塞尔实时重绘
- `/api/graph/presets` + `/api/graph/preset?id=` 载入真预置图，
  `/api/graph/save` 保存，`/api/graph/validate` 校验拓扑，
  `/api/graph/run` **真执行节点图**（返回 results/logs/nodes，逐节点状态与错误上屏），
  `/api/graph/runs` 运行历史，`/api/graph/models` 模型目录
- `/api/media/submit` 提交 t2i/t2v/i2v/encode/codeanim 后台任务，
  `/api/media/jobs` 2.6s 轮询真实状态机、`/api/media/cancel`、`/api/media/clear`
- `/api/mh/project` 按模板新建真实动画项目（落 `.tuan/mh/` 磁盘）、
  `/api/mh/project?id=` 载入场景、`PUT /api/mh/scene` 原子写 scene.js（回读验证）、
  `/api/mh/preview`、`/api/mh/render` 启动真渲染 job、`/api/mh/jobs` 轮询、
  产物经 `/api/mh/media?path=` 打开

**验证方式升级**：本地验证服务不再是手写 JSON，而是直接 import 仓库模块——
`graph_api.run_graph` 真跑图（预置 `text_pipeline` 得到
`d=" · 青小团数据流图"`）、`GraphStore`/`RunLog` 真落盘、`MediaQueue` 真状态机、
`mh_runner.scaffold_project/read_project/write_scene_js/render/preview` 真文件与真 job。
逐项实测：运行默认图 3 节点、载入预置图 4 节点 3 边并运行成功、保存/校验通过、
加节点→改参数→连线→删连线→删节点、提交 t2i 任务由 running 变 done 并清理、
新建项目→载入场景→写入合法 scene.js→回读命中→预览/渲染两个 job 均 done、
运行历史累积 8 条。共 19 个真端点调用（含 PUT），零 JS 错误。
`scene_js 必须包含 prepareFrame 函数` 是后端真校验拒绝非法内容，UI 如实显示该错误。

五视口（含深浅主题）× 编辑器 15 组零溢出；注入 404 时「预置图目录 / 节点模板
端点未注册」进入状态条中文归因；Team/Cowork/对话三模式与既有流式、竞态、
模式失败恢复回归全绿。既有 CSS 仍为严格前缀（本轮追加 5541 字符新类），
几何/粒子/色板/主按钮/间距未动。

## Comfy 升级为 ComfyUI 式「全屏完整工作台」

用户要求先做这一步：**「把 Comfy 改为真正的 Comfy-UI 样式全屏完整工作台先，改好再去做」**。
上一版虽然能真跑节点图，但只是嵌在 820–1080px 对话列里的卡片，不是工作台。
本轮改成独立全屏应用（`#cfFull` fixed inset:0），骨架对齐 ComfyUI：

- **顶栏**：返回对话、TUAN/COMFY 字标、模式下拉（对话/Team/Cowork/Comfy，全屏内可直接切）、
  工作流 id、预置图、保存/校验/强制重跑/▶运行队列；窄屏把次要工具收进「⋯」面板
- **左栏**：节点库（32 种分 6 组、按名过滤、点击添加）、已保存工作流、模型目录
- **中央画布**：深墨网格 + 2400×1600 无限视口，滚轮以光标为锚缩放（35%–200%）、
  拖空白平移、±/适配控件；节点带分组色标题条、圆点端口、参数摘要，SVG 贝塞尔连线，
  点输出圆点→点输入圆点连边、点连线删除、拖标题移动节点
- **右栏**：节点属性检查器（params JSON 编辑）、运行结果（逐节点状态/results/错误）、
  媒体任务队列、动画项目与场景编辑、运行历史
- **底栏**：实时状态、节点/连线计数、端点来源说明

窄屏两侧栏变互斥抽屉（86vw）并带遮罩，点画布关闭；320dp 与 844×390 横屏均适配。
全屏打开时清掉背后的旧看板并停粒子，避免双份渲染。

**真端点一个没减**：graph presets/preset/list/get/models/save/validate/run/runs、
media submit/jobs/cancel/clear、mh status/templates/projects/project/scene/preview/render/jobs/media。
`cfAction` 全部沿用上一轮实现，只换了容器与画布交互。

**验证**：全屏骨架盒模型（顶栏 48、左 200、画布 950、右 290、底栏 30，覆盖整个 1440×900）；
缩放 100→130→143%、平移、适配；节点库过滤「video」命中 11 项；加节点→改参数→连边→
删边→删节点；真运行 /api/graph/run（3 节点 + 预置 text_pipeline 4 节点，
`d=" · 青小团数据流图"`）；保存后工作流列表出现 comfy-flow；校验通过；提交 t2i 到 done；
新建项目→写合法 scene.js→回读命中→预览/渲染 job 均 done；运行历史累积。
共 19 个真端点调用（含 PUT），零 JS 错误。五视口 × 全屏零溢出，模式轮换、
退出回对话、流式、竞态、模式失败恢复、404 中文归因全部复绿。

修掉的真实缺陷：顶层 `.cf-body` 与节点内 `.cf-body` 同名导致 grid 定义被覆盖成
flex、画布宽度塌成 0；窄屏顶栏按钮被挤出视口；全屏层挡住原顶栏后无法直接切模式。
既有 CSS 仍为严格前缀（只替换追加区内的 cf-* 段），色板与间距刻度未动。

## Team / Cowork 也升级为全屏完整工作台（与 Comfy 同等量级）

用户「继续」后推进：Comfy 已是全屏，Team 与 Cowork 仍是 820px 对话列里的只读卡片。
本轮把三者拉到同一量级，但骨架刻意不同，不是同一个模板换标题。

**Team（动作全部落在 server.py 95 端点冻结面内）**
顶栏：返回对话、模式下拉、刷新、清空黑板；左栏花名册（`/api/teamgroup/member/add`、
`/member/revoke`、`/provider/register`、`/grant/issue`、`/grant/revoke` 真操作）、
供应商与授权、能力矩阵；中央定向黑板流（`/api/team/board` 真消息 + 
`/api/team/post` 真写入，recipient 定向可见）；右栏团组快照、黑板键值、冲突与一致性。

**Cowork（`/api/office/*`，README 已标 `*` 的预览扩展面）**
左栏资料空间（`/api/office/vault` + `/collect` 真收录）与协作房间；
中央「指哪改哪」区域共创（`/api/office/regions?id=` 按行给区域，
`/annotate` → `/submit` 预览 → `/confirm` 人确认落地 → `/rollback`）；
右栏自动任务规则、运行记录与体检；`/fire` 投递需人工 gate 的规则，
`/execute` 走 `tuan_cli.office.Autotasks.confirm` 真执行并回收结果。

三者顶栏都有模式下拉，全屏内可直接互切；窄屏两侧变互斥抽屉 + 遮罩。
打开任一全屏层会关掉其他全屏层、清掉旧看板并停粒子。

**验证升级**：本地服务不再用静态 JSON 冒充团组/办公数据，直接 import
`tuan_cli.core.team_group.load_team_group`、`CollaborationProtocol`、
`make_capability_registry` 与真 `Office` 实例驱动端点。实测：
Team 盒模型（顶栏 48 / 左 230 / 中 910 / 右 300 / 底栏 30）、写黑板后消息 3→4 且定向可见、
加/撤成员、登记供应商、签发授权后快照同步变化；
Cowork 区域 3 个、收录资料 4→5、意见 1→2、预览→确认→回滚、
事件投递→人工确认执行（`echo deploy-ok` 真 done）；共 21 个端点调用，零 JS 错误。
五视口 × 两模式零溢出；Comfy 全屏、SSE 流式、会话竞态、模式失败恢复、
404 中文归因全部复绿。

修掉一个真实缺陷：`wfAct` 里局部 `body={}` 与全局 `body`（document.body）
同名，var 提升后抽屉分支读到 undefined，且 `fire/execute` 分支会把全局
`body` 覆盖成普通对象，导致后续 `setWorkMode` 崩溃；统一改名 `postBody`。

既有 CSS 仍为严格前缀（只追加 `.wf-*` 新类），色板、间距、粒子、主按钮未动。

## 26 项覆盖层整层撤销：样式回到发方案之前

用户要求「全部改回我发给你那个修改意见之前的样式」。所指即上一轮落地的
「Tuan 工作台 UI 改造方案（26 项）」覆盖层；整层撤销，样式与 DOM 视觉结构
**逐字节回到 d2161a7**（发方案之前的版本）：粒子 TUAN 字样与呼吸逻辑、
暖纸 + 橄榄 + 青柠令牌、液态玻璃 / 新拟物面、原版几何与间距刻度、
三套全屏工作台骨架、右栏折叠与状态色，全部恢复。
`工作台_改造前.html` 备份 sha 与该提交 blob 一致，CSS 全文与 DOM 去 script 后
逐字节比对通过；覆盖层可整层删除的纪律正是为此留的。

**继续完善只在非视觉层做了两件真事**：
1. **三套全屏工作台 Esc 退出**：Team / Cowork / Comfy 全屏原先只能点「← 对话」
   或模式下拉返回，纯键盘用户走不出去。新增 document 级 Esc 监听，焦点在
   input/textarea/select 时不触发（不抢输入框内的 Esc），其余情况回落对话态。
   不新增任何 CSS 规则、不改 DOM 视觉结构。
2. **离线切模式状态一致**：离线时全屏工作台不构建，但 `setWorkMode` 先前已把
   `body.dataset.workmode` 与顶栏 active 写成 Team/Cowork/Comfy，出现
   「顶栏显示 Team、界面仍是对话」的不一致。现在离线时回落 chat 并给提示。

**验证**：样式逐字节回退核验（CSS 全文 + DOM 去 script）；Esc 在 Team/Cowork/Comfy
三态退出、输入框内按 Esc 不误退；离线（file://）切 team 后 wm 仍为 chat；
五视口（浅/深/390/320/横屏）零溢出零 JS 错误；三套全屏轮换、SSE 流式、
会话竞态、模式失败恢复、404 中文归因、Team 写黑板、Cowork 区域、Comfy 运行
全部复绿；四个门禁与 fail-open 15/15 仍绿，文档漂移 0。

撤销记录同步写入 `docs/DOC_ALIGNMENT_FIXES.md`。契约快照、README 生成数字、
十语种 key、`server.py` 冻结面、默认前端拼装均未动。

## 继续完善回退版 Comfy 模式（能力层）

用户要求「继续完善这个版本的 Comfy 模式」，即在**样式已逐字节回到意见前**的
基底上继续做能力，不重新引入 26 项覆盖层。本轮 `<style>` 全文逐字节未动，
DOM 结构只在既有 `.cf-bar-tools` 内追加 5 个沿用 `.cf-btn` 的按钮与 hint 文案。

**撤销/重做（此前完全缺失）**
`cfSnap/cfPushHistory/cfCommit/cfApply/cfUndo/cfRedo` 快照栈（上限 60 步），
覆盖添加节点、删除节点、连线、删连线、应用参数、节点拖动、复制节点、
载入预置图、载入已保存工作流、导入 JSON 十个变更入口。`dirty` 状态写入底部
计数行「· 未保存」，保存/校验成功后清除；撤销重做连 gid 与 dirty 一起回放。
实测：加节点 5→撤销 4→重做 5、参数应用后 Ctrl+Z 还原文本、预置图/导入/
载入工作流均可撤销且 gid 回到 `comfy-flow`。

**连线判据与 id 唯一**
新增 `cfEdgeError`：端口存在、不能连自己、重复边、**成环**（从目标沿已有边
DFS 能否回到源）四类前端拦截，中文理由经 toast 明示；后端 `/api/graph/validate`
仍是权威判据。实测重复边与成环均被挡、连线数不变。
节点 id 从 `Date.now().toString(36)`（同毫秒连点会撞 id）改为 `cfNewId()`
递增 + 已存在冲突检查，实测快速连点得到 `n4`/`n5` 不重复。
`cfLoadData` 清理悬空边，避免 `cfData()` 把引用不存在节点的边送后端。

**键盘体系与 Esc 分层**
Comfy 内支持 Ctrl/Cmd+Z（Shift 重做）、Ctrl+Y、Ctrl+S 保存、Ctrl+D 复制、
Delete/Backspace 删选中；输入框内不触发。修掉上一轮引入的真实回归：
全屏 Esc 原先一脚踢回对话态，现在分三层 —— 先取消正在连的线 → 再收 ⋯ 菜单
或抽屉 → 最后才退出全屏。实测连线中/菜单中 Esc 不退出，再按一次才回 chat。

**真能力补全**
- 运行结果从右栏日志**映射回节点卡片**：标题栏追加「· 完成 / · 失败」小字
  （inline 着色，不改 CSS 表），实测默认图运行后 3 个节点全标完成。
- 「已保存工作流」列表可点击载入，走冻结面真端点 `/api/graph/get?id=`，
  载入前 dirty 确认、载入后可撤销。
- 预置图载入同步 `CF.gid` 到预置 id、dirty 确认、可撤销；此前会沿用
  `comfy-flow` 覆盖同名工作流。
- 新增导出（Blob 下载 `{id,data}` JSON）与导入（filechooser + FileReader，
  校验 nodes 数组、可撤销）。
- 顶栏 5 个新按钮：撤销 / 重做 / 复制 / 导出 / 导入，沿用既有 `.cf-btn`。

**修掉新按钮引入的响应式回归**：820–1180 窄桌面下顶栏原会溢出
（1024 时 `scrollWidth=1173 > 1024`，「▶ 运行队列」被裁出屏幕）。
新增 `cfAdaptBar()`，仅在 `<1180` 时用 inline style 把 `.cf-bar-tools` 收进
既有 ⋯ 面板（复刻既有窄屏面板行为，不改 CSS 表、不改 DOM 结构），
并监听 resize。实测 1440/1280/1180 直排、1100/1024/900/390 收纳，
`bar.scrollWidth` 全部等于 `bar.clientWidth`，⋯ 展开可见 11 项工具。

**验证**：id 唯一、撤销重做、连线三类拦截、参数回放、复制/删除、Ctrl+S、
列表载入、预置图、导出下载、导入（悬空边清理）、运行状态映射、Esc 分层、
窄桌面自适应逐项实测；五视口零溢出零 JS 错误；三套全屏轮换、SSE 流式、
会话竞态、模式失败恢复、404 中文归因与四个门禁全绿，文档漂移 0。
契约快照、README 生成数字、十语种 key、`server.py` 冻结面、默认前端拼装未动。

## Comfy 第二轮：类型化端口、拖拽连线、多选、参数表单与草稿

延续「继续完善这个版本的 Comfy 模式」，`<style>` 仍逐字节等于意见前基底；
新元素只用 inline style 或既有 class。本轮起点是一个**真缺陷**：
`cfData()` 把所有端口写死 `ptype:'any'`，而后端
`dataflow_graph.DataFlowGraph.connect()` 本来就有类型兼容校验
（上游类型 == 下游类型，或任一为 any）。实测 `build_runner`：
`model → text` 被后端拒绝，但改成全 any 就放行 —— 也就是说后端这道判据
此前被前端完全架空。

**类型化端口**：`CF_PT` / `CF_PT_NODE` 按端口名 + 节点语义推断，对齐后端
`PORT_TYPES = text/image/model/video/audio/any`（未知一律 any，与后端
`Port.__post_init__` 同款保守降级）；`cfData()` 现在发真实 ptype。
实测 save 请求体 6 个端口全为 text、any 数 0。端口圆点按类型着低饱和色
并带中文 title（inline，不改 CSS 表）；`cfEdgeError` 加同规则的类型拦截，
实测「模型 → 图像」被挡、「模型 → 模型」放行。

**拖拽连线**：输出圆点按下 → pointermove 画跟随光标的虚线贝塞尔 →
松开落在输入圆点即调统一 `cfConnect()`（走同一套端口/重复边/环/类型判据）；
未拖动则保留原来的点选式连线。实测预览线出现、落点成边、临时线清除，
点选式仍可用。

**多选 / 框选**：Shift 点选、Ctrl+A 全选、Shift+拖空白框选、选中集合整体拖动、
批量复制（含集合内部连线）、批量删除、方向键 20px 微调，全部入撤销栈。
实测 5→7 批量复制、批量删除 5→3 且均可撤销、框选 900px 命中 3 个。

**类型化参数表单**：从 `CF_TYPES` 默认值推 number/bool/string/json 控件，
替代裸 JSON textarea，另有「JSON / 表单」切换回到原编辑器。
实测 ksampler 三个 number 控件、填 35 应用后摘要变为 `steps: 35`、
切到 JSON 模式 textarea 含 `"steps": 35`、切回表单 3 控件。

**草稿恢复**：localStorage `tuan.comfy.draft` 在变更后异步落盘，
重新打开 Comfy 时用带「恢复」按钮的 toast 提供恢复（不自动覆盖），
localStorage 被拒静默降级。实测刷新前 6 节点 → 恢复后 6 节点 / 4 连线。

**本轮修掉的真缺陷（都是实测暴露的）**
1. 新节点落点 `(rows%3)*30` 偏移远小于节点尺寸，连加两个就互相压住端口，
   `elementFromPoint` 命中的是别人家的 nbody，端口点不到也拖不动。
   改 `cfFindSpot()` 240×150 网格找不重叠空位。
2. `cfSelect` 从单选切 Shift 多选时没把原选中项纳入集合，且
   `cfRenderNodes` 只标 `CF.sel`，导致「多选」实际只有一个且看不出来。
3. 两个 Esc 监听抢处理：清多选那个还没跑，分层处理器已把全屏退出。
   把清多选并入分层链最前（清多选 → 取消连线 → 收菜单/抽屉 → 退出）。
4. 带 action 的 toast 继承 `.toast` 的 `pointer-events:none`，且 z-index 40
   低于全屏层 60 —— 「删除可撤销 / 草稿恢复」这类按钮**从一开始点不到**。
   现按 action 与全屏态用 inline 提权；草稿 toast 再延后一拍避免被模式
   toast 覆盖。
5. 草稿原先存 `cfCommit` 的「操作前快照」，恢复会少最后一次改动；
   改为延后一拍存当前图。

**验证**：上述逐项实测 + 三套全屏轮换、SSE 流式、五视口（含 1024 窄桌面）
零溢出零 JS 错误、顶栏 `scrollWidth == clientWidth`、文档漂移 0、
fail-open 15/15。契约快照、README 生成数字、十语种 key、`server.py`
冻结面与默认前端拼装未动。

## 沙箱继续完善：Strongbox 真强隔离执行面

延续「一直完善好沙箱」，把前几轮反复写在同一行的"强制执行仍须 OS 沙箱/
微虚机后端叠加"真正落地。`<style>` 仍逐字节等于意见前基底，前端只在既有
安全面板的 `#ecsProofBox` 渲染里追加一行（读 `/api/ecs/doctor` 的
`strongbox` / `evidence`，字段缺失就不加）。

新增 opt-in `tuan_cli/ecs/strongbox.py`：一次性探针子进程真试 NoNewPrivs、
rlimits、netns、seccomp BPF、Landlock ABI；执行时工作区 copytree 副本 +
`prctl(PR_SET_NO_NEW_PRIVS)` + `RLIMIT_CPU/FSIZE/AS` + `setsid` +
出网拒绝（netns 优先，容器 EPERM 时回落 seccomp BPF 过滤
socket/connect/sendto/sendmsg，加载后 `socket()` 必须 EPERM 才算数）。
核心护栏双缺时**命令根本不启动**（fail-closed 写拒绝日志）；执行期护栏缺失
则 `enforced=false` 并留痕，不把结果包装成已强制。

证明面剩下两源从 `interface_only` 变成真 append-only JSONL 哈希链
（`sandbox_deny` / `proxy_access`，带 prev 与 sha256，可验篡改）；
`observed` 喂给 `ProofPlane.verify` 真做「实际 ⊆ 声明」校验，opaque 清单
判不符并告警。`enforce.SandboxAdapter.execute_isolated()` 与
`ECS.execute_isolated()` 把 `ISOLATE` 裁决真接执行器，`enforce.doctor()`
升到 `ecs-enforce-p2` 并报告 strongbox 档位与证据链状态。

**实测**（本容器 Landlock ENOSYS、unshare EPERM，实际生效
`no_new_privs + rlimits + seccomp_deny`）：`echo hi` 真执行且 enforced；
写文件/删文件差分分别得到 `write:*` / `delete:*`；`socket()` 被内核拒绝；
源工作区执行后内容不变、无新增文件；伪造护栏双缺时 `PWN` 文件不存在；
BPF 篡改行被 `verify_chain` 检出；ISOLATE 真执行而 ALLOW/DENY 不执行。
新回归 `python -m tuan_cli.ecs.box_selftest` 七组 45/45，并接入主自检尾部。

修掉两个实测暴露的真缺陷：BPF 跳转逻辑错误导致所有 syscall 落到
RET_ERRNO、子进程立刻 segfault；共享 UID 容器里 `RLIMIT_NPROC` 误杀全部
合法 fork。既有六套自检、四个门禁、五视口与三套全屏复绿。

## 沙箱再进一步：生产接线与三平台基准装置

继续「一直完善好沙箱」，把上一轮的 opt-in 强隔离真正接到生产裁决路径，
并把「三平台完整基准」从待办变成可跑装置 + 判红门禁。
`<style>` 仍逐字节等于意见前基底；前端只在 `#ecsProofBox` 的渲染里
追加一行「生产裁决：默认不接管 · 开关 strongbox_on_local · 三平台待跑
darwin / win32」，读 `/api/ecs/doctor` 的 `wiring`，字段缺失就不加。

`SandboxManager.DEFAULT_POLICY` 新增默认关闭的 `strongbox_on_local`；
开启后 `_execute_backend` 把 backend 视为 `strongbox`，
`egress_plan.STRONG_BACKENDS` 同步登记它，禁网裁决由 netns/seccomp 真落地
而不是被"local 无能力"提前拒掉；核心护栏双缺 → `terminal_refusal`，
绝不退化裸跑。`core/sandbox_provider.py` 注册 `StrongboxSandbox` 后端。
`box_bench.py` 交付 4 任务 × 3 次真跑的带 platform 存档、跨平台伪造拒绝
与 `GATE-BOX-*` 判红门禁；`release_gate.three_platform()` 只并入装置状态，
仍报 `device-ready / resolved 0/3`。

修掉一个实测暴露的认知偏差：原以为 local 分支"裸跑"是主缝隙，实际禁网
裁决已被 `plan_egress` 前置拒绝，真空隙在**允许网络的 ISOLATE 裁决**；
接线后两者都进 strongbox。`scan_failopen.py` 为 `_strongbox_enabled`
登记一条设计内降级豁免（opt-in 开关读不到按未开启，启用后由执行层
fail-closed），未解释命中仍 0。

验证：box_selftest 八组 71/71、ecs.selftest 尾部连带通过、既有沙箱测试
123 passed（--noconftest）、七套自检与四个门禁全绿；五视口与三套全屏、
SSE、竞态、404 归因复绿；文档漂移 0。

## 判据层：语义交叉核对 + 学习层对抗评估

继续完善安全系统，落地评审「上新档次」清单里可在本机做的两件：
第三条判据（语义/结构化）与学习层对抗评估。`<style>` 仍逐字节等于
意见前基底；前端只加一个默认 `hidden` 的 `#ecsAdvLine` 与
`#ecsProofBox` 里追加一行文字。

新增 opt-in `ecs/semantic_judge.py`（7 规则，与 `effects.analyze` 并立
交叉核对，不改 `effects/parse.py`）：现场抓到 3 个「效应清单没标 opaque
但语义目标尚未判定」的缺口（xargs 占位符、find -exec 内层、awk 内联），
结论 `undeclared_semantics` 要求 ISOLATE/人工；`agree` 不干扰既有裁决。
`ECS.cross_check_semantics()` 是 opt-in 入口，`submit()` 不变。

新增 `ecs/learner_adversarial.py`：真调 `SecurityLearner`，四套件
（投毒 60 次不可信来源全拒、红线 70→70；漂移 120 次反馈后 verify 无
issue、9 个高危地板键守住；回放不放大；冷启动 41 键与静态规则等价）
+ `ADV-*` 判红门禁。诚实边界：不是外部红队结论。

修掉两个实测暴露的真缺陷：`enforce.doctor()` 曾直接真跑对抗全套导致
`/api/ecs/doctor` 49s 才响应（改为进程级缓存 + 默认轻量 0.0s，数字由
`/api/ecs/bench` 显式给）；`esc()` 只接受字符串，数字型套件数/得分
抛异常被 Promise 静默吞掉，状态行空白（显式 `String()` 化）。

验证：box_selftest 十组 94/94、七套自检、四个门禁、fail-open 0 未解释、
沙箱既有测试 123 passed、五视口与三套全屏、SSE/竞态/404 归因全绿；
文档漂移 0。

## 闭环：语义门进裁决 + 执行后证明真接 ECS.verify

继续完善沙箱：把前三轮的三套零件串成一条真链，全部 opt-in 默认关闭。
`<style>` 仍逐字节等于意见前基底；前端只在 `#ecsProofBox` 的渲染里
追加一行「闭环：语义门默认关闭 · 执行后证明真接 ECS.verify · ...」，
读 `/api/ecs/doctor` 的 `closed_loop`，缺字段就不加。

`ECS(semantic_gate=True)` 后 `submit()` 真调语义判据，
`undeclared_semantics` 升级 ISOLATE/人工并写 reasons；关闭时默认路径
逐字节不变。新增 `ECS.execute_and_verify()`：strongbox 真执行的
文件树差分作 observed 喂进 `self.verify()` 完整闭环，
`proof_events` / `revoked` / `alerts` 真增长，两份证明结论并列保留。

实测抓到并修掉一个**假绿**：读错 observed 字段名导致声明空清单却真写
`leak.txt` 被判"声明覆盖实际效应"；修正后 `mismatch_closed` 触发
终止/回滚/吊销令牌/告警全套动作。另修一个前端反向文案（字段值 false
= 默认关闭，早期渲染成"已开启"）。

验证：box_selftest 十一组 114/114、七套自检、四个门禁、fail-open
0 未解释、沙箱既有测试、五视口与三套全屏、SSE/竞态/404 归因全绿；
文档漂移 0。

## 自由流动玻璃光效（TUAN 字标后方）

原实现是「三个 `radial-gradient` 圆 + `filter:blur(76px)` + `@keyframes drift`
alternate」：轨迹可预测、彼此不融合、有圆盘边，不是自由流动。按用户要求
「自己去参考类似网站/项目的实现方式」查了真实做法后重做，且 `<style>`
仍是意见前基底的严格前缀（只追加新类，既有规则一行未改）。

**参考的实现方式**
- mesh-gradient 的「draw tiny, scale up」：低分辨率画布画光场，放大绘制时
  浏览器插值免费模糊；30fps 封顶、grain 防色带、reduced-motion 只画一帧。
- Stripe / Gradient-Stripe：FBM 分形噪声 + **domain warping**（把噪声输出
  再喂回坐标），让流体内部也流动，而不是几个正弦关键帧。
- gooey / metaball（`feGaussianBlur` + `feColorMatrix` alpha 阈值，
  `color-interpolation-filters="sRGB"`、唯一 filter id）：相邻光团融合成
  一种物质。实测这一路会留下圆盘硬边，最终改由势场承担融合。
- Apple Liquid Glass web 复刻：`feDisplacementMap` 的位移图要用**平滑低频
  曲面**而非高频噪声（否则抖动不像玻璃）；焦散亮环 + 随光源移动的高光；
  `backdrop-filter` 与 `filter` 不能叠在同一元素。
- UITweak 的 mesh 配色：色相 60–90° 邻近、明度相近，避免叠成灰汤。

**落地**：WebGL 片元着色器为主路径（5 层 FBM → q/r 两级 domain warping →
等值面光带 b1/b2 + bloom → 梯度法线 `spec` 焦散 → 轻微通道色散 → 径向
羽化），Canvas2D metaball 势场 `F=Σr²/(d²+ε)` 为 WebGL 不可用时的降级。
光区 700×230 居中于字标，CSS `mask-image` 椭圆羽化兜底，色调随深/浅主题
切换（u_dark / palette），隐藏页暂停、hero 被移除即停绘。旧 `.orb` 用追加
规则隐藏，不删除既有 CSS。

**迭代中实测暴露并修掉**：gooey 阈值留下圆盘硬边；错误的 `aspect` 拉伸把
势场中位数压到 0.33，阈值全落空（复刻统计后改为 1.46 中位数下的
`smoothstep(1.0,5.0)`）；mask 椭圆超出盒子造成上缘水平切线；`filter
region` 切线（去掉 CSS filter，折射改在 shader 内做）。另确认 y≈150 一条
极淡横线来自**既有粒子 canvas 的 glow**，隐藏 `#tuan-canvas` 后消失，
与本次改动无关，未动粒子逻辑。

**验证**：shader 主路径 + WebGL 屏蔽后的 canvas2d 降级均可用；
reduced-motion 两帧逐字节相同；四帧间隔 1.2s 的平均 RGB 差
4.13 / 3.27 / 3.50（形态持续变化，非关键帧循环）；深/浅主题色板切换；
五视口 + 窄桌面零溢出零 JS 错误；三套全屏、SSE 流式、竞态、404 归因、
闭环面板与既有回归全绿。

## 自由流动光效：交互呼应与性能收口（继续）

上一轮交付了 shader 主路径，但留了四个真缺陷/空操作，本轮全部实测修掉。
`<style>` 仍是意见前基底严格前缀，只改追加层与 JS。

1. **每帧强制同步布局**：`measure()` 原每帧 `getBoundingClientRect()` + 写
   4 个 inline style + 无条件赋值 `cv.width/height`（赋值 canvas 尺寸会清空
   并重置 2D 上下文）。现缓存几何 key，只在变化时写；实测 30fps 跑 1.4s
   `rectWrites` 增量 **0**（首帧为 1）。
2. **hero 移除后 rAF 空转**：`frame()` 开头先排下一帧，`measure()` 失败只
   `return`，`running` 仍为 true。现失败即 `stop()`；实测发消息移除 hero
   后 `running=false`、`flux.style.display='none'`。
3. **主路径的空操作**：`warp` 的 `baseFrequency` 每 420ms 更新，但那个 SVG
   位移滤镜只挂在降级路径的 `.flux-cv` 上，WebGL 主路径折射已在 shader 内
   完成。现更新条件加 `!glOK`。
4. **又一个空监听**：`onScroll` 挂在 `window` 上读 `window.scrollY`，但本
   工作台 `body` 不滚，真正容器是 `#convo`（`.convo{overflow-y:auto}`），
   首屏实测 `scrollHeight==clientHeight==699`、`window.scrollY` 恒 0 ——
   滚动相位永远不动。改挂 `#convo` 的 scroll 读 `scrollTop`；注入 1200px
   内容后实测 `scrollPhase=0.33`、光区跟随（`rectWrites` 增至 2），默认
   首屏保持 0 是如实正常，不是缺陷。

**呼应做实**（参考 mesh-gradient「first blob leans towards cursor, eased」
与「scrolling shifts the phase」、liquid-glass 的 Mouse Proxy）：shader 加
`u_mouse`（eased 指针，`p+=u_mouse*.085` 光心轻移 + 光源方向随指针偏转）
与 `u_scroll`（`t=u_time*.105+u_scroll` 给整条流场路径加相位）；
降级 canvas2d 路径同步接 `mEase` 与 `scrollPhase`。实测指针移到右上后
`mouse=[0.924,-0.089]`、前后帧差 4.234；`prefers-reduced-motion` 下不追
指针、两帧逐字节相同。

降级路径另做 `ImageData` 复用（避免每帧 `createImageData` GC），但复用后
必须 `d.fill(0)` 整块清零——原 `m<=.002` 处 `continue` 会留下上一帧残影。
实测 `imageReused=true`、逐帧差 3.649 且无残影。

验证：WebGL/降级双路径、reduced-motion、hero 真停、六视口与深浅主题零
溢出零 JS 错误；三套全屏、SSE、竞态、404 归因与既有回归全绿。

## 修复字标与页面背景的硬切线 / 色不一致

用户反馈「TUAN 与页面背景的交界处有明显线条切割且颜色不一致」。逐像素
归因后确认是**旧版遗留的粒子 canvas 柔光**，不是新的流动光效：

- `frame()` 里 `glow=ctx.createRadialGradient(w/2,h*.42,8, ..., Math.max(w*.4,120))`
  半径按 **宽** 取（桌面 756×268 → 302.4px），而 canvas 高度只有 268，
  中心 y=112.6 到上下边缘分别只有 112.6 / 155.4px —— 渐变到 canvas
  矩形边缘时 alpha 还远未归零，`fillRect(0,0,w,h)` 把它硬裁出一条水平
  切线。`#welcome.top=153`，实测 x=700 从 y=150 的 `(243,239,227)`
  骤降到 y=160 的 `(236,232,220)`（10px 内 −7/−7/−7）。
- 颜色不一致的成因是**层叠**：`#flux` 在 `.ambient`（z=0）里给出浅绿玻璃
  光晕，而 `#tuan-canvas` 在 `.app`（z=2）里叠一层暗橄榄
  `rgba(95,107,67,.06)`（深色 `rgba(169,185,138,.07)`），两套色互相压，
  且一个平滑羽化、一个矩形硬裁，边界处必然看着像两块颜色。
- 逐元素 `visibility:hidden` 归因：隐藏 `#tuan-canvas` 后 y=155 回到
  `(243,239,227)` 纸色、跳变消失；隐藏 `#flux` 时该跳变仍在，故责任明确。

**修法**：删除 glow 的三行 `fillRect`（功能与 `#flux` 完全重复），粒子
canvas 只保留 TUAN 点阵本身；字样采样、呼吸、鼠标斥力、滑动尾迹、
reduced-motion 回退**一行未动**。字标后方的光晕统一由 `#flux` 的羽化场
承担，颜色只有一套，且从光心到纸色按 alpha 连续过渡。CSS 完全未改。

**量化验证**（`device_scale_factor=1`，避开字标内容的两条竖线，覆盖
`#welcome.top±40/60px`）：浅色 / 深色 / 手机 / 320dp 的**最大单步像素差
均为 2**（噪点级）；上边界 y=145..170 逐像素稳定在
`(243±1, 239±1, 227±1)`；横向 y=160/200 最大单步 3；WebGL 降级、
reduced-motion 同样为 2。横屏 844×390 在 y=41–43 有 39/47 的跳变，
查为**既有顶栏发丝边框**（welcome.top=67.8，远在光区外），避开顶栏后
最大单步回到 2 级。x=700 竖向 129 的跳变来自 TUAN 字面墨点本身，
非背景交界。

流式、竞态、404 归因、三套全屏轮换、六视口零溢出零 JS 错误全绿。

## 静止帧、相位连续性与上下文恢复（继续完善）

延续"字标与背景交界/颜色一致"这条线，量化确认光区边缘内外颜色差已
收敛到噪点级（内侧均值 `(243.29,239.29,227.31)`、外侧
`(243.20,239.20,227.19)`，隐藏 `.flux-grain` 后不变，可排除双层噪点嫌疑），
shader 浅色基色 `.37,.42,.26` ≈ `(94,107,66)` 与官方
`BRAND_PRIMARY #5F6B43=(95,107,67)` 对齐。随后修掉四处真实缺陷：

1. **reduced-motion 主题切换不重绘**：光晕是透明 canvas，切深色只改 CSS
   底色而不重绘时，shader 的 `u_dark` 仍是 0 → 浅色色板被深色底压暗，
   实测中心 `(190,194,160)→(88,93,67)`，而真正重绘应为 `(104,112,78)`。
   `syncPalette()` 在 REDUCE 且已 measure 时显式 `draw(STATIC_T)`；修后实测
   `(103.2,110.1,76.5)`，与普通路径一致，且不滚动时两帧仍逐字节相同。
2. **reduced-motion 滚动不跟随**：`onScroll` 原来 `REDUCE` 直接 return，
   静止帧没有 rAF，字标滚走而光晕停在原位（实测 `flux.top` 恒 158.36，
   `welcome.top=-147`）。改为 REDUCE 分支 `measure()+draw(STATIC_T)`；
   用固定 `STATIC_T` 保证只重定位、形态不变，不构成动效。修后
   `flux.top=0`（随字标上移被夹到视口顶），`rectWrites` 增至 2。
3. **滚动相位 wrap 突变**：旧 `±3 → ∓3` 一次跳 6，等价于流场跳 57 秒，
   长时间滚动会看到光带突然变形。改为 `clamp(±1.2)` + `frame` 里
   `scrollPhase*=.985`（30fps 半衰期约 1.5s）连续衰减。实测连续 10 次
   上滚相位 `1.1468→0.7287`、最大单步 `0.0673`，静置 2.5s 后 `0.2729`，
   无 6 的突变。
4. **WebGL 上下文丢失无处理**：新增 `webglcontextlost`（`preventDefault`
   后显式降级 canvas2d 并重绘）/ `webglcontextrestored`（重新编译 shader
   切回）。用 `WEBGL_lose_context` 实测：
   `webgl → canvas2d(flux no-webgl, imageReused=true) → webgl(flux)`，
   零 JS 错误、零空白帧。

回归：六视口（含横屏避开顶栏发丝边框）与深浅主题边界最大单步均为 2、
零溢出零 JS 错误；WebGL 降级 / reduced-motion 同样 2；流式、竞态、
404 中文归因、三套全屏轮换、闭环面板全绿；`<style>` 仍逐字节等于
意见前基底，粒子逻辑与 CSS 未动。

## 无效装饰层收敛与运行时动效偏好（继续）

用户附了 README 首页口径（v0.5.5 / 63 providers / 96 slash commands /
`BRAND_PRIMARY #5F6B43` / 出网默认允许 / `/undo` 200 条）；本轮不动任何
官方口径与默认姿态，只收光晕内部的三处真实开销/缺陷。

1. **`.flux-caustic` 是几乎无效的重复层**：冻结 rAF 后逐层隐藏精确归因，
   其平均 RGB 贡献仅 **0.0421**（`#fluxGl` 为 5.4436、`.flux-grain`
   0.2294、`#flux` 总计 5.7176）。但它每帧被写 `transform`、带
   `mix-blend-mode:screen` 与 `will-change:transform` 强制合成层；shader 内
   `caus=spec*(b1+b2)` 已经是真焦散。删掉 DOM 层、追加层规则与两处
   transform 写，收敛后 `#flux` 总贡献 5.7254 基本等于 `#fluxGl` 5.462
   加 grain 0.2302，视觉不变。
2. **reduced-motion 是启动时快照**：系统/浏览器在运行中改偏好不生效。
   改为 `matchMedia(...).addEventListener('change')`（带 `addListener`
   回退）：切到 reduce 立即 `stop()` + `draw(STATIC_T)` 并清零指针/相位，
   切回则 `start()`。实测运行中 `emulate_media` 切换后
   `running: true → false → true`，`staticT` 保持固定；光晕边缘区
   两帧差 **0.0**（确为静止帧），字形中心区差 6.708 来自**既有粒子
   canvas**（其 REDUCE 是启动快照，属既有行为，按约束不动粒子逻辑）。
3. **WebGL 资源释放**：`initGL()` 在 link 后 `deleteShader(vs/fs)`；
   `webglcontextlost` / `restored` 先 `deleteProgram(prog)` 再重建，
   避免反复丢失/恢复累积 program。实测 `webgl → canvas2d → webgl` 仍通，
   零 JS 错误、零空白帧。

回归：六视口（含横屏避开顶栏发丝边框）与深浅主题边界最大单步仍全为
2、零溢出零 JS 错误；WebGL 降级 / reduced-motion 同样 2；流式、竞态、
404 中文归因、三套全屏轮换、闭环面板全绿。`<style>` 的**基底部分**
仍逐字节等于意见前版本（只在我们自己的追加层内收敛），粒子逻辑、
后端 Python、契约快照、README 生成数字、十语种 key、默认前端拼装未动。

## 光晕恢复闭环与全屏遮挡停绘（继续）

上一轮把 `frame()` 改成「hero 移除即 `stop()`」，却留下一个更严重的真缺陷：
**光晕只能停不能恢复**。实测链路：

```
初始        running=true  / flux.display=''    / hero=true
发消息      running=false / flux.display=none  / hero=false   (合理)
新建会话    running=false / flux.display=none  / hero=true    ← 坏了
进/退全屏   running=false / flux.display=none  / hero=true
```

根因：`start()` 只在初始化、`visibilitychange`、reduce 切回三处调用；而
`heroMode(true)` 只 `setTimeout(startParticles,40)` 重启**粒子**，flux 没有
对应入口。于是首屏的品牌瞬间只在页面刚打开时出现一次，除非切标签页
（触发 visibilitychange）才回来——与"粒子与光晕统一"的诉求直接冲突。

**修法（全部在 flux 追加层内，不碰 `startParticles` 与粒子逻辑）**
1. 加 `scheduleResume()` / `resume()`：由 `measure()` 裁决，不盲起 rAF；
   `resumePending` 去重，`document.hidden` / `REDUCE` / 已 running 时直接返回。
2. 恢复信号用 `MutationObserver` 观察 `document.body` 的
   `class` / `data-workmode`（全屏开关、工作模式轮换）与 `#convoInner`
   的 `childList`（hero 重建、消息流）；`onResize` 也排一次。正常运行中
   `running=true` 立即返回，无常驻开销。
3. **补上遮挡停绘**：全屏工作台覆盖视口时 `#welcome` 仍在 DOM 且
   `offsetParent` 非空，旧 `measure()` 会以 30fps 渲一个完全看不见的
   WebGL 层。现显式判 `wf-full-open` / `cf-full-open` 两 class 后返回
   false；退出全屏的 class 变化正是上面的恢复信号，闭环成立。

**实测闭环**：`team / cowork / comfy` 全屏进入时 `running=false`、
`display=none`，退回 chat 全部 `running=true`、`display=''`；发消息停 →
新建会话恢复；reduced-motion 下新建会话保持 `running=false` 但
`display=''` 且静止帧已重画（符合不动效语义）。零 JS 错误。

回归：六视口与深浅主题边界最大单步仍全为 2、零溢出零 JS 错误；WebGL
降级 / reduced-motion 同样 2；运行时偏好切换 `true→false→true`、上下文
`canvas2d→webgl` 恢复、流式、竞态、404 中文归因、三套全屏轮换、闭环
面板全绿。`<style>` 基底仍逐字节等于意见前版本，粒子逻辑、后端 Python、
契约快照、README 生成数字、十语种 key、默认前端拼装未动。
