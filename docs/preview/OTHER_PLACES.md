# 完善其他地方：组织层、Office 区域定位、原生适配器

> 承接 ECS 安全系统、协作空间、全后端、FreeHand 借鉴层四轮之后，
> 把各轮文档里**反复列为「剩余边界 / 后续 backlog / 其他地方」**、
> 但从未做过的三处模块补上。opt-in，不改 `main`，不动三条最值钱资产。

## 为什么是这三处

前几轮的诚实边界里，下面几条每次都出现：

| 出处 | 原话 |
| --- | --- |
| AGENT_SYSTEM.md | 「`agent.yaml` 只做极简解析，没有 MyContext 式的组织上下文与岗位治理」 |
| AGENT_SYSTEM.md / BACKENDS.md / FREEHAND.md | 「Office(docx/xlsx/pptx) 区域定位未做（`cell`/`slide` 明确返回 unsupported）」 |
| BACKENDS.md | 「Provider 原生适配器仍是 2 个，gemini/vertex/bedrock/azure/mistral 原生适配器未补」 |
| BACKENDS.md | 「375 工具 tiering、`tuan migrate` 增强属于后续 backlog」 |

这轮不碰「改默认出网姿态 / 三平台基准 / /undo 口径」这类**需要正式决策**的 P0，
而是把上面这些**纯工程能力缺口**做成可运行、可判红、可体检的三块。

## 一、组织层 `tuan_cli/org/`

**`schema.py`**：用仓库自带 `tuan_cli._yaml.safe_load`（零依赖）完整解析 `agent.yaml`，
得到岗位图（id / role / reports_to / department / capabilities / tools / redlines /
approval_chain / context_scope / 委托深度 / 模型档 / harness 档），并给出七道契约：

```
O1 重复 id / 悬空 reports_to / 汇报线成环
O2 角色在角色表中（custom 必须显式审批人）
O3 工具必须声明（未声明给 warn，默认 deny）
O4 审批链不含自己、不超委托深度、末端是人
O5 context_scope 不得超过 org.data_domains 声明的数据域
O6 工具继承取交集，默认 deny
O7 模型能力档位必须显式声明，未知 -> standard
```

**`governance.py`**：
- `MyContext` —— 给每个 agent 生成「我是谁 / 汇报线 / 能用哪些工具 / 红线 /
  找谁批 / 上下文域 / 模型档 / harness 档」的结构化上下文 + 一段短描述文本
  （不含工作流规则词，呼应 thin 档位 A1）。
- 继承口径刻意分开：**工具取交集**（上级能力不自动放宽下级），
  **红线取并集**（上级红线向下传递）。
- `ToolTiering` —— 工具分级引擎：t0-read / t1-write / t2-network / t3-destructive
  由**显式 effect schema** 派生，未声明 fail-closed 判 t3；再与 `effects.parse`
  对代表命令做交叉核对，声明低于实测判红（ORG-T1）。清单注入，**不硬编码 375**。
- `authorize_tool` / `approval_for` / `link_space`：角色上界、默认 deny、
  高风险必须人 gate（触发≠决定）、Space 工牌与组织层取交集不互相放宽。

## 二、Office 稳定区域定位 `tuan_cli/space/office_regions.py`

纯标准库（`zipfile` + `ElementTree`）解析 OOXML 三种格式：

| 格式 | 部件 | 稳定 region |
| --- | --- | --- |
| docx | `word/document.xml` `<w:p>` | `para:N` / `anchor:<文本>` |
| xlsx | `xl/worksheets/sheetN.xml` `<c r="B3">` | `cell:B3` / `cell:Sheet1!B3` |
| pptx | `ppt/slides/slideN.xml` `<p:sp>` | `slide:N` / `slide:N.shape:M` |

「稳定」是这一块真正的难点：**region id 来自元素序号 / 单元格引用，不是字符偏移
或内容哈希**——改了文字之后 id 不变，仍指向同一个单元格/段落/形状。每个 region
另带 fingerprint（内容 SHA-256）用于发现人工改动。`apply()` 只改目标文本节点、
其余 zip 条目原样拷贝，返回 before/after、SHA-256、diff 与新文件 bytes，
并复验「新文件里同一 id 仍指向新文本」。

与既有裁决路径的关系说清楚：**原 `CoCreate.annotate()` 对 `cell`/`slide`
仍返回 unsupported，未修改**；本模块是 opt-in 的 `OfficeCoCreate` 适配器
（注解 → patch → 预览 diff → 人确认 → 记录），且**不自动写用户文件**。
既有的 space 53/53 验收里「Office 区域如实报未实现」的断言说的正是原路径，
保持为真——不是「仓库里从此没有 Office 定位能力」。

## 三、原生 Provider 适配器 `tuan_cli/backends/native_adapters.py`

四个**可构造原生请求**的适配器，纯标准库、零依赖：

| 适配器 | 请求形态 |
| --- | --- |
| gemini | `generateContent` + `x-goog-api-key` |
| azure | deployment 路径 `chat/completions?api-version=...` + `api-key` |
| bedrock | AWS **SigV4** 签名 invoke（hmac-sha256 标准算法） |
| mistral | Mistral 原生 `chat/completions` + Bearer |

契约门禁校验：唯一 name、必填字段、无凭据一律 unavailable、对外输出脱敏不泄露
明文 key、SigV4 可复现且不泄露 secret、URL/body 合规、未知 provider 拒绝。
`call()` 默认**只构造请求不发网络**；请求头里含 key 是正常鉴权，门禁约束的是
对外输出（`_redact`）而非让适配器失去鉴权能力。

诚实标注 `candidate_only`：`backends/providers.py` 的运行时映射**未改**，
能力矩阵仍如实标 2 个原生适配器；这里登记的是新增候选，未接入生产 LLM 路径。

## 五组验收（65/65）

```
org_schema            13/13  agent.yaml 解析 + O1-O7 七道契约 + 环/重复/越界
mycontext_governance  14/14  MyContext / 工具交集 / 红线并集 / tiering / 审批 / 工牌联动
office_regions        17/17  三格式稳定定位 / 改写 / diff / SHA / 原路径 honesty
native_adapters       12/12  四适配器构造 / 脱敏 / SigV4 可复现 / candidate_only
full_doctor            9/9   汇总体检 / 三条资产 / 诚实边界
```

`python -m tuan_cli.org.selftest`（无特权、纯标准库、离线可复现）。
Freehand 92/92、全后端 65/65、ECS 20/20、协作空间 53/53 仍绿。

## 工作台接线

新增 dock「组织」面板 + 两个同源端点（沿用 `tuan_api` HttpOnly cookie）：

| 端点 | 返回 |
| --- | --- |
| `GET /api/org/doctor` | 组织层契约/花名册/MyContext、Office 区域样例、四适配器契约、诚实边界 |
| `GET /api/org/bench` | 五组套件 + 65/65 |

LIVE 实拍：岗位 2 / 分级工具 8 / Office 区域 4 / 65/65；花名册 3 行、
Office 5 行、适配器 5 行、套件 5 行，桌面/手机无横向溢出、无 JS 错误。
LIVE 主回归与补充回归（离线、320dp、横屏、reduce-motion）全部仍绿。

## 诚实边界

- 组织层是 **overlay**：未改 `modes/*`、`core/*`、`workflow/*`、`space/*` 的
  既有裁决路径，也未改默认姿态。工具 tiering 交付的是**引擎**，
  不是给仓库 375 个工具逐一打标的清单。
- Office 定位是 opt-in 适配器，覆盖三种格式的文本型区域；
  **不支持样式/合并单元格/图表/宏**，夹具是最小合法 OOXML，不宣称完整 Office 兼容。
  原 `CoCreate` 的 unsupported 分支保留。
- 原生适配器只做请求构造与契约门禁，**未接生产 LLM 路径**，无凭据如实不可用；
  能力矩阵的原生适配器数仍是 2。
- 安全 backlog 的 P0 三件事（默认出网姿态、三平台基准、/undo 口径）、
  三平台真实测量、外部红队、覆盖率/变异/fuzz、`tuan migrate` 增强仍属后续。
- 三条最值钱资产未触碰：API 契约快照、README 数字机器生成+CI 校验、
  十语种 key 零漂移门禁；`doctor()` 里明确列出。

下一步仍是按价值排序的决策项：改默认姿态 → 三平台出完整数字 → /undo 口径对齐实现，
再谈把原生适配器接进运行时、给 375 工具打标、Office 共创全格式覆盖。
