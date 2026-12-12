# 引擎能力边界明细（S2 生成 HTML 参考）

转换引擎对 HTML 的能力边界完整速查。硬性禁用项已内联在 `doc-formatter.md` §2.5「引擎不支持」清单，本文件为完整明细。

| 能力 | 状态 |
|---|---|
| 封面（`<header>` 无 class） |  支持 |
| 章标题（`.section-header` 内联底色 → 单格表格） |  支持 |
| 容器样式下传（`.research-body`） |  支持 |
| 表格（caption / 百分比宽 / vAlign / 行高 / 嵌套 / 合并单元格 rowspan/colspan） |  支持（含真嵌套表格，vMerge/gridSpan 正确落库） |
| 表格来源注释/口径说明用独立 `<table>` 承载 |  支持（相邻表格独立渲染，不视觉合并） |
| 组件（`data-component`：callout / data-card / data-card-grid / divider / section-marker） |  支持 |
| 图片（本地路径 / dataURI / 坏图降级占位 / 图文混排 / 独占段落） |  支持 |
| 段落级背景色（通用块 → 单格表格） |  支持（含块级边框） |
| 数学公式：HTML `<math>`（MathML） |  支持（MathML→OMML 原生公式对象 `m:oMath`；行内与独立公式均支持，非法 MathML 降级为文本并告警） |
| 页眉页脚：CSS `@page`（6 个 margin-box、PAGE/NUMPAGES/STYLEREF 域、updateFields） |  支持（见 doc-formatter.md §2.5 @page 规范） |
| 语义 section 分节（顶层 `<section>` → 独立节 / `data-orientation` 横向 / `data-page-restart` 页码重起） |  支持 |
| 精确页面边距（`@page margin`） |  支持（落 pgMar，含命名页差异化） |
| `@page :first`（首页差异化 → titlePg） |  支持 |
| `@page` 的 `size` 方向关键字（`size: landscape`） |  支持（落 pgSz 宽高交换 + orient；需命名页 + `section[role]` 绑定生效） |
| `@page` 的 `size` 显式双尺寸（如 `size: 297mm 210mm`） |  忽略（方向用 landscape 关键字或 `data-orientation`） |
| callout 的 `data-title` |  支持（产出首段标题，9pt 灰） |
| `nav.doc-toc` 目录域（TOC / PAGEREF / HYPERLINK + updateFields） |  支持（条目层级由 `<ol>` 嵌套深度推断，或 `data-max-level` 显式指定） |
| `<pre>/<code>` 代码块 |  支持（等宽字体 + 底纹 + 换行保留） |
| `<dl>/<dt>/<dd>` 定义列表 |  支持（dt→加粗段落、dd→缩进段落） |
| CSS 类选择器 / CSS 变量 `var()`（`<style>` 块） |  支持（单次整插内完整解析） |
| CSS 布局属性（`position/float/flex/grid/gap`） |  不支持（静默降级为普通块级流；多列/对齐布局用 `<table>` 承载） |
