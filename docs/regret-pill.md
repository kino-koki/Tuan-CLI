# 后悔药 (RegretPill)：比 git 更轻量的命令级还原

> 回应「让后悔药真正的出现 / 自己做一套比 git 还轻量化的还原工具 /
> 最激进：即使是已经输出的 shell 命令也可以回滚」。
> 实现：`tuan_cli/core/regret.py` + `tuan_cli/child_guard.py` 进程级挂钩；
> 命令面：`tuan rewind --pill-status | --pill-undo N | --pill-why PATH`
> （`--pill-turn ID` / `--pill-force`）；门禁 `scripts/check_regret.py`。

## 为什么不是 git，也不是现有 `/undo`

| | git | MutationLedger `/undo` | 后悔药 |
|---|---|---|---|
| 对象 | 意图快照 (主动 commit) | 结构化写工具的 best-effort 反向 diff | 每条 shell 命令的操作流水 |
| 数据结构 | DAG / index / packfile | 200 条窗口 + diff | 线性链 + 内容寻址 blob + 检查点 |
| 撤销成本 | 与仓库规模相关 | 与受影响文件相关 | O(受影响文件)，与仓库大小无关 |
| shell 副作用 | 不在 commit 内就救不了 | **明确不可撤** | **命令前前像快照，可还原** |

git 管「我打算留什么」，后悔药管「我刚搞坏了什么」。两者互补，不替代。

## 架构：五层里的第一层，但挂得最深

挂接点不是某个工具函数，而是 `child_guard.install()` patch 的
`subprocess.Popen.__init__` —— 全仓 207 处 `subprocess` 出口的唯一汇合点。
因此**任何 tuan 拉起的子进程（含已跑完的 shell 命令）**都有前像：

1. 命令前：`_regret_before` 按 `argv`/`cwd` 引用的纳管路径做前像快照，
   blob 内容寻址去重，检查点摘要落 `.tuan/regret/checkpoints/`；
2. `Popen.wait` / `communicate` 一次性回调：进程真正退出才重算 post 状态，
   追加 `journal.jsonl` 线性记录（含 `parent` / `turn_id` / `provenance` /
   `pre` / `post` / 不可逆分类 / 补偿建议）；
3. 还原：`tuan rewind --pill-undo N`，原子还原前像（先写同目录临时再
   `os.replace`），命令新增的文件删除，符号链接拒绝，路径逃逸拒绝；
4. 每次还原追加 `op=undo` 审计记录，已撤销记录不再重复入选；
5. `gc()` 按保留窗口回收无引用 blob，journal 永不删。

快照范围默认 `argv`（只取命令自己写明的路径，`TUAN_REGRET_SCOPE=all`
才整根快照，`off` 显式关闭）。这是性能与严格的取舍：不哈希整仓，
但命令 argv 没写明路径的重定向副作用不进前像 —— 如实标 skipped。

## 原子性与并发

- `journal.jsonl` 单行 `O_APPEND` 追加，崩溃可续；坏尾行不影响已落盘记录；
- blob 与还原落地都用「同目录临时 + `os.replace`」，中途挂掉不留半截文件；
- 线程锁 + 已撤销集合，避免 Swarm 多 agent 交错写把流水打乱；
- **漂移检测**：还原前比对 `post` 与当前 hash，不符默认 fail-closed 拒绝
  （「期间有别的东西动过这文件」），`--pill-force` 才覆盖。

## 诚实边界（这些做不到，不写 partial 糊弄）

- `EXTERNALLY_IRREVERSIBLE`：`git push`、curl/wget、云 CLI、发布制品、
  scp/ssh、邮件等**外部副作用**发生在别人的服务器上，本机回滚物理上救不了。
  执行前就静态分类并给**补偿**建议；补偿 ≠ 回滚，不混为一谈。
  命中的记录在 `--pill-undo` 输出里明确列出补偿，不假装还原了远端。
- **文件系统一致 ≠ 系统一致**：命令可能已把结果通过 stdout 喂给下一条命令
  或写进数据库；文件回到过去不代表逻辑状态回去。
- **保留窗口**：默认 500 条命令记录，窗口外 `evicted`（不可撤），
  不假装永久留；`status()` 显示 `records / undoable / evicted`。
- **符号链接/特殊文件**不收进前像，显式给符号链接路径按路径逃逸拒绝；
  纳管根之外的写不在覆盖范围。
- 没有 staging / index / DAG / packfile；没有 OS overlay 强制层时，这是
  Python 侧文件前像，**不声称**能拦进程直接系统调用或拦住正在运行的进程；
  Linux 已有 bwrap netns + 宿主根只读的原生强制层与之互补。
- 以管理员/root 运行不额外提供保证（与其余强制层同一前提）。
- 引擎纯 stdlib，**不执行子进程**、不联网；挂钩在统一出口，不改产品裁决链。

## 覆盖面补齐：三个真实缺口（第二轮）

第一轮只把后悔药挂到同步 `Popen`，回过头核对进程级钩子的完整出口时发现
三处"看着全覆盖、实际漏了"：

| 缺口 | 后果 | 补法 |
|---|---|---|
| 两个 asyncio spawn 工厂未挂 | `create_subprocess_exec` / `_shell` 拉起的命令无前像 | `_regret_await` 协程包装 + `_regret_after_async` 包 `wait`/`communicate`；后悔药与出网包装互相独立，Internet ON / 包装不可用时照常留前像 |
| 只包 `wait`/`communicate` | 后台 shell 的 `poll()` 循环永不落账，前像停在 checkpoint | `_regret_after` 加 `poll` 包装，仅在 `returncode` 已定后 commit，进程仍在跑不误落 |
| shell 重定向目标被"必须已存在"过滤 | `echo x > out.txt` 新建的文件还原时删不掉 | `_regret_paths` 解析 `>`/`>>`/`1>`/`&>`/`tee`/`-o` 等显式写目标，允许命令前不存在，记空前像；普通词仍要求已存在，避免把 `echo`/`hello` 误当路径 |

`scripts/check_regret.py` 的接线项扩到 12 项（新增 `async_exec_pill` /
`async_shell_pill` / `poll_hook` / `redirect_paths`），运行时证据同时真跑
重定向、poll、asyncio 三个面；`tests/test_regret_gate.py` 用 4 项变异测试
锁住：删任一接线都必须判红。`tests/test_regret_pill.py` 对应 3 项真跑对抗。

## 真跑证据（可复算）

```
python scripts/check_regret.py            # 接线 + 真跑 A/B + 边界文档
python scripts/check_regret.py --json     # 机器可读
python -m pytest tests/test_regret_pill.py -q
```

门禁真起一个独立子进程改写文件，确认 `mutated=AFTER` → `undo` →
`restored=BEFORE`，并校验 `why()` 审计链、`fs_snapshot` 后端与
`parent` 线性链。无外网/无 bwrap 的环境不影响这条证据（只测文件面）。
