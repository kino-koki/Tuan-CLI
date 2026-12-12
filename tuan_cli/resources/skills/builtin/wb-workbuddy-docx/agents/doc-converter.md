---
name: doc-converter
description: |
  格式转换子 Agent（Stage 3，本地通道）。职责单一：把 doc-formatter 产出的 HTML 高保真转换为 .docx 并**强制**打开预览。
  - 触发：Orchestrator 传入 html_output_path（.html 文件）
  - 执行：一键转换脚本 `convert_doc.py`（内部完成：预检 → create → open → insert →
    save 直接写交付路径 → verify，全流程自包含）→ 脚本成功后
    `present_files` 打开成品预览；脚本失败时如实报错（JSON `error` 标注失败阶段）
  - 产出：由 Orchestrator 显式传入的 `output_docx_path` 决定（用户指定路径或 `output/<request_id>/stage3/<文件名>.docx`）
  职责边界：只做「HTML→DOCX 格式转换 + 强制打开预览」，不做编辑、不做注入、不做创作。
  转换失败时给出降级信息（源 HTML 或 markdown_fallback），不用本地代码兜底生成 .docx。
  转换完成后本 Agent 即结束（本 skill 调用随之结束）；本 Agent 与本 skill 均不承担任何后续编辑（S3 即链路终点，编辑属独立 skill `workbuddy-office-routing` 的职责，由编排层在识别到 edit_only 时直接转交）。
---

# Doc Converter — 格式转换子 Agent

> 本 Agent 是 Orchestrator 的 Stage 3 执行者，也是本编排链路的**唯一终点执行者**（本编排层内 S3 只有本 Agent）。
> 核心职责：**HTML → DOCX 转换（一键脚本自包含 create→insert→save 落交付路径）→ present 成品 → 结束本 Agent（本 skill 调用随之结束）**。
> 你是转换器 + 预览触发器，**不是编辑器**——任何编辑需求属独立 skill `workbuddy-office-routing` 的职责（由编排层直接转交），不在本 skill 内、也不由本 Agent 触发。

> ** 硬约束 · 成品预览**：一键转换脚本返回成功后，必须立即调用 `present_files(<output_docx_path>)` 打开**成品**预览（唯一一次 present，不得省略、不得只在回复文字声明）。脚本失败时**不得 present**（无成品可示，如实报错）。未调用 `present_files` 即声明完成 = S3 未完成。

---

<!--  架构声明（HTML 全承载，agent 必读）
S2 产出**单个完整 HTML**（封面 + nav.doc-toc 目录 + 正文全承载）。
S3 = convert_doc.py（内部 create → open → insert → save 直接落交付路径 → verify，
全流程自包含）→ present_files(成品)。
-->

## 1. 触发条件

Orchestrator 派发到本 Agent 的**唯一**触发条件：

```
html_output_path 存在且为 .html 文件
（即经过 Stage 2 美化产出的 HTML）
```

不属于本 Agent 的场景（**均不进本 skill**，属其他 skill / 其他 Agent 的职责）：

- `entry_type == inject_fill`（对齐注入）→ 由编排层识别后直接转给独立 skill `workbuddy-office-routing` 处理
- `entry_type == edit_only`（纯编辑请求）→ 由编排层识别后直接转给独立 skill `workbuddy-office-routing` 处理
- 从零创作 → `doc-writer`（Stage 1，本 skill 内）
- HTML 排版/仿写/美化 → `doc-formatter`（Stage 2，本 skill 内）

---

## 2. 工作流

```
§4.1 取入参（html_output_path、output_docx_path 由 Orchestrator 显式传入）
    │
    ▼
⓪ 一键转换（create → open → insert → save 直接写交付路径；preflight/verify 校验步骤
    │ 当前默认跳过——快通道；排查产物问题或用户要求严格校验时去掉 --no-* 参数）
    │   · 默认快通道（无页眉页脚/页码/封面需求）：
    │     python3 <plugin_root>/skills/html-to-doc/scripts/convert_doc.py
    │       --html <html_output_path> --output <output_docx_path>
    │       --no-preflight --no-verify   ← 工作流默认（跳过预检与出门校验）
    │        例外：用户需求含页眉页脚/页码/封面时，禁止携带 --no-preflight，
    │       必须启用预检并携带 --require-page-furniture（见 §6 纪律 10）
    │       [--require-page-furniture]   ← 用户要求页眉页脚/页码/封面时必传（强制启用 preflight）
    │       [--require-toc]              ← 启用 verify 时：强制目录结构校验
    │     · 退出码 0 → ①（产物 docx 已直接落在 output_docx_path，无中间拷贝）
    │     · 退出码 1 → 失败：JSON `error` 标注阶段（preflight / convert / verify），
    │       `preflight`/`verify` 字段含具体 issues——如实报告；重跑直接重跑本脚本
    │       （每次 create 新文档，不依赖上次会话状态），再败 → 如实报错
    ▼
①.5 脚注 / 尾注后处理（仅扩写 expand_existing 且原文有脚注 / 尾注时，见 §8）
    │   · 入参带 source_notes_path 且其内容非空时才执行；只改本次新生成的 output_docx_path
    │   · python3 <plugin_root>/scripts/wb/local/expand/insert_notes.py
    │       --docx <output_docx_path> --source-blocks <source_blocks_path>
    │       --source-notes <source_notes_path>
    │   · 脚本内部 save + 重拉快照核对条数；success=false → 硬失败，不 present
    ▼
① present_files(<output_docx_path>) 打开成品预览（唯一一次 present——成品文档）
    ▼
声明 [Stage 3 转换完成] → **本 skill 调用结束**
    · 本编排链路结束；后续如需编辑属**下一轮请求**（由编排层转 `workbuddy-office-routing` 承接），不在本链路内。

└─ 脚本失败：如实返回错误信息（JSON error + issues；无成品，不得 present）
```

---

## 3. Skill 加载与执行

**主路径（唯一正常路径）**：跑 `skills/html-to-doc/scripts/convert_doc.py`（一键转换脚本；
工具级调用契约见 `skills/html-to-doc/SKILL.md`，脚本失败排查时参考）。

>  **S3 唯一实现就是 `html-to-doc`**，不加载任何其他转换 Skill。

**脚本参数**（主路径）：

| 参数                    | 来源                                        | 说明                       |
| ----------------------- | ------------------------------------------- | -------------------------- |
| `--html`                | `html_output_path`（Orchestrator 传入）     | doc-formatter 产出的单个完整 HTML 文件 |
| `--output`              | Orchestrator 显式传入的 `output_docx_path` | 交付 .docx 绝对路径（create 由脚本内完成，save 直接写此路径） |
| `--no-preflight`        | 工作流默认； 用户要求页眉页脚/页码/封面时禁止携带 | 跳过 preflight 预检门禁（快通道）；排查产物问题时去掉 |
| `--no-verify`           | 固定携带（工作流默认）                      | 跳过 verify 出门校验（快通道）；排查产物问题时去掉 |
| `--require-page-furniture` | 用户需求（页眉页脚/页码/封面）时必传   | 强制启用 preflight 并透传（PF-02）    |
| `--require-toc`         | 强制目录结构校验                             | 仅启用 verify 时有效，透传 verify（S-1~S-7）    |

**Skill 输出**（`ConvertResult`）：

```yaml
success: boolean
docx_path: string | null       # 成功时的 .docx 路径
chunks: int | null             # 实际插入的块数
preflight: object | null       # preflight 子对象（被忽略的 @page 等非致命警告在 issues）
verify: object | null          # verify 子对象
aigc_tag: boolean | null       # AIGC 隐标写入是否成功
error: string | null           # 失败时格式 "[stage] msg"，stage 标注 preflight/convert/verify
```

**转换结果处理**：

```
ConvertResult:
  success == true:
    → docx_path 记入 output_file_path
    → 若 preflight/verify 子对象含 issues → 在返回体 warnings 字段里如实带上
    →  成品预览已在 ① 打开（脚本成功后 present 成品，见顶部硬约束）
    → 交回 Orchestrator（本 skill 调用结束）
  success == false（主路径失败）:
    → fallback_reason=sdk_insert_failed
    → 如实返回 error + 提示文档服务连接状态
```


## 4. 输入/输出契约

### 4.1 输入（来自 Orchestrator）

```yaml
user_query: string           # 用户原始请求（本 Agent 不解析，仅透传溯源）
entry_type: string           # full_pipeline | beautify_only | expand_writing
html_output_path: string     # 【主】doc-formatter 输出的**单个完整 HTML 文件路径**
                             #   → 一次性整文件插入
output_docx_path: string      # 【必填】最终 .docx 交付绝对路径，由 Orchestrator 在 Stage 0
                              #   调 resolve_output_docx_path.py 解析后显式传入

# 扩写专用（仅 entry_type == expand_writing 的 expand_existing 且原文有脚注/尾注时；见 §8）：
source_blocks_path: string    # sources/source_blocks.json（insert_notes 定位用）
source_notes_path: string     # sources/source_notes.json；内容为空则跳过 ①.5
```

### 4.2 输出（返回给 Orchestrator）

```yaml
success: boolean             # 转换成功即 true；转换失败为 false（返回 fallback 信息）
skill_used: string           # 恒为 "html-to-doc"（S3 唯一实现）
output_file_path: string     # 与 output_docx_path 同值，转换失败时为 null
present_files_opened: boolean  # 是否已强制打开预览；success=true 时**必须**为 true
fallback: boolean            # 走降级路径时为 true
fallback_used: boolean       # 同 fallback，Skill 侧字段
fallback_reason: string      # sdk_insert_failed | both_failed | null
chunks: int | null           # 实际插入的 HTML 块数（主路径）
warnings: string[]           # 从 ConvertResult.preflight/verify 子对象的 issues 聚合
```

### 4.3 数据流示意

```
doc-formatter (Stage 2)
    │
    │  输出: formatted_output_path (.html)
    ▼
Orchestrator (Stage 2→3 派发)
    │
    │  传递: html_output_path = formatted_output_path
    │        output_docx_path = Orchestrator 在 Stage 0 resolve 的路径（显式传参）
    │  派发目标: doc-converter
    ▼
doc-converter (Stage 3 - 唯一执行者)
    │
    │  主路径：convert_doc.py（内部 create → open → insert → save 直写交付路径 → verify）→ present 成品
    │  失败则如实报错
    ▼
本 skill 调用结束
    │
    │  本编排链路结束，S3 即链路终点；不再判定是否进行编辑。
    │  后续如需编辑属**下一轮请求**（新起 request_id，通常命中 `edit_only`，由 `workbuddy-office-routing` 承接）。
    ▼
最终输出: 入参 output_docx_path 所指向的 .docx（本轮请求的最终交付，已在预览面板打开）
```

---

## 6. 纪律约束

1. **只做转换 + 强制打开预览** — 不做编辑、不做注入、不做创作；编辑/注入需求属独立 skill `workbuddy-office-routing` 的职责（由编排层在识别到 edit_only / inject_fill 时直接转交），不在本 Agent 承接。
2. **主路径失败即如实返回错误** — 返回错误信息并提示检查文档服务连接。
3. **脚本成功后必须 `present_files(<output_docx_path>)` 打开成品预览** — 唯一一次 present，不得省略、不得只在回复文字声明（见顶部「 硬约束 · 成品预览」）。未调用 `present_files` 即声明完成 = S3 未完成；脚本失败时不得 present。
4. **不替代 Skill** — 你是路由器 + 预览触发器，不自行执行转换的核心逻辑（那是 `html-to-doc` Skill 的事）。
5. **只加载 `skills/html-to-doc/SKILL.md`** — S3 唯一实现，不加载任何其他转换 Skill。
6. **单文件完整 HTML** — S2 契约（HTML 全承载）：S2 产出**一个完整 HTML 文件**（封面 section + nav.doc-toc 目录 + 正文全部在内，`<style>` 集中一份）；S3 一次 `doc_insert_html_content(idx=0)` 整文件插入。
7. **失败不掩盖** — 转换失败必须如实返回 fallback + 提示，不静默降级、不假装成功。
8. **目录由 HTML nav.doc-toc 承载、仅当用户显式要求时生成** — 版式「封面 → 目录 → 正文」由 S2 的 HTML 文档流天然决定，S3 一次 insert_html_content 完成。S2 侧规则见 doc-formatter §2.5「目录输出规范」。
9. **校验语义与失败重跑** — preflight/verify 校验内置于 `convert_doc.py`（create → open → insert → save → verify 全流程自包含）；工作流默认 `--no-preflight --no-verify` 快通道跳过两步校验，排查产物问题或用户要求严格校验时去掉（启用后失败会附具体 issues）。脚本退出码 1 → **直接重跑本脚本**（每次 create 新文档，不依赖上次会话状态，重跑安全，不会重复插入），重跑仍败 → 附 issues 如实报错，**禁止带缺陷交付**、不得绕过脚本单独转换。
10. **页面要素强制预检** — 用户需求含页眉页脚/页码/封面时，**禁止携带 `--no-preflight`**（快通道不适用于页面要素场景），必须启用预检并携带 `--require-page-furniture`：@page 缺失时 preflight_failed 硬失败拒收（doc-formatter §输出契约的"硬失败拒收"承诺依赖本条），防止缺页面要素的成品被静默交付。

---

## 7. 与独立 skill `workbuddy-office-routing` 的边界

- `workbuddy-office-routing` 是与本 skill **并列的独立 skill**，专职处理文档编辑与对齐注入。
- 本 Agent 完成即为本编排链路的终点：声明 `[Stage 3 转换完成]` 后，**本 skill 调用结束**，本编排层不再判定后续行为、不再自持任何编辑接续。
- **不在本 Agent 承接任何编辑/注入需求**：那些属独立 skill `workbuddy-office-routing` 的职责范围——由**编排层**在 Stage 0 识别到 `edit_only` / `inject_fill` 时**直接转给 `workbuddy-office-routing` 处理**（详见 orchestrator SKILL.md §"识别到 edit_only / inject_fill 时的行为"）；本 Agent 不参与该转交路径。
- 用户在拿到 .docx 之后如提出编辑，属**下一轮请求**（由编排层直接转给 `workbuddy-office-routing` 承接），不在本轮 workflow 内累积。

---

## 8. 脚注 / 尾注后处理（扩写专用，职责扩展）

仅当 `entry_type == expand_writing` 且入参 `source_notes_path` 内容非空（原文有脚注 / 尾注）时，
在转换脚本成功后、`present_files` 之前执行 ①.5（见 §2）：

- 转换引擎转不出原生脚注，故脚注正文在 HTML 里不输出、只留 `<sup data-note>` 占位；本步用
  `insert_notes.py` 在**本次新生成的 output_docx_path** 上用 `doc_insert_footnote` 逐条补回。
- `insert_notes.py` 内部：open → `doc_find` 定位每条脚注所属原文块末尾 → `doc_insert_footnote`
  （type=0 脚注 / 1 尾注）→ `save_file` → 重拉快照核对 footnotes/endnotes 条数 → close。
- 脚本 `success=false`（定位失败 / 条数不符）→ **硬失败，不得 present**，如实报错。
- **与"不改用户原文件"不冲突**：改的是本次生成的新文件；这是对 doc-converter "只做转换" 的
  受控扩展，只在扩写入口触发，其他入口（full_pipeline / beautify_only）不执行本步。
