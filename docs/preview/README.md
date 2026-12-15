# Web 工作台原型（可选前端）

单文件自包含原型：`工作台_优化设计.html`。无构建步骤、无外链 CDN、`file://` 直接打开即可。

## 三种用法

**1. 离线预览**：直接用浏览器打开本 HTML。未检测到 `tuan web` 后端时降级为离线预览，徽标显示「离线预览」，不伪造任何 Agent 数据。

**2. 接真实 Agent（推荐）**：

```bash
tuan web              # 横屏/桌面版, 8090; TUI 内等价 /web
tuan webphone         # 竖屏手机版, 8091; TUI 内等价 /webphone
```

该原型已转正为默认实现：`frontend.py` 直接导出 `_frontend_preview.py` 的
`PREVIEW_FRONTEND_HTML`（`FRONTEND_HTML` 兼容名不变），竖屏版另由
`_frontend_phone.py` 提供。`WebServer(frontend=...)` 在 `desktop` / `phone`
两页间选页；初版 `_frontend_head.py` + `_frontend_body.py` +
`_frontend_script.py` 的拼接实现、`assets/tuan-web.css` 与
`TUAN_WEB_PREVIEW` 开关均已移除。

页面由 `/` 下发，响应自带 `Set-Cookie: tuan_api=...; HttpOnly; SameSite=Lax`，
因此所有 `/api/*` 用 `credentials:'same-origin'` 自动携带令牌；POST 的 Origin 与
Host 同源校验天然满足。无需手填 token，也不支持跨源 `?api=` 形式。

**3. 直接替换**：把 HTML 内容作为 `FRONTEND_HTML` 交给任意同源静态服务亦可。

## 接线契约（分两层，勿混为一谈）

**第一层 · 冻结面（`tuan_cli/web/server.py` 真实注册）**：95 个端点，权威清单
`docs/API_ENDPOINTS.md` 由 `scripts/api_contract.py` 生成，快照
`bench/api-contract.json`，治理见 `docs/API_FREEZE.md` §6/§7。下表**无 `*` 的**
端点即来自这一层，可直接对真实 `tuan web` 调用。

**第二层 · 预览扩展面（标 `*`）**：下表中 `/api/ecs/*`、`/api/space/*`、
`/api/freehand/*`、`/api/org/*`、`/api/completion/*`、`/api/backends/*`、
`/api/teamsandbox/*`、`/api/office/*` 共
若干端点**并未注册在 `web/server.py`**，也不在 `bench/api-contract.json` 的
95 端点冻结面里；它们由预览层的同源扩展服务提供（验证时由按同协议实现的
mock 服务直接调用 `tuan_cli.*` 模块生成响应）。**直接跑 `tuan web` 不会提供这些端点**；要转正需显式扩 `server.py` 的分派、
`--update` 推进契约基线并走 deprecation 流程。`/api/effort` 同理不在 95 端点
清单内，属于预览层控制约定。

启动先探测 `GET /api/meta`（该端点在冻结面内），校验 `ok` / `api_version` /
`auth` / `server_version` 四项后才进入 LIVE；否则保持离线。

| 用途（`*` = 预览扩展面） | 端点 |
| --- | --- |
| 模型/工作区/模式/effort/安全 | `GET /api/info` |
| 会话列表 / 历史 | `GET /api/sessions`、`GET /api/history?session=` |
| 斜杠命令权威清单 | `GET /api/slash` |
| 面板 | `GET /api/context`、`/api/security`、`/api/diff`、`/api/files?path=`、`/api/mcp` |
| ECS 安全系统 * | `GET /api/ecs/doctor`、`GET /api/ecs/bench` |
| 协作空间 * | `GET /api/space/doctor`、`GET /api/space/board` |
| 统一后端层 * | `GET /api/backends/doctor`、`GET /api/backends/bench` |
| Freehand 借鉴层 * | `GET /api/freehand/doctor`、`/bench`、`/mode`、`/boundary` |
| 其他地方面板 * | `GET /api/org/doctor`、`GET /api/org/bench` |
| 交付收口面板 * | `GET /api/completion/doctor`、`GET /api/completion/bench` |
| 团队模式 × 安全沙箱 * | `GET /api/teamsandbox/doctor`、`/api/teamsandbox/bench` |
| Team Agent 本地实现 * | `GET /api/office/doctor`、`/api/office/bench` |
| 团队模式（冻结面内） | `GET /api/team/board`、`/api/teamgroup/snapshot`；`POST /api/team/post`、`/api/team/clear`、`/api/teamgroup/create`、`/member/add`、`/member/revoke`、`/provider/register`、`/grant/issue`、`/grant/revoke` |
| Cowork 全屏工作台 * | `GET /api/office/vault`、`/room`、`/regions?id=`、`/autotasks`、`/runs`；`POST /api/office/collect`、`/annotate`、`/submit`、`/confirm`、`/rollback`、`/fire`、`/execute` |
| Comfy 全屏工作台（冻结面内） | `GET/POST /api/graph/*`、`/api/media/*`、`/api/mh/*`（含 `PUT /api/mh/scene`） |
| 发消息（SSE） | `POST /api/chat` |
| 控制 | `POST /api/stop`、`/api/approve`、`/api/ask`、`/api/mode`、`/api/undo`、`/api/compact`（`/api/effort` * 为预览层约定） |

`GET /api/ecs/doctor` 除 ECS 引擎 `doctor` 外，可附带 `strongbox` 与 `evidence`
字段（来自 `tuan_cli.ecs.enforce.doctor()`）：`strongbox.tier` 为
`strongbox-enforced` / `derived-only`，`strongbox.guards` 逐项给 ok/detail；
`evidence.sandbox_deny_log` 与 `evidence.proxy_access_log` 给条数与
`chain_ok`。工作台安全面板据此追加一行显示**强隔离档位、已生效护栏与证据链条数**；
字段缺失时不加这一行，绝不拿演示值填充。响应还可附带 `wiring`
（来自 `enforce.doctor()`）：`manager_opt_in` / `default_off` /
`platforms_not_run`，工作台据此追加一行显示「生产裁决：默认不接管」与三平台
待跑平台，同样缺字段就不加。强隔离执行器、生产接线与三平台基准装置见
`docs/ECS_STRONGBOX.md`。`GET /api/ecs/bench` 可附带 `adversarial`
字段（`learner_adversarial.run_all()` 的真值：4 套件、
`evidence_kind="real-learner-adversarial"`、`passed`/`total`）；
工作台用独立一行显示对抗结果，doctor 字段只用于显示装置就绪
（doctor 必须秒回，不真跑全套）。响应还可附带 `closed_loop`
（`semantic_gate_default` / `execute_and_verify` / `proof_plane`），
工作台据此追加一行显示语义门默认姿态与执行后证明闭环的接线状态；
缺字段就不加。ECS 语义门与闭环说明见 `docs/ECS_STRONGBOX.md`。

SSE 事件按 `event: ...\ndata: {...}\n\n` 分帧处理：`session` / `delta` /
`tool` / `tool_result` / `reason` / `error` / `approval` / `ask` / `done`。
审批与提问在对话流里就地回填，停止走 `/api/stop` 并 abort 本地流。

## 三套全屏工作台

顶栏 `对话 / Team / Cowork / Comfy` 是**工作模式划分**，与输入栏 `/approvals`
权限档位正交。Team / Cowork / Comfy 各自占满视口，骨架不同：

- **Team**（动作全在冻结面内）：成员花名册、团组授权、定向黑板流、冲突与一致性；
  `/api/team/post` 真写黑板，`/api/teamgroup/*` 真增删成员/供应商/授权。
- **Cowork**（扩展面 `*`）：资料空间、指哪改哪的区域共创（意见→预览→人确认→回滚）、
  自动任务事件闭环；动作由 `tuan_cli.office` 真模块执行，端点未注册进 `server.py`，
  默认 `tuan web` 需按上文两层约定接线。
- **Comfy**（动作全在冻结面内）：ComfyUI 式节点画布，见 `UI_REVIEW.md`。

三者均在顶栏内置模式下拉，可全屏内直接互切；窄屏两侧变互斥抽屉。

## ECS 安全系统

安全面板已升级为**效应契约沙箱**：三份契约（声明/预算/证明）、六个平面
（能力/效应/预算/执行/证明/恢复）、污点横切、可逆化改写、单调预算与执行档位。
实现了《为 Tuan 定制的安全系统升级》的 P0/P1 与部分 P2/P3，四套回归套件 20/20、
canary 三项全被拦。详见 [ECS.md](ECS.md)，模块在 `tuan_cli/ecs/`，
自检 `python -m tuan_cli.ecs.selftest`。

## 协作空间（Agent 系统）

`tuan_cli/space/` 把内存黑板换成 SQLite WAL、假路由换成真路由，并接上
数字员工工牌、事件触发与人机共创；工作台新增「空间」面板与团队视图入口。
九组验收 53/53，详见 [AGENT_SYSTEM.md](AGENT_SYSTEM.md)，
自检 `python -m tuan_cli.space.selftest`。

## 统一后端层

`tuan_cli/backends/` 把工作流节点、ECS 执行面、审计、Provider 能力矩阵、
密码学、Web API 收编成同一套可插拔契约；`tuan_cli/space/orchestration.py`
与 `vault.py` 补齐调度与凭证后端。20 个后端 / 2 条降级链，九组验收 65/65，
详见 [BACKENDS.md](BACKENDS.md)，自检 `python -m tuan_cli.backends.selftest`。

## Freehand 借鉴层（薄 Harness）

`tuan_cli/freehand/` 借鉴 `microsoft/FreeHand`（MIT, arXiv:2612.02442）的
「苦涩的教训」：模型可见面做减法（约 200 词、唯一 bash、自管 transcript、
单行计量、厚度三档），宿主强制面一项不减（ECS/effects/审计/账本）。
11 组验收 92/92，详见 [FREEHAND.md](FREEHAND.md)，
自检 `python -m tuan_cli.freehand.selftest`。厚度与四模式正交（`modes/*` 只读），
分界线测量装置与判红门禁已可执行但三平台实测未做。理念借鉴，非代码移植。

## 其他地方：组织层与两处短板

`tuan_cli/org/` 汇总本轮补齐的三处从未做过的模块：agent.yaml 完整解析 +
MyContext 岗位治理 + 工具 tiering 引擎（`schema.py`/`governance.py`）；
`tuan_cli/space/office_regions.py` 的 docx/xlsx/pptx 稳定区域定位（opt-in，
原 CoCreate 不改）；`tuan_cli/backends/native_adapters.py` 的四个原生适配器
请求构造 + SigV4 + 契约门禁（candidate_only）。
五组验收 65/65，详见 [OTHER_PLACES.md](OTHER_PLACES.md)，
自检 `python -m tuan_cli.org.selftest`。

## 交付收口：P0 三件事的装置与门禁

`tuan_cli/completion/` 把每轮反复列出的「改默认姿态 → 三平台出完整数字 →
/undo 口径对齐」推进到可执行装置：/undo 的 U1-U7 边界与真实回滚、真实工具
清单四级 tiering（AST 读源码，30 个工具名，不硬编码 375）、P0 发版门禁
（resolved 0/3，发版按预期被阻断）。**未改默认出网姿态与 README 首页口径**。
四组验收 46/46，详见 [COMPLETION.md](COMPLETION.md)，
自检 `python -m tuan_cli.completion.selftest`。

## Team Agent 本地实现（qwen_office 真模式）

`tuan_cli/office/` 把 `--mode` choices 里的纸面 `qwen_office` 接成真模式：
`office.mode.activate_qwen_office(kernel)` 注入 `office` / `office_protocol`
服务并注册四个 `team_*` 工具；`tools/team_tool.py` 优先走
`SpaceCollabBridge`，四个工具因此落到 SpaceDB（真路由 / 持久化 / 花名册）。
四项能力为**协作**（人+数字员工、多会话、@真路由、任务指派、带来源汇总）、
**人机共创**（文本与 docx/xlsx/pptx 稳定 region、多人同改、预览、人确认、回滚）、
**资料空间**（收录/搜索/分享清单/多选发起对话/版本历史）、
**自动任务**（事件订阅/幂等/ECS 裁决/本地受限执行/停用/失败原因）。

明确排除需云端的六项（云端常驻任务、APP 远控、三端同步、IM 实时订阅、
账号隔离、公网分享），见 [OFFICE.md](OFFICE.md) 与 `CLOUD_EXCLUDED`。工作台视觉与信息设计评审的落地记录见 [UI_REVIEW.md](UI_REVIEW.md)。
回归 `python -m tuan_cli.office.selftest` 106/106。工作台新增「办公」面板。

## 团队模式 × 安全沙箱

`tuan_cli/space/team.py` 把 swarm 的内存黑板/波次迁进 SQLite WAL（DAG 阻塞、
重启可恢复、结果落 artifact）；每个成员一套独立 ECS 会话 + 能力令牌 +
`budget_usage` 账本，并受团队共享天花板约束，grant 失效即 fail-closed。
`tuan_cli/ecs/enforce.py` 真实探测 Landlock ABI / NoNewPrivs / Job Object API，
`enforced` 严格等于「至少一条规则真的落地」，绝不把派生规则冒充内核强制；
文件树 SHA-256 差分作为证明面第一源真实采集，另两源如实标 `interface_only`。
九组回归 69/69，详见 [TEAM_SANDBOX.md](TEAM_SANDBOX.md)，
自检 `python -m tuan_cli.space.team_sandbox`。工作台新增「团队·沙箱」面板。

## 色调校正

回到仓库官方设计语言 `warm-paper base, olive-ink/moss/lime accents —
BRAND_PRIMARY="#5F6B43"` 的权重：橄榄 `#5F6B43` 为主、moss `#7E8C56`
为辅、lime `#B8D640` 只做点缀。此前页面被草绿 `#7A9C22` 与柠檬绿主导，
暖纸又被纯白玻璃层刷成灰白，深色还混进冷蓝光斑。现已把暖纸底
(`#F4F0E4`)、纸色半透明玻璃、橄榄系新拟物阴影、暖橄榄墨深色
(`#141610`) 与三颗橄榄/苔绿/暖赭光斑统一；粒子改暖墨+橄榄，
柠檬绿仅剩发送键一处。布局、DOM、交互、粒子算法均未动。

## 统一间距

此前间距是 3/5/7/9/10/11/13/14/18/22/26/30/44/70px 混杂的魔法数字，
共 169 处非刻度声明（10px 一个值就出现在 53 处）。现建立唯一刻度：

- 主刻度 4px 基数：`4 / 8 / 12 / 16 / 20 / 24 / 32 / 40 / 48 / 72`
- 半档 `--sp-hair:2px`：紧凑轨道与细线补偿
- 紧凑档 `--sp-tight:6px`：**仅**用于 ≤12px 字号的图标/徽标光学贴合
- 例外：`1px` 边框补偿、`0/auto/vh/em/%` 功能性单位保留字面值

267 处 padding/margin/gap 声明、380 个 px 记号全部改为具名变量；
HTML 内联 style 与 JS 动态文件树的 22px 层级缩进也收敛到 `--sp-4`(16px)。
顺手修掉行高不齐：三类状态行改 `white-space:nowrap` + `min-width:0` 省略，
手机端三行不再各自折行。只管间距，不碰 width/height/top/left/font-size、
色值、DOM、交互与粒子算法。

## 设计

- **v14 减法**：欢迎屏的背景彩色光斑 (`.ambient`)、WebGL 焦散光晕 (`.flux`)
  与大写 TUAN 呼吸粒子画布 (`#tuan-canvas`) 已从 DOM 中摘除，换一枚静态衬线
  排版字标；相关初始化路径靠守卫 early-return，不再有 rAF / WebGL 空转。
  原型期的粒子算法与光斑记录见本节历史说明，仅作留档，不是当前实现。
- **v17 字标重做**：参考 Claude Code 桌面端「一个文字层级 + 一个输入框」，
  进一步删掉 `#welcome::before` 的 50px / .18em / 26% 不透明水印与
  `::after` 发丝线，把 TUAN 收成 14px / .04em / 实色的衬线徽章，由
  3px 雕版方框 + 玻璃面 + 新拟物阴影承托；`#welcome` 改自适应高度，
  一次压掉历史累加的五档固定高度。
- **v18 只有粒子**：按需求把 TUAN 呼吸粒子点阵请回来，撤掉 v17 的
  3px 方框徽章；`.ambient` / `.flux` / `.grain` / 暖纸水渍底与位移折射
  滤镜保持下线，粒子直接落在暖纸底上，背后没有任何羽化场或折射源。
  `prefers-reduced-motion` 仍降级为静态字标。
- 液态玻璃作「面」，新拟物双阴影作「控件」，去掉竖向高亮条、三点思考动画、
  评分条、圆形头像、气泡尖角等对话模板语汇。
- 档位使用仓库真名：`/approvals` 三档、`/mode` 四档（L0/L2/L3/L4）、
  `/effort` 三档；顶栏、composer、设置页、安全面板、审批卡五处双向同步。

## 已验证 / 限制

用按上述协议实现的同源服务（**含第二层预览扩展端点**）跑通：9 类冻结面 GET、
`/api/chat` SSE 流式、审批回填、
`/api/mode`、`/api/effort`、`/api/undo`、`/api/compact`、Esc 停止、真实会话历史、
文件树与 diff 面板、团队·沙箱面板、办公面板（各两个 `*` 端点）、390dp 手机 LIVE；1440 / 390 / 320dp / 844×390 横屏零横向溢出、
零 JS 报错；`prefers-reduced-motion` 回退静态 TUAN 字标。

未在本仓库的真实 `tuan web` 实例上加模型跑过（验证环境无 provider 配置），
**表中 `*` 端点也未经真实 `server.py` 验证**；
`/api/ecs/*` 的验证响应由同协议服务直接调用真实 `tuan_cli.ecs` 模块生成。
LIVE 时隐藏演示会话组与演示审批命令；任务面板为本地清单，不写回后端。

补充：LIVE 下若某个端点不可用（尤其是标 `*` 的预览扩展端点未注册进 `server.py`），工作台会在右栏标签下方显示一条默认可收起的「N 项数据未就绪」，逐项列出中文原因与端点名；全部正常时该条完全隐藏，不占空间。
