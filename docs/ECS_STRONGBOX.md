# ECS 强隔离执行器（Strongbox）

> opt-in 模块 `tuan_cli/ecs/strongbox.py`，纯标准库，不参与默认裁决路径。
> 复现：`python -m tuan_cli.ecs.box_selftest`；`python -m tuan_cli.ecs.selftest` 末尾也会连带跑一遍。

## 要解决的问题

前几轮的 `ecs/enforce.py` 做的是**平台探测**：读 Landlock ABI、NoNewPrivs/Seccomp 状态、
创建空 ruleset fd 后立即关闭，doctor 明确写 `enforced=false`、"仍需 OS 沙箱或微虚机叠加"。
`enforce.SandboxAdapter` 也只做接线体检，注释里写着"实际隔离执行由既有裁决路径发起"——
也就是说 ECS 的 `ISOLATE` 裁决到这一层并没有真跑起来。

本模块把这一步补成**真在子进程里强制**，并且把证明面剩下两源从接口占位变成真采集。

## 六条真护栏

执行前先起一个一次性探针子进程（`_probe_child`），逐项真试并记录 errno，
**不靠 `sys.platform` 猜"应该有"**：

| 护栏 | 落地动作 | 探针反证 |
|---|---|---|
| `cow_workspace` | 工作区 copytree 到临时目录，命令只在副本里跑 | 源工作区执行前后哈希快照不变 |
| `setsid` | 子进程 `os.setsid()` | 回执写入 applied |
| `no_new_privs` | `prctl(PR_SET_NO_NEW_PRIVS,1,0,0,0)` | prctl 返回 0 |
| `rlimits` | `RLIMIT_CPU/FSIZE/AS` | 探针同组值可设 |
| `netns_deny` | `unshare(CLONE_NEWNET)` | 新命名空间里连回环必须失败 |
| `seccomp_deny` | seccomp BPF 过滤 `socket/connect/sendto/sendmsg` | 加载后 `socket()` 必须被内核拒绝（EPERM） |
| `landlock_restrict_self` | ABI ≥ 1 时建 ruleset、加 `path_beneath`、真 `restrict_self` | 探针读 ABI，不支持就如实 unavailable |

出网拒绝有**两条内核级路径**：优先 netns，容器里 `unshare` 常因 `EPERM` 不可用，
此时回落到 seccomp BPF（只需 NoNewPrivs，不需要管理员权限）。两条都是真内核强制，
不是环境变量清理或命令文本过滤。BPF 程序命中被拒 syscall 时返回
`SECCOMP_RET_ERRNO(EPERM)` 而非 KILL，让拒绝可观测；架构 syscall 号按
`platform.machine()` 显式给出，未知架构返回不可用，不猜号。

一个实测教训已写进代码注释：早期版本把 `jf` 留 0 且数组多一个未初始化项，
导致所有 syscall 最终落到 `RET_ERRNO`，子进程立刻崩溃；另一个是共享 UID 容器里
`RLIMIT_NPROC` 会误杀所有合法 fork（`/bin/sh: Cannot fork`），已移除，
fork bomb 由 CPU 时间与 wall timeout 双重兜底。

## fail-closed 规则

`_required()` 给出核心护栏：`cow_workspace / setsid / no_new_privs / rlimits`，
`network="deny"` 时再加 `net_deny`（由 `netns_deny` 或 `seccomp_deny` 任一满足）。

- 探针判定两条出网路径都不可用 → **命令根本不启动**，写拒绝日志后返回；
- 子进程回执里核心护栏缺失 → `enforced=false`，结果不作为已强制，并写拒绝日志；
- 裁决非 `ISOLATE` 时，`SandboxAdapter.execute_isolated` 与 `ECS.execute_isolated` 直接拒绝执行；
- 所有异常都记原因，不静默降级裸跑。

"执行了但不宣称强制"的边界也如实说明：若探针通过、执行期回落失败，命令仍在
工作区副本 + NNP + rlimits 下运行，但 `enforced=false`、日志留痕，调用方不得据此判绿。

## 证据面三源

1. 文件树 SHA-256 差分（`enforce.collect_evidence` / `diff_snapshots`）：
   执行前后快照 → `added/removed/changed` → `write:* / delete:*` 效应集合，
   排除执行器自己写的护栏回执文件；
2. `sandbox_deny.jsonl`：拒绝、护栏缺失、已强制执行三类事件；
3. `proxy_access.jsonl`：出网策略判定与所用内核护栏，标注 `source=kernel-policy`，
   **明确不是代理抓包**。

两源都是 append-only JSONL 哈希链：每条带 `prev`，`hash = sha256(规范 JSON)`，
`EvidenceLog.verify_chain()` 可验链完整与篡改。执行结果里的 `observed` 会喂给
`ProofPlane.verify` 做「实际效应 ⊆ 声明效应」校验；清单 `opaque` 时证明面判不符并告警，
不把不透明清单包装成通过。

## 接线

- `enforce.SandboxAdapter.execute_isolated()`：ECS `ISOLATE` → 真起强隔离子进程；
- `ECS.execute_isolated(verdict, command, workspace)`：仅 `ISOLATE` 可走，
  把证书与效应清单随行，`proof.mismatch` 与 `strongbox.not_enforced` 写入 `alerts`；
- `enforce.doctor()`：报告 `strongbox` 档位（`strongbox-enforced` / `derived-only`）、
  逐护栏 ok/detail、两源证据条数与链完整度；策略版本升到 `ecs-enforce-p2`；
- 工作台安全面板在 `/api/ecs/doctor` 返回 `strongbox` 与 `evidence` 时，
  追加一行显示档位、已生效护栏与证据链条数；字段缺失就不加这一行（见
  `docs/preview/README.md` 的 `*` 预览扩展端点约定）。

## 边界

- 只在 fork 出的子进程里改权限，主进程权限不变；探测与空 ruleset 都不 `restrict_self`。
- 本验证环境 Landlock `ENOSYS`、`unshare` `EPERM`，实际生效的是
  `no_new_privs + rlimits + seccomp_deny`；netns 与 Landlock 路径有代码与探针，
  但未在该内核实测，doctor 如实标 unavailable。
- 微虚机后端、`landlock_restrict_self` 在有 ABI 的机器上、三平台完整基准仍属后续；
  默认出网姿态、`config.schema.json`、`core/ledger.py` 均未改，不混进"已修"。
- 面对带内核漏洞的恶意原生代码，ECS 仍是控制平面，需要微虚机执行面叠加。
