# 执行决策闸门与会话决策证明包（v62）

> 统一门禁：`python scripts/check_execution_gate.py --json`
> 变异回归：`python -m pytest tests/test_execution_gate.py -q`
> 接线验收：`python scripts/day1_verify.py --only execgate`

## 这一轮补的是什么缺口

v60/v61 把意图-效果契约、能力租约、委托收窄、反事实彩排、姿态降级预算做成了
**可运行、可离线复核**的闭环，但它们都只在门禁脚本里自证 —— 主执行链
`tuan_cli/core/tool_executor.py` 并不知道它们存在。「旁路全绿、主链没接」是
安全工程里最典型的纸面接线，本轮把它补成**默认生效的真实制动器**。

第二个缺口是可复核性的粒度：Sigstore / build provenance 证明**产物来源**，IEC
证据包证明**单次动作**，审计日志记**逐条决策**；没有一层证明「整场会话的证据
有没有被重排、回填、补签」。逐条都合法的日志，可以拼出「先放行后补一张租约」
这种从未发生过的故事。

## 1. 执行决策闸门（`core/execution_gate.py`）

由 `ToolExecutor._execute_single`（串行写/危险工具）与 `_execute_parallel`
（只读并行）在既有 `_security_gate_check` **之后**、`_dispatch` **之前**调用；
执行后由 `_execution_gate_after` 落效果回执。

裁决顺序，**姿态优先于命令级**：

1. `PostureBudget.gate()` —— 安全子系统失血时先收紧整个执行边界；
2. `DelegationLedger.chain_to()` —— 仅当 ctx 带 `delegation_digest` 时复核祖先链；
3. `LeaseAuthority.check()` —— **仅当该 capability 显式颁发过租约**时核验；
4. `RehearsalEngine` —— 仅当 ctx 显式 `rehearsal_requested` 时跑副本彩排；
5. 每一步（含允许）写入决策证明包，执行后补 `effect` 回执。

**兼容既有行为的三条纪律**（不改变老路径的可用性）：

- 没颁发过租约的能力不拦 —— 老路径没有租约体系，默认拒绝会让 CLI 全瘫；
- 没登记失血信号时姿态为 `normal`，一律放行；
- 彩排默认关闭（副本复制有开销），且调用方须自行保证不传入外部不可逆动作。

**fail-closed**：闸门构造失败 / 裁决抛异常一律拒绝，并把 `guard_unwired`
失血信号喂回姿态预算。制动器坏了不许静默放行。

## 2. 会话决策证明包（`core/decision_dossier.py`）

一条带**时序单调性**的哈希链：`seq / prev / kind / ts / session_id / tool /
payload / digest`，`append()` 是唯一写入口（带线程锁，支持只读工具并行执行）。

`verify_dossier()` 除重算 sha256 与前序链外，还卡：

- seq 连续、ts 非递减（拒绝倒填 / 回填）、session 一致、kind 白名单；
- 同一 tool 维度的**因果顺序**：`rehearsal` 不得晚于 `decision`，
  `decision` 不得晚于 `effect`；不允许「没有 decision 却有 effect」的孤儿回执；
- 重放（重复 digest）、断链、乱序、跨会话、篡改全部判红。

`export()` / `load()` 产出 JSONL，第三方用 stdlib 可离线复核整场会话。
租约按 capability 维度登记（与工具名不同维度），因此因果约束**不覆盖**租约
颁发与决策的先后 —— 这条做不到的断言不写进文档。

## 3. 门禁为什么可信

`scripts/check_execution_gate.py` **真的构造 ToolExecutor 并跑 `execute_batch`**，
而不是只查文件里有没有字符串。判红证据包含运行时事实：

- 正常态：`registry.dispatch` 被调用，证明包含 `decision` + `effect`，链校验绿；
- 姿态失血 → `degraded`：非 benign 工具被拦，**`registry.dispatch` 未再被调用**、
  tool 消息 `status=denied`；benign 工具仍放行；
- `fail_closed`：benign 也拦，只有 `diagnostic` 例外；
- 恢复必须显式 `recover(reason, reviewer)`，窗口过期不自动降级；
- 租约过期 → 拒绝且提示续租；
- 证明包七类负例（篡改/断链/乱序/回填/重放/跨会话/孤儿效果）全判红；
- 离线导出复核的链头与内存链一致。

## 接线点

```
tuan_cli/core/tool_executor.py     _execution_gate_check / _execution_gate_after
scripts/check_execution_gate.py    统一门禁 (--json / --check)
tests/test_execution_gate.py       变异回归
scripts/day1_verify.py             execgate 组
scripts/cua_ci.sh                 第 35 步
.github/workflows/ci.yml          Gate - execution gate
scripts/fixes/ci-final.yml        终态一致性同款
```

## 诚实边界

- 闸门是**裁决与证据层**，不替代 L0–L3 滤网、硬红线、OS 级隔离；
- 证明包证明「链没被静默改写 / 重排 / 回填」，不证明运行时没绕开写入口；
- 时钟由调用方注入（可测），链内 ts 只保证**相对单调**，不保证与墙上时钟一致；
- 纯内存、不持久化、不联网，进程重启归零；导出 JSONL 是显式动作；
- payload 只放结构化摘要，调用方负责不塞凭据或正文；
- 无第三方审计 / 外部红队；这些是可复核的工程闭环，不是安全认证。

## v87 后续: 会话终态封存 + 授权—执行因果对账

> 一次重启不该无声摘掉制动器；链内自洽也不等于"真没绕过闸门"。

### 会话终态封存 (`core/session_seal.py`)

旧诚实边界写着"重启即回 normal —— 重启前的失血证据仍在审计链里，
不假装跨进程持久"。但 `_events` / `_chain` / `dossier._records` /
`ReceiptLedger.chain` **全是进程内 list**：前半句是真的，后半句
没有落地 —— 下次启动既没证据，也没有"上次是 fail_closed"的痕迹。

```python
s = gate.seal(path="~/.tuan/session-seal.json")   # 显式 opt-in
r = new_gate.restore_from_seal(s["seal"])
```

- **任一链自身复核不通过就拒绝封存**（`posture.verify_chain` /
  `gate.verify` / `receipt_ledger.verify`），不把坏链包装成完整封条；
- `verify_seal(data)` 离线复核版本 / 字段白名单 / digest / 事件结构 /
  链头格式 / 姿态取值，篡改、缺字段、乱填全判红；
- `restore_gate` 把封条里的失血窗口事件**原样注回**新进程，姿态
  延续而不是无条件 normal；封条损坏时记 `seal_corrupt` 失血
  （权重 4.0，直达 degraded），**不**当成健康证明；
- `ExecutionGate` 出口：`seal()` / `restore_from_seal()`。

诚实边界：默认仍进程内、不自动落盘、不后台线程、不联网；封条只含
姿态与可复核摘要，不含像素 / 密钥 / 命令正文大段；`restored` 只表示
"复现上次终态"，恢复仍需 v86 的逐项真实证据。

### 授权—执行因果对账 (`core/grant_dispatch.py`)

`DecisionDossier` 校验的是**证明包链内**因果（rehearsal → decision →
effect），而 `effect` 由 `_execution_gate_after` 在 dispatch 之后写入。
盲区：链里每条记录都能自证清白，但没人把"闸门允许过的决策集合"
与"真实 dispatch 序列"做集合对账 —— 绕开 `before_tool` 直接
`registry.dispatch` 时，链内哈希与已有不变量依然全绿。

```python
r = gate.reconcile_dispatches(tool_calls, external=True)
r["ok"], r["ungranted_dispatch"], r["after_unobserved"], r["digest"]
```

| 判据 | 含义 |
|---|---|
| `ungranted_dispatch` | 有 dispatch 却无对应授权决策（绕行 / 伪造回执） |
| `order_breaks` | dispatch 顺序与授权 seq 不单调一致 |
| `duplicate_dispatch` | 同一授权被多次消费 |
| `after_unobserved` | 有授权、外部真值确实调了、内部 `after_tool` 回执却缺失 |
| `allowed_unused` | 授权了但未执行（信息项，不算违规，不假称成功） |

`tool_calls` 应来自**独立真值**（`ToolExecutor` 的
`session_append("tool_call", ...)`，在 `before_tool` 之前发出）并置
`external=True`；不传时只用 gate 内部回执，如实标 `external=False`，
不写"能抓到绕过闸门"这种做不到的断言。被 `deny` 的工具在 dossier
里是 `allowed=False`，由 `denied_tools()` 排除，**不误伤正常拦截**。

`digest` 覆盖 verdict 与两侧序列，`verify_reconciliation()` 离线
重算检查随包结论没被事后改写。`reconcile_dispatches()` 发现 gap 时
`observe_bleed("grant_dispatch_gap")`（权重 4.0）并写一条 deny
决策，把"传感器"接回制动器。

### 验证

`check_execution_gate.py` 新增 `v87_seal_causality` 组（真构造
`ToolExecutor` + `session_append` 收集器做外部真值 A/B：干净 /
未授权 / 回执缺失 / 正常 deny 不误伤 / 篡改封条 / 真重启延续且
`registry.dispatch` 真的被拦）；`check_agent_novelty` posture 组
新增 3 项；`tests/test_core_v87_seal_grant.py`（12 项）；
`day1_verify` 新增 3 项。CI workflow 与权威补丁无需改动。

## v88 后续: 时钟异常守卫 + 多级闸门裁决账

> 改一下系统时间不该静默掐掉传感器；链内自洽之外，还要证明每一级
> 都真的按序说话了。

### 时钟异常守卫 (`core/clock_guard.py`)

姿态预算、决策证明包、恢复凭证、信号桥节流**全部**读 wall clock。
几乎没人把"时钟异常"当 agent harness 的制动器攻击面，但它是真实
且双向的：

- **回拨**（NTP 校正 / 用户改时间 / 容器快照恢复）：
  `_last_signal_probe` 是 wall-clock 基准，回拨后
  `now - last_probe >= 30` 长期不成立 → 隔离后端探测**静默被节流**，
  新失血不再被采集；`t - e.at` 变负，失血事件永不过期，姿态卡在
  升级态（fail-closed 方向但永久卡死且难诊断）。
- **前跳**：`t - e.at` 巨大 → 失血事件瞬间"过期"，`score()` 归零；
  `_posture` 单调不自动降（既有防线守住了），但节流基准落后，
  每次工具调用重跑重探测。

```python
from tuan_cli.core.clock_guard import ClockGuard
g = ClockGuard()
state = g.check()      # ok / backward / forward
base = g.now()         # 单调推算的墙上时间基准
g.verify(), g.report()
```

双读数 wall (`time.time`) 与 mono (`time.monotonic`)，
`expected = prev_wall + (mono - prev_mono)` 按**真实经过时间**推算，
与系统改时间无关。异常写 sha256 链（seq/prev/hash/wall/mono/
expected/skew/state），`verify()` 离线复核篡改/断链/乱序/mono 单调/
状态白名单。异常分支基准**不锚到被篡改的 wall**，而是留在单调轴：
`now()` 永远按真实经过时间推进，节流基准不会被时间旅行掐死。

`ExecutionGate.check_clock()` 在每次 `before_tool` 先看时钟：异常时
重置 `_last_signal_probe = 0.0` 让下一次立即重探测，并以水位去重
登记一次 `clock_skew` 失血（4.0，直达 degraded）；连续异常不刷屏，
恢复后重新武装。`ingest_runtime_signals` 的节流基准改用
`clock_guard.now()`。**不**改 `score()` / window 语义、不放宽任何判据。

### 多级闸门裁决账 (`core/adjudication_ledger.py`)

v87 的 `grant_dispatch` 对账"授权决策集合 vs 真实 dispatch 序列"
（**外部**真值），但主链
`_security_gate_check` → `_sandbox_gate_check` →
`_execution_gate_check` → `_dispatch` 是**多级串联**，现有证据只
覆盖后两级。跳过统一安全闸门直奔执行闸门，或某级拒绝后仍出现
后级放行，链内哈希、姿态预算、grant_dispatch 都可能依然自洽。

```python
led = ex.adjudication
v = led.verify()
v.ok, v.violations, v.digest
```

`STAGES = ("security", "execution", "dispatch")` 是声明式单一真源；
`note()` 写 sha256 链并按**调用实例**（`inv`，遇到 security 自动开新
组）分组，校验 5 条阶段不变量：

| 规则 | 含义 |
|---|---|
| `unknown_stage` | 阶段不在 STAGES 真源内 |
| `stage_skipped` | 缺 security 却出现 execution/dispatch |
| `stage_reordered` | 阶段序号非递增（含重复阶段） |
| `deny_overridden` | 任一级拒绝后仍出现更后阶段 |
| `dispatch_unadjudicated` | dispatch 缺前置裁决 |

违规逐条带 tool / stage / remedy，`digest` 绑定**真实裁决序列**
（不是只盖 verdict，否则 clean 与 normal_deny 会同签名）；
`verify_claim()` 离线重算检查随包结论没被事后改写。

**真接线**：`ToolExecutor` 两处路径（serial / parallel）在
security 裁决后、execution 裁决后、真实 `_dispatch` 后登记三级；
`_execution_gate_obj` 把 `bleed_sink` 绑定到
`ExecutionGate.observe_bleed`，阶段违规喂回 `gate_stage_gap`
失血（4.0）并真的拦下 `registry.dispatch`。证据层异常不阻断主链。

**接线时抓出的真实缺陷**：按工具名分组会把同一工具的多次调用
误判 `stage_reordered` —— 改为按 `inv` 调用实例分组后，同一工具
三次调用得到 3 组且全 consistent（门禁有专门判定）。

### 分层与边界

`grant_dispatch`（外部真值 vs 授权）、`adjudication_ledger`（内部
阶段序列）、`DecisionDossier`（链内因果）三层互补，不互相替代。
时钟守卫只观测/推算，不改系统时钟、不改既有 `score()` 语义、
不联网对时；裁决账只记录调用方如实登记的阶段，不自己截获
dispatch、不证明某级内部逻辑正确、不重新执行工具；两者链都是
进程内账本。CI workflow 与权威补丁无需改动。
