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
   - `proc_view_hidden`：宿主 `/proc` pid 快照（稳定的 `/proc/1`）在沙箱内
     复核 `cmdline` 不可读；`/proc/self/status` 与 ns 视图仍在；
   - `proxy_only_verified`（白名单轴）：AF_INET/AF_INET6 socket 被内核拒、
     AF_UNIX 代理通道仍在；
   - `scm_rights_blocked`（白名单轴）：`recvmsg/sendmsg/recvmmsg/sendmmsg`
     确实在计划拒绝集内且每一个都被内核 EPERM/EACCES 拒绝；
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

## 条件 seccomp：域名白名单的内核强制

`build_bpf(..., socket_domain_deny=True)` 在 nr denylist 之后追加参数检查块，
读取 `seccomp_data.args[0]`（socket 的 domain，小端低 32 位在 offset 16）：

```
6+n  LD  args[0].lo
7+n  JEQ AF_UNIX, jt=0(到 ALLOW2), jf=1(跳到 DENY2)
8+n  RET ALLOW
9+n  RET deny_action      # AF_INET / AF_INET6 / 其它 domain 一律拒绝
```

classic BPF 的跳转偏移无符号、只能向后，所以参数块前的 denylist 命中项直接
跳到参数块，块内对 AF_UNIX 再补一条 `RET ALLOW`，绝不回跳。未启用该选项时
指令布局与既有实现逐字节一致（`tests/test_proxy_only_kernel.py` 用纯 BPF
解释器验证，不依赖内核）。

由融合编译点在 `network_posture=domain-allowlist` 时置
`GuardPlan.proxy_only`（纳入 digest），provider 装条件 filter（无
`--add-seccomp` 时把 `socket` 并入主 filter），guard entry 用
`proxy_only_verified` 层在沙箱内实测：AF_INET / AF_INET6 得 EPERM/EACCES，
AF_UNIX 可创建。域名**判定**仍由 egress 代理完成；内核保证的是"任何非 AF_UNIX
直连都不可能"，这比"设了代理环境变量"强，且不冒充已验证代理连通性。

复现：`tuan sandbox fused --allowed-domain example.com --json` →
`net_denied_mode=proxy_only_kernel`、`proxy_only_verified` 层证实。

## 域名级判定的独立证据面 (不在内核层)

``tuan sandbox egress-test`` 真实起回环代理发 CONNECT / 明文 HTTP 绝对
URI，12 个强制项只认响应首行与脱敏审计：声明外一律 403、strict 空声明
拒绝一切、env 六变量绑定 + NO_PROXY 清空、审计不含 header 值、拒绝数与
403 数按 kind 一致。**这不是内核 LSM**：沙箱独立 netns 下代理不可达，
内核层另以 socket(domain) 条件 seccomp + FD_PASS_DENY 阻断非 AF_UNIX
直连与 SCM_RIGHTS fd 传递；HTTPS 隧道内无法注入凭据。两层各自留证。

## 跨架构 syscall 编号表与探针号注入

``core/syscall_tables.py`` 从 Linux UAPI ``asm-generic/unistd.h`` 解析出
316 项通用 ABI 表, ``uapi_consistency()`` 可在本机逐项复算。
``SYSCALL_TABLES`` 把 AUDIT_ARCH 常量、编号表、本次进程加载的表
(``SYSCALL_ARCH``, 导入时按真实 machine 选定) 绑成同源真值;
``audit_arch_for`` 只在两者一致时返回 ``arch_supported=True``。

``GuardPlan.probe_syscalls`` 随架构表注入 guard entry 自检探针的
ptrace/clone/prctl/capset/prlimit64 号并纳入 ``plan_digest``;
独立探针脚本由 ``_probe_code`` 注入号前缀, 仍是纯标准库、只读挂载可执行。
**如实边界**: 模拟 aarch64 探测在 x86_64 进程上仍 fail-closed; 4 个 x86
专有 syscall 在通用 ABI 不存在, 不补假号。

## 审计链：失败行可补写，不是静默空洞

``verify_integrity`` 只重放已落盘行，链上少一行它未必能发现。现在
``_append_encrypted`` 把写失败的已加密字节保序留在 ``_pending_lines``，
下次写入前按原序补写、逐条成功即出队；补写行数、队列超限丢弃行数、
失败次数三本账分开记，``doctor`` 与退出摘要都能看到。队列上限 200，
超限如实丢弃而非无界增长。判据不 mock：真实 ENOENT → 恢复 →
``verify_integrity()`` 解密重放确认 seq 连续且哈希链有效; 完整性
校验另加 ``seq`` 严格 +1 判据与 ``gap`` 区间, 与 prev_hash 链互补。

## 约束不可从沙箱内部自我放宽

``no_self_relaxation`` 层在 fork 出的子进程里真实尝试叠加 ALLOW_ALL
seccomp filter、关闭 NNP、用 capset / PR_CAP_AMBIENT_RAISE 给自己加
capability，只认内核返回值与 /proc 状态位。内核把多份 seccomp filter 按
最严动作优先合成，因此新 filter 只能收紧；NNP 与 capability bounding
set 同样不可逆。判据是"叠加 ALLOW_ALL 后 ptrace 仍 EPERM"，
``install_allow_all`` 本身返回成功不算逃逸。

抽出 ``_run_probe_child`` 通用器（管道回传、两端 fd 全关、select 超时 +
SIGALRM + waitpid 回收），保证探针不挂起、不泄漏 fd、不污染 guard
entry 自身的 filter 栈。外层宿主 ``Seccomp:2`` 不构成证据：宿主侧同一
探针 ``ptrace_after=[0,0]`` 而本沙箱为 ``[-1,EPERM]``，层如实判 FAIL。

## exec 之后的用户命令域自证

所有自检都在 guard entry 进程内（``os.execvpe`` 之前）。新增
``exec_domain_verified`` 层显式 ``fork + exec`` 一个探针进程，在另一次
execve 之后的进程域里验证 ptrace EPERM、clone JSET 专用 EACCES、
写 /etc 得 EROFS、``Seccomp:2`` / ``NoNewPrivs:1``，结果经管道回传，
fd 全部关闭、select 超时 + waitpid 回收保证不挂起。

**如实发现**：外层宿主容器自身有 ``Seccomp:2``，模式号不能当"我们的
filter 生效"的证据；宿主侧同一探针的三项对抗全 False 而层判 FAIL，
证明区分度来自可归因 errno 而非状态位。

## 条件规则的可归因真实内核探针

JSET 块使用专用 ``SECCOMP_RET_ERRNO|EACCES`` 动作（与主 denylist 的
EPERM 区分），动作写入 ``plan_digest``。guard entry 在字节核验通过后
真实发 ``clone(CLONE_NEWUSER|CLONE_THREAD|SIGCHLD, child_stack=0)``，
只认 EACCES：JSET 生效则 seccomp 入口直接返回 EACCES；规则失效则
``CLONE_THREAD`` 不带 ``CLONE_SIGHAND``，内核在 ``copy_process`` 早期
必返 EINVAL，不会创建子进程。实测第一版仅靠 ``child_stack=0`` 会在
宿主侧挂起，故加该组合做双保险，并把教训写进代码注释。

``verify_report`` 通过 ``probe_details`` 将探针 errno、归因说明、filter
sha256 等带进对外证据；CLI 文本页显示 ``JSET 探针`` 行。
**如实边界**：内核无导出已加载 filter 的接口，这是"filter 字节跨源
一致 + 该条件规则被内核真实执行"的组合证据，不是直接读取内核内 filter。

## clone(CLONE_NEW*) 条件拒绝与 clone3 整类拒

``clone`` 是 fork 的实现，不能整类进 denylist（否则普通 fork 与资源轴
探针都失效）；但带 ``CLONE_NEWUSER/NEWNS/NEWPID/NEWNET/...`` 的调用
可能被用来在沙箱内再建 namespace。``build_bpf`` 的
``clone_flags_deny`` 块用 ``JSET`` 判 args[0] 的 CLONE_NEW* 位
（掩码 ``0x7E020000``），命中跳拒绝动作，普通 clone/fork 放行。
BPF 跳转只能向后，所以该块与 ``socket_domain_deny`` 块一起排在
主 ALLOW/DENY 之后，各条件块有独立的 ALLOW 与 DENY 返回。

``clone3(435)`` 的 flags 藏在用户态 ``struct clone_args*`` 里，
classic BPF 只看得到指针 → 整类进 ``CORE_DENY``。

``clone_ns_blocked`` 必需层在沙箱内解析只读挂载的 filter 字节，
核验 ``JEQ(clone) → LD(args[0]) → JSET(掩码与 plan 一致) →
jt 落到拒绝类 RET / jf 落到 ALLOW``；掩码与编号纳入
``plan_digest``，provider 继续做 sha256 跨源比对。
探针安全性见上一节；clone3 / unshare / setns 的整类拒绝由
``deny_syscalls_verified`` 的真实 EPERM 实探针承担。

## 资源轴：设过 → 不能放宽 → 内核真的拒绝

``make_plan`` 显式声明 ``core=0 / nofile=256 / nproc=64 / fsize=256MB``；
其中 fsize 原先只靠宿主继承的 1GB 硬限碰巧生效，属于隐式依赖，现由
计划单一决定并纳入 ``plan_digest``。三层证据递进：

* ``rlimits``：``_apply_rlimits`` 把软/硬限设为同一有限值（"设过"）。
* ``rlimits_locked``：``prlimit64`` 内核探针尝试抬高软/硬限，只认
  EPERM/EACCES/EINVAL/ENOSYS（"不能放宽"）。
* ``resource_limits_effective``：真实对抗并回收干净 —— fork 到上限得
  EAGAIN、开 /dev/null 到上限得 EMFILE、忽略 SIGXFSZ 后稀疏写越界得
  EFBIG（"内核真的拒绝"）。``RLIMIT_CORE=0`` 需故意崩溃才能验证，
  如实跳过且不计入已证实轴，不拿声明冒充证据。

## io_uring 异步绕过面与 rlimits 不可放宽

``CORE_DENY`` 补齐 ``io_uring_setup(425) / io_uring_enter(426) /
io_uring_register(427)``：seccomp 只检查这三个入口 syscall，一旦 ring
建立，提交的 ``IORING_OP_*``（openat/connect/socket/...）不再逐个过
denylist，白名单轴的条件 ``socket(domain)`` 判定也会被绕过。逃逸矩阵以
``io_uring_socket_bypass`` 项真实调用 ``io_uring_setup``，只认内核返回值；
拿到 fd 即判绕过面成立，本机为 EPERM。

``_apply_rlimits`` 把软/硬限设为同一有限值；新增 ``rlimits_locked``
必需层用 ``prlimit64`` 内核探针显式尝试抬高软限与硬限，只认
``EPERM/EACCES/EINVAL/ENOSYS``。刻意不用 ``resource.setrlimit``：
Python 在用户态先抛 ``ValueError(soft>hard)``，不构成内核证据。
该层与 ``rlimits`` 层互补：一个证明"设过"，一个证明"不能再放宽"。

## x32 ABI 高位 nr 拒绝与 filter 字节跨源核验

``build_bpf`` 在 arch 校验之后、逐条 denylist 之前加一条
``JGE X32_SYSCALL_BIT → DENY``：x32 系统调用的 ``seccomp_data.nr`` 带
``0x40000000``，逐条 ``JEQ`` 的 x86_64 编号永远匹配不上，旧布局会让这类
nr 直接落到 ``ALLOW``，等于从另一套 ABI 绕开整个拒绝集。JGE 是无符号
比较，顺带覆盖负 nr 的 u32 读法（>= 0x80000000）。

为了让"规则真的装进这次执行"可核验，provider 把**同一份** filter 字节
既装进 ``--seccomp FD``，又只读挂载进沙箱；guard entry 的
``x32_abi_blocked`` 层在沙箱内解析 classic BPF 指令，确认
``JGE(X32_BIT)`` 存在且跳转落到拒绝类 ``RET``，回传 ``mounted_sha256``；
provider 与宿主侧 ``verify_bpf_layout`` 的 sha256 比对，不一致即
fail-closed。CLI 文本页与 JSON 都显示该跨源结论。

**实测教训（如实记录）**：曾尝试在沙箱内对 x32 编号做真实探针，本机内核
对 x32 号的 ``seccomp_data.arch`` 不等于 ``AUDIT_ARCH_X86_64``，会先被
arch 校验的 ``KILL_PROCESS`` 杀掉整个沙箱（SIGSYS），拿不到 errno 证据且
全部必需层变 missing。因此不把该探针写进自检层，明确记录"真实拒绝由
arch 校验 KILL + JGE 高位拒绝双重承担"；也不把"静态布局正确"冒充成
"内核已加载这份 filter"（后者由 seccomp / deny_syscalls_verified 的
沙箱内实探针共同支撑）。

## 可选 MicroVM 档位与非 Linux 后端的证据面

`core/microvm_probe.py` 提供**能力探测档位**：真实检查 Linux 平台、
`/dev/kvm` 存在且可读写、候选 VMM（firecracker / cloud-hypervisor /
qemu-system-x86_64）及其版本自检，任一环失败即 `available=False` 带 reason。
`backends.py` 把它排在强度降序首位，`auto` 只跳过未通过探测的档位，
`pick_backend("microvm")` 保持 fail-closed。即使能力齐备也明确写出
"MicroVM 启动自检尚未实现, 不宣称后端可用"——二进制能跑不等于能起 VM，
更不等于隔离语义达标；这是防"拿名字冒充能力"的刻意收口。

`SeatbeltSandbox` 同样从单一 root 写探针扩成 `SEATBELT_PROBES` 四探针
（越权写 / 工作区可写 / 网络直连 / 宿主敏感目录读），纯函数
`_evaluate_seatbelt_probes()` 把 stdout 标记映射成逐层结论；`enforced`
只认 `required` 层全部成立，evidence 带 `checks / missing / failed /
profile_digest / verified_platform`。`profile_digest` 与 Linux 侧
`plan_digest` 同口径，把执行用的 profile 内容锚定进证据。

**如实边界**：本机为 Linux，seatbelt 的逐层自检未在 macOS 上实测；回归
只覆盖探针定义、纯函数判定、deny-default profile 语义、digest 敏感性与
非 darwin 的 fail-closed。文档与 evidence 一律标注"未在本机验证"。

## 双网络姿态的完整对抗矩阵

`core/escape_matrix.py` 的探针集按**编译点声明的拒绝集**参数化，不再只有
默认禁网一套：`deny-all` 测 `CORE_DENY + NET_DENY`，`proxy-only` 测
`CORE_DENY + FD_PASS_DENY` 并追加 `socket(AF_INET)` / `socket(AF_INET6)`
两个条件 seccomp 对抗；白名单轴不宣称拒绝 `connect`/`bind`，如实不列入。

判据也收紧：`syscall:*` 项只认 `EPERM/EACCES/ENOSYS`（evidence 带
`strict_errno`），`r == -1` 但 `EBADF`/`EINVAL` 只是"参数无效"，不能冒充
seccomp 挡住了危险动作。`tuan sandbox escape-test --allowed-domain` 可逐次
复现白名单轴矩阵，报告带 `mode` 字段。

**白名单轴仍隔离 netns**：`_build` 曾对 `profile.network` 一律加
`--share-net`，理由是"让 AF_UNIX 代理通道可达"。实测 AF_UNIX socketpair /
路径 socket 不依赖网络命名空间，因此改为仅在
`network and not proxy_only` 时共享；白名单轴保留 `--unshare-all` 的独立
netns，`AF_UNIX` 通道仍可用、`AF_INET` 仍由条件 seccomp 以 EPERM 阻断。
这消除了白名单模式下对宿主网络栈的无谓暴露。

## SCM_RIGHTS fd 传递面：经典 BPF 看不到 cmsg，就整类拒绝

白名单轴的条件 filter 只判定 `socket()` 的 `args[0]`（domain）。若宿主侧把
一个已建好的 `AF_INET` socket fd 经 `recvmsg(SCM_RIGHTS)` 传入沙箱，fd 不经过
`socket()`，参数判定就被绕过。经典 BPF 无法解引用 cmsg 用户态内存，因此不做
"只拦带 SCM_RIGHTS 的 recvmsg" 这种没有内核依据的声明，改为
`FD_PASS_DENY` 整类拒绝 `recvmsg/sendmsg/recvmmsg/sendmmsg`，仅在
`kernel_proxy_only` 轴由编译点并入拒绝集，并由 `scm_rights_blocked` 层在
沙箱内同时核验"声明进了拒绝集"与"内核真的拒绝"。

代价如实写明：AF_UNIX 通道不能用 `sendmsg/recvmsg`（普通
`read/write/send/recv/sendto/recvfrom` 仍可用）。逃逸矩阵的
`scm_rights_fd` 项真实构造一次 fd 传递做对抗，本机为 `EPERM`。

## 宿主 /proc 视图：只覆盖稳定目标，不冒充彻底隔离

外层容器常禁 userns 内挂 `/proc` (`caps.proc_mount=false`)，此时 `--ro-bind / /`
带来的 `/proc` 是**宿主只读视图**，沙箱内可枚举宿主进程。编译点调用
`stable_host_proc_pids()` 给出可稳定覆盖的目标（常驻的 `/proc/1`），provider
在根挂载之后加 `--tmpfs /proc/1`，guard entry 的 `proc_view_hidden` 层在沙箱内
复核 `/proc/1/cmdline` 不可读，且 `/proc/self/status`、`/proc/self/ns/*` 仍可读
（自检所需）。该 pid 清单进入 `GuardPlan` 并纳入 digest，形成
编译点 → 挂载层 → 沙箱内自检 → 报告的单一真值。

**为什么不覆盖全部宿主 pid**（实测教训）：试过把 `/proc` 下所有数字 pid 快照
逐个 `--tmpfs`，短命 pid 目录在挂载前消失会让整个 bwrap 以
`Can't mkdir /proc/<pid>: No such file or directory` 启动失败；且沙箱自身新起的
pid 目录仍会出现，全量快照既脆弱又不能证明彻底隐藏。因此只覆盖常驻目标，
并在 `audit` / `evidence` 里明确写出"其余宿主 pid 与沙箱新 pid 目录仍可见"。
`caps.proc_mount=true` 的内核走 `--proc /proc` 独立 PID 命名空间，无需此层。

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
