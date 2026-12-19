# 子进程 OS 级出网强制层（把"没开启就连不出去"落到内核）

## 一、补的是什么缺口

`net_gate` patch 的是**当前 Python 进程**的 `socket.getaddrinfo` /
`socket.connect`。tuan 里大量路径会 `subprocess` 拉起原生命令（`curl` /
`git` / `pip` / `node` / MCP server / 后台 shell），这些进程**不走 Python 钩子**。
前几轮靠 `build_child_env` 清洗 env + `plan_egress` 计划层裁决，但 env 清洗
拦不住一个直接 `socket()` 的二进制 —— 这是"广度开大、深度没有"的典型空档：
`platform_guard` 探测并生成了三平台的原生配置文本，**却没有任何执行路径消费它**。

先把能力接进通用执行入口 `core/proc.py`（`run_with_tree_kill` 与
`popen_new_session`）；随后 AST 盘点发现 **`tuan_cli/` 下有 207 处
`subprocess` 工厂出口**，绝大多数是裸调，根本不经过那两个函数 —— 逐个改调用点
既易漏又防不住新增。于是把强制点进一步下沉到进程级：
`child_guard.install()` patch `subprocess.Popen.__init__` 与
`asyncio.create_subprocess_exec/shell`，与 `net_gate` patch socket 同构。
CLI 主入口在装 socket 钩子后立即安装，冷启动不做能力探测（第一次真实子进程
启动时惰性触发）。

## 二、零编译方案（不劝退开箱即用）

| 平台 | 包装前缀 | 强制来源 |
|---|---|---|
| Linux | `bwrap --unshare-net --ro-bind / / --bind /tmp /tmp --bind <专用目录> -- <argv>` | 内核 netns + 文件系统最小权限 |
| macOS | `sandbox-exec -f <home>/sandbox/tuan.sb -- <argv>` | Seatbelt `(deny network*)` |
| Windows | 暂无零编译等价 | 需一次性 UAC / AppContainer 授权，如实标 `false` |

`--unshare-net` 后新 netns 里只有未配置地址的 `lo`，任何非回环 `connect`
直接 `ENETUNREACH`，与子进程用什么语言写、是否读 env 完全无关。
`shell=True` 的串命令显式转成 `/bin/sh -c <cmd>` 再包装，语义等价。
文件系统部分见下一节（**不是** `--bind / /`，那会把宿主全盘可写暴露）。

刻意**不改** `cwd` / `env` / `timeout` / `start_new_session` 语义；不该包装时
`wrap_argv()` 返回 `None`，行为逐字不变。防递归：已在隔离前缀里的命令不再套第二层。

## 二之二、文件系统最小权限（补上"只断网却放开整块盘"）

上一轮 Linux 包装是 `--bind / /`：**只断网，却把宿主全盘可写地 bind 进容器**。
实测 `open('/data/workspace/PWNED','w')` 成功（`ROOT_WRITABLE=yes`），与
"防止 tuan 对系统盘做不可逆更改 / 读取用户隐私"正面冲突 —— 是典型的
"广度开大、深度没有"。本轮改成原生层最小权限：

```
bwrap --unshare-net \
      --ro-bind / /        # 宿主根只读 (写回 EROFS 30)
      --dev /dev           # 最小 dev, 不含宿主设备
      --bind /tmp /tmp      # /tmp 共享可写 (POSIX IPC 需要, 见下)
      --bind <downloads> <downloads>   # 专用下载目录可写
      --bind <workspace> <workspace>   # 专用工作区可写
      --bind <cwd> <cwd>               # 动态: 调用方 cwd 挂回容器
      --tmpfs <已存在的敏感目录> ...    # 遮蔽读取 (按隐私档位)
      -- <argv>
```

- **读与写分开处理**：`--ro-bind` 只挡写不挡读（实测 `PKG_READABLE=True`，
  这是 Python 解释器/包能跑起来的前提）。挡读靠对**已存在**敏感目录挂 tmpfs
  覆盖，容器内看到空目录；目录本来不存在则没有内容可泄露，且 bwrap 无法在
  只读根上 mkdir，故跳过并如实计数。
- **隐私档位落到原生层**：`credentials` 遮 `.ssh/.aws/.gnupg/.kube/.config/...`；
  `docs+credentials` 再加 Desktop/Documents/Downloads/Pictures/…；
  `off` 不遮且 `doctor` 明写「宿主敏感目录在容器内仍可读」。
  tuan 状态目录若落在被遮目录内，跳过该遮蔽并留 note，不把自己锁死。
- **`/tmp` 如实取舍**：初版用 `--tmpfs /tmp` 做临时目录隔离，实测打挂 4 个
  既有用例 —— tuan 的子代理/worker 靠 `/tmp/tuan-req-*.json` 之类的文件做
  请求-响应交换，隔离后父进程写的文件子进程看不见。`/tmp` 是 POSIX 进程间
  协作的标准位置，且不属于用户隐私文档目录，故改为 `--bind /tmp /tmp`
  共享可写并**如实标注**：`/tmp` 下若有临时敏感文件属残留面，不冒充已隔离。
- **cwd / argv 引用目录动态授写**：宿主根只读，命令显式引用的 `/tmp` 子目录
  与 `cwd` 由 `wrap_argv` 挂成可写（后挂覆盖先挂），参数插在 `--` 之前，
  已在静态白名单里的不重复挂。同步路径（`core/proc`）与进程级钩子都传 `cwd`。
- **防双重包装**：`core/proc` 已包装过的 argv 再次进 `Popen.__init__` 时由
  `wrap_argv` 的防递归规则跳过。
- macOS 的 Seatbelt profile 本就是 `(deny default)` + 白名单 `subpath`，
  文件系统最小权限已成立，本轮不需改；Windows 仍为如实标注的未覆盖面。

`tests/test_child_guard_fs.py`（13 项）用真实 bwrap 子进程自证：宿主根
`EROFS(30)`、包仍可读、专用目录可写、cwd 正常、既有敏感目录内容读不到、
`privacy=off` 如实降级、状态目录不被自己遮蔽、网络仍 `BLOCKED 101`、
无害命令正常。

## 三、证据：A/B 对照，不拿"which 到了"当能力

`capability()` 会**真实起两次子进程**：

```
对照组  python3 -c <探针>                       -> CONNECTED
隔离组  bwrap --unshare-net ... python3 -c <探针> -> BLOCKED:101
```

只有"对照组连得上、隔离组被内核拒绝"才判 `available=true`。若环境本来没外网
（对照组也 BLOCKED），标 `inconclusive` 并如实降级，不冒充已隔离。

**本轮实测踩过的坑（留作反面教材）**：初版用 `/sys/class/net` 只剩 `lo` 当
结构性判据，结果 `--bind / /` 把宿主 sysfs 一起 bind 进来，看到的是宿主 7 张网卡，
把**明明生效**的隔离误判成不可用，`doctor` 显示 `enforced=false`，而真实子进程
直连成功（`CONNECTED`）。这正是"用名字/间接信号冒充证据"的自欺。现改为唯一严谨
判据：同一目标地址的连接结果在包装前后发生变化。

## 四、判定顺序（只收紧，不放宽）

`should_wrap()`：

1. `TUAN_CHILD_GUARD_DISABLE=1` → 显式关闭（留降级痕迹）；
2. `Internet` 已开启 → 不包装（由 egress 代理 / claim 强绑定承担）；
3. 姿态为 `os_enforcement=python_only` → 不包装（doctor 标 DEGRADED）；
4. `capability()["available"]` 为假 → 不包装，**明确写原因**，绝不静默裸跑冒充已隔离；
5. 其余 → 包装，并在 doctor 给出 A/B 证据行。

`TUAN_CHILD_GUARD_FORCE=1` 供诊断/对抗测试强制包装，不用于生产默认。

## 五、可复现命令

```bash
tuan doctor --compact          # child egress guard / evidence / note 三行
python - <<'PY'
from tuan_cli import child_guard as cg
print(cg.capability())
print(cg.probe_isolation())
for l in cg.status_lines(): print(l)
PY
python -m pytest -q tests/test_child_guard.py
```

`tests/test_child_guard.py`（20 项）真实起子进程验证：
通用执行入口的原生子进程被拦（`BLOCKED 101`）、`shell=True` 命令被拦、
无害命令仍正常、`Internet on` 恢复连通、`popen_new_session` 同样包装、
三平台分支、姿态/缓存失效、A/B 证据。

## 五之二、覆盖门禁（防再长出绕过面）

`scripts/check_subprocess_guard.py`（纯 stdlib，已接入 CI 与
`day1_verify.py --only guards`）做五件事 —— 前三是静态，后两是**防门禁自己空转**：

1. **接线校验**：`cli/__init__.py` 必须调用 `child_guard.install()`，防"有实现没接线"；
2. **绕过面冻结**：扫描不走 `subprocess` 模块的低层出口
   （`os.system` / `os.popen` / `os.exec*` / `posix_spawn` / `ShellExecuteW`），
   白名单外新增点直接判红；`platform.system()` 与 `<obj>.fork()` 是查询/会话
   分叉，显式排除，不算进程创建；
3. **覆盖量化**：统计并输出 `subprocess` 出口数（当前 **207**），
   这些出口全部由同一个 `Popen.__init__` 钩子自动覆盖；
4. **钩子完整性**：AST 解析 `child_guard.install()` 与 `net_gate.install()`
   函数体里的**实际赋值目标**，校验 3+3 个 patch 全在案。用 AST 而非 grep，
   注释/docstring 里的字样不算接线；删掉任一 patch 门禁立即红；
5. **运行时 A/B 对抗**：真起一次独立子进程，`不包装 CONNECTED → 包装
   BLOCKED:101` 才判 `ab_proof=true`。能力可用却拿不到对照证据 = 判红；
   环境无外网/无 bwrap 标 `inconclusive` 如实降级。门禁脚本本身仍不 import
   项目包（通过 `sys.executable -c` 起子进程），不拖累冷启动。

`day1_verify.py` 的 `guards` 组直接消费门禁 `--json` 的 `ab_proof`，不重复
实跑、不让两处证据口径分叉。`tests/test_guard_selfcheck.py`（15 项）用变异
测试锁住：删掉一个 child patch / 一个 socket patch / 把 patch 只写在注释里，
门禁都必须变红；`ab_proof` 失败判红、无外网降级不判红。

当前实测：低层出口 13 处、授权 13 处（8 条白名单，逐条写明为何不产生新的
外部联网面）、未授权 0、冗余 0。唯一标记为 `KNOWN_RESIDUAL` 的是
`tools/computer_use.py` 的 `user32.ShellExecuteW`（Windows GUI 层用户显式动作，
不由 Agent 命令路径拉起）——**如实登记为未覆盖面，不冒充已强制**。
生成文档：`docs/subprocess_guard.md`（`--doc` 生成，勿手改）。

`tests/test_child_guard_hook.py`（19 项）用真实子进程验证裸调
`subprocess.run` / `Popen` / `shell=True` / `check_output` 风格 kwargs 保持、
asyncio 两个工厂、授权作用域、防双重包装、install 后 A/B 判据不被污染、
门禁自身与 CI/day1 接线。

## 六、诚实边界

- 只在 `Internet OFF / 出厂姿态` 生效；开启后由代理与 claim 承担，不是全断。
- netns 是**全断**，不是域名级过滤；域名白名单仍归 egress 代理层。
- 宿主根只读但**其它非敏感文件仍可读**（解释器与包需要）；只有按隐私档位
  命中的已存在敏感目录被 tmpfs 遮蔽。这是明确边界，不是"全盘不可读"的承诺。
- `/tmp` 为宿主共享可写（IPC 兼容），其下临时敏感文件是已知残留面；
  `doctor` 的 `child fs guard` 行明写 `tmp=共享可写(IPC)`。
- `privacy=off` / `os_enforcement=python_only` 是用户自选降级，doctor 标
  DEGRADED 并在 `child fs note` 写明，不冒充已隔离。
- Windows 未授权时只有 Python 闸门 + env 清洗，`doctor` 明确写
  `child egress pending`，不写成已强制。
- 不拦入站监听，不替代凭据隔离；以 root/管理员运行会削弱部分机制。
- 能力探测是**本机实测**，换环境（无外网、无 bwrap、无 userns）会重算并如实降级。
- 钩子只覆盖 `subprocess` 模块与 asyncio 两个工厂；`os.exec*` / `posix_spawn` /
  `ShellExecuteW` 等低层出口由门禁冻结 + 白名单登记，其中 `KNOWN_RESIDUAL`
  一项是**明确未覆盖**，不是能力证据。
- 钩子安装失败只如实标注（`hook=not-installed`），不阻断启动，因为 `net_gate`
  的 socket 钩子仍在主进程生效；也不静默降级成"看起来已装"。
