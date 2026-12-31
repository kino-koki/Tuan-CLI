# CUA 升级层 v10–v12 完善记录
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

## 核心修正：从「挂对象」到「真接线」
v8/v9 的编号观测、充分性门控、任务分级与预算此前只是挂在 agent 上的旁路对象，
`Runtime.handle` 并不消费。v10 以 `Runtime.hybrid` 可选钩子真正接入：

| 钩子 | 作用 |
|---|---|
| `before_handle` | text_only 下视觉必需任务直接 blocked 并留审计 |
| `augment_prompt` | 编号纯文本清单注入 planner prompt |
| `wrap_stream` | 模型输出 `#2` → 增量转换 `click 550 320` → 既有安全闸门 |

`hybrid=None` 时主链路逐字不变，387 个既有测试零回归。

## 真实缺陷修复
- 中文短语后 `\b` 边界过宽后遗留：「选中保存项」「帮我保存一下文件」因含
  「保存」被误短路为 ctrl+s。新增任务宾语句守卫，只有真正的语音固定动作才短路。
- `#2` 会被 `parse_line` 当注释丢弃，故转换必须在解析器之前完成。
- 审计器曾静默吞异常，被静态门禁以 fail-open 风险拦下并修复。

## 可观测性
`hybrid_audit.py` 把能力判定、降级原因、拒绝、预算、图像出口状态与闸门动作
汇成时间线，支持 JSON / JSONL 导出与 kind/mode 过滤；CLI / MCP / ACP 三处可查。
`image_exits()` 是本 harness 自身出口的机器校验，不声称扫描模型内部。

## 契约兼容演进
`cua-api-1.0` 基线由远端 commit `320e3d1287` 复核（23 工具 / 16 方法 /
21 开关 / 30 能力键），逐级只增不删，至 `cua-api-1.5`：
26 工具 / 19 方法 / 24 开关 / 39 能力键。`verify_history()` 与
`compatibility()` 对删除/改名直接报 breaking。

## 闭环评测
`text_only_eval.py` 在真实 X11（Xvfb 无 auth，真实 XTest 注入）上跑 4 个
不同位置/尺寸的窗口任务：真实控件树 → 编号视图 → 文本模型只输出编号 →
真实关窗 → 状态检查器验证。**4/4 通过，P50 约 1.4s，
`image_to_model=false`，图像出口扫描 clean，非 OSWorld 官方基准。**

## 口径不变
`model_native_video` / `model_native_audio` / `internal_activation_access`
仍为 false（外部模型依赖）；校准图仍为白底蓝色方形；
`.github/workflows/cua-ci.yml` 仍受 token 的 workflow scope 限制，
`scripts/cua_ci.sh` 为 CI 等价入口。
