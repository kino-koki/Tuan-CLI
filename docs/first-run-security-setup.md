# 首次启动 / 升级：安全姿态自选（全平台，零额外安装）

用户诉求："在首次启动配置里面自己做一套选项，让用户自己选；已经从旧版本
升级的话也是弹一个，不要让人家迷迷糊糊的。" 同时要**全平台**、**越简单越好**
（安装繁琐会劝退开箱即用的人）、**越严格越好**。

## 一、为什么不用编译型 sidecar

上一轮讨论过用 Rust/C 写 `tuan-guard` 原生组件。本轮按"越简单越好"否掉了
**分发二进制**这条路，改用 **Python + ctypes + 平台自带机制**：

| 平台 | OS 级强制机制 | 需要编译/安装吗 |
|---|---|---|
| Windows | 受限 token / AppContainer / Job Object（`ctypes` 调 kernel32）+ NTFS ACL（`icacls`，一次 UAC） | 否，系统自带 |
| Linux | bwrap 挂载命名空间 + seccomp-bpf + Landlock LSM | 否，内核原语 |
| macOS | `sandbox-exec` (Seatbelt) 文本 profile | 否，系统自带 |

`platform_guard.py` 用 `ctypes` 直接调 `landlock_create_ruleset` 探测 ABI，用
文本 profile 描述 Seatbelt 边界，用生成的 PowerShell 脚本描述 Windows ACL。
**没有需要编译、签名、装运行时的一层**，也避开了用 C/C++ 写安全边界代码时
内存安全漏洞反噬边界的风险。

## 二、唯一配置真源

`tuan_cli/security_setup.py` → `~/.tuan/security_setup.json`（schema v1）。

到本轮为止，安全开关原本散在四处：`net_gate` 的 `internet.json`（出网总闸）、
`storage_paths` 的 `storage.json` 与 `TUAN_DATA_DRIVE` 环境变量、`write_boundary` /
`filesystem` 的系统盘隐私边界、以及 OS 强制层的平台能力。现在**用户选的一套姿态**
只写这一份文件，由 `apply_setup()` 统一分发到各子系统，并在写入后失效各模块缓存。

## 三、阶段检测（升级不迷糊）

`detect_phase()`：

| 阶段 | 判定 | 行为 |
|---|---|---|
| `fresh` | 无旧状态 | 交互 TTY 弹向导 |
| `upgrade` | 有旧 onboarding 标记 / `config.yaml` / `sessions` / 审计等，但无本配置 | **先讲清新增了哪些边界，再弹** |
| `done` | 配置已完成 | 不打扰 |
| `disabled` | `TUAN_SKIP_SECURITY_SETUP=1` | 显式跳过 |

升级弹窗逐条列出新增边界（出网总闸 / 数据落点 / 隐私边界 / OS 强制），并明确
"选『沿用旧版』才会回到允许出网 + 当前目录 + 无隐私边界"，**不静默套新默认，
也不静默沿用旧行为**。

非交互（CI / 管道 / 只读子命令）不弹、不阻塞、也**不写完成标记** —— 否则一次
CI 调用就把首次启动向导消费掉，用户真正交互启动时反而不弹了。各子系统在读不到
配置时本来就按最严格档 fail-closed，无需写任何状态；提示走 stderr 保证 `--json`
输出纯净。

## 四、三档 + 逐项自定义

默认只问「选哪一档」，回车即严格档；想精细调才进逐项自定义。

| 档位 | Internet | 数据落点 | 隐私边界 | OS 强制 | 自动清理 |
|---|---|---|---|---|---|
| `strict`（推荐） | OFF | auto 数据盘 | docs+credentials | auto | OFF |
| `balanced` | OFF | auto 数据盘 | credentials | auto | OFF |
| `legacy` | ON | current 现状 | off | python_only | OFF |

逐项可覆盖：Internet 默认、数据落点（`auto` / `current` / `custom` 自定义路径）、
隐私范围（全挡 / 只挡凭据 / 关闭）、OS 强制（auto / 仅 Python 闸门）、保留天数、
体积上限、自动清理开关。所有枚举外的值由 `validate()` 拒绝，不静默放宽。

**任何档都不擅自开启自动清理**：清理是不可逆删除，`storage clean` 手动入口随时
可用，自动清理需用户逐项自定义时明确选 `y`。

弱档如实标不健康：`posture()` 给出 `healthy=false` 与具体降级原因，
`doctor --compact` 打印 `security setup health: DEGRADED ...`，不冒充已保护。

## 五、命令面

```
tuan security-setup                  # 交互重跑（选档 / 逐项自定义）
tuan security-setup --show           # 查看当前姿态（--json 机器可读）
tuan security-setup --preset strict  # 非交互直接应用档位（CI/脚本友好）
tuan Internet on|off|status          # 出网总闸（见 docs/data-drive-storage.md）
tuan storage clean / auto-clean on   # 下载清理
tuan doctor --compact                # 一次看清全部姿态
```

`doctor --compact` 新增两组纯文本行：

```
security setup: strict | phase=fresh | internet=off | privacy=docs+credentials | os=auto | data=auto
security setup health: OK
os enforcement: linux/x86_64 | kernel=[bwrap,seccomp,user_namespaces] | enforced=true
os layers unavailable: landlock (如实标注, 不冒充已生效)
```

## 六、诚实边界

- 姿态模块本身只负责**选择**；`platform_guard` 负责**探测/生成配置**，
  真正把子进程放进机制的是 `child_guard` + `core/proc.py` 的执行入口
  （见 [child-egress-guard.md](child-egress-guard.md)），并用 A/B 对照自证。
- Windows ACL 需要一次 UAC 授权；未授权时**只生成脚本不执行**，明确写
  `pending_user_action`，不冒充已生效。
- 非 x86_64 架构不做 Landlock syscall 编号的错配推断（前几轮抓过 aarch64 用
  x86 编号表静默放行的洞），一律标"未验证"。
- 以管理员/root 运行会削弱大半机制，姿态里写明；这是前提不是缺陷。
- 本机为 Linux 沙盒，Windows / macOS 分支通过 `current_platform` 模拟验证；
  **真机端到端行为需用户在自己机器上复核**。

## 七、验证

`tests/test_security_setup.py`（30 项）、`tests/test_platform_guard.py`（12 项）
与 `tests/test_child_guard.py`（20 项，含真实子进程 A/B 对抗）：
阶段检测四态、三档预设与脏值校验、apply 到 net_gate / storage / 缓存的全链路、
隐私范围三档的边界行为、交互向导（默认 / 升级 / 逐项自定义）、非交互不消费首次
向导、`should_prompt`、CLI `--show`/`--preset`、doctor 姿态行，以及三平台探测、
Landlock ABI 架构错配、Seatbelt profile、ACL 脚本只生成不执行、配置生成幂等。

命令面同步到 **96 个核心子命令 / 含嵌套 469 / 98 个斜杠命令**；
`readme_numbers` / `verify_doc_numbers` / `check_doc_alignment` /
`api_contract` / `check_shell_true` / `check_ble001_budget` 等门禁全绿。
