# CUA 体验闭环层 (v75)

> 一次运行必须给得出「做成没有 / 卡在哪 / 下一步怎么走」。
> 实现：`tuan_cli/tools/cua/experience.py`，默认由 `CuaAgent.__init__` 挂接。

## 为什么要做这一层

此前 CUA 主链路的安全与调度能力已经很完整，但**用户出口是哑的**。四个
可复现的真实断点：

1. `CuaAgent._detail_of()` 返回静态路径文案（"逐行流式执行 + 四队列 +
   抢占状态机"），完全不消费 `RuntimeReport.trace`。跑完一次任务拿到的是
   描述，不是结论。
2. `Runtime._step()` 的 deny 只往 trace 写 `reason`；闸门已经算出的
   `Decision.alternative` 在主链路结果里丢失。用户看到"被拒"却不知道怎么继续。
   更隐蔽的是 `Runtime._run_stream()` 正常收尾会把 `rep.reason` 写成
   `"done"`，它会**遮蔽**真实拒绝原因。
3. `EffectVerifier` 已把每个动作的 `confirmed / no_change / ambiguous`
   写进审计总线，但 `HandleResult` / `status()` 都不带它。连点三次点空了，
   外层依然只看到"执行成功 3 步"。
4. `override()` / `interrupt()` 直接切新计划或停机，上一轮没有可续跑摘要；
   插一句话之后上下文全丢。

## 四个方向

### 1. 运行结果卡 `Outcome`

`ExperienceLoop.debrief(goal, HandleResult)` 消费三份真值：`RuntimeReport`
（path/reason/trace/计数/耗时）、`EffectVerifier.report()`（效果计数与
streak）、`SafetyGate.export()`（deny 原因）。产出：

| status | 触发条件 |
|---|---|
| `achieved` | 正常终态（`done` / `stream_ended`）、无 deny、无 cancel；效果可判定或按设计跳过 |
| `partial` | 有真实帧但效果 `ambiguous`；或既有执行又有异常 |
| `blocked` | 定位失败 / 无规划器 / 有 deny；`block_reason` 从 trace 与闸门审计回溯 |
| `stalled` | 效果 streak ≥ 2 或连续 `no_change`；效果记录真实参与判定 |
| `cancelled` | `stop` / `interrupted_during_confirm` / `interrupted` / epoch 失效 |

`evidence` 含 `commands / executed / denied / cancelled / skipped / modes /
first_action_ms / total_ms / effect / denials / trace_tail / block_reason`。
`human_summary` 是一句带数字的结论；`detail` 保留原路径描述作前缀，追加
结论与"下一步[类型]: 具体动作"。

**不谎称成功**：dry-run / guide 下 `ok=true, skipped=true` 是正常语义，
判 `achieved` 但 `confidence=low` 且摘要明写"未产生真实副作用"；无真实帧
且效果 `ambiguous` 时判 `partial` 并给 config 建议，不冒充达成。

### 2. 可执行恢复手册 `NextBestAction`

`playbook(reason, alternative=...)` 把原因映射成 `{kind, action, why, safe,
source}`，`kind ∈ command / config / human / resume`：

| 原因 | 建议 |
|---|---|
| `cannot_locate_conservative_block` | `observe`（强制重取屏，再用控件树编号定位） |
| `no_planner_configured` | `tuan setup` 配置 planner 或改用固定命令 |
| `用户未确认敏感动作` | 确认窗口批准，或改用闸门给出的**具体** safe alternative |
| `动作预算耗尽` / `动作速率限制` | 调高预算拆短任务 / `wait` 后重试 |
| `probe_block` / `no_change` | `observe` + 检查坐标/权限/编号定位 |
| `ambiguous` | 接入真实帧源或切换非 dry-run 后端 |
| `interrupted_during_confirm` / `stop` / `epoch_invalid` | `resume`（不重放） |

未知原因一律保守兜底 `observe` + `source=fallback`，不猜测、不盲目前进。
`safe` 只表示**该建议本身无副作用**，不表示"照做一定成"。

### 3. 卡住自诊断升级

`EffectVerifier` 的 verdict 通过 `ExperienceLoop._effect()` 汇聚进结果卡：
连续无效动作 → `stalled` + 具体 `no_change` 建议；无真实帧 → `partial` +
config 建议。效果记录被清空时结论必须变化（门禁里的变异探针锁死这条
因果），保证不是靠字符串猜。

**边界**：本层只观测、判定与建议，不改命令轨迹、不改闸门判定。
`EffectVerifier.should_reobserve` / `strict` 的原有语义保持不变。

### 4. 可续跑检查点 `Checkpoint`

`override()` / `stop()` 前自动落检查点，含 `goal / epoch / done_lines /
blocked_at / reason / resume_hint / replay_safe=False`。`CuaAgent.resume()`
是 **advisory 模式**：只调一次无副作用的 `observe()` 刷新上下文，返回
`replayed=0` 与续跑提示。

**绝不自动重放已执行动作** —— 重放会产生二次真实副作用，属红线。
`replay_safe` 永远为 False，并在返回 `note` 里明写。

## 使用

```python
from tuan_cli.tools.cua.agent import CuaAgent

a = CuaAgent(mode="dry-run", pause_seconds=0)
r = a.handle("往下滚")
print(r.detail)                    # 路径描述 | 已达成: ... | 下一步[...]: ...
print(r.outcome.to_dict())         # 完整结果卡
print(a.status()["experience"])    # 最新结果卡 + 检查点 + 统计

a.override("改成点取消")           # 自动落检查点
print(a.resume())                  # advisory, replayed=0
```

## 验证

- `python scripts/check_cua_experience.py --check` —— 统一门禁：4 个方向
  真跑 A/B + 变异探针 + 接线完整性（CI / cua_ci / day1 / docs / 双语 README）
- `python -m pytest tests/test_cua_v75_experience.py -q` —— 回归测试
- `python scripts/day1_verify.py --only experience` —— 统一验收分组

门禁判据不放宽：正例必须绿、负例必须红；结论必须真消费 trace / 效果
记录 / 闸门审计。`check_cua_experience.py` 的 `wiring` 组要求
`ci_posture_gate.equivalent_ok()` 通过（终态或补丁等效态均可），因此
云端 workflow 尚未落地 `workflow` scope 时不会误判红。

## v76 后续: 任务契约与建议采纳闭环

> 一次运行不只是"命令跑完了", 而是"目标有没有被屏幕证据证实"。

### 目标契约 (Task Contract)

此前 `achieved` 只表示命令流走完: 点空按钮、只读框 type、弹窗被挡,
命令全 ok 而屏幕毫无变化, 结果卡照样判达成。`tuan_cli/tools/cua/task_contract.py`
把任务编译成 `Criterion` 屏幕断言, `ProgressLedger` 跨轮追踪并把每次
转移写进 sha256 哈希链 (seq 连续 / prev 衔接 / hash 可重算, 可离线复核)。

| kind | 判据 |
|---|---|
| `ocr_contains` | OCR 文本含指定串 |
| `ax_contains` | 控件名含指定串 |
| `ax_count_min` | 控件数 ≥ 阈值 |
| `frame_changed` | 相邻两次**真实**观测的帧哈希不同 |
| `command_executed` | 命令真实执行 (executor 回执 `ok && !skipped`) |

- 只存结构化文本/计数/帧哈希, **绝不存像素**; 未知 kind 直接 `ValueError`。
- 没有"refuted"假装能判否; 观测不到如实 pending, 多次未证实判 stalled。
- **真接线**: `ExperienceLoop.attach` 把 `on_effect` 挂到
  `runtime.effect_hooks`, 消费动作后的真实观测; `CuaAgent.observe()`
  直调也推进证据。
- 帧差门控返回 `frame_gated` 空观测时回退 `perception.last()`
  (上一次真实观测), 账本如实标 `gated=True`, 且 `frame_changed` 在
  gated 时一律不推进 —— 不拿旧帧假称新变化。
- 契约未满足: 即便 `rep.reason="done"` 也判 `partial`, 给未满足条件的
  具体下一步; 满足: `achieved` 且摘要明写"目标契约 n/n 已由屏幕证据证实"。
- **契约可选**: 未调用 `set_contract()` 时 v75 行为逐字不变;
  `status()["experience"]["contract"]` 是统一出口。

```python
from tuan_cli.tools.cua.agent import CuaAgent
from tuan_cli.tools.cua.task_contract import Criterion, verify_chain

a = CuaAgent(mode="dry-run", pause_seconds=0)
led = a.set_contract([Criterion("ocr_contains", "导出成功")])
r = a.handle("导出报表")
print(r.outcome.status)                # 契约未证实 -> partial
print(r.outcome.evidence["contract"])
print(verify_chain(led.chain))         # 离线复核证据链
```

### 建议采纳闭环 (Advice Adoption Proof)

恢复手册给了建议, 却没人管有没有用 —— 连续多轮重复同一条 `observe`
就是"建议疲劳"。现在每轮 debrief 回溯上一轮 `NextBestAction`:

- `adopted`: command 类在真实 `rep.trace` 里查命令, resume 类查 resume
  计数; config/human 无法从 trace 证实的**如实记 False, 不猜**。
- `resolved`: 上一轮 blocked/stalled/partial/cancelled 且本轮 achieved。
- 记录进 `adoptions` 与 `status()["experience"]`, 带 from/to 状态。
- 连续两轮同一建议未转化状态 → 升级成 human 级具体动作
  (`source=advice_escalation`), 不再重复原样建议。

### 验证与边界

`check_cua_experience.py` 新增 contract / adoption 两组 (真跑 A/B +
变异探针), `tests/test_cua_v76_contract.py` 回归, `day1_verify`
experience 组新增两项。契约与采纳层**只观测/判定/建议**, 不改命令轨迹
与闸门; `safe` 仍只表示建议本身无副作用; 云端 final workflow 仍受
`workflow` scope 限制待落地。

## v77 后续: 契约自动编译与会话级体验时间线

> 用户只说一句任务, 系统自己推导完成条件; 整场尝试还能按顺序复核。

### 契约自动编译 (Auto-Compiled Contract)

v76 要手写 `Criterion`, 这是体验断点: "导出报表，直到显示"导出成功""
还得自己翻译成 `ocr_contains`。`tuan_cli/tools/cua/contract_compiler.py`
用**纯规则、无模型、无网络、确定性**的编译补上这一步:

| 线索 | 推出的断言 | 置信度 |
|---|---|---|
| 引号 / 书名号内文案 | `ocr_contains` | high |
| 出现 / 显示 / 看到 / 提示 / 直到 X | `ocr_contains` | medium |
| 打开 / 启动 / 切换到 X | `ax_contains` | medium |
| 无线索 | **零条件** | unknown |

`Compilation` 带 `source` 与 `assumptions`, 每次都能复核"为什么推出这条"。
**诚实边界**: 没有屏幕证据线索时 `confidence=unknown`、`criteria=()`,
assumptions 明写原因并请人显式给条件 —— 绝不套 `frame_changed` 蒙混过关。
自动编译是启发式, 不保证语义正确; 显式 `set_contract()` 永远优先
(已有契约不覆盖用户裁决)。

```python
a = CuaAgent(mode="dry-run", pause_seconds=0)
r = a.handle('导出报表，直到显示"导出成功"', auto_contract=True)
print(r.outcome.evidence["compilation"])   # source/confidence/assumptions/applied
print(r.outcome.evidence["contract"])      # 屏幕证据证实情况
print(a.compile_contract("切换到设置窗口"))  # 只编译不执行
```

默认 `auto_contract=False` 时 v76/v75 行为逐字不变。

### 会话级体验时间线 (Session Timeline)

`core/decision_dossier` 证明"整场会话的决策证据有没有被重排",
`EffectVerifier` 证明"单个动作有没有生效", 中间空着**用户视角的整场
体验叙事**。`tuan_cli/tools/cua/session_timeline.py` 把每次结果卡、
契约编译、检查点、续跑写成带 `seq / ts / prev_hash / hash` 的记录链:

- 只存结构化摘要与结论文本, 不存像素; 由 `ExperienceLoop._store` /
  `checkpoint` / `resume` / `compile_and_set` 统一喂入, 不参与裁决。
- `verify()` 离线复核: seq 连续、ts 非递减、prev 衔接、hash 重算一致、
  kind 白名单; 篡改 / 断链 / 乱序 / 时间戳回填 / 未知 kind 全判红。
- 未知 kind 在写入端直接拒绝并计入 `rejected`, 不静默忽略。
- 出口: `status()["experience"]["timeline"]` (`ok / records / last /
  recent / stats`)。

```python
tl = a.experience.timeline
print(tl.verify().to_dict(), tl.export())
```

### 验证与边界

`check_cua_experience.py` 扩到 **9 组** (新增 compilation / timeline 真跑
A/B + 变异探针), `tests/test_cua_v77_autocontract.py` 回归,
`day1_verify` experience 组新增两项。CI workflow 与权威补丁无需改动。
两层都只观测/判定/建议, 不改命令轨迹与闸门; 云端 final workflow 仍受
`workflow` scope 限制待落地。

## v78 后续: 界面漂移守卫与可迁移经验剧本

> 证据来自哪个界面？上次被证实过的路径，能不能带向下一轮？

### 界面漂移守卫 (Viewport Drift Guard)

已有 `ProgressLedger` 只管"条件有没有被观测证实", 不管"这次观测到底
来自哪个界面" —— 切错窗口后继续点、把别处文字误当成目标达成证据,
是 CUA 最常见也最难自证的失败。`tuan_cli/tools/cua/viewport_drift.py`
补上这一层:

- 首次观测建立**目标界面基线** (ax 签名 / ocr 签名 / 帧哈希 / app),
  判 `established / stable / unknown / context_switch`。
- 只有 **app 变化** 或 **ax + ocr 双信号整体替换且帧变** 才判切换。
  实现要点: 用 `ax_count` / `ocr_count` 判"有没有结构化内容" ——
  空列表的 `_sig` 同样是非空哈希, 直接 `bool(sig)` 会把无控件树误当成
  有信号; 单信号变化 (任务完成时 OCR 从"就绪"变"导出成功") 绝不误判。
  纯 OCR / 纯 ax 场景无法可靠区分"界面内更新"与"切到别处", 如实
  `stable` / `unknown`, 不猜。
- 切走时 `suspect=True` → `ProgressLedger.note(suspect=...)`: 屏幕类
  判据 (`SCREEN_KINDS`, 单一真源在 `task_contract`) 不得 confirmed,
  命令回执类不受影响; 链上留 `suspect` / `suspect_blocks`, 不静默丢弃。
- 基线**绝不自动更新** (防"漂移洗白"), 只有 `CuaAgent.confirm_viewport()`
  显式确认回到目标界面才 `reset_baseline`。

主链真接线: `ExperienceLoop.on_effect` **独立于契约**评估漂移;
`Outcome.evidence["drift"]` 与 `status()["experience"]["drift"]` 出口;
漂移且契约未证实时给 `viewport_drift` 来源的具体恢复建议
("回到目标应用/窗口, 再强制重取屏"), 时间线记 `drift` 事件,
本轮不入库经验剧本。

### 可迁移经验剧本 (Transferable Playbook)

`UndoLedger` 记撤销快照、`decision_dossier` 记决策证据、
`session_timeline` 记本场叙事, 都不是"可复用的成功路径"。
`tuan_cli/tools/cua/playbook_memory.py`:

- **准入严格**: 只入库 `achieved` + 契约 satisfied + 时间线复核通过的
  一轮; 未达成 / 无证据 / 链不干净如实拒绝并计数。
- **只读先验**: `auto_replay=False` 永远成立, 不重放任何命令
  (二次真实副作用属红线); `lookup` 返回 `advisory` 明确"仍需本次自己的
  屏幕证据核实"。
- **匹配诚实**: 字面指纹 (`sha256(normalize(goal))`) 或可复核线索交集
  (`clue_overlap`, `confidence=low`), **不是语义嵌入**, advisory 写
  "字面相似不等于语义相同"; dry-run / guide 路径标 `skipped_modes`,
  明说不能据此保证本次真实执行结果。
- **可复核**: 每次入库 / 匹配写 sha256 哈希链; `verify()` 卡 seq 连续、
  prev 衔接、hash 重算、只许 `achieved` 条目; `note_reuse` 如实记录先验
  之后是否再次达成, 不把"给了建议"当成功。
- 出口: `Outcome.evidence["playbook_prior"]`、
  `render_detail` 的 `[只读先验]` 前缀、
  `status()["experience"]["playbook"]`。

```python
r = a.handle('导出报表，直到显示"导出成功"', auto_contract=True)
prior = r.outcome.evidence["playbook_prior"]   # 第二同目标轮起有值
print(prior["auto_replay"])                     # False, 永远
a.confirm_viewport()                            # 显式重置漂移基线
```

### 验证与边界

`check_cua_experience.py` 扩到 **11 组** (新增 drift / playbook 真跑 A/B
+ 变异探针), `tests/test_cua_v78_drift_playbook.py` 回归,
`day1_verify` experience 组新增两项。CI workflow 与权威补丁无需改动。
两层都只观测/判定/建议, 不改命令轨迹与闸门; 云端 final workflow 仍受
`workflow` scope 限制待落地。

## v79 后续: 跨通道证据融合、动作预算与会话移交包

> 别把"看起来像"当成"真的成了 / 该继续干"。

### 跨通道证据融合 (Evidence Fusion)

单通道判据是真实假阳性缺口: OCR 读到"导出成功"、控件树却仍是
"确认/取消"对话框时, 以前照样判"已由屏幕证据证实"。
`tuan_cli/tools/cua/evidence_fusion.py` 把观测拆成
`ax / ocr / frame` 三通道, 对每条 `Criterion` 投
`supports / contradicts / silent`:

| 判据 | ax | ocr | frame |
|---|---|---|---|
| `ocr_contains` | 同名文本印证 / 未完成态控件冲突 | 命中即 supports / 有内容未命中 contradicts | silent (帧不承载文本语义) |
| `ax_contains` | 主通道 | 同名印证 / "处理中·失败"冲突 | silent |
| `ax_count_min` | 计数达标 | 有文本佐证可观测 | 有真实帧佐证 |
| `command_executed` | silent | silent | silent (不走屏幕融合) |
| `frame_changed` | silent | silent | 有帧哈希 |

只有 `supports ≥ min_corroboration`（默认 2）且零 `contradicts` 才
`allow_confirm=True`；否则 `conflict / single_channel / frame_only /
no_signal`，裁决与 `reasons` 全可复核。

**顺带修掉的感知层根因**: `Perception.observe` 的"结构化优先"原先在
`ax` 非空时直接返回 `Observation(None, ax_tree=ax)`，使 ax 与 ocr
**永远互斥**，三通道印证在物理上不可能。现在结构化路径在同时具备帧
采集与 OCR 后端时补采一次帧与文本；补采失败不改变原结构化结果，
也不触碰帧差门控状态 `_last_digest`（仍只由帧路径维护）。

```python
a.enable_fusion(min_corroboration=2)   # 可选; 不调用时行为逐字不变
a.set_contract([Criterion("ocr_contains", "导出成功")])
```

结果卡 `evidence["fusion"]`、契约链 `fusion` 字段、`status()["experience"]
["fusion"]` 是统一出口；`verdicts_digest` 给顺序无关的可复核摘要。

### 动作预算与徒劳归因 (Effort Ledger)

`tuan_cli/tools/cua/effort_ledger.py` 对每个真实动作记
`cmd/ok/skipped/transitions/fusion/drift`：

- `productive` 只在**该动作对应的契约链记录**确有 `confirmed` 转移时
  为 True；没设契约如实 `unknown`，不猜。
- `drought / longest_drought / wasted_ratio` 全部由记录重算；连续 ≥
  `drought_limit` 且契约未满足 → `should_stop=True`，给
  `budget_stop` human 级停止理由（**基于轨迹，不是文案升级**）。
  有更具体根因（界面漂移 / 效果验证器已判卡住）时**让位**给它们，
  免得泛化建议盖掉可执行的恢复动作。
- "最小充分轨迹"只列发生过推进的动作，明说**不保证反事实等价**、
  不自动重放 —— 去掉某动作是否仍能达成，本层不证明。
- sha256 链可离线复核；出口 `Outcome.evidence["effort"]` /
  `CuaAgent.effort()` / `status()`。

### 会话移交包 (Session Handoff)

`tuan_cli/tools/cua/handoff.py` 把前面每一层收进一个可交接的边界：
契约定义、编译线索、各条证据链、漂移基线、经验先验、检查点、
采纳记录、结果卡状态 → 单个 JSON 可序列化包 + `content_hash`。

- `verify(pkg)` **离线逐链重算**（复用各模块自己的复核器）并重算包
  摘要；篡改 / 断链 / 乱序 / 伪造 achieved / 把随包 `ok` 直接改 True
  全判红。随包 `verify.chains` 只是快照，不信任。
- `restore_readonly(pkg)` 出人可读交接卡，`no_replay=True` 永远成立：
  **只交接"知道什么", 绝不交接"再做一遍"**；接续需重新取屏与自己的
  证据链。复核未通过的包会在卡上明确警告。
- `python -m tuan_cli.tools.cua.handoff --verify FILE [--card]` 可脱离
  运行时状态复核。
- 不存像素 / 令牌 / 凭据；dry-run 的 `skipped_modes` 如实随先验带上，
  不被包装成真实执行保证。

```python
pkg = a.handoff()                  # 只读, 不重放
from tuan_cli.tools.cua import handoff
print(handoff.verify(pkg))
print(handoff.restore_readonly(pkg)["card"])
```

### 验证与边界

`check_cua_experience.py` 扩到 **14 组**（fusion / effort / handoff
真跑 A/B + 变异探针；handoff 还实跑离线 CLI 子进程），
`tests/test_cua_v79_fusion_effort.py` 回归，`day1_verify` experience
组新增三项。CI workflow 与权威补丁无需改动。三层都只观测/判定/建议，
不改命令轨迹与闸门；融合不是语义理解，努力账本不证明反事实，
移交包只读不重放；云端 final workflow 仍受 `workflow` scope 限制待落地。

## v80 后续: 能力预检、观测新鲜度与安全姿态联动

> 烧轨迹前先知道可不可能；证据有时间维度；制动器能感到传感器在烂。

### 能力预检 / 可行性契约 (Capability Preflight)

`effort_ledger` 是**事后**归因，本层回答更省钱的问题：目标契约在当前
后端上有没有可能被证实。`tuan_cli/tools/cua/capability_preflight.py`:

| 判据 | 所需能力 |
|---|---|
| `ocr_contains` | `ocr` |
| `ax_contains` / `ax_count_min` | `ax_tree` |
| `frame_changed` | `frame` |
| `command_executed` | `executor` |

`probe_available()` 只读探测 `Perception.capture / ax_provider /
ocr_provider` 与 `Executor` 的**真实可调用后端**，不读配置口号；输出
`ready / degraded / impossible`、逐条 `verifiable`、缺项与可执行补法
（`REMEDIES`）、稳定 `digest`。未登记的判据类型如实 `degraded`，
不假装可证实。

```python
a.set_contract([Criterion("ocr_contains", "导出成功")])
print(a.preflight("导出报表"))       # 只读
r = a.handle("导出报表", preflight=True)
```

`impossible` 时 **`handle` 根本不进入 runtime**：`RuntimeReport` 的
`trace=[]` 是真实零动作，结果卡给 `接入缺失后端或改用可证实的完成条件`，
时间线记 `preflight` 事件。**能力齐备只保证完成条件可被观测证实**
（必要条件），不保证任务一定做成；不猜任务语义。

### 观测新鲜度 (Observation Freshness)

`viewport_drift` 管"证据来自哪个界面"，`evidence_fusion` 管"单轮里
几个通道印证"，**时间**是第三个维度：帧差门控连续返回 `frame_gated`
并回退 `perception.last()` 时，旧屏文字仍可能反复"证实"条件。

`tuan_cli/tools/cua/observation_freshness.py`：

- 每次真实（非 gated）观测记 `t` 与 `digest`；gated 只累加
  `gated_streak`，不刷新时间线。
- 超过 `max_age_s` 或连续 gated ≥ `max_gated` 判 `stale`；
  `fresh / stale / unknown` 三态，理由可复核。
- **真实缺陷修复**：连续多轮全 gated、从未建立真实观测时间线时，
  原本判 `unknown`（最常见场景里这层空转），现在如实 `stale` 并写明
  "从未建立真实观测时间线"。
- `stale` → `ProgressLedger.note(evidence_stale=...)`：屏幕类判据
  不得 confirmed（命令回执类不受影响），链上独立留 `evidence_stale`
  与 `freshness_blocks`；与 drift 的 `suspect` 是**两个独立根因**。
- 结果卡给 `stale_evidence` 来源的 `observe --force` 恢复建议；
  默认不启用时行为逐字不变。

```python
a.enable_freshness(max_age_s=5.0, max_gated=3)
print(a.freshness())
```

### 安全姿态联动 (Safety Linkage)

`core/posture_budget.py` 新增两类失血信号：

| 信号 | 权重 |
|---|---|
| `cua_stale_evidence` | 2.0 |
| `cua_capability_gap` | 1.0 |

`ExperienceLoop.bleed_sink` 可选绑定（例如
`core.execution_gate.ExecutionGate.observe_bleed`），由
`CuaAgent(..., bleed_sink=...)` 传入；异常 fail-soft，绝不反向影响
CUA 主链。门禁 `safety_linkage` 组用**真实 `ToolExecutor` + 同一个
gate 实例**证明闭环：CUA 主链证据过期 → `cua_stale_evidence` 自动
进入姿态预算 → `degraded` → `registry.dispatch` 真的未被调用；
`diagnostic=True` 时只读诊断仍可过；未绑定 sink 时核心链完全不受影响。
失血来自主链，不是门禁手敲 `observe_bleed`。

### 验证与边界

`check_cua_experience.py` 扩到 **17 组**（preflight / freshness /
safety_linkage 真跑 A/B + 变异探针），
`tests/test_cua_v80_preflight_freshness.py` 回归，`day1_verify`
experience 组新增三项；`handoff.py` 把 freshness 裁决与能力对账
收进移交包。CI workflow 与权威补丁无需改动。三层都只观测/判定/建议，
不改命令轨迹与闸门；云端 final workflow 仍受 `workflow` scope 限制
待落地。

## v81 后续: 跨账本不变量与续跑一致性

> 每条链都能自证清白，现在有人查它们说的是不是同一件事；落点之后环境变了，就不照旧 hint 盲目继续。

### 跨账本不变量 (Cross-Ledger Invariants)

`tuan_cli/tools/cua/cross_ledger_invariants.py` 把跨链约束写成 14 条
**可证伪、带 ID、带 remedy** 的不变量，输入 `handoff.build()` 只读包，
因此**纯函数、离线可复核**。与链内哈希互补：哈希防事后改写，本层防
语义矛盾。变异探针**故意不重算链哈希**，证明抓到的是语义层而非哈希层。

| ID | 约束 |
|---|---|
| I01 | `satisfied` 必须有链上 `confirmed` 转移 |
| I02 | `satisfied` 时努力账本至少有一个 `productive` 动作 |
| I03–I06 | `suspect` / `evidence_stale` / `fusion conflict` / `gated frame` 记录不得有 `confirmed` |
| I07 / I08 | 经验剧本准入要求时间线干净、且只许 `achieved` |
| I09 | 努力账本动作数应覆盖契约链记录数 (warn) |
| I10 | 判界面切换时基线不得与当前界面相同 (防漂移洗白) |
| I11 | `stale` 读数与链上留痕一致 (warn) |
| I12 | 各链内部哈希复核全通过 |
| I13 / I14 | 检查点必须带落点指纹, 且落点时间线头在当前链中 |

每条输出 `pass / fail / skipped`；`skipped` 如实表示"该场景无足够
信息判定"，**不假装通过**。`handoff.verify()` 作为统一出口：违反时整包
判红并列出 ID；`restore_readonly` 交接卡带上
`跨账本不变量: 通过 (N 项检查 / M 通过)`；
`status()["experience"]["invariants"]` 暴露规则清单；
`digest` 稳定可离线重算。

```python
from tuan_cli.tools.cua import cross_ledger_invariants as cli
rep = cli.check(a.handoff())
print(rep.ok, rep.violations, rep.digest)
```

### 续跑一致性 (Resume Integrity)

v75 的 `checkpoint` + advisory 续跑是对的，但**恢复时没有对账**：
插话 override / 显式确认界面 / 换契约 / 时间线插入新事件之后，旧
`resume_hint` 描述的是**另一个环境**。

`tuan_cli/tools/cua/resume_integrity.py` 把落点压成可复核指纹：

```
goal / epoch / contract_fingerprint / drift_baseline /
timeline_head / timeline_len / freshness_state / digest
```

`check(snap, exp)` 重算当前指纹逐字段比对：

| 变化 | 级别 |
|---|---|
| `goal` / `contract_fingerprint` / `timeline_rewritten` | critical |
| `epoch` / `drift_baseline` / `freshness_state` | warn |

**真实缺陷修复**：`checkpoint` 在 `runtime.override()` **之前**落点，
插话后 epoch 必然 +1 —— 判 critical 会把最常见的 override→resume
场景全部误伤。归 warn 并在 detail 里明说"仍须按新 epoch 重规划"。
时间线**增长**属正常，如实列 `new_events`；只有前缀被改写 / 长度
回退才判 critical。旧格式无指纹检查点如实拒绝。

`Checkpoint.env_fingerprint` 落点写入；`ExperienceLoop.resume()` 对账后
返回 `resume_consistent` / `integrity` / `advisory` / `next_best`
（critical 时给 `observe --force`），时间线记 `resume_mismatch`。
注意 `ok` 仍只表示"刷新观察完成"，续跑能不能照旧 hint 走看
`resume_consistent` —— **不混淆两种成功**。

```python
r = a.resume()
print(r["resume_consistent"], r["integrity"]["mismatches"], r["advisory"])
```

### 验证与边界

`check_cua_experience.py` 扩到 **19 组**（invariants / resume_integrity
真跑 A/B + 语义变异探针），`tests/test_cua_v81_invariants_resume.py`
回归，`day1_verify` experience 组新增两项。CI workflow 与权威补丁
无需改动。两层都只观测/判定/建议，不改命令轨迹与闸门；不变量是工程
约束而非形式化证明，指纹不声称覆盖运行时全部状态；云端 final
workflow 仍受 `workflow` scope 限制待落地。

## v82 后续: 根因裁决与契约作用域

> 让隐式优先级可复核；别让旧目标的尺子判本轮达成。

### 声明式根因裁决 (Failure Taxonomy)

`debrief` 的判定分支从 v75 长到 v81，优先级是**隐式** `if/elif` 链，
`stale`/`budget_stop` 让位给 `drift`/`stall` 只写在注释里。
`tuan_cli/tools/cua/failure_taxonomy.py` 是**只读旁路**，不改任何判定：

| 优先级 | 根因 | 对应 `next_best.source` |
|---|---|---|
| 10 | `cancelled` | `runtime` |
| 20 | `blocked` | `safety_gate` |
| 25 | `scope_mismatch` | `contract_scope` |
| 30 | `stale_evidence` | `observation_freshness` |
| 40 | `budget_stop` | `effort_ledger` |
| 50 | `context_switch` | `viewport_drift` |
| 60 | `stalled` | `action_effect` |
| 70 | `contract_unmet` | `task_contract` |
| 80 | `ambiguous_effect` | `action_effect` |
| 90 | `no_signal` | `runtime` |

`arbitrate(outcome)` 从 `evidence` 提取信号 → 收集所有候选 → 按优先级
裁决 `primary`/`secondary`；被条件压制的候选列 `suppressed` 并写明
`suppressed_by`。`consistent_with_next_action` 对账实际 `next_best.source`，
分歧标 `arbitration_mismatch` 并写进 `rationale`，**不偷偷改判定**。

```python
from tuan_cli.tools.cua.failure_taxonomy import arbitrate
rep = arbitrate(a.history[-1].outcome)
print(rep.primary, rep.secondary, rep.suppressed, rep.digest)
```

`digest` 可对 `outcome.to_dict()` 离线重算；结果卡
`evidence["root_cause"]`、移交包 `outcomes`、`status()` 统一出口。

### 契约作用域 (Contract Scope)

`set_contract()` 之后契约一直挂在 `ExperienceLoop` 上，连着处理**不同
目标**时会用旧尺子判新目标；v81 的 `resume_integrity` 看检查点落点 ↔
当前运行时，**不看契约本来为哪个目标而立**。

`tuan_cli/tools/cua/contract_scope.py`：

- `bind(goal, epoch, criteria_digest)` 落点；`assess()` 输出
  `bound / unbound / mismatch`。目标文本或判据指纹变了 → mismatch；
  epoch 提升属插话后预期，只记不判红。
- 按**字面目标指纹**比对，不做语义相似度判断：表述不同但同一件事
  会请人重新编译，这是保守而非误判的伪装。
- `handle` 每轮 `check_scope(text)`；mismatch 时 `ProgressLedger.note`
  阻断屏幕类判据，链上留 `scope_mismatch` / `scope_blocks`，结果卡标
  `applicable=False`，给 `rebind_contract` 动作，时间线记 `scope`。
- **真实缺口修复**：`note` 循环对已 `confirmed` 判据 `continue`，作用域
  不一致那一轮连阻断计数都不加；现在按轮统一计数，debrief 的 scope
  分支也不再要求契约未 satisfied —— 链内 `satisfied` 仍如实为 True
  （上一目标确实达成过），但对当前目标**不适用**。

```python
a.handle('导出报表，直到显示"导出成功"', auto_contract=True)
print(a.experience.check_scope("改成点取消"))  # mismatch + remedy
```

默认（直接 `set_contract`）不绑定，行为逐字不变；显式契约永远优先；
`auto_contract=True` 对编译自有契约可随新目标刷新绑定。

### 跨账本不变量扩到 17 条

| ID | 约束 |
|---|---|
| I15 | 结果卡根因裁决与 `next_best` 一致 |
| I16 | `scope_mismatch` 记录不得有 `confirmed` |
| I17 | 根因裁决摘要可用 `arbitrate` 离线重算 |

### 验证与边界

`check_cua_experience.py` 扩到 **21 组**（taxonomy / scope 真跑 A/B +
变异探针，invariants 组新增 3 条语义变异），
`tests/test_cua_v82_taxonomy_scope.py` 回归，`day1_verify` 新增两项。
CI workflow 与权威补丁无需改动。两层都只观测/判定/建议，优先级是
工程约定而非形式化因果证明，指纹不声称语义等价；云端 final workflow
仍受 `workflow` scope 限制待落地。

## v83 后续: 建议可执行性与决策签名

> 最后一公里：写着的"下一步"真能跑；卡片必须和自己的叙事对得上。

### 建议可执行性 (Advice Executability)

`tuan_cli/tools/cua/advice_executability.py` 用**真实
`protocol.parse_line`** 静态校验（不执行、无副作用）。修复前手册里
确实存在两处假命令：

| 原动作 | 真实解析 |
|---|---|
| `wait 后重试` | `None`（`wait` 需整数 `ms`），被静默丢弃 |
| `observe --force` | `Command("observe", {})` —— `--force` 被吞掉，假语义 |

状态机：

| 状态 | 含义 |
|---|---|
| `executable` | 解析成功且 `to_line()` 与动作串一致 |
| `unparseable` | `parse_line` 返回 `None` |
| `silent_args_dropped` | 解析成功但多余 token 被忽略（假参数） |
| `non_protocol` | `config/human/resume`，自然语言/API 指引，如实标注 |

```python
from tuan_cli.tools.cua.advice_executability import assess, audit_playbook
from tuan_cli.tools.cua.experience import _PLAYBOOK
print(audit_playbook(_PLAYBOOK))        # 17 条 / 7 command / 零违规
print(assess({"kind": "command", "action": "observe --force"}).status)
# silent_args_dropped
```

`debrief` 把 `Assessment` 写进 `evidence["advice_executability"]`；
`render_detail` 仅对 `dishonest` 情况追加
`[建议可执行性告警]`，正常输出逐字不变。只校验**语法可执行性**，
不证明坐标命中或权限具备。

### 结果卡决策签名 (Outcome Attestation)

`outcome_attestation.py` 把固定语义字段压成稳定 digest：

```
status / goal / confidence / next_best / 关键计数 /
contract 适用性 / root_cause 摘要 / advice_executability
```

不含 `t` 与 `human_summary` 自由文本。`_store` 在 `outcome` 事件后写
一条 `attestation` 事件；`handoff` 收 `attestations` 声明，交接卡显示
`结果卡签名: N 条`；`verify_package(pkg)` 对 `outcomes` **逐张重算**
并与声明、时间线事件三方对账：

```python
from tuan_cli.tools.cua.outcome_attestation import verify_package
print(verify_package(a.handoff()))   # ok / mismatches / digests
```

改写卡片、改写声明、改写事件、增删卡片、乱序全部判红并给出具体
`mismatches`。签名只保证**结论字节一致**，不证明当时判断正确。

### 跨账本不变量扩到 19 条

| ID | 约束 |
|---|---|
| I18 | `command` 类下一步必须 `executable`（用 `parse_line` 重算） |
| I19 | 卡片 / 声明 / 时间线 `attestation` 事件三方一致 |

### 验证与边界

`check_cua_experience.py` 扩到 **23 组**（advice_executability /
attestation 真跑 A/B + 变异探针，invariants 组新增 2 条变异），
`tests/test_cua_v83_advice_attestation.py`，`day1_verify` 新增两项。
CI workflow 与权威补丁无需改动。不执行命令、不改闸门；云端 final
workflow 仍受 `workflow` scope 限制待落地。

## v84 后续: 通道健康与有效性预演

> 别把传感器坏了当成任务卡住；建议发出前先自检会不会被现状吃掉。

### 观测通道健康 (Perception Health)

`tuan_cli/tools/cua/perception_health.py` 消费 `on_effect` 里**同一份
真实观测**，不另取屏。三个通道：

| 通道 | 可用性判据 |
|---|---|
| `ax` | `ax_count > 0` 或有 `ax_names` |
| `ocr` | `ocr_count > 0` 或有 `ocr_texts` |
| `frame` | `frame_hash` 非空 |

连续 `absent_after`（默认 3）轮 ax/ocr **双通道**无信号 → `failure`，
`inconclusive=True` 明确声明"无信号不等于条件未满足"。仅 frame 缺席
不判无信号；静帧只记 `static_frames` 辅助信号，正常静态屏不判故障。

```python
from tuan_cli.tools.cua.perception_health import PerceptionHealth
h = PerceptionHealth()
v = h.note(obs)
print(v.status, v.inconclusive, h.verify())
```

主链联动：failure → `cua_channel_failure` 失血（`posture_budget` 权重
2.5，驱动姿态降级与执行制动）、时间线 `channel` 事件、debrief
通道级恢复动作（修复 provider，不是重取屏）、taxonomy
`perception_channel_failure`（P=28）、`handoff` 与交接卡出口。

### 建议有效性预演 (Advice Forecast)

| 阻断维度 | 判定 |
|---|---|
| `contract_scope` mismatch 且建议非重新绑定 | `futile` |
| `perception_health` failure 且动作是 `observe` | `futile` |
| `viewport_drift` suspect | `conditional` |
| `observation_freshness` stale 且动作是 `observe` | `conditional` |
| `effort_ledger` budget_stop 且动作是 `observe` | `conditional` |

```python
from tuan_cli.tools.cua.advice_forecast import forecast
f = forecast(outcome)
print(f.status, f.blocked_by, f.remedy, f.digest)
```

`futile` 不替换 `next_best`，只给"先做什么"；`render_detail` 仅在
非 viable 时追加 `[建议有效性预演]` 说明。digest 可离线重算，
`attest()` 已纳入预演与通道状态。

### 跨账本不变量扩到 21 条

| ID | 约束 |
|---|---|
| I20 | forecast 摘要可用 `advice_forecast.forecast` 重算；futile 必带 remedy |
| I21 | 通道故障记录里不得出现 `confirmed` 转移 |

### 验证与边界

`check_cua_experience.py` 扩到 **25 组**（perception_health /
advice_forecast 真跑 A/B + 变异探针，invariants 组新增 2 条变异），
`tests/test_cua_v84_health_forecast.py`，`day1_verify` 新增两项。
CI workflow 与权威补丁无需改动。两层都只观测/判定/建议；预演不保证
采纳后成功；云端 final workflow 仍受 `workflow` scope 限制待落地。

## v85 后续: 恢复后果与恢复凭证

> 修完要按维度验证真好了；别让一句"看起来好了"摘掉所有制动器。

### 恢复动作后果 (Remedy Ledger)

`tuan_cli/tools/cua/remedy_ledger.py` 声明 7 个可证伪维度：

| 维度 | 对应 `next_best.source` |
|---|---|
| `scope_mismatch` | `contract_scope` |
| `channel_failure` | `perception_health` |
| `stale_evidence` | `observation_freshness` |
| `context_switch` | `viewport_drift` |
| `budget_stop` | `effort_ledger` |
| `capability_gap` | `capability_preflight` |
| `suspect_confirmation` | `safety_gate` |

```python
from tuan_cli.tools.cua.remedy_ledger import RemedyLedger
r = RemedyLedger()
v = r.note(outcome)
print(v.transitions, v.ineffective, r.verify())
```

`transitions` 逐维度 `resolved / persisting / regressed`；上一轮给过
对应建议、本轮仍 persisting → `ineffective_remedy`，debrief 升级为
人工动作。`peek()` 只读预看不写链，保证 `next_best` 定稿后再写链，
所有派生摘要随后重算，避免"局部一致、全局撒谎"。taxonomy 第 12 条
`ineffective_remedy`（P=27）让裁决与升级动作一致。

### 姿态恢复凭证 (Recovery Receipt, 安全侧)

```python
from tuan_cli.core.recovery_receipt import verify_recovery
v = verify_recovery(["audit_write_failed", "guard_unwired"],
                    {"audit_write_ok": True, "guard_wired": True},
                    reviewer="kino-koki", reason="逐项复核")
v.granted, v.receipt.digest
```

`PostureBudget.recover(..., evidence=...)`：有 granted 凭证 → `normal`
且链里记 `receipt=`；否则**只降一档**（`fail_closed` → `degraded`）、
不清空失血窗口、如实记 `unverified_recovery`。`reason` 自然语言
不参与判定；未知失血种类记 `unknown` 不放行。

### 跨账本不变量扩到 22 条

| ID | 约束 |
|---|---|
| I22 | remedy 链可离线复核；`ineffective` 维度不得同时标 `resolved` |

### 验证与边界

`check_cua_experience.py` 扩到 **26 组**（remedy 真跑 A/B + 变异
探针，invariants 组新增 I22 变异），
`tests/test_cua_v85_remedy_receipt.py`，`check_agent_novelty` 新增
3 项安全侧判定，`day1_verify` 新增两项。CI workflow 与权威补丁
无需改动。维度只来自已声明的结构化字段，`resolved` 不等于系统已
修好；凭证只校验调用方提供的证据结构，不代替真实探测；云端
final workflow 仍受 `workflow` scope 限制待落地。

## v86 后续: 恢复证据来源与凭证防重放（安全侧）

> v85 收紧的是"要不要出示证据"，v86 收紧的是"证据从哪来、能不能复用"。

### 自动证据探针 (`core/recovery_probe.py`)

| 字段 | 真实来源 |
|---|---|
| `audit_write_ok` | `runtime_posture.audit_failures` |
| `audit_replay_count` | `runtime_posture.audit_replayed` |
| `audit_drop_count` | `runtime_posture.audit_dropped` |
| `isolation_ok` | `runtime_posture.effective_isolation_backend` |
| `evidence_chain_ok` | 注入的 `chain_ok` 探针 |
| `guard_wired` | 注入的 `guard_ok` 探针 |

```python
from tuan_cli.core.recovery_probe import RecoveryProbe
s = RecoveryProbe(chain_ok=lambda: True, guard_ok=lambda: True).collect(
    caller_evidence={"freshness_state": "fresh"})
print(s.evidence, s.sources, s.override_rejected, s.unavailable)
```

调用方覆盖自动字段 → `override_rejected` 且丢弃；无法自动探测的
维度标 `caller_supplied`；探测失败记 `unavailable`，不伪造健康。

`EVIDENCE_RULES["isolation_degraded"]` 现为
`("isolation_ok", True)`，与 `ingest_runtime_signals` 的失血判据
严格对偶。v85 手写的 `("engine","process")` 与 `pick_backend` 的
真实返回名不符，是被自动探针暴露出来的真不一致。

### 凭证防重放 (`core/receipt_ledger.py`)

```python
from tuan_cli.core.receipt_ledger import attest_recovery, window_nonce
a = attest_recovery(kinds, reviewer="kino-koki", reason="逐项复核",
                    probe=probe, nonce=window_nonce(events), ledger=led)
print(a.granted, a.replay, a.sources, a.receipt_digest)
```

`window_nonce` 是窗口事件的稳定指纹（离线可重算，不是随机数）；
`ReceiptLedger.consume` 对 `(digest, nonce)` 查重，首次签发写
sha256 链，`verify()` 离线复核。新窗口允许新凭证，不是永久拉黑。

### 主链语义变化

`ExecutionGate` 注入真实探针与账本；`recover()` 用
`attest_recovery`，链里记 `sources=`，重放拒签记
`replay_rejected_recovery`，dossier 带
`granted / replay / receipt / sources`。**调用方填 True 不再能覆盖
真实传感器**：审计计数仍失败时口头复核保持 `degraded`，真正恢复后
才 `normal`。

### 验证与边界

`check_agent_novelty` posture 组新增 3 项真跑判定，
`tests/test_core_v86_recovery_hardening.py`（12 项），
`day1_verify` 新增一项。探针只观测、不改配置/不联网/不落盘；
凭证链进程内；`granted` 不等于子系统已修好；云端 final workflow
仍受 `workflow` scope 限制待落地。
