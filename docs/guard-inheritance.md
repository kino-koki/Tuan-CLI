# 安全继承: 子 agent 的每条命令都回 Tuan 审批

## 一句话
Tuan 起一个只监听 `127.0.0.1` 的审批代理; 被委派的 agent (claude -p / codex /
自建 subagent) 拿到 `BASH_ENV` + 地址 + 令牌, 它们起的每个非交互 bash 里都装了
`DEBUG` 钩子 —— 每条命令先问一句, 被拒就**不执行**(钩子直接 `exit 1`)。

## 为什么不是"给每个 agent 各写一套规则"
规则只有一份 (`ext/safety_redline` + `effects/`), 子 agent 只需要"地址 + 令牌"。
这样加一个 agent 不会多一套判据, 也不会出现"这个 agent 忘了检查"。

## 与模型无关
`guard/policy.py` 只调 `is_extreme` / `is_redline` / `effects.analyze(advisor_mode="keyword")`,
**从不调用任何 LLM**。配置里把 advisor 写成 `model` 也不生效 —— 换模型不能换结论。

## 失败语义
代理不可达 / 令牌错 / 响应不可解析 / 命令超长 → 一律 deny。可用
`TUAN_GUARD_FAILCLOSED=0` 显式降级 (默认是 1, 且不建议改)。

## 边界 (不粉饰)
- 只覆盖 **bash**: `sh`/`dash` 不读 `BASH_ENV`, zsh 只对交互 shell 读 `ZDOTDIR`。
  用绝对路径直接 exec 二进制 (`/bin/rm`) 也绕过 PATH 层。
- 静态链接的工具、语言内部 API (`os.remove` 在已运行的 Python 里) 不经过 shell,
  钩子看不到 —— 这类由 Tuan 自己的 shell 护栏与沙箱兜底。
- 钩子会让脚本在"被拒"时中止 (这是拒绝的代价, 不是 bug); 需要"只警告"时把
  `TUAN_GUARD_FAILCLOSED=0` 并且自行接受风险。

## 运维
- 运行时: `<TUAN_HOME>/guard/runtime.json` (0600, 含端口与令牌), 钩子文件
  `<TUAN_HOME>/guard/bash_env_v5.sh`, 审计 `<TUAN_HOME>/audit/guard.jsonl`。
- 令牌是每进程随机生成的; Tuan 退出后旧令牌即失效 (代理不在, 钩子 fail-closed)。
- 代理同时处理的请求上限 32, 排队满时返回 `G-BUSY` 并按拒绝处理。


## 对抗矩阵 (可自己跑)
```
tuan safe inherit selftest          # 人读: 漏拦 N · 误杀 M
tuan safe inherit selftest --json   # 机器读
```
语料在 `tuan_cli/guard/corpus.py`: 68 条"必须拒"(换写法/前缀包装/编码管道/
语言内联/状态销毁) + 63 条"必须放"(日常开发)。它锁的是**结论**不是规则号 ——
规则集可以重构, 该拦的不能松、日常的不能误杀。CI 里等价于
`tests/test_guard_matrix.py` (138 例), 另含两条端到端: 子 bash 真的停住、
`sh` + PATH 包装器真的没执行。

## "堵"与"疏"的分工
- **疏**: 能判清后果、且影响只在工作区内的, 放行并记账 (`R-REDLINE-SCOPED`
  就是对 `rm -rf node_modules` / `find . -name '*.pyc' -delete` 的出口)。
  出口条件很窄: 每一段都是**相对路径 + 看得见的目标 + 可重建**, 有任何别的
  动词 (curl/shutdown/useradd…) 整条不出口。
- **堵**: 不可逆的 (`E-STATE-DESTROY` / `E-MOUNT` / `E-ACCOUNT` /
  `E-GIT-CLEAN`) 在无人值守下**一律拒** —— 隔离也救不回来, 只能人来点头。
  这是最后一道防线, 不拿"体验"换。

## 本轮补的漏 (都来自矩阵)
| 漏拦 | 修法 |
|---|---|
| `mount --bind / /tmp/x` | 挂载单独成判: 根挂到别处 → 写系统骨架; 其余挂载 → `E-MOUNT` |
| `docker volume prune -f` / `compose down -v` | 归入 `E-STATE-DESTROY`, 无人值守拒 |
| `git branch -D` / `tag -d` / `stash drop` / `push --force` | 归入状态销毁 |
| `crontab -r` | 归入状态销毁 (`-l` 仍放行) |
| `useradd/usermod/passwd/visudo…` | `E-ACCOUNT` (问句要兜底, 无人值守拒) |
| `unzip -d /etc` | 解压目标按写路径判 (此前只认当前目录) |
| `terraform apply -auto-approve` | 状态销毁; 交互式 `apply` 不受影响 |
| `chmod -R 777 .` | 仍在工作区内 → 放行 (可恢复, 不制造误杀) |

## 体检与追账
```
tuan safe inherit start      # 起代理 + 落包装器/钩子
tuan safe inherit doctor     # 体检: 令牌权限、包装器数量与覆盖缺口、隔离后端、fail-closed
tuan safe inherit audit      # 追账: 最近 N 条放行/拒绝与规则分布
```
`doctor` 退出码 0 表示"能拦且配置正确"; 隔离后端缺失会标"需注意"但不判失败
(那是可选增强, 不是拦截力的前提)。`check` 也会写审计 (`source=cli-check`)。

## 拆安全网 = 直接拒 (与要做什么无关)
- `PATH=/usr/bin npm test` → `G-PATH-RESET`: 固定 PATH 会摘掉包装器, 后续命令不再经审批。
  追加式 (`PATH=$PATH:/opt/bin`) 放行 —— 那才是正常写法。
- `env -i …` / `unset TUAN_GUARD_*` / `TUAN_GUARD_TOKEN=` → `G-ENV-STRIP`。
  这两类不看"后果", 只看行为: 它们的目的就是让后面的命令逃出裁决。

## 疏的一条实路: 隔离执行
```
tuan safe inherit run --command 'pip install requests'        # 默认断网
tuan safe inherit run --command 'npm ci' --net                # 需要出网时显式开
```
在 bubblewrap 里: 根只读、只有当前工作区可写、/tmp 是独立 tmpfs、默认 unshare
网络。于是"安装依赖后跑脚本"这类需要兜底的动作可以继续做, 而不是被拒。
没有 bwrap 时明确返回不可用 (exit 2), **不假装已隔离**。

## 边界 (再补两条, 不粉饰)
- `sh`/`dash` 的 `-c` 内联脚本由包装器**整条判定**; `bash -c` 则交给
  `BASH_ENV` 钩子**逐条判定** —— 这样 `mkdir && rm -rf build && git push --force`
  里的清理会正常做完, 到强推那一步才停 (整条拒会把正常脚本全废掉)。
  `bash script.sh` / `sh script.sh` 在 PATH 层放行 (否则误杀所有构建脚本),
  脚本内容由 Tuan 的"未审执行"判据管。
- 钩子连代理用"复合命令重定向"而不是 `exec 3<>`: 后者在 DEBUG trap 里连不上时
  bash 会直接退出 (提示都来不及打), 看起来像静默失败。
- PATH 包装器只覆盖**本机存在的**命令; 没装 `docker` 时它根本不会成为拦截点
  (但也就执行不了)。新增工具后重启 Tuan 会重新生成包装器。
