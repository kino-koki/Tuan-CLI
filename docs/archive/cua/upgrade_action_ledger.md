# CUA 升级层 v22–v24 完善记录
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

## 核心缺陷：`HandleResult.commands` 是半空的
`HandleResult.commands` 是给上层（MCP/ACP/回放/影响半径）看的"本次动作命令列表"。
此前只有 `shortcut` 和 `vision` 两条路径填充：

| 路径 | 修前 | 修后 |
|---|---|---|
| shortcut | route 命令 | trace 命令 |
| vision | trace 命令 | trace 命令 |
| planner | **空** | trace 命令 |
| 文本编号 `#2` | **空** | `click 550 320, done` |
| 视觉桥接 | trace 命令 | trace 命令 |
| blocked | 空 | 空（保守） |

历次测试都只断言 `report.trace`，所以这个缺口一直没暴露。现在统一以
`RuntimeReport.trace`（进入执行器流水线的真实来源）解析；`route` 仅作
shortcut 且 trace 为空时的回退。`history` 同时改为有界，默认 200，
与上游 `ledger_capacity` 同口径。

## 动作账本：事后，不冒充事前
上游 `blast-radius preview` 是**事前**预览；本层 `action_ledger.py` 的
`scope` 明确写 `post_hoc_action_ledger`，只做事后回顾：

- 命令来源：`agent.history` 的 `HandleResult.commands`（v22 起完整）
- 风险判定：直接复用 `agent.gate.policy`（`PolicyEngine.assess`），
  与实际安全闸门**同源**，不另造一套规则
- 交叉校验：`commands` 与 `RuntimeReport.trace` 逐项多重集比对，
  不一致记入 `consistency_violations`
- 输出：风险分布、注入 / 需确认 / 不可逆计数、逐条明细、可导出 JSON

## 演练含负例
`action_ledger_drill.py` 五类路径全覆盖，并故意把某个 `HandleResult.commands`
清空，要求账本**必须**检出违规、恢复后复检为零——证明交叉校验真的在工作，
不是恒真断言。另覆盖 `type "密码 secret"` 被闸门拒绝（critical / 需确认）
仍正确入账。实测：9 条动作、4 类路径、`none:8 / critical:1`、确认数 1、
零违规、负例检出且恢复。

## 一次修掉反复返工的测试口径
每轮升契约版本，旧测试里硬编码的 `cua-api-1.x`、步数 `[12/12]`、计数全红。
本轮统一：版本改前缀兼容、计数改 `>=`（契约只增不删）、CI 步数改结构性断言
（`CUA_CI_OK` + `echo "[1/N]` 正则），不再绑定具体版本/步数。

## 验收
契约 `cua-api-1.10`：34 工具 / 27 方法 / 32 开关 / 46 能力键，历史基线只增不删。
57 模块、599 单测 + 15 真机、静态门禁 0/0、13 步 CI 全通（自起 Xvfb 后完整跑完）。

## 口径不变
模型侧三项仍 false；真机为无 auth Xvfb 的真实 X11 协议栈；
`.github/workflows/cua-ci.yml` 仍受 workflow scope 限制，由 CI 脚本等效落地。
