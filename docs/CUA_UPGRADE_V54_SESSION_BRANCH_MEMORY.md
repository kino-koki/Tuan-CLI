# v54: 对话分支与长期/短期记忆真接线

用户点名「对话的分支和长期短期记忆」后，把这两块从「有实现 / 文档说可接线」
推到「真实入口可达、证据可校验」。本轮挖出并修掉的是**假接线与分层缺失**，
不是加新名词。

## 1. 对话分支：ConversationHistory 此前从未接线

`core/conversation_rewind.py` 实现了 Hermes 风格 `/rewind N` 编辑重发与
`/rewind fork N` 边界分支（带 `instruction_state` 复用 prompt cache），
但 grep 全仓后确认：**只有 parity 探针和 `test_parity_hexagon.py` 调用它**。
真实 `Agent.run()` 从不 append 边界，斜杠 `/rewind` 走的是另一套
`RewindManager` 快照回滚，文件级 `SessionStore.fork` 又是第三套实现 ——
三套互不感知，`/branch` 文档写「查看/切换」但实现只有查看。

### 真接线（新模块 `core/session_branch.py`）

| 动作 | 接线 |
|---|---|
| `ensure_history(kernel)` | 把 `ConversationHistory` 注册为 kernel 服务 `conversation_history`；`MemoryPlugin.activate` 同时注册 `working_memory` 与它，不再是孤立模块 |
| `record_prompt(agent, prompt)` | 在 `agent.py` / `agent_turn.py` 的 `_session_append("user")` 后调用，每轮 user prompt 落边界（只存哈希 + 指令态摘要，不存正文、不落盘、fail-soft 不反噬主循环） |
| `rebuild_from_session(agent)` | **重启后**从当前会话 JSONL 的 user 事件重建边界；真相源始终是 jsonl，不依赖进程内存 |
| `fork_at_boundary(agent, n)` | 先做 jsonl 指纹前置校验，再经 `ConversationHistory.fork` 裁决，然后换算 `SessionStore.fork(at_message=...)` 的分叉点生成**持久化 child 会话**，写 `session.branch_evidence` 事件 |
| `edit_at_boundary` / `boundary_status` | Hermes 编辑重发与边界列表的只读/裁决出口 |

**CLI 入口**（真实可达）：
- `/rewind boundaries` 列边界；`/rewind edit <N>` 编辑重发分支；
  `/rewind fork <N>` 建真实分支；原 `/rewind list|to <N>` 快照回退不变。
- `/branch switch <会话ID|编号>` 复用 `/resume` 的 `_resume_session` 真切换，
  切换后从新会话 jsonl 重建边界；`/branch` 树节点显示 `边界校验✓` / `cache✓`
  标记（从 child 的分支证据事件读，只读元信息）。
- 顺手把 `/branch` 的 `list_sessions()` 从每节点重复调用改成一次取用。

**两个真缺陷顺带修掉**：
1. 指纹校验原先在 `history.fork()` **之后**，失败拒绝时裁决出口里已经留下了
   新建分支对象。改成前置校验（用 `status(sid)["boundaries"]` 与 jsonl 正文
   的 sha256 摘要比对），拒绝路径零副作用。
2. `ConversationHistory.status(sid)` 成功态**没有** `ok` 键，桥接层按
   `st.get("ok")` 判断会静默跳过校验 —— 改为按 `boundaries` 键判定。

**诚实边界**：重启后 jsonl 是唯一真相源，从被外部篡改的流重建**无法察觉篡改**；
同一进程内 history 仍持原边界时篡改会被 `边界指纹漂移` 拒绝。演练把两者都记为
可校验事实（`restart_rebuild_cannot_detect_tamper: True`），不冒充防篡改保证。

## 2. 长期/短期记忆：此前只有查询视角，没有短期层

`MemoryStore` 是长期库：MEMORY.md / USER.md / FTS5 / Auto Memory (SQLite)，
写入即跨会话常驻。`search_by_time(hours=24)` 只是「最近」的查询视角，
`AutoMemoryExtractor` 抽到的每一条都直接进长期库 —— 缺了「先短期、
有价值再提升」的中间态。

### 新模块 `memory/working_memory.py` (`WorkingMemory`)

- **不落盘**：纯进程内、会话生命周期，短期条目绝不会偷偷写进 MEMORY.md /
  FTS / USER.md（演练断言长期库计数不变且 MEMORY.md 不存在）。
- **有界 + TTL**：定容 ring（默认 50）、TTL（默认 1800s），超容淘汰最旧、
  每次访问清过期；注入 clock 可确定性验证，不靠 sleep。
- **可提升**：`promote(id, store)` 显式交给 `add_auto_memory`；去重拦截 /
  写入失败如实 `ok=False` 并保留在短期，不谎报成功。
- **可召回**：`recall(query)` 轻量关键词打分；`MemoryStore.recall_context(...
  working=...)` 新增可选 `working` 参数，短期条目以 `[短期]` 标签优先注入；
  `working=None` 时与 v53 行为逐字一致（旧调用方不受影响）。
- **脱敏**：落短期前也走 `redact_sensitive`（与长期库同原语）。

### CLI 入口

`/memory short add <kind> <内容>` / `list` / `stats` / `promote <id>` / `clear`；
`/memory recall <任务>` 从 kernel 取 `working_memory` 单例，与长期层一起召回。

## 3. 验收

- 演练 `scripts/cua_v54_branch_memory_drill.py` 单行 JSON：3 条 prompt →
  重启重建 3 条边界 → fork 得 `boundary_verified=True`、
  `prompt_cache_preserved=True`、`at_message=4`、child 4 条消息 / 父 5 条、
  lineage 2 层、descendants 命中、原会话逐字不变、evidence 写入；
  越界拒绝、指纹漂移拒绝、拒绝零副作用；短期层 `short_never_persisted`、
  TTL/定容/脱敏/promote 全部真值校验。
- `tests/test_cua_v54_branch_memory.py` 10 passed；会话/记忆既有 27 文件
  389 passed（接线未破坏旧行为）；定向冒烟 127 passed。
- 契约 `cua-api-1.20`（能力键 63→65，新增 `session_boundary_fork` /
  `short_term_working_memory`），CI 27→28 步、第 28 步跑本演练；
  README CUA 生成数字块由真值重算；文档索引 / CHANGELOG / 清单同步。

## 边界

模型侧三项能力仍 `false`；对标全部 `comparable=False`；Xvfb 无 AT-SPI；
workflow 文件仍受 token 缺 `workflow` scope 限制。短期层不落盘是有意的
分层语义，不是持久化能力缺失的掩饰。
