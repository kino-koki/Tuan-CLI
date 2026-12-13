# 团队模式 × 安全沙箱完善

> 本轮只做两处**前几轮反复列为剩余边界**的短板，全部 opt-in：
> `tuan_cli/space/team.py`、`tuan_cli/ecs/enforce.py`、
> `tuan_cli/space/team_sandbox.py`。
> 不改 `core/swarm.py`、`core/orchestrator.py`、`ecs/planes.py`、
> `sandbox/manager.py`、API 契约快照、README 数字、十语种 key。

## 1. 团队模式：从内存黑板迁到 SQLite 波次

上轮 `space.doctor()` 的 `honest_boundary` 写着「Orchestrator 的 DAG/恢复语义
未重写」。`TeamRuntime` 针对这句落地，**不改 `core/swarm.py` 一行**：

| 内存实现（旧） | `TeamRuntime`（新） |
|---|---|
| `Blackboard(dict+Lock)` | `SpaceDB.kb` 表，跨进程可见、重启可恢复 |
| `_build_waves()` 一次算完 | `open_run()` 把分层结果写 `team_wave`，`next_wave()` 事务内 CAS |
| 崩溃即丢 | `resume()` 把 `running` 退回 `pending` 后续跑 |
| 结果只在返回值里 | `complete_wave()` 落 `artifact` + `task.state` + `audit`，`trace_id` 串到底 |

- `_waves()` 是 Kahn 分层的纯函数，与 `core/swarm.py::_build_waves` 同语义，
  未知依赖与成环都在 `open_run()` 阶段拒绝。
- `next_wave()` 在 `BEGIN IMMEDIATE` 里检查依赖：未满足返回 `blocked`，
  **绝不跳过波次**；`complete_wave()` 后放行下一波；全部完成自动 `closed`。
- 附加表 `team_run` / `team_wave` 用 `CREATE TABLE IF NOT EXISTS` 在模块内建，
  `schema.DDL` 与 `SCHEMA_VERSION="space-p0-1"` 未动。

## 2. 成员级沙箱：令牌、预算、授权三条隔离

团队此前只有一个共享 `ECS(session=sid)`，任何成员提交都记在同一本账上。
现在每个成员一套独立 `ECS(session="<sid>:<member>")`：

- **能力令牌**：broker 各自 `os.urandom(32)`，令牌会话绑定 → A 签发的令牌
  在 B 的会话里验不过（`foreign_token_rejected()` 可直接测）。
- **授权**：`grant` 表决定成员能拿哪些工具；无有效 grant / 已过期 / 工具不在
  `tools` 内 → `stage="grant"` 直接拒绝（fail-closed）。花名册非 active 同理。
- **双层预算**：成员 ECS 自己的单调预算 + `budget_usage` 表的团队共享天花板
  `TEAM_BUDGET`（按本单 `delta` 精确判定，不因无关维度误伤）。模型开小号
  绕不开总量；只有 `allow`/`rewrite` 才 `commit()` + 记账。
- `doctor()` 报 `member_sandboxes`、`team_used`、`grant_required`、`ecs_linked`。

## 3. 安全沙箱：从「派生规则」推到「真实强制探测」

`ExecutionPlane.derive()` 此前只产出规则**描述**字典。`ecs/enforce.py` 把那句
「ECS 是控制平面」往前推一步，但**不冒充已强制**：

- `probe_platform()`：Linux 用 `landlock_create_ruleset(VERSION)` syscall 只读
  探测 ABI、`/proc/self/status` 读 `NoNewPrivs` / `Seccomp`；Win32 探测
  Job Object / 受限令牌 API 是否齐全；macOS 探测 `libsandbox`。不靠
  `sys.platform` 猜「应该有」。
- `apply_rules()`：逐条尝试落地，成功才写 `applied`；`enforced` 严格等于
  `bool(applied)`。Linux 真创建一个**空** Landlock ruleset fd 并立即关闭，
  全程**不调用** `landlock_restrict_self`、不加载 seccomp，不改变当前进程
  权限。失败写 `unavailable` 并按 `derived → static → cow → deny-high-risk`
  如实降级，绝不静默。
- 本仓库验证容器实测：`landlock_abi=0`（errno=38 ENOSYS）、
  `NoNewPrivs=1`、`Seccomp=2`，因此面板显示 **`derived-only`**——这正是
  「不撒谎」的预期结果，不是失败。
- `SandboxAdapter` 把 `ISOLATE` 桥到既有 `SandboxManager`，惰性导入、只做
  接线体检与动作名映射，不擅自执行命令。

## 4. 证明面：三源证据里最可落地的一源

`collect_evidence()` 做**真实**工作区文件树 SHA-256 快照（跳过 `.git` /
`__pycache__` 等，4000 文件上限）；`diff_snapshots()` 给出 added/removed/
changed 并转成 `write:` / `delete:` 效应键，可直接喂 `ProofPlane.verify`。
另两源（沙箱拒绝日志、代理访问日志）明确标 `interface_only`，不假装已采集。

## 5. 工作台

新增「团队·沙箱」面板（第 11 个 dock tab），接
`/api/teamsandbox/doctor` 与 `/api/teamsandbox/bench`。**按
[README.md](README.md) 的两层约定，这两个端点属第二层预览扩展面（标 `*`）**，
未注册进 `web/server.py` 的 95 端点冻结面，也不在 `bench/api-contract.json`。
验证时由按同协议实现的同源服务直接调用真实 `TeamRuntime` / `ecs.enforce` /
`team_sandbox.run_all()` 生成响应。

## 6. 回归：九组 69/69

```
python -m tuan_cli.space.team_sandbox          # 人读报告
python -m tuan_cli.space.team_sandbox --json   # 机器可读
```

| 套件 | 覆盖 |
|---|---|
| `wave_dag` | 分层 / 环检测 / 未知依赖 |
| `persistence_resume` | 同库新实例读回运行、波次、黑板；`resume()` |
| `dag_gate` | 依赖未满足阻塞、不跳过、完成后放行、artifact 落盘、run 关闭 |
| `grant_authorization` | 无/过期/工具不符 grant、有效授权、花名册闸 |
| `member_isolation` | 跨成员令牌拒绝、成员预算独立、团队天花板、无关维度放行 |
| `ecs_verdicts` | `rm -rf /` DENY、`curl\|sh` 与 force push REWRITE、只读 ALLOW |
| `enforcement_honesty` | `enforced == bool(applied)`、模拟无能力平台不假称、降级链 |
| `proof_evidence` | 真实哈希快照/差分/observed 键、证据喂 `ProofPlane.verify` |
| `sandbox_adapter` | 动作映射与 `doctor()` 诚实边界 |

六套既有自检仍绿（46/65/92/65/20/53），四个官方门禁全过。

## 7. 明确未做

- 没有把 `landlock_restrict_self` / seccomp / Job Object 真正接到执行进程，
  也没有微虚机后端；`enforce.py` 是探测与落地体检，**不是强制运行时**。
- `TeamGroup`（共享凭证）与 `Space`（协作）语义仍未合并、`TeamGroup` 未更名，
  `core/orchestrator.py` 的 DAG 本体未迁，只是团队运行时有了自己的持久化波次。
- 沙箱拒绝日志与代理访问日志仍是接口占位；默认出网姿态未改。
