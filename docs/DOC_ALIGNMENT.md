# 文档 ↔ 代码 对齐报告

> 由 `python scripts/check_doc_alignment.py --emit` 生成；`--json` 输出机器可读结果。
> 真值现场从代码与 `bench/api-contract.json` 读取，历史/过程文档只登记不判红。

## 现场真值

| 指标 | 值 | 来源 |
|---|---|---|
| `version` | 0.5.6 | `tuan_cli/version.py` |
| `package` | tuan-cli | `pyproject.toml` |
| `providers` | 63 | `provider_catalog.ALL_PROVIDERS` |
| `models` | 1587 | `provider_catalog.MODEL_LISTS` |
| `subcommands` | 99 | `cli.parser.build_parser()` |
| `subcommands_total` | 493 | `build_parser() 含嵌套` |
| `slash` | 101 | `cmd_slash.SLASH_COMMAND_NAMES` |
| `languages` | 10 | `i18n.LANGUAGES` |
| `endpoints` | 124 | `bench/api-contract.json web_api` |
| `contract_faces` | 9 | `api-contract.json faces` |
| `contract_items` | 724 | `api-contract.json 条目合计` |
| `cli_surface` | 202 | `faces.cli_surface` |
| `tool_protocol` | 282 | `faces.tool_protocol` |
| `py_files` | 1275 | `tuan_cli/**/*.py` |
| `py_lines` | 380068 | `目录现场统计` |
| `test_files` | 805 | `tests/test_*.py` |

## 校验覆盖

- 文档性 MD：212 份（排除 `tuan_cli/resources/` 等数据文件）
- 数量断言核对：103 条
- 现行文档漂移：**0**
- 历史/过程文档登记项：33（不判红，仅要求带时点声明）

## 现行文档漂移

全部一致。
