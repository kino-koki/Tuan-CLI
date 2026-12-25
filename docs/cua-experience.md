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
