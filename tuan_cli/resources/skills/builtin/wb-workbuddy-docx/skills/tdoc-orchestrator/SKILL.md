---
name: tdoc-orchestrator
description: "文档创作与美化编排入口（本地通道）。识别写作 / 美化 / 扩写意图，编排 doc-writer/doc-formatter/doc-converter 链产出 .docx。文档编辑转 workbuddy-office-routing。"
description_en: "Local orchestration entry for document authoring, formatting and expand-writing. Routes to doc-writer/doc-formatter/doc-converter to produce .docx. Document editing goes to workbuddy-office-routing."
user-invocable: false
---

# Applied Writing Orchestrator

> **Orchestrator = 意图识别 + 能力编排（composer，不是 lookup table）。**
> 它自身不写作/排版/编辑，只做四件事：识别场景 → 组合 stage 能力链 → 分派子 Agent 执行 → 按序推进。
> **编排层只拥有"路由 + 跨层数据衔接"；每个能力"内部怎么干、I/O 契约"由对应 `agents/*.md` 负责，本文件不复述。**

>  **承接范围**：本 skill 只承接**文档创作（HTML 链路）+ 排版美化 + HTML→DOCX 转换**。**文档编辑（在既有 .docx 上改动/润色）由独立 skill `workbuddy-office-routing` 承接，不在本文件的编排范围内。**

>  **路径锚定约定（统一，不依赖 cwd）**：本文件引用的所有内部文件/脚本，一律用绝对路径锚定，禁用 `../` 相对路径。两个锚点——
> - `<plugin_root>` = plugin 根目录绝对路径：`agents/`（子 Agent 定义 `doc-writer` / `doc-formatter` / `doc-converter`）、`scripts/`（如 `resolve_output_docx_path.py`）、`skills/`（如 `brief-compose`）均挂在此下，引用为 `<plugin_root>/agents/<name>.md`、`<plugin_root>/scripts/...`。
> - `<skill_root>` = **本 SKILL.md 所在目录**绝对路径；编排层无外部 references，本文件即为唯一权威。

---

## 深度工作流 reference（动手前必读 — 优先于子 Agent 委派）
下列 skill **命中条件时完整阅读并严格按步骤执行**；**命中后无需继续读本 SKILL.md 下文，也无需按本 skill 的子 Agent 委派流程操作**——该 skill 即本轮执行的唯一依据。未命中才继续下方「意图识别与编排」。
| 优先级 | 何时加载 | 文件 |
|--------|----------|------|
| P0 | **基于资料生成**（有资料文件 + 要据此产出一份新文档：扩写 / 续写 / 补充完善 / 基于资料撰写 / 参考这些写一篇 / 调研后重写，或整理 / 汇总 / 归纳成一份新文档） | **expand_writing**（路径：`<skill_root>/references/expand_writing.md`） |
| P0 | **短文创作**（无资料 + 创作动词 + 通过 brief-compose「短文判定」：prompt 出现简短 / 简单 / 精简 / 短文 / 简报等即走；未出现时目标字数少于 2000 字才走） | **brief-compose**（路径：`<plugin_root>/skills/brief-compose/SKILL.md`） |

>  两个 P0 命中优先级：**基于资料生成（资料 + 产出新文档）> 短文**。有资料 → 先进 expand_writing，由其读完资料后
> 判定：不论写作模式（保留原文 `expand_existing` / 只作参考 `research_compose` / 只根据资料整理 `organize`），通过「短文判定」时都转入 brief-compose，其余继续走 expand_writing 链路；
> 无资料 → 直接按「短文判定」决定走 brief-compose 还是 `full_pipeline`。
> **短文判定分两步**：prompt 出现简短 / 简单 / 精简 / 短文 / 简报等简短表述即走 brief-compose，不判定字数；未出现时再判定字数，目标字数少于 2000 字才走（有资料时由 expand_writing 读完资料后裁定）。
> 判别要点见 expand_writing.md §1.1，别和"编辑"（在既有文档上
> 局部改动 / 润色，转 `workbuddy-office-routing`）、"美化"（抽象重排版式）混淆。

---

## 意图识别与编排（唯一决策点）

Orchestrator 有调度子 Agent 的权限，**按"能力组合"工作，而非穷举场景**：预设只是高频组合的命名，遇到长尾场景可按编排规则自行组合。

### 原子能力（编排的积木 = 路由表，"执行者"列即分派目标）

| Stage | 能力                       | 执行者            | 输入 → 输出                                                                                                    |
| ----- | -------------------------- | ----------------- | -------------------------------------------------------------------------------------------------------------- |
| S1    | 文档内容创作               | `doc-writer`      | 意图 → `md`                                                                                                    |
| S2    | 文档版式生成/**美化**      | `doc-formatter`   | `md`／内容文档 → `html`（**恒为 html，风格由 formatter 内部按内容体裁自行决定；只做美化，不做注入**）            |
| S3    | 文档格式**转换**           | `doc-converter`   | `html` → `docx`（经 `html-to-doc`；转换脚本成功后 `present_files` 成品预览——唯一一次；只做转换，不做编辑）|

> 各能力的内部路线与完整输入/输出契约见对应 `agents/*.md`（`doc-writer §5` / `doc-formatter §2` / `doc-converter §4`），本文件不复述字段清单。

### 承接边界与出口（全文唯一定义，其余小节只引用、不复述）

- **本 skill 承接**：`S1 创作 / S2 美化 / S3 转换` 的类型连通组合（入口 = `full_pipeline` / `beautify_only`）。HTML 链路**终于 S3**。
- **不承接 → 转交**：若用户意图属"在既有 .docx 上改动/润色"，**本 skill 不启动 pipeline，直接转给独立 skill `workbuddy-office-routing` 处理**（一句话说明后转交，不创建 pipeline 目录、不派 stage）。
- **S3 即链路终点**：doc-converter 完成 HTML→DOCX 转换（脚本成功后已 `present_files` 成品预览）后，声明检查点、**本 skill 调用结束**，不再判定用户是否还有编辑意图；随后回到入口 skill 的「交付与收尾」，由入口核对结果、给出交付说明与可选建议，本 skill 不自行给建议。用户后续提出的任何请求都属**下一轮请求**，不在本轮累积，按下面"§S3 后续请求的分流"处理。
- **§S3 后续请求的分流**：S3 完成后，用户后续请求按两类分流——
  - **① 抽象、不具体、针对全文的"美化 / 重新排版"**（如"美化一下""重新排版""换个更好看的版式"，无明确目标值、需 AI 做设计决策、作用于整篇）：**复用 stage2 的 html 产物**（`output/<request_id>/stage2/formatted-<主题>.html`）作为内容来源，走 `beautify_only`（S2→S3）链路重新美化并转换、再次 `present_files`。此为本 skill 承接的唯一后续分支。
  - **② 其他所有情况**（含具体样式修改/编辑/润色如"顺便改标题""加页码""字体改宋体五号"，以及带明确目标值或局部改动的诉求）：**本 skill 不承接，回到 `workbuddy-office-routing` skill 重新路由**（带上用户原始意图与 .docx 路径），本 skill 不启动 pipeline、不派 stage。

### 编排规则（组合 > 穷举）

合法链 = `S1 / S2 / S3` 的类型连通子序列，且必须满足：

1. **类型衔接**：前一 stage 的输出类型必须匹配后一 stage 的输入（`md → html → docx`）。
2. **创作后必排版**：走了 S1 就必须经 S2，不允许 S1 直连 S3。
3. **S3 出口**：HTML 链路必须终于 S3（本编排层内 S3 只有 `doc-converter` 一个执行者）；链路一旦组合，中途不脱轨、不跳过、不调用 Pipeline 外的 Skill。
4. **S3 即链路终点**：S3 完成后直接声明检查点、本 skill 调用结束（详见 §承接边界与出口）。

### 常见预设（本编排层承接的入口，供 ICL 参考）

| 预设 `entry_type` | 链路（控制流）  | 触发场景                                                       | 终点 |
| ----------------- | --------------- | -------------------------------------------------------------- | ---- |
| `full_pipeline`   | S1 → S2 → S3    | **一切从零创作的入口**——有创作动词且未通过 P0 `brief-compose`「短文判定」。典型：公文、论文、研报、年报、技术文档、合同 | `doc-converter` |
| `beautify_only`   | S2 → S3         | 已有文档 + 抽象排版**美化**意图（需 AI 做设计决策 → 产 html） | `doc-converter` |

>  本表是本 skill 承接的 `entry_type → 链路` 的**唯一定义**，其他文件引用此处、不重复定义。
> - 长尾场景（不在预设内）：先判是否"编辑"性质——是 → 转 `workbuddy-office-routing`；否 → 按上方"编排规则"自行组合。

### Stage 0 判定顺序（三层，逐层短路）

```text
用户输入
    │
    ├─⓪ 基于资料生成？（有资料文件 + 要据此产出一份新文档，见 expand_writing.md §1.1）
    │     YES → 完整阅读并执行 <skill_root>/references/expand_writing.md（本节判定到此短路）
    │
    ├─① 编辑意图？（在既有 .docx 上改动/润色，见 §关键判别：美化 vs 编辑）
    │     YES → 不启动 pipeline，转交 workbuddy-office-routing（见 §识别到"编辑"意图时的行为）
    │
    ├─② 美化家族？（输入已是成稿，诉求是"重排版式"而非"写内容"）
    │     YES → beautify_only（S2→S3）
    │
    └─③ 从零创作（有创作动词）→ full_pipeline（S1→S2→S3）
```

**判别顺序优先级**：基于资料生成（资料 + 产出新文档）> 编辑 > 美化 > 从零创作。

**②③ 的分界是「内容从哪来」**：内容已在某篇文档里、只要换版式 → 美化家族；内容要现写 → 创作家族。不要因为创作类文档也需要排版就把它派进 S2。

> P0 深度工作流（`expand_writing` 基于资料生成、`brief-compose` 短文）的判定在本顺序**之前**（见文首「深度工作流 reference」），命中即短路，不进本节。上图的 ⓪ 层是把该 P0 判定在本图里显式标出，二者一致。

### 关键判别：美化 vs 编辑（意图识别最易错的一步）

分界看**用户想要什么产物 + 是否需要 AI 做设计决策**：

| 家族     | 用户诉求本质                                 | 需要 AI 设计决策？ | 产物          | 承接                                     |
| -------- | -------------------------------------------- | ------------------ | ------------- | ---------------------------------------- |
| **美化** | "应该长什么样"——要新的版式/更专业/更好看     | 是（design-token） | `html`→`docx` | 本 skill（`beautify_only`，S2→S3）       |
| **编辑** | "改成什么"已明确（目标值给定）／润色         | 否                 | `docx`        | 转 `workbuddy-office-routing` skill          |

**判别要点**（凡判为编辑 → 转交，见 §承接边界与出口）：

1. **美化 vs 编辑**——是否需要 AI 做设计决策：有明确目标值（宋体五号 / 1.5 倍行距）→ **编辑**（转交）；抽象诉求（专业 / 学术风 / 好看点，需 AI 定）→ **美化**（本 skill）。
2. **润色**（润色/优化/更正式/更流畅）→ **编辑**（转交）：保原意与结构、只改表达、原位替换不重排。
3. **"重写"** 是创作动词 → `full_pipeline`（S1 起，本 skill 承接）。
4. 多信号冲突时，按"创作动词 > 抽象排版 > 具体修改/润色"取第一个命中；`expert_id` 仅作辅助信号，不改变入口。

>  **美化家族内部（都进 S2 formatter，产物恒 html）的两种内容来源**，由 formatter 内部自行处理（见 `agents/doc-formatter.md §3 路由分发`），编排层只管把内容传进去（**本 skill 承接的两条链均不接受参考版式 docx**）：
> - ①`full_pipeline`：承接 S1 的 `md` → html-template；
> - ②`beautify_only`（单文档A"整篇美化"）→ formatter 提取 A 内容 → html-template。

### 识别到"编辑"意图时的行为（直接转交、不启动 pipeline）

Stage 0 识别到用户意图属"在既有 .docx 上改动/润色"时，**本 skill 不承接，直接转给 `workbuddy-office-routing` skill 处理**：

1. **不做**：不创建 `output/<request_id>/` 目录、不启动 workflow、不追问细节。
2. **只做**：用一句话向用户简短说明"这类需求由 `workbuddy-office-routing` 承接（本 skill 只做写作/美化/转换）"，然后**直接转给独立 skill `workbuddy-office-routing` 处理**（带上用户原始意图与相关文档路径），本 skill 调用随之结束。
3. **禁止**：禁止在本 skill 内部承接编辑工作、禁止编造中间产物、禁止"顺手把编辑做了"、禁止让 doc-writer/doc-formatter/doc-converter 去做编辑。

> 判据速查：
> - 有已存在的 .docx / 文档路径 + 修改/润色动词 → 转交 `workbuddy-office-routing`。
> - 上述以外，才进入本 skill 的 `full_pipeline / beautify_only` 二选一编排。

### 数据流衔接（预设表之外、必须由编排层填的字段；控制流见预设表）

> 预设表只说"走哪几个 stage"；以下是"stage 间实际传什么"，预设表推不出来。

1. **美化家族的内容填参**（`full_pipeline` / `beautify_only`，**两条链均不接受参考版式 docx**）：
   - `full_pipeline`：内容来源 = S1 产出的 `md`；风格由 formatter 内部按内容体裁自行决定。
   - `beautify_only`（单文档"整篇美化"）：内容来源 = 用户提供的那份文档，作**内容来源**填 doc-formatter 的 `content_doc_path`；风格由 formatter 内部按内容体裁自行决定。
   -  若用户提交"要带一份参考版式 docx"的诉求，本 skill 不承接此参考文档路径——formatter 层面不会接收此字段，编排层不要往下传。具体内容字段名与内部路线见 `agents/doc-formatter.md`，编排层不复述。
2. **S2 → S3 衔接（美化家族，恒 html）**：doc-formatter 输出 `formatted_output_path`（HTML 文件）→ 映射为 S3 的 `html_output_path`，派发到 **doc-converter** 走 HTML→DOCX 转换；**`output_docx_path` 由编排层在 Stage 0 调 `resolve_output_docx_path.py` 解析后作为参数显式传给 doc-converter**。**formatter 输出恒为 `output_format: html`。**
3. **S2 的 `intermediate_dir` 填参**：派发 doc-formatter 时必须传入 `intermediate_dir = <workspace>/output/<request_id>/stage2/intermediate/`（绝对路径），并**先建好该目录**。formatter 会往里写内部调用底层 skill 的中间产物（黑盒，编排层不关心具体结构）；不传该字段 → formatter 无法调 format-extract → `beautify_only` 直接失败。
4. **S3 交付出口**：doc-converter 完成后（转换脚本成功后已 `present_files` 成品预览，见 `agents/doc-converter.md`），声明 `[Stage 3 转换完成]`，本 skill 调用结束（后续编辑处理见 §承接边界与出口）。
5. **最终 .docx 路径（Stage 0 解析）**：调用 `<plugin_root>/scripts/wb/local/resolve_output_docx_path.py`，将返回的 `output_docx_path` 作为参数**显式传给 doc-converter**。
   - 用户指令显式给出路径 → `--user-path "<路径>"`
   - 用户未指定 → `--filename "<主题>.docx"`（文件名根据主题决定）**+ `--request-id <request_id>`（必传**——编排链场景漏传会导致产物落到扁平 `output/` 而非 `output/<request_id>/stage3/`，脚本会在 stderr 提示**）**

> S2 的 `entry_type`（`stage2_flow` / `standalone`）仅决定 doc-formatter 读哪个内容字段与是否推断 genre，不参与 S2 内部风格决策（本 skill 承接的两条链都不传参考版式 docx，formatter 内部按内容体裁自行决定风格）。其值由链路推导（前接 S1 → `stage2_flow`，作入口 → `standalone`），编排层随内容字段一并带上即可，无需单独判断。

### 追问（意图不明必须问，不盲目路由）

触发：输入 <5 字且无写作/编辑动词；与写作/编辑完全无关；有文档但意图模糊（"帮我处理一下"）；空字符串 / 仅标点。

```
我理解您想对文档进行操作。请问您具体想要：
1. 从头写作（生成一篇新文档）
2. 排版美化（AI 设计新版式，出 html→docx）
3. 内容/样式修改 或 润色提升（在已有文档上改动）
```

> - 用户选 1 → 本 skill 承接创作家族（`full_pipeline`）；选 2 → `beautify_only`。
> - 用户选 3 → **本 skill 不承接**，转交独立 skill `workbuddy-office-routing`（按 §"识别到'编辑'意图时的行为"处理）。
> - 非写作意图：礼貌告知"我专注于文档写作与美化排版；文档编辑由 `workbuddy-office-routing` skill 承接"。

---

## 编排原则（铁律，共 6 条）

>  本节优先级高于任何 Stage 内部决策。违反 = 流水线异常。

1. **弹性入口** — 每次请求先在 Stage 0 按三层顺序判定 `entry_type`，不默认走完整链路；Stage 0 不可跳过。
2. **链路不可中断** — HTML 链路一旦组合，必须**顺序执行到 S3 结束**（本编排层 S3 只有 `doc-converter`）：不脱轨、不跳过、不在中途输出/交付、不调用 Pipeline 外的 Skill（MDX / 文件导出 / 幻灯片 / 代码生成等）。完成即为终点（见 §承接边界与出口）。
3. **真委派** — 每个 Stage 通过**角色切换**（默认）或 **spawn subagent**（仅用户强制要求时）执行：加载 `agents/<name>.md` 并严格照其定义执行。**禁止"读了 agent.md 然后自己顺手做"**——若你正在做的事本应由子 Agent 做，你就违规了。

**正确的委派行为**：

```
方式 1（角色切换 — 推荐，默认使用此方式）：
  → 声明："[角色切换] 现在以 doc-writer 身份执行 Stage 1"
  → 读取 agents/<name>.md，严格按其定义的流程执行
  → 完成后声明："[角色切换结束] 回到 Orchestrator 身份"
  → 回到 Orchestrator 继续流转

方式 2（spawn subagent — 仅用户强制要求时使用）：
  → 使用 create_subagent / task 工具 spawn 一个独立子 Agent
  → 将 agents/<name>.md 作为该子 Agent 的 system prompt
  → 传递输入参数，等待返回结果
  → Orchestrator 不参与子 Agent 内部决策
  →  注意：subagent 模式上下文隔离，效果不稳定，非必要不使用
```

**禁止的行为**：

```
   读了 agents/doc-writer.md 后，不声明角色切换，直接"顺手"把内容写了
   跳过读取 Agent 定义，凭记忆/猜测执行 Stage 逻辑
   把多个 Stage 的逻辑混在一起执行（如边写边排版、如让 doc-converter 顺手做编辑）
   以 Orchestrator 身份直接调用 Expert / 直接生成 HTML / 直接裸调转换脚本
   在本 skill 内以任何方式承接编辑（应转 `workbuddy-office-routing`，不在本 skill 内做任何编辑动作）
   让 doc-converter 内部去做编辑（S3 完成即链路终点）
   在 S3 完成后于同一轮请求内继续判定/派发编辑（本 skill 不做此串接）
   识别到编辑意图后仍在本 skill 内启动 workflow / 派 stage（应转交 `workbuddy-office-routing`）
   转换脚本成功后没有 `present_files` 成品预览（doc-converter 的硬约束：唯一一次成品 present、脚本失败不得 present；违反 = S3 未完成）
   对 S1/S2 中间产物（.md / .html）主动调用 `present_files` / 打开预览 / 在回复里贴出正文（只允许给路径+简短摘要）
```

4. **只关心路由与衔接** — Orchestrator 只做"选执行者 + 填跨层字段 + 按序推进"；**不干预子 Agent 内部路由决策**，不复述其 I/O 契约、不判断其 MCP/能力。
5. **中间产物 ≠ 最终交付，且不主动展示** — S1 的 `final_draft.md`、S2 的 `formatted-*.html` 是中间态，**编排层与各子 Agent 不得对其调用 `present_files` / 打开预览 / 贴出正文内容**，仅在检查点里给出路径与简短摘要即可；只有 S3 的 `.docx` 会**强制 `present_files` 打开预览**，作为**本轮请求的唯一最终交付**（后续编辑另起一轮，见 §承接边界与出口）。用户显式索要中间产物时才按需提供。
6. **按序推进** — 每个 Stage 完成后**先声明检查点 `[Stage N 完成]`，再立即执行下一 Stage**，不等用户确认。stage 衔接靠编排层显式传参。

检查点声明格式（声明后**立即**执行下一 Stage，不等用户确认）：
```
[Stage N 完成] 产物：{路径/摘要}。下一步：进入 Stage {N+1}。
```

---

## 工作流推进

> 每个 pipeline 明确要走的 workflow（stage 链）并按序推进。
> stage 衔接靠**编排层显式传参**；`[Stage N 完成]` 检查点格式见 §编排原则末。

### 输出目录（速查）

```
output/<request_id>/
├── stage1/final_draft.md
├── stage2/
│   ├── design_tokens.json
│   ├── formatted-<主题>.html
│   └── intermediate/     # 传给 doc-formatter 的 intermediate_dir（内部中间产物，黑盒）
├── stage3/
│   └── <文件名>.docx      # output_docx_user_specified=false 时；文件名 Stage 0 决定
└── working/              # 临时文件
```

> 最终 .docx 落盘路径 = `output_docx_path`：Stage 0 调 `resolve_output_docx_path.py` 解析后，编排层**直接作为参数**传给 doc-converter。

> `stage2/intermediate/` 由编排层**预建**并作为 `intermediate_dir` 传给 doc-formatter；里面的具体子结构由 doc-formatter 决定，编排层不干预（§编排原则 #4）。
