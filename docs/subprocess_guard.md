# 子进程出网强制层覆盖门禁

> 由 `python scripts/check_subprocess_guard.py --doc` 生成, 请勿手改。
> 与 `scripts/check_shell_true.py` 同源: 按 (文件 + 内容锚点) 匹配,
> 行号仅作文档提示。白名单外的新增大层出口直接使 CI 失败。

- 主入口接线: ✅ 已接线 (主入口安装进程级钩子)
- `subprocess` 工厂出口: **224** 处, 全部经 `child_guard.install()` patch 的 `Popen.__init__` 覆盖
- 绕过 subprocess 的低层出口: 14 处, 授权 14 处, 未授权 0 处
- 白名单条目: 9 条, 冗余 0 条
- 钩子完整性: child 3/3 + net_gate 3/3 (AST 校验 install() 实际赋值目标)
- 运行时 A/B 对抗: ✅ ab_proof=true (不包装 CONNECTED → 包装 BLOCKED:101)

## 白名单 (逐条说明为何不产生新的外部联网面)

| 文件 | 写入行号 | 锚点 | 分类 | 说明 |
|---|---|---|---|---|
| `arch/platform.py` | 352 | `os.fork` | ISOLATION_IMPL | 命名空间隔离实现自身的 fork, 不启动新的外部命令路径 |
| `arch/platform.py` | 381 | `os.execvpe` | ISOLATION_IMPL | 隔离实现里 exec 已构造好的 argv, 与 Popen 钩子同一裁决链上游 |
| `arch/platform.py` | 383 | `os.execvp` | ISOLATION_IMPL | 同上 |
| `core/_os_guard_entry.py` | 524 | `os.fork` | ISOLATION_IMPL | L4 内核强制层探针的 fork, 无用户可控命令 |
| `core/_os_guard_entry.py` | 725 | `os.execv` | ISOLATION_IMPL | 探针 exec 固定路径, 不接受外部输入 |
| `core/_os_guard_entry.py` | 1161 | `os.execvpe` | ISOLATION_IMPL | 探针 exec 固定路径, 不接受外部输入 |
| `guard/wrap.py` | 99 | `os.execv` | ISOLATION_IMPL | guard 包装器 exec 自身, argv 由上层守卫构造 |
| `whole_process_sandbox.py` | 293 | `os.execvp` | ISOLATION_IMPL | 整进程 OS 边界: 用平台自带包装器 exec 自身解释器, 进程被替换而非拉起子进程; 包装器 argv 由 build_wrapper 构造, 不接受外部命令串 |
| `tools/computer_use.py` | 564 | `user32.ShellExecuteW` | KNOWN_RESIDUAL | Windows 打开 URL/文件的 ShellExecuteW: 由 GUI 层用户显式动作触发, 不由 Agent 命令路径拉起; 已知残留面, 见 docs/child-egress-guard.md |

分类含义: ISOLATION_IMPL = 隔离/探针实现自身的 fork+exec, 无用户可控外部命令; KNOWN_RESIDUAL = 已如实登记的残留面, 不冒充已覆盖

如实边界: `KNOWN_RESIDUAL` 条目是**未覆盖面**, 不是已强制证据;
详见 [child-egress-guard.md](child-egress-guard.md) 的诚实边界节。
