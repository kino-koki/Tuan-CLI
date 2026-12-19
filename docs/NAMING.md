# 命名与历史别名（权威映射表）

本文件是**旧名 → 现名**的唯一权威说明。十语种 README、代码注释、兼容别名
与历史归档各自遇到过这些名字；凡与下表冲突，以本表为准。

## 当前唯一真值

| 对象 | 当前值 |
|---|---|
| CLI 命令 | `tuan` |
| PyPI 包 | `tuan-cli` |
| 用户状态目录 | `~/.tuan/`（`TUAN_HOME` 可覆盖） |
| 权威仓库 | `kino-koki/Tuan-CLI` |
| 版本单一真源 | `tuan_cli/version.py::__version__` |

## 历史别名映射

| 旧名 / 旧写法 | 现名 / 现状 |
|---|---|
| `qxt` / `QXT` | `tuan`；仅代码与旧 changelog 中的历史兼容别名 |
| `qingxiaotuan` | `tuan`（同上） |
| `Qingxiaotuan-Agent-CLI` | `kino-koki/Tuan-CLI`（旧仓库名，历史归属说明见 README Identity note） |
| `Qingnai-Technology-kino-koki` | 已离线的旧 owner 名（片段 `Qingnai` 仍见于部分历史文档与设计令牌注释） |
| `~/.qingxiaotuan/` | `~/.tuan/`；**不做静默迁移**，旧目录需用户显式移动 |
| `v0.2.018` | 历史版本号残留（见 ARCHITECTURE 归档整理记录） |

## 口径边界

- 这些旧名**不是**当前命令、包名或配置目录；代码里保留的兼容别名只用于
  旧数据读取与历史测试（如标语映射、changelog 归档），不代表现行入口。
- `qxt` 已从 `[project.scripts]` 移除；若机器上仍有旧启动器指向本模块，
  `cli/__init__.py::_reject_legacy_command_name()` 会明确报错而非静默运行。
- 归档文档（`docs/CHANGELOG-archive*.md`、`docs/archive/`）与历史测试中的
  旧名按原样保留，不批量替换 —— 它们是当时状态的可追溯记录。
- 十语种 README 涉及命名与路径的表述应与本表一致；数字口径另由
  `scripts/readme_numbers.py` / `scripts/check_locales.py` 守护。

关联：README「Identity note」「Naming & paths」段、[PROVENANCE.md](../PROVENANCE.md)
的 History reconstruction 节、[NOTICE](../NOTICE) 的第三方归因记录。
