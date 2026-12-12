---
name: workbuddy-sheet-generation
display_name_zh: 表格生成
display_name_en: Spreadsheet Generation
version: "${WORKBUDDY_BUILD_VERSION}"
disable-model-invocation: true
description: >
  生成一份全新的 Excel/xlsx 工作簿。触发条件是**意图为"生成新表"**——用户明确请求
  "创建/生成/新建/做一份/from scratch" 一个 XLSX 文件，且**没有源表需要先读取或分析**。
  支持三类输入：① 纯文字需求；② 以 pdf/docx/pptx 附件作为内容参考；
  ③ 由 `workbuddy-sheetagent` 的两步流程转入：`sheet-agent` 已读取并分析完源表，
  以其**分析结果**作为内容依据落盘为一份**新**工作簿（不再对源表重复抽取，不做原地编辑）。
  **不适用**：用户给了源表并要求整理 / 汇总 / 分析 / 透视 / 清洗 / 编辑它
  （含「整理成一份新表」「汇总成新表」这类带源表的请求——先走 `workbuddy-sheetagent`，由其"生成新的表格文件"场景的情形 B 转入，
  不要自行加载本 skill；对话里已有 `sheet-agent` 的分析结果时除外，那是情形 B 的第 2 步，应直接进入）；用户要求生成非表格（doc / ppt / md 等）；本地附件类型不在支持列表内。
  本平台下本 skill 不在模型可见清单中，统一由 `workbuddy-sheetagent` 入口（「生成新的表格文件」场景的情形 A / 情形 B 第 2 步）按名转入。
  本 skill 引导主代理读设计准则后直接写 openpyxl 脚本生成本地 xlsx，并用 recalc 校验公式零错误。
description_en: >
  Create a brand-new Excel/XLSX workbook. The trigger is the user's intent to PRODUCE a new
  spreadsheet from scratch, with no source spreadsheet that must be read or analyzed first.
  Accepts three kinds of inputs: (1) text-only requirements, (2) PDF/DOCX/PPTX attachments as
  content references, and (3) hand-off from `workbuddy-sheetagent`'s "generate a new spreadsheet
  file" scenario, case B: `sheet-agent` has already read and analyzed the source spreadsheet, and
  its analysis result is the content basis for the new workbook (the source is not re-extracted
  and never edited in place).
  Do NOT load this skill directly when the user supplies a source spreadsheet and asks to
  organize / summarize / analyze / pivot / clean / edit it — including "turn this table into a
  new one" or "summarize into a new sheet" — go through `workbuddy-sheetagent` first; it hands off
  here after case B's analysis step. Also not for non-spreadsheet outputs or unsupported local
  attachment types. Guides the main agent to write an openpyxl script and validate formulas
  through recalculation. On this platform the skill is not listed to the
  model; it is entered by exact name from the `workbuddy-sheetagent` entry skill (the "generate a
  new spreadsheet file" scenario, case A, or case B's step 2).
---

# Excel 生成链路 (workbuddy-sheet-generation)

本 skill 默认采用 **openpyxl 直写** 范式：主代理读取设计准则与范式后，**直接编写 openpyxl 建表脚本一次性生成整份工作簿**，不委派子代理。最终产出本地 xlsx 文件。

---

## 适用范围与拒绝条件

**进入方式**：本 skill 不在模型的可用 skill 清单中，由 `workbuddy-sheetagent` 入口在两种情况下按名转入——
「生成新的表格文件」场景的情形 A（无源表的从零生成），或情形 B 第 2 步（`sheet-agent` 已给出分析结果）。
如果你没有经过 `workbuddy-sheetagent` 就来到这里，且用户带了源表，建议先回到 `workbuddy-sheetagent` 判断路径。

**适用**（进入本 skill 的前提是**意图为"生成一份新工作簿"**）：

- 用户表达明确的"创建/生成/新建/做一份/from scratch"等**生成**意图
- 目标产出是**一份新的 xlsx 工作簿**（不修改任何已有源文件）
- 三类输入均可作为内容依据：
  - 纯文字需求（无附件）
  - 本地 **pdf / docx / pptx** 附件作为内容参考
  - **`workbuddy-sheetagent` 两步流程转入**：源表已由 `sheet-agent` 读取并分析，上下文里已有分析结果，以此作为内容依据；**不再对源表重复抽取**，绝不写回源文件
- 支持将参考素材用于从零生成本地工作簿
- 支持以**在线文档**（`docs.qq.com` 链接 / `file_id`，含跨品类的 doc / slide / 在线 sheet）作内容 / 样式参考（用 MCP 读取，见 Step 2）

**不适用**（命中任一项即退出，由 `workbuddy-sheetagent` 入口 重新分派）：

- **带源表的整理 / 汇总 / 分析，且上下文里还没有 `sheet-agent` 的分析结果**——用户给了源 xlsx / xls / csv / tsv，要求「整理成一份新表」「汇总成新表」或做分析 / 透视 / 清洗。核心动作是先读懂数据，**不要自行进入本 skill**：先走 `workbuddy-sheetagent`，由 `sheet-agent` 读取分析。
  **放行条件**：对话里已经有 `sheet-agent` 返回的分析结果时，本条**不适用**——这是 `workbuddy-sheetagent` 两步流程的第 2 步，直接进入本 skill，以该分析结果为内容依据落盘；不要因为用户消息里仍带着源表就退出，也不要再回 `workbuddy-sheetagent`。
- **编辑意图**——用户实际是要**编辑 / 分析 / 透视 / 清洗**源 xlsx / xls / csv / tsv 本身（应走 sheetagent 或本地编辑链路）。判定信号：
  - 措辞指向"改这个表"而非"另出一份新表"（"改这份表 / 修一下 / 补个公式 / 加一列 / 排序 / 筛选 / 合并 / 格式 / 透视 / 数据分析 / 清洗"）
  - 对源文件本身做变更、比对、审阅、修复
- **非表格产出**——用户要求生成 docx / pptx / md 等非表格
- **不支持的本地附件类型**——本地附件非 pdf / docx / pptx / xlsx / xls / csv / tsv（如 zip / 图片）；告知用户当前仅支持这些本地附件（**在线文档参考除外**，走 Step 2 的 MCP 读取）

---



## 执行流程（5 步）

### Step 1: Reasoning & Naming

**核心：推断目标 title，全程不反问用户**。

从用户需求推断两样即可：**展示标题**与**落盘位置**。

- **推断标题**：从用户原话 / 附件名取一个简洁标题；用户明确指定的名字优先，实在无线索用 `workbook_<YYYYMMDD_HHMMSS>`。用户指定的是目录（"放到/放在/保存到"或目录路径）时只取作落盘目录，标题仍独立推断；只有显式文件名路径才拆 dirname/basename，并从 basename 去掉 `.xlsx`（避免 `Q1.xlsx.xlsx`、避免把整条路径当标题）。
- **`<sanitized_title>`**（文件系统用）：对**推断标题**（未截断）做 sanitize——删 `\ / : * ? " < > |`、trim 首尾空格、中间空格转 `_`、≤ 50 字符；只用于文件名 / 目录名，不碰路径分隔符。
- **`<title>`**（展示用）：即推断标题原样，用于 OOXML 显示标题。

产出本地 xlsx，纸面算出（写进脚本的必须是绝对路径）：

- **落盘目录**：用上面从文件名 / 路径拆出的目录；无则默认 cwd。`~` 先展开成绝对路径。
- `<output_xlsx>` = `<落盘目录>/<sanitized_title>.xlsx`（最终交付物）；**已存在则加 `_<YYYYMMDD_HHMMSS>`，不覆盖、不询问**。
- `<work_dir>` = 同目录下的 `.<output_xlsx 的 stem>.ref/`（基名与 `<output_xlsx>` 一致：撞名带了时间戳时同步带上，二者始终配对；存 build.py / extract 产物）。

> Step 1 只做纸面计算；工作目录在 Step 2 创建，其余文件按后续步骤生成。

### Step 2: 附件预处理

先建工作目录（本 skill 落盘的根——Step 2 参考产物、Step 4 的 `build.py` 都在其下）：`mkdir -p "<work_dir>"`。

再判断有无内容参考素材，按来源分流（**无参考 → 直接进 Step 3**）：

| 来源（如何识别） | 动作 |
|---|---|
| 在线文档参考（`docs.qq.com` 链接 / `file_id`，可能是 doc / slide / 别的在线 sheet；作为普通参考素材处理） | 用 MCP 读其**数据 + 样式**（doc 用文档读取工具；sheet 用 `read_table` / `get_cell_ranges` 含样式） |
| 本地 pdf/docx/pptx（消息里的文件路径 +「基于这份 pdf / 参照 docx / 按这个 ppt」等） | 用 `extract.py` 抽取（命令见下），落到 `<work_dir>/reference/<sanitized_input_stem>/`；`<sanitized_input_stem>` 为输入文件去扩展名后按 Step 1 sanitize 规则处理 |
| 上下文里已有 `sheet-agent` 对源表的分析结果（由 `workbuddy-sheetagent` 两步流程转入） | **直接以该分析结果作为内容依据，不再用 `extract.py` 重复抽取源表**（避免二次读取与口径不一致）。数值、行数、口径以子代理返回为准；**严禁**打开源文件写回、也不得在 Step 4 里把源路径当 `<output_xlsx>` |
| 本地 xlsx/xls/csv/tsv，且上下文里**没有**分析结果 | 属路由异常（带源表的请求应先经 `workbuddy-sheetagent`）：先回到 `workbuddy-sheetagent` 走两步流程。仅当源表确为纯素材、无需任何分析判断时，才用 `extract.py` 抽取（同一命令，按后缀自动分流），落到 `<work_dir>/reference/<sanitized_input_stem>/`；**严禁**写回源文件。**已知边缘 case**：xlsx 抽取用 openpyxl `data_only=True` 读缓存值——若源表由程序化方式生成、从未被 Excel/WPS/LibreOffice 打开过，公式单元格会读到空；此时提示用户先用 Excel/WPS 打开并保存一次再上传 |
| 本地非上述类型（zip / 图片） | 见「不适用」段，不抽取 |

多个参考 → 逐个处理。

**extract.py**（Bash）：

```bash
python3 "${CODEBUDDY_PLUGIN_ROOT}/skills/workbuddy-sheet-generation/scripts/extract.py" \
  "<input_file_absolute_path>" -o "<work_dir>/reference/<sanitized_input_stem>"
```

产物（按输入类型不同而略有差异）：
- pdf / docx / pptx → `content.md`（文本，含图片引用）+ `images/`（原图）+ `thumbnails/`（PNG ≤600px，可直接 Read 看图）
- xlsx / xls → `content.md`（每个 sheet 一段 markdown 表格，含表头 + 数据；空 sheet 会标注）
- csv / tsv → `content.md`（单张 markdown 表格）

`extract.py` **按需自动装**缺失依赖（勿手动 pip）；exit=0 成功，exit≠0（依赖 / 输入 / 格式问题，装失败为 exit=4）**把 stderr 原样转用户并中止**。

完成后进入 Step 3（参考内容在 Step 3 纳入原型判断）；写脚本时按需回看 `<work_dir>/reference/` 取具体数据。

### Step 3: 读设计准则与范式（动笔前必读）

>  **硬性规则——写 openpyxl 建表脚本之前，必须先 Read `${CODEBUDDY_PLUGIN_ROOT}/skills/workbuddy-sheet-generation/references/schema_principle.md`，无例外。** 不读准则就写代码 = 任务失败。

按序读取，读完即据此直接写 Step 4 的建表代码（不另写设计文档）：

1. **Read `schema_principle.md`**——建表所有设计决策（sheet 结构、列、公式、样式、条件格式、数据策略）以它为准；用户明确要求与之冲突时，以用户要求为准。
2. **识别场景原型**——有参考素材时先纳入其内容（在线参考已在上下文；本地附件先 Read `<work_dir>/reference/<sanitized_input_stem>/content.md`，扫描件 / 图多辅看同目录 `thumbnails/`），据**用户意图 + 参考内容**按其 §1 判定原型。
3. **按 `schema_principle.md §1`「范式文件」列直接 Read `${CODEBUDDY_PLUGIN_ROOT}/skills/workbuddy-sheet-generation/references/design_patterns/<范式文件>`，无需预先枚举目录**（组合场景读多个再融合；标"—用通用准则"或未命中则跳过，直接用通用准则）。pattern 是**可改编蓝图**、按需调整不僵化套用，且**只给场景布局/字段增益、绝不复制 `schema_principle` 的具体数值**；防错（公式坐标、布局锚点、空值/除零保护）仍以 `schema_principle` 为准。

### Step 4: 编写并执行 openpyxl 建表脚本

综合已读的准则、pattern 与用户需求，直接写一份 openpyxl 脚本一次性生成整份工作簿（用 Write 工具写入 `<work_dir>/build.py`；工作目录已在 Step 2 建好）。设计细节遵循 `schema_principle` 与命中 pattern、此处不复述；写代码时落实以下**执行机制 + 两条最易漏的防错**：

- **用 openpyxl**；脚本开头做「先 import、缺失才装」的幂等兜底，**不要无条件 `pip install`**（否则重跑循环每轮都白装一次、离线环境还会失败）：

  ```python
  try:
      import openpyxl
  except ImportError:
      import subprocess, sys
      subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "openpyxl>=3.1.0"])
      import openpyxl
  ```
- **颜色格式**：设计准则中的颜色统一采用 CSS `#RRGGBB`。用于 openpyxl 单元格样式或工作表标签色的 CSS 色值字面量只能出现在 `xl_color(...)` 参数内；静态颜色必须在常量定义时一次性转换并使用 `XL_` 前缀，后续直接使用该常量，不在调用点重复转换，禁止手工添加 `00` Alpha。图表颜色不使用本函数，按图表 API 要求传不带 `#` 的六位 RGB：

  ```python
  def xl_color(css_hex: str) -> str:
      value = css_hex.removeprefix("#").upper()
      if len(value) != 6:
          raise ValueError(f"Expected #RRGGBB, got: {css_hex}")
      return "FF" + value

  XL_PRIMARY = xl_color("#4472C4")
  XL_BORDER = xl_color("#BFBFBF")
  thin_side = Side(style="thin", color=XL_BORDER)
  ```
- **公式**用 Excel 公式字符串写入（`ws['B10'] = '=SUM(...)'`），交给 openpyxl 直接落格，**不在 Python 里算好再写死**；**写除法 / 比率公式时，字符串里当场带上分母空值和 0 值保护（§4.1），不能只在注释里写**。
- **复杂表先定坐标锚点**（标题 / 表头 / 数据 / 合计的真实行号），公式坐标、填充范围、条件格式范围都由锚点推导，不套用默认第 2 行（§2.3）。
- **写入 OOXML 标题**：`wb.properties.title = "<title>"`（显示标题）。**不要在 `build.py` 里写 AIGC 标识**，它由 Step 5 的 `aigc_label.py` 统一写入（写在这里会被后续重算整包重写掉）。
- **保存路径**：`wb.save("<output_xlsx>")`（Step 1 的最终交付路径）。
- **代码风格**：简洁、按 sheet/区块分节加简短注释；脚本末尾 `wb.save(...)`。

**执行脚本**（Bash）：

```bash
python3 "<work_dir>/build.py"
```

- exit=0 → 生成成功，进入 Step 5 校验。
- exit≠0 → 读 stderr 定位错误（多为 openpyxl API 用法/坐标问题），**改 `build.py` 后重跑**；openpyxl 安装失败则告知用户 `pip install openpyxl`。

### Step 5: 校验与交付
**本平台：recalc 校验公式零错误**。

**① 重算 + 扫错**（仅工作簿使用公式时执行；无公式则直接进入交付）：

```bash
python3 "${CODEBUDDY_PLUGIN_ROOT}/skills/workbuddy-sheet-generation/scripts/recalc.py" "<output_xlsx>" 60
```

openpyxl 写入的公式只是字符串、**不带缓存值**；重算前这些单元格对 `load_workbook(data_only=True)`、pandas 以及**大多数预览器（含微信/邮件附件预览）** 都读作 `None`（显示空白）。因此含公式时必须重算成功才能交付。

脚本把工作簿交给本机 editor_sdk（腾讯文档同一套公式引擎）算一遍，再把算出来的值作为缓存值注回**原文件**：公式文本、样式、图表、文档标题都不动，交付物仍是 `build.py` 写出来的那一份。

判定只看 JSON：

- `status=success`（`total_errors=0`）→ 通过，进入交付。
- `status=errors_found` → `error_cells` 给出每个出错单元格的位置和该格公式原文，**回到 `build.py` 改对应公式（补空值/除零保护、修坐标/引用）后重跑 Step 4，再重算**，直到零错误。
- 返回 **`error` 字段**（而非 `status`）→ 没有得到一套完整缓存值，文件里的公式仍可能空白或不完整，**禁止交付**。按 `error` 内容处置：连不上 editor_sdk 时如实告诉用户「本机表格引擎没有运行，公式无法重算」，不要自行改端口或绕过校验；超时则调大 timeout 重试。
- **拒绝重算**（`error` 含 `external_link_cells`）→ 工作簿链接了外部工作簿且缓存值已丢失，引擎读不到外部工作簿，重算会写入错值。本 skill 从零生成的表不应出现外链；若出现说明公式误用了外部引用，**回 `build.py` 去掉外部工作簿引用后重跑**，不要用 `--force` 强行重算。

**判定纪律（勿凭退出码判断）**：只有返回 `error` 的情况才非零退出，**`errors_found` 的退出码是 0**。所以绝不能把"命令 exit=0"当作通过 —— 必须读 JSON 里的 `status` 与 `total_errors`。

**timeout 语义**：第二个参数是这次重算请求的超时（秒），默认脚本内为 30，本流程传 60。

**已知盲区**：引擎对**不认识的函数名**既不报错也不算错，直接给 0（Excel 里是 `#NAME?`）。所以公式一律用 `schema_principle.md` §4.2 推荐的常规函数，不要凭印象编函数名——重算通过不等于 Excel 里没有 `#NAME?`。



**② 写入 AIGC 隐式标识**（**强制，不可跳过**）——整份表由 AI 生成，按 GB 45438-2025 与《人工智能生成合成内容标识办法》必须在元数据中带标识：

```bash
python3 "${CODEBUDDY_PLUGIN_ROOT}/skills/workbuddy-sheet-generation/scripts/aigc_label.py" "<output_xlsx>" --platform WORKBUDDY
```

必须在重算之后执行：重算会把整个 xlsx 包重新序列化，先打标会被覆盖。

- `status=labeled` → 通过，进入交付。
- 返回 `error` 字段 → **禁止交付**，按 `error` 内容处置。脚本只用 Python 标准库，没有三方依赖要装。

**③ 交付**：

```
已为您生成 <output_xlsx>，包含 <N> 个工作表：<sheet_names>。
```

---

## 错误处理

| 场景 | 处理 |
|---|---|
| `build.py` 执行 exit≠0 | 读 stderr 定位（openpyxl API / 坐标 / 依赖），改 `build.py` 后重跑；依赖装不上则提示用户手动 `pip install openpyxl` |
| `recalc.py` 报公式错误 | 按 `error_cells` 回 `build.py` 修公式后重跑 Step 4 再重算；反复 3 次仍不过，停下向用户说明具体错误 |
| `recalc.py` 返回 `error` | 没有得到一套完整缓存值，公式在外部预览中可能空白或不完整 → **不得交付**；按 `error` 内容处置（连不上 editor_sdk 则如实说明本机表格引擎未运行 / 超时则调大 timeout / 外链拒绝则回改公式去掉外部引用），并向用户说明 |
| `aigc_label.py` 返回 `error` | 合规标识未写入 → **不得交付**（静默产出不完整标识会被判「应标未标」）；脚本只用标准库、无依赖可装，按 `error` 内容如实反馈 |
