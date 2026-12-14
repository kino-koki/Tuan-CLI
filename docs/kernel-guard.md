# L4 内核强制层（Kernel Guard）

> 目标：把"安全"从**命令文本层的判断**推进到**内核侧的不可绕过约束**。
> 原则：能力探测与能力宣称分离；`enforced` 只由沙箱内逐层自检报告反推。

## 为什么需要这一层

原实现里 `sandbox/core/sandbox_provider.py` 的 `LandlockSandbox` 只是用
bubblewrap 起了一个子进程，外加若干与实际行为不符的宣称：

| 旧问题 | 实际后果 |
|---|---|
| 类名 `LandlockSandbox`，但从未调用 `landlock_create_ruleset` 等 syscall | 名字冒充 LSM，审计口径失真 |
| `--bind workspace workspace` 写在 `--ro-bind / /` **之前** | 后者覆盖前者，工作区实际只读 |
| `blocked_paths` 用 `--expose-unlink` 实现 | 该参数是"暴露父目录 unlink 能力"，与阻止访问无关 |
| macOS Seatbelt profile 首行 `(allow default)` | 等于全放行，deny 规则形同虚设 |
| 异常/命令失败路径一律 `enforced=True` | "根本没跑"也会上报"已强隔离执行" |
| Windows `token-acl` 定义 `trust_level` 却未使用 | 只是 PowerShell Start-Process，宣称受限令牌 |
| `_bwrap_available()` 只跑 `bwrap --ro-bind / / true` | 空壳 bwrap 也会被列为强后端 |

这些不是"能力弱"，而是**宣称与能力不一致**；对一个 safety-first 的宿主，
后者比前者危险得多。

## 五重安全系统总览

```
L0 意图滤网      IntentFilter          文本/意图层：致命红线、隐性破坏意图
L1 信任滤网      TrustFilter           信任层：未信任来源、嵌入密钥、域名声明
L2 资源滤网      ResourceFilter        资源层：禁网、内存/超时、copy-diff-apply 阈值
L3 强隔离滤网    HardIsolationFilter   路由层：按强度降序挑后端，无强后端 fail-closed
L4 内核强制滤网  KernelGuardFilter     能力层：确认内核原语可用，否则拒绝
   ↓
SandboxManager.execute_isolated
   → plan_egress（统一脱敏 env / 出网计划 / 凭据 sentinel）
   → _run_provider → HardenedBwrapSandbox → guard entry → os.execvpe(用户命令)
```

L0–L4 是**逐层收紧**的流水线；L4 之下才是真正的执行面。任何一层拒绝即短路，
不回落裸跑（与项目原有 B2 `decided` 语义一致）。

## L4 的七道内核原语

| 层 | 机制 | 实现 |
|---|---|---|
| L4-a | user/pid/ipc/uts/net/cgroup/mount 命名空间 | `bwrap --unshare-all --die-with-parent --new-session` |
| L4-b | seccomp-bpf 危险 syscall 拒绝集 | 自构造 classic BPF，`bwrap --seccomp FD` |
| L4-c | seccomp-bpf 网络禁断（第二张 filter） | `bwrap --add-seccomp FD`（不支持则合并进主 filter + netns） |
| L4-d | Landlock LSM 文件系统规则集 | `landlock_create_ruleset / add_rule / restrict_self` |
| L4-e | capabilities / no_new_privs | `PR_CAPBSET_DROP`、`PR_SET_NO_NEW_PRIVS`、CapEff=0 |
| L4-f | rlimits | AS / CPU / NPROC / NOFILE / CORE |
| L4-g | mount 边界 | 只读根 + 工作区白名单可写 + tmpfs(/tmp,/dev) + 可选 /proc |

关键工程细节：

- **BPF 自构造**：`os_guard.build_bpf()` 直接生成 `struct sock_filter` 字节流，
  架构校验（不符 `SECCOMP_RET_KILL_PROCESS`）→ denylist 跳转 → ALLOW / ERRNO(EPERM)。
  拒绝集覆盖 `ptrace / mount / bpf / keyctl / finit_module / setns / unshare /
  process_vm_readv / move_mount / fsopen / pidfd_getfd / socket / connect / bind / ...`，
  可按 `kernel_guard.deny_syscalls` 收紧（只能更严）。
- **宿主敏感路径遮蔽**：`--ro-bind / /` 只挡写不挡读。融合编译点把宿主侧确实非空、
  与工作区无祖先/后代关系的敏感目录用 tmpfs 覆盖，`GuardPlan.hidden_expect` 记录
  宿主条目数，guard entry 的 `secrets_hidden` 层在沙箱内复核为空；空目录无法证明
  遮蔽，如实不计入必需层（详见 [fused-sandbox.md](fused-sandbox.md)）。
- **挂载顺序即内核看到的顺序**：`--ro-bind / /` → `--tmpfs /tmp` → `--dev /dev`
  → `--bind workspace` → guard 文件只读挂载。顺序错一步就会把工作区覆盖掉。
- **只读 plan**：完整策略通过 `--ro-bind` 挂到沙箱内 `/tmp/tuan-guard-plan.json`，
  用户命令无法篡改自己的约束。
- **不可被策略放宽**：`writable_paths` 拒绝 `etc/usr/bin/...` 等管制目录；
  `blocked_paths` 用 tmpfs 覆盖且不得覆盖工作区及其祖先/后代。
- **exec 而非拼 shell**：guard entry 用 `os.execvpe(argv)` 启动命令，不拼接
  命令字符串，避免二次解释注入。

## 逐层自检（enforced 的唯一来源）

`core/_os_guard_entry.py` 在 `exec` 用户命令**之前**运行，仍处在 seccomp filter 之下：

1. 读只读 plan；2. 应用 Landlock ruleset（若内核支持）；3. 设 rlimits / cap bset / NNP；
4. 逐层自检：
   - `namespace`：与宿主 `/proc/self/ns/*` inode 逐一比对，user/pid/mnt/ipc/uts（禁网时含 net）必须不同；
   - `seccomp`：`ptrace(0)` 必须返回 EPERM/EACCES；
   - `network_denied`：`socket()` 必须被拒；
   - `readonly_root`：写 `/etc` 必须 EROFS/EACCES；
   - `capabilities`：`CapEff` 必须全 0；
   - `no_new_privs`：`NoNewPrivs=1` 且 `Seccomp>=2`；
   - `rlimits`：设置成功无失败项；
   - `landlock`：额外对 `/etc` 写探针验证 LSM 生效；
   - `fs_readonly` / `workspace_writable`：Codex FS 轴的实写探针；
   - `secrets_hidden`：宿主侧非空敏感目录在沙箱内复核为空；
   - `plan_integrity`：重算规范化 sha256 与宿主写入的 `plan_digest` 比对；
   - `deny_syscalls_verified`：对 `plan.deny_syscall_nrs` 里**每一个**声明拒绝的
     syscall 实探针，必须全部返回 EPERM/EACCES/ENOSYS（`Seccomp:2` 只证明有
     filter，不证明拒绝集内容真的进了 filter；天然 `-EINVAL` 不算生效）。
5. 向 stderr 打印单行 `__TUAN_GUARD_REPORT__:<json>`（带回 `plan_digest`），父进程
   `verify_report()` 检查每个 required 层 `ok=True`、`guard_applied=True`，并核对
   **宿主 plan / 沙箱内重算 / 报告回传** 三方 digest 一致。

**只有全部证实，`SandboxResult.enforced` 才为 True**。退出码为 0、bwrap 起来、
名字叫 landlock，都不能代替证据。报告被剥离后不污染用户 stderr。

## 真实能力探测（不拿名字冒充能力）

`os_guard.probe_capabilities()` 缓存一次进程级能力快照：

- `landlock_abi` 由 `landlock_create_ruleset(NULL, 0, VERSION)` 返回值决定，
  ENOSYS 时如实为 0 并在 `tuan sandbox kernel` 里写明"内核未编译 CONFIG_SECURITY_LANDLOCK"；
- `seccomp_fd` / `add_seccomp_fd` / `proc_mount` 不是读 `--help`，而是**实跑探针**。
  本机 bwrap 0.6.1 的帮助文本列出 `--add-seccomp FD`，二进制却报
  `Unknown option` —— 只看文本会把拿不到的能力当成可用；
- 外层容器常禁 userns 内挂载 `/proc`，此时如实不挂并保留宿主只读 `/proc` 视图；
- Windows `token-acl` 后端没有可核验的强制实现，改为**诚实不可用**，由 L3/L4
  fail-closed 拒绝，而不是宣称 enforced=True。

## 架构真值：BPF arch 常量必须与 syscall 编号表配对

`build_bpf()` 的第 1 条指令校验 `seccomp_data.arch`，后面的 denylist 用
`SYSCALL` 表里的编号。两者必须同架构，否则要么被 arch 校验 `KILL_PROCESS`
全杀，要么（改了常量没改编号表）**静默放行真正危险的 syscall**。

`SYSCALL_ARCH = "x86_64"` 是编号表的架构标签；`audit_arch_for(machine)` 返回
`(audit_arch_const, arch_supported, detail)`。目前只有 x86_64 有编号表：
`aarch64`/`arm64` 虽有 `AUDIT_ARCH_AARCH64` 常量，仍明确
`arch_supported=false`；未知架构连常量都没有，同样 false。
`KernelCapabilities.available` 把 `arch_supported && audit_arch` 纳入判定，
所以架构不匹配时**内核强制后端直接不可用**，由上层 fail-closed 拒绝，
并如实把原因写进 `arch_detail`（不会拿"有 bwrap"冒充已生效）。

配套：
- `probe_capabilities` 不做错配探测（无编号表时连 Landlock ABI 探测的 syscall
  号也是错的，如实记 `未探测`）；
- `_probe_bwrap_seccomp` 与 `HardenedBwrapSandbox.run` 都显式传
  `caps.audit_arch`，不再依赖 `build_bpf` 的默认值；
- `evidence` 记录 `audit_arch` / `syscall_arch`，`hardening_summary` 以顶层
  `arch` 字段暴露姿态（不挤进既有 7 层 `layers` 契约），
  `tuan sandbox kernel --json`、`sandbox fused`、`doctor` 均可读。

## 配置

`config.defaults.DEFAULT_CONFIG["sandbox"]["kernel_guard"]`：

```json
{
  "enabled": true,
  "enforce_required": true,
  "selftest": true,
  "deny_syscalls": [],
  "require_layers": [],
  "writable_paths": [],
  "blocked_paths": []
}
```

`enabled` 只是"要求"；真实生效以自检为准。`require_layers` 可追加必须证实的层
（例如在有 Landlock 的内核上显式加 `"landlock"`），拿不到就拒绝执行。

## 复现命令

```bash
tuan sandbox kernel                # 能力矩阵 + 逐层自检证据
tuan sandbox kernel --json          # CI 消费
tuan sandbox backends --json        # 后端强度降序探测
tuan sandbox exec "echo hi"         # 走完整 L0-L4 + egress 管线执行
tuan sandbox exec "rm -rf /"        # 由 L0 红线直接拒绝
pytest tests/test_os_guard.py -q    # 真实起沙箱做对抗回归
```

`tests/test_os_guard.py` 不 mock 内核：真的在沙箱内尝试 `ptrace`、写 `/etc`、
`socket()`，并断言工作区写入仍可用、namespace inode 与宿主不同。

## 已知边界（如实标注）

- **本环境内核未编译 Landlock**（ABI=0，ENOSYS）：L4-d 缺位，`tuan sandbox kernel`
  会明示 `unavailable`；其余六道仍生效。换成启用 `CONFIG_SECURITY_LANDLOCK` 的内核
  后自动启用并额外自检，无需改代码。
- **bwrap 0.6.1 不接受 `--add-seccomp`**：网络禁断改为"合并进主 seccomp filter +
  `--unshare-net`"两道独立机制，仍有内核强制力，但不是两张 filter 叠加。
- **无独立 `/proc` 挂载**：外层容器限制下 `/proc` 为宿主只读视图；PID 命名空间仍
  隔离（`--unshare-all`），但同 userns 内的宿主进程元数据可见。
- **域名级出网**仍由 L1/egress 代理层负责；内核层提供的是"整个网络命名空间禁断"
  或"允许网络"，不是按域名过滤。
- **`/undo` / ledger 范围不变**：内核沙箱减少的是"破坏能发生"的概率，不替代
  事务化写入与 diff 预览；网络副作用、远端状态依旧不在回滚射程内。
- **不是 MicroVM**：这是用户态命名空间 + seccomp + LSM 的不可绕过档位，
  面向本地开发机；面对需要硬件虚拟化隔离的公网不可信长任务，仍应叠容器/MicroVM。
