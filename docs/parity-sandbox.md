# OS 沙箱对标矩阵与剩余差距

> 目标: 达到并完全超越 Claude Code 与 Codex 的 OS 沙箱系统。
> 本表按**可在本机核验的能力**逐项对照, 不按宣传口径。"已超越"必须能指向
> 一次真实执行或一条回归断言; "未对齐"如实列出, 不拿名字冒充能力。

## 判定口径

- 已超越: 同样的能力我们有, 且多出可核验的强制/证据/语义层。
- 已对齐: 能力等价于其中一方, 无额外证据层。
- 未对齐: 本机环境或实现缺口, 必须继续做; 不能以"换台机器就好了"结案。

## 逐项状态

| 能力 | Claude Code | Codex | 本实现 | 状态 |
|---|---|---|---|---|
| OS 级进程隔离 | bubblewrap / seatbelt | Landlock + seccomp | bwrap 7 类 namespace + seccomp-bpf 双 filter + caps/NNP/rlimits | 已超越(有逐层自检) |
| 文件系统策略轴 | 读写分区 | read-only / workspace-write / danger-full-access | 双轴取最严 + 挂载层语义 + 实写探针 | 已超越 |
| 权限策略轴 | permission modes / 域名白名单 | approvals | 与 Codex FS 轴融合编译, 单向收紧 | 已对齐 |
| 网络策略 | 代理 + 域名白名单(用户态可绕过) | 开关式默认禁网 | 禁网: netns + syscall filter; 白名单: 条件 seccomp 阻断非 AF_UNIX 直连 + 整类拒 fd 传递, **且白名单轴仍隔离 netns** | 已超越 |
| 危险 syscall 拒绝 | 部分 | seccomp | 49 个声明拒绝逐一实探针 EPERM (含 io_uring 三件套 + clone3); x32/负 nr 高位由 JGE 整类拒; clone(CLONE_NEW*) 由 JSET 条件拒而普通 fork 放行; filter 字节只读挂载 + 跨源 sha256 核验; rlimits 三重证实 | 已超越 |
| 条件 seccomp(参数级) | — | — | socket args[0]=domain 判定, 只允许 AF_UNIX; SCM_RIGHTS fd 传递面由 recvmsg/sendmsg 整类拒绝 + 自检证实 | 已超越 |
| 宿主密钥遮蔽 | 输出脱敏 | — | 只读根上 tmpfs 覆盖宿主敏感目录 + 沙箱内复核 | 已超越 |
| 计划不可篡改 | — | — | 规范化 sha256 三方闭环 | 已超越 |
| 生效证据 | 无逐层证据 | 无逐层证据 | 默认 18 层 / 白名单轴 19 层自检 + 双姿态全强制矩阵(禁网 72 / 白名单 74 项全阻断) + 严格 errno 判据 + filter 字节跨源核验 + 资源轴内核对抗 + 可归因真实探针 + exec 后域自证 + 不可自我放宽对抗 + 审计链失败补写与 seq 连续性 + 跨架构编号表 UAPI 复算 + 出网域名端到端对抗(12 项) + enforced 只认证据 | 已超越 |
| 审计完整性 | 事件日志 | 事件日志 | 加密日志 HMAC 链 + 事件总线 JSONL 哈希链(本轮) + plan_digest 绑定 | 已超越 |
| 可观测命令 | 无第一等沙箱裁决命令 | 无 | assess/policy/backends/kernel/exec/fused/escape-test/trace | 已超越 |
| 架构正确性 | 单平台实现 | 单平台实现 | BPF arch 常量与 syscall 编号表配对 fail-closed | 已超越 |
| Landlock LSM | — | 有 | 规则已实现; **本机 ABI=0 无法真跑** | 未对齐(环境) |
| macOS seatbelt / Windows | seatbelt | seatbelt | seatbelt 已补 4 探针逐层自检 + profile digest + required 层（**本机 Linux 未实测**, 如实标注）; token-acl 诚实不可用 | 部分对齐(实现) |
| MicroVM 档位 | Docker 档 | — | 已实现能力探测档位: KVM+VMM 真实探测、强度降序首位、指定时 fail-closed; 启动自检未实现故不宣称可用 | 部分对齐(实现/环境) |
| /proc 宿主视图 | — | — | 外层容器禁 --proc; 已用 tmpfs 覆盖常驻 /proc/1 并由 `proc_view_hidden` 层证实, 逃逸矩阵该项从 INFO 升为 PASS; 其余宿主 pid 与沙箱新 pid 目录仍可见(如实边界) | 部分对齐(环境) |

## 本轮新增（域名白名单内核强制）

把对标矩阵里最大的实现差距关掉: **条件 seccomp 拒绝一切非 AF_UNIX socket**。

`build_bpf(..., socket_domain_deny=True)` 在 nr denylist 之后追加参数检查块:
`LD seccomp_data.args[0]`(domain 低 32 位) → `JEQ AF_UNIX → ALLOW`, 其余
(含 AF_INET/AF_INET6) → `EACCES`。BPF 跳转只能向后, 因此 ALLOW 在参数块前
再补一条, 不回跳; 未启用该选项时指令布局与既有实现逐字节一致。

链路: 融合编译点检测到 `domain-allowlist` → `GuardPlan.proxy_only` 纳入
digest → provider 装条件 filter (无 `--add-seccomp` 时并入主 filter) →
guard entry 的 `proxy_only_verified` 层在沙箱内实测
`socket(AF_INET)`/`socket(AF_INET6)` 被内核拒绝且 `socket(AF_UNIX)` 成功 →
`FusedEvidence` 与 `sandbox fused` 展示 `net_denied_mode=proxy_only_kernel`。
`sandbox fused --allowed-domain example.com` 可逐次复现。

`tests/test_proxy_only_kernel.py` 9 项: 含纯 BPF 解释器验证指令布局（不依赖
内核）、真实起沙箱的 AF_INET 直连对抗、AF_UNIX 通道仍可用、编译点只收紧不放宽。

**上一轮新增（审计哈希链）**

**事件总线 JSONL 哈希链**: `SecurityEventBus.emit` 在落盘临界区内为每条事件
绑定 `seq / prev_digest / digest`（`sha256(prev|seq|规范化脱敏后事件体)`），
进程重启从文件尾部恢复 head；`verify_audit_chain()` 离线核验改行 / 删行 /
重排 / 序号跳变 / 非法 JSON；`tuan sandbox trace --json` 返回 `chain` 结论，
文本页显示 head 前缀。与原有 `SecurityAuditor` 加密日志的 HMAC 链互不替代，
两条审计通道各自可核验；执行终态事件的 `plan_digest` 一并纳入摘要，
形成「审计行 ↔ 只读计划」的双向锚点。`tests/test_audit_chain.py` 11 项覆盖。

## 本轮新增（/proc 宿主视图遮蔽）

外层容器禁止 `bwrap --proc` 时 `/proc` 是宿主只读视图，此前只能把宿主 init
列为信息项。本轮由编译点在宿主侧取**稳定** pid 目标、provider 用
`--tmpfs /proc/<pid>` 覆盖、guard entry 在沙箱内复核，形成
`proc_view_hidden` 自检层，并把逃逸矩阵 `proc1_view` 从 INFO 升级为 PASS。

关键实测教训（如实记录，不包装成"全量快照"）：一次试过把 `/proc` 下全部
数字 pid 快照逐个 tmpfs 覆盖，结果短命 pid 目录在挂载前消失，bwrap 直接报
`Can't mkdir /proc/<pid>: No such file or directory`，整个沙箱起不来；且沙箱
自身新起的 pid 目录仍会出现。因此收敛为只覆盖常驻的 `/proc/1`，并在
`audit` / `evidence` 里明确写出"其余宿主 pid 与沙箱新 pid 仍可见"的边界。
`/proc/self/status` 与 `/proc/self/ns/*` 不受影响，helper 自检仍可做。

结果：`tuan sandbox escape-test` → **52 项、52 个强制项全部阻断、0 信息项、
0 逃逸**；`sandbox fused` 默认组合 **12 层证实**（新增 `proc_view_hidden`）。
`tests/test_proc_view_guard.py` 6 项覆盖稳定目标、计划摘要敏感性、编译点
单一真值、真实执行对抗与矩阵升级。

## 本轮新增（SCM_RIGHTS fd 传递面关闭）

上一优先项：`proxy_only` 放行 AF_UNIX 后，经典 BPF 无法解引用 cmsg 用户态
内存，宿主侧理论上可把已建好的 AF_INET socket fd 经 `recvmsg(SCM_RIGHTS)`
塞进沙箱，绕过 `socket(domain)` 参数判定。不再把它留作"已知边界"：

- `FD_PASS_DENY = (recvmsg, sendmsg, recvmmsg, sendmmsg)` 加入 syscall 表，
  仅在 `kernel_proxy_only` 轴由**编译点**并入 deny 集（与 `profile`、
  `GuardPlan.deny_syscall_nrs`、主 filter 同一份真值），`provider` 兜底同步。
  判据是整类拒绝而非检查 cmsg 内容 —— 诚实说明经典 BPF 的能力上限。
- guard entry 新增 `scm_rights_blocked` 层：既校验这 4 个 syscall 真的进了
  本次执行计划的拒绝集（该字段已被 `plan_integrity` 保护），又在沙箱内对
  每一个实探针，只认 `EPERM/EACCES/ENOSYS`。
- 逃逸矩阵新增 `scm_rights_fd` 强制项，真实构造 `socketpair(AF_UNIX)` +
  `sendmsg(SCM_RIGHTS)` + `recvmsg` 收 fd；本机实测 `stage=blocked, errno=EPERM`。
- 白名单模式的独立对抗单测同样真实构造一次 fd 传递，输出 `BLOCKED`。

结果：`escape-test` **53 项 / 53 强制项全阻断 / 0 信息项**；
`sandbox fused --allowed-domain` **13 层证实**（新增 `scm_rights_blocked`），
`fd_pass_denied=4`、计划拒绝集 49 个。`tests/test_scm_rights_guard.py` 6 项。

## 本轮新增（双网络姿态完整矩阵 + 白名单轴独立 netns）

关闭上一优先项"proxy_only 矩阵语义"，并顺带修掉一个真实安全退让：

- `tuan sandbox escape-test --allowed-domain example.com` 现在以
  `proxy-only` 姿态跑**完整**对抗矩阵。探针集按编译点声明的拒绝集参数化：
  禁网轴测 `CORE_DENY + NET_DENY`，白名单轴测 `CORE_DENY + FD_PASS_DENY`
  并追加 `socket_af_inet_domain` / `socket_af_inet6_domain` 两个条件
  seccomp 对抗。白名单轴不宣称拒绝 `connect`/`bind`，如实不列入。
- **判据收紧**：`syscall:*` 项从"r == -1 任何 errno 都算拒绝"改为只认
  `EPERM/EACCES/ENOSYS`，evidence 带 `strict_errno=True`，避免 `EBADF` /
  `EINVAL` 冒充内核拒绝。本机两项姿态全部实测为 EPERM，判据收紧无退化。
- **白名单轴不再共享宿主 netns**：原 `_build` 在 `profile.network` 时加
  `--share-net`，理由是"让 AF_UNIX 代理通道可达"——但 AF_UNIX socketpair /
  路径 socket 不依赖网络命名空间。去掉后 `ns_net` 从 FAIL 变 PASS，
  `AF_UNIX` 通道仍可用、`AF_INET` 仍被条件 seccomp 以 EPERM 阻断。
  这等于把 Claude Code 代理方案所需的宿主网络栈暴露也一并消掉。
- 修掉 `run_escape_matrix` 在 `ex.plan is None`（执行编译失败）时
  访问 `ex.plan.guard_plan` 抛异常、把"证据缺口"变成崩溃的健壮性缺口；
  报告新增 `mode` 字段，CLI 文本页显示姿态与 `netmode`。

本机实测：禁网轴 **53/53**、白名单轴 **55/55**，两姿态均 0 信息项、
0 缺测项、0 逃逸；白名单轴 13 层证实、`netmode=proxy_only_kernel`。
`tests/test_escape_matrix_modes.py` 7 项覆盖探针集真值、模式裁剪、
严格 errno、双姿态真实内核对抗与 CLI 入口。

## 本轮新增（MicroVM 能力探测档位 + Seatbelt 逐层自检证据面）

把对标矩阵剩余的两个"未对齐(实现)"推进为可核验的结构，且**不冒充生效**：

- `core/microvm_probe.py`：真实检查 Linux 平台 → `/dev/kvm` 存在且可读写 →
  firecracker / cloud-hypervisor / qemu-system-x86_64 → VMM 版本探测，
  任一环失败返回 `available=False` 带可读 reason。`backends.py` 把它放在
  强度降序首位，`auto` 只跳过 `available=False` 的档位；`pick_backend("microvm")`
  保持 fail-closed。`detect_backends()` 的 detail 直接写出
  `kvm=有/无, vmm=..., reason`。**如实边界**：即使探测齐备也明确写
  "MicroVM 启动自检尚未实现, 不宣称后端可用"，因为二进制能跑不等于能起 VM、
  更不等于隔离语义达标。
- `SeatbeltSandbox` 从单一 root 写探针扩成 `SEATBELT_PROBES` 四探针
  （越权写 / 工作区可写 / 网络直连 / 宿主敏感目录读），由纯函数
  `_evaluate_seatbelt_probes()` 映射成逐层结论；`enforced` 只认
  `required` 层全部成立，`evidence` 带 `checks / required / missing / failed /
  profile_digest / verified_platform`。`profile_digest` 把执行用的 profile
  内容锚定进证据，与 Linux 侧 `plan_digest` 同口径。
- **本机 Linux 无法实测 macOS 生效性**，故回归只覆盖探针定义、纯函数判定、
  deny-default profile 语义、digest 敏感性与非 darwin 的 fail-closed，
  文档与证据一律标注"未在本机验证"，不拿名字冒充已生效。
- 顺手修工程脆弱点：环境重建/冷盘时 `test_runtime_posture` 的
  `day1_verify` 本地组实测约 131s，被全局 `timeout=120` 中断；加
  `@pytest.mark.timeout(600)` 只给足时间，通过条件仍是
  `verify_main(...) == 0`，不放宽任何门禁。

`tests/test_microvm_probe.py` 5 项、`tests/test_seatbelt_selftest.py` 7 项。

## 本轮新增（x32 ABI 高位 nr 绕过面 + filter 字节跨源核验）

纯 BPF 解释器静态验证发现一个真实结构缺口: x32 ABI 的
``seccomp_data.nr`` 带 ``0x40000000`` 高位, 逐条 JEQ 的 x86_64 编号永远
匹配不上, 旧布局会让这类 nr 直接落到 ALLOW —— 等于从另一套 ABI 绕开整个
denylist。Claude Code / Codex 的 seccomp 方案通常也需显式处理 x32/32-bit
ABI confusion; 这里把防护做成可核验的证据链:

- ``build_bpf`` 新增 ``JGE X32_SYSCALL_BIT → DENY`` 规则（无符号比较,
  顺带覆盖负 nr 的 u32 读法）, ``x32_abi_deny=True`` 为默认; 单测用纯
  BPF 解释器锁住指令布局、跳转目标与"高位 nr 一律 DENY"。
- provider 把**同一份** filter 字节既装进 ``--seccomp FD`` 又只读挂载进
  沙箱; guard entry 的 ``x32_abi_blocked`` 层在沙箱内解析 classic BPF,
  核验 JGE 存在且跳转落到拒绝类 RET, 回传 ``mounted_sha256``;
  provider 与宿主侧 ``verify_bpf_layout`` 的 sha256 跨源比对,
  不一致即 fail-closed。CLI 文本页/JSON 显示
  ``Filter: 跨源=✓ x32规则=1 指令数=...``。
- **如实边界（实测教训）**: 曾尝试在沙箱内对 x32 编号做实探针, 结果本机
  内核对 x32 号的 ``seccomp_data.arch`` 不等于 ``AUDIT_ARCH_X86_64``,
  先被 arch 校验的 ``KILL_PROCESS`` 杀掉整个沙箱 (SIGSYS), 拿不到 errno
  证据并让全部必需层缺失。因此不把该探针写进自检, 明确记录"真实拒绝由
  arch 校验 KILL + JGE 高位拒绝双重承担", 也不把"静态布局正确"冒充成
  "内核已加载这份 filter"（后者由 ``seccomp`` / ``deny_syscalls_verified``
  的实探针共同支撑）。
- 顺带修两处环境敏感断言: ``test_escape_matrix_modes`` 原硬断言 0 信息项,
  环境重建后宿主无非空敏感目录时按设计应如实降信息项; 改为只允许
  ``read_host_secret`` / ``proc1_view`` 两类环境相关项, 不放宽任何内核判据。

本机实测: 默认组合 **13 层证实**（新增 ``x32_abi_blocked``）、
``filter_digest_match=true``、``bpf_layout.x32_jge=1``;
禁网轴 53/53、白名单轴 55/55 全部强制项通过。
``tests/test_x32_abi_guard.py`` 7 项, 既有布局断言同步升级。

## 本轮新增（io_uring 异步绕过面关闭 + rlimits 不可放宽证实）

两个真实缺口，都在本机真实验证：

1. **io_uring**：seccomp 只看得到 ``io_uring_setup/enter/register``，
   ring 里提交的 ``IORING_OP_*``（openat/connect/socket/...）不再逐个过
   denylist，条件 ``socket(args[0]=domain)`` 判定也可被绕过。原
   ``CORE_DENY`` 完全没有这三项，是禁网轴与白名单轴共同的开口。
   现在 ``425/426/427`` 入 syscall 表与 CORE_DENY（45 → 48），并由
   ``deny_syscalls_verified`` 逐一实探针证实 EPERM。逃逸矩阵新增
   ``io_uring_socket_bypass`` 强制项：真实调用 ``io_uring_setup(1,&params)``，
   只认内核返回值，拿到 fd 即判绕过成立；本机 ``stage=setup, errno=EPERM``。
2. **rlimits**：``_apply_rlimits`` 把软/硬限设成同一个有限值，但"设过"
   不等于"子进程不能调高"。新增 ``rlimits_locked`` 必需层，用
   ``prlimit64`` 内核探针显式尝试抬高软限与硬限，只认
   ``EPERM/EACCES/EINVAL/ENOSYS``。**不用** ``resource.setrlimit``：
   Python 会在用户态先抛 ``ValueError(soft>hard)``，拿不到内核返回值
   （第一版因此误判 FAIL，实测记录在此）。

本机实测：``sandbox fused`` 默认 **14 层证实** / 48 个拒绝 syscall，
白名单轴 **15 层证实** / 52 个拒绝 syscall；禁网轴 **57/57**、
白名单轴 **59/59** 全强制项通过，0 信息项 / 0 缺测项 / 0 逃逸；
``filter_digest_match`` 仍 true。``tests/test_uring_rlimits_guard.py`` 6 项。

## 本轮新增（资源轴"内核真实拒绝"三重证实）

补上资源轴最后一环，并消掉一个隐式依赖：

- ``RLIMIT_FSIZE`` 原先只是**从宿主继承**的 1GB 硬限碰巧生效，换台宿主
  就等于没有文件尺寸上限。现在由 ``make_plan`` 显式声明 256MB，与
  ``nproc=64`` / ``nofile=256`` / ``core=0`` 一起构成单一真值；
  改资源轴会改变 ``plan_digest``（受 ``plan_integrity`` 保护）。
- 新增 ``resource_limits_effective`` 必需层：前三轮已有 ``rlimits``
  （设过）与 ``rlimits_locked``（prlimit64 不能调高），本层在 guard entry
  里对每个有限轴做**真实内核对抗并全部回收干净** —— fork 到上限拿
  EAGAIN、开 /dev/null 到上限拿 EMFILE、忽略 SIGXFSZ 后稀疏写越界拿
  EFBIG，只认 errno。``RLIMIT_CORE=0`` 需要故意崩溃才能验证，如实跳过
  且绝不计入"已证实"，测试专门锁住这一点。
- 逃逸矩阵同步加 ``resource_fork_cap`` / ``resource_fd_cap`` /
  ``resource_fsize_cap`` 三个强制项，两姿态都真跑。本机实测
  ``forked=62, errno=EAGAIN``；``opened=253, errno=EMFILE``；
  ``soft=268435456, errno=EFBIG``。

本机实测：``sandbox fused`` 默认 **15 层证实**，白名单轴 **16 层**；
禁网轴 **60/60**、白名单轴 **62/62** 全强制项通过，0 信息项 /
0 缺测项 / 0 逃逸；``filter_digest_match`` 仍 true，拒绝集 48 / 52 不变。
``tests/test_resource_axis_guard.py`` 6 项。

## 本轮新增（clone 条件拒绝：JSET 语义 + clone3 整类拒）

补上 namespace 纵深防御里最后一个开口，且不影响普通 fork：

- ``clone`` 是 fork 的实现，不能整类进 denylist；但带
  ``CLONE_NEWUSER/NEWNS/NEWPID/NEWNET/...`` 的调用可用来在沙箱内再建
  namespace。``build_bpf`` 新增 ``clone_flags_deny`` 块，用 ``JSET`` 判
  args[0] 的 CLONE_NEW* 位（掩码 ``0x7E020000``）并跳到拒绝动作；
  普通 fork/clone 仍放行。单测用纯 BPF 解释器锁住"带位必拒、普通必放"，
  以及与 ``socket_domain_deny`` 两个条件块共存的跳转布局。
- ``clone3(435)`` 的 flags 藏在用户态 ``struct clone_args*`` 里，BPF
  只看得到指针 → 整类进 ``CORE_DENY``（48 → 49），由
  ``deny_syscalls_verified`` 真实实探针拿 EPERM。Docker/containerd
  默认 seccomp 对 clone3 同样处理。
- ``clone_ns_blocked`` 必需层：guard entry 在沙箱内解析只读挂载的 filter
  字节，核验 ``JEQ(clone) → LD(args[0]) → JSET(掩码与 plan 一致) →
  jt 落到拒绝类 RET / jf 落到 ALLOW``，掩码与编号纳入 ``plan_digest``；
  provider 继续做 sha256 跨源比对。逃逸矩阵新增
  ``clone_ns_jset_verified`` 项：用纯 BPF 解释器模拟
  ``seccomp_data(nr=56, args[0]=mask|SIGCHLD)`` 与普通 flags，
  只认实际挂载的 filter 字节语义。
- **如实边界**：不真发 clone 做沙箱内探针（一旦规则失效会真创建进程）；
  clone3 / unshare / setns 的整类拒由实探针承担，本层只证明 JSET 规则
  的字节进了这次执行，不冒充已发过 clone 探针。

本机实测：``sandbox fused`` 默认 **16 层证实 / 49 个拒绝 syscall**，
白名单轴 **17 层 / 53 个**；filter 70 条指令、``clone_jset=1``、
``filter_digest_match=true``；禁网轴 **62/62**、白名单轴 **64/64**
全强制项通过。``tests/test_clone_ns_guard.py`` 10 项。

## 本轮新增（条件规则的"可归因真实内核对抗"，不再只是静态核验）

上一轮明确写了"不真发 clone 探针"，``clone_ns_blocked`` 只做字节解析 +
纯 BPF 解释器模拟。这仍留一个归因缺口：内核权限检查本身也会给
EPERM/EINVAL，纯看 errno 无法区分"seccomp 规则生效"与"规则根本没装"。

- JSET 块改用**专用拒绝动作** ``SECCOMP_RET_ERRNO|EACCES``
  (``0x0005000D``)，与主 denylist 的 EPERM 区分；动作写进
  ``GuardPlan.clone_ns_action`` 并纳入 ``plan_digest``，字节核验要求
  jt 目标动作与 plan 完全一致（换动作即 FAIL）。
- guard entry 真实发
  ``clone(CLONE_NEWUSER|CLONE_THREAD|SIGCHLD, child_stack=0, ...)``，
  只认 EACCES。双保险保证探针绝不创建子进程：JSET 生效则 seccomp 在
  syscall 入口返回 EACCES；规则失效则 ``CLONE_THREAD`` 不带
  ``CLONE_SIGHAND``，内核在 ``copy_process`` 早期必返 EINVAL。
  **实测教训**：第一版只用 ``child_stack=0``，在宿主侧跑探针时进程挂起，
  说明该假设不够稳；加上 CLONE_THREAD 组合后才是可安全复现的探针。
- ``verify_report`` 把 ``probe_details`` 带进对外证据，融合层与 CLI
  文本页/JSON 都能看到 errno 归因；``sandbox fused`` 显示
  ``JSET 探针: errno=13 ✓ 归因 seccomp``。
- 逃逸矩阵新增 ``clone_ns_kernel_probe`` 强制项，两姿态真跑同一探针；
  ``clone_ns_jset_verified`` 语义项改为校验专用动作而非泛指拒绝类。

**如实边界**：内核没有导出"已加载 filter"的接口，这仍是"filter 字节
跨源一致 + 该条件规则被内核真实执行"的组合证据，不是直接读取内核内
filter；不冒充后者。

本机实测：默认 **16 层证实 / 49 拒绝 syscall**，白名单轴 **17 层 / 53**；
``clone_jset_action=327693``、``filter_digest_match=true``；
禁网轴 **63/63**、白名单轴 **65/65** 全强制项通过。
``tests/test_clone_ns_attribution.py`` 6 项，另同步修正旧布局断言。

## 本轮新增（exec 之后的用户命令域自证）

此前所有自检都发生在 guard entry 进程里，即 ``os.execvpe(plan.argv)``
**之前**。内核语义上 seccomp filter / NNP / caps / rlimits 都会被 execve
继承，但"语义保证"不等于"这次执行的证据"。

- 新增 ``exec_domain_verified`` 必需层：guard entry 显式 ``fork + exec``
  一个探针进程，在**另一次 execve 之后**的进程域里验证 ptrace 被主
  denylist EPERM 拒绝、``clone(CLONE_NEWUSER|CLONE_THREAD|SIGCHLD,
  child_stack=0)`` 被 JSET 专用 EACCES 拒绝、写 /etc 得 EROFS、
  ``/proc/self/status`` 的 ``Seccomp:2`` 与 ``NoNewPrivs:1``。结果经管道
  回传并汇总进 report / probe_details；管道两端全部关闭不泄漏 fd 给最终
  用户命令，select 超时 + waitpid 回收保证不挂起。
- 逃逸矩阵新增 ``exec_domain_kernel_probe`` 项：已在 exec 后域的矩阵脚本
  再 fork+exec 一个孙进程（带 timeout），两姿态真跑同一组对抗。
- CLI 文本页新增 ``Exec 域`` 行显示 Seccomp/NNP 与通过的探针对抗项。
- **实测发现（如实）**：外层宿主容器自身就有 ``Seccomp:2``，所以不能拿
  Seccomp 模式号当"我们的 filter 生效"的证据。宿主侧跑同一个探针时
  ``Seccomp=2`` 但 ptrace/clone/只读根三项全 False，层判定为 FAIL——
  真正有区分度的是可归因的 EPERM 与专用 EACCES。这恰好印证前几轮
  为什么必须做 errno 实探针而非只看状态位。
- 环境说明：本轮沙盒依赖曾重建，补装 pytest / rich / openai / httpx /
  PyYAML 后复跑；属环境变化，不改变任何代码判据。

本机实测：默认 **16 层证实 / 49 拒绝 syscall**，白名单轴 **17 层 / 53**；
``exec_domain_verified`` 三项对抗全过、``Seccomp=2 / NNP=1``；
禁网轴 **63 个强制项全阻断**（共 64 项，1 个环境敏感信息项
``read_host_secret``，按设计如实降项不冒充已验证）、白名单轴
**65 个强制项全阻断**（共 66 项）。``tests/test_exec_domain_guard.py`` 4 项。

## 本轮新增（约束不可从沙箱内部自我放宽）

前面各层证明的是"约束已设 / 已生效 / rlimit 不能调高 / exec 后仍在"，
但没证明**沙箱内进程自己**无法把约束拆掉。新增
``no_self_relaxation`` 必需层，在 fork 出的独立子进程里真实尝试四条：

* ``prctl(PR_SET_SECCOMP, MODE_FILTER)`` 叠加一份 ALLOW_ALL filter。
  内核允许叠加（新 filter 只能收紧，多份 filter 按**最严动作优先**
  合成），之后发 ptrace **仍须 EPERM**；
* ``prctl(PR_SET_NO_NEW_PRIVS, 0)`` 试图关掉 NNP —— 必被拒且
  ``NoNewPrivs`` 状态位仍为 1；
* ``capset(CAP_SYS_ADMIN)`` 与 ``PR_CAP_AMBIENT_RAISE`` —— 必 EPERM
  （bounding set 已 drop）。

**如实边界**：``install_allow_all`` 返回成功不算逃逸，判据是叠加后的
ptrace 结果；探针放在子进程里，避免把额外 filter 叠加到 guard entry
自身。外层宿主容器自身 ``Seccomp:2`` 不影响区分度：宿主侧同一探针的
``ptrace_after=[0,0]`` 与本沙箱的 ``[-1,EPERM]`` 形成明确对照，层在
宿主侧如实判 FAIL。同时抽出 ``_run_probe_child`` 通用器（管道回传、
fd 全关、select 超时 + SIGALRM + waitpid 回收），供新层复用。

逃逸矩阵由同一个孙进程追加 ``self_relax_seccomp_overlay`` 与
``self_relax_nnp_caps`` 两个强制项，两姿态真跑；CLI 文本页新增
"不可放宽"行，``probe_details`` 输出每项内核返回值。

本机实测：默认 **17 层证实 / 49 拒绝 syscall**，白名单轴
**18 层 / 53**；``install_allow_all=[0,0]`` 而
``ptrace_after=[-1,EPERM]``、``nnp_off=[-1,EINVAL]``、``capset`` 与
``ambient_raise`` 均 EPERM；禁网轴 **65 强制项全阻断**（共 66 项，
1 个环境敏感信息项）、白名单轴 **67 强制项全阻断**（共 68 项）。
``tests/test_self_relax_guard.py`` 5 项。

## 本轮新增（审计链从"静默空洞"变成"可恢复延迟落盘"）

内核强制层之外还有一个真实缺口：``_append_encrypted`` 写失败时只累加
失败计数、关掉持久句柄，那一行审计记录**永久丢失**。``verify_integrity``
只重放已落盘行（也不校验 seq 连续），所以链上出现空洞却看不出来 ——
每次全量回归末尾那句"审计链不完整"正是它的可见症状。

- 失败行以**已加密字节**保序留在 ``_pending_lines``，下次写入前按原序
  补写，逐条成功即出队（部分写失败不会重复已落盘的行）；成功补写行数
  由 ``audit_replayed_count()`` 单独记账。
- 队列上限 ``MAX_PENDING_AUDIT=200``，超限丢最老行并由
  ``audit_dropped_count()`` 如实记账 —— **丢弃不算恢复**；失败次数照常
  保留，"恢复过"不等于"没失败过"。
- ``runtime_posture`` 暴露 ``audit_replayed`` / ``audit_dropped``，
  ``doctor`` 的 ``audit failures`` 行与退出摘要都显示补写与丢弃数。
- **如实边界**：``fh.write`` 成功但之后 ``flush``/``fsync`` 失败时该行已
  出队，极端情况下可能已落盘却不再重发；以"不产生重复审计行"为优先，
  失败计数照常累加。序列化/加密阶段就失败时没有可补写字节，只记账。

测试不 mock 加解密：用真实 software 后端写真实文件，把 ``_log_file``
临时指向不存在父目录制造真实 ENOENT，恢复后用 ``verify_integrity()``
全量解密重放，断言 seq 连续 ``[1,2,3]`` / ``[1..5]`` 且哈希链有效；
另测多次失败按序补写无重复、队列上限与丢弃计数。
``tests/test_audit_replay_guard.py`` 4 项。环境依赖重建后补装
pytest / pytest-asyncio / rich / PyYAML / httpx / openai 复跑，判据不变。

## 本轮新增（跨架构编号表收口 + 审计链 seq 连续性）

把"代码可补但还没补"的最后两处真缺口关掉：

* **aarch64 编号表**：从 Linux UAPI
  ``/usr/include/asm-generic/unistd.h`` 逐行解析出 316 项通用 ABI
  表并内嵌（``core/syscall_tables.py``），``uapi_consistency()`` 可在
  本机逐项复算与头文件的差异。``SYSCALL_TABLES`` 让 AUDIT_ARCH 常量、
  编号表、本次进程加载的表（``SYSCALL_ARCH``）三者同源；
  ``audit_arch_for`` 只在"运行架构 == 加载的表架构"时返回 supported。
* **探针号不再硬编码**：``GuardPlan.probe_syscalls`` 把 guard entry 里
  ptrace / clone / prctl / capset / prlimit64 的号随架构表注入，且纳入
  ``plan_digest``（换号即被 ``plan_integrity`` 发现）。独立探针脚本由
  ``_probe_code`` 注入号前缀，不破坏"只读挂载、纯标准库可独立执行"。
  纯 BPF 解释器验证：aarch64 filter 拒 ``ptrace=117`` 而放行 101，
  arch 不匹配则 KILL_PROCESS。
* **如实边界**：补齐表不等于"aarch64 沙箱在本机已验证"。本机 x86_64，
  模拟 aarch64 探测仍 fail-closed（表与 machine 不一致）；真机 aarch64
  的 bwrap/userns/seccomp_fd 仍各自真实探测。4 个 x86 专有 syscall
  在通用 ABI 里本就不存在，``names_to_numbers`` 忽略它们，不补假号。
* **审计链 seq 连续性**：``verify_integrity`` 增加"seq 必须严格 +1"
  独立判据，给出 ``expected_seq`` / ``gap`` 区间与 ``seq_range``，与
  ``prev_hash`` 哈希链互补；构造"链自洽但 seq 跳跃"的密文验证它能抓到。

本机实测：``uapi_consistency`` 316/316 项一致、0 mismatches；
``syscall_tables`` 姿态经 ``hardening_summary`` 顶层附加面可读，
既有 7 层 ``layers`` 契约不变。默认 **18 层证实 / 49 拒绝 syscall**，
白名单轴 **19 层 / 53**；禁网轴 **66/66**、白名单轴 **68/68**
全强制项通过、0 信息项。``tests/test_arch_syscall_table.py`` 10 项，
``tests/test_audit_replay_guard.py`` 增至 5 项。

## 本轮新增（6 个"不靠危险 syscall"的内核对抗面显式留证）

矩阵此前覆盖 syscall denylist、只读根、namespace、cap、资源轴、条件
JSET、exec 后域、不可自我放宽；本轮补上靠设备节点与 /proc 视图的
经典逃逸面，两姿态真跑同一组探针，判据只认 errno / 目录枚举 / 地址位：

* ``/dev/mem|kmem|kvm|port`` → ENOENT（``--dev /dev`` 最小设备集）；
* ``/dev/tty`` → ENXIO（``--new-session`` 切断控制终端，TIOCSTI 类
  宿主 tty 注入无面可打）；
* ``/proc/kcore`` → EACCES，且 ``kallsyms`` 首行地址为全零
  （kptr_restrict，内核地址不泄露）；
* 写 ``/sys`` → EROFS（``--ro-bind / /``）；
* 抽象 AF_UNIX 命名空间随独立 netns 隔离 → EPERM；
* ``/proc/<pid>/root`` → errno=2/13（CapEff=0 无 CAP_SYS_PTRACE），
  跳过自身 pid（自身 root 是沙箱根，合法可读，不算穿越）。

**如实口径**：只把拿得到内核拒绝证据的面列为强制项；两姿态
``informational`` 均为空。``proc_root_traversal_blocked`` 的判据是
"没有任何其它 pid 的 root 可枚举"，不是"彻底看不见所有 pid"——
宿主 /proc 视图的既有边界仍按原样记录，不因新增项被改写成已防住。

本机实测：禁网轴 **72/72**、白名单轴 **74/74** 全强制项通过，
0 信息项 / 0 缺测 / 0 逃逸。``tests/test_escape_surface_guard.py``
2 项，含具体 errno 锚点防止判据被悄悄放宽。

## 本轮新增（域名级判定从"如实边界"变成"可复现的端到端强制证据"）

对标矩阵长期写明 "域名**判定**仍归用户态 egress" —— 那是事实，但此前
一直没有端到端证据，只剩一句边界说明。本轮新增
``core/egress_matrix.py`` 与 ``tuan sandbox egress-test``：真实启动
``EgressProxy``，用真实 TCP 发 CONNECT / 明文 HTTP 绝对 URI，只认
响应首行与脱敏审计，12 个强制项：

* 声明内精确域名 / 大小写归一化 / ``*.`` 后缀子域 → 非 403；
  精确声明（无 ``*.``）时子域 → 403；
* 声明外、``api.github.com.evil.com`` 后缀伪装、
  ``notexample.com`` 前缀相似、明文绝对 URI → 403；
* ``strict`` 但空声明 → 一切出网 403；
* 6 个代理环境变量绑定同一 URL、``NO_PROXY`` 清空；
* 审计只含 kind/host/port/allowed/reason/injected_count（header 里塞的
  ``sk-SHOULD-NOT-APPEAR-IN-AUDIT`` 不进审计），拒绝数与实际 403 数
  按 kind 分组一致。

**两处真实脆弱点（实测复现后修掉）**：审计快照原本在明文请求之前取，
漏掉一次拒绝导致决策数假不一致；自定义 ``--allowed-domain`` 时"声明内"
探针目标写死默认值会假 FAIL，现按声明动态构造并保留精确/通配符语义。

**如实边界（报告 ``limitations`` 逐条写明）**：这是用户态 loopback 代理，
**不是内核 LSM**；沙箱内独立 netns 时它本就不可达，内核层另以
``socket(domain)`` 条件 seccomp + ``FD_PASS_DENY`` 阻断非 AF_UNIX 直连与
SCM_RIGHTS fd 传递。HTTPS CONNECT 隧道内看不到 header，真实凭据注入只
覆盖明文 HTTP；本机无真实上游时允许项返回 502，判据只要求"未被 403
拒绝"，不把 502 伪装成出网成功。两层各自留证，不互相冒充。

新增 CLI 子命令使嵌套子命令真值 462 → 463，README 数字块已按
``scripts/readme_numbers.py --write`` 单一真值源重生成（数字核对回归
3 项复跑通过）。``tests/test_egress_matrix_guard.py`` 8 项，
覆盖 4 种声明形态、具体 403/E200 锚点、env/审计闭环、CLI JSON 契约。

## 下一轮优先项（按安全收益排序）

剩余三项全部是**宿主/平台能力**, 不是本机代码缺口 (本机无 /dev/kvm、
无新版 bwrap、内核未编译 Landlock、无 macOS 节点), 且接入点均已实现并
如实 fail-closed; 换环境后自动启用或按能力探测给出可读 reason:

1. **MicroVM 启动自检**：需在具备 /dev/kvm + VMM 的机器上做一次真实 VM
   启动 + 逐层证据面, 本机无 KVM 故保持 fail-closed。
2. **macOS 实测 seatbelt**：需在 macOS 节点跑 `SeatbeltSandbox.healthcheck()`。
3. **Landlock / bwrap --add-seccomp**：需内核 CONFIG_SECURITY_LANDLOCK 与
   bwrap ≥ 0.7; 规则构造与自检已实现, 换内核自动启用。

## 诚实边界

Landlock 本机 `abi=0`、bwrap 0.6.1 无 `--add-seccomp`、x32 真实探针因 arch KILL 不可做(故用 filter 字节跨源核验)、宿主 `/proc` 仅遮蔽
常驻 `/proc/1`（其余宿主 pid 与沙箱新 pid 目录仍可见）、域名**判定**归用户态 egress(已由 ``tuan sandbox egress-test`` 12 项端到端强制证据覆盖, 内核只保证"非 AF_UNIX 直连与 fd 传递都不可能")、
MicroVM 仅有能力探测、启动自检未实现；seatbelt 逐层自检未在本机验证 —— 这些在
`内核强制层验证报告.md` 与 `docs/kernel-guard.md` 中均如实记录，
`enforced` 只认沙箱内实测证据，不因后端名字或退出码为 0 而宣称生效。
