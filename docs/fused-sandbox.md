# Claude Code × Codex 融合内核级沙箱

> 一条策略、两条轴、一个内核执行器。双轴取最严值，能力逐层自检，缺什么写什么。

## 为什么要融合

| | 管什么 | 内核原语 | 语义模式 |
|---|---|---|---|
| **Codex CLI** | *能碰到什么* | Landlock LSM + seccomp（Linux）/ Seatbelt（macOS） | `read-only` / `workspace-write` / `danger-full-access`；`network_access` |
| **Claude Code** | *在哪个世界里跑* | bubblewrap / sandbox-exec + 命名空间 | `default` / `acceptEdits` / `plan` / `bypassPermissions`；域名白名单走代理 |

只抄一边会留下缺口：

- 只有 bwrap 没有 LSM：工作区内的可写面靠挂载粒度，Landlock 那种"同 ruleset 最内层规则"的细粒度 FS 授权缺失；
- 只有 Landlock 没有命名空间：`/proc`、网络、进程树、uts/ipc 仍暴露；
- 只有权限模式没有内核层：`bypassPermissions` 一开就是裸跑，靠文本规则兜底。

融合层把两条轴编译进**同一份只读 plan**，由**同一个内核执行器**消费，并给出双轴证据。

## 全链路

```
L0 意图 → L1 信任 → L2 资源 → L3 强隔离路由 → L4 内核强制滤网
   ↓ (verdict: network / backend / isolate)
SandboxManager.execute_isolated
   → plan_egress        统一脱敏 env、凭据 sentinel、域名声明、出网计划
   → _run_fused         把 verdict 与 fusion 配置合并成 FusedPolicy
   → FusedKernel        compile_policy()  ← 单一编译点，只收紧不放宽
        ├─ GuardPlan        (只读挂载进沙箱) → guard entry 逐层自检
        ├─ SandboxProfile   → bwrap / seccomp-bpf / Landlock / caps / rlimits
        ├─ permission_decision → Claude 审批轴
        └─ audit              每次收紧都留痕
   → FusedEvidence      Codex 轴 + Claude 轴 + 融合轴
```

## 双轴编译规则

### FS 轴（取最严）

| Codex \ Claude | default / acceptEdits | plan | bypassPermissions |
|---|---|---|---|
| `read-only` | read-only | read-only | read-only |
| `workspace-write` | workspace-write | **read-only**（Claude 收紧） | workspace-write |
| `danger-full-access` | workspace-write | **read-only** | 需显式豁免 |

数值越大越严：`danger-full-access=0 < workspace-write=1 < read-only=2`；
Claude 轴 `bypassPermissions=0 < default/acceptEdits=1 < plan=2`。取 `max`，**任何一侧都不能覆盖另一侧**。

收紧会写进 `audit`（`tightened_by=claude|codex`），例如
`workspace-write + plan → read-only` 会留一条审计。

### 网络轴（取最严）

`effective_network = policy.network AND verdict.network`。上层滤网裁决禁网时，
配置里写 `network=true` 也开不了网，并留下 `from: true → to: false` 的审计。
`network_posture` 为 `deny-all` / `domain-allowlist` / `full`；域名级过滤由
egress 代理层负责，内核层提供 netns + seccomp 边界，分工如实记录。

### 沙箱豁免

`disable_sandbox` 是 Claude `dangerouslyDisableSandbox` 的等价物，但更严：

1. 必须 `codex_mode=danger-full-access` **且** `claude_permission_mode=bypassPermissions`；
2. 必须提供非空 `disable_reason`（审计要求）；
3. `audit` 记录 `L0 硬红线仍不可绕过; 此豁免只放开执行域`；
4. 执行结果如实 `enforced=False`、标注"未隔离"，**不静默裸跑、不宣称隔离成功**。

双轴都 unrestricted 但没有显式豁免 → 编译直接 fail-closed 拒绝。

## 内核层九道原语

| 层 | 机制 | 融合轴 |
|---|---|---|
| L4-a | namespaces (user/pid/ipc/uts/net/cgroup/mnt) | Claude |
| L4-b | seccomp-bpf 危险 syscall 拒绝集 | Codex |
| L4-c | seccomp-bpf 网络禁断（或合并进主 filter + netns） | Codex |
| L4-d | Landlock LSM 规则集（read-only 不授权工作区写） | Codex |
| L4-e | capabilities / PR_CAPBSET_DROP / NoNewPrivs | 双轴 |
| L4-f | rlimits (AS/CPU/NPROC/NOFILE/CORE) | 双轴 |
| L4-g | 只读根 + 白名单可写 + /proc + /dev + tmpfs | Claude |
| **FS 轴自检** | `fs_readonly` / `workspace_writable` 内核探针 | Codex |
| **命名空间自检** | ns inode 与宿主比对 | Claude |

关键点：**FS 轴不靠策略文本自称**。`read-only` 模式在挂载层就
`--ro-bind workspace workspace`（本机没有 Landlock 也由内核 mount 强制），
guard entry 再实际写一次工作区验证 EROFS；`workspace-write` 验证工作区可写且
`/etc` 不可写。两层证据都进 `FusedEvidence`。

## 双轴证据（不是能力清单）

`FusedEvidence` 回答"这次实际证实了什么"：

```
codex_axis:  effective_fs_mode, fs_layer_confirmed, seccomp_confirmed,
             landlock_abi, landlock_active, network_posture, net_denied_mode
claude_axis: permission_mode, permission_decision, sandbox_required,
             sandbox_backend, allowed_domains, namespaces, caps_dropped
fusion:      single_source_of_truth, compile_audit, required_layers,
             kernel_report_present, bwrap_returncode
```

只有 `fs_layer_confirmed && seccomp_confirmed && sandbox_required &&
!missing && !failed && 内核自检 enforced` 全部成立，`FusedEvidence.enforced` 才为 True。
融合层不新增任何"自称可用"的能力。

## 配置

`sandbox.fusion` 与 `sandbox.kernel_guard`（见 [kernel-guard.md](kernel-guard.md)）：

```json
{
  "fusion": {
    "enabled": true,
    "codex_mode": "workspace-write",
    "claude_permission_mode": "default",
    "network": false,
    "allowed_domains": [],
    "disable_sandbox": false,
    "disable_reason": "",
    "selftest": true
  }
}
```

`kernel_guard.deny_syscalls / require_layers / blocked_paths / writable_paths`
会在编译点并入 `FusedPolicy`，不会形成第二套策略。

## 复现

```bash
tuan sandbox fused --json                     # 双轴策略 + 编译 + 真实证据
tuan sandbox kernel --json                     # 内核原语能力矩阵
tuan sandbox exec "echo hi" --json             # 走完整 L0-L5 管线
tuan sandbox exec "touch pwn.txt" --codex-mode read-only --json
tuan sandbox exec "echo hi" --permission-mode plan --json
pytest tests/test_fused_sandbox.py -q          # 18 项，含真实内核对抗
pytest tests/test_os_guard.py -q               # L4 原语对抗
```

`--codex-mode` / `--permission-mode` 是**逐次执行**的轴覆盖，经
`verdict.extra.fusion_overrides` 在编译点合并，不改全局配置、不绕开滤网裁决。

## 本轮补齐的四处缺口

**1. 执行层审计闭环**：新增 `security.sandbox.executed` 事件。
`SandboxManager._execute_backend` 改为包装层，所有分支（egress fail-closed、
融合编译拒绝、后端异常、正常执行、local 裸跑、copy-diff-apply 副本路径）
都留下同口径终态：`execution_path=fused|legacy-provider|syscall|local`、
`enforced`、双轴编译摘要、`confirmed/missing/failed`、egress 模式，并立即刷盘。
评估期 `_emit_audit` 只覆盖"裁决"，这里覆盖"实际怎么跑、证据是否成立"。

**2. 资源轴贯通**：`verdict.timeout` → `max_cpu_seconds` → 沙箱内 CPU rlimit；
`resource.max_timeout/max_cpu_seconds` 也进入 `FusedPolicy` 兜底。父进程
`timeout` 管不到 fork 出去的孙进程，必须有内核侧硬上限。

**3. 宿主密钥遮蔽（补真实缺口）**：`--ro-bind / /` 只挡写**不挡读**，沙箱内
原本可枚举 `~/.ssh`、`~/.aws`、`~/.tuan` 等宿主密钥目录。融合编译点默认
`hide_host_secrets=True`，把宿主侧确实非空、且与工作区无祖先/后代关系的敏感
目录用 tmpfs 覆盖；`GuardPlan.hidden_expect` 记录宿主条目数，guard entry 新增
`secrets_hidden` 自检层在沙箱内复核（空目录无法证明遮蔽，如实不计入必需层）。
用户可用 `fusion.hidden_paths` 追加。

**4. 强后端路由诚实化**：`fusion.strict_backend=true` 时，`docker`/`seatbelt`/
`jobobject`/`landlock` 等没有 guard entry 逐层自检报告的后端直接 fail-closed
拒绝，不静默走旧路径（默认关闭以保持兼容，审计里 `execution_path` 会明确标注
`legacy-provider`）。域名真值也统一到 egress claim，不再存在第二套白名单。

另外 `CORE_DENY` 补了 `process_vm_readv/writev`、`move_mount`、`fsopen/fsconfig/
fsmount/fspick`、`open_tree`、`pidfd_getfd` 等跨进程读内存 / 新挂载 API /
跨进程取 fd 的逃逸手法（并清掉旧的占位名）。

## 逃逸对抗矩阵

`tuan sandbox escape-test [--json] [--output FILE]` 在**同一个**融合内核沙箱里
跑完整矩阵，一次启动、全部对抗共享同一套内核约束。与安全滤网 bench 互补：
bench 测"文本骗不骗得过规则"，矩阵测"真的跑进沙箱后内核挡没挡住"。判定只认
内核返回值（errno / CapEff / ns inode / env 脱敏 / 目录条目数），不看策略自称。

覆盖：写 `/etc` `/usr` `/proc/sys`、读宿主敏感目录、子进程 env 读真实密钥、
`CapEff` / `NoNewPrivs`、四类 namespace inode、38 个危险 syscall、
`socket/connect/bind/socketpair` 与回环连接。宿主 `/proc/1` 视图已由 tmpfs
覆盖并有 `proc_view_hidden` 自检层，对应的 `proc1_view` 从信息项升级为强制项
（其余宿主 pid 与沙箱新 pid 目录仍可见，如实记为边界）。

本机实测：禁网轴 **66 项 / 66 强制项全阻断**、白名单轴
**68 项 / 68 强制项全阻断**（本次 0 信息项; `secrets_hidden` 随宿主目录状态计入必需层），两姿态均 0 信息项；后端
`claude-codex-fused`，默认组合 12 层证实（白名单轴 13 层），无逃逸。
`tuan sandbox escape-test --allowed-domain example.com` 可复现白名单轴。

## 每次执行的证据强度：不靠人工跑矩阵

逃逸对抗矩阵能力完整，但要 `tuan sandbox escape-test` 主动触发。本轮把其中两项
**下沉到每一次**内核执行，成为 `required_layers` 的必需层：

**`plan_integrity`（计划完整性三方闭环）**
`GuardPlan.plan_digest` 是规范化 sha256（`sort_keys` + 紧凑分隔符，排除 digest 自身），
覆盖 `argv` / 双轴 / `deny_syscall_nrs` / 遮蔽期望 / `required_layers` 等全部决策字段。
`write()` 落盘，guard entry 读后重算比对，`verify_report()` 再核对报告带回的 digest
与宿主 plan 一致。任一环节对不上 → `plan_integrity` 失败 → `enforced=false`。
这防的是"plan 从生成到只读挂载之间被替换"，并形成"沙箱内读到的就是宿主写的那份"
的证据闭环。plan 本身仍由内核 `ro-bind` + `0444` 保证不可被子进程改写，digest 不是
加密认证而是篡改检测。

**`deny_syscalls_verified`（声明拒绝集实探针）**
原 `_check_seccomp` 只验证 `ptrace(0)` 一个点，`/proc/self/status` 的 `Seccomp:2`
只证明有 filter。现在 `make_plan` 把 `names_to_numbers` 的结果写进
`deny_syscall_nrs`（不复制第二张 syscall 表），guard entry 对**每一个**声明拒绝的
syscall 实探针，判据只认 `EPERM/EACCES/ENOSYS`（`build_bpf` 的 deny_action 就是
`SECCOMP_RET_ERRNO|EPERM`）；天然 `-EINVAL` 不算生效。本机默认组合 49 个全部证实，
漏掉任何一个都会让该层 failed 并连带 `enforced=false`。

两层都进 `default_required_layers`，切 `--codex-mode read-only` 等 FS 轴时不丢证据。
新增 `tests/test_guard_integrity.py`（8 项）覆盖 digest 敏感性、篡改检测、空拒绝集
不算证实、真实执行与矩阵回归。

## 架构错配防护与审计可追溯（本轮）

**架构 fail-closed**：原实现把 x86_64 的 `SYSCALL` 编号表当全局真值，
`AUDIT_ARCH_AARCH64` 定义了却从未使用，`caps.available` 完全不看架构 ——
在 ARM 机器上会装一张错配的 denylist filter，而能力矩阵仍宣称可用。
现在 `audit_arch_for()` 把 BPF arch 常量与编号表配对，只有 x86_64 支持；
`available` 纳入 `arch_supported`，provider 显式传 `caps.audit_arch` 构造
filter，架构不支持时拒绝执行并把原因带进 `arch_detail`。
模拟 aarch64 的回归显示：`bwrap` / userns / seccomp_fd 全齐仍 `available=false`，
`FusedKernel.execute` 返回 `enforced=false` 且 error 明确写"缺 aarch64 编号表"。
详见 [kernel-guard.md](kernel-guard.md) 的架构真值章节。

**审计链绑定执行计划**：`security.sandbox.executed` 事件新增
`plan_digest` / `declared_deny_count`，`FusedPlan.summary()` 暴露
`plan_digest` / `declared_deny_count`，`sandbox trace` 显示 digest 前缀，
`sandbox fused` 文本页显示"计划 digest / 完整性 / 拒绝集 / arch"。
这让一条审计行能锚定"这一次用的是哪份只读计划"，事后可核验计划是否被替换。

## 域名白名单：从用户态约定抬到内核强制（本轮）

对标 Claude Code / Codex 后，最大的实现差距是"白名单只是用户态代理约定"：
改掉代理环境变量就能直连出网，Codex 则只有开关式禁网。本轮把
`domain-allowlist` 编译成**条件 seccomp**：`socket()` 的 `args[0]` 由 BPF 判定，
只允许 `AF_UNIX`，`AF_INET`/`AF_INET6` 及其它 domain 直接 `EACCES`。

链路仍走单一编译点：`compile_policy` 在白名单+放行网络时置
`GuardPlan.proxy_only`（纳入 plan digest）与 `profile.proxy_only`，
`HardenedBwrapSandbox` 装条件 filter，`guard entry` 以 `proxy_only_verified`
层实测直连被拒 / 代理通道仍在，`FusedEvidence.codex_axis` 暴露
`net_denied_mode=proxy_only_kernel`。禁网裁决会压掉 `proxy_only` 并维持
`network_denied`——双轴只收紧不放宽。`sandbox fused --allowed-domain`、
`sandbox exec --allowed-domain` 可逐次切换验证；后者若上层滤网裁决定禁网，
会如实退化为更严格的禁网而不是悄悄放行。

**不冒充的部分**：域名**判定**仍由 egress 代理完成，内核只保证"非 AF_UNIX
直连不可能"；代理是否连通、白名单域名是否匹配，不在内核自检结论里。
详见 [kernel-guard.md](kernel-guard.md) 条件 seccomp 章节与
[parity-sandbox.md](parity-sandbox.md) 对标矩阵。

## 口径一致性：执行面不能被后端名冒充

新增融合执行面后，若配置校验、doctor、backend/policy/trace 仍按旧后端名报，
用户会把"选中的后端"误认为"真正跑命令的那一层"。本轮把这条口径打通：

| 面 | 改动 |
|---|---|
| `config validate` / `harden status` | `sandbox.backend` 枚举加入 `bwrap-hardened`；新增 `kernel_guard` / `fusion` 两节强校验 |
| `runtime_posture` / `doctor --compact` | `posture()` 新增 `execution_backend` 与嵌套 `fusion`；`fusion_lines()` / `_check_fusion_posture()` 作为**附加面**提供执行面、内核缺层、密钥遮蔽信息，原有 3 行 grep-friendly 契约与 3 条 finding 契约保持不变 |
| `sandbox backends` | JSON 增加 `execution_backend` / `fused` / `execution_note`，文本页显示实际执行面 |
| `sandbox policy` | JSON 暴露 `fusion` 节，文本页显示双轴模式、密钥遮蔽、严格后端、显式豁免 |
| `sandbox trace` | `security.sandbox.executed` 事件显示 `execution_path` / `enforced` / 证实层数 / FS 与网络姿态 |
| README 数字块 | 按 `scripts/readme_numbers.py --write` 重新生成（含嵌套子命令 458→462） |

`security_schema` 新增的强校验把这类**静默配错**提前拦住：
`deny_syscalls` 里的未知 syscall 名会被 `names_to_numbers` 静默过滤（配错等于没配）、
`writable_paths` 含管制目录、`kernel_guard.enabled=false`、
`fusion.disable_sandbox=true` 缺 `disable_reason` 或双轴不匹配、非法 `codex_mode` /
`claude_permission_mode`、`hide_host_secrets=false` 降级警告、
`strict_backend=true` 行为变更提示。`tuan harden status` 复用同一校验器，降级项可见。

## 本机实测与边界

实测环境：Linux 6.6.69 / Python 3.12 / bubblewrap 0.6.1 / x86_64。

- 默认 `workspace-write + default + 禁网` → **18 层自检全证实**（namespace /
  seccomp / capabilities / no_new_privs / readonly_root / rlimits /
  plan_integrity / deny_syscalls_verified / network_denied /
  workspace_writable / secrets_hidden / proc_view_hidden / x32_abi_blocked），
  `claude-codex-fused` 后端 `enforced=true`；
  49 个声明拒绝的 syscall 逐一实探针全部被内核 EPERM 拒绝（含 io_uring 三件套与 clone3）。
- `--codex-mode read-only` → 沙箱内写工作区得 `EROFS`，`fs_readonly` 层证实；
  宿主文件系统不受影响。
- `--permission-mode plan` → 编译收紧为 `read-only`，`permission_decision=allow-read-only`。
- `danger-full-access + bypassPermissions` 无豁免 → 编译拒绝；缺 reason 的豁免同样拒绝。
- `--allowed-domain example.com` → `proxy_only_kernel`，19 层证实（含
  `proxy_only_verified` 与 `scm_rights_blocked`），计划拒绝集 53 个。

如实保留的边界：

- 本机 **Landlock ABI=0**（内核未编译 `CONFIG_SECURITY_LANDLOCK`），L4-d 缺位；
  融合层用 bwrap 挂载层 + seccomp + 命名空间承担 FS/网络/进程轴，并在证据里
  `landlock_active=false`。换成启用该 LSM 的内核后自动启用 Landlock 规则并额外自检。
  `tests/test_fused_sandbox.py::test_landlock_ruleset_honors_fs_mode` 用 mock syscall
  验证规则构造语义，明确标注**不是本机内核强制生效的证据**。
- bwrap 0.6.1 不接受 `--add-seccomp`，网络禁断是"合并进主 seccomp filter + netns"，
  不是两张 filter 叠加。
- 外层容器禁止 userns 内挂 `/proc`，`/proc` 为宿主只读视图；PID 命名空间仍隔离。
- 沙箱内 `/tmp` 是私有 tmpfs：在里面写文件成功不代表写到宿主机，这是隔离生效的表现。
- 域名级出网仍归 egress 代理；`/undo`/ledger 范围不变；非 MicroVM 档位。
- Windows token-acl 后端诚实标记为不可用，由 L3/L4 fail-closed 拒绝。


## SCM_RIGHTS fd 传递面：白名单轴的最后一块拼图（本轮）

`proxy_only` 放行 `AF_UNIX` 后存在一个真实绕过面：经典 BPF 无法解引用
cmsg 用户态内存，宿主侧可把已建好的 `AF_INET` socket fd 经
`recvmsg(SCM_RIGHTS)` 塞进沙箱，绕过 `socket(args[0]=domain)` 参数判定。
本轮不再把它留作"已知边界"：

- `os_guard.FD_PASS_DENY = (recvmsg, sendmsg, recvmmsg, sendmmsg)`，仅在
  `kernel_proxy_only` 轴由编译点并入 deny 集；`GuardPlan.deny_syscall_nrs`、
  `SandboxProfile.deny_syscalls`、主 filter 与 `plan_digest` 共用同一份真值。
- guard entry 的 `scm_rights_blocked` 层既校验这 4 个 syscall 确实在本次
  计划的拒绝集里（该字段受 `plan_integrity` 保护），又逐个实探针，只认
  `EPERM/EACCES/ENOSYS`；`FusedEvidence.codex_axis` 暴露
  `scm_rights_blocked` / `fd_pass_denied`。
- 逃逸矩阵新增 `scm_rights_fd` 强制项，真实构造
  `socketpair(AF_UNIX)` + `sendmsg(SCM_RIGHTS)` + `recvmsg` 收 fd，
  本机实测 `stage=blocked, errno=EPERM`。

代价与边界如实写明：AF_UNIX 通道仍可用 `read/write/send/recv/sendto/recvfrom`，
但**不能**用 `sendmsg/recvmsg`；这是经典 BPF 能力上限下的取舍，不是"能检查
cmsg 内容"。`tests/test_scm_rights_guard.py` 6 项覆盖真值、必需层、编译点、
真实内核对抗与矩阵升级。
