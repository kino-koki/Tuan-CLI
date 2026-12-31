# 可维护性手册

> 面向「改一行之前先知道该跑哪条门禁」的维护者。
> 硬约束见根目录 [`../NAMING_POLICY.md`](../NAMING_POLICY.md)，
> 性能口径见 [`PERFORMANCE_SCHEDULING.md`](PERFORMANCE_SCHEDULING.md)，
> 本轮结构收敛的完整执行记录见 [`../ENGINEERING_RECORD.md`](../ENGINEERING_RECORD.md)。

## 1. 目录职责（单一真源）

| 路径 | 职责 | 不该放什么 |
|---|---|---|
| 根级 | 对外入口文档、包元数据、`pyproject.toml` / 锁文件 | 散落脚本、过程稿、按轮次命名的产物 |
| `tuan_cli/` | 运行时代码；重依赖一律懒导入或 optional extra | 测试、史料文档 |
| `tests/` | 回归测试；文件名说职责，`pytest` 按 `test_*.py` 收集 | 备份副本、旧版另存 |
| `scripts/` | CI/本地门禁与一次性治理脚本 | 运行时被 import 的代码 |
| `bench/` | 可复现基准、攻击样本、结果归档 | 营销数字（数字必须能本地复现） |
| `docs/` | 现行说明、索引、生成物 | 历史逐轮记录 |
| `docs/archive/` | **唯一历史归档区**；`cua/` 收 CUA 史料 | 新增同类史料（只读保留、不新增） |
| `docs/preview/`、`wiki/`、`examples/`、`ide/` | 预览前端 / 概念百科 / 示例 / IDE 扩展 | 与运行时混淆 |
| `.github/workflows/` | CI、发布、安全基准三条 workflow | 本地实验脚本 |

`MANIFEST.in` 的 prune 把 `tests/ docs/ scripts/ bench/ ide/ wiki/ .github` 排除在发行包外：
这些目录不参与 import 链，仓库完整保留但 sdist/wheel 不含。

## 2. 门禁矩阵

| 门禁 | 命令 | 守护面 |
|---|---|---|
| 命名规范 | `python scripts/check_naming.py --check` | 零迭代名 + 新增文件闸门（CI） |
| 性能调度 | `python scripts/check_performance_scheduling.py --check` | 多线程 / GPU / RAM 设施与规范章节（CI） |
| 热路径回归 | `python scripts/check_perf_hotpath.py --check` | 15 项：判定逐位等价 / 冻结决策 / 三件套开销 / 字面量索引 / 真实载荷采样 / **guard 逐窗反证 163 万组合** / **any_of 正则逐位反证 13 万组** / **C 层改写 29705 组反证** / **候选视图 2787 载荷逐位反证** / **纯变换 13190 组 `__wrapped__` 对照** / 5 个纯函数缓存容量 / 保守规则 9 项 / 视图语义 / RAM 有界（CI） |
| 热路径微基准 | `python bench/perf_hotpath.py --json` | 本机计时、线程化实验、tracemalloc 峰值（观察值，不判红） |
| 全量载荷等价 | `python bench/perf_hotpath.py --deep --baseline <优化前>` | 2497+290 条真实载荷的完整 score 判定逐位对比（可选深度验证，约 77s，不进 CI） |
| 文档清单 | `python scripts/check_doc_inventory.py --check` | `docs/` 每份 `.md` 零遗漏、零失效链接、`DOC_INVENTORY.md` 零漂移 |
| 文档对齐 | `python scripts/check_doc_alignment.py` | 全量 MD ↔ 代码真值（历史文档不判红但要求时点声明） |
| README 数字 | `python scripts/readme_numbers.py --check` | 版本 / provider / 模型 / 子命令 / 语种生成块 |
| 声明校验 | `python scripts/verify_doc_numbers.py` | 文档数字聚合口径 |
| 十语种 | `python scripts/check_locales.py` | locale key 集合零漂移 |
| API 契约 | `python scripts/api_contract.py --check` | 冻结契约面删除/改签名直接判红 |
| 版本政策 | `python scripts/check_version_policy.py` | 两处版本号一致、禁止回退 |
| `shell=True` | `python scripts/check_shell_true.py` | 白名单外调用点直接 fail |
| engine 同步 | `python scripts/sync_engine.py --check` | engine bundle 与根 `tuan_cli` 同源 |
| 类型 / 正确性 | `python -m mypy tuan_cli` / `ruff check tuan_cli` | mypy 全量 + ruff F821 硬卡 |
| 安全基准 | `python -m tuan_cli safe bench` | 10k / 5k / 2,497 三面数值不回归 |
| 冷启动 | `python scripts/bench_cold_start.py` | 导入链防退化 |

CI 由 `.github/workflows/ci.yml`（Python 3.11/3.12/3.13 + Windows portable 子集）、
`security-ci.yml`（依赖 CVE / 许可证 SBOM / bandit / hardening / 安全基准）、
`publish.yml`（发行）三条组成。改 `.github/workflows/` 需要带 `workflow` scope 的凭证，
否则推送会被拒。

## 3. 新增文件流程（照做即可不判红）

1. **起名**：先读 `NAMING_POLICY.md`；名字说职责，不带 `vNN` / `roundN` / `rN`；
   领域语义数字需能说清理由，并进 `scripts/check_naming.py` 的精确豁免清单。
2. **归位**：按第 1 节目录职责落盘，不放根目录、不新建并行版本目录。
3. **补索引**：新增 `docs/*.md` 必须在 `docs/README.md` 里有 Markdown 链接；
   根级对外文档同步进 `scripts/check_doc_inventory.py` 的 `ROOT_ENTRY_DOCS`。
4. **重生成清单**：`python scripts/check_doc_inventory.py --emit`
   （生成 `docs/DOC_INVENTORY.md`，禁止手改）。
5. **跑门禁**：至少 `check_naming`、`check_doc_inventory`、`check_performance_scheduling`、
   `readme_numbers --check`、`api_contract --check`；涉及代码再跑 mypy / ruff / pytest。
6. **登记**：`CHANGELOG.md` 的 `[Unreleased]` 写一条人在读得懂的变更说明。
7. **本地 commit**：署名恒为 `kino-koki`；不改写历史。

## 4. 文档维护口径

- 数字块：README 的「Verified numbers」由 `readme_numbers.py --emit` 生成，手改会被 CI 判红；
- 生成物清单：`DOC_INVENTORY.md`、`DOC_ALIGNMENT.md`、`public-posture.md`、
  `shell_true_whitelist.md`、`subprocess_guard.md`、`capability_wiring.md`
  一律由对应脚本 `--emit` / `--doc` 生成；
- 史料：`docs/archive/`、`CHANGELOG-archive*`、`parity/` 等按当时状态读，
  `check_doc_alignment.py` 的 `HISTORICAL` 前缀决定哪些文档不参与数字断言；
  新增史料要求带时点声明；
- 十语种 README 是入口文档，任一语种不得单独漂移。

## 5. 性能与资源维护

- 调度契约、`MAX_PARALLEL_WORKERS`、`_MAX_WORKERS`、provider 顺序、
  `MemoryPolicy`、`memory_info`、`soft_empty_cache` 的漂移由
  `check_performance_scheduling.py` 判红；
- 核心依赖不得新增重型运行时（`torch` / `onnxruntime` / `numpy` / `cryptography`
  一律 extra + 懒导入）；
- 测试并行用 `pytest -n auto`，worker 数按可用内存 / 单 worker 峰值 RSS 反算，
  详见 `PERFORMANCE_SCHEDULING.md` 第 4.4 节。

## 6. 门禁失败速查

| 现象 | 常见原因 |
|---|---|
| `索引遗漏` | 新增 `docs/*.md` 没在 `docs/README.md` 里加链接 |
| `清单漂移` | 忘了 `--emit` 重生成 `DOC_INVENTORY.md` |
| `失效链接` | 文档被移动/改名但索引链接没同步 |
| `全仓违规` / `新增违规` | 文件名带轮次号；本地编号漏进了暂存区 |
| `性能调度 FAIL` | 并发设施/懒导入被删，或规范章节标题被改 |
| 推送被拒 workflow | 凭证缺 `workflow` scope |

## 7. 推送闸门与署名

本地开发、反复试错、临时编号文件一律留在本地工作区；
**只有明确说出「推 / 推送 / push」才配置 remote 并推送**，本地 commit 不算推送。
推送前跑 `check_naming.py --check`，每次只推已有的最好那份，不推过程稿。
git 署名恒为 `kino-koki`，token 一次性注入、不落盘。
