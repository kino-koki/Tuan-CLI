# 借鉴 FreeHand 完善 Tuan：模型可见面做减法，宿主强制面不减防

> 来源：`microsoft/FreeHand`（MIT，MSRA 联合西安交大/浙大/复旦，
> AgentOpt 系列，arXiv:2612.02442《Freehand: The Bitter Lesson Comes to Agent Harnesses》）。
> **理念借鉴，非代码移植**；本包不含 FreeHand 源码。

## 一句话

Tuan 是「做加法」的典型（63 供应商、375 工具、四道闸门、ECS 六平面、协作空间），
FreeHand 用「做减法」证明前沿模型被脚手架拖累。这轮不删 Tuan 的能力，
而是新增一个 opt-in 的 **thin 档位** `tuan_cli/freehand/`：
把模型可见接口砍到 ~200 词 + 一个 bash + 自管上下文 + 一行计量，
同时把权限、沙盒、资源预算原样留在宿主强制层。九组验收 **70/70**。

## 为什么这两件事不冲突

论文/报道给出的分工是：**怎么解题归模型，权限、沙盒和资源预算归宿主环境强制**。
FreeHand 的 Alpha 明确写着没有沙箱、没有执行前审批，命令以用户权限直接运行，
官方建议用容器/VM 包一层；它的 `pre_bash` 钩子与 `shell_environment_policy`
只是可选的用户侧过滤。这恰好是 Tuan 已经做了三年的那一半。

所以借鉴的是**模型可见接口**，不是安全姿态：

| FreeHand 的减法 | Tuan 落地 | 宿主不减的对应项 |
| --- | --- | --- |
| A1 ~200 词描述性提示，无工作流规则 | `runtime.py`，213 词 / ~283 token，带规则词门禁 | N6 策略版本/trace 仍全程可审计 |
| A2 唯一 `bash(command, timeout_s?, description)`，模型自设 1–86400s | `bash_tool.py`，默认 120s，宿主硬上限 900s | N5 effects 解析 + ECS 裁决 + 沙箱档位如实报 enforced |
| A3 模型自管 `transcript.json`，`last_good` 回退 | `transcript.py`，加结构护栏与 SHA-256 版本快照 | N3 审计 fail-closed；T1–T5 只许裁剪、不许注入 system/tool |
| A4 每轮一行 context/tokens/cached/cost/elapsed 计量 | `meter.py`，价格注入、预算联动 | N3 预算超额由宿主强制，计量只是反馈 |
| **反转**：弱模型拐杖 / 强模型牢笼 | `thickness.py` 三档 + 分界线测量协议 | 未知档位 fail-safe 落 standard，绝不凭模型名自动降级 |

`policy.py` 把六项不可减写成只读清单（N1 出网默认 deny、N2 DENY/ISOLATE 硬拒、
N3 审计 fail-closed、N4 账本口径如实、N5 effects+ECS、N6 策略版本与 trace），
任何「为了极简关掉任一项」的请求直接 `refused`。

## FreeHand 的硬伤在 Tuan 这边怎么补

| FreeHand Alpha 限制 | Tuan 薄档位 |
| --- | --- |
| 无沙箱、无审批，命令以用户权限跑 | pre_bash hook → effects → ECS → 出网 deny → 审计 → 超时封顶 → 进程组执行 → 三源证据 |
| 无逐次确认 | ECS `ask` 裁决落人工 gate（FreeHand 没有这一层） |
| `shell_environment_policy` 过滤 `*KEY*/*SECRET*/*TOKEN*` | `scrub_env()` 默认剥离 KEY/SECRET/TOKEN/PASSWORD/CREDENTIAL |
| `/undo` 快照排除 ignored 文件、>1MB、node_modules、工作区外、网络副作用 | 账本口径如实标 best-effort，不宣传精确 /undo；shell 副作用仍在 ledger 之外 |
| 超时由模型定但无宿主预算 | 模型自设 1–86400s，宿主 900s 硬上限；`os.killpg` 杀进程组不留孤儿 |
| 输出 >4MB 只读头尾 2MB | 同口径落盘截断到 `log/outputs/t{turn}_c{n}.txt` |

人用的一侧也不减：`human_side.py` 由**仓库完整文件树与端点代码生成**对照清单，
12 项（终端/流式、浏览器工作台、中断、会话恢复、按轮撤销、模型切换、成本与上下文显示、
ACP v1、HTML 导出、文件树/Git diff、审批门禁等）全部核到证据，缺口如实标 gap。
精简模型接口和减少用户功能，是两个不同的设计选择。

## 九组验收（70/70）

```
prompt_minimalism      8/8   213 词 / ~283 token / 1 工具 / 0 提醒 / 无阈值压缩
bash_only_tool         9/9   唯一 bash、必填项、默认 120、范围、宿主封顶
host_enforcement       9/9   出网 deny / 删除硬拒 / 不透明 fail-closed / pre_bash / 六项不可减
timeout_and_exec       8/8   真实执行、输出落盘、进程组超时杀、后台与中断
self_managed_context   8/8   裁剪采纳 / 注入回滚 / 字段白名单 / 坏格式回滚 / last_good
meter_feedback         6/6   单行脚注 / 累计与缓存 / 价格注入 / 预算超额
thickness_boundary     8/8   三档 / 未知 fail-safe / 分界线协议 / 不自宣称
human_side             6/6   清单代码生成 / 如实标 gap
full_loop              8/8   run_turn 闭环 / doctor / 诚实边界 / 三条资产
```

`python -m tuan_cli.freehand.selftest`（无特权、纯标准库、离线可复现）。
ECS 20/20、协作空间 53/53、全后端 65/65 仍绿。

## 工作台接线

新增 dock「薄Harness」面板 + 两个同源端点（沿用 `tuan_api` HttpOnly cookie）：

| 端点 | 返回 |
| --- | --- |
| `GET /api/freehand/doctor` | 模型可见面、提示词审计、工具、transcript、meter、厚度、人侧清单、宿主姿态、来源与诚实边界 |
| `GET /api/freehand/bench` | 九组套件 + 70/70 |

LIVE 实拍：213 词 / 283 token / 1 工具 / 70/70；四个减法、六项宿主强制、
三档厚度、九组套件全部由真实模块产出；手机端抽屉内可交互，无横向溢出、无 JS 错误。

## 诚实边界

- **未复现 FreeHand 的 11 组基准**。论文的 +5.1 分、45–49% 成本低、17–62% 更慢
  均为作者自测；弱模型上原厂 harness 反赢 5.1–6.7 分。这些数字不作为 Tuan 的宣称。
- 论文把「模型强到什么程度预置才开始帮倒忙」列为未决问题；本包只给出
  **分界线测量协议**（固定模型与任务集、只切厚度、3–5 次报 pass@1/方差/成本、
  外部语料、带 platform 字段的三平台存档、公开模型×任务矩阵），**真实测量未执行**。
  这正好接上《优化.docx》第 3/5 条的缺口：三平台存档与外部语料。
- 默认档位仍是 standard，thin 需显式声明；没有把 375 工具一刀切删掉，也没有改默认姿态。
- 安全 backlog 的 P0 三件事（默认出网姿态、三平台基准、/undo 口径）
  **未改仓库默认值**；Office 区域定位、TeamGroup 改名、原生适配器补齐仍属后续范围。
- 三条最值钱资产未触碰：API 契约快照、README 数字机器生成+CI 校验、
  十语种 key 零漂移门禁。提示词放在独立资源里，不往 `tuan_cli.i18n` 加 key；
  不改 `core/*` 与 `workflow/*` 既有裁决路径。

## 下一步按价值排序

1. 跑分界线测量：同一批任务 × 同一模型 × thin/standard/scaffolded 三档，
   三平台各出存档，用外部语料判红 —— 先回答「减到什么程度」再谈默认切换。
2. 把 thin 档位做成 CLI/Web 可选模式（`/mode thin`），但 N1–N6 不可随模式关闭。
3. 再补原生适配器、组织层、Office 共创，以及《优化.docx》的 P0 三件事。

FreeHand 最值得抄的不是「只留一个 bash」，而是**定期清理已经过时的限制规则**；
Tuan 该做的是把决定权按模型能力分层交还，而不是把安全层一起交出去。
