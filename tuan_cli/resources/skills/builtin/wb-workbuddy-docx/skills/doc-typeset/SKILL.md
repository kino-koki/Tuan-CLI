---
name: doc-typeset
description: |
  消费 design tokens + 文档内容，按 agents/references/html_rules.md 的 HTML 生成规范产出版式美化的 HTML，
  是 doc-formatter 内容→HTML 的唯一标准转换路径。本 skill 负责契约、版式自由设计与模板强弱分治；
  HTML→docx 的硬约束统一由 html_rules.md 承载。
category: capability
version: "2.1.0"
agent: doc-formatter
tags: [typesetting, html, doc-formatting]
user-invocable: false
disable-model-invocation: true
---

# doc-typeset Skill

## 职责

接收上游 design-token skill 的 token 输出和原始文档内容，输出排版美化的完整 HTML 字符串。

## 输入契约

```typescript
interface TypesetInput {
  content: string;               // 原始文档内容（Markdown 或纯文本）
  design_tokens: DesignTokens;   // 来自 design-token skill 的 token 对象
  genre: string;                 // 文档类型（如 legal-contract, academic-paper 等）
  scene_type?: string;           // 可选：场景类型（如 formal, casual）
}
```

## 输出契约

```typescript
interface TypesetOutput {
  html: string;                   // 美化后的完整 HTML 字符串
  reference_used: string | null;  // 借鉴的参考样例名（读了 templates/ 下某样例时记其名，未借鉴为 null）
  components_inserted: string[];  // 插入的装饰组件列表
}
```

## 版式生成原则：约束盒子内的自由

版式分两层——**引擎合规**（必须逐条遵守，违反即排版事故）与**版式设计**（自由发挥，按内容与场景决定）。

### 必守：引擎合规清单

HTML 生成的全部硬规则见 **`<plugin_root>/agents/references/html_rules.md`（唯一规范，本文件不重复抄录）**：
文档骨架与输出格式、字体字号缩进、语义 `<section>` 分节、`@page` 页眉页脚页码封面、标题层级与章节编号、
`nav.doc-toc` 目录、CSS 变量、HTML 元素规范（含原文占位 `data-src-block`）、页面尺寸与版心宽度、
不支持的写法速查、genre 法定要素与装饰组件。

**生成前通读该文件，输出前按其自检**；与下文「版式设计区」冲突时，以该文件为准。

### 自由：版式设计区

以下决策**没有标准答案，按内容需要、受众、场景自由设计**：

- 封面布局：品牌区/核心区/数据区/元信息区的取舍与排布
- 版心密度、章节节奏、留白策略
- 标题视觉（字号级差、配色、对齐）、表格风格（现代/三线/斑马纹）
- 装饰组件的选用与组合（用不用 callout、data-card 怎么排）
- 页眉页脚内容设计（在 @page 语法内）

同一 genre 的不同文档，版式应当随内容特征（体量、章节深度、图表密度、正式度）呈现差异——**不要把同一套版式当作该 genre 的固定答案**。

### 强弱分治：强格式走模板骨架，其余自由设计

`templates/` 下模板按角色分两类：**固定模板**（`legal-contract.html` / `academic-paper.html`——法定布局惯例硬，强格式 genre 必须加载作骨架）与**参考样例**（其余模板——自由 genre 可选读找感觉，不构成结构约束）。两类角色由 genre 强弱决定，与模板文件本身无关。

**强格式 genre 按固定模板骨架生成**：`legal-contract`（合同——当事人/条款/签章的法定布局惯例）与 `academic-paper`（学术论文——封面题目/作者/日期排布等学位规范）的结构布局有硬惯例，生成时**必须先加载对应模板** `templates/{genre}.html` 作为骨架，按内容填充与微调——**结构布局以模板为准，不自行发明**（法定要素之外的小节组织仍随内容）。

**其余 genre（研报、商务报告、归档报告、会议纪要、散文等）自由设计**：不加载固定模板，版式在引擎合规约束内按内容特征自由发挥——封面布局、版心节奏、标题视觉、表格风格、组件组合均由内容决定。对某类版式没把握时，可选读参考样例（`templates/` 下对应文件或 `prompts/{genre}.md`）找感觉，然后自由变体。

>  **样例甄别规则**：参考样例含历史遗留的不合规写法（如封面标题用 `<h1>`、annual-report 的多 h1 结构、无效属性），借鉴样例时**以 `html_rules.md` 与下文自检清单为准甄别，不盲从样例**；样例与规范冲突时一律以 `html_rules.md` 为准。

## 质量自检清单（输出前确认——仅 html-review 查不到的生成时防错项）

> 样式合规（裸值/变量/字体）、表格结构、标题层级、目录结构、法定要素等**由 html-review 门禁统一机器检查，生成侧无需自查**——脚本毫秒级完成且覆盖更全（含 DT-06 自引用等 LLM 易漏项），生成侧重复自查只会浪费轮次。本清单只保留门禁**查不到、必须在生成时做对**的事项：

1. [ ] 正文内部的章节、摘要、参考文献等未使用顶层 `<section>`（顶层 section = 分节点，误用导致错误分页；门禁无对应检查）
2. [ ] 左边框块文字开头有 `&nbsp;&nbsp;`（引擎转换后 Word 无左边框间距，文字贴线；门禁无对应检查）
3. [ ] 页眉页脚需求全部走 `@page`（用户要求时才加页眉，封面 margin-box 用 `content: none`；生成时定错载体，S3 无法补救）
4. [ ] `<meta name="docx-page-size" content="A4">` 声明存在，body 宽度有约束（页面尺寸载体缺失引擎无从恢复）
5. [ ] 装饰组件按触发条件插入，HTML 结构合法（无非法嵌套；嵌套错误转换静默丢弃）

## 文件结构

```
doc-typeset/
├── SKILL.md                      # 本文件（契约 + 版式自由原则 + 生成时防错项）
├── prompts/                      # 可选参考样例（历史 genre 排版 prompt，非必读）
├── templates/                    # 可选参考样例（历史版式 HTML 骨架，非必读）
└── components/                   # 组件标准结构速查（callout/divider/section-marker/data-card）
```
