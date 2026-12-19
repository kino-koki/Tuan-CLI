# 整进程 OS 边界 (Whole-Process Sandbox)

> 模块 `tuan_cli/whole_process_sandbox.py` · 门禁 `scripts/check_whole_process_sandbox.py`
> · 验收 `scripts/day1_verify.py --only whole` · 测试 `tests/test_whole_process_sandbox.py`

## 这一层补的是什么

到本轮之前，OS 级强制只覆盖**命令/子进程面**：`child_guard` 用
`bwrap --unshare-net --ro-bind / /`（内核 netns + mount ns）或 Seatbelt 包住
`subprocess.Popen` 拉起的原生命令；但 **tuan 主进程**自己跑在裸宿主上：

- 内置 Read / Edit / Write 工具、`guard_system_drive`、数据盘白名单都只是
  **Python 路径检查**（某个函数有没有被调用到，决定边界是否生效）；
- `net_gate` 是**当前 Python 进程**的 `socket.getaddrinfo` / `socket.connect` 钩子；
- 插件、MCP、hooks、审计与子代理同样在裸宿主上。

Claude Code 的 sandbox runtime 是把整个 agent 进程放进 OS 边界。本模块补的就是
这一层：在 CLI 主入口最早期（**任何子系统被导入之前**）用平台自带机制
**零编译重执行整个解释器**，之后所有 Python 代码都在内核 mount namespace /
Seatbelt profile 内运行。写宿主系统盘由内核返回 `EROFS (30)`，而不是靠
"某个检查函数恰好被调用到"。

## 机制（零编译、零安装）

| 平台 | 包装 | 边界类型 |
|---|---|---|
| Linux | `bwrap --ro-bind / / --dev /dev` + 专用目录 `--bind` + 敏感目录 `--tmpfs` 遮蔽 + `--unshare-pid --unshare-ipc --unshare-uts` | mount ns + pid/ipc/uts ns |
| macOS | `sandbox-exec -f tuan-whole.sb <argv>`（`(deny default)` + 白名单 subpath） | Seatbelt |
| Windows | 无零编译等价 | 如实 `unsupported`（需一次 UAC 授权，未实现） |

启动流程：`cli.main()` → `whole_process_sandbox.ensure(args)` → `should_enter()`
→ `build_wrapper()` → `os.execvp(wrapper[0], wrapper)` → 进程被替换，
`python -m tuan_cli <原参数>` 在边界内重跑 → `is_inside()` 为真，不再重入。

`should_enter()` 尊重用户自己选的姿态：`os_enforcement=auto`、能力可用、
未显式禁用、当前不在边界内。首次启动 / 升级向导选出的 `security_setup.json`
仍是唯一真源，不对旧用户静默套用。

**两处易退化点已用姿态覆盖矩阵锁住**（见下）：

1. **与 Internet 开关解耦**：网络面本来就不在 OS 边界内（供应商可达），
   开 `Internet on` 不该把文件/命名空间边界一起丢掉。旧口径 `Internet off`
   才进入，会让开了网的用户（MCP / 浏览器 / Web 工作台场景）内置文件工具
   退回 Python 路径检查。现在 `internet_enabled` 不参与判定。
2. **无配置不裸跑**：向导在 `ensure` 之后才运行，"无配置即不包装"会让
   **首次启动恰好成为主进程唯一没有 OS 边界的窗口**。无配置/读取失败按
   `default_profile(strict)` 的最严格临时姿态，与 `child_guard._privacy_scope()`
   的 fail-closed 口径一致；用户选完姿态后立即以其为真源，`status()` 的
   `config_origin` 如实显示来源。

## 可写面 / 隐私面（与子进程层同一真值源）

`_writable_binds()` 直接复用 `child_guard._fs_writable_binds()` 与
`_fs_privacy_overlays()`，避免两处口径漂移：

- 宿主根 `--ro-bind` **只读但非不可读**（解释器与包必须可读）；
- 专用下载目录、工作区、`~/.tuan` 状态目录、当前 cwd 显式 `--bind` 授写；
- `/tmp` 共享可写（子代理靠 `/tmp/tuan-req-*.json` 做 IPC）；
- 按 `privacy_scope` 对**已存在**的敏感目录挂 tmpfs 遮蔽读取；不存在的目录跳过，
  不为了好看去伪造挂载；`privacy=off` 如实降级。

## 诚实边界（写进 doctor / 门禁 / 本文档）

1. **网络面刻意不进 OS 边界**：Linux 不用 `--unshare-net`（否则模型供应商也连不上，
   主进程本职功能被误伤），macOS profile 不 `(deny network*)`。主进程出网仍由
   `net_gate` 的 socket 钩子 + egress 代理承担；原生子进程出网仍由
   `child_guard` 的 netns / Seatbelt 承担。所以这是**整个进程的 OS 级文件 /
   命名空间边界**，不是"任何出站流量都被内核拦"。
2. **宿主根只读但非不可读**；`/tmp` 共享可写，其下临时敏感文件是已知残留面。
3. `TUAN_WPS_INSIDE` 只用于**防无限重入**，不是防恶意伪造的鉴权：用户显式设
   环境变量（`TUAN_WPS_DISABLE=1` 或伪造 INSIDE）即可跳过包装，这属于
   "用户自己选姿态"的范畴。Linux 下额外校验 namespace inode 确实变了，防止
   env 残留造成误判。
4. 以 root / 管理员运行会削弱机制；能力不可用 / 包装失败一律如实标注。
   **strict 档（含"无配置"的最严格临时姿态）下 `os.execvp` 失败拒绝启动**
   （fail-closed），不静默裸跑；其它档打印可操作提示并降级，
   `doctor --compact` 会显示 `reason`。
5. 只尊重 `os_enforcement` 这一项显式选择；`Internet on` 与"还没选姿态"
   都不构成不进入 OS 边界的理由（理由见上）。`python_only` 是用户明确
   选的"仅 Python"档，仍不包装。

## 真跑证据（门禁 A/B）

`scripts/check_whole_process_sandbox.py` 不靠静态盘点给结论，真起一组 A/B 探针：

- 在**临时 home** 里造 `.ssh/id_ed25519` 等真实敏感目录（不改用户真实 home，
  也不逼实现给不存在的目录伪造挂载）；
- 裸跑 `boundary_probe()`：`/var/tmp` 可写、`~/.ssh` 有 1 个条目；
- 经包装跑同一探针：写宿主根 `BLOCKED:30`（EROFS）、`~/.ssh` 变
  `READABLE:0`、`/proc/self/mountinfo` 出现挂在 `.ssh` 上的 tmpfs、
  mnt/pid namespace inode 改变、`is_inside()` 为真；
- 判据同时要求 `network_in_os_boundary is false`，防止把网络面吹成 OS 边界。

`check_posture_matrix()` 用临时 `TUAN_HOME` 写**真正已完成**的
`security_setup.json`（`completed_at` 必须是真值，否则 `read_setup()` 会把
模板判为未完成、矩阵假绿），真调 `should_enter()`：无配置 / `internet_on` /
`balanced` 必须 `enter`，`python_only` 与显式禁用必须不进入；还校验
`status()["internet_gate_decoupled"] is True`。环境用 `try/finally` 恢复，
不碰用户配置。

接线校验用 AST 解析 `cli.main` 函数体里的**实际调用**（注释里的字样不算），
并要求 `ensure` 在 `net_gate.install` 之前、doctor 真的打印整进程姿态行。
`tests/test_whole_process_sandbox.py` 含 7 项变异测试：删 ensure、把 ensure
挪到 net_gate 之后、去掉 doctor 姿态行、包装少 `--ro-bind`、把 Internet
开关重新耦合、无配置回退成裸跑、伪造网络边界声明，门禁都必须变红。

`day1_verify` 的 `whole` 组直接消费门禁 `--json`，不重复实跑、不让两处证据
口径分叉；能力不可用时如实 `SKIP`，不判红也不冒充已护住。

## 状态查看

```bash
tuan doctor --compact | grep -i 'whole-process'
python scripts/check_whole_process_sandbox.py --json
python scripts/day1_verify.py --only whole
```

`whole-process sandbox: inside=... | platform=... | mechanism=[...] | ...`
一行即可判读；后两行 `whole-process note:` 固定复述网络面与 env 标记的边界。

## 与既有层的分工

| 层 | 覆盖对象 | 强制点 |
|---|---|---|
| `whole_process_sandbox` | tuan 主进程（含内置文件工具、插件、MCP、审计） | 内核 mount/pid/ipc/uts ns、Seatbelt |
| `child_guard` | `subprocess` / asyncio 拉起的原生命令 | 内核 netns、Seatbelt + Popen 钩子 |
| `net_gate` | 主进程所有 Python 同步网络栈 | `socket` 钩子（供应商白名单） |
| `core/regret.py` | 已执行命令的文件面副作用 | 前像快照 + 原子还原 |

外部副作用（`git push` / `curl` / 云 CLI）仍不可逆，只给补偿建议；
文件系统一致 ≠ 系统一致。这些边界不因本层落地而改变。
