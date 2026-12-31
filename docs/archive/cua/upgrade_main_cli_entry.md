# v48: 主 CLI /cua 真接线 + 后台常规任务 fail-closed + 契约基线形状校验
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

## 1. 最大的假接线：主 `tuan` 命令够不着 CUA

从 v2 到 v47，computer use 升级层只能通过 `python -m cua.cli` 或 Web 工作台
访问；主 CLI 的 97 条 slash 命令里没有任何 CUA 入口。而且 `Ctrl-G` 分模块菜单
的「Computer Use 〔Tuan 独有〕」模块挂的是 `/watch`(视频观看)、`/reach`(联网
读取)、`/web`、`/webphone` —— 四条**全部不是** computer use 能力。用户照菜单
点进去，看不到任何 CUA 功能。

修复：
- 新增 `/cua [status|caps|contract|check|menu|drills]`：`SLASH_COMMAND_NAMES`、
  `_CMD_META`、`_handle_slash` dispatch、`EXPERT_SLASH_COMMANDS` 四处登记；
  `_cmd_cua` 只做只读自检（状态/能力/契约/自检/菜单/演练入口），**不**从 slash
  触发真实桌面动作（避免绕过 Web 后台的用户让位策略）。
- 菜单 `cua` 模块 commands 改为 `["cua"]`；watch/reach/web/webphone 归入
  `extend`。`cross_check` 0 error / 0 duplicate，对权威清单覆盖 92/98 ≈ 93%。
- README「97 slash commands」→ 98（20 core + 40 expert + 38 additional），
  与 `python scripts/count_slash_commands.py` 输出一致；
  `bench/api-contract.json` 的 `cli_surface.slash_commands` 基线同步推进。

## 2. 后台常规任务会抢用户键鼠（硬约束漏洞）

v45/v47 只修了**编号直达**路径：`_numbered_click` 特意把非点击动作改走
`_ax_click` 窗口级 XSendEvent，避免落到 `PlatformExecutor`。但 `_run` 对
非编号任务直接 `self._agent.handle(task)`，而 `Executor.execute` 在
background 模式只把 `click/dblclick/rightclick` 交给 `ax_click`：

```python
elif self.mode == "background" and cmd.name in ("click", ...):
    r = self._background_click(cmd)
else:
    out = self.backend(cmd)   # = 真实全局 XTest 注入 !!
```

所以用户在 Web 面板输入「向下滚动」(`scroll -3`) 就会真的滚动全局鼠标滚轮。
真机验证：指针不变只是因为 scroll 不动指针，但注入确实发生
（history 里 `ok=True` 来自全局后端）。

修复（结构性，不是打补丁）：
- `Executor` 增 `background_action: Callable[[Command], str]` 鸭子钩子；
  background 模式下所有 `SIDE_EFFECT` 命令统一收口：click 类走 `_background_click`，
  其余走 `_background_other`；无钩子 → `ExecResult(False, ..., skipped=True)`，
  **绝不调用全局 backend**；`done/observe/say` 等非副作用命令仍放行。
- `_background_click` 在 `ax_click` 缺失时也不再「[降级坐标]」静默抢鼠标，
  改走钩子或拒绝。
- Web 桥接 `_ensure()` 挂 `executor.background_action = self._background_action`；
  后者把 scroll/type/press/hotkey 变成 `xdotool --window` XSendEvent
  （指针/焦点不动），需要绝对坐标/全局输入的 move/drag/open/wait 明确拒绝。
- `_run` 取本轮新增 executor history：若有 `ok=False`，job 改 `state=refused`、
  detail 列出被拒命令、`background_refusals` 进审计，不再报假 `done`。

真机实测（`DISPLAY=:98`）：
`向下滚动` → `done / background_refusals=0 / commands=['scroll -3','done']`，
指针 (777,444) 不变，history `scroll -3 ok=True`；
摘掉钩子 → `refused / background_refusals=1`，detail 明确列出 `scroll -3`，
指针仍不变，history `ok=False, skipped=True`。

## 3. 契约历史基线被嵌套污染，却一直报绿

`/cua contract` 输出暴露：`COMPATIBILITY_BASELINES` 里 1.15/1.16 两条被误写
进 1.14 的字典内部（v46/v47 追加行时把 1.14 的 `capability_keys` 行挤到了
末尾）。`verify_history()` 只读 4 个计数字段，嵌套 dict 不影响结果，所以
`ok=true` 但 `versions` 只到 1.14 —— 历史演进证据是错的。

修复：恢复 17 个平级版本；`verify_history` 增 `shape_ok` 结构校验
（键集恰好 4 个字段、均为 int、无嵌套），`ok` 同时要求 `covered` 与 `shape_ok`。

## 4. 契约 / CI / 验收

- 契约 `cua-api-1.16 → 1.17`，新增 `background_fail_closed`、`main_cli_cua_entry`
  能力键（58→60），登记 1.17 基线；README 生成块由真值重算
  （contract 1.17、capability keys 60、test_files 56、CI steps 24）。
- `scripts/cua_ci.sh` 23→24 步，新增 `scripts/cua_entry_check.py` 门禁：
  权威清单/dispatch/meta/tier/菜单/基线形状/Executor fail-closed/钩子/
  Web 接线 13 项全断言。
- `tests/test_cua_entry.py` 12 项回归（含真机常规任务指针不动）。
- 验收：`bash scripts/cua_ci.sh` 24/24 全通 `CUA_CI_OK`（1300 单测 + 15 真机）；
  `scripts/api_contract.py --check` 绿（717 项）；
  `pytest tests/test_api_contract*.py` 48 passed；web/桥接回归 26 OK。

## 诚实边界

- `/cua` 是只读自检入口；真实桌面动作仍必须走 `python -m cua.cli` 或 Web
  后台 CUA（含 quiet 期让位、安全闸门、审计）。
- `window_scoped` 的 XSendEvent 合成事件多数 toolkit 会忽略；要真副作用需
  显式 `restorative` 或前台模式。
- 模型侧三项能力仍 `false`；对标全部 `comparable=False`；Xvfb 无 AT-SPI；
  workflow 文件仍受 token 缺 `workflow` scope 限制。
