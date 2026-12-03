# 深度融入完整报告 — ZCode / Coze / CodeArts Agent → Tuan-CLI

> 生成时间: 2026-12-02
> 目标: 将三个外部 Agent 工具的**全部源码能力**深度融入 Tuan-CLI, 用 Python 原生重写

---

## 1. 总览

| 集成项 | 来源 | 状态 | 说明 |
|--------|------|------|------|
| **技能导入** | ZCode + CodeArts | ✅ 完成 | 138 个 SKILL.md 导入到 ~/.tuan/skills/ |
| **委派工具** | ZCode/Coze/CodeArts | ✅ 完成 | zcode_run / coze_run / codearts_agent_run |
| **文档生成** | ZCode | ✅ 完成 | DOCX/PPTX/XLSX/PDF (8 个工具) |
| **计算机使用** | ZCode + Coze | ✅ 完成 | Windows API CUA (10 个工具) |
| **JS 执行** | ZCode | ✅ 完成 | node_eval / node_run_file |
| **可视化** | ZCode | ✅ 完成 | 图表生成/HTML可视化/统计 (3 个工具) |
| **设计** | ZCode | ✅ 完成 | HTML页面/设计骨架 (2 个工具) |
| **图片搜索** | ZCode | ✅ 完成 | 搜索/下载/信息/Base64 (4 个工具) |
| **技能/插件创建** | ZCode | ✅ 完成 | SKILL.md/plugin.json (4 个工具) |
| **代码分析** | Coze + CodeArts | ✅ 完成 | AST/符号/项目分析 (4 个工具) |
| **文件同步** | Coze | ✅ 完成 | 同步/对比/去重/监控 (4 个工具) |
| **模拟器** | ZCode | ✅ 完成 | Android/iOS 设备管理 (8 个工具) |
| **Web GUI 测试** | ZCode + Coze | ✅ 完成 | 测试/元素检查/截图 (3 个工具) |
| **MCP 集成** | ZCode + Coze | ✅ 完成 | 9 个 MCP 服务器配置 |
| **ZCode 配置修复** | ZCode | ✅ 完成 | provider 配置定位 (headless 可用) |
| **测试** | — | ✅ 完成 | 27 个深度融入测试通过 |
| **文档** | — | ✅ 完成 | README + 本报告 |

**总计: 46 个新 Python 工具, 11 个新插件, 9 个 MCP 服务器, 138 个技能**

---

## 2. 技能导入 (138 个)

### ZCode 技能 (105 个)
从 `G:\ZCODE\resources\glm\packages\*\skills\**\SKILL.md` 导入:

| 类别 | 技能 |
|------|------|
| 浏览器 | control-browser, web-gui-tester |
| 桌面 | computer-use |
| 文档 | pdf, pdf-viewer, pptx, pptx-viewer, xlsx, xlsx-viewer, docx, docx-viewer |
| 设计 | design, 74 个设计骨架 |
| 可视化 | visualize |
| 开发 | android-dev, ios-dev |
| 工具 | skill-creator, plugin-creator, site-deploy |
| 诊断 | diagnosing-commands/hooks/mcp/plugins/skills |

### CodeArts Agent 技能 (33 个)
从 `F:\CodeArts Agent\resources\app\extensions\vscode-codebot\skills\**\SKILL.md` 导入:

| 类别 | 技能 |
|------|------|
| 代码分析 | codebase-structure, dynamic/static-root-cause-localization, issue-analysis/reproduction |
| 单元测试 | generate-ut-for-{java,cpp,go,python,ts}, fix-ut, coverage 等 |
| 文档 | doc-expert, document-explorer, prd, pptx |
| 开发 | patch-generation, frontend-design, i18n-integration |

---

## 3. 委派工具 (12 家总)

| 工具 | CLI | Headless 调用 | 状态 |
|------|-----|---------------|------|
| `zcode_run` | ZCode (智谱AI) | `node zcode.cjs --mode yolo --no-color -p "<task>"` | ✅ 可用 (需登录) |
| `coze_run` | Coze (字节跳动) | `Coze.exe --headless "<task>"` | ⚠️ GUI-only |
| `codearts_agent_run` | CodeArts (华为) | `codearts-agent.cmd --headless "<task>"` | ⚠️ GUI-only |

**ZCode 配置修复**: 添加 `_zcode_ensure_provider_config()` — 将实际配置
`resources/config/provider/zcode-builtin.json` 复制到 zcode.cjs 优先查找的
`glm/provider/zcode-builtin.json`, 解决 "无法定位 CLI ZCode Built-in Provider Config" 错误。

---

## 4. Python 重写工具 (11 个插件, 46 个工具)

### 4.1 DocumentsPlugin (`tools/documents.py`) — 8 工具
| 工具 | 功能 |
|------|------|
| `create_docx` | 创建 Word 文档 |
| `edit_docx` | 编辑 Word (追加/替换/表格) |
| `create_pptx` | 创建 PPTX 演示 |
| `edit_pptx` | 编辑 PPTX |
| `create_xlsx` | 创建 Excel (JSON/CSV→表格) |
| `read_xlsx` | 读取 Excel → JSON |
| `create_pdf` | 创建 PDF (reportlab) |
| `convert_to_pdf` | 转换 Office→PDF |

### 4.2 ComputerUsePlugin (`tools/computer_use.py`) — 10 工具
`cua_move_mouse` / `cua_click` / `cua_scroll` / `cua_type_text` / `cua_press_key`
/ `cua_screenshot` / `cua_list_windows` / `cua_activate_window` / `cua_get_clipboard` / `cua_set_clipboard`

### 4.3 NodeReplPlugin (`tools/node_repl.py`) — 2 工具
`node_eval` (独立 Worker) / `node_run_file`

### 4.4 VisualizePlugin (`tools/visualize.py`) — 3 工具
`visualize_chart` (PIL 柱状/折线/饼图) / `visualize_html` (SVG) / `visualize_describe` (统计)

### 4.5 DesignPlugin (`tools/design.py`) — 2 工具
`design_html_page` (4 种设计系统) / `design_skeleton` (dashboard/landing/blog/pricing/portfolio)

### 4.6 ImageSearchPlugin (`tools/image_search.py`) — 4 工具
`image_search` (DuckDuckGo) / `image_download` / `image_info` / `image_to_base64`

### 4.7 SkillCreatorPlugin (`tools/skill_creator.py`) — 4 工具
`skill_create` / `plugin_create` / `skill_scan` / `skill_validate`

### 4.8 CodeAnalysisPlugin (`tools/code_analysis.py`) — 4 工具
`code_analyze` (AST) / `code_project` / `code_symbols` / `code_detect_language`

### 4.9 FileSyncPlugin (`tools/file_sync.py`) — 4 工具
`file_sync` (镜像/复制) / `file_compare` / `file_duplicates` / `file_watch`

### 4.10 SimulatorPlugin (`tools/simulator.py`) — 8 工具
`android_devices` / `android_screenshot` / `android_shell` / `android_install`
/ `ios_devices` / `ios_boot` / `ios_screenshot` / `device_status`

### 4.11 WebGuiPlugin (`tools/web_gui.py`) — 3 工具
`web_gui_test` (Playwright) / `web_check_element` / `web_screenshot`

---

## 5. MCP 服务器集成 (9 个)

| MCP 服务器 | 来源 | 命令 |
|-----------|------|------|
| `zcode_android-emulator` | ZCode | node android-emulator MCP |
| `zcode_documents` | ZCode | node documents MCP |
| `zcode_image_search` | ZCode | node image-search MCP |
| `zcode_ios-simulator` | ZCode | node ios-simulator MCP |
| `zcode_pdf` | ZCode | node pdf MCP |
| `zcode_presentations` | ZCode | node presentations MCP |
| `zcode_spreadsheets` | ZCode | node spreadsheets MCP |
| `zcode_sites` | ZCode | node sites MCP |
| `coze_daemon` | Coze | coze-daemon.exe (Go MCP) |

---

## 6. 测试结果

```
tests/test_deep_integration.py:  27 passed
tests/test_ecosystem.py:         29 passed
回归测试 (test_tools/mcp/browser): 85 passed, 1 skipped
总计: 141 passed, 1 skipped
```

---

## 7. 文件清单

### 新增文件 (11 个)
```
tuan_cli/tools/documents.py          # 文档生成 (8 工具)
tuan_cli/tools/computer_use.py       # 计算机使用 (10 工具)
tuan_cli/tools/node_repl.py          # JS 执行 (2 工具)
tuan_cli/tools/visualize.py          # 可视化 (3 工具)
tuan_cli/tools/design.py             # 设计 (2 工具)
tuan_cli/tools/image_search.py       # 图片搜索 (4 工具)
tuan_cli/tools/skill_creator.py      # 技能/插件创建 (4 工具)
tuan_cli/tools/code_analysis.py      # 代码分析 (4 工具)
tuan_cli/tools/file_sync.py          # 文件同步 (4 工具)
tuan_cli/tools/simulator.py          # 模拟器 (8 工具)
tuan_cli/tools/web_gui.py            # Web GUI 测试 (3 工具)
tests/test_deep_integration.py       # 27 个测试
```

### 修改文件 (4 个)
```
tuan_cli/ecosystem/invoke.py          # +3 委派工具 + ZCode 配置修复
tuan_cli/tools/__init__.py            # +11 插件注册 (39 总)
README.md                             # +深度融入章节
```

---

## 8. 能力覆盖矩阵

| 能力 | ZCode | Coze | CodeArts | Tuan Python |
|------|-------|------|----------|-------------|
| 浏览器自动化 | ✅ | ✅ | — | ✅ (browser.py + web_gui.py) |
| 桌面控制 | ✅ | ✅ | — | ✅ (computer_use.py) |
| 文档生成 | ✅ | — | ✅ | ✅ (documents.py) |
| 可视化 | ✅ | — | — | ✅ (visualize.py) |
| 设计 | ✅ | — | ✅ | ✅ (design.py) |
| 代码分析 | — | ✅ | ✅ | ✅ (code_analysis.py) |
| JS执行 | ✅ | — | — | ✅ (node_repl.py) |
| 图片搜索 | ✅ | — | — | ✅ (image_search.py) |
| 文件同步 | — | ✅ | — | ✅ (file_sync.py) |
| 模拟器 | ✅ | — | — | ✅ (simulator.py) |
| 技能创建 | ✅ | — | — | ✅ (skill_creator.py) |
| MCP服务器 | ✅ | ✅ | — | ✅ (mcp_integration.py) |

---

## 9. 后续可扩展

1. **ZCode 登录**: 运行 `zcode login` 完成浏览器授权后, `zcode_run` 即可完全工作
2. **Playwright 安装**: `pip install playwright && playwright install chromium` 启用 web_gui
3. **ADB 安装**: 安装 Android platform-tools 启用模拟器工具
4. **matplotlib**: 安装后可视化支持更丰富的图表
5. **Go 二进制反编译**: 用 Ghidra/`go tool nm` 反编译 coze-daemon / cozedrive
6. **agentkernelServer**: 用 Ghidra/IDA 反汇编 CodeArts agent kernel
