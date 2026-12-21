# Team Agent 本地实现（qwen_office 真模式）

> 口径：「开始真正做，除了需要云端服务器的」。
> 本轮把 `qwen_office` 从 `--mode` choices 里的**纸面模式**接成真模式，
> 并把此前分散在各 opt-in 包里的装置串成一条能跑通的链。
> 代码：`tuan_cli/office/`，回归 `python -m tuan_cli.office.selftest`（106/106）。

## 0. 先说清原先差在哪

| 现状 | 问题 |
|---|---|
| `cli/parser_commands.py` 三处 `--mode` choices 有 `qwen_office` | 只是字符串，没有运行期实现 |
| `docs/CHANGELOG-archive-0.5.md`：「新增 Qwen 办公 2.0 团队协作模式（详见后续提交）」 | 后续提交没有 |
| `tools/tiers.py` 列四个 `team_*` 工具名 | `tools/team_tool.py` 接到 `core.CollaborationProtocol`：内存黑板、一律广播、成员靠「谁发过消息」猜、重启即丢 |
| `space/` / `TeamRuntime` / `ecs/` | 与上面两套**没有任何接线** |

本轮没有改 `core/swarm.py`、`core/collaboration_protocol.py`、`core/orchestrator.py`
的裁决路径，而是新增集成层把已有能力接起来。

## 1. 链路

```
本地信息源(文件/目录/群聊导出/CSV/网页快照)
      ↓ 增量摄取(SHA-256 幂等)
资料空间 of_doc + artifact 版本表 ←→ 协作空间上下文 kb
      ↓
协作空间/工作群(人+数字员工花名册 / 多会话并行 / @真路由 / 任务指派)
      ↓
人机共创(同一成果多人多 Agent 注解 → 预览 → 人确认 → 新版本 → 回滚)
      ↓
自动任务(事件命中 → 幂等 → ECS 裁决 → 本地受限执行 → 结果回收进资料空间)
```
全部状态落**同一个 SpaceDB**（WAL + `BEGIN IMMEDIATE`），所以「资料 / 消息 /
任务 / 结果」互通，重启可恢复。

## 2. 四项能力逐项对齐千问办公 2.0

| 2.0 能力 | 本地实现 | 入口 |
|---|---|---|
| **协作** | 人与数字员工显式花名册；多会话并行；@定向走 `SpaceProtocol.resolve_recipients`（`id` / `role:` / `*`），不从文本前缀猜；任务管理与指派复用 `TeamRuntime` 波次；梳理进展/共识/待办为**带来源**的确定性汇总 | `office/room.py` |
| **人机共创** | 文本与 docx/xlsx/pptx 统一 API；稳定 region id（元素序号/单元格引用）；多人多 Agent 同改一份成果、指哪改哪、一次提交多条意见、预览 diff、人确认、一键回滚 | `office/cocreate.py` |
| **资料空间** | 收录（AI 产物 / 用户上传）、查看、全文搜索、标签、分享清单、**选中多份直接发起新对话**、版本历史（SHA-256 内容寻址） | `office/vault.py` |
| **自动任务** | 订阅事件、配置规则、条件命中自动执行；幂等键；ECS 效应合同裁决；高风险人工 gate；查看/停用规则、失败与未执行原因可查；结果回资料空间 | `office/autotasks.py` |
| 关联信息源 | file / dir / chat_export / csv / web_snapshot 增量摄取，带来源标注，写空间上下文 | `office/sources.py` |

**执行不是裸跑 shell**：命令先过 ECS `submit()`，`deny/ask/isolate` 一律不执行
并留原因；仅 `risk=low`、shlex 分词后无 shell 元字符、可执行名在 8 个最小白名单内，
才用 `subprocess.run(shell=False, timeout=8s, cwd=workspace, 受限 env)` 执行。
回归里 `echo restock-ok` 是**真跑**，stdout 落 `of_run.result` 并作为 AI 产物收进资料空间。

**Office 写盘口径**：确认后只写 `.tuan/office/out/` 下的产物副本，带
`sha256_before/after` 与 region id 稳定性复验，**不覆盖用户原文件**；
`CoCreate.annotate(cell/slide)` 的 unsupported 分支保持原样，统一层用
`OfficeRegionResolver` 补齐，不假装改了原模块。

## 3. 真模式最后一公里

`office/mode.py::activate_qwen_office(kernel)`：构造 `Office`，向内核服务容器
注入 `office` 与 `office_protocol`（`SpaceCollabBridge`），并调用
`TeamToolPlugin` 把四个 `team_*` 工具真注册进 `tool_registry`。
`tools/team_tool.py::_require_protocol` 优先取 `office_protocol`，未激活模式时
**保持原有 `collaboration_protocol` 行为不变**（默认裁决路径零变化）。

由此：`team_share_note` 写进持久化 `kb` 并版本递增；`team_post_update` 的
`recipient` 经桥保住定向路由（不再一律广播）；`team_list_members` 改从显式
花名册取；`team_read_updates` 读全量消息。`mode_status()` 把「服务已注入」与
「四工具是否真在注册表」**分开报告**，不合并成一个漂亮数字。

## 4. 明确排除（需云端服务器，本轮不做也不假装）

`office.CLOUD_EXCLUDED` 六项，`doctor()` 原样声明：

| key | 说明 |
|---|---|
| `cloud_resident_tasks` | 任务在云端执行 / 关机后照常运行 |
| `mobile_remote_control` | 手机 APP 远程操作本地电脑 |
| `three_endpoint_sync` | 手机/电脑/网页三端实时同步任务、对话与产物 |
| `im_realtime` | 钉钉/飞书/企业微信在线群聊、审批回调、@事件实时订阅 |
| `account_tenant_isolation` | 个人与企业账号体系、组织级数据归属隔离 |
| `public_share_link` | 公网分享链接 / 云端网盘 |

对照 2.0 的五项能力：**「三端互联」整项不追**；其余四项交付的是本地
可挂载/可导出信息源的等价链路，不是阿里云上的同款服务。银泰 60 店群、
云端常驻、APP 远控这类能力需要服务端与账号体系，与本项目「纯本地、
纯 Python、零云端依赖」的定位冲突。

## 5. 工作台

新增「办公」dock tab，接 `/api/office/doctor` 与 `/api/office/bench`。
按 [README.md](README.md) 的两层约定，这两个端点属**第二层预览扩展面（标 `*`）**，
未注册进 `web/server.py` 的 95 端点冻结面，也不在 `bench/api-contract.json`。
面板显示四项能力现场值、模式接线（含四工具注册数）、回归套件、六项排除清单
与诚实边界。浅色/深色/390dp/320dp/横屏实拍无溢出、零 JS 错误。

## 6. 回归 106/106

| 套件 | 覆盖 |
|---|---|
| `source_hub` | 三类信息源、指纹幂等、内容变更新版本、群聊/CSV 条数、上下文、停用 |
| `vault` | 收录/筛选/搜索/标签/分享清单/多选发起对话/并行会话/版本历史 |
| `collaboration_room` | 数字员工花名册、@真路由、死信、inbox、多会话、带来源汇总 |
| `team_tasks` | 波次分层、依赖阻塞、完成后放行、resume、grant |
| `cocreate_text` | 多作者注解、一次提交预览、确认新版本、回滚 |
| `cocreate_office` | 最小 docx 夹具、稳定 region、多作者、预览、确认写产物副本、**原文件未动** |
| `autotasks_event` | 事件命中自动真执行、stdout 落库、结果进资料空间、幂等重投、规则未命中跳过 |
| `autotasks_gate` | 高风险人工 gate、ECS 阻断、shell 元字符/白名单拒绝、失败原因、停用规则 |
| `qwen_office_mode_wiring` | 服务注入、四工具注册、四个 handler 经桥落 SpaceDB、定向消息、花名册列表、停用 |
| `cloud_boundary` | 六项排除、doctor 声明、未改资产清单 |

八套既有自检仍绿（46/65/92/65/20/53/69 及本套 106），四个官方门禁全过。

## 7. 顺带修的真实缺陷

- `tools/record_replay.py` 在 Linux 直接取 `ctypes.windll.kernel32` 会让整个
  `tuan_cli.tools` 包导入失败；改成 `getattr(ctypes, "windll", None)` 守卫。
  这是接入四工具注册表时暴露的既有平台问题。
- `SpaceCollabBridge.write` 初版丢掉 `metadata["recipient"]`，定向更新被降级
  成广播；已修并写进回归。
- `office/mode.py::mode_status` 初版对 `reg.tools`（Tool 对象列表）直接
  `set(v)` 抛 TypeError 被吞，误报「四工具未注册」；改为取 `.name`。

## 8. 边界

- ECS 强制面仍是 `derived-only`（无 `landlock_restrict_self` / 微虚机），
  自动任务以「ECS 裁决 + 最小白名单 + 无 shell + 超时」做本地执行护栏。
- 关联信息源只吃本地文件/导出，不接 IM 实时流；「数字员工进群」的
  现场由 `@` 定向消息 + 花名册 + 任务指派等价呈现，不是钉钉群插件。
- 未改 API 契约快照、README 机器生成数字、十语种 key、默认出网姿态。
