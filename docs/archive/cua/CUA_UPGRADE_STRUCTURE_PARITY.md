# CUA 升级层 v31–v35：结构契约、跨帧/效果/并行完善与云端分支合并
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

## 云端分支合并
| 分支/PR | 处理 |
|---|---|
| dependabot #5 (mypy)、#3 (checkout v7) | 已 squash 合并进 main，4 个变更文件同步本地 |
| #1 / #2 / #4（workflow 版本 bump） | GitHub 规则拒绝：token 缺 workflow scope，保留开放 |
| kernel-fused / b3-xvi-backup / workbench-preview / wip-merge-b3-xvi | status=behind、0 独立提交，已删除 |
| 已合并 PR 的遗留 mypy 分支 | 已删除 |

## 结构优化：把结构本身做成可校验事实
平铺 60+ 模块靠搬文件优化会成片打断相对导入。`layers.py` 改为注册 8 层、
AST 提取**模块级**依赖图（函数内延迟导入单列，不算环），校验 6 项：

| 检查 | 结果 |
|---|---|
| all_modules_registered / declared_modules_exist | True（含新模块声明先行） |
| no_upward_dependencies | True（**真修** 3 处：重排 assembly/entry/drills 层序） |
| no_cycles | True（模块级依赖无环；2 个"环"实为延迟导入） |
| no_isolated_modules | True（总入度含延迟导入） |
| layer_coverage | True |

遗留 `stream_plan` 标 `legacy_unwired`，不假装不存在。

## 三个补齐模型侧差距的 harness 实现
**跨帧时间推理**：连续帧 → 网格帧差 → 连通域质心/α-β 速度/0.25s 预测落点、
瞬时弹窗生命周期、稳定性 → 纯文本时间线注入 planner prompt。演练实测 6 帧、
变化率 0.068、速度 (137.7, -1.8)、预测 (189, 104.6)，纯文本模型从文本读出
"仍在变化/预测落点/建议"，零像素。

**动作效果校验**：执行后比对观测摘要（帧哈希 16 位、控件树/OCR 计数与签名），
`confirmed / no_change / ambiguous` 分类；连续 2 次无变化升级为 re-observe
请求与安全替代，经 `runtime.effect_hooks` 真接线。演练序列
`not_applicable → confirmed → no_change → no_change`。

**并行重叠调度**：4 真线程 capture/plan/review/action，命令仍过既有协议、
SafetyGate、Executor。演练实测首动作 52ms < 规划流结束 306ms、规划期间采集
62 帧、急停后在途动作取消 5 条。dry-run 下执行器按设计 skipped，报告如实标注
"派发到真实执行器"而非"注入物理事件"。

## 验收
契约 `cua-api-1.13`（42 工具 / 35 方法 / 40 开关 / 54 能力键）；20 步 CI 全通。
README 中英文同步，生成数字块由 `readme_cua_numbers.py` 现场重算。

## 口径不变
模型侧三项仍 false；对标所有 `comparable=False`；真机为无 auth Xvfb；
workflow 文件改动仍受 token scope 限制。
