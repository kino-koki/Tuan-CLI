# 借鉴 FreeHand 完善 Tuan：模型可见面做减法，宿主强制面不减防

> 来源：`microsoft/FreeHand`（MIT，MSRA 联合西安交大/浙大/复旦，
> AgentOpt 系列，arXiv:2612.02442《Freehand: The Bitter Lesson Comes to Agent Harnesses》）。
> **理念借鉴，非代码移植**；本包不含 FreeHand 源码。

## 一句话

Tuan 是「做加法」的典型（63 供应商、375 工具、四道闸门、ECS 六平面、协作空间），
FreeHand 用「做减法」证明前沿模型被脚手架拖累。这轮不删 Tuan 的能力，
而是新增一个 opt-in 的 **thin 档位** `tuan_cli/freehand/`：
把模型可见接口砍到 ~200 词 + 一个 bash + 自管上下文 + 一行计量，
同时把权限、沙盒、资源预算原样留在宿主强制层。11 组验收 **92/92**。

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

## 11 组验收（92/92）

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
mode_orthogonal       10/10  厚度 × 四模式正交 / M1-M5 门禁 / 兼容矩阵代码生成
boundary_archive      12/12  三档存档 / 方差与成本 / platform 字段 / 判红门禁
```

`python -m tuan_cli.freehand.selftest`（无特权、纯标准库、离线可复现）。
ECS 20/20、协作空间 53/53、全后端 65/65 仍绿。

## 本轮继续：把「下一步」推到可运行

上一步留了两条：把 thin 做成可选模式、跑分界线测量。这轮落地**装置与门禁**，
不伪造模型结论。

**`mode.py` —— 厚度与权限等级是两个正交维度，不是第五个模式 ID。**
往 `MODE_IDS` 里塞 thin 会破坏四模式注册表、切换器 R1–R5 与既有测试，所以
`tuan_cli/modes/*` 保持只读。叠加门禁 M0–M5：模式 capabilities 是上界
（chat L0、sync L2 的 shell 物理禁用下 thin 的 bash 不得启用）、N1–N6 不可随
模式关闭、yolo 不豁免、未知模型档 fail-safe、平台如实。12 格矩阵由代码生成：
**6 兼容 / 6 拦截**。出网即使模式原生允许，薄档位仍恒定 deny（收紧而非放开）。

**`boundary.py` —— 论文未决问题的可执行测量装置与存档格式。**
固定任务集、只切三档厚度、每任务 3–5 次、报 pass@1 / 方差 / 单任务成本 /
归一化耗时；存档带 `platform` 字段，未跑平台标 `not_run`，绝不伪造三平台数字；
外部语料优先 `bench/external_corpus.py::load_cases`，**接口存在 ≠ 语料已加载**，
没拿到 cases 就判 unavailable；判红门禁对「单平台自评 / 只用自造样本 /
无 platform / 无方差 / 仅 stub」直接 refused。

默认注入确定性 stub 让 runner 离线可复现，存档如实标
`evidence_kind="deterministic-stub"`。stub 的 pass@1 与厚度**刻意无关**
（三档均 0.5556），只有成本随工具/前缀厚度上升 —— 不把「thin 更好」偷偷写进装置。
装置自检的三档 pass@1/方差/成本、门禁理由、12 格矩阵全在工作台可见。

| 新增端点 | 返回 |
| --- | --- |
| `GET /api/freehand/mode` | 正交说明、12 格兼容矩阵、6 兼容/6 拦截、平台清单、M0–M5 |
| `GET /api/freehand/boundary` | 三档聚合预览、外部语料状态、存档设计、判红门禁、诚实边界 |

LIVE 实拍：213 词 / 283 token / 1 工具 / 92/92；模式 5 行（正交 + 四模式）、
分界线 3 档、11 组套件、门禁按预期列出三条拒绝理由；桌面/手机无溢出、无 JS 错误。

## 工作台接线

新增 dock「薄Harness」面板 + 两个同源端点（沿用 `tuan_api` HttpOnly cookie）：

| 端点 | 返回 |
| --- | --- |
| `GET /api/freehand/doctor` | 模型可见面、提示词审计、工具、transcript、meter、厚度、人侧清单、宿主姿态、来源与诚实边界 |
| `GET /api/freehand/bench` | 11 组套件 + 92/92 |
| `GET /api/freehand/mode` | 正交模式矩阵与 M0–M5 门禁 |
| `GET /api/freehand/boundary` | 分界线存档预览与判红门禁 |

LIVE 实拍：213 词 / 283 token / 1 工具 / 92/92；四个减法、六项宿主强制、
三档厚度、正交矩阵、三档存档、11 组套件全部由真实模块产出；
手机端抽屉内可交互，无横向溢出、无 JS 错误。

## 诚实边界

- **未复现 FreeHand 的 11 组基准**。论文的 +5.1 分、45–49% 成本低、17–62% 更慢
  均为作者自测；弱模型上原厂 harness 反赢 5.1–6.7 分。这些数字不作为 Tuan 的宣称。
- 论文把「模型强到什么程度预置才开始帮倒忙」列为未决问题；本包已从
  **协议**推进到**可执行 runner + 存档格式 + 判红门禁**，但默认跑的只是确定性
  stub 自检，**三平台真实测量与分界线结论仍未做**。这正好接上《优化.docx》
  第 3/5 条的缺口：三平台存档与外部语料。
- thin 不是第五个 MODE_ID；`tuan_cli/modes/*` 一行未改。sync(L2) 下 bash 被
  M1 拦截是正确行为，不是 bug。
- 默认档位仍是 standard，thin 需显式声明；没有把 375 工具一刀切删掉，也没有改默认姿态。
- 安全 backlog 的 P0 三件事（默认出网姿态、三平台基准、/undo 口径）
  **未改仓库默认值**；Office 区域定位、TeamGroup 改名、原生适配器补齐仍属后续范围。
- 三条最值钱资产未触碰：API 契约快照、README 数字机器生成+CI 校验、
  十语种 key 零漂移门禁。提示词放在独立资源里，不往 `tuan_cli.i18n` 加 key；
  不改 `core/*` 与 `workflow/*` 既有裁决路径。

## 下一步按价值排序

1. 接真模型与 `bench/external_corpus` 语料，linux/darwin/win32 各跑一份
   带 platform 的存档，公开「模型 × 任务 × 厚度」结果矩阵 —— 先回答「减到什么程度」。
2. 把正交档位做成 CLI/Web 的显式切换入口（当前是 API/面板可观测，未挂 `/mode`），
   N1–N6 仍不可关闭。
3. 再补原生适配器、组织层、Office 共创，以及《优化.docx》的 P0 三件事
   （默认出网姿态、三平台基准、/undo 口径）。

FreeHand 最值得抄的不是「只留一个 bash」，而是**定期清理已经过时的限制规则**；
Tuan 该做的是把决定权按模型能力分层交还，而不是把安全层一起交出去。
