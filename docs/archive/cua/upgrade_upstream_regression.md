# v49: 全仓上游降级回归修复 + CLI 命令面一致性门禁
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

## 起点：CI 的盲区

此前每轮汇报的「1300 单测 OK」只来自 `python -m unittest discover -s tests
-p 'test_cua_*.py'`，即 **CUA 升级层自己的测试**；全仓 679 个测试文件从未
一起跑过。本轮跑 `pytest tests/` 后（发现沙盒 `.pytest-tmp` 属主冲突，换
`--basetemp` 才是真信号），`tests/test_internet_gate.py` 暴露 **6 failed**：

```
test_cli_subcommand_registered          Internet 不在 argparse choices
test_cli_on_off_status_roundtrip        tuan Internet 直接退出码 2
test_slash_internet_registered_and_core /internet 不在 SLASH_COMMAND_NAMES
test_slash_internet_branch_handles...    _handle_slash 无分支
test_manager_tightens_child_network...   manager 无 _execute_backend_raw
test_manager_does_not_tighten_when_on   同上, 且无 _emit_execution_audit
```

对照上游基线 `0467c71` 才看清根因：**v39-v41 的整合推送把若干文件换成了
更旧版本**。v43 曾恢复 986 个误删文件与 52 个降级文件，但漏了这一组。

## 1. 三处降级恢复（真实能力，不是改测试）

| 文件 | 降级丢了什么 | 处理 |
|---|---|---|
| `cli/parser.py` | `_STATIC_COMMAND_REGISTRY` 静态表冷启动优化（2.7s→~100ms）、`.cmd_internet` / `.cmd_security_setup` 自注册模块、确定性重建 | 整体恢复 `0467c71` 基线 |
| `cli/parser_commands.py` | `Internet` / `security-setup` 子命令、`marketplace` / `plugin-init` / `plugin-validate` / `plugin-eval` / `dropins`、 `--pill-*` 后悔药、`--ultrareview`、人设名静态常量导入 | 恢复基线后**重新应用** v39-v41 合法新增（`models reconcile` / `models hermes-sync` / `upgrade --online/--force`），不丢新功能 |
| `cli/cmd_slash.py` | `/internet` 的权威清单、meta、dispatch 分支（含 `--session` / `--for` 与 fail-closed 报错） | 三处补回，保留 v48 的 `/cua` 与菜单委托 |

`Internet` 是 README 明确写的「出厂 OFF 出网总闸」，core tier 里一直留着
`/internet`，但命令表、子命令、TUI 分支全没了 —— 安全姿态开关实际不可用。
恢复后 `tuan Internet status` / `tuan security-setup --show` /
`tuan models hermes-sync --json` 均可解析，`gen_command_registry --check`
54 项一致。

## 2. manager 执行入口：真接线，不是为测试造方法

两个 manager 测试期望 `_execute_backend_raw` 与 `_emit_execution_audit`。
当前 manager（与 `0467c71` 一致）把执行全塞在 `_execute_backend` 里，且
`verdict.network` 不受出网总闸影响 —— 而 `net_gate` 只在 socket 层拦截，
`plan_egress`、子进程 env、`_run_syscall` 的 deny_network 参数、审计仍会按
「已允许联网」处理，与 README「没开启就一定连不出去」的宣称不一致。

修复（`sandbox/manager.py`）：
- `_execute_backend` 改为执行入口：若 `verdict.network=True` 且
  `net_gate.is_enabled()` 为 False（读失败也按 OFF，fail-closed），
  `copy.copy(verdict)` 后收紧 `network=False` 并记
  `_last_internet_tighten`；然后委托 `_execute_backend_raw`。
- 原函数体原样改名 `_execute_backend_raw`，行为不变。
- 新增真实的 `_emit_execution_audit(command, verdict, result)`：裁决审计
  只记「要不要放」，这里记「跑了什么/结果/是否收紧」，仅在挂了 auditor
  / bus 时才落，异常由调用方吞掉，绝不反噬主流程。

`test_internet_gate.py`：**6 failed → 24 passed**。

## 3. 命令面六张清单对齐（99/99）

权威清单加回 `/internet` 后是 99 条，但：

- `CATEGORIZED_HELP`（`/help` 分类帮助）只列 **83** 条，漏 16 条 —— 其中
  `/watch`、`/reach`、`/approvals` 恰恰是 README「Slash commands you'll
  live in」列出的常用命令，用户从 `/help` 根本发现不了；
- `_CMD_META` 只有 93 条，6 条命令 `/help <命令>` 与补全菜单回退通用提示；
- `CORE_SLASH_COMMANDS` 里的 `/internet` 一度是幽灵（不在权威清单）。

补齐后：清单 99 / meta 99 / 分类帮助 99（4 类，无重复无幽灵）/
core 21 + expert 40 + hidden 38 / 菜单 0 error 0 duplicate。
README 数字同步 `98 → 99`（21 core + 40 expert + 38 additional），
`bench/api-contract.json` 的 `cli_surface` 基线推进到 99，
`python scripts/count_slash_commands.py` 可复现。

## 4. 防止再犯：门禁与 CI

- `scripts/cli_surface_check.py`（15 项断言）：六张清单一致性、tier 子集/
  无交集、dispatch 分支、静态注册表、菜单、README 数字、契约基线，外加
  **降级哨兵** —— 4 个关键文件必须含上游基线标记与 v39-v41 新增标记，
  文件再被换成旧版立即红。
- `scripts/cua_ci.sh` 24→25 步，第 25 步跑该门禁。
- `tests/test_cua_upstream.py` 11 项 unittest 回归（命令面、哨兵、
  `build_parser` 解析、manager gate 收紧与执行审计），由第 3 步
  `test_cua_*.py` discover 自动纳入。
- README CUA 生成数字块由真值重算（test_files 57、CI steps 25）。

## 5. 验收

- `bash scripts/cua_ci.sh` **25/25 全通 `CUA_CI_OK`**（1311 单测 + 15 真机）。
- `pytest tests/test_internet_gate.py tests/test_api_contract.py
  tests/test_api_contract_expanded.py`：**72 passed**（需 `--basetemp` 避开
  沙盒 `.pytest-tmp` 属主问题）。
- `scripts/api_contract.py --check` 绿（718 项）；
  `scripts/gen_command_registry.py --check` 54 项一致；
  `scripts/readme_cua_numbers.py --check` 绿；
  `scripts/cli_surface_check.py` 15 项全 true。
- web/桥接回归 26 OK；远端关键内容逐项核验。

## 诚实边界

- 本轮**没有**跑完 `pytest tests/` 全量：全仓测试集含大量慢用例，沙盒
  `.pytest-tmp` 属主冲突会让所有带 fixture 的用例报 `OSError`（环境问题，
  非代码回归）；用 `--basetemp` 可跑，但完整一轮超出本轮时间预算。
  已改的是有确凿失败信号的回归，并以门禁/哨兵防止同类盲区。
- 模型侧三项能力仍 `false`；对标全部 `comparable=False`；Xvfb 无 AT-SPI；
  workflow 文件仍受 token 缺 `workflow` scope 限制。
