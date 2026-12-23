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
