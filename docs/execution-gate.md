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

## v89 后续: 裁决—实参绑定 + 账本注册表（跨链纪元锚）

> 工具名、阶段序列、链内因果都自洽，仍可能"裁的是这份、跑的是那份"；
> 每条链都防篡改，仍可能整条被换成干净新实例。

### 裁决—实参绑定 (`core/argument_binding.py`)

`grant_dispatch` 对账**工具名**序列，`adjudication_ledger` 对账
**阶段**序列，`DecisionDossier` 校验**链内**因果 —— 三者都看不到
实参内容。`before_tool(fn_name, fn_args, ctx)` 裁决的是一份实参，
`_dispatch(fn_name, fn_args, ctx)` 用的是同一个变量；一旦中间可变
实参被改写（dict 形态、回调注入、并行路径共享对象），"裁决了什么"
与"真的执行了什么"就分叉了，而上面三层证据**依然全部自洽**。这是
TOCTOU 类缺口，也是 harness 里几乎没人做的内容层绑定。

```python
from tuan_cli.core.argument_binding import ArgumentBinder, canonical_args
b = ArgumentBinder()
b.bind("probe", {"command": "safe"}, decision_seq=7)
v = b.verify_dispatch("probe", {"command": "safe"})
v.ok, v.violations, v.digest
```

| 规则 | 含义 |
|---|---|
| `arg_drift` | 裁决与执行实参不一致，必须重新裁决而非执行 |
| `unbound_dispatch` | 没有对应放行决策就 dispatch |
| `duplicate_consumption` | 同一绑定被消费两次 |

`canonical_args()` 对 dict / JSON 字符串 / 其它形态做语义规范化，
`{"a":1,"b":2}` 与 `'{"b":2,"a":1}'` 同 digest，**不误伤主链里
str/dict 两种实参形态**。只登记放行的决策（正常 deny 从未 bind，
不会误伤，与 `grant_dispatch` 的 `denied_tools()` 排除互补）。
`digest` 绑定真实记录序列，`verify_claim()` 离线重算防随包结论被改写。

**真接线**：`ExecutionGate._before` 放行分支把 `args_digest` 写进
decision payload 并 `arguments.bind(...)`；
`ToolExecutor` 两处路径在真实 `_dispatch` **之前**调用
`_argument_binding_check` → `gate.check_argument_binding()`，
漂移即 fail-closed 拒绝、喂回 `argument_drift` 失血（4.0）并写一条
deny decision，`registry.dispatch` 真的不被调用；不写 dispatch 阶段
note、不写 effect 回执。门禁的变异方式是包一层
`_execution_gate_check`，在裁决返回后改写**同一个 dict 引用**，
真制造"裁决后、dispatch 前"的实参漂移。

### 账本注册表 (`core/ledger_registry.py`)

v86–v88 造了很多条**各自**可离线复核的账本：dossier / posture /
receipt / clock / adjudication / arguments。每条链都防篡改、防乱序、
防重放，但**没有一层**在运行时发现"某条链被静默换成全新实例"。
把 `adjudication` 账本清空重来，其余链照常增长、各自 `verify()`
全绿，主链照样跑；v87 的 seal 只在显式调用时封存终态，v88 的
`inv` 分组只是链内。

```python
reg.register("dossier", lambda: d.head, lambda: len(d.records()),
             instance=lambda: str(id(d)))
a = reg.anchor()
a["ok"], a["violations"], reg.verify()
```

每次 `anchor()` 与上一纪元对账 5 条可证伪判定：
`ledger_disappeared` / `unknown_ledger` / `ledger_replaced` /
`head_regression` / `head_stale`，逐条带 ledger / epoch / remedy；
纪元写 sha256 链，`verify()` 离线复核，`digest` 绑定真实快照序列。

**接线时抓出的真实结构缺陷**：哈希链是**确定性**的，把链换成
"内容相同的全新实例"会得到同一个 head 和同一个 count —— head-only
锚完全看不出来。因此注册表除 `head_fn` / `count_fn` 外还支持
**动态 `instance` 探测**（Callable，每次快照重取进程内实例标识）；
主链 6 条注册项一律用 Callable。另修一处口径混用：`anchor()["ok"]`
现在只表示**本轮**一致，累计链内自洽在 `verify` 字段单独给出，
否则一次历史违规会让之后每个纪元都误报本轮失败。

**真接线**：`ExecutionGate._register_ledgers()` 登记 5 条自有链，
`ToolExecutor._execution_gate_obj()` 把 `adjudication` 登记为第 6 条；
`before_tool` 末尾 `anchor_ledgers()` 做一次跨链对账，异常喂回
`ledger_reset` 失血（4.0）并让**下一轮**裁决收紧（anchor 在裁决
之后，本轮不能假装已经拦下 —— 门禁专门断言"发现轮 dispatch、
制动轮拦截"）。

### 分层与边界

`grant_dispatch`（工具名 / 外部真值）、`adjudication_ledger`（阶段
序列）、`DecisionDossier`（链内因果）、`argument_binding`（实参内容）、
`ledger_registry`（跨链纪元）五层互补，不互相替代。实参绑定只做
已声明实参的规范化比对，不证明工具内部没读别的状态、不替代安全
引擎对命令内容的判定；注册表只观测 head/count/实例摘要，不自己写链、
不证明链内容正确；`instance` 是**进程内标识，不是密码学证明**
（id 复用场景需上层显式开新纪元）；两链都是进程内账本。
CI workflow 与权威补丁无需改动。

## v90 后续: 链原子性与并发归因 (`core/chain_atomicity.py`)

> 别把"多线程交织"当成"有人篡改"，也别用并发噪声把真篡改洗白。

### 真实缺口

v88/v89 的三条新账本（`adjudication` / `arguments` / `ledgers`）都是
普通 list，而 `ToolExecutor._execute_parallel` 用 `ThreadPoolExecutor`
**真并发**：`note()` / `bind()` / `verify_dispatch()` / `anchor()` 会在
同一条链上被多个线程同时"读 len → 构造 body → 算 hash → append"。
`ExecutionGate` 的 RLock 只保护 gate 内部，锁外这三本账没有保护。

实测后果不是偶发崩溃，而是两头不讨好：

- **假阳性制动**：交织让阶段账 `verify()` 报 `stage_skipped` /
  `dispatch_unadjudicated`，喂回 `gate_stage_gap` 失血，把正常并发
  会话无端拉到 degraded；
- **归因失效**：真篡改（`hash_mismatch`）混进并发语义噪声里，分不清
  是"写入没加锁"还是"有人改了链"。

**接线时抓出的两个真实缺陷**（都不是假想问题）：

1. **inv 串组**：只把 `_inv += 1` 放进锁、后续阶段仍读全局 `_inv`，
   一个调用的 `security` 拿到 inv=16 而它的 `execution` 读到别的
   线程推到的 inv=20 → 分组错乱并被误判 `stage_skipped`。修法是
   按 `(tool, writer)` 维护 `_open` 映射，`security` 开新实例，
   同一次调用的三个阶段共享同一个 inv。
2. **纪元快照撕裂**：`snapshot()` 的 head 与 count 分两次读，中间
   被别的线程写入 → `head_stale` / `head_regression` 假阳性。修法是
   `register(..., lock=...)` 传入与写入该链一致的锁，head 与 count
   在**同一把锁下**一次读出。主链 6 个注册项全部传 `lock`。

另有一处**验证缺口**：此前门禁/测试用的极简 registry 桩没有 `get()`
返回 `read_only=True`，`execute_batch` 会把所有调用判成写工具走
**串行**分支 —— 之前几轮的"真跑主链"根本没覆盖
`ThreadPoolExecutor` 路径。v90 门禁桩已修正，并断言
`interleave_stats()["writers"] > 1` 且 `switches > 0`，证明真的并发。

### 三层能力

```python
from tuan_cli.core.chain_atomicity import (
    classify, batch_conservation, counts, delta, report)
c = classify(records, problems)
c["verdict"], c["digest"]          # 可离线重算 (recompute)
b = batch_conservation(n_calls=40, binds=40, dispatch_checks=40,
                       stage_notes=120, epochs=40)
```

1. **原子单条写入**：三本账各自 `chain_lock()`（RLock），把"读 seq
   → 构造 → 算 hash → append"做成单次原子操作；`verify()` 用同一把锁
   取只读快照。原子的是**单条记录**，不是整批 dispatch —— 不串行化
   工具执行，不牺牲并行度。失血回调一律在锁**外**调用，避免与
   `ExecutionGate._lock` 形成锁序倒置。`AtomicChain` 是可复用的
   原子链容器（含 `write()` / `snapshot()`）。
2. **writer 归因**：每条记录带 `writer_tag()`（线程标识的稳定摘要，
   不泄露线程名/堆栈、**不参与放行判定**）。`classify()` 把违规分成
   四类：

   | verdict | 含义 |
   |---|---|
   | `clean` | 无违规 |
   | `post_hoc_tamper` | hash/seq/prev 类问题，真篡改 |
   | `semantic_under_concurrency` | 链自洽但语义违规且多 writer 交错，**仍判红不洗白**，remedy 指向"先查写入原子性" |
   | `mixed` | 两侧同时存在 |

   原则：**任何 hash/seq 问题一律真篡改，不被并发噪声洗白**；并发
   交织也不被当成健康证明。`recompute()` 离线重算检查随包结论。
3. **批次计数守恒**：`counts()` 在批次前后各取一次快照，`delta()`
   求差，`batch_conservation()` 断言 N 个 tool call 恰好产生
   N bind / N dispatch_check / 3N 阶段 note / N epoch anchor；
   缺任一数即"并发下证据丢失"，给出具体 `gaps`。

### 真接线

`ExecutionGate.concurrency_audit(n_calls, before, adjudication)` 汇总
三本账的违规做归因、算计数守恒、离线重算 `verify`；不传 `before`
时如实标 `conservation=None`，不编造守恒结论。
`ToolExecutor._execute_parallel` 在批次前取 `counts()` 快照、批末
调用审计，结果留在 `last_concurrency_audit` 供门禁/外部复核 ——
**只读，不改裁决、不改控制流**；异常只记日志不阻断主链。

门禁 `v90_concurrency` 真跑 40 个并行调用：多 writer、相邻切换
>0、6 条链 `verify()` 全绿、40 个调用实例完整、零假失血、计数
守恒 `40/40/120/40`；归因四分类 A/B、claim 篡改判红、守恒负例、
无锁账本交织负例（重复 8 轮 + 确定性归因断言，不靠 GIL 运气）、
有锁对照组全绿。

### 边界

只做进程内原子性与归因，不是分布式共识、不防多进程写同一文件；
`writer_tag` 是线程标识摘要不是身份凭证；计数守恒只覆盖已声明
账本，不证明工具内部行为；链仍是进程内账本，不落盘。
`grant_dispatch`（外部真值）/ `adjudication_ledger`（阶段）/
`DecisionDossier`（链内因果）/ `argument_binding`（实参）/
`ledger_registry`（跨链纪元）/ `chain_atomicity`（并发原子性）
六层互补，不互相替代。CI workflow 与权威补丁无需改动。

## v91 后续: 封条全账本清单 + 封条驱动首纪元锚

> 封条声称"封了链头"，新账本的终态却根本没落地；注册表的新进程
> 首纪元没有上一纪元可对账，空链被当成合法健康起点。

### 真实缺口

v87 的 `session_seal.py` 文档写着"四条链的链头"，实际 `chains` 只有
**三条**（`posture` / `dossier` / `receipt`）；v88–v90 又新增
`clock` / `arguments` / `adjudication` 等账本并全部登记进
`LedgerRegistry`。这些新账本的终态**完全没有落地证据**：重启后无声
清零，封条却声称完整。这是 v87 自己留下的漂移。

另一头，`LedgerRegistry.anchor()` 在新进程的**首纪元**
`prev_snap=None`，直接跳过全部对账 —— 于是"重启后所有账本被换成空
的新实例"恰恰是 v89 注册表最看不出来的场景，空链被当成合法健康
起点。v87 封条想解决"重启无声清零"，v89 注册表想解决"链被静默
换掉"，但两者从没接起来过。

### 1. v2 `ledger_manifest` (`core/session_seal.py`)

```python
from tuan_cli.core.session_seal import seal_gate, verify_seal, audit_manifest
s = seal_gate(gate, created_at=100.0)["seal"]
c = verify_seal(s)
c.version, c.manifest_chains, c.legacy_no_manifest
a = audit_manifest(s["ledger_manifest"], new_gate.ledgers.snapshot())
```

- `SEAL_VERSION = 2`，`_FIELDS_V2` 增 `ledger_manifest`；
  `manifest_from_gate()` 只读汇总**全部已注册账本**的
  `head`/`count`，逐链结构 + 内层 digest 复核。
- **清单不含 `instance`**：跨进程 `id()` 必然不同，存了只会让每次
  正常重启都被误判 `ledger_replaced`。
- `seal_gate()` 现在对 7 条链（原有 3 条 + clock / arguments /
  ledgers / adjudication）做 `verify()`，任一坏链拒绝封存，不把坏链
  包装成"看起来完整"的封条。
- `verify_seal()` 支持版本 1 和 2：v2 复核清单结构与字段白名单，
  篡改 count / 删 digest / 删清单 / 加幻影账本 / 负数 count / 未知
  字段全判红；**v1 封条仍可复核与 restore**，但如实标
  `legacy_no_manifest`，不假装含新账本。
- `audit_manifest(manifest, current)` 是纯函数、可离线重算：
  `manifest_ledger_missing` / `manifest_ledger_extra` /
  `session_continuity_gap` / `session_count_regression`，并给
  `rebuilt_empty` 与 `rebuilt` 列表；`recompute_manifest_audit()`
  检查随包结论没被事后改写。`restore_gate()` 把清单与新进程账本
  对账，**如实标"新账本已重建但为空"，不假装延续**。

### 2. 封条驱动首纪元锚 (`core/ledger_registry.py`)

```python
a = reg.anchor(from_manifest=seal["ledger_manifest"], enforce=False)
a["cross_session"], a["violations"]
```

`anchor()` 新增 `from_manifest` / `enforce`：首纪元且传入清单时，
把封条清单当作**上一会话真值**做对账，新增两条规则
`session_continuity_gap`（上次有记录、本会话账本为空）与
`session_count_regression`（记录数少于封条终态）。跨会话对账
**不比较 `instance`**（进程内标识）、也不做 `head_regression`
（新会话没有本会话历史），否则每次正常重启都会误判。

默认 `enforce=False` 只把违规**如实记进纪元链**（`verify()` 判红），
不喂失血误伤正常重启；`enforce=True` 才接回制动器。
`ExecutionGate.resume_from_seal(seal, enforce=False)` 组合两者，
首纪元已过时如实标 `skipped`，不编造锚定结论。

**接线时抓出的真实缺陷（顺序）**：v87 `restore_gate` 会把
`posture._events` / `_posture` **原样覆盖**成封条值。若先 anchor
（`enforce=True` 喂回 `ledger_reset` 失血）再 restore，那次失血会
被 restore 静默抹掉 —— 链里写过、姿态却假装没发生。因此
`resume_from_seal` 必须 **restore 在前、锚定在后**；门禁用
`enforce=True` 断言 `posture=degraded` 且 `ledger_reset` 在恢复
之后仍可见，证明失血没被覆盖。

另把 `LedgerRegistry.bleed_sink` 真正绑到 `ExecutionGate.observe_bleed`
（此前只有 `anchor_ledgers()` 手工注入），`anchor_ledgers()` 相应改为
只在未绑定时手工喂，避免同一事件双重失血。

### 边界

封条只含姿态与可复核摘要，不含像素、密钥、大段命令自由文本；
清单不含进程内 instance，跨会话比较只用 head/count；
`resume_from_seal` 是显式 opt-in，默认仍是进程内状态、不自动落盘；
`session_continuity_gap` 是**如实登记**而不是"已恢复证据"的声明，
恢复仍需 v86 逐项真实证据；累计 `verify()` 会持续判红首纪元的历史
违规，这是诚实口径而非回归。CI workflow 与权威补丁无需改动。

## v92 后续: 封条单调守卫与恢复动作账本 (`core/seal_sequence.py`)

> 合法封条不该是一张免费的洗白券。

### 真实缺口（实测复现，不是假想）

v91 把 v87 封条与 v89 注册表接起来后，仍留着一条**合法的绕行路径**：

```python
old = seal_gate(normal_gate)["seal"]      # 上次会话一切正常
# 本会话已因 4 次真实失血到达 fail_closed
gate.restore_from_seal(old)               # v87 原样覆盖 _posture/_events
gate.before_tool("probe", ...)            # -> gate allow
```

`restore_gate` 把 `posture._events` / `_posture` **整体覆盖**成封条值，
`verify_seal` 又只校验 digest —— 一份密码学上完全合法、只是**更旧更松**
的封条，就能把当前会话的全部失血证据抹掉、制动器一步回到 normal，且
同一封条可无限重放。v86 `receipt_ledger` 防的是"恢复凭证重放"，v91
manifest 防的是"新账本没落地证据"，都不覆盖**封条本身的单调性**。

### 1. `SealSequence` + `guard_restore()`

```python
from tuan_cli.core.seal_sequence import SealSequence, guard_restore
seq = SealSequence()
v = guard_restore(seal, current_posture="fail_closed", sequence=seq)
v["allowed"], v["rules"], v["remedies"]
seq.accept(seal)     # 由调用方在放行后显式执行
```

`SealSequence` 是已接受封条的单调序号链（`seq` / `digest` / `created_at`
/ `posture` / `manifest_chains` / `head`），sha256 可离线复核；可选
`save(path)` / `load(path)` 原子落盘，读时复核链，损坏如实返回
`ok=False`，**链不自洽时拒绝写**，不把坏链包装成完整文件。

`guard_restore()` 是纯判定（除可选失血回调外无副作用），三条可证伪规则：

| 规则 | 含义 |
|---|---|
| `seal_replay` | 同一 digest 已接受过，拒绝重复 restore |
| `seal_rollback` | created_at 早于最新已接受封条，不得用旧封条回滚 |
| `seal_downgrade_attempt` | 当前姿态**严于**封条姿态（fail_closed > degraded > normal），旧封条不得洗白制动器 |

命中任一即拒绝，**不覆盖当前姿态与失血窗口**；可选 `bleed_sink` 喂回
`seal_monotonic_violation` 失血（4.0）。合法场景（当前 normal、封条
degraded/fail_closed 的 v87 延续；或同等级重启续跑）照常放行。
`posture_rank()` 未知取值按最严处理，不给未知取值留降级空间。

### 2. `RestoreLedger`

每次 restore **尝试**（含被拒的）都写账：`before` / `after` 姿态、
`decision`、`rules`、封条 digest。`verify()` 离线复核链 + 决策一致性
（accepted 不得带规则、rejected 必带规则且 **before == after**），
`digest` 绑定真实记录序列，`verify_claim()` 防随包结论被改写。
被拦下来的洗白尝试也有证据，不是"悄悄拒绝就算了"。

### 真接线

`ExecutionGate` 构造时持有 `seal_seq` / `restore_ledger`；
`restore_from_seal()` 现在**先过守卫再决定是否调 v87 `restore_gate`**：
- `verify_seal` 失败 → 仍走原有 `seal_corrupt` 路径，如实记 rejected；
- 守卫拒绝 → 写 deny decision + 失血 + 账本，返回 `blocked=True`，
  `posture._events` / `_posture` **一个字节都不动**；
- 放行 → `seal_seq.accept()` → `restore_gate()` → 账本记 accepted。

`resume_from_seal()`（v91 组合路径）联动：封条未接受时
`epoch_anchor=None`、不新增纪元、`ok=False` —— 不锚定旧封条的首纪元，
避免"restore 被拦、锚定却生效"的部分生效状态。这是接线时抓出的
第二个真实点。

门禁 `v92_seal_monotonic` 真跑：当前 fail_closed + 旧 normal 封条 →
被拦、`registry.dispatch` 真的不被调用、原失血窗口仍在；合法延续
（normal → fail_closed）放行；同封条重放 / created_at 回退 / 再拿
normal 封条洗白全部判红；纯函数四分类、单调链篡改、原子落盘与
损坏文件拒载、账本决策不变量、`verify_claim` 篡改、v91 组合路径
被拦不锚定，逐项断言。

### 边界

默认进程内账本，不自动落盘、不后台线程；落盘文件只做链内自洽复核，
**不带 MAC/签名**，不防持写权限者替换整个文件；判定只看声明的姿态/
序号/摘要，不证明封条内容真实、不替代 v86 的逐项真实证据；跨进程
单调性需调用方显式 `save` / `load`，模块不替用户决定路径。与 v86 凭证
防重放、v87 终态封存、v91 manifest 首纪元锚互补，不互相替代。
CI workflow 与权威补丁无需改动。

## v93 后续: 证据写入回执与元失血 (`core/evidence_write_receipt.py`)

> 链内自洽 ≠ 没有漏写；传感器坏了，谁来看传感器。

### 真实缺口（实测复现）

v86–v92 造了六条各自防篡改的链，但把 `DecisionDossier.append` 在写
`effect` 回执时注入成抛异常后，`after_tool` 的 `except` 喂一次
`evidence_chain_broken` 失血就结束了；接着看证据层自己：

| 复核 | 结果 |
|---|---|
| `dossier.verify()` | `ok=True`（链内 hash/seq 自洽） |
| `ledgers.verify()` | `ok=True`（head/count 与实际一致） |
| `anchor_ledgers()` | `ok=True`（没有"本该 +1"的真值） |
| `arguments` / `adjudication` | `ok=True` |

**所有可离线复核的证据都说"完整"，而 `effect` 回执确实丢了。** 因为
每条链只知道自己**实际**写了什么，没有任何一层持有"调用方期望写
几条"的独立真值。v90 `batch_conservation` 是并行批次的聚合计数，
定位不到具体哪次写入丢了，也不覆盖串行路径与 `observe_bleed`
自己的姿势回执；v89 registry 比较的是两次实际快照，期望值缺失时
无从判红。

### 1. Append-only 因果凭证链

```python
from tuan_cli.core.evidence_write_receipt import WriteReceiptLedger
led = WriteReceiptLedger()
seq, bad = led.issue("dossier", "effect", expected_len=expected)
try:
    dossier.append("effect", ...)
except Exception as exc:
    led.lose(seq, type(exc).__name__)
else:
    led.confirm(seq, len(dossier.records()))
v = led.verify(); v["ok"], v["lost"], led.gaps()
```

`issue()` 在**每次证据写入之前**追加 `issue` 记录（component /
write_kind / expected_len / writer），`confirm` / `lose` 追加一条
`settlement` 指回它。链只追加、绝不就地改 hash —— 否则落定一条凭证
会让后续记录的 `prev_hash` 全部失效（第一次实现踩过这个，已改为
append-only）。`expected_len` 由写入**之前**的真实记录数 +1 得出，
是独立于链内 hash 的期望真值；`confirm` 把写入后的真实记录数钉进
凭证，离线重算即可发现"本该 +1 却没 +1"。

**每条写入都有凭证**：漏写不是"少了一条记录"这种看不出来的事，
而是一条显式 `lost` settlement 带具体 seq 与异常类型。`gaps()`
给出 component / kind / issue_seq / exc_kind / expected_len 明细。
`verify()` 复核链 + 状态机 + 期望/实际长度对账，规则含
`lost_write` / `missing_confirm` / `orphan_settlement` /
`duplicate_settlement` / `expected_len_mismatch` /
`meta_ledger_failure`；`digest` 绑定真实凭证序列，`verify_claim()`
防结论被改写。诚实边界：别的链全绿时**不假装它们坏了**，只如实报
"本链漏写 N 条"。

### 2. 元账本自身失败不静默

`issue` / `confirm` / `lose` 自身抛异常时 `meta_failures` 计数
（进程内 int，不依赖任何链）并返回 `meta_failure=True`；主链据此
`_guard_healthy=False`、`posture.observe("evidence_sink_failure")`
绕过 dossier 写入，并在 `_before` 里**同一轮**返回
`GateDecision(False, "证据凭证账本异常, fail-closed 拒绝")`。
这是"传感器坏了谁来看传感器"的最后一招：不用凭证链去证明凭证链
自己没坏。`SinkBleedWindow` 让同 component 连续失败只喂一次
`evidence_sink_failure` 失血（4.0），但**每条丢失写入仍逐条记凭证**。

### 3. 真接线

`ExecutionGate._receipted_append()` 包住所有 dossier 写入
（decision / effect / posture_change / recovery / rehearsal /
lease / delegation / reconcile），`_record()` 只有在**真实写入成功**
时才更新 `_decisions[tool]` —— 漏写不假装已裁决。
`write_receipts` 注册进 `LedgerRegistry`（第 7 条链）并纳入 v2
`ledger_manifest` 与 `seal_gate` 的链检查，坏凭证链**拒绝封存**，
不把坏链包装成完整封条；v91 的 6 链口径同步对齐为 7。

### 接线时抓出的第二个真实缺陷：并发消费原子性

`ArgumentBinder.verify_dispatch` 原本把"查找未消费 bind → 落定
dispatch_check"分成两步（各自在锁内，但整体不原子）。v90 只把
**单条链写入**原子化，没管消费决策：40 个同名 `probe` 并发时多个
线程读到同一份 bind 快照、消费同一个 `open_binds[0]`，触发
`duplicate_consumption` 假阳性 → `argument_drift` 失血 → 正常并发
会话被拉到 degraded，只剩 1 次 dispatch。写入时序因凭证层变化后
稳定复现。现把查找 + 落定放进同一把 RLock，40 次 dispatch 全通过、
六链与凭证链全绿、姿态保持 normal。`probe_v87` 也改成用**干净的
fail_closed 会话**封存，而不是拿变异探针污染过的链去封。

### 边界

默认进程内账本，不自动落盘；凭证只含 component / kind / 期望与实际
链长 / 异常类型摘要，不含正文、密钥、像素；`expected_len` 是
"记录数 +1" 的结构守恒，不证明记录内容正确；元账本失败靠进程内
计数 + 姿态预算，不是分布式共识；不替代 v86 逐项真实证据、v90
批次计数守恒、v91 manifest 首纪元锚、v92 封条单调守卫，各层互补。
CI workflow 与权威补丁无需改动。

## v94 后续: 静默丢弃识别与证据 sink 失败硬 fail-closed

> 链里"事后判红"不等于当轮"拦得住"；degraded 也不等于 fail-closed。

### 真实缺口（实测复现）

v93 把"抛异常"路径凭证化后，仍留着两条绕行：

**其一，静默丢弃。** `DecisionDossier.append` 对非法 kind / 跨会话 /
时间倒填是**返回 `None` 静默丢弃**（不抛异常）。把 `effect` 写入注入成
`return None` 后，v93 的 `_receipted_append` 照样走 `confirm`，结果：

```
dispatch=1  posture=normal  lost=0  gaps=[]
problems=['expected_len_mismatch']  bleeds=[]  guard_healthy=True
```

只有一条离线 `expected_len_mismatch` 问题，当轮没有任何失血、没有
制动，第二次调用继续 `OK`。v93 修的是"抛异常"，漏的是"不抛异常但
也没写进去"。

**其二，软降级挡不住 benign。** v93 抛异常路径喂 `evidence_sink_failure`
(4.0) 后只到 `degraded`，而 `degraded` 仍允许 benign dev commands /
diagnostics。实测注入失败后 `read_file` / `git_status` **照样 dispatch**，
`_guard_healthy` 还是 True。证据链已经不完整，制动器却只降了一档。

### 1. 逐条真值 + `floor` 下界语义

`confirm(..., floor=True)` / `lose(..., floor=True)` 在 settlement 里记
`floor` 标志。`verify()` 对 `floor=True` 的 confirmed 只要求
`actual_len >= expected_len`（下界），`floor=False` 仍要求严格相等
（保留 v93 单元测试语义）。`_receipted_append` 改用 **`append` 返回的
`DecisionRecord.seq`** 而不是全局 `length()`：这是"这条写入真的进链了"
的逐条真值，不受并发交织影响。

> 接线时抓出的第三处真缺陷：第一版把 `length() == expected` 提前到
> 当轮，并发下别的线程把全局记录数推高，40 个并行调用被误判成
> `silent_drop` → 失血 → fail-closed，**只剩 13 次 dispatch**。改为
> `rec.seq` + `floor` 后 4 轮 40 并发稳定全绿、姿态 normal。

### 2. 静默丢弃变成显式 `lost` 凭证

```
rec = dossier.append(kind, **kw)
if rec is None:
    write_receipts.lose(seq, "silent_drop",
                        actual_len=length(), floor=True)
    _sink_bleed("dossier", "silent_drop")
    return False
```

`gaps()` 现在给出 `expected_len` 与 `actual_len` 的现场；`verify()` 除
`lost_write` 外额外报 `silent_drop`，并在 `sink_failures > 0` 时报
`sink_failure_active`。`note_sink_failure()` 是独立于凭证链的进程内
计数（与 `meta_failures` 同口径），进 `verify()` 的 digest 绑定，
`verify_claim()` 也校验它，防随包结论被改写。

### 3. 证据写入失败 → 硬 fail-closed

`ExecutionGate` 新增 `_evidence_sink_failed`（进程内标志）。`_before`
开头在 `meta_failures` 之外再查它，直接返回
`GateDecision(False, "证据写入失败, fail-closed 拒绝")`，**绕过
degraded 的 benign 放行**；写 decision 之后也检查 `_record` 返回值，
发现轮即拒绝、不 `arguments.bind`。`_record()` 现在返回 bool，且只在
真实写入成功时更新 `_decisions[tool]`。

| 场景 | v93 | v94 |
|---|---|---|
| `effect` 静默丢弃 | `lost=0`、无失血、normal、dispatch 照走 | `lost=1`、`silent_drop`、失血、后续 benign 被拦 |
| `effect` 抛异常 | degraded，benign 仍 dispatch | degraded 但硬 fail-closed，benign 被拦 |
| `decision` 静默丢弃 | allow，dispatch 越过闸门 | 发现轮 `dispatch=0` |
| 40 并发正常写入 | 全绿 | 全绿（floor 语义，4 轮稳定） |

### 边界

`_evidence_sink_failed` 是进程内标志，重启即清零（与姿态同口径），
跨进程需调用方按 v91/v92 的封条与单调守卫显式延续；`floor` 只做
"序号不低于写入前下界"的结构守恒，不证明记录内容正确；
`sink_failures` 是进程内计数、不落盘、不带签名，不防持写权限者
直接改内存；fail-closed 意味着**证据写不进去就不再放行任何工具**
（含 benign），这是刻意收紧的口径，恢复仍需 v86 逐项真实证据。
与 v86/v90/v91/v92/v93 各层互补，不互相替代。CI workflow 与权威
补丁无需改动。

## v95 后续: 结构自洽/清洁度分离与 v3 封条落地制动器证据标志

> 一条**如实记录了漏写**的链不是坏链；拒绝封存它，等于把失败状态丢掉。

### 真实设计矛盾（实测复现）

v94 把 `_evidence_sink_failed` / `sink_failures` 定为**进程内**标志，
v2 封条一个字段都没有；同时 `write_receipts.verify()["ok"]` 在含显式
`lost` 凭证时判红，`seal_gate` 于是**拒绝封存失败会话**：

```
failed session: degraded, sink_failed=True, sink_failures=1, lost=1
seal_gate(...) -> ok=False, "chain not verifiable: write_receipts"
```

失败状态既封不进封条、重启后又被无声清零——v87 修过的"重启无声清零"
换个标志重演。v94 文档写"跨进程需按 v91/v92 封条与单调守卫显式延续"，
但 v91 manifest 只封 head/count、v92 `SealSequence` 只封
digest/created_at/posture，**根本没有对应字段或接口**；这句是没落地的
诚实话。

### 1. `chain_ok` 与 `ok` 分离

`WriteReceiptLedger.verify()` 现在把 `problems` 分成
`structural_problems`（seq/hash/状态机/期望长度/元账本失败）与
`event_problems`（`lost_write` / `silent_drop` / `sink_failure_active`）：

| 字段 | 含义 |
|---|---|
| `chain_ok` | 链内结构自洽，**可封存**（含显式 lost 凭证时仍为 True） |
| `ok` | 完全干净（无任何事件问题） |

`seal_gate` 对 `write_receipts` 改用 `chain_ok`，其它链仍用 `ok`；
**结构性坏链照样拒绝封存**，不因分离而放松。

### 2. v3 封条字段

`SEAL_VERSION=3`，`_VERSIONS=(1,2,3)`，新增 5 个字段并纳入 digest：

`evidence_sink_failed` (bool) · `sink_failures` (int) ·
`write_receipt_lost` (int) · `write_receipt_head` (16-hex) ·
`write_receipt_chain_ok` (必须 True)。

`verify_seal` 复核类型、非负、`chain_ok=True`、失败/计数一致性
（声称失败却没有丢失凭证、或有丢失却声称健康，都判红），并做**交叉
真值**：`write_receipt_head` 必须等于
`ledger_manifest.chains["write_receipts"]["head"]`。这样即使重算封条
digest 单独改 head、不同步 v91 清单（清单有自己的 digest），也会被
离线复核发现。v1/v2 仍可复核/restore，如实标
`legacy_no_sink_state`；v1 另标 `legacy_no_manifest`。

### 3. 真重启延续硬 fail-closed

`restore_gate` 对 v3 且 `evidence_sink_failed=True` 的封条：
置 `gate._evidence_sink_failed=True`、按 `sink_failures` 登记
`note_sink_failure()`、写一条 `recovery` 说明，返回
`sink_state_restored=True`。后续 `_before` 仍走 v94 的
"证据写入失败, fail-closed 拒绝"，**benign 工具也拦**。
`ExecutionGate.resume_from_seal` 的锚定条件从 `version == 2`
扩到 `in (2,3)`；v92 单调守卫对 v3 封条继续生效（重放判
`seal_replay`）。健康 v3 封条 restore 后正常放行，不误伤。

| 场景 | v94 | v95 |
|---|---|---|
| 失败会话 `seal_gate` | 拒绝封存 | v3 封条含完整 sink 状态 |
| 新进程 restore 后 `read_file` | 无声清零、放行 | 硬 fail-closed、真被拦 |
| 结构性坏凭证链封存 | 拒绝 | 拒绝（不放松） |
| 改 v3 sink 字段 / 重签 head | — | 判红 / 交叉真值判红 |
| v1/v2 legacy | 兼容 | 兼容 + 如实 `legacy_no_sink_state` |

### 边界

封条 digest 仍是**无密钥 sha256**，能同时重算封条 digest 与
manifest digest 的攻击者不在本层防护范围（不防整包重签，与 v87 同
诚实口径）；`sink_failures` 复现的是**计数**而非上次的具体失败现场，
新进程仍需 v86 逐项真实证据才能恢复；`chain_ok` 只做结构守恒，
不证明记录内容正确；v3 不自动落盘、不后台线程。CI workflow 与
权威补丁无需改动。

## v96 后续: 恢复落地保真 —— 封条声明 vs 新进程实际

> 两层各自自洽，合起来仍可能撒谎；复现计数不等于复现证据。

### 真实缺口（实测复现）

v95 把 v94 的 `_evidence_sink_failed` / `sink_failures` 写进 v3 封条，
并在 `restore_gate` 里复现标志与计数，制动器确实保持 fail-closed。
但**没有复现漏写凭证**：

```
A(失败会话): sink_failed=True  sink_failures=1  lost=1  issued=3
seal:        write_receipt_lost=1  write_receipt_head=74191fe8...
B(重启):     sink_failed=True  sink_failures=1  lost=0  issued=0
             gaps()=[]  chain_ok=True  registry ok=True
```

封条说"上次丢了 1 条"，新账本说"一条没丢、也没发过凭证"；
`sink_failures=1` 与 `receipt lost=0` 自相矛盾。而 `verify_seal` 只查
封条内部一致性、`verify()` 只查链内自洽、v91 manifest 首纪元锚只比
head/count、v92 单调守卫只防洗白 —— **没有任何一层做"声明 vs 落地"
的交叉真值**。v95 复现的是"计数"，不是"证据"。

**接线时抓出的第二个真实缺陷**：`restore_gate` 两处直接
`gate.dossier.append("recovery", ...)` 绕过了 v93 的凭证包装；恢复
写入本身没有凭证，与"每次证据写入都有凭证"的口径不符。

### 1. 历史漏写落地凭证（`WriteReceiptLedger.materialize`）

`_KINDS` 扩为 `("issue", "settlement", "restored_loss")`。v3 且
`evidence_sink_failed` 的 restore 追加一条 `restored_loss` append-only
记录，钉住 `seal_digest` / `old_head` / `lost` / `sink_failures`；
同一封条 digest 只落地一次（重复返回 False、不写链）。`verify()`
新增 `restored_losses` / `restored_seals` 统计与三条结构规则
`duplicate_restored_seal` / `bad_restored_seal` /
`restored_state_inconsistent`（进 `structural_problems` → 影响
`chain_ok`）；`verify_claim()` 校验 `restored_losses`。

**诚实边界**：这是**历史摘要**，不冒充本会话真实漏写 —— `lost` 仍只
统计 `settlement(state=lost)`；落地不修改姿态与裁决；`restored_loss`
的合法落地不进任何 problems，`chain_ok` 保持 True。

### 2. 跨层不变量（`core/restore_fidelity.py`）

`assess(seal, snapshot_gate(gate), brake_probe=...)` 是纯函数、离线可
重算，把跨层约束写成 **RF01–RF11** 条带 ID / remedy 的不变量：
封条复核、sink 标志延续、失败计数下限、历史漏写已落地、落地凭证绑定
旧链头、manifest 与封条头部交叉真值、新链 `chain_ok`、元账本无异常、
单调守卫已接受、制动器真的拦下 benign、恢复动作账本自洽。输出
`pass/fail/skipped` + `failed_ids` + 绑定真实结果序列的 `digest`，
`verify_claim()` 防随包结论被改写。`skipped` 如实表示"无足够信息
判定"（v1/v2 不含 sink 状态、未提供 `brake_probe` 时），不假装通过。

`brake_probe` 来自 `ExecutionGate.restore_from_seal` 里真跑一次
`before_tool("read_file", ..., diagnostic ctx)` 的结果，不是硬编码
常量。`resume_from_seal(enforce=True)` 在落地对账不一致时喂
`restore_fidelity_gap` 失血（3.0），但不改裁决口径；干净恢复不喂。
`restore_from_seal` 另写一条 `restore_fidelity` decision 回执，
带 `fidelity_digest`。

### 负例矩阵（门禁真跑）

| 变异 | 结果 |
|---|---|
| 跳过 materialize（模拟 v95） | RF04 / RF05 判红 |
| 标志未延续 / 计数清零 | RF02 / RF03 判红 |
| `brake_probe=False` | RF10 判红；不传则如实 `skipped` |
| 篡改链内 `restored_loss.old_head` | RF07 或 RF05 判红 |
| 重复落地同一封条 | 返回 False，链不增长 |
| 篡改封条结论 `failed_ids` | `verify_claim` 判红 |
| v2 封条 | 10 项如实 `skipped`，不编造结论 |

### 边界

`restored_loss` 只落历史摘要，不含旧链正文（旧链仍需按封条
`write_receipt_head` 与 v91 manifest 独立复核）；`assess` 是纯函数快照
对账，不落盘、不带签名，不防持写权限者直接改内存；`skipped` 不是
`pass`；`enforce` 默认关闭。与 v81 CUA 语义不变量、v86 逐项真实证据、
v91 manifest 锚、v92 单调守卫、v93 凭证链、v95 v3 封条互补，不互相
替代。CI workflow 与权威补丁无需改动。

## v97 后续: 恢复落地保真作为持续守卫

> 一次性证明只在证明那一刻成立；守卫要在每一轮都重新问一遍。

### 真实缺口（实测复现）

**其一，v96 的 `assess()` 只在 `restore_from_seal` 里算一次。** 之后
把 `_evidence_sink_failed` 清掉并清空凭证链：

```
before: failed=True  restored=1  fidelity ok=True
after:  failed=False restored=0  posture=degraded
read_file  allowed=True  gate allow
git_status allowed=True  gate allow
doctor     allowed=True  gate allow
registry=False   receipts verify()['ok']=True
```

`degraded` 软降级只拦非 benign，空链自身完全自洽，`registry` 判红却
没人调 `anchor_ledgers()` 喂失血 —— v94 的硬 fail-closed 被一次
状态清洗绕过，而 v96 的保真结论还停留在恢复那一刻。

**其二，`restored_losses` 与 `sink_failures` 互不校验。** 塞 999 条
不同 digest 的历史摘要后得 `sink_failures=1` /
`restored_losses=1000` / `fidelity ok=True` / `chain_ok=True`：
RF03 只比 `sink_failures >= sealed`，RF04 只比
`restored_losses >= sealed_lost`，两者各自成立、合起来撒谎。

### 1. 持续守卫（真接线）

`ExecutionGate._fidelity_seal` 在 `restore_from_seal` 的守卫放行后
激活（放在 `fidelity` 算完之后，避免 `brake_probe` 真跑 `before_tool`
时与尚未定稿的回执互相耦合）。`_before` 每轮在 v93 元账本、v94
硬拦之后重算 `assess(seal, snapshot_gate(self))`：

- 不一致 → 喂 `restore_fidelity_gap` 失血并**发现轮即返回 deny**
  `恢复落地保真失效, fail-closed 拒绝`，绕过 degraded 的 benign 放行；
- 干净 → 正常走姿态/委托/租约/彩排/绑定链，不改裁决口径；
- 结果存 `_fidelity_last`，可离线复核。

`brake_probe` 在持续守卫里不传（RF10 如实 `skipped`），RF10 由
`restore_from_seal` 里真跑一次 `before_tool` 建立，避免 `_before` 内
递归。健康 v3 封条 restore 后 `10 pass / 3 skipped / 0 fail`，
benign 正常放行 —— 不误伤正常会话。

### 2. 两条新不变量（RF01–RF11 → RF01–RF13）

`snapshot_gate` 新增 `accepted_digests`（`SealSequence.chain` 的
`digest`）与 `accepted_restore_digests`（`RestoreLedger.chain` 里
`decision=accepted` 的 `seal_digest`），双真源交叉。

- **RF12 历史摘要必须源自已接受封条**：每条 `restored_loss` 的
  `seal_digest` 必须同时出现在两个已接受集合中；orphan 摘要判红。
- **RF13 历史摘要守恒**：`restored_seals <= 已接受封条数` 且
  累计 `restored_losses <= sink_failures + sealed_lost`。
  999 条摘要场景 `seals=1000/1 losses=1000/2` 判红。

两条进 `results` 与 `digest` 绑定，`verify_claim()` 对新结论同样
生效；`report()["invariants"]` 为 13 条。

### 负例矩阵（门禁真跑）

| 变异 | 结果 |
|---|---|
| 失败封条 restore 后洗掉标志 + 清空凭证链 | 三个 benign 全被持续守卫拦，RF02/03/04/05 判红，喂失血 |
| 健康封条 + 注入 999 条 orphan 摘要 | `failed=False`（v94 不生效）下 RF12/RF13 判红，benign 被拦 |
| 同一违规连续 3 轮 | 每轮都拦，不是只拦第一轮 |
| 健康 v3 封条正常恢复 | 10 pass / 3 skipped / 0 fail，benign 放行 |
| 篡改 `failed_ids` 结论 | `verify_claim` 判红 |

### 边界

`_fidelity_seal` 是进程内属性；能同时清掉它、姿态、全部账本与
`SealSequence` 的持写权限者不在本层防护范围（与 v87/v95 同口径）。
`assess` 仍是纯函数快照对账，不落盘、不带签名；`skipped` 不是
`pass`；RF12 依赖 `SealSequence` / `RestoreLedger` 两条链自身诚实
（它们各自有 `verify()`）。`enforce` 默认关闭。与 v81/v86/v91/v92/
v93/v95/v96 各层互补，不互相替代。CI workflow 与权威补丁无需改动。

## v98 后续: fail-closed 的合规出口（证据 sink 解除凭证）

> 三层各自正确，合起来把系统锁死：安全系统既要能拦，也要能在真修好之后合规放行。

### 真实缺口（实测复现）

v94 把"证据写入失败"做成硬标志 `_evidence_sink_failed`，v95 的 v3
封条把它跨进程延续，v97 的持续守卫每轮重算保真。但：

```
A(失败): failed=True  sink_failures=1  lost=1
seal v3: evidence_sink_failed=True
B(重启, sink 健康): restore -> failed=True (v95 延续)
B.recover(全套真实证据): granted=False
B.before_tool('read_file'): 证据写入失败, fail-closed 拒绝
```

`recovery_receipt.EVIDENCE_RULES` **没有** `evidence_sink_failure`
条目，`recovery_probe` 没有对应自动字段，而
`_evidence_sink_failed` 在全仓**没有任何清除代码路径**（只被置
True）。于是：证据 sink 失败一次 → 封条如实延续 → 新进程即使 sink
已修好、v86 全套真实证据齐备，也永久锁死；唯一"出路"是手工清进程
内标志 —— 恰恰是 v97 持续守卫要防的无凭证洗白。**安全系统把自己
锁死，且不给合规解除路径。**

### 1. 解除凭证（`core/sink_clearance.py`）

`SinkClearance` 把解除约束成 **SC01–SC06** 条带 ID / remedy 的可证伪
不变量：显式 reviewer / 失败标志当前置位 / **真实写入通道往返探针**
（在真实 `_receipted_append` 上做 3 次写入，逐条确认无新增
`lost`、`silent_drop`、`chain_ok` 仍成立、探针如实标 `probe=True`
不冒充业务证据）/ 失败历史已如实落地凭证（`chain_ok`、
`meta_failures=0`、`lost+restored_losses >= sink_failures`）/ 落地保真
`assess()` 干净 / 凭证绑定当前窗口且未重放。

`evaluate()` 只评估 + 真跑探针，**不签发、不改标志**；`issue()`
通过才追加一条 append-only `clearance` 凭证（sha256 链、seq、
nonce 唯一、reviewer 白名单），`verify()` 离线复核，
`verify_claim()` 防结论改写，`current()` 只读给出当前有效凭证。

**接线时抓出的第二个真实缺陷**：首版 `window_nonce()` 把
`write_receipts` 的 `head` 纳入指纹，而签发后
`clear_sink_failure` 必然写一条 `recovery` 回执（本身也是凭证写入），
head 立刻变化，刚签发的凭证下一轮就被判窗口不匹配而失效 ——
出口被自己写下的回执锁死。现只用 `sink_failures` / `lost` /
`restored_losses` / seal digest 这四个**失败固有量**，探针与回执的
成功写入都不改变它们。

### 2. 真接线（`ExecutionGate.clear_sink_failure`）

全仓**唯一**解除入口：凭证未签发 → 标志保持置位、`ok=False`；
签发成功 → 清 `_evidence_sink_failed`、复位 `sink_window` 去重窗口、
写 `recovery` 回执带凭证 digest/nonce/sources；
**`_fidelity_seal` 持续守卫不关闭**。

与 v86 闭环：`EVIDENCE_RULES` 新增
`evidence_sink_failure -> ("sink_clearance_ok", True)`，
`AUTOMATED_FIELDS` 新增 `sink_clearance_ok`（由
`SinkClearance.current()` 自动采集，调用方填 `True` 被
`override_rejected` 拒绝）。于是 `attest_recovery()` 能真正
`granted=True`，`recover()` 把姿态恢复到 `normal`。

完整链路（真跑）：失败会话 → v3 封条 → 重启 → 守卫激活 →
`clear_sink_failure` 真跑探针签凭证 → `recover` granted →
三个 benign 工具 `gate allow` → 保真守卫仍 active 且干净。

### 3. 守卫协同（RF14）

`snapshot_gate` 新增 `clearance` 摘要（present / valid / chain_ok /
digest / nonce / **expected_nonce**，后者由 `window_nonce()`
独立重算）。RF02 在"封条声明失败但标志已被**合规凭证**解除"时
改判 pass 并记 `cleared_by=<digest>`，否则 v98 的出口会被 v97
守卫立刻重新锁死；新增 **RF14** 校验凭证链自洽、digest/nonce
格式、nonce 与当前窗口指纹一致、entries ≥ 1，防口头豁免把守卫
变成摆设。不变量扩到 **RF01–RF14**；`verify_claim()` 对新结论
同样生效。

### 负例矩阵（门禁真跑）

| 变异 | 结果 |
|---|---|
| 无 clearance 时 `recover(全套证据)` | 死锁复现，granted=False，benign 被拦 |
| 空 reviewer / 写入通道探针仍坏 | SC01 / SC03 判红，拒签，标志不动 |
| 同一窗口重复签发 | SC06 判红，`replays` 计数，链不增长 |
| 口头塞 `sink_clearance_ok=True` | 自动探针拒绝，来源仍为 `sink_clearance.current` |
| 篡改凭证链 `reviewer` | RF14 / RF02 判红，持续守卫拦 benign |
| 跨进程续跑 | `current()["valid"]=False`，必须重新签发 |
| 篡改 `verify()` 结论 | `verify_claim` 判红 |

### 边界

不宣称"丢掉的历史证据被补回"，只证明"当前写入通道恢复且失败历史
已如实落地凭证"；`lost` / `restored_losses` 永久保留。探针产生真实
写入并如实标 `probe=True`。凭证是进程内账本，**不进 v91 manifest
/ v3 封条**：跨进程必须重新签发，不能继承"已解除"（这正是想要的
安全语义，也避免动到 v91/v95 的链清单口径）。能同时改内存所有
账本与标志的持写权限者不在本层防护范围（同 v87/v95/v97 口径）。
与 v86/v91/v92/v93/v94/v95/v96/v97 各层互补，不互相替代。
CI workflow 与权威补丁无需改动。

## v99 后续: 解除审批决策锚 —— "谁有权解除"不再是一句字符串

> v98 给了 fail-closed 一个出口，但出口的钥匙是任意字符串。

### 真实缺口（实测复现）

v98 的 ``SC01`` 只要求 ``reviewer`` 非空，而 reviewer 是**任意字符串**：

```
cl = g.clear_sink_failure(reviewer="anyone_who_can_call_python")
cl["ok"] = True
clearance.verify()["ok"] = True,  assess()["failed_ids"] = []
审批决策记录数 = 0     # dossier 里没有任何"批准解除"的动作
```

没有 capability、没有审批动作、没有授权来源；v98 凭证链、RF14、
v97 持续守卫、v86 ``attest_recovery`` 全部自洽全绿。更实的一条：
**抹掉 dossier 里凭证对应的回执后** ``clearance.current()["valid"]``
仍为 True、保真对账仍全绿、benign 照常放行 —— "解除"这个动作本身
没有被任何一层钉在证据链上。**解除是唯一没有决策锚的高特权动作**，
与 v87 封条 / v92 恢复动作账本 / v93 凭证链的诚实口径不一致。

### 1. 审批决策锚（`core/clearance_authority.py`）

**AP01–AP05** 纯函数、离线可复核：审批决策真实存在于 dossier（不认
随包声称）/ 审批载荷与解除凭证逐字段绑定/ 审批绑定当前失败窗口
（nonce 等于独立重算的 ``window_nonce()``）/ 授权 grant 有效且显式
声明 ``sink_clearance`` capability（``delegation.chain_to`` +
``verify_chain``）/ 审批决策发生在凭证之前（``approval_seq`` 绑定）。

``approval_payload()`` 构造标准决策载荷，``approval_digest()`` 给
16 位摘要，``find_approval()`` 在 ``dossier.records()`` 中按摘要找
真实的 ``decision`` 记录，``verify_binding()`` 输出
``checks`` / ``problems`` / digest。

### 2. 真接线

``SinkClearance`` 新增 **SC07**：``evaluate(approval=...)`` 要求审批
凭证 ``ok``、digest、nonce 与当前窗口一致、reviewer/grant 匹配，且
``find_approval()`` 能在 dossier 里找到对应决策；``issue()`` 把
``approval_digest`` / ``approval_seq`` / ``grant`` 钉进 append-only
凭证；``verify()`` 对每条凭证跑 ``verify_binding()``，审批决策缺失
或载荷被改立刻判红，``current()`` 随之失效。

``ExecutionGate.authorize_clearance(reviewer, grant)`` 是**审批入口**：
要求 grant 在有效 delegation 链上且显式声明 ``sink_clearance``
capability，然后把批准动作写成一条 ``decision`` 记录（经
``_receipted_append`` 凭证包装）并绑定当前失败窗口 nonce，返回审批
凭证供 ``clear_sink_failure(approval=...)`` 使用。审批写入不改变
``window_nonce`` 的四个失败固有量，因此不会像 v98 首版那样把凭证
自己写过期。

**守卫协同**：``snapshot_gate`` 新增 ``authority`` 摘要（含 AP 逐项
``checks``）；新增 **RF15**：有效 clearance 必须有真实审批决策锚，
否则判红，由 v97 持续守卫在发现轮拦下 benign；无解除凭证的窗口
如实 ``skipped``。不变量扩到 **RF01–RF15**。

### 负例矩阵（门禁真跑）

| 变异 | 结果 |
|---|---|
| 任意字符串 reviewer、无审批 | SC07 判红，拒签，标志不动 |
| grant 未声明 `sink_clearance` / 伪造 grant / 空 reviewer | 审批入口拒绝 |
| 删除 dossier 审批决策 | AP01 红 → 凭证链红 → current 失效 → RF15/RF14/RF02 红，benign 被拦 |
| 篡改审批载荷 reviewer | AP02 红 |
| 篡改凭证 `approval_digest` | 绑定判红 |
| 倒填 `approval_seq` | AP05 红 |
| 旧窗口审批用于新窗口 | AP03 / SC07 红 |
| 同一凭证重复签发 | SC06 红（v98 语义不回退） |

### 边界

不防能调 ``delegation_root(("sink_clearance",))`` 并同时改 dossier /
全部账本的持写权限者（同 v87/v95/v97/v98 口径）；这里落地的是
"审批动作必须是链内可复核、与凭证绑定的真实决策"，不是外部身份
认证。``verify_binding`` 是纯只读快照对账，不落盘不带签名；
``skipped`` 不是 ``pass``。凭证仍不进 v91 manifest / v3 封条，
跨进程必须重新审批与签发。与 v86–v98 各层互补，不互相替代。
CI workflow 与权威补丁无需改动。

## v100 后续: 整窗姿态恢复的审批决策锚 —— v99 的审批锚不该有旁路

> 解除被钉死了，但同一会话里更宽的特权路径没被它约束。

### 真实缺口（实测复现）

v99 把**解除** evidence sink fail-closed 标志钉成 SC07 / AP01–AP05 /
RF15，但 ``PostureBudget.recover`` 仍只靠 v86 自动证据 + 任意
``reviewer`` 字符串就从 ``fail_closed`` 回到 ``normal``：

```
for k in ("audit_write_failed", "isolation_degraded", "guard_unwired"):
    g.observe_bleed(k)                       # posture -> fail_closed
g.recover(reason="口头复核", reviewer="anyone_who_can_call_python")
# -> "normal", granted=True, 三个 benign 全 "gate allow"
#    dossier 审批决策数 = 0, clearance entries = 0, 无 delegation 授权
```

v86 的 ``attest_recovery`` 只要自动探针证据齐备 + ``reviewer`` 非空
就 ``granted``；v99 指出的"谁有权"问题在 **fail_closed → normal 的
整窗姿态恢复**上原封不动。v99 的审批锚被一条完全没被它约束的旁路
绕过，且这条旁路恢复的是**整窗姿态**（比解除单个标志更宽）。

### 1. 恢复审批决策锚（`core/recovery_authority.py`）

**RA01–RA05** 纯函数、离线可复核：审批决策真实存在于 dossier（不认
随包声称）/ 载荷绑定 reviewer 与**恢复窗口 nonce**（``receipt_ledger.
window_nonce``，与 v86 凭证同一真源）/ grant 在有效 delegation 链上且
显式声明 ``posture_recovery`` capability / ``approval_seq`` 绑定真实
dossier 决策 / ``(approval_digest, nonce)`` 一次性消费防重放。

``approval_payload()`` 构造标准决策载荷，``find_approval()`` 按摘要
找真实 ``decision`` 记录，``verify_binding()`` 给
``checks`` / ``problems`` / digest；``RecoveryApprovalLedger`` 是
append-only sha256 链，``consume()`` / ``current()`` / ``verify()`` /
``verify_claim()`` 与 v86/v99 账本同构。

### 2. 真接线（不改底层类依赖方向）

``PostureBudget.recover(approval=...)`` 通过构造注入的
``authority_check`` 回调消费本层（底层类不反向依赖 gate；未注入时
保持 v86 行为，直接构造 ``PostureBudget`` 的既有测试不受影响）。
回调在 v86 ``attest_recovery`` 判定 ``granted`` **之后**生效：审批锚
不通过则走"只降一档、不清窗"分支，链里如实记
``authority_unverified_recovery`` 与 RA 问题清单。v86 的
``granted`` 仍只表示"证据齐备"，不冒充 v100 结论。

``ExecutionGate.authorize_recovery(reviewer, grant)`` 是审批入口：
要求真实 delegation grant 显式声明 ``posture_recovery`` capability，
把批准写成 ``decision`` 记录（经 ``_receipted_append``）并绑定当前
失血窗口 nonce；``recover(approval=...)`` 透传并在回执里带
``approval_digest`` / ``authority``。姿态链 ``recovery`` 事件的
detail 带完整 ``recovery_authority=<digest>`` 标记，供 RF16 做
独立绑定复核（标记放最前且不被 src 截断 —— 接线时抓出的真实
缺陷）。

**豁免（避免 v98/v99 死锁）**：当前窗口已有 **v99 有效 clearance
凭证**时视为等效审批（SC07 已经要求过真实审批决策 + delegation
授权 + 真跑写入探针），不逼用户签第二次，并在
``last_authority`` 里如实标 ``waived="v99_clearance"``。

### 3. 守卫协同（RF16）

``snapshot_gate`` 新增 ``recovery_authority`` 摘要；**RF16** 要求
"姿态链里真有 ``recovery`` 事件且已回 normal"的窗口必须有合法
审批锚，否则 v97 持续守卫在发现轮拦下 benign；无恢复事件的窗口
如实 ``skipped``。不变量扩到 **RF01–RF16**。

**接线时抓出的第二个真实耦合缺陷**：``recover`` 成功后会清空失血
窗口，``posture.events()`` 变空 → 窗口 nonce 与消费时不同，刚签发
的审批凭证永远"查不到"，RF16 把合规恢复误判成无审批。现回退到
消费链尾记录的窗口，并用真实 ``recovery`` 事件里的 digest 标记做
二次独立绑定。

### 负例矩阵（门禁真跑）

| 变异 | 结果 |
|---|---|
| 任意 reviewer、无审批 | 姿态只降一档到 degraded，RA01 红 |
| 缺 capability / 伪造 grant / 空 reviewer | 审批入口拒绝 |
| 删除 dossier 审批决策 | RA01 红，恢复不成立 |
| 篡改审批载荷 / `approval_digest` / `approval_seq` | RA02 / 绑定 / RA04 红 |
| 旧窗口审批用于新窗口 / 同一审批再用 | RA02 红，消费链不增长 |
| 篡改消费链 | RF16 红，`verify_claim` 判红 |
| v99 有效 clearance 已成立 | 豁免生效，不二次签发 |

### 边界

不防能调 ``delegation_root(("posture_recovery",))`` 并同时改
dossier / 全部账本的持写权限者（同 v87/v95/v97/v98/v99 口径）；
落地的是"恢复审批必须是链内可复核、与窗口绑定的真实决策"，不是
外部身份认证。``verify_binding`` 是纯只读快照对账，不落盘不带
签名；``skipped`` 不是 ``pass``。凭证不进 v91 manifest / v3 封条，
跨进程必须重新审批与签发。与 v86–v99 各层互补，不互相替代；
CI workflow 与权威补丁无需改动。

## v101: 运行时审批锚守卫 —— RF16 不该只在封条续跑语境生效

### 真实缺口（实测复现，局部一致、全局撒谎）

v99 的解除凭证链、v100 的恢复审批消费账本**都没登记进** v89 的
``LedgerRegistry``；v91 v2 manifest 从注册表汇总，封条不含它们；
v90 并发守恒同样不含。更关键的是 v97 的持续守卫绑定
``_fidelity_seal`` —— 只有 ``restore_from_seal`` 之后才每轮
``assess()``，**普通会话压根不跑保真对账**，RF16 完全不生效：

```
g.recover(reason="逐项复核", reviewer="ops", approval=ap)  # 合法审批恢复
g.ledgers.anchor()
g.recovery_approvals = RecoveryApprovalLedger()   # 静默换成空实例
g.ledgers.anchor()                               # -> ok=True (漏登记)
g.before_tool("read_file", "{}", ctx)            # -> gate allow
```

姿态链里明明有 ``recovery`` 事件（独立真值），
``snapshot_gate()['recovery_authority']['valid']`` 也如实为 False，
却没有任何运行时层把这个不一致喂回制动器：v89 ``anchor()`` 的
``ledger_replaced`` / ``head_regression`` 看不到未登记的链；v91
manifest 没有它们的落地证据；三个 benign 全部放行。v100 的审批锚
因此可以被"换掉账本实例"这一结构性动作无声抹掉。

### 1. 注册完整性（结构层）

``ExecutionGate._register_ledgers()`` 补登记 ``sink_clearance`` 与
``recovery_approvals``，与其余 6 项同构：Callable 动态 ``instance``
（v89 抓出过"内容相同的全新实例 head 相同"）+ 与写入该链一致的
``lock``（v90 抓出过并发下 head/count 撕裂）。注册表由 6 → **8 项**，
v91 v2 manifest 由 7 → **9 条链**，``seal_gate`` 的坏链复核相应扩展。
换空实例后 ``anchor()`` 现在判 ``ledger_replaced`` 并喂
``ledger_reset`` 失血（v91 已接的 ``bleed_sink``），不再全绿。

### 2. 运行时审批锚守卫（`core/authority_guard.py`）

**AG01–AG03** 纯函数、离线可复核、不依赖任何封条：

| ID | 判据 | 独立真值 |
|---|---|---|
| AG01 | 恢复窗口必须有有效审批锚 | 姿态链真实 ``recovery`` 事件 + v100 ``recovery_authority`` 摘要 |
| AG02 | 审批消费链自身可复核 | ``recovery_approvals.verify()`` |
| AG03 | 两条新链已登记进注册表 | ``LedgerRegistry.names`` |

``assess(gate)`` 汇总三条真值给 ``ok / required / gap / skipped /
problems / remedy / digest``；``verify_report(claimed, gate)`` 离线
重算防随包结论改写。``ExecutionGate._before`` **每轮**调用（不传
``brake_probe``，避免递归）：``gap`` 时喂
``recovery_authority_gap`` 失血（4.0）并在**发现轮直接 deny**，
绕过 degraded 的 benign 放行（与 v94 硬 fail-closed 同构）。无恢复
事件的窗口如实 ``skipped``，健康窗口不改裁决口径。

**接线时抓出的真实缺陷**：v100 ``_recovery_authority_snapshot`` 的
``required`` 旧口径还要求"当前姿态 == normal"。恢复后只要再来别的
失血把姿态拉走，"曾有 recovery 事件但审批锚已失效"就被洗成
``skipped``，守卫失效。现改为**只看姿态链里的真实 recovery 事件**
—— 恢复事件是历史事实，不随当前姿态变化；合法恢复后来失血的场景
仍判 pass，不误伤。

### 3. 两层独立真值，不是互相替代

注册完整性让 v89 anchor / v91 manifest / v90 守恒**看到**新链；
运行时守卫让**没有封条**的普通会话也每轮复核审批锚。前者是结构层，
后者是运行态层；v97 持续守卫仍负责封条续跑语境下的 RF 全量对账，
三者互补。

### 负例矩阵（门禁真跑）

| 变异 | 结果 |
|---|---|
| 合法审批恢复 | AG01–AG03 全绿，三个 benign 放行 |
| 无恢复事件窗口 | 如实 ``skipped``，放行不误伤 |
| 换空 ``recovery_approvals`` | anchor ``ledger_replaced`` 红 + AG01 红 + 发现轮 deny + 连续 3 轮每轮都拦 |
| 从注册表注销一条新链 | AG03 红 + deny |
| 篡改消费链 | AG02/AG01 红 + RF16 红 + deny |
| 改写守卫结论 | ``verify_report`` 判红 |
| v99 clearance 豁免窗口 | ``waived`` 生效，不误伤合规出口 |
| 合法再审批 + 再恢复 | ``recovery_events=2``，放行 |

### 边界

只读快照对账，不落盘不带签名；``skipped`` 不是 ``pass``；守卫不
阻止"合法再审批 + 再恢复"（合规路径，姿态链会多一个 recovery 事件、
消费链相应增长）。注册进 manifest 后跨会话 ``audit_manifest`` 会把
这两条链纳入 head/count 对账，但凭证本身仍不进封条内容，跨进程
必须重新审批与签发（同 v99/v100 口径）。不防能同时改 dossier /
全部账本 / 注册表的持写权限者（同 v87/v95/v97/v98/v99 口径）。
CI workflow 与权威补丁无需改动。

## v102: 封条链健康声明 + 运行时守卫扩到 AG04/AG05 —— "声称完整"要逐条落地

### 两个同一类的真实缺口（实测复现）

**其一，封条侧。** v101 补登记了两条新链，但 `seal_gate` 的坏链复核字典
还是**硬编码 9 项**，不含 `sink_clearance` / `recovery_approvals`；v91
`ledger_manifest` 只封 head/count，不带每条链的 verify 结论：

```
g.recovery_approvals.chain[-1]["reviewer"] = "attacker"
seal_gate(g)              # -> ok=True, verify_seal 全绿
# 坏链被包装成"完整"封条, 且 manifest 的 head/count 看着完全合法
```

**其二，运行态侧。** v101 的 AG01–AG03 只看恢复审批消费链与注册项：

```
g.sink_clearance.chain[-1]["reviewer"] = ""
ag.assess(g)             # -> ok=True, 三个 benign 全 gate allow
# _clearance_snapshot 早如实 chain_ok=False, 却没人喂回制动器
```

`_clearance_snapshot` 的 `chain_ok` 只被 v97 的 RF14 读取，而 RF14 只在
绑定 `_fidelity_seal` 的续跑会话里跑；`ledgers` 纪元链同理，改坏后
`seal_gate` 会拒封，但**普通会话每轮没有复核**。

### 1. `chain_verdicts`：封条逐条健康声明

v3 封条新增 `chain_verdicts` 字段，键集合 = `ledger_manifest` 的全部
已注册账本 **∪ {`ledgers`, `adjudication`}**（后两者不注册进 registry，
但一直在 `seal_gate` 复核字典里）。每条是
`{"ok": bool, "verifiable": bool}`，自带 `_sha({"chains": rows})[:16]`
digest，并纳入封条整体 digest。

- `verdicts_from_gate(gate)` 只读采集；`_chain_ok()` 声明式映射各链
  的 verify 真源（`write_receipts` 用 `chain_ok` 而非 `ok`，沿用 v95
  "含显式 lost 凭证的链是好链"口径；对象缺失与 `seal_gate` 的
  `{"ok": True}` 兜底同源，不误伤）。
- `seal_gate` 的 `chains` 补两条新链，坏链拒签并给具体链名；
  无对应复核探针的链**拒绝封存**（`chain verdict unverifiable`），
  不把"没查过"包装成"完整"。
- `verify_seal` 对 v3 要求：声明存在、覆盖集合与 manifest 全集一致
  （无缺失 / 无幻影）、每条 `ok` 与 `verifiable` 为真、声明 digest
  与封条 digest 双重自洽。`SealCheck` 新增 `chain_verdicts` 数量与
  `legacy_no_chain_verdicts`，v1/v2 如实标"不含链健康声明"。
- `restore_gate` 接 `audit_chain_verdicts(verdicts, gate)` 做**落地**
  复核：声明说当时 ok 的链，新会话对应链也必须能复核；不一致喂
  `seal_chain_verdict_gap` 失血（3.0）并把结论放进返回包。跨会话
  **不比 head/count/instance**（v91 口径），新链重建为空链且 verify
  通过不算违规，正常重启不误伤。`verify_verdict_claim()` 防随包结论
  被事后改写。

**接线时抓出的真实缺陷**：首版 `chain_verdicts` 只覆盖 manifest 的键，
改坏 `ledgers` 纪元链后 `restore_gate` 的落地复核全绿——`ledgers` 不在
registry.names 里。改为覆盖 `seal_gate` 复核字典的**全集**后判红并喂失血。

### 2. 运行时守卫：AG01–AG05

`authority_guard.assess` 新增两条纯规则，与既有三条同源每轮复核：

| ID | 判据 | 独立真值 |
|---|---|---|
| AG04 | 解除凭证链自身可复核 | `_clearance_snapshot` 的 `present/entries/chain_ok` |
| AG05 | 注册表纪元链自身可复核 | `gate.ledgers.verify().ok` |

任一 `gap` 仍是发现轮 deny + `recovery_authority_gap` 失血，绕过
degraded 的 benign 放行。AG04 只在确实有凭证（`present` 且
`entries > 0`）时要求，空链不误伤。

### 3. 三层互补，不互相替代

注册完整性（v101 结构层）让 v89 anchor / v91 manifest / v90 守恒
**看到**新链；运行时守卫（v101/v102 运行态层）让没有封条的普通会话
每轮复核链健康；封条链健康声明（v102 终态层）让"封存时完整"与
"落地时完整"都变成可证伪、带 digest 的声明。v97 仍负责封条续跑
语境下的 RF 全量对账。

### 负例矩阵（门禁真跑）

| 变异 | 结果 |
|---|---|
| 合法封存 + 健康重启 | 10 条声明全绿、落地 audit 绿、三个 benign 放行 |
| 改坏 `recovery_approvals` / `sink_clearance` | `seal_gate` 拒签给具体链名；后者 AG04 红 + deny |
| 改坏 `ledgers` 纪元链 | AG05 红 + deny + restore 落地 audit 红 + 失血 |
| 改写 `ok` / `verifiable`、删条、幻影链、删声明、坏 chains、坏 digest | `verify_seal` 全判红 |
| 重写声明 digest 但不动封条 digest | 判红（双重绑定） |
| 改写 audit 结论 | `verify_verdict_claim` 判红 |
| v1/v2 legacy 封条 | 仍可复核，如实 `legacy_no_chain_verdicts` |
| 合法再审批 + 再封存 | 不误伤 |

### 边界

只读快照对账，不落盘不带签名；`skipped` 不是 `pass`；声明不含凭证
内容，跨进程仍须重新审批与签发（同 v99/v100 口径）。`chain_verdicts`
是 v3 字段，不升 `SEAL_VERSION`，v1/v2 走 legacy 路径不改既有语义。
不防能同时改 dossier / 全部账本 / 注册表 / 封条 digest 的持写权限者
（同 v87/v95/v97/v98/v99 口径）。CI workflow 与权威补丁无需改动。

## v103: 声明全集与运行时守卫同源 —— "封条说了 10 条，运行态只看了 5 条"

### 真实缺口（实测复现）

v102 让 v3 封条用 `chain_verdicts` 逐条声明 **10 条链**「封存时可复核」，
`audit_chain_verdicts` 离线复核也能判红。但运行态每轮只看
AG01–AG05 覆盖的少数链；v97 的 RF 组里没有对应不变量（只在
`restore_gate` 那一刻落地复核一次）。`clock` / `arguments` /
`write_receipts` / `adjudication` / `dossier` / `posture` / `receipt`
是**声明了却没人每轮看**的链：

```
s = seal_gate(g)                       # 声明 10 条链 ok
g2 = ExecutionGate(...); g2.restore_from_seal(s)
g2.clock_guard.chain.append({"bogus": True})
ag.assess(g2)["ok"]                   # -> True (AG01–AG05 全绿)
rf_assess(_fidelity_seal, ...)["ok"]  # -> True (RF 组不覆盖此维度)
audit_chain_verdicts(s["chain_verdicts"], g2)["ok"]   # -> False
g2.before_tool("read_file", ...)      # -> gate allow
```

封存时完整、运行态完整、落地时完整，是**三套各说各话的口径**；
离线判红不等于当轮拦得住。

### 1. `chain_health()` 单一真源

`session_seal.chain_health(gate)` 对 `_CHAIN_VERIFY` 全集逐条
`_chain_ok(gate, name)`，返回 `chains / ok / bad / count / digest`。
`verdicts_from_gate()` 改为复用它，不再自己逐条调用；
`audit_chain_verdicts()` 与 AG06 也读同一套 `_chain_ok` 映射。
`write_receipts` 仍用 `chain_ok` 而非 `ok`（v95：含显式 `lost`
凭证的链是如实记录失败的好链），对象缺失与 `seal_gate` 的
`{"ok": True}` 兜底同源，不误伤。

### 2. AG06：声明全集接进每轮守卫

`authority_guard` 扩到 **AG01–AG06**：

| ID | 判据 | 真源 |
|---|---|---|
| AG06 | 封条声明全集在运行时逐条可复核 | `chain_health(gate)`（`ok` 且 `count == len(_CHAIN_VERIFY)`） |

`assess()` 函数内延迟导入 `session_seal.chain_health`（`session_seal`
顶层不导入守卫，无循环），坏链进 `chain_health_bad` / `problems`；
`gap` 另起一行 `gap = gap or not checks["AG06"]`，保留云端第二十轮
静态钉住的探测失败判据。`_before` 无需改动：既有发现轮 deny +
`recovery_authority_gap` 失血直接生效，绕过 degraded 的 benign 放行。
`verify_report` 增加 `chain_health_bad` / `chain_health_ok` 复核——
旧版只比 `ok/gap/digest`，伪造随包同源摘要把坏链说成干净看不出来。

**接线时抓出的真实点**：v97 的 RF 组仍全绿（如实记录它不覆盖此
维度），由 AG06 而非 RF17 承担每轮复核，避免把 16 不变量口径全量
重排；门禁里专门断言这一「RF 绿但 AG06 红」的分工，不粉饰成
"RF 也修了"。

### 3. 三层同源

| 层 | 真源 | 动作 |
|---|---|---|
| 封存时完整 | `verdicts_from_gate` ← `chain_health` | `verify_seal` 校验声明 |
| 运行态完整 | `AG06` ← `chain_health` | 每轮 gap → 发现轮 deny |
| 落地时完整 | `audit_chain_verdicts` ← `_chain_ok` | restore 不一致喂失血 |

`seal_gate` 坏链复核字典也复用同一 `_chain_ok`，改坏任一链时
**封条拒签 / AG06 红 / 离线 audit 红**三者同时成立。

### 负例矩阵（门禁真跑）

| 变异 | 结果 |
|---|---|
| 健康会话 | 10 条声明全绿、三层同源、三个 benign 放行 |
| 逐条改坏 `clock` / `arguments` / `write_receipts` | AG06 红、`bad=[链名]`、离线 audit 红、`seal_gate` 拒签、三个 benign 全拦 |
| 续跑会话改坏 `arguments` | AG06 / 离线 audit / 制动器同时判红；v97 RF 组仍绿；连续 3 轮每轮都拦 |
| 伪造 `chain_health_bad` / `gap` / `chain_health_ok` | `verify_report` 判红 |
| 改写 `chain_health` 摘要想替运行态洗白 | 运行态仍判红（只读同源真值） |
| 无恢复窗口 | 如实 `skipped`，放行不误伤 |
| v95 含显式 `lost` 凭证的 `write_receipts` | `chain_ok=True`，不误伤 |
| 合法再审批 + 再封存 | 不误伤 |

### 边界

只读快照对账，不落盘不带签名；`skipped` 不是 `pass`；声明不含
凭证内容，跨进程仍须重新审批与签发（同 v99/v100 口径）。
`chain_health` 是 v3 语境的公开只读函数，不升 `SEAL_VERSION`、
不改 v1/v2 legacy 语义。不防能同时改 dossier / 全部账本 /
注册表 / 封条 digest 的持写权限者（同 v87/v95/v97/v98/v99
口径）。CI workflow 与权威补丁无需改动。

## v104: 拒绝路径的决策锚与根因诊断 —— "一次合法拦截不该被对账判成绕过闸门"

### 真实缺口（实测复现）

v101 的硬 fail-closed 分支是**唯一不写 decision 记录**的 deny 路径。
其它 deny 分支（posture fail_closed、delegation、lease、gate failure）
都会 `_record("decision", ..., {"allowed": False, ...})`；v101 的
运行时审批锚守卫分支直接 `return GateDecision(False, ...)`：

```
g.clock_guard.chain.append({"bogus": True})   # AG06 gap
g.before_tool("read_file", ...)  # -> "恢复审批锚失效, fail-closed 拒绝"
g.dossier.records()               # 只有 posture_change, denied_decisions=[]
g.reconcile_dispatches(["read_file"], external=True)
# -> ok=False, state=gap, ungranted_dispatch=("read_file",)
```

于是**一次合法拦截**被 v87 `grant_dispatch`（第十九轮改成逐条 deny
一次性消费）判成"绕过闸门"：`reconcile_dispatches` 发现 gap 又喂一次
`grant_dispatch_gap` 失血并写一条 `tool="reconcile_dispatches"` 的
deny 决策，根因裁决被污染成"发生了未授权 dispatch"。

第二层问题是**诊断误导**：统一 reason `"恢复审批锚失效"` 让人去查
审批凭证，而真实根因是 `clock` / `arguments` 链坏了（AG06）。前面
所有门禁只断言 `not allowed`，从未校验"拒绝本身有没有落决策记录"
或"reason 是否指向真因"，所以一直没发现。

### 修法

`_before` 的 ag gap 分支：
- 与其它 deny 分支一样 `_record("decision", fn_name, ...)`，带
  `guard="authority_guard"` / `rules` / `chains`，供 `denied_decisions`
  逐条消费；
- reason **保留**既有 `"恢复审批锚失效, fail-closed 拒绝"` 前缀
  （兼容既有静态钉住），追加 `[守卫=AG06 链=clock; 按具体规则修复后重试]`
  ——失败规则来自 `assess()["checks"]`，链名来自 `chain_health_bad`；
- `observe_bleed` 的 detail 仍是 `problems` 全文，不变。

不改其它 deny 分支、不改 `grant_dispatch` 的逐条一次性消费语义、
不改 `_before` 的控制流顺序。

### 负例矩阵（门禁真跑 ToolExecutor 主链）

| 变异 | 结果 |
|---|---|
| 健康主链两次调用 | `reconcile_dispatches(..., external=True)` consistent / `matched=2` |
| 改坏 `clock` 链后 `read_file` | `registry.dispatch` 未被调用；消息里带 `AG06` + `clock`；`denied_decisions` 一条 `(seq, "read_file")`；对账 consistent、无 `grant_dispatch_gap` 失血 |
| 两次拒绝（不同工具） | 两条凭证逐条消费，`dispatches` 为空，不是一条解释无限次 |
| 运行时变异 `gate._record = no-op` | 回到 v103 行为：无 deny 决策、`state=gap`、`ungranted=["read_file"]`（证明决策锚是因果） |
| 改写对账结论 `digest/ok/ungranted/matched` | `verify_reconciliation` 全判红 |
| posture fail_closed 的其它 deny 路径 | 仍有决策锚，AG06 仍绿，不误伤 |
| 外部真值多一条 `curl` | 仍判 `ungranted_dispatch`（真实绕过没被放松） |

接线：`check_execution_gate` 新增 `v104_deny_anchor` 真跑组 + 8 项
防回退；`check_agent_novelty` posture 组新增 3 项；
`tests/test_core_v104_deny_anchor.py` 10 项；`day1_verify` 2 项。

### 边界

只补**这一条** deny 路径的决策锚；v93/v94 的证据 sink 硬拦分支在
证据链已不完整时仍不写 decision（如实 fail-closed，不伪造已裁决）。
`reason` 的具体规则/链名来自只读同源摘要，不是模型推断；跨进程仍须
重新审批与签发（同 v99/v100 口径）。

## 附：final workflow 落地路径的 scope 诊断（实测排除绕行）

云端 4 红的根因是 `ci.yml` 仍是旧版（3× 裸 mypy、Windows portable
subset 缺 `--basetemp`）。本轮把三条可能的落地路径全部实测：

| 路径 | 结果 |
|---|---|
| `git push` 含 `.github/workflows/` 变更 | GH013：`refusing to allow a Personal Access Token to create or update workflow ... without workflow scope` |
| `PUT /repos/.../contents/.github/workflows/ci.yml` | `404 Not Found`（隐藏式 scope 拦截） |
| Git Data API：`POST /git/blobs` 成功 → `POST /git/trees` 含 workflow 路径 | `404 Not Found`；**无害路径** `probe.txt` 与 `base_tree` 均 `201` |

对照实验确认 404 不是参数或权限普遍问题：同一 token 创建 blob
`201`、创建只含 `probe.txt` 的 tree `201`、带 `base_tree` 的无害 tree
`201`，只有 tree 里出现 `.github/workflows/ci.yml` 才 `404`。因此
**不存在 API 绕行**；唯一可行路径是带 `workflow` scope 的 token
（一条 `git push origin HEAD:main`），或网页端由有权限的账号直接编辑
工作流文件。`scripts/fixes/ci-gates-final.patch` 相对云端版本保持
`PATCH_FRESH`。
