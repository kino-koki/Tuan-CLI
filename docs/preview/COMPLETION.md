# 交付收口：把 P0 三件事推进到可执行装置与判红门禁

> 承接 ECS / 协作空间 / 全后端 / FreeHand 借鉴层 / 组织层五轮之后，
> 处理每轮文档都写在同一句里、且**每轮都刻意不改**的那行：
> 「下一步按价值排序：改默认姿态 → 三平台出完整数字 → /undo 口径对齐实现」。
>
> 本轮不冒充「已修默认」，而是把这三件事从**待办清单**变成**可跑、可判红、
> 可体检的装置**。opt-in 包 `tuan_cli/completion/`，`main` 与默认姿态均未动。

## 为什么不是直接改默认值

README 首页明写「outbound network is allowed by default」，安全 backlog 的
P0 三件事是**产品/发布决策**：翻默认值要三平台回归 + 用户预期迁移说明 + README
口径同步；宣称三平台验证要有带 platform 的真实存档；宣称精确 /undo 要先消除
shell 副作用边界。前几轮一直不翻，是有意区分「能力做实」与「对外宣称」。

所以本轮的口径是：**装置先可执行，宣称必须有证据**。

## 一、`undo_scope.py` — /undo 口径对齐

`core/ledger.py::MutationLedger` 只对经过账本的写做快照与精确回滚，
shell 命令产生的文件树副作用不在账本里。本模块补一层 opt-in 口径装置：

| 规则 | 边界 |
| --- | --- |
| U1 | >1 MiB 文件不进快照（1048576 字节，与 FreeHand 同口径） |
| U2 | `.git` / `node_modules` / `.venv` / `__pycache__` / `dist` / `build` 等排除 |
| U3 | 工作区是唯一范围，工作区外不进（路径本身不是隔离） |
| U4 | 网络副作用不可回滚（命令效应含 `net`） |
| U5 | 后台/进程/不透明命令副作用不可枚举 |
| U6 | 可恢复面三类：新增→删除、删除→还原、修改→还原（before 内容寻址） |
| U7 | 存在不可恢复项时只准报 `best-effort`，宣称 `exact` 判红 |

`before()` 用真实工作区哈希快照 → 调用方执行命令 → `after()` 做 added/removed/
changed 差分 → `undo_last()` 真实写回 before 内容。报告给出轮次、可恢复/不可恢复
计数、覆盖率、条目与规则；`UndoScopeGate` 对「有 U4 项却宣称 exact」直接 refused。
**`core/ledger.py` 一行未改，未接生产执行链**。

## 二、`tool_catalog.py` — 真实工具清单 tiering

上一轮交付了 `org.ToolTiering` 引擎，但明确写着「不是给仓库 375 个工具逐一打标的
清单」。本模块把引擎接到**仓库真实工具名**上：

- AST（纯标准库）从 `core/auto_mode.py::TOOL_BASELINE_RISK` 与
  `core/tool_executor.py::SAFE_TOOLS` / `TOOL_RATE_LIMITS` 现场读出工具名与
  基线风险；**不硬编码 375**。
- `RiskLevel` → 显式 effect schema 声明 → 四级 tier
  （t0-read / t1-write / t2-network / t3-destructive）；未声明 fail-closed。
- 与 `effects.parse` 对代表命令做交叉核对，声明低于实测判红。
- 现场结果：**30 个真实工具名**，四档 15 / 8 / 5 / 2，契约 0 error。

诚实边界：扫描的是**有真实基线风险声明的工具名**，不是全量 375 工具面；
效应由风险等级**派生**，不是逐工具读源码实测。覆盖全量需为每个工具补 schema。

## 三、`release_gate.py` — 交付就绪门禁

三项状态从真实来源代码生成：

| 项 | 状态 | 证据 / blockers |
| --- | --- | --- |
| 默认出网姿态 | `open` | `config.schema.json`、README 首页口径；翻默认值需三平台回归与迁移说明 |
| 三平台完整基准 | `device-ready` | boundary 存档装置 + 判红门禁；darwin/win32 未跑、外部语料未加载、真模型未接 |
| /undo 口径对齐 | `device-ready` | U1-U7 装置与 best-effort 判红；未接生产链、U1-U5 边界客观存在 |

`check()` 对「证据不足却宣称 resolved」返回 `GATE-002` 并附 blockers；
`action="release"` 对三项未 resolved 返回 `GATE-003` 阻断。
**resolved 0/3，发版门禁按预期拒绝** —— 这正是「不假装能发版」的意思。

## 四组验收（46/46）

```
undo_scope      12/12  排除项 / 三类可恢复面 / 真实回滚 / U4 / best-effort 判红
tool_catalog    14/14  AST 真实清单 / 四级矩阵 / 派生一致 / effects 交叉核对 / 不硬编码 375
delivery_gate   12/12  三项状态代码生成 / 证据不足判红 / 发版被阻断 / 默认值未改
full_doctor      8/8   汇总 doctor / 三条资产 / 诚实边界
```

`python -m tuan_cli.completion.selftest`（无特权、纯标准库、离线可复现）。
六套自检连跑：completion 46/46、org 65/65、freehand 92/92、
backends 65/65、ecs 20/20、space 53/53 全绿。

## 工作台接线

新增 dock「收口」面板 + 两个同源端点（沿用 `tuan_api` HttpOnly cookie）：

| 端点 | 返回 |
| --- | --- |
| `GET /api/completion/doctor` | /undo 报告与 U1-U7、工具四级、P0 三项证据、发版门禁、诚实边界 |
| `GET /api/completion/bench` | 四组套件 + 46/46 |

LIVE 实拍：P0 resolved 0 / 3、真实工具 30、/undo 规则 7、46 / 46；
三项状态 3 行、四档 4 行、U1-U7 7 行、套件 4 行，发版门禁列出阻断理由；
桌面/手机无横向溢出、无 JS 错误。LIVE 主回归与补充回归（离线、320dp、
横屏、reduce-motion）全部仍绿。

## 诚实边界

- **默认出网姿态仍是允许**（README 首页口径未改）；`config.schema.json`、
  `README` 首页、`core/ledger.py`、`main` 均未动。
- /undo 只到「shell 副作用可观测 + 口径如实」，未接生产执行链；
  U1-U5 边界客观存在，不能宣称精确 /undo。
- 工具清单覆盖 30 个有真实基线风险的工具名，不是全量 375 工具面；
  效应由风险等级派生。
- 三平台仍只有装置自检，darwin/win32 真实测量、外部语料、真模型、
  公开「模型×任务×厚度」结果矩阵未做。
- Office 全格式覆盖、原生适配器接运行时、375 工具逐一打标、
  覆盖率/变异/fuzz、外部红队仍属后续。
- 三条最值钱资产未触碰：API 契约快照、README 数字机器生成+CI 校验、
  十语种 key 零漂移门禁；`doctor()` 里明确列出。

下一步不再是「补装置」，而是**带证据做决策**：三平台各跑一份带 platform 的
存档 → 用外部语料判红 → 再决定要不要翻默认出网姿态、要不要把 /undo 装置
接进生产链并同步 README 口径。门禁会一直拦到证据齐为止。
