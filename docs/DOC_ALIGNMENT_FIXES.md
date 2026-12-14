# 全量 MD 文档盘点与对齐修正记录

> 本轮任务：找出**所有** MD 文档，逐条与现实代码核对并修正。
> 现场基准：`web/workbench-preview` 分支树，代码真值由
> `scripts/check_doc_alignment.py` 生成（见 [DOC_ALIGNMENT.md](DOC_ALIGNMENT.md)）。

## 1. 盘点结果

远端分支共 **1111 份 `.md`**（含 `tuan_cli/resources/` 下的技能/资源数据文件）：

| 分区 | 份数 | 处置 |
|---|---:|---|
| `tuan_cli/resources/` | 989 | 技能与资源数据，非叙述文档，不参与断言核对 |
| `docs/` | 51 | 叙述文档，逐条核对 |
| `wiki/` | 33 | 概念百科，逐条核对 |
| 仓库根级 | 22 | 对外入口 / 十语种 README，逐条核对 |
| `tuan_cli/ports/` | 7 | 移植状态说明，核对 |
| 其他（`.github/` `bench/` `examples/` `ide/` `scripts/debug/`） | 8 | 核对 |
| `THIRD_PARTY_LICENSES/` | 1 | 许可说明，不参与 |

校验器排除 989 份资源数据与少量结果文件，覆盖 **118 份文档性 MD、86 条数量断言**。
另有 32 项登记在「历史/过程文档」里，不判红。

## 2. 代码真值（本轮现场读取）

| 指标 | 值 | 权威来源 |
|---|---:|---|
| 版本 / 包名 | 0.5.5 / tuan-cli | `version.py` / `pyproject.toml` |
| Providers | 63 | `provider_catalog.ALL_PROVIDERS` |
| 模型条目 | 1486 | `provider_catalog.MODEL_LISTS` |
| 核心 / 含嵌套子命令 | 93 / 458 | `cli.parser.build_parser()` |
| 斜杠命令 | 96 | `cmd_slash.SLASH_COMMAND_NAMES`（`scripts/count_slash_commands.py` 同值） |
| UI 语种 | 10 | `i18n.LANGUAGES` |
| Web API 端点 | 95 | `bench/api-contract.json` `web_api` |
| 契约快照 | 9 面 / 684 条 | `bench/api-contract.json` |
| `cli_surface` / `tool_protocol` | 191 / 282 | 契约 `faces` |
| Python 文件 / 行数 / 测试文件 | 1156 / 346118 / 552 | 目录现场统计 |

注意两个容易混的口径：契约里 `cli_surface.subcommands=95` 是**冻结面声明的
子命令名清单**，与 `build_parser()` 的 93 核心不同；`tool_protocol=282` 是按
`core_tool:` / `deferred_tool:` / `exposure:` 前缀展开后的条目数，早期文档写的
70 条只是未展开的口径。二者都已在 `API_FREEZE.md` 注明。

## 3. 逐条修正

### 3.1 十语种 README 与命令面

| 文件 | 原值 | 改为 | 依据 |
|---|---|---|---|
| `README.md` | 95 slash commands（2 处） | 96 | `SLASH_COMMAND_NAMES` |
| `README.md` | `93 core subcommands + 93 slash commands` | `+ 96 slash commands` | 同上 |
| `README.md` | `currently 95 commands, 20 core + 38 expert tier + 37 additional` | `96 … + 38 additional` | `count_slash_commands.py` |
| `README_ja.md` | `93 サブコマンド + 93 スラッシュコマンド` | `+ 96` | 同上 |
| `README_zh-CN.md` | 95 个斜杠命令 | 96 个 | 同上 |
| 全部 10 份 `README*.md` | `1400+ models`（各语种对应名词） | `1486` + 原语种名词 | `MODEL_LISTS` 合计 |

### 3.2 契约治理文档

| 文件 | 原值 | 改为 |
|---|---|---|
| `docs/API_FREEZE.md` §7 | `95 slash + 95 子命令` | `96 slash + 95 子命令` |
| `docs/API_FREEZE.md` §7/§8.1 | `tool_protocol 70` | `282` |
| `docs/API_FREEZE.md` §7 | `合计 471 条 / 9 个面` | `684 条 / 9 个面` + 展开口径说明 |
| `docs/API_FREEZE.md` 非冻结区 | — | 新增预览扩展端点不属 95 端点冻结面的说明 |
| `docs/API_FREEZE_REVIEW.md` | 471 条 / 70 条（4 处） | 684 条 / 282 条 |
| `docs/ROADMAP.md` §2 | 工具协议 70 条、9 面 471 条 | 282 条、9 面 684 条 |
| `docs/preview/BACKENDS.md` | API 契约快照 471 条/9 面 | 684 条/9 面 |

`CHANGELOG.md`、§9 推进记录里的「9 面 471 条」是**当时的推进记录**，按历史
原样保留；`API_FREEZE.md` 已加「当前值一律以本表与快照为准」的指引。

### 3.3 wiki 概念百科

| 文件 | 修正 |
|---|---|
| `wiki/index.md` §0/§1 | 快照日期改 2026-12-13 现场复核；`~723 文件 / ~17.2 万行` → `1156 / 约 34.6 万行`；子命令 94→93、斜杠 88→96、Python 文件/行数/测试文件/Provider 全部刷新；补真值来源注 |
| `wiki/cli.md` | 92 顶层（含嵌套 194）→ 93 核心（含嵌套 458）；91 斜杠 → 96（含关键文件表、卖点、help 覆盖共 8 处） |
| `wiki/models.md` / `architecture.md` / `parity.md` / `docs/AGENT-EVOLUTION-ROADMAP.md` | 58 Provider → 63 |
| 全部 wiki 条目头部 | `N 文件/M 行` 按 `tuan_cli/<域>/` 目录现场重新统计（如 `cli/` 127/29500 → 130/37263、`web/` 16/11833 → 34/20200） |
| `wiki/web.md` | 补 `tuan web` 一步呼出（无 `/web`）、`server.py` 95 端点、`tuan-web.css` 令牌表与契约门禁；局限里注明预览扩展端点不在冻结面 |

### 3.4 设计语言与入口（易误读的两处）

- `ARCHITECTURE.md` §7.5 / `ARCHITECTURE_EN.md` §6.5：标题与首句的
  **`/web` 呼出** 改为 **`tuan web` 一步呼出**，并明确仓库「no TUI、no `/web`、
  no copy-paste」；补一段**两套令牌各管一摊**：`ui/theme.py` 的
  `BRAND_PRIMARY="#5F6B43"` / `BRAND_SECONDARY="#B5C979"` 是 TUI skin / 官网，
  `web/assets/tuan-web.css` 的 olive `#7A9C22` + lime `#B8D640` 是 Web 工作台，
  `docs/preview/` 可选原型按官网品牌色取色但不参与默认拼装。
  §7.5 描述的 CSS 令牌表经核对**与现实文件完全一致**，故色值未动。
- `docs/preview/README.md`：接线契约拆成**两层** —— 第一层是 `server.py` 真实
  注册的 95 端点冻结面；第二层（表内标 `*`）`/api/ecs/*`、`/api/space/*`、
  `/api/freehand/*`、`/api/org/*`、`/api/completion/*`、`/api/backends/*` 与
  `/api/effort` **并未注册在 `server.py`**，也不在契约快照里，由预览层同源扩展
  服务提供。同时修正「已验证」段的口径，不再让人误以为真实 `tuan web` 会提供。

### 3.5 历史文档

- `VERSION_FAQ.md` / `VERSION_POLICY.md` 补「历史快照」时点声明，指明当前值以
  `README.md` 生成块与本报告为准。
- 归档文档（`CHANGELOG*`、`docs/archive/`、`docs/parity/`、`docs/slogans/`、
  `scripts/debug/TUAN_CLI_EVALUATION.md` 等）的旧数字**一律不改**：它们记录当时
  状态，由校验器登记为 historical notes 并要求带时点声明。

### 3.6 索引与新增件

- `docs/README.md` 补 `DOC_ALIGNMENT.md`、`preview/`、`API_FREEZE.md`、
  `API_ENDPOINTS.md` 四个索引项。
- 新增 `scripts/check_doc_alignment.py`：现场读代码真值，扫描全部文档性 MD 的
  数量断言，现行漂移判红（exit 1），历史文档只登记；`--emit` 生成
  `docs/DOC_ALIGNMENT.md`，`--json` 输出机器可读结果。
- 新增本文件 `docs/DOC_ALIGNMENT_FIXES.md`。

## 4. 验证

```
python scripts/check_doc_alignment.py          # 86 条断言 / 现行漂移 0 / 历史登记 32
python scripts/readme_numbers.py --check       # OK (v0.5.5 / 63 / 93 core / 10)
python scripts/api_contract.py --check         # 未变条目 684 / 新增 0 / 门禁通过
python scripts/verify_doc_numbers.py           # 全部一致（51 条断言 + 基准真值）
python scripts/check_locales.py                # 10 locale / 每 205 key / 零漂移
```

## 5. 边界

- 本轮**只改文档、新增一个纯校验脚本**；未动 `web/server.py`、`api_contract.py`、
  `bench/api-contract.json`、`ui/theme.py`、`tuan-web.css` 与任何生产代码，因此
  既有 CI 门禁全部保持绿。
- 校验器只覆盖「数量断言」。命令名/路径存在性、语义描述、示例代码可运行性
  另由 `api_contract.py --check`、`tests/` 与人工 review 覆盖；`wiki/index.md`
  的「测试用例（收集）8493」明确标为历史快照、本轮未现场复核。
- 本地校验环境需要仓库声明的两个核心依赖（`rich` / `prompt_toolkit`），因为
  `build_parser()` 会加载 `ui.format`。这与 `pyproject.toml` 一致。

## 6. 追加轮次：团队模式 × 安全沙箱（不产生文档漂移）

新增 `tuan_cli/space/team.py`（DAG 波次落 SQLite、重启可恢复、成员级
ECS 会话/令牌/预算 + 团队共享天花板 + grant fail-closed）、
`tuan_cli/ecs/enforce.py`（Landlock ABI 等平台真实探测、派生规则落地体检、
`enforced == bool(applied)`、文件树 SHA-256 证据、SandboxManager 桥）、
`tuan_cli/space/team_sandbox.py`（九组 69/69）。工作台新增「团队·沙箱」面板。

文档同步：`docs/preview/TEAM_SANDBOX.md` 新增；
`docs/preview/README.md` 按**上一轮刚确立的两层约定**把
`/api/teamsandbox/*` 标为第二层预览扩展面（`*`），未冒充 `server.py` 的
95 端点冻结面；`docs/README.md` 索引补齐；`scripts/check_doc_alignment.py`
把 `docs/DOC_ALIGNMENT_FIXES.md` 归入过程文档——它逐条引用「原值 → 新值」，
原值是有意保留的史料，不应被当作现状断言判红（这是校验器自身的一处盲区）。

现场真值因新增 3 个 py 文件刷新为 1159 文件 / 347081 行；契约、README
数字块、十语种 key 全部未动。复核结果：93 条断言 / 现行漂移 0 /
历史登记 35，四个官方门禁全绿。

## 7. 追加轮次：Team Agent 本地实现（qwen_office 真模式）

新增 `tuan_cli/office/` 九个文件：把 `--mode` choices 里的纸面 `qwen_office`
接成真模式（`mode.py` 注入 `office` / `office_protocol` 并注册四个 `team_*`
工具，`tools/team_tool.py` 优先走 `SpaceCollabBridge`），串起四项本地能力：
协作（`room.py`）、人机共创（`cocreate.py`）、资料空间（`vault.py`）、
自动任务（`autotasks.py`），加关联信息源（`sources.py`）、协议桥
（`protocol_bridge.py`）与 106/106 回归（`selftest.py`）。六项需云端的能力
在 `CLOUD_EXCLUDED` 与 `doctor()` 里明确列为不做。

文档同步：`docs/preview/OFFICE.md` 新增；`docs/preview/README.md` 把
`/api/office/*` 标为第二层预览扩展面（`*`）并补段落；`docs/README.md`
索引补齐；工作台新增「办公」面板与两个 `*` 端点。顺带修了
`tools/record_replay.py` 在 Linux 取 `ctypes.windll` 导致 `tuan_cli.tools`
包导入失败的真实缺陷。

现场真值因新增 py 文件刷新；契约快照、README 生成数字块、十语种 key
全部未动。复核：现行漂移 0，四个官方门禁全绿。

## 8. 追加轮次：异常即放行全局扫荡（独立安全提交）

本轮按 0.5.5 review 的即时动作，只提交安全判据修复、专项回归与扫描门禁，
不混 UI / 发布件 / 数字校准。新增 `docs/SECURITY_FAILOPEN_SWEEP.md`、
`tests/test_failopen_sweep.py`（15/15）、`scripts/scan_failopen.py`
（`--check --emit`，532 处候选 / 34 处判据模块命中 / 0 未解释命中）与
`scripts/failopen_inventory.txt`；修 `core/tool_executor.py` 六处、
`ext/security_gate.py` 打分库异常、`ecs/planes.py` 硬红线引擎异常共 8 处
「异常即放行」。`docs/README.md` 索引补齐。既有安全回归 253 passed，
API 契约快照、README 生成数字块、十语种 key 未动。

## 9. 追加轮次：Web 工作台评审落地（对比度 / 右栏 / 层级 / 文案）

按 `docs/preview/UI_REVIEW.md` 七条改法改 `docs/preview/工作台_优化设计.html`
并同步 `tuan_cli/web/_frontend_preview.py`：可读性 token 提到 WCAG AA 以上、
办公面板默认只露三个数 + 六项折叠且异常才自动展开、H1 归位与粒子字标缩小、
三档状态色、去内部黑话、四个 chips 统一「动词+对象」、单 primary、
左栏空态示例任务、图标统一 16px/1.5px。顺带修前端 `by_state` 取值缺陷。
`docs/preview/README.md` 与 `docs/README.md` 索引补齐。
五视口实拍零溢出零 JS 错误，注入式异常态与空态点击均验证；
API 契约快照、README 生成数字块、十语种 key 未动。

## 10. 回退轮次：评审驱动视觉改造撤销，只保留最小信息改进

`docs/preview/工作台_优化设计.html` 与 `tuan_cli/web/_frontend_preview.py`
回到「用户发评审意见前的原版」(`a98c0a3`)：撤销对比度 token、H1/welcome 几何、
图标统一、starter/sb-new 外观、深色 token 全部改动（根因：粒子字形被压扁并
与 H1 重叠、四级文字层级塌成两级）。保留四项无视觉副作用的改进：右栏三数 +
六折叠且异常才展开、状态色新类、去内部黑话与 chips 文案统一、左栏空态示例。
原版 CSS 是新版严格前缀（仅追加 1449 字节新类），DOM/JS 只动办公面板、
四个 chips 文本与空态 fallback。`docs/preview/UI_REVIEW.md` 重写为回退记录。
五视口零溢出零 JS 错误，异常态/空态点击均验证；契约快照、生成数字、语料 key 未动。

## 11. 追加轮次：回退基底上的信息层完善

严格前缀不变（仅再追加 1149 字节新类，DOM 加一个默认 hidden 的状态条）：
20 处 refreshPanels 静默 catch + 3 处 bootLink catch 改为可见可归因的
「N 项数据未就绪」，命中预览扩展端点时给出接线说明；7 个面板回归数字统一
`.ok/.warn/.bad` 状态色；其余面板英文黑话换用户语言；修 `api()` 把
`HTTP 404` / `Failed to fetch` 映射成中文短因。几何/粒子/层级/色板/主按钮/
间距刻度与发意见前原版逐项一致。五视口零溢出零 JS 错误，正常态、注入 404、
注入部分失败三态验证；`docs/preview/UI_REVIEW.md` 追加该轮记录，
`docs/preview/README.md` 补状态条说明。契约快照、生成数字、十语种 key 未动。

## 12. 交互闭环轮次：竞态护栏、幂等收尾、静默失败清零

纯 JS 改动，CSS 严格前缀不变（本轮零 CSS 追加），DOM 结构不动：新增
`LINK.openSeq`/`LINK.sentSinceOpen` 防 `/api/history` 迟到响应清空对话，
`endLive` 幂等，模式 POST 失败拉 `/api/info` 回填 UI，7 处静默 catch 改可见反馈
（全文残留 0），SSE `data:` 多行按规范拼接，`offlinePlaceholders()` 覆盖
`file://` 早退与探测失败两条路径。验证含正常流式、A→B 竞态、在途发消息、
linkNew 在途、模式 500 恢复、离线 file:// 六态，零 JS 报错；五视口几何与
发意见前原版逐项一致。`docs/preview/UI_REVIEW.md` 追加该轮记录。契约快照、
生成数字、十语种 key、`server.py` 冻结面未动。

## 13. 顶栏语义归位与三模式差异化工作台

按用户口径把顶栏 `#modeSeg` 从 `/mode` 四档改为 对话 / Team / Cowork / Comfy
工作模式划分，`/mode` 四档留在设置页与斜杠命令；输入栏 `#permPill` 明确为唯一
`/approvals` 权限切换入口。三模式接真端点并显示不同看板：Team 用
`/api/team/board` + `/api/teamgroup/snapshot`、Comfy 用四个 `/api/mh/*`（均冻结面内），
Cowork 用标 `*` 的 `/api/office/doctor` 并在脚注如实标注；右栏默认面板随模式切换。
窄屏由视图菜单 `data-wm` 分组进入。验证 15 组视口×模式零溢出零 JS 错误、7 个真端点、
注入 404 归因与空态、既有四项回归；`docs/preview/UI_REVIEW.md` 追加该轮记录。
CSS 严格前缀不变，契约快照、生成数字、十语种 key、`server.py` 冻结面未动。

## 14. Comfy 模式：只读看板 → 真可操作节点视频工作台

按用户要求把 Comfy 从四张只读卡升级为 ComfyUI 式可编辑节点画布：32 种节点族
取自 `comfy_nodes.COMFY_NODE_TYPES` 与 `graph_api.suite_exec_fn`；画布支持增删/拖动/
连边/参数 JSON 编辑；全部动作走冻结面真端点 `/api/graph/*`（预置/保存/校验/运行/历史）、
`/api/media/*`（队列 submit/cancel/clear/jobs）、`/api/mh/*`（项目/场景/预览/渲染/jobs/媒体）。
本地验证服务改为直接 import 仓库模块真执行（`run_graph`、`GraphStore`、`RunLog`、
`MediaQueue`、`mh_runner`），实测 19 个端点调用、真图运行结果 ` · 青小团数据流图`、
真任务 done、真文件原子写与回读；五视口零溢出零 JS 错误，注入 404 中文归因与
既有回归仍绿。`docs/preview/UI_REVIEW.md` 追加该轮记录。CSS 严格前缀不变，
契约快照、生成数字、十语种 key、`server.py` 冻结面未动。

## 15. Comfy 全屏完整工作台（ComfyUI 式骨架）

按用户「先改全屏再继续」的要求，把 Comfy 从对话列卡片升级为独立全屏应用：
自有顶栏（含模式切换）、左节点库/工作流/模型栏、深墨网格无限画布（缩放平移、
圆点端口连线、分组色节点）、右检查器/队列/项目/历史栏、底栏状态；窄屏双侧抽屉+遮罩。
真端点全部沿用（19 个调用含 PUT），画布交互与全屏开关为新增。验证含盒模型、
缩放平移、过滤、增删改节点与连线、真图运行、保存校验、任务队列、场景写入回读、
预览渲染、五视口与既有回归，零 JS 错误；修掉 `.cf-body` 类名冲突导致画布塌成 0、
窄屏按钮挤出视口、全屏无法切模式三处缺陷。`docs/preview/UI_REVIEW.md` 追加该轮记录。
CSS 严格前缀不变，契约快照、生成数字、十语种 key、`server.py` 冻结面未动。

## 16. Team / Cowork 全屏工作台与端点登记

把 Team / Cowork 从对话列只读卡片升级为与 Comfy 同等量级、骨架各异的全屏工作台；
Team 动作全部落在冻结面（`/api/team/*`、`/api/teamgroup/*`），Cowork 走 README 已标
`*` 的预览扩展面（`/api/office/*`），并在 `docs/preview/README.md` 的端点表新增
三行登记与「三套全屏工作台」说明，明确默认 `tuan web` 需按两层约定接线。
验证服务改为直连 `tuan_cli.core.team_group`、`CollaborationProtocol` 与真 `Office`
实例，21 个端点调用、真写入/真执行、五视口与既有回归全绿，零 JS 错误；
修掉 `wfAct` 局部 `body` 遮蔽全局 document.body 导致模式切换崩溃的缺陷。
`docs/preview/UI_REVIEW.md` 追加该轮记录。CSS 严格前缀不变，契约快照、
生成数字、十语种 key、`server.py` 冻结面未动。

## 17. 26 项覆盖层整层撤销与两处非视觉完善

按用户「全部改回我发给你那个修改意见之前的样式」，整层撤销 26 项 UI 改造覆盖层，
样式与 DOM 视觉结构逐字节回到 d2161a7（CSS 全文与 DOM 去 script 后比对通过）。
继续完善只在非视觉层：三套全屏工作台新增 Esc 退出（输入框内不触发）、
离线切模式回落 chat 以免顶栏与界面不一致、端点恢复成功后状态条自动撤下失败记账。验证含五视口零溢出零 JS 错误、
三套全屏与既有回归复绿、文档漂移 0、fail-open 15/15。
`docs/preview/UI_REVIEW.md` 追加该轮记录；契约快照、生成数字、十语种 key、
`server.py` 冻结面未动。

## 18. 回退版 Comfy 模式能力层完善

在样式逐字节回到意见前（d2161a7）的基底上继续完善 Comfy：`<style>` 全文未动，
仅既有 `.cf-bar-tools` 追加撤销/重做/复制/导出/导入 5 个沿用 `.cf-btn` 的按钮。
新增 60 步撤销重做快照栈（覆盖 10 个图变更入口）、dirty 标记、连线判据
（端口/重复边/成环 DFS）、递增唯一 id、悬空边清理、Comfy 内快捷键体系与
Esc 三层退出（修上一轮 Esc 直接退出全屏的回归）、运行结果映射回节点卡片、
`/api/graph/get?id=` 真端点载入列表、预置图 gid 同步与 dirty 确认、
工作流 JSON 导出/导入、窄桌面顶栏 ⋯ 自适应收纳（修 1024 下运行按钮被裁）。
实测五视口零溢出零 JS 错误、三套全屏与既有回归复绿、文档漂移 0、
fail-open 15/15。`docs/preview/UI_REVIEW.md` 追加该轮记录；契约快照、
生成数字、十语种 key、`server.py` 冻结面未动。

## 19. Comfy 类型化端口与编辑闭环

`<style>` 仍逐字节等于意见前基底。修真缺陷：`cfData()` 此前把端口全写
`ptype:'any'`，架空后端 `DataFlowGraph.connect()` 的类型兼容校验
（实测 `model→text` 后端本会拒绝，全 any 则放行）。现按端口名+节点语义
对齐 `PORT_TYPES` 推断真实类型，端口圆点类型着色，连线拦截不兼容组合。
另补拖拽连线预览（虚线贝塞尔 + 统一 cfConnect）、多选/框选/批量复制删除/
方向键微调、从 CF_TYPES 默认值生成的类型化参数表单（可切回 JSON）、
localStorage 草稿恢复。连带修 5 个实测缺陷：新节点落点重叠压住端口、
Shift 多选集合与高亮只剩一个、两个 Esc 监听抢处理导致退出全屏、
带 action 的 toast 因 pointer-events/z-index 从来点不到、草稿误存操作前快照。
实测草稿刷新前后 6 节点一致、五视口零溢出零 JS 错误、既有回归复绿、
文档漂移 0、fail-open 15/15。`docs/preview/UI_REVIEW.md` 追加记录；
契约快照、生成数字、十语种 key、`server.py` 冻结面未动。

## 20. 沙箱执行面：Strongbox 真强隔离

新增 opt-in `tuan_cli/ecs/strongbox.py` 与 `box_selftest.py`，把 ECS 的
`ISOLATE` 裁决从"接线体检"推到真子进程强制：工作区副本、NoNewPrivs、
rlimits、setsid、netns 或 seccomp BPF 出网拒绝、Landlock ABI>=1 时
`restrict_self`；核心护栏双缺 fail-closed 不启动命令。证明面两源改为
append-only JSONL 哈希链，接入 `ProofPlane.verify`；`enforce.doctor()`
升 `ecs-enforce-p2` 并报告档位，工作台安全面板追加一行显示。
新回归七组 45/45 接入主自检；`scan_failopen.py` 判据模块清单加入
`ecs/strongbox.py`，未解释命中仍 0。详见 `docs/ECS_STRONGBOX.md` 与
`docs/preview/UI_REVIEW.md`。契约快照、README 生成数字、十语种 key、
`server.py` 冻结面与默认前端拼装未动；默认出网姿态未改。

## 21. 沙箱生产接线与三平台基准装置

`SandboxManager.DEFAULT_POLICY` 加默认关闭的 `strongbox_on_local`，
开启后 `_execute_backend` 走 `_execute_strongbox`（core 护栏双缺
`terminal_refusal`，不退化裸跑）；`egress_plan.STRONG_BACKENDS` 登记
`strongbox`；`core/sandbox_provider.py` 注册 `StrongboxSandbox`。
新增 `ecs/box_bench.py`（4 任务×3 次真跑、带 platform 存档、
`GATE-BOX-*` 判红门禁），`completion/release_gate.py` 的 three_platform
只并入装置状态、仍 `device-ready / resolved 0/3`。
`ecs/enforce.doctor()` 加轻量 `wiring` 字段，工作台安全面板追加一行。
`ecs/box_selftest.py` 扩到八组 71/71，`ecs/selftest.py` 连带通过；
`scan_failopen.py` 新增一条设计内降级豁免、未解释命中仍 0。
详见 `docs/ECS_STRONGBOX.md`、`docs/preview/UI_REVIEW.md`。
契约快照、README 生成数字、十语种 key、`server.py` 冻结面、默认前端拼装
与默认出网姿态均未改。

## 22. 第三条判据与学习层对抗评估

新增 opt-in `ecs/semantic_judge.py`（7 规则，与 effects.analyze 并立交叉
核对，抓 3 个未声明语义缺口）与 `ecs/learner_adversarial.py`（投毒/漂移/
回放/冷启动四套件 + ADV 判红门禁，真调 SecurityLearner）。
`ECS.cross_check_semantics()` 为 opt-in 入口，`submit()` 不变；
`enforce.doctor()` 加 `semantic_judge` / `adversarial` 轻量字段；
`box_selftest` 扩到十组 94/94。工作台安全面板加语义行与独立
`#ecsAdvLine`（真值来自 `/api/ecs/bench` 的 `adversarial`）。
`scan_failopen.py` 判据模块清单加入三个新模块、未解释命中仍 0。
详见 `docs/ECS_STRONGBOX.md`、`docs/preview/UI_REVIEW.md`。
契约快照、README 生成数字、十语种 key、`server.py` 冻结面、
默认前端拼装与默认出网姿态均未改。

## 23. ECS 闭环：语义门进裁决 + 执行后证明

`ECS.__init__` 加默认关闭的 `semantic_gate`，开启后 `submit()` 真调
`semantic_judge.cross_check`，`undeclared_semantics` → ISOLATE/人工；
关闭时默认路径不变。新增 `ECS.execute_and_verify()`：strongbox 真差分
作 observed 喂 `self.verify()` 完整闭环（终止/回滚/吊销令牌/告警），
两份证明结论并列保留，无证书时 `proof_not_verifiable` 不伪造。
`enforce.doctor()` 加轻量 `closed_loop`，`ECS.doctor()` 报开关；
工作台安全面板追加闭环状态行。修掉一个实测假绿（observed 字段名错位
导致漏报被判合规）与一个前端反向文案。`box_selftest` 扩到十一组
114/114 并由 `ecs.selftest` 连带通过；`scan_failopen.py` 未解释命中
仍 0。详见 `docs/ECS_STRONGBOX.md`、`docs/preview/UI_REVIEW.md`。
契约快照、README 生成数字、十语种 key、`server.py` 冻结面、
默认前端拼装与默认出网姿态均未改。

## 24. TUAN 字标后方自由流动玻璃光效

把「三个 radial-gradient 圆 + keyframes 漂移」换成 WebGL 片元着色器主路径
（FBM + 两级 domain warping + 等值面光带 + 梯度法线焦散 + 通道色散 +
径向羽化），Canvas2D metaball 势场作降级；参考 mesh-gradient「低分辨率放大」、
Stripe FBM/domain warping、gooey metaball、Apple Liquid Glass 位移图与焦散、
UITweak 邻近色相配色。`<style>` 仍是意见前基底严格前缀，只追加新类；
旧 `.orb` 用追加规则隐藏；粒子逻辑、端点契约、十语种 key、默认前端拼装
与后端 Python 均未改。实现依据与验证数据见 `docs/preview/UI_REVIEW.md`。

## 25. 流动光效交互呼应与性能收口

光效追加层内修四个实测缺陷：`measure()` 每帧强制布局写（改几何 key 缓存，
`rectWrites` 稳定）、hero 移除后 rAF 空转（失败即 `stop()`）、WebGL 主路径
每 420ms 更新一个不生效的 SVG 滤镜（限定 `!glOK`）、`onScroll` 挂 window
但真正滚动容器是 `#convo`（改挂 `convo` 读 `scrollTop`）。shader 加
`u_mouse` / `u_scroll` 做缓动指针与滚动相位呼应，降级路径同步接入并复用
`ImageData`（配 `d.fill(0)` 防残影）。`<style>` 仍是意见前基底严格前缀；
后端 Python、端点契约、十语种 key、默认前端拼装均未改。详见
`docs/preview/UI_REVIEW.md`。

## 26. 字标与页面背景硬切线 / 色不一致

根因是 `#tuan-canvas` 旧版柔光：径向半径按宽度取 `max(w*.4,120)`（桌面
302px）远超 canvas 高 268，`fillRect` 在矩形边缘硬裁出水平切线；且它位于
`.app`（z=2）叠在 `#flux` 浅绿玻璃之上，形成暗橄榄 + 浅青柠两套色。
删除该 glow 的 `fillRect`（功能与 flux 重复），粒子点阵/呼吸/斥力/尾迹
与 `<style>` 全部未动。逐元素隐藏归因 + 像素采样：修前 x=700 在
y=150→160 骤降 7/7/7，修后边界连续（多视口最大单步 2，噪点级）。详见
`docs/preview/UI_REVIEW.md`。

## 27. 光晕静止帧、相位连续性与上下文恢复

修四处：`syncPalette()` 在 reduced-motion 下主题切换显式重绘（否则透明
canvas 沿用浅色 shader 色板，仅被深色底压暗）；`onScroll` 的 REDUCE 分支
`measure()+draw(STATIC_T)` 让静止帧跟随滚动；滚动相位由 `±3` wrap 改
`clamp(±1.2)` + 每帧 `.985` 衰减，消除一次跳 6 的流场突变；新增
`webglcontextlost/restored` 自动降级与恢复。另确认光区内外颜色差为
噪点级、shader 基色与 `BRAND_PRIMARY #5F6B43` 对齐。`<style>`、粒子
逻辑、后端 Python、契约快照与默认前端拼装均未改。详见
`docs/preview/UI_REVIEW.md`。

## 28. 光晕无效装饰层收敛与运行时动效偏好

冻结逐层归因实测 `.flux-caustic` 平均 RGB 贡献仅 0.0421 而每帧写
transform 并强制合成层（shader 内已有真焦散），删 DOM 层、追加层规则与
两处 transform 写；`matchMedia` 改监听 `change`，运行中切换 reduce 立即
停 rAF 画静止帧、切回恢复流动；WebGL link 后释放 shader、上下文
lost/restored 释放旧 program。`<style>` 基底、粒子逻辑、后端 Python、
契约快照、README 生成数字、十语种 key、默认前端拼装均未改。详见
`docs/preview/UI_REVIEW.md`。

## 29. 光晕恢复闭环与全屏遮挡停绘

修「只能停不能恢复」：`frame()` 在 hero 移除时 `stop()`，但 `start()` 只在
初始化 / visibilitychange / reduce 切回调用，`heroMode(true)` 仅重启粒子，
导致新建会话与退出全屏后光晕永久 `display:none`。flux 追加层加
`scheduleResume()`（由 `measure()` 裁决、`resumePending` 去重）+
`MutationObserver` 观察 body 的 `class`/`data-workmode` 与 `#convoInner`
的 `childList`，`onResize` 同排；`measure()` 另判 `wf-full-open`/
`cf-full-open` 避免全屏遮挡时 30fps 空转。实测三套全屏进出与新建会话
停/恢复闭环。`startParticles`、粒子逻辑、`<style>` 基底、后端 Python、
契约快照、README 生成数字、十语种 key、默认前端拼装均未改。详见
`docs/preview/UI_REVIEW.md`。

## 30. 官方默认 Web 前端窄屏视口撑破与死变量

本轮不碰预览原型，改的是 `frontend.py` 默认拼装的官方前端。
320dp 实测 `#mode-row` 被「一行四色分段按键」层改为 `nowrap` 后，
子元素最小宽度 334px > 行宽 303px，把移动版 layout viewport 撑到
351px，导致 `position:fixed` 的 `#mobile-topbar` / `#side-scrim` 一起
变宽、整页横向滚动 31px。只在既有 `@media (max-width:360px)` 档内
追加 `overflow-x:auto`（隐藏滚动条 + 触屏惯性），让该行内部横滑；
修后 320/360dp `scrollWidth` 回到视口宽，`git-chip` 横滑后仍在行内可点。
另把 `_frontend_body.py` 的 `var(--muted)` 改成真令牌
`var(--color-text-muted)`（原为未定义变量，计算色静默失效）。
六视口零横向滚动零 JS 错误、`frontend.py` 拼装逐字节一致。详见
`docs/WEB_FRONTEND_FIXES.md`；端点契约、README 生成数字、十语种 key、
后端 Python 与预览原型均未改。
