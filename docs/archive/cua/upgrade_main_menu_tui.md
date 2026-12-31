# v42: Tuan 分模块一级菜单接进 TUI 交互
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

v40/v41 交付了 `tuan_cli/tui/main_menu.py`（9 模块 × 10 语言的渲染层）与 `--menu` CLI 出口，
但它只是**渲染函数**，TUI 内没有触发入口——用户在交互界面里按不到这个菜单。v42 把它接成真交互。

## 接线（4 个文件，纯增量）

| 位置 | 改动 |
|---|---|
| `tui/mainmenumixin.py`（新增） | `MainMenuMixin`：状态、数据源、导航、渲染 |
| `tui/tui.py` | 挂 mixin + `_init_main_menu()` + `main_menu` 布局容器进 bottom HSplit |
| `tui/interact.py` | `Ctrl-G` 开合；↑↓ 移动；Enter/Tab 填入；Esc 关闭；`1-9` 直达模块 |
| `tui/layout.py` | 菜单展开时 `_bottom_rows()` 计入其高度，输入框仍贴底 |

## 关键约束（不是随便写的）

- **与 slash 面板互斥**：`open_main_menu()` 先调 `_close_slash_menu()`，
  反之 slash 分支在 `_mm_open` 之后判定。两个面板不会同时占行。
- **数据源唯一**：不另建命令表。`open_main_menu()` 从
  `cli.cmd_slash.SLASH_COMMAND_NAMES` 取权威全集 → `main_menu.group_commands()`
  归组；取不到时回退 `list_modules()` 的 `commands` 登记全集。
- **默认关闭、惰性构建**：`_mm_loaded=False`，首次 Ctrl-G 才建表。
  未触发时 `render`/`_bottom_rows`/键位分支全部短路，旧链路逐字等价。
- **不破坏既有键位**：↑↓/Tab/Esc 都是「菜单开着才接管，否则交还默认」，
  修掉了历史上"匹配却不代理吞掉按键"的坑（历史导航失效）。

## 实测

```
open: True | items: 92 | sections: 9
▸ Session            ← 分组标题（含 icon，Tuan 独有模块带〔Tuan 独有〕徽标）
▶ new
  clear / resume / session / branch / fork / rewind …
? 帮助 — ↑↓ 选择 · Enter 填入 · 1-9 跳模块 · Esc 关闭
… 另有 80 条, / 面板可全量检索
jump sec3 idx: 22 -> /blast   ← 数字键直达第 3 模块
accept: /blast                 ← Enter 填入带前导斜杠
```

9 模块全覆盖，92 条命令归组正确，导航/跳转/填入/关闭均真实验证。

## 诚实边界

- 描述列依赖 `_command_meta` 注入；独立跑渲染预览时为空，TUI 运行时由
  `command_meta` 填充，属正常。
- 沙盒浅克隆缺 `cua` 包与部分 locale 导出，全量 pytest 与 `cua.cli` 未跑完；
  本轮以 14 项接线断言 + 真实渲染预览验证，未声称全量 CI 通过。
- SenseNova 6.9 Flash 官方链路仍未验证：沙盒出口被网关 403 拦截，
  需用 `scripts/cua_sensenova_verify.py` 在有网本地跑通后才算确认。
