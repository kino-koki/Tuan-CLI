# HTML 生成规范

> 本文件是 workbuddy-docx **生成 HTML 的唯一规范**。HTML 最终导出为 `.docx`，转换只做忠实映射、
> 不补救版式问题，以下规则必须在生成时做对。

---

## 1. 文档骨架与输出格式

- 输出**完整 HTML 文档**（含 `<!DOCTYPE html>`），`lang="zh-CN"`，`<title>` 为文档标题
- 只输出 HTML，不输出 Markdown
- **产物是单个完整 HTML 文件**：封面、目录、正文全在一个文件内，`<style>` 集中一份。禁止拆成多个 HTML 文件——分次插入会丢失节属性（页眉页脚引用、页码重起）
- 必须声明 `<meta name="docx-page-size" content="A4">`
- 表格必须含 `<thead>` 与 `<tbody>`，有标题时加 `<caption>`

### 样式写法：inline 管元素视觉，`<style>` 管页面级规则

两者作用域不同，**并存、缺一不可，不是二选一**：

| 层面 | 载体 |
|--|--|
| 元素级视觉（`font-family` / `font-size` / `text-align` / `text-indent`） | 写在块级元素自身（inline style 或块级 class），不依赖深层继承 |
| 页面级规则（`@page` margin-box、命名页绑定 `section[role=…] { page: … }`） | **必须**写在 `<style>` 块，无法用 inline style 表达 |

---

## 2. 正文字体 / 字号 / 缩进

- **字体**：`font-family` 的**第一项**必须是真实中文字体名——`"SimSun"`/`"宋体"`、`"仿宋"`/`"FangSong"`、`"黑体"`/`"SimHei"`、`"楷体"`/`"KaiTi"`、小标宋、`"Microsoft YaHei"`/`"微软雅黑"`。
  禁止以 `-apple-system`、`BlinkMacSystemFont`、`"PingFang SC"` 等系统别名作第一项：转换取第一项作 Word 的 eastAsia 字体，系统别名会使字体失效、回退默认字体。
  默认宋体（正式文书惯例）；现代商务风可用雅黑首项；genre 有法定字体表时以法定表优先（如 `government-doc` 按 GB/T 9704：正文仿宋、标题黑体/小标宋）。风格意图放 fallback 位。
- **字号**：正文不低于小四 = `12pt`（等价 `16px`）。`13px` 仅等于 10pt，偏小。更小的风格取值一律按 12pt 执行。
- **缩进**：正文段落必须写 `text-indent: 2em`，**不写就完全没有缩进**，不会自动补；不因风格（如"商务不缩进"）省略。

> **与主题风格值冲突时，本节三项无条件优先**：主题 token 给出的字体族 / 字号 / 缩进属**风格方向参考**，
> 上述三项是技术底线，冲突时不必权衡——token 给更小字号（如紧凑风 9pt）按 12pt 执行，
> 主题的字体意图放 fallback 位，"商务不缩进"也不省 `text-indent`。
> token 的配色、间距、层级精神正常保留，被覆盖的仅限这三项。

---

## 3. 分节与分页：只能用语义 `<section>`

`<body>` 下的**顶层** `<section>` 按 DOM 顺序映射为独立 docx 节（节边界自动插 `nextPage` 分节符）。无 `<section>` 时按单节处理。

```html
<body>
  <section role="cover"> … </section>                                   <!-- 封面节 -->
  <section role="body" data-page-restart="1"> … </section>              <!-- 正文，页码从 1 重起 -->
  <section role="financials" data-orientation="landscape"> … </section> <!-- 横向节 -->
</body>
```

| 属性 | 说明 | 默认 |
|------|------|------|
| `role` | 开放字符串，用于 `section[role=X] { page: Y }` 命名页绑定 | 无 |
| `data-orientation` | `portrait` / `landscape`（横向 = 文档尺寸交换宽高） | 文档默认 |
| `data-margin-top/bottom/left/right` | 该节页边距（cm），按属性合并，未设项回落文档默认 | 文档默认 |
| `data-page-restart` | 该节页码起始值；**属性必须带值 `="1"`，裸属性无效** | 不重起 |

结构纪律：

- **顶层 `<section>` 只用于真实页面边界**：封面、目录、正文、横向附表。正文内部的章节、摘要、参考文献、免责声明等一律用 `<div>`——顶层 section 会被错误分页
- **CSS 分页属性不支持**：`break-after` / `break-before` / `page-break-*` 被静默忽略（两种写法均产生 0 个分页符），写了不报错但分页全丢，属最隐蔽的静默事故。正文内章节切换不需要分页，用块级流自然衔接
- **末节禁止以 `<div>` 收尾**：最后一个顶层 section 的最后一个子元素若为 `<div>`，会丢失前一节的分节符（目录节并入正文节、连排同页）。章节用 div 包裹后，节尾必须有平铺块级元素（`<p>` / `<table>` 等）垫底；或末章直接平铺不加包裹
- **有封面时封面必须在正文前**：`<section role="cover">` 后紧接正文 section，中间不夹其他块；无封面时不凭空生成空白封面页
- **不要用嵌套 `<section>`**：只有顶层计为节，且嵌套 section 仍会产生额外分节；内层块级包裹一律用 `<div>`

---

## 4. 页眉 / 页脚 / 页码 / 封面：写进 CSS `@page`

页眉页脚、页码、封面差异化**全部由 `@page` 承载**（CSS Paged Media 有界子集），在 `<style>` 中声明 6 个 margin-box：`@top-left/center/right`、`@bottom-left/center/right`。禁止绕道直接构造 docx。

| `content` 取值 | 渲染为 | 含义 |
|------|------|------|
| `counter(page)` | Word `PAGE` 域 | 当前页码 |
| `counter(pages)` | Word `NUMPAGES` 域 | 总页数 |
| `string(<name>)` | `STYLEREF` 域 | 配合 `string-set` 引用样式，做页眉章节名 |
| `"文本"` / `'文本'` | 普通文本 | 字符串字面量 |
| `none` | 不产内容 | 该 box 真正无家具（封面用） |

域写入后自动置位 `updateFields`，Word 打开或按 F9 即刷新。`content: ""`（空字符串）非法，等同未设置并告警（沿用上一节继承）。

**模式 1 — 正文页脚居中页码**：

```html
<style>
  @page { @bottom-center { content: counter(page); } }
</style>
```

**模式 2 — 封面无家具 + 正文页码（最常用）**：

```html
<style>
  @page { @bottom-center { content: counter(page); } }
  @page cover { @bottom-center { content: none; } }
  section[role="cover"] { page: cover; }
</style>
<body>
  <section role="cover"> … </section>
  <section role="body" data-page-restart="1"> … </section>
</body>
```

**模式 3 — 页眉章节名（STYLEREF）+ 页脚"第 X 页 / 共 Y 页"**：

```html
<style>
  @page {
    @top-right     { content: string(chapter); }
    @bottom-center { content: "第 " counter(page) " 页 / 共 " counter(pages) " 页"; }
  }
  @page cover { @top-right { content: none; } @bottom-center { content: none; } }
  section[role="cover"] { page: cover; }
  h1 { string-set: chapter content(text); }
</style>
```

规则：

- **默认不加页眉 running-head**：模式 3 不是默认动作，除非明确要求"页眉显示章节名"，否则保持模式 1 / 2，不自作主张加 `@top-* { content: string(...) }`
- **确需页眉时，`string-set` 必须绑到正文中真实存在且已套用的标题级别**：`string(name)` 转成 `STYLEREF HeadingN` 域，若零个段落套用该级别，Word 刷新域时渲染成中文报错。正文章节标题是 `h1` 就只能绑 `h1`
- **页脚页码默认仅显示当前页**（`counter(page)`）。`counter(pages)` 总页数依赖 Word 打开时域刷新、多分节下语义有歧义，仅在明确要求"X / 共 Y 页"时使用
- **封面场景必加页码重起（易漏）**：PAGE 域默认显示物理页号，封面占第 1 页时正文首页会显示"2"。正文第一个 `<section>` 必须带 `data-page-restart="1"`
- **封面标题禁用 `h1`~`h6`（易漏）**：TOC 域按标题级别收录，封面标题用 `h1` 会被收进目录第一条、版式错乱。封面大标题用 `<p>` / `<div>` + 大字号（如 `font-size:var(--fs-cover-title); font-weight:var(--fw-bold)`，字号在 `:root` 内声明为 32pt 量级）表达；正文各章节标题仍必须用 `<h1>`~`<h3>`
- 页面边距可直接写 `@page { margin: … }`，命名页边距差异化同样支持
- 同区域多个 box（如 `@bottom-left` + `@bottom-center` + `@bottom-right`）合并进单段落，用 Tab 制表位左/中/右定位
- 整个文档一份 `<style>` 集中声明全部 `@page` 规则即可

---

## 5. 章节标题：必须用 `h1`~`h3`

| 写法 | 后果 |
|---|---|
| `<div class="section-header">` | 被转成**表格**、无标题语义 → 目录收录不到、无 Heading 样式 → **目录无法跳转** |
| `<h1 class="section-header" style="background-color:#0d47a1;color:#ffffff">` |  保留蓝底白字 + 带 outlineLvl 标题语义 |

统一用后者。层级惯例：

- **文档标题由封面承载，不占标题层级**：正文不重复文档名标题，直接从第一个章级块开始；无封面的短文档，文档名用非标题元素样式化呈现
- `h1` = 章级块（正文章及摘要/执行摘要、参考文献、附录、致谢等章级组成部分）
- `h2` = 节（章下小节，如（一）/ 4.1）；`h3`/`h4` = 二/三级小节
- 层级建议连续递进；**跳级合法**（Word 无层级连续性要求，短文档可从 `h2` 起笔），有意为之即可
- **目录标题不占层级**（用 `p.toc-title`）——用标题元素会被收进目录自身

### 标题不得套引用块装饰

标题的层级**只用字号、字重、颜色、间距表达**。禁止给 `h1`~`h4` 套 `border-left` 竖线 +
浅底纹这类**引用块（quote）样式**——转成 docx 后标题看起来像一段引用或提示框，层级感丢失、
与正文强调块混淆，整篇出现多个"竖线框"后读者无法分辨哪一行是章节标题。

```html
<!--  标题被做成引用块：竖线 + 底纹 -->
<h2 style="border-left:4px solid #1565C0;background:#eef4fb;padding:8px 12px">（一）一键 ROOT</h2>

<!--  用字号 / 字重 / 颜色表达层级 -->
<h2 style="font-size:var(--fs-h2);font-weight:var(--fw-bold);color:var(--color-primary)">（一）一键 ROOT</h2>
```

标题的**整块底色**（如蓝底白字 `background-color` + `color` 铺满整行）不在此限——那是明确的标题样式，
不会被误读为引用；受限的是"左竖线 + 浅底纹"这种引用块外观。

### 章节编号

保留原文的语义编号，**不使用 CSS `counter`**。若原文无编号，必须给正文主体章节补写编号——转换后不会自动生成任何编号，标题文本没写序号就永久没有序号：

| 层级 | 格式 | 示例 |
|------|------|------|
| h2 | 一、二、三… | `一、引言` |
| h3 | （一）（二）… | `（一）基本原理` |
| h4 | 1. 2. 3. | `1. 溶剂选择` |

**非正文章节不编号**：摘要、参考文献、致谢、附录保持原标题不加序号，正文编号序列跳过它们后继续连续。

---

## 6. 目录：必须用 `nav.doc-toc` 结构

静态 `<ol><li>` 目录转出来是普通文本、不能点击；HTML 锚点 `<a href="#id">` 也不会转成 Word 内部链接。目录**必须**用下述标准结构承载。

是否输出目录按文档特征裁量（明确要求时必须生成；含 **≥3 个 `h1`** 的长文档通常值得目录）。一旦输出，必须遵守全部约束。

封面与目录输出为**两个连续的 `<section role="cover">`**——封面内容独占一节，nav 独占另一节（两节都绑 cover 命名页 → 目录页无页眉页脚；节间分节符使目录另起一页。nav 与封面同节会导致封面与目录连排同页）：

```html
<section role="cover">
  <!-- 封面内容（大标题/副标题/日期等），不放 nav -->
</section>
<section role="cover">
<nav class="doc-toc" aria-label="文档目录">
  <p class="toc-title">目录</p>
  <ol class="toc-list">
    <li><a href="#section-1">第一章 设计</a></li>
    <li><a href="#section-2">第二章 分析</a></li>
    <!-- 二级条目用嵌套 ol 表达 -->
  </ol>
</nav>
</section>
<!-- 之后是正文 section -->
```

- **条目锚点与章节标题 id 一一对应**：`<a href="#section-N">` ↔ 正文章节标题带 `id="section-N"`（N 从 1 递增）
- **条目文本 = 章节标题原文**（含序号，逐字一致）
- 条目层级与章节层级对应（一级 `li` ↔ `h1`，嵌套 `ol` ↔ `h2`）；**文档含 `h2` 时目录必须包含二级条目**
- CSS 必须含 `.toc-list, .toc-list ol, .toc-list ul { list-style: none; }`，防止 `<ol>` 默认序号与章节序号重复
- **nav 必须独占一个 `<section role="cover">`**，不得与封面内容同节
- **目录块独占一节**，目录后不得连排其他内容；含前置部分（摘要/Abstract 等）时，前置部分排在目录节之前，各自独立成节
- 目录位置即文档流位置（封面后、正文前）

---

## 7. CSS 变量：禁止裸值

所有样式属性**必须**引用 CSS 变量 `var(--*)`，**禁止**裸字面量（如 `font-size: 14px`、`#xxxxxx`）。仅 `var(--token, fallback)` 形式中允许 fallback 字面量用于预览。

命名约定：

| 类别 | 命名 |
|--|--|
| 字体大小 | `--fs-{level}`（`--fs-h1`、`--fs-body`） |
| 字体族 | `--ff-{type}`（`--ff-heading`、`--ff-body`） |
| 颜色 | `--color-{name}`（`--color-primary`、`--color-text`） |
| 间距 | `--spacing-{name}`（`--spacing-paragraph`、`--spacing-section`） |
| 页边距 | `--margin-page` |
| 内容区宽度 | `--page-content-width` |

主题 token 的变量名为 token 路径扁平化，语义变量通过 `var(--typography-*, fallback)` 消费：

```
typography.fontFamily.heading → --typography-fontFamily-heading
typography.fontSize.h1        → --typography-fontSize-h1
typography.lineHeight.body    → --typography-lineHeight-body
color.primary                 → --color-primary
spacing.paragraph             → --spacing-paragraph
layout.marginTop              → --layout-marginTop
```

`<style>` 内必须包含 `:root` 块做映射：

```html
<style>
:root {
  /* Typography */
  --fs-h1: var(--typography-fontSize-h1);
  --fs-h2: var(--typography-fontSize-h2);
  --fs-h3: var(--typography-fontSize-h3);
  --fs-h4: var(--typography-fontSize-h4);
  --fs-body: var(--typography-fontSize-body);
  --fs-small: var(--typography-fontSize-small);
  --ff-heading: var(--typography-fontFamily-heading);
  --ff-body: var(--typography-fontFamily-body);
  --ff-mono: var(--typography-fontFamily-mono, monospace);
  --lh-body: var(--typography-lineHeight-body);
  --lh-heading: var(--typography-lineHeight-heading);
  --fw-bold: var(--typography-fontWeight-bold);
  --fw-normal: var(--typography-fontWeight-normal);
  /* Color —— :root 是变量定义处，此处写值不属"裸值"禁令范围 */
  --color-primary: #1565C0;
  --color-text: #212121;
  --color-muted: #616161;
  --color-border: #E0E0E0;
  --color-bg: #F5F7FA;
  --color-highlight: #00897B;
  --color-callout-bg: #EEF4FB;      /* 强调块底纹，供 §8-d 的 border-left 段落引用 */
  /* 封面大标题字号（封面标题禁用 h1~h6，见 §4，故单列一个变量） */
  --fs-cover-title: 32pt;
  /* Spacing */
  --spacing-paragraph: 0.75em;
  --spacing-section: 2.2em;
  --spacing-block: 1.2em;
  --margin-page: var(--layout-margin);
}
</style>
```

>  **严禁自引用**：`--color-primary: var(--color-primary)` 是同名死循环，CSS 循环依赖导致变量解析失败、该变量所有引用处颜色丢失。别名与被引用 token 必须不同名，否则直接写值。

---

## 8. HTML 元素规范

docx 没有 CSS Grid、不支持 flex 盒模型，转换会静默降级为普通块级流、导致排版错乱与对齐丢失。结构化/对齐型内容统一用 `<table>` 承载。

### (a) 禁止 `display:grid` / `grid-template-*`

多列、栅格布局在 docx 中无对应能力，必须改用 `<table>`。

反例（禁止）：

```html
<div class="metrics" style="display:grid;grid-template-columns:1fr 1fr 1fr 1fr">
  <div>市盈率<br>18.5</div>
</div>
```

正例：

```html
<table class="metrics">
  <tr><td>市盈率</td><td>市净率</td><td>ROE</td><td>股息率</td></tr>
  <tr><td>18.5</td><td>2.1</td><td>15.2%</td><td>3.4%</td></tr>
</table>
```

### (b) KV / 指标 / 多列内容 → `<table>`

任何键值对、指标矩阵、需要对齐的多列内容一律用 `<table>`，禁止 grid 拼装，禁止 `<dl>/<dt>/<dd>`。

```html
<table class="kv-table">
  <tr><td>评级</td><td>买入</td></tr>
  <tr><td>目标价</td><td>￥58.00</td></tr>
</table>
```

### (c) 多段落底纹卡片 → 裸单列 `<table>`

"整块底纹 + 内含多段落富文本"的卡片（核心观点 / 关键发现 / 摘要框）用裸单列 table 承载，底纹与边框落在单元格上。**不要**用 `<div>` 靠逐段落 shd 拼底纹（会出现段间断纹、铺不满版心）。

```html
<table class="abstract-card">
  <tr><td>
    <p><strong>核心观点</strong></p>
    <p>核心观点一……</p>
  </td></tr>
</table>
```

### (d) 单段落强调 → CSS `border` / `background`

仅单个段落需要强调时，直接用段落级 `border-left` / `background`，转换保真为 `w:pBdr` / `w:shd`，无需套表格。不要把长段落塞进 callout 拍平承载。

> **左边框前导空格**：任何设置了 `border-left` 的块级元素（无论 class 名），文字开头必须加两个不折叠空格 `&nbsp;&nbsp;`。Word 左边框无可靠间距，文字会紧贴竖线；普通前导空格会被 HTML 折叠。

```html
<p style="border-left:3px solid var(--color-primary);background:var(--color-callout-bg);padding:8px">
  &nbsp;&nbsp;单段落提示：本季度营收同比增长 23%。
</p>
```

**强调要节制**（强调块 = callout 与上述 `border-left` / `background` 段落）：

- **只强调真正需要警示或必须突出的内容**——风险、禁止事项、关键结论。普通叙述、背景交代、
  痛点罗列、功能介绍一律用**正文段落**承载；
- **禁止连续堆叠**：相邻两个强调块之间必须有正文段落或标题，不得一个接一个排下来；
- **同一节内最多一个**；全文 callout 不超过 5 个，强调块总量不应接近正文段落数
  （装饰压过正文时读者会失去阅读重心）；
- 连续多条并列要点用 `<ul>` / `<ol>` 列表或 `<table>`，不要给每条都套一个强调块。

```html
<!--  普通痛点描述被逐段套成强调块，连续堆叠 -->
<p style="border-left:4px solid #1565C0;background:#eef4fb">&nbsp;&nbsp;投屏、ADB 授权全靠猜……</p>
<p style="border-left:4px solid #1565C0;background:#eef4fb">&nbsp;&nbsp;ROOT 之后的隐藏环境更繁琐……</p>

<!--  并列要点用列表，正文归正文 -->
<ul>
  <li>投屏、ADB 授权全靠猜……</li>
  <li>ROOT 之后的隐藏环境更繁琐……</li>
</ul>
```

### (e) 关键 CSS 属性必须显式声明，禁止依赖继承

标准 CSS 优先级下任何直接声明都覆盖继承值——全局元素选择器（最典型：正文 `p { text-align: justify }`）会直接命中封面块，把未显式声明的 `text-align` 抓成 justify，出现字距被强行撑开的视觉 bug（如"模 拟 人 生 4"）。关键视觉属性**每个块级元素**（`<p>` / `<h1>` / `<div>` / `<li>` / `<td>`）必须自己写。

反例（禁止，封面块被全局 `p { text-align: justify }` 兜底覆盖）：

```html
<style>section[role="cover"] { text-align: center; }</style>
<section role="cover">
  <h1>标题</h1>
  <p class="cover-subtitle">副标题</p>
</section>
```

正例（每个封面块自己写）：

```html
<style>
  section[role="cover"] > h1 { text-align: center; }
  .cover-subtitle { text-align: center; }
</style>
```

### (f) 禁止装饰性短横线

`<hr>` 在 docx 中只能降级为一整段**满版下边框**段落，无法保留"居中短线 / 彩色装饰线 / 定宽"视觉。封面与标题区的纯装饰短横线一律不要生成，靠标题、副标题、元信息的字号层级与间距区分即可。

> 例外一：仅用于章节之间视觉分隔的整行 divider（本身就是满版下边框，转换无损）。
> 例外二：公文红线（`<hr class="doc-redline">`，GB/T 9704 红头双红线）是国标必需元素，视觉本就是满版横线。

### (g) 禁止 `<span>` 模拟 badge

`<span>` 的 `background` / `padding` / `border-radius` / `inline-block` 在 docx 中全部丢失。需要标签 / badge 效果时：

- **纯文字** → `<p>` + color / font-size / font-weight（须 ≥700 才触发加粗）
- **需底纹** → 单行 `<table><td>` 承载（td 的 background 可还原）

### (h) 图片默认居中，`<img>` 必须包在 `<p>` 里

转换只对段落设置对齐：`<img>` 直接放在 `<figure>` / `<div>` 下时不居中，还会并入下一段；`figure { text-align: center }`、`img { margin: 0 auto }` 均无效。图注同样用 `<p>` 承载。`src` 用绝对路径或 base64——相对路径、`file://` 转换后图片丢失。

反例（禁止）：

```html
<figure style="text-align:center">
  <img src="images/a.jpg">
  <figcaption>图 1 示意</figcaption>
</figure>
```

正例：

```html
<style>figure p { text-align: center; }</style>
<figure>
  <p><img src="/abs/path/images/a.jpg" alt="示意" width="360"></p>
  <figcaption><p>图 1 示意</p></figcaption>
</figure>
```

> 明确要求左对齐、环绕或并排时按要求处理；并排多图用 `<table>` 承载，单元格内同样用 `<p>` 包图。

### (i) 原文占位块 `data-src-block`（保留原文模式的唯一 `<div>` 例外）

内容里出现独占一行的原文锚点注释 `<!-- src:b-NNNN -->` 时（仅保留原文的扩写模式会有），
**原样输出为占位块** `<div data-src-block="b-NNNN"></div>`，与新内容同层、保持文档流位置：

- **不展开原文、不改写、不猜内容、不加样式**——原文片段由下游脚本按原文块数据回填；
- 一个锚点对应一个占位 `<div>`，`data-src-block` 的值与锚点 id 完全一致；
- 这是**唯一允许产出裸 `<div>` 承载结构**的场景，其余结构仍按 (a)–(h) 用 `<table>` / `<p>` 等承载；
- 内容里没有此类锚点时本条不适用。

---

## 9. 页面尺寸与版心宽度

HTML 以连续流布局，最终导出为分页 docx。

- **默认页面宽度 A4**（21cm），通过 `<meta name="docx-page-size" content="A4">` 声明
- **只约束宽度，不设页面高度**——高度由内容撑开
- **必须**用 `max-width: var(--page-content-width)` 约束 body 宽度，确保预览与最终 docx 一致

```html
<meta name="docx-page-size" content="A4">
<style>
:root {
  --page-content-width: var(--layout-contentWidth, 15.6cm);
}
body {
  max-width: var(--page-content-width);
  margin-left: auto;
  margin-right: auto;
}
</style>
```

版心宽度参考值：

| Genre | content-width | 说明 |
|-------|--------------|------|
| `*`（通用默认） | 15.6cm | 21cm − 左 3.17cm − 右 2.23cm |
| `academic-paper` | 16.0cm | 21cm − 左右各 2.5cm |
| `government-doc` | 15.6cm | GB/T 9704 标准 |
| `stock-research` | 满版（无 max-width） | margin=0，内容靠 padding 控制 |
| 其他垂类 | 15.6cm | 标准 A4 |

特殊场景：公众号 / 移动端 375px；A3 宽幅 / 横向节 24.7cm。上表是常规参考值，按内容需要（超宽数据表、多栏图表）可自行设计其他宽度，但 A4 声明与宽度约束机制不可省。

---

## 10. 不支持的写法（生成前必查）

| 写法 | 结果 | 正确做法 |
|--|--|--|
| `break-after` / `break-before` / `page-break-*` | 静默忽略，分页全丢 | 顶层语义 `<section>` 分节（§3） |
| `@page { size: 297mm 210mm }` 显式双尺寸 | 忽略 + 告警 | `@page <name> { size: landscape }` + `section[role]` 绑定，或 `<section data-orientation="landscape">` |
| `display:grid` / `grid-template-*` / flex 布局 | 降级为块级流，对齐丢失 | `<table>`（§8-a、§8-b） |
| `content: ""`（空字符串 margin-box） | 非法，等同未设置 | `content: none` |
| CSS `counter` 做章节编号 | 不生成编号 | 编号写进标题文本（§5） |
| 变量自引用 `--x: var(--x)` | 循环依赖，变量解析失败 | 别名换名或直接写值（§7） |
| `<div class="section-header">` 作标题 | 转成表格，无标题语义 | `<h1>`~`<h3>`（§5） |
| 标题套 `border-left` 竖线 + 浅底纹 | 看起来像引用块，层级感丢失 | 用字号 / 字重 / 颜色表达层级（§5） |
| 普通叙述逐段套 callout / 强调块、连续堆叠 | 装饰压过正文，失去阅读重心 | 正文归正文，并列要点用列表（§8-d） |
| 封面标题用 `h1`~`h6` | 被 TOC 收录，版式错乱 | `<p>` / `<div>` + 大字号（§4） |
| 静态 `<ol><li>` 目录、`<a href="#id">` 锚点 | 转成普通文本，不可跳转 | `nav.doc-toc` 标准结构（§6） |
| `<hr>` 作装饰短线 | 降级为满版下边框 | 不生成（§8-f） |
| `<span>` + background 模拟 badge | 样式全部丢失 | `<p>` 或单行 `<table><td>`（§8-g） |
| `<img>` 裸放 `<figure>` / `<div>` 下 | 不居中，并入下一段 | `<img>` 包在 `<p>` 内（§8-h） |
| 相对路径 / `file://` 图片 | 图片丢失 | 绝对路径或 base64（§8-h） |
| 嵌套 `<section>` | 产生额外分节 | 内层用 `<div>`（§3） |
| 顶层 section 以 `<div>` 收尾 | 丢失前一节分节符 | 节尾垫平铺块级元素（§3） |

---

## 11. Genre 法定要素

各文体的必备结构，生成时对照自查，缺任一即不合规；其余结构自由：

| genre | 法定要素 |
|-------|----------------------|
| `government-doc` | 发文字号区、红头标题、落款区；标题居中 |
| `legal-contract` | 当事人信息区（`.party-info`）、条款编号（第X条/章）、签章区（`.signature-block`） |
| `academic-paper` | 摘要区、参考文献区 |
| `stock-research` | 摘要卡（`.abstract-card`）、风险提示（callout warning 含「风险」二字）、免责声明（`.disclaimer` 置末尾） |
| `business-report` | 执行摘要区（`.executive-summary`）、至少 1 个数据表格或 data-card |
| `meeting-minutes` | 出席人列表、议题列表、决议区 |
| `general` / 其他 | 无强制要求 |

装饰组件触发条件（**按需插入，不是每篇都要用全；用量受 §8-d「强调要节制」约束**）：

| 组件 | 用途 | 触发条件 | variant |
|------|------|----------|---------|
| `callout` | 重要提示、警告、危险信息 | 内容含"注意""警告""重要""严禁"等关键词；研报风险提示用 warning | `info` / `warning` / `danger` / `success` |
| `divider` | 章节分隔 | 主要章节之间，或文档需要视觉分隔时 | `section-break` / `simple` |
| `section-marker` | 编号章节标题 | 有序章节，需突出层级时 | — |
| `data-card` | 数据 / 指标展示 | 表格含 KPI、评级、统计数据时 | — |

- `danger` 只用于真正的危险 / 禁止内容（含"禁止""严禁""不得""危险"），普通提示用 `info` / `warning`；
- `data-card` 必须有实际内容，不留空壳；`divider` 不得连续出现，之间要有实质内容；
- `section-marker` 的层级要与紧邻标题一致。
