# Agent 独特能力层（v61）：四个此前少有人做成闭环的方向

> 本文件说明四个新模块的**动机、可运行闭环、与既有层的分工、诚实边界与复现命令**。
> 统一门禁：`python scripts/check_agent_novelty.py --json`；
> 变异回归：`python -m pytest tests/test_agent_novelty.py -q`。
> 全部纯 stdlib、不联网、不新增进程出口、不改出厂网络默认。

## 为什么是这四个

2026 年的 Agent 生态把「模型 + harness」讲清楚了，但 harness 的能力面高度同质：
权限是静态 allowlist、确认框是文本预览、子 Agent 隐式继承、审计故障只记 WARN。
下面四条各自补一个**别人基本只在论文/口号里提过、没有可运行制动器**的缝隙，
并且都能挂进 Tuan 已有的 L0–L3 滤网、后悔药、审计链、bench / 门禁体系。

| 方向 | 模块 | 一句话差异 |
|---|---|---|
| 能力租约 | `tuan_cli/core/capability_lease.py` | 权限带 TTL / 闲置寿命 / 次数 / 任务作用域，自动衰减回收 |
| 委托收窄 | `tuan_cli/core/delegation_chain.py` | 子 Agent 能力集合必须 ⊆ 父，哈希链可离线证明 |
| 反事实彩排 | `tuan_cli/core/rehearsal.py` | 批准前在副本上真跑一遍，展示真实字节级后果 |
| 姿态预算 | `tuan_cli/core/posture_budget.py` | 安全子系统自身失血即自动收紧执行边界 |

---

## 1. 能力租约（Capability Lease）

**缺口**：`--allowedTools`、scoped Bash、tool gateway、A2A agent card 都描述
「谁能用什么」，不描述「权限何时自动消失」。前半程为装依赖批的写权限，后半程
处理不可信内容时仍活着；一个会话批准的域换个 goal 仍被继承。

**闭环**：
- `LeaseAuthority.issue()` 发一张绑定 `capability + LeaseScope(goal digest,
  workspace, paths, domains) + session_id` 的租约，带 `ttl_s` / `idle_s` / `max_uses`；
- `check()` 返回 `LeaseVerdict`，过期/耗尽/作用域不符时给 `renewal_required`
  （走重新确认），**既不静默续命也不直接硬拦**；
- `on_goal_change()` / `on_session_end()` 一键回收；`reclaim()` 按注入时钟单调回收；
- 颁发与每次状态迁移都进哈希链（`prev` / `digest`），`verify_lease_chain` 可离线复核。

**优先级**：租约是授权账本，allowed 之后仍要走 L0–L3 与硬红线；硬红线永不因租约放行。

## 2. 委托链单调收窄（Delegation Monotonic Narrowing）

**缺口**：多 Agent 系统（subagents / A2A / MCP / Swarm）里「父把权限交给子」几乎
都是隐式且不受约束的，子可再委派、换 prompt 放大作用域；提示注入骗到一个低权限
子 Agent 再委派一次，就能沿链爬回高权限。

**闭环**：
- `DelegationLedger.root()` 建根；`delegate()` 要求子集合 ⊆ 父、`depth = parent+1`、
  `agent_id` 不在祖先链、不超过 `max_depth`；
- 扩权 / 伪造父 / 循环 / 超深 / 重放全部返回结构化 `DelegationDenial`；
- `verify_chain()` 只用 sha256 + 集合包含复核摘要、前序、单调性、深度、循环、
  重放、乱序；`export_chain` / `load_chain` 产出 JSONL 供第三方离线验。

**与租约正交**：这里管**能力集合的传递**，租约管**单次授权的寿命**。

## 3. 反事实彩排（Counterfactual Rehearsal）

**缺口**：确认对话框给用户看的是静态文本预览（blast-radius 分析命令串、
权限提示列工具名），IEC 是**执行之后**比对声明与效果。都不回答「我点批准之后，
这台机器究竟会多出、少掉、改动哪些字节」。

**闭环**：
- `RehearsalEngine.rehearse()` 复制工作区到临时副本，真实工作区**零写入**；
- 在副本里用同一 argv / 同一回调**真执行一次**，逐文件哈希比对前后状态，
  产出 `created / modified / deleted` 与前后 `workspace digest`；
- 副本用完即删，报告 `restored` 与 `real_workspace_untouched` 可离线重算；
- `verdict()["surprising"]` 专抓「文本无害但真有副作用」——门禁用
  `python3 -c` 写新文件的 payload 做 A/B 证明。

**与既有层分工**：blast-radius = 事前文本预览；彩排 = 事前真执行后果；
IEC = 事后声明 vs 效果差分并自动收回；后悔药 = 真实工作区撤销。

**诚实边界**：副本隔离只覆盖文件系统；进程/端口/云 API/GPU 状态不受副本约束，
默认把副本进程代理指到 `127.0.0.1:9` 属 best-effort，**不宣称捕获内核级出网**；
`network_intent` 是文本特征声明式登记，不是流量证据。

## 4. 姿态降级预算（Posture Budget）

**缺口**：Harness 研究说「检测是传感器，不是制动器」，但安全子系统**自己**坏了时
（审计写失败、隔离降级到 local、探针超时、guard 未接线、证据链断裂），实现里
通常只是累加计数 + doctor WARN，主流程照跑 —— 制动器坏了车还在原速开。

**闭环**：
- 五类失血信号各带权重与滑动窗口，累计分越过 `degraded_at` / `fail_closed_at`
  自动切换 `normal → degraded → fail_closed`；
- `gate()` 是姿态优先的单一出口：degraded 只放行 benign 开发命令 / 诊断，
  fail_closed 只剩只读诊断；
- **恢复不自动**：必须 `recover(reason, reviewer)` 显式复核，恢复动作进哈希链；
  窗口过期不会把姿态悄悄调回 normal；未知信号按最高权重保守升级。

**与既有层分工**：`audit_failures` 计数 / doctor WARN = 观测；本模块 = 制动器；
L0–L3 = 命令级裁决；本模块 = 全仓姿态级预算，优先级更高。

---

## 接线与复现

```
python scripts/check_agent_novelty.py --json      # 四方向真跑 A/B + 离线证据
python scripts/check_agent_novelty.py --check     # CI 门禁 (rc=1 判红)
python -m pytest tests/test_agent_novelty.py -q   # 变异回归
python scripts/day1_verify.py --only novelty      # 统一验收的 novelty 组
bash scripts/cua_ci.sh --no-real                  # 等价 CI 第 34 步
```

接线点：`.github/workflows/ci.yml` 的 `Gate - agent novelty`、
`scripts/fixes/ci-final.yml`（终态一致性）、`scripts/day1_verify.py` 的 `novelty` 组、
`scripts/cua_ci.sh` 第 34 步、`docs/README.md` 索引、主/中 README 各一段、
`CHANGELOG.md` v61 段。

## 全局诚实边界

- 四个模块都是**账本 / 裁决 / 报告层**，不替代 OS 级隔离、不新开进程出口、
  不改出厂 `deny_network_by_default=true`、不放宽任何既有红线；
- 哈希链证明的是「账本没被静默改写」，不是「运行时没绕开账本」；
- 彩排报告是「这次副本里跑出来的」，不是「所有可能」；
- 全部纯内存 / 临时目录，进程重启后活租约、姿态、委派账本自然归零 ——
  证据在可导出的哈希链里；v87 起可显式封存终态并在重启时延续姿态，未封存时不假装跨进程持久；
- 没有任何第三方审计或外部红队参与，这些是可复核的工程闭环，不是安全认证。
