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
| 网络策略 | 代理 + 域名白名单 | 开关式默认禁网 | 禁网: netns + syscall filter; 白名单: 用户态 egress | 部分对齐 |
| 危险 syscall 拒绝 | 部分 | seccomp | 45 个声明拒绝逐一实探针 EPERM | 已超越 |
| 宿主密钥遮蔽 | 输出脱敏 | — | 只读根上 tmpfs 覆盖宿主敏感目录 + 沙箱内复核 | 已超越 |
| 计划不可篡改 | — | — | 规范化 sha256 三方闭环 | 已超越 |
| 生效证据 | 无逐层证据 | 无逐层证据 | 11 层自检 + 52 项逃逸矩阵 + enforced 只认证据 | 已超越 |
| 审计完整性 | 事件日志 | 事件日志 | 加密日志 HMAC 链 + 事件总线 JSONL 哈希链(本轮) + plan_digest 绑定 | 已超越 |
| 可观测命令 | 无第一等沙箱裁决命令 | 无 | assess/policy/backends/kernel/exec/fused/escape-test/trace | 已超越 |
| 架构正确性 | 单平台实现 | 单平台实现 | BPF arch 常量与 syscall 编号表配对 fail-closed | 已超越 |
| Landlock LSM | — | 有 | 规则已实现; **本机 ABI=0 无法真跑** | 未对齐(环境) |
| 域名白名单内核强制 | 用户态代理(可绕过) | 开关式 | 用户态 egress; 未做内核级直连阻断 | 未对齐(实现) |
| macOS seatbelt / Windows | seatbelt | seatbelt | 旧后端无逐层自检, token-acl 诚实不可用 | 未对齐(实现) |
| MicroVM 档位 | Docker 档 | — | 未实现 | 未对齐(实现) |
| /proc 宿主视图 | — | — | 外层容器禁 --proc, 宿主 init 可见(信息项) | 未对齐(环境) |

## 本轮新增

**事件总线 JSONL 哈希链**: `SecurityEventBus.emit` 在落盘临界区内为每条事件
绑定 `seq / prev_digest / digest`（`sha256(prev|seq|规范化脱敏后事件体)`），
进程重启从文件尾部恢复 head；`verify_audit_chain()` 离线核验改行 / 删行 /
重排 / 序号跳变 / 非法 JSON；`tuan sandbox trace --json` 返回 `chain` 结论，
文本页显示 head 前缀。与原有 `SecurityAuditor` 加密日志的 HMAC 链互不替代，
两条审计通道各自可核验；执行终态事件的 `plan_digest` 一并纳入摘要，
形成「审计行 ↔ 只读计划」的双向锚点。`tests/test_audit_chain.py` 10 项覆盖。

## 下一轮优先项（按安全收益排序）

1. **域名白名单的内核强制**: 条件 seccomp 规则（`socket(domain=AF_INET/AF_INET6)`
   拒绝、仅放行 `AF_UNIX` 到代理 socket）+ `proxy_only_verified` 自检层，
   让"白名单"不再是可被绕过环境变量的用户态约定。
2. **可选 MicroVM 档位**: 在 `bwrap-hardened` 之外提供更强后端的能力探测与
   逐层自检证据，能力不足时 fail-closed。
3. **seatbelt 逐层自检**: 为 macOS 后端补 guard entry 等价证据面（本机无法实测，
   需如实标注为"未在本机验证"而非"已生效"）。
4. **/proc 视图遮蔽**: 受外层容器限制，尝试以空目录覆盖宿主 pid 目录，
   把逃逸矩阵的信息项转为强制项。

## 诚实边界

Landlock 本机 `abi=0`、bwrap 0.6.1 无 `--add-seccomp`、宿主只读 `/proc`、
域名级过滤归用户态 egress、非 MicroVM —— 这些在
`内核强制层验证报告.md` 与 `docs/kernel-guard.md` 中均如实记录，
`enforced` 只认沙箱内实测证据，不因后端名字或退出码为 0 而宣称生效。
