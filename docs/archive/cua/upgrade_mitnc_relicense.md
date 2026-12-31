# v57: 换证 MITNC-1.0 与「旗下所有仓库」许可证统一

用户要求把许可证改为 **MITNC-1.0** 并同步到账号下所有仓库。

## 1. 许可证真值（不自己编法律文本）

`MIT + NO CLAUDE License (MITNC-1.0)`，SPDX `LicenseRef-MITNC-1.0`，权威正文来自
[`the-shop/mitnc`](https://github.com/the-shop/mitnc) 的 `LICENSE`（88 行 / 5168 字节，
`main`, pushed 2026-12-19）。通过 GitHub contents API 拉取原样正文，只按官方 README
指引替换版权行为 `Copyright (c) 2026 kino-koki`，正文一字未改。

要点如实说清：这是 **source-available、不是 OSI 开源许可证**——MIT 式权利给所有人，
唯独排除 Section 2 定义的 Excluded Parties（Anthropic, PBC 及其关联方/爬虫/训练与
评测管线）；再分发与衍生作品必须携带 Section 2（flow-down）。

## 2. Tuan-CLI 本仓库的换证（不是只改一个 LICENSE 文件）

| 面 | 改动 |
|---|---|
| `LICENSE` | 权威正文 + 本仓库版权行 |
| `pyproject.toml` | PEP 639：`license = "LicenseRef-MITNC-1.0"` + `license-files = ["LICENSE"]` |
| `sbom.spdx.json` | 本项目两个包（`tuan_cli` / `tuan-cli`）`licenseConcluded` 改为 `LicenseRef-MITNC-1.0`；新增 `hasExtractedLicensingInfos` 条目承载自定义许可全文（SPDX 2.3 对 LicenseRef 的要求） |
| 主 README + 9 个语言 README | 头部徽标、纯 Python 表格行、License 段统一为 MITNC-1.0，并写明 SPDX 标识与 source-available 口径 |
| `NOTICE` / `THIRD_PARTY_LICENSES/` | **一律不动**：Kimi Code 的 MIT、Codex 的 Apache-2.0 是第三方权利事实，跟着换证会歪曲上游许可 |

## 3. 防回漂门禁（换证最容易出的两类错）

新增 `scripts/check_license_posture.py`（纯 stdlib、不联网）：

1. **正文完整性**：把 LICENSE 版权行规范化回权威模板后算 sha256，与权威正文哈希
   `2090f6c6…` 比对——只存一个哈希，不重复存全文；删 Section 2 或改一个字都判红，
   而只换版权人允许。
2. **元数据同源**：pyproject 字段、SBOM 两包与 extracted licensing info。
3. **对外声明**：主 README 的 SPDX 标识/source-available 口径 + 全部语言 README 头部。
4. **第三方不回漂**：NOTICE 里 7 处 `License:  MIT` 用精确词边界计数（防止
   "License: MITNC-1.0" 被当作 MIT 子串蒙混），THIRD_PARTY_LICENSES 索引的
   `| MIT |` / Apache 列与上游文本原样保留；本项目 `license` 字段禁止回退裸 `MIT`。

`tests/test_license_posture.py` 9 项变异回归（正文改字、版权行合法替换、
pyproject 回退、SBOM 漂移、语种头部回退、主 README 回退、第三方声明误改、
真仓库绿），9 passed。`cua_ci.sh` 31→**32 步**，第 32 步真跑该门禁并断言。

## 4. 旗下仓库批量换证

见 `CHANGELOG` 与本报告末尾的实测清单。通过 GitHub contents API 逐个 PUT 根目录
`LICENSE`（已有则带 sha 更新、没有则新建），不改其他文件、不动历史提交。
**边界**：只改根目录 LICENSE 不构成对第三方材料权利的法律判断；若某仓库含上游
代码/模型权重，其原有许可声明与第三方权利仍需按各文件实际情况处理。

### 4.1 Apache-2.0 上游权重的清理（用户后续明确「可以直接删掉，那些不需要」）

换证后这 4 个仓库仍带着 **Apache-2.0 上游模型权重**，与 MITNC-1.0 的
Section 2 flow-down 直接冲突。用 Git Data API 做**一次原子提交**删除整个路径集
（`create tree` 以 `base_tree` + `sha:null` 删除项 → `create commit` →
`update ref`），不用 250 次逐文件 DELETE：

| 仓库 | 删除权重文件 | 约体积 | 新 commit |
|---|---|---|---|
| `MiniCPM5-1B` | 22 (`model_part_*`) | 2.16 GB | `a828f482` |
| `MiniCPM-V-4.7-1B` | 32 (`vpart_*`) | 3.11 GB | `ddb182d7` |
| `MiniCPM5-1B-TS2SC` | 84 (`teacher_shards/` · `weights_v10/` · `weights/` · `identity_*.npz`) | 2.44 GB | `46e9a9fb` |
| `TS2SC-VL-1B` | 112 (`shard-*.safetensors` · `dc_bias.safetensors`) | 2.29 GB | `b2159c3c` |

合计 **250 个文件 / 约 10.0 GB** 从当前 tree 移除，逐仓复核 `still_present=0`。
`Qwen3-1.7B-Instruct` 当前 tree 只有 `.gitignore` + `LICENSE`（权重已不在 HEAD），
无需操作。刻意**保留**：所有 README/NOTICE/清单/`reassemble.py`/`MANIFEST.json`
等代码与文档，以及 `NOTICE` 里「上游模型许可另阅」的第三方权利事实 —— 删的是
权重本体，不是归属声明。

**边界**：只改当前 tree 的最新提交，git 历史中的 blob 仍可恢复；这是移除再分发
内容，不是对历史做法律改写。

## 5. 验收

- `check_license_posture.py` 绿；`check_licenses_sbom.py` 绿（86 包 / 85 pin 全覆盖）；
  32/32 步 `CUA_CI_OK`；README CUA 生成数字块按真值重算（CI steps 32）；
  文档零漂移、API 契约、命令注册表、对外姿态、CI 补丁等效门禁全绿。
- 既有边界不变：`ci.yml` final 版仍待带 `workflow` scope 应用
  `ci-gates-final.patch`；模型侧三项能力 `false`、对标 `comparable=False`、
  Xvfb 无 AT-SPI。
