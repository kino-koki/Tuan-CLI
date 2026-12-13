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

## 26 项工作台 UI 改造（P0 + P1 + 可落地 P2）

用户给出「Tuan 工作台 UI 改造方案（26 项）」后要求先做 Comfy 全屏，
三套全屏工作台齐备后回到该清单。改造以**追加覆盖层**实现：原版 CSS 与
此前所有追加段仍是严格前缀，回退只需删掉 `26 项工作台 UI 改造覆盖层`。

**逐条落地**
- 1 颜色令牌：`--paper/#F7F5EF`、`--surface/#FFFFFF`、`--surface-2/#EFEEE6`、
  `--ink/#1F1F1C`、`--ink-2/#57564F`、`--ink-3/#6E6D66`、`--line/#E3E1D8`、
  `--accent/#5F6B43`、`--accent-2/#C9D96A`、`--ok/--warn/--danger` 全部建立，
  旧别名（canvas/surface/muted/faint/olive/moss/lime/send）统一映射到新令牌。
  实测最弱：浅色 4.77:1、深色 6.15:1，九组组合全过 WCAG AA。
- 2 强调色收敛：新建会话降为 ghost（透明底 + 橄榄字 + 1px 边），
  active 改橄榄字 + 2px 下划线，青柠圆形发送键是全站唯一饱和色块。
- 3 字号阶梯：Display 24/32、Body 15/24、UI 13/20、Label 12/16、Micro 11/14。
- 4 间距圆角：`--r-sm:6px / --r-md:10px / --r-lg:14px`、新增 `--shadow-sm`、
  `--ease:cubic-bezier(.2,0,0,1)`。
- 5 栅格：侧栏 240 / 右栏 340，阅读列与 composer 限宽 **760px**；
  <1180px 右栏自动收起且中栏不拉伸（留白居中）。1440/1280/1024 实测
  inner 760/700/760、composer 760/652/736，均 ≤760。
- 6 右栏安静：默认只露 3 个指标 + 4 个 tab + ⋯，诊断面板折叠。
- 7 左栏：品牌行、32px ghost 新建、36px 会话行、hover 才出的菜单、空态 3 示例任务。
- 9 粒子容器：`#welcome` 320×120、两侧留白对称、`aria-label="Tuan"`，
  标题移出容器避免重叠；`#welcome::before` 是**动态浅色液体光晕**
  （双径向渐变 + 9s 缓慢漂移，reduced-motion 关闭）。粒子字样仍是 TUAN，
  呼吸/斥力/尾迹逻辑未改；仅按容器尺寸做等比缩放与自适应采样密度
  （step 5），保证窄容器下仍是粒子而非糊成一团。
- 10 标题层级：H1 24px/600 衬线 + 12px mono 副行「~/dev/tuan-cli · auto · L3」。
- 11 建议任务卡：2×2 网格、图标 + 13/600 标题 + 12px 描述、hover 抬 1px，
  文案统一「动词 + 对象」并去中英混排（逐行差异、撤销范围）。
- 13/16 Composer：纯白卡 + 1px 发丝边 + 14px 圆角 + shadow-sm，
  focus-within 橄榄边 + 3px 外发光，拖放虚线高亮。
- 14 工具条：+ / 档位 / 模型文字 + caret / 32px 青柠圆形发送键；档位与模型
  去胶囊但保留**真实名称**（`/approvals` 三档、`/effort` 三档）。
- 15 快捷键行：⌘K 命令 · ⌘/ 斜杠 · Shift+Enter 换行，⌘/ 已实测可唤起命令面板。
- 17 Tab 精简：文件/改动/任务/审批 + ⋯，其余 8 个（安全/空间/后端/薄档位/
  组织/收口/团队·沙箱/办公）折叠进 ⋯，点开后仍可正常切面板。
- 18 三个指标卡：已回填 / 自动任务 / 异常等宽三列，20px mono 数字，
  MutationObserver 跟随办公面板真值；异常非 0 变红且 ⋯ 加红标。
- 20 内联权限卡：既有 `liveApproval` 已在对话流就地插卡，无需改动。
- 21 差异视图：统一/分栏切换、CSS 计数器行号、复制、文件级折叠，
  红绿 8% 底色；`/api/diff` 刷新会重建 panel.innerHTML，故工具条按需幂等重挂。
- 22 动效：时长 150–200ms、缓动统一、reduced-motion 全关（粒子按自身逻辑）。
- 25 暗色映射：纸 #1A1A17 / 面 #222220 / 墨 #EDEBE3 / 边 #33332E /
  强调 #8FA06B，玻璃层同步换暖中性。
- 26 可访问性：`:focus-visible` 2px 橄榄环 + 2px offset，可点元素 ≥32×32，
  Tab 顺序与 Esc/⌘K 全局保留。

**明确取舍（不硬套清单）**
- 方案 4「只保留 shadow-sm、不要多层投影」与既有「液态玻璃 + 新拟物」语言冲突：
  玻璃面/控件双阴影保留，只把 composer 这一张卡按方案取纯白 + shadow-sm。
- 方案 14 的「auto / plan / yolo 分段控件」是 Claude Code 的说法，与本仓库
  `/approvals`、`/mode` 真实档位名冲突（用户上一轮专门要求改回真名），
  故只做视觉去胶囊，档位名一字未动。
- 方案 8「顶栏极简到只剩三样」会破坏手机视图菜单、主题与设置入口，
  本轮不做；顶栏仍是项目真实的功能入口集合。
- 方案 5 的 grid 三栏在现有 DOM 里不是 `.app` 直接子元素（dock 在 `.main` 内），
  用等价的 240 / minmax / 340 宽度 + 760 阅读列实现，未重写骨架。

**验证**：九组对比度全过 AA；首屏盒模型（welcome 320×120、greet 24/32、
composer 760、纯白 14px 圆角、圆形青柠发送键）；粒子两帧 alpha 415762→420299
且光晕 `liquidGlow` 在跑；⋯ 展开 13 个 tab、切空间面板、分栏/行号/复制/折叠、
⌘/ 与 ⌘K、注入异常后指标卡与 ⋯ 变红；三套全屏轮换、SSE 流式、
五视口（含 1280/1024 行宽）零溢出零 JS 错误。四个门禁与既有回归仍绿。

**修掉的真实缺陷**：`/api/diff` 用 `innerHTML` 重建差异面板，会把静态插入的
工具条整段冲掉；改为 MutationObserver + 幂等 `ensureDiffTools()` 重挂，
并用 `DIFF_SPLIT` 保住分栏状态。
