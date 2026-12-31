# 工程执行档案

> 本文件是 `Tuan-CLI` 本地结构治理的**完整工程执行档案**：目标、基线、逐项执行、
> 门禁证据、变更清单与诚实边界。不是设计提案，不是营销文档。
> 配套：[`NAMING_POLICY.md`](NAMING_POLICY.md) ·
> [`docs/NAMING_MIGRATION.md`](docs/NAMING_MIGRATION.md) ·
> [`docs/MAINTENANCE.md`](docs/MAINTENANCE.md) ·
> [`docs/PERFORMANCE_SCHEDULING.md`](docs/PERFORMANCE_SCHEDULING.md)。

## 0. 档案属性

| 项 | 值 |
|---|---|
| 执行范围 | 本地工作区 `/data/workspace/Tuan-CLI`（完整 clone 后断开远端） |
| 基准提交 | `d5f1c9f8`（`feat(icons): 纯色 Web Workbench SVG + 跨平台独立动态终端渲染`） |
| 执行日期 | 2026-12-31（Asia/Shanghai） |
| git 署名 | `kino-koki` / `281671685+kino-koki@users.noreply.github.com`（全局 + 仓库级双层） |
| 云端状态 | 无 remote、无 fetch/pull/push；**未推送**，等待明确推送指令 |
| 历史政策 | 不改写历史（无 amend / rebase 改写既有提交）；全部为新增本地变更 |
| 迭代政策 | 所有迭代在本地进行；过程脚本留在工作区外，不进仓库 |

## 1. 目标与硬约束

用户下达的四项任务，逐项对应本档案章节：

1. 优化结构 → 第 4 节；
2. 治理「字母+数字」明显工程化迭代文件名 → 第 3 节；
3. 写成完整严格工程执行档案 → 本文件；
4. 完善可维护性 + 性能需求调度（深度优化算法支持多线程与 GPU 加速、
   深度优化 RAM 需求）→ 第 5、6 节。

会话级硬约束（全程未破）：git 署名恒为 `kino-koki`；不改写历史；
token 不落盘；本地迭代、让你推再推；推送只留一份；名字说职责不说轮次。

## 2. 基线盘点（执行前现场读数）

| 面 | 基线值 |
|---|---|
| 提交数 / tracked 文件 | 838 / 3431 |
| 工作树体积 | 48M（不含 `.git`） |
| 叙述性文档 | 208 份（旧 `DOC_INVENTORY.md` 口径，且已漂移） |
| `docs/` 顶层文件 | 80 个（含 33 个带 `Vxx` 的 CUA 史料、14 个无编号 CUA 史料） |
| `tests/` 文件 | 807 个 |
| `scripts/` 文件 | 95 个（含 3 个 `_fix_silent_except_r*` 一次性脚本） |
| 命名命中 | **147** 处明显的「字母+数字」迭代名（自写启发式全量扫描） |
| 命中分布 | `tests` 102、`docs` 33、`scripts` 5、`tuan_cli/resources` 5、`bench` 1、根级 1 |
| CI | 3 条 workflow；`ci.yml` 3.11/3.12/3.13 + Windows portable 子集 |
| 既有基线漂移 | `check_doc_inventory --check` 已红：7 份文档未索引、8 份清单漂移；`shell-true` 1 处未授权假红 |

**性能设施基线**（第 6 节的依据，非本轮新增）：4 处 `ThreadPoolExecutor`
（`MAX_PARALLEL_WORKERS = 4`、`_MAX_WORKERS = 2`、`max_concurrency`、`_max_workers`）、
`pytest-xdist` 并行调度、`CUDAExecutionProvider` / `default_device()` /
`memory_info()` / `soft_empty_cache()`（全部懒导入）、`MemoryPolicy`、
核心依赖仅 3 项。

## 3. 命名收敛（第 2 项任务）

### 3.1 判断口径

沿用 SimplCore 口径并写入 `NAMING_POLICY.md`：**出现递增序号、去掉序号后仍指向
同一职责**即违规；版本号、参数量、样本量、流程阶段、日期/Gap-id 属领域语义或
史料标识，不在其列。

### 3.2 处置结果

| 处置 | 数量 | 说明 |
|---|---:|---|
| 语义化改名 | 138 | 名字取自 docstring / 用途描述里的职责词（如 `test_round11_regressions.py` → `test_regressions_retry_policy.py`） |
| 工作树移除 | 3 | `_fix_silent_except_r3/r4/r5.py` 一次性修复脚本，git 历史可完整取回 |
| 精确豁免 | 6 | `bench/safety_bench_10k.py`（样本量语义）+ 5 个技能资源 `phase-N-*.md`（流程阶段、上游约定） |
| 合计 | 147 | 逐条记录见 `docs/NAMING_MIGRATION.md`（147 行映射表） |

分布收敛：`tests/` 102 → 0、`docs/` 33 → 0、`scripts/` 5 → 0（3 移除 2 语义化）、
根级 1 → 0（`bench_v2.py` → `bench/cua_harness.py`）、`bench/` 与资源目录 6 项按口径豁免。

### 3.3 引用同步

一次性遍历全仓 3430 个文本文件，按「长路径 → 索引链接 → 裸 basename」优先级替换，
命中并改写 **36 个文件**（含 `.github/workflows/ci.yml`、`scripts/check_execution_gate.py`
里 20 个硬编码测试路径、`docs/README.md` 索引、`README.md`、`SECURITY.md`、
`CHANGELOG.md` 等）；二次归档再同步 4 个文件。
**收敛后全仓旧名路径/链接引用残留：0 文件、0 处**；旧名只在三份收敛档案中作为史料
元信息刻意保留（映射表 141 处、规范 4 处、本档案 4 处），不参与路径扫描。

### 3.4 历史轮次号的归属

轮次号从「文件名」移到「档案元信息」：`docs/NAMING_MIGRATION.md` 保留全部旧名与
命名依据；现行资产名只说职责。`docs/archive/cua/` 内的史料**只读保留、不改写正文、
不新增同类**；撤销按 `CHANGELOG.md` 登记，不靠新建文件表达。

## 4. 结构优化（第 1 项任务）

| 动作 | 结果 |
|---|---|
| 唯一归档区 | 33 份带编号 CUA 史料（语义化后）+ 14 份无编号 CUA 史料 → `docs/archive/cua/`（47 份）；新增 `docs/archive/cua/README.md` 说明纪律 |
| 根级瘦身 | 散落基准脚本 `bench_v2.py` → `bench/cua_harness.py`；`scripts/verify_phase11.py` → `scripts/verify_anim_nodes.py`；`scripts/cua_v54_branch_memory_drill.py` → `scripts/cua_branch_memory_drill.py` |
| 一次性脚本 | 3 个「只差一个数字」的修复脚本从工作树移除，不留在仓库 |
| 索引与清单 | `docs/README.md` 补 7 份此前未索引文档 + 5 份新文档 + 归档区说明；`scripts/check_doc_inventory.py` 的 `ROOT_ENTRY_DOCS` 加入 2 份根级文档；`DOC_INVENTORY.md` 由 `--emit` 重生成 |
| 门禁修复 | `scripts/check_shell_true.py` 白名单补 1 条 `COMMENT` 类条目（`tools/mcp/sandbox.py` 注释假红），`--doc` 公开说明同源 |
| CI | `ci.yml` 新增 3 道前置闸门：命名规范、性能调度、文档清单 |

`docs/` 顶层从 80 个文件降到 66 个，史料集中于单一归档区；目录职责表见
`docs/MAINTENANCE.md` 第 1 节。

## 5. 可维护性设施（第 4 项任务前半）

新增 `docs/MAINTENANCE.md`，把「改一行之前该跑哪条门禁」写成固定流程：

- **目录职责单一真源** + `MANIFEST.in` prune 口径；
- **门禁矩阵** 14 条，逐条给出命令与守护面；
- **新增文件七步流程**：起名 → 归位 → 补索引 → 重生成清单 → 跑门禁 →
  CHANGELOG 登记 → 本地 commit（署名 `kino-koki`）；
- **文档维护口径**：生成物清单、史料 `HISTORICAL` 前缀、十语种 locale；
- **门禁失败速查表** 与推送闸门。

新增 `scripts/check_naming.py`：**全仓硬扫描（基线 0 命中）+ 新增文件闸门**
（已暂存新增 + 未跟踪文件命中迭代名一律判红），`EXEMPT` 为 6 条精确路径清单，
只豁免既有资产、不豁免新增文件；`--json` 供机器读取。

新增 `scripts/check_performance_scheduling.py`：13 项静态检查，守护 4 处并发后端、
GPU/显存设施、`MemoryPolicy`、xdist 调度、核心依赖不增重、规范章节齐备。

`CONTRIBUTING.md` 补「工程纪律（提交前必读）」章节；`CHANGELOG.md` 的
`[Unreleased]` 登记本次全部变更。

## 6. 性能需求与调度（第 4 项任务后半）

新增 `docs/PERFORMANCE_SCHEDULING.md`，确立**需求 + 调度契约 + 验收口径**：

- **负载分层**：I/O 密集（线程池 / P95 延迟）、计算密集（GPU → CPU 向量化 → 串行 / 吞吐）、
  内存受限（峰值 RSS / 显存 / OOM 率）；
- **多线程**：`min(任务数, MAX_PARALLEL_WORKERS)` 上限、只并发连续只读工具、
  禁止 CPU-bound 进线程池（GIL）、异常统一收口、并行结果显式排序/按键聚合；
- **GPU 加速**：固定后端选择链「GPU 显式启用 → CPU 向量化 → CPU 串行」，单向降级、
  每次降级留审计事件；`available_providers()` 现场判定，懒导入，
  启用前 `memory_info(full=True)` 读 `cuda_free`，结束 `soft_empty_cache()`；
  四种失败分别可解释；GPU/CPU 对偶误差超出声明阈值即降级；
- **RAM 深度优化**：进程基线 / 单任务 / 缓存 / 显存四层预算；
  惰性加载 → 分块与流式 → 缓存有界（键含全部影响判据的输入，防安全判定被污染）→
  释放与回收 → 并行度按 `floor(可用内存 / 单 worker 峰值 RSS)` 反算 →
  OOM 降级顺序「降批 → 降 worker → 关 GPU → 回串行」，每步留审计；
- **深度优化算法清单**：安全模式匹配 / 归一化缓存、流式 HTTP/SSE、只读工具批、
  本地 ONNX 推理、媒体容器与画布、测试套件调度，逐项写明并行适用性、RAM 约束、验收命令；
- **红线**：优化不得把危险命令判为 benign、不得跳过审批、不得让 `/undo` 账本缺项，
  性能回归不得靠放宽安全门禁修绿；
- **验收命令**：`check_performance_scheduling --check`、`tuan safe bench`、
  `bench_cold_start.py`、`pytest -n auto -q` 等。

静态守护：13/13 项通过（见第 7 节）。

## 7. 验证证据

以下为收敛完成后，在本地一次性跑出的门禁结果（命令可复现，退出码如实记录）：

| 门禁 | 命令 | 退出码 | 关键读数 |
|---|---|---:|---|
| naming | `python scripts/check_naming.py --check` | 0 | 命名门禁: 全仓命中 0 · 新增文件检查 8 · 精确豁免 6；PASS: 零迭代名、零新增违规。 |
| perf-scheduling | `python scripts/check_performance_scheduling.py --check` | 0 | 性能调度门禁: 13/13 项通过；PASS: 多线程 / GPU / RAM 设施与规范章节齐备，核心依赖未增重。 |
| doc-inventory | `python scripts/check_doc_inventory.py --check` | 0 | 文档清单: 221 份 · docs/ md 142 份 · 索引链接 168 个；OK: 全仓文档零漂移 (索引零遗漏 / 链接零失效 / 清单一致) |
| doc-alignment | `python scripts/check_doc_alignment.py` | 0 | OK: 全量 MD ↔ 代码真值零漂移（史料按 HISTORICAL 前缀按当时状态读，不判红） |
| readme-numbers | `python scripts/readme_numbers.py --check` | 0 | OK: README 数字块与代码真值一致 (v0.5.6 / 63 providers / 99 core subcommands / 10 languages) |
| verify-doc-numbers | `python scripts/verify_doc_numbers.py` | 0 | 真值: 供应商 63 家, 模型条目 1587 条, 子命令 99 个 (含嵌套共 493), 扫描到 51 条断言；基准真值 (bench/security-bench.json): 绕过矩阵 2497 条, 对抗误杀 |
| locales | `python scripts/check_locales.py` | 0 | OK: 10 个 locale / 每个 227 个 key / 零缺失、零空值、零占位符漂移 |
| api-contract | `python scripts/api_contract.py --check` | 0 | 基线: bench/api-contract.json | schema v1 | API v1；未变条目: 724 | 新增: 0 | 按弃用窗口移除: 0 | 弃用登记: 0 条；[green]契约门禁通过[/gre |
| version-policy | `python scripts/check_version_policy.py` | 0 | 基线版本 : 0.5.6；[OK] 版本政策合规 |
| shell-true | `python scripts/check_shell_true.py` | 0 | shell=True gate: scanned 41 hit(s), authorized 41, unauthorized 0, unused whitelist 0 |
| engine-sync | `python scripts/sync_engine.py --check` | 0 | engine bundle N/A: Tuan-App/engine/ not present in this repo; skip drift check (set TUAN_ENGINE_STRICT=1 in th |
| syntax-ast | `纯内存 ast.parse（utf-8-sig）` | 0 | 2217 个 .py，语法错误 0 |

**通过 12/12**（11 道门禁 + 全量语法检查）；`docs/DOC_INVENTORY.md` 由 `--emit` 重生成，索引与现场零漂移。

补充证据：全仓旧名路径/链接残留 **0 文件 / 0 处**（史料元信息除外）；命名门禁检查新增文件 8 个（全部合规）；性能调度 13/13 项通过；十语种 227 key 零漂移；`shell=True` 41 命中 / 41 授权 / 0 未授权。

## 8. 变更清单

| 类别 | 数量 |
|---|---:|
| `??` | 8 |
| `D` | 3 |
| `M` | 30 |
| `R` | 142 |
| `RM` | 10 |

合计 **193** 条 git 状态记录（含 138 次语义化重命名、14 次史料归档、3 次移除、8 个新增交付文件、门禁与索引同步修改）。

新增交付文件（语义名，无轮次号）：

```
NAMING_POLICY.md
ENGINEERING_RECORD.md
docs/NAMING_MIGRATION.md
docs/MAINTENANCE.md
docs/PERFORMANCE_SCHEDULING.md
docs/archive/cua/README.md
scripts/check_naming.py
scripts/check_performance_scheduling.py
```

生成物：`docs/DOC_INVENTORY.md`（`--emit`）、`docs/shell_true_whitelist.md`（`--doc`）同源更新。

## 9. 诚实边界与未执行项

- 本轮**未推送**云端：无 remote、无 fetch/pull/push，云端版本不参与本轮开发；
- **未做 GPU 真机计时、RSS 曲线采集、xdist 加速比实测**：当前沙盒无
  torch / onnxruntime / CUDA / pytest-xdist；性能文档是需求与调度契约，
  表内 ~19min→~4min、2.65s→0.33s 属项目既有历史记录，不作为本轮声明；
- **未跑 pytest 全套**：本地环境缺 pytest 及 `rich` 等 dev 依赖（后补装 `rich`），
  全量测试仍需 CI 或装齐 `.[dev,mcp]` 后执行；本轮以静态门禁 + 语法检查 +
  引用零残留为验证面；
- `compileall` 因沙盒文件系统写 `.pyc` 极慢而中止，改用纯内存 `ast.parse`
  全量语法检查（见第 7 节），两者等价覆盖语法错误面；
- 13 个测试文件带 UTF-8 BOM（基线既有），`ast.parse` 需用 `utf-8-sig` 剥离，
  未改动这些文件以免无谓 churn；
- 门禁脚本内的诊断键名（如 `v87_tests`）是内部标识、不是产物文件名，按规范仅约束
  交付文件名，未做重命名；
- 史料文档正文逐字保留，仅改文件名与路径；索引与清单为人工维护入口，门禁保证零漂移。

## 10. 推送闸门与后续动作

当前状态：本地工作区已就绪，**等明确说出「推 / 推送 / push」才执行**。

推送前必做（届时按 `docs/MAINTENANCE.md` 第 3 节复跑）：

1. `python scripts/check_naming.py --check`（零迭代名、零新增违规）；
2. `python scripts/check_performance_scheduling.py --check`；
3. `python scripts/check_doc_inventory.py --check`（索引零遗漏、清单零漂移）；
4. 其余 CI 门禁（readme numbers / API 契约 / 版本政策 / locales / shell-true / mypy / ruff /
   pytest，装齐 dev 依赖后）；
5. 一次性注入 remote（token 不落盘）→ 按 `kino-koki` 署名提交 → 推送 →
   回传结果，随后吊销凭证。

每次推送只推已有的最好那份，不推中间态、不推过程稿。

## 11. 续篇 · 深度性能优化（基于 `d8edba25`，仍为本地执行 / 未推送）

用户要求「继续深入优化性能」。本轮不再写规范，而是改**运行时热路径代码**
并用纯 stdlib 微基准与回归门禁给出可复现证据。

### 11.1 定位到的真实热点

`SafetyEngine.score()` 是每条 shell 命令安全评分的必经入口：
- 对 513 条 CRITICAL 模式最多扫 4 份文本（原始 / 归一化 / 变量展开 /
  展开后归一化），每条模式都做一次抑制判定 + 编译缓存查表；
- 末段 `if not critical and is_benign_dev_command(text)` 与开头重复调用
  同一纯函数，而该函数内部又跑一遍全量模式库；
- `_match_any` 把抑制判定/编译查表放在「每窗 × 每模式」最内层，
  长命令滑窗时重复 8 遍；
- `_expand_var_defs` 每轮对变量名重新拼接正则。

### 11.2 四项落地优化

| 文件 | 改动 |
|---|---|
| `tuan_cli/ext/safety_score.py` | 新增 `_match_patterns_multi`（模式外层/文本内层，分组回填）；`score()` 批量化并复用 `benign`；新增有界 `_var_ref_pattern` 缓存 |
| `tuan_cli/ext/safety_redline.py` | `_match_any` 单次调用内预筛有效编译模式，不做跨调用缓存（抑制状态可动态变化） |
| `bench/perf_hotpath.py` | 微基准：等价性、计时分解、线程化实验、tracemalloc 峰值、缓存快照 |
| `scripts/check_perf_hotpath.py` | 确定性回归门禁（等价 / 冻结决策 / 开销下降 / RAM 有界） |
| `.github/workflows/ci.yml` | 接入 `Gate - perf hotpath` |

红线未破：`reasons` 的 label 顺序与重复度不变；不做必需字面量预筛之类
可能漏判的"优化"；所有加速路径不引入新依赖、不改缺省判定。

### 11.3 本机实测（3 次独立运行取中位数）

| 读数 | 值 |
|---|---|
| 加速比 | **1.249×**（范围 1.054–1.311） |
| 等价性 | 批量 216 组 / `_match_any` 84 组 / score vs 优化前 36 组，全 PASS |
| 抑制判定调用 | 628 vs 参考 2512（降 4.0×） |
| 线程化实验 | 4 workers 比串行慢 1.116×（GIL-bound），结果逐位一致 |
| RAM 峰值分配 | 23.5 KB（tracemalloc，18 条命令；非进程 RSS） |
| 缓存 | 归一化 4096/21、变量引用 256/3、模式编译 622 条，全部有界 |

**多线程 / GPU / RAM 三条需求的实测结论**：该 CPU-bound 正则热点线程化反而退化，
故不接线（既有 4 处线程池都在 I/O 面，位置正确）；安全评分无张量算子、
GPU 无适用面，不为"支持 GPU"造假接线；新增缓存全部有界并由门禁守护容量。
完整口径见 `docs/PERFORMANCE_SCHEDULING.md` 第 6.1 节。

### 11.4 诚实边界

- 沙盒无 torch / onnxruntime / CUDA / pytest-xdist / pytest 全套依赖，
  本轮**未做 GPU 真机计时、进程 RSS 曲线、pytest 全量回归**；
- 加速比等数字仅描述本机本次运行（Python 3.12.12 / Linux x86_64 容器），
  抖动主要来自超长滑窗命令，故不设 CI 绝对耗时红线；
- `--baseline` 用的优化前快照是 `/data/workspace` 下的本地过程产物，
  **不进仓库**；等价性由门禁内置逐位参考实现独立守护；
- 门禁全部确定性断言：等价性、冻结决策、结构性调用次数、缓存容量。

## 12. 续篇二 · 稳态热点深挖（基于 `d1974763`，仍未推送）

用户再次「继续」。上一轮把 Python 层查表从 4 遍压到 1 遍，但**没减少正则搜索次数**。
本轮用预热后的 cProfile 定位稳态分布，直接降搜索次数。

### 12.1 稳态证据

预热后 50 次评分 / 0.654s：`re.Pattern.search` **115745 次、0.340s（52% 内部时间）**，
其余为 `dict.get` 78005、`_label_suppressed` 77905、`_compiled` 49380 + 28525。
结论：查表已是次要项，正则搜索本身才是剩余大头。

### 12.2 两项语义等价变换

| 优化 | 做法 |
|---|---|
| 保守必需字面量预筛 | 新模块 `tuan_cli/ext/safety_literal_index.py`：从 `re._parser` 顶层 AND 序列提取「任何匹配必然包含的连续 ASCII 字面量」，取最长一个；文本 `lower()` 一次 + 单次 `str in` 即可安全跳过正则。跳过一切不确定 op、非 ASCII、解析失败 → 空 key 必跑正则。有界 `lru_cache(2048)` |
| 重复文本命中缓存 | `_match_patterns_multi` 按 `dict.fromkeys(texts)` 去重，只算一次并复制 label 列表；分组顺序与重复度不变 |

接入点：`_match_any`（逐窗）与 `_match_patterns_multi`（模式外层/文本内层）。
覆盖率 **553/622（88.9%）**；滑窗安全性由 512 窗 / 256 步长 / 最长必需串 55 字符保证。

### 12.3 等价性证据（本轮最强）

- `python bench/perf_hotpath.py --deep --baseline <优化前>`：**2796 条真实载荷**
  （2497 绕过矩阵 + 290 红队 + 9 良性），完整 `score()` 返回字典**逐位一致**，
  76.93 s；含 1 条既有 fail-closed 异常（`bad escape \u`）两边一致。
- `scripts/check_perf_hotpath.py --check` 扩到 7 项：批量 216 组、`_match_any` 84 组、
  冻结决策 10 条、**真实绕过载荷采样 160 条 × 1280 组零漏判**、结构开销、
  字面量索引覆盖率/退化性、缓存有界。
- `check_performance_scheduling` 扩到 **24 项**，守护新模块与接线。

**发现的既有行为（未改）**：某载荷触发 `_expand_var_defs` 的
`re.error: bad escape \u`；优化前基线同样抛，IPC `handle()` catch 成 `ok=False`
（fail-closed）。不擅自改判定语义，只在等价验证中断言两边异常类型与消息一致。

### 12.4 本机实测（3 次独立运行取中位数）

| 读数 | 上一轮 | 本轮 |
|---|---|---|
| 加速比 vs 最初基线 | 1.249× | **2.141×**（2.081–2.188） |
| 最慢命令 | ~50–70 ms | **25.95 ms** |
| RAM 峰值分配 | 23.5 KB | **61.5 KB** |
| 线程化 4 workers | 慢 1.116× | 慢 1.054× |

RAM 增加是有界小常数（622 条短字面量索引 + 文本 lowercase 副本）换搜索次数下降，
符合第 4.4 节缓存层约束；多线程 / GPU 结论不变（GIL-bound 不接线、评分无张量面）。

### 12.5 诚实边界

同第 11.4 节；另：`--deep` 与 `--baseline` 都是本地可选深度验证，
基线快照不进仓库，CI 只跑 6.7s 的快门禁（含 160 条真实载荷采样）。

## 13. 续篇三 · 再次迭代：静态编译视图（基于 `3ba3d9ad`，仍未推送）

用户「迭代」。第 12 节已把正则搜索降到 14670 次（语义所需下限），本轮转向
**稳态里仍在逐调用重算的三件套**：`_label_suppressed` 77905、`_compiled`
77905（redline / score 两份字典）、`required_literal` / 生成式 49470。

### 13.1 落地

新模块 `tuan_cli/ext/safety_pattern_view.py`（语义名，无迭代编号）：

- `compiled_pattern`：全仓**唯一**的有界编译缓存（2048 + Lock）；两处
  `_compiled` 改为转发，`_PATTERN_CACHE` 保留别名，合并掉一整份 622 条
  Pattern 对象。
- `compiled_view(fp)`：按模式库内容指纹缓存 `(compiled, key, label)` 三元组，
  保持库内顺序，上限 32。
- `suppression_snapshot()`：**每次现取**抑制关键字（读内存 set），因此
  `suppress()` / `release()` / `reset_cache()` 动态性完整保留；读取异常 →
  空快照 → 全部模式生效（fail-closed）。
- `suppressed_label_set` / `active_view`：按 (指纹, 快照, 硬红线 label 集)
  缓存有效三元组，上限 64 / 64；复刻 `is_suppressed` 逐字规则并排除硬红线
  label（P1-18 口径）。
- 两处热路径把 `can_skip` 判据内联，再省 89625 次函数帧；`can_skip` 保留
  作语义封装与门禁断言。

### 13.2 结构性证据

| 读数 | 第 12 节后 | 本轮 |
|---|---|---|
| 函数调用总数 | 575411 | **245296（-57%）** |
| cProfile 总耗时 | 0.531 s | **0.299 s（-44%）** |
| 三件套调用（稳态） | 5024（参考路径） | **0（视图命中）** |
| `re.Pattern.search` | 14670 | 14670（语义必需，不减） |
| 加速比 vs 最初基线（3 次中位数） | 2.141× | **2.18×**（1.96–2.331） |
| 每命令 / 最慢命令 | ~2.8 / 25.95 ms | **2.318 / 25.55 ms** |
| RAM 峰值分配 | 61.5 KB | **24.9 KB（-59%）** |
| 线程化 4 workers | 慢 1.054× | 慢 1.144× |

**如实结论**：加速比基本持平（基线抖动 1.96–2.331），本轮收益是结构性的 ——
调用数减半、稳态耗时 -44%、RAM 峰值 -59%。正则搜索次数已等于判定所需，
剩余大头是语义必需的 `Pattern.search`；再往下要么改判定语义（禁止），
要么换进程池 / 向量化（需先解决 IPC 与单 worker 峰值 RAM，未做）。

### 13.3 守护

- `--deep`：**2796 条真实载荷**完整 `score()` 返回字典逐位一致，72.88 s
  （含 1 条既有 fail-closed 异常两边一致）。
- `check_perf_hotpath` 扩到 **8 项**，新增 `view_semantics`：单份编译缓存、
  各层缓存有界、抑制快照变化后有效模式 628→626、硬红线 label 不可抑制；
  `overhead` 改按三件套计数（0 vs 5024，结果一致）。
- `check_performance_scheduling` 扩到 **29 项**，守护新模块、视图接线、
  单份缓存与内联判据。

### 13.4 诚实边界

同第 11.4 / 12.5 节；所有实测数字均为本机本次运行（Python 3.12.12 /
Linux x86_64 容器），CI 只跑确定性断言，不判红绝对耗时。

## 14. 续篇四 · 继续迭代：两层保守 guard（基于 `c88b80b5`，仍未推送）

第 13 节后稳态已很干净，但 ``Pattern.search`` 仍占 53% 内部时间。
按 (模式, 文本, 窗) 分解得到本轮最关键的一条事实：

> 每条命令约 **215.9 次**正则搜索，其中 **206.3 次（95.5%）来自 69 条
> 「空 key」模式**（以 BRANCH / ASSERT / SUBPATTERN / MAX_REPEAT 开头）。
> 89% 的模式已被预筛，吃掉绝大部分时间的恰是剩下 11%。

### 14.1 落地

``safety_literal_index.py`` 从「顶层连续 LITERAL 串」升级为**递归保守 guard**，
``guard_info(pattern) -> (str_key, any_keys)``：

- 递归穿过 ``SUBPATTERN`` / ``ASSERT``（正向）/ ``MAX_REPEAT(min>=1)``；
  ``ASSERT_NOT``（负向）、``MIN_REPEAT``/``MAX_REPEAT(min=0)`` 一律跳过；
- ``BRANCH``：每分支都有 str guard 时，交集作 ``str_key``、并集作
  ``any_of`` 必要条件；只要一个分支提不出 guard 就整条放弃；
- guard 只来自 ``LITERAL``（必须消费字符）⇒ 每一步都是**必要条件**，
  ``skip ⇒ 正则必定不匹配``，等价变换而非启发式放宽；
- 长度 ``<= 256``，与滑窗 512/256 配合保证不被窗边界切断；
- 解析异常 / 内部 API 变化 / 非字符串 → 空 guard → 必跑正则。

``compiled_view`` 扩为 4 元组 ``(compiled, str_key, any_keys, label)``，
``active_view`` 过滤改按 label；两处热路径内联两层判据，``can_skip_guard``
保留作语义封装。缓存仍 2048 有界，只存短字符串。

### 14.2 直接反证（本轮最强证据）

不只比最终结果，而是逐 (模式 × 窗口) 验证 ``skip ⇒ not p.search(chunk)``：

| 读数 | 值 |
|---|---|
| 组合 | **1,637,196**（2497 条绕过矩阵 × 628 有效模式 × 窗口） |
| 被跳过 | **1,606,736**（str 1,471,670 / any_of 135,066） |
| **反例** | **0** |
| 耗时 | 1.13 s（已进 CI 快门禁） |

另加 9 项保守规则单元断言（负向断言 / 可选重复 / BRANCH 缺分支 /
长度上限 / 两层判据语义）。`--deep` 仍对 **2796 条真实载荷**完整
`score()` 返回字典逐位一致（74.14 s，含 1 条既有 fail-closed 异常两边一致）。

### 14.3 本机实测（3 次独立运行取中位数）

| 读数 | 第 13 节后 | 本轮 |
|---|---|---|
| 正则搜索 / 命令 | 215.9 | **28.9（-87%）** |
| cProfile 稳态耗时 | 0.255 s | **0.163 s（-36%）** |
| 加速比 vs 最初基线 | 2.18× | **5.246×**（5.082–5.338） |
| 每命令 / 最慢命令 | 2.318 / 25.55 ms | **0.96 / 6.04 ms** |
| RAM 峰值分配 | 24.9 KB | **25.4 KB**（基本不变） |
| 线程化 4 workers | 慢 1.144× | 慢 1.232× |

**多线程 / GPU / RAM 口径不变**：GIL-bound 不接线程池、无张量面不接 GPU、
guard 全在有界缓存（RAM 只多 ~0.5 KB）。剩余 5320 次 ``Pattern.search``
已接近判定语义下限，再压需改判定语义（禁止）或进程池 / 向量化
（需先解决 IPC 与单 worker 峰值 RAM，未做）。

### 14.4 守护与边界

- ``check_perf_hotpath`` 扩到 **10 项**：批量等价 216 组、``_match_any`` 84 组、
  冻结决策 10 条、真实载荷采样 160×1280 组零漏判、**guard 全量反证**、
  **保守规则 9 项**、视图语义、缓存有界。
- ``check_performance_scheduling`` 扩到 **34 项**。
- 新增依赖面：``re._parser`` 是 CPython 内部 API；模块已对 ImportError、
  解析异常、op 结构变化做「空 guard → 必跑正则」降级，换 Python 实现或
  大版本后应重跑 guard 反证与 ``--deep``。
- 全部实测数字均为本机本次运行（Python 3.12.12 / Linux x86_64 容器）；
  CI 只跑确定性断言，不判红绝对耗时。

## 15. 续篇五 · 继续迭代优化：纯函数缓存与 any_of 正则化（基于 `9749241f`，仍未推送）

第 14 节后判定语义已压到下限，稳态大头变成**重复计算**：
``_cmd_name`` 0.066s cumulative、``builtins.any`` + 两个生成式 0.040s、
``_unescape_win`` 0.026s、``_strip_shell_comments`` 0.014s。

### 15.1 两项落地

**any_of 判据正则化**：guard 成员都是小写 ASCII 字面量、文本已 ``lower()``，
故 ``any_of_regex(any_keys).search(lower)`` 与逐项 ``any(k in lower ...)``
严格等价（``re.escape`` 后每支是纯字面子串）。``any_of_regex`` 按 any_keys
元组 ``lru_cache(2048)``，``compiled_view`` 扩为 5 元组
``(compiled, str_key, any_keys, label, any_re)``；两处热路径优先用
``any_re``，编译失败为 None 时退回逐项 ``any``，判定不变。

**归一化纯函数缓存**：5 个只依赖输入字符串、不读文件系统/cwd 的纯函数
加有界缓存 —— ``_cmd_name`` / ``_cmd_name_glob`` 4096，
``_unescape_win`` / ``_unicode_clean`` / ``_strip_shell_comments`` 1024。
它们不依赖文件系统，无需随 ``clear_normalize_cache()`` 失效。

### 15.2 诚实的代价与等价证据

这是「用 C 层便宜搜索换 Python 层昂贵帧」的交易：
``Pattern.search`` 由 10640 **升到 23620**（any_of 判据现在也走正则），
但 Python 调用数 383041 → 179111，净稳态 -29%。

- ``any_of_regex_audit``：2497 条绕过矩阵 × 54 组 = **134838 组**逐位反证，
  不等价 **0**（0.12 s，已进 CI）；
- ``guard_audit`` 仍为 1,637,196 组合 / 反例 0；
- ``pure_caches``：5 个缓存容量与现场量断言
  （42/4096、39/4096、13/1024、256/1024、184/1024）；
- ``--deep``：**2796 条真实载荷**完整 ``score()`` 返回字典逐位一致，
  66.74 s（含 1 条既有 fail-closed 异常两边一致）。

### 15.3 本机实测（2 批共 6 次独立运行取中位数）

| 读数 | 第 14 节后 | 本轮 |
|---|---|---|
| 函数调用总数 | 383041 | **119861（-69%）** |
| cProfile 稳态耗时 | 0.311 s | **0.160 s（-49%）** |
| 加速比 vs 最初基线 | 5.246× | **5.90×**（4.939–6.656，与上轮区间重叠） |
| 每命令 / 最慢命令 | 0.96 / 6.04 ms | **0.83 / 5.66 ms** |
| RAM 峰值分配 | 25.4 KB | **21.6 KB（-15%）** |
| 线程化 4 workers | 慢 1.232× | 慢 1.364× |

**如实结论**：基线本身随容器负载抖动，加速比区间与上轮重叠，本轮收益
主要是结构性的（调用数 -69%、稳态 -49%、RAM -15%）。剩余大头是
23620 次语义必需的 ``Pattern.search``（0.056s / 0.160s，35%），
约一半来自 any_of 判据正则本身；再压需改判定语义（禁止）或进程池 /
向量化（需先解决 IPC 与单 worker 峰值 RAM，未做）。

### 15.4 守护与边界

- ``check_perf_hotpath`` 扩到 **12 项**（新增 ``any_of_regex_audit``、
  ``pure_caches``）；``check_performance_scheduling`` 扩到 **40 项**。
- ``bench/perf_hotpath.py`` 的 ``cache_snapshot`` 同步返回 5 个纯函数缓存
  与全仓唯一编译缓存标记，``bounded`` 断言覆盖全部。
- 边界同第 11.4 / 12.5 / 14.4 节；所有数字均为本机本次运行
  （Python 3.12.12 / Linux x86_64 容器），CI 只跑确定性断言。

## 16. 续篇六 · 继续：C 层改写与文本外层重构（基于 `46ccaec6`，仍未推送）

第 15 节后稳态：``Pattern.search`` 23620 次 0.061s（35%，语义下限）、
``_match_patterns_multi`` 0.062s cumulative、``_match_any`` 0.021s、
``safety_redline.py:335`` 生成式 8100 次 0.010s、
``str.startswith`` 18840 次、``re._compile`` 4730 次。本轮针对**可证明等价的
Python 帧**，不再触碰判定语义。

### 16.1 三项改写

| 项 | 做法 |
|---|---|
| 批量匹配文本外层 | 视图已是预编译元组, 不再需「模式外层」复用查表; 改 ``for text in unique`` 并把 ``low`` 提为局部变量, 消除 200×628 ≈ 12.56 万个 ``candidates`` 中间列表与 ``lowers[t]`` 字典查询。guard 判据 / search 次数 / label 顺序不变 |
| ``_has_unresolved_dangerous_substitution`` | 32 元素集合与 ``_PARAM_SUB_RE`` 提为模块级常量; ``any(token.startswith(name + "$(") or ...)`` → ``token.startswith(_DESTRUCTIVE_SUB_PREFIXES)``（前缀元组语义严格等价）; ``any(ch in token ...)`` → ``_PARAM_SUB_OPS_RE.search(token)``（字符类正则等价） |
| 热路径正则预编译 | ``_SEGMENT_SPLIT_RE``（2550 次 split）、``_QUOTED_SUB_RE`` / ``_QUOTED_FINDITER_RE``（1030 / 460 次）、``is_benign_dev_command`` 的 5 个 IGNORECASE 词边界判定提到模块级 ``re.compile``；flags 与 pattern 逐字不变 |

### 16.2 等价性证据

- 新增 ``c_layer_rewrite`` 门禁：**2787 条真实载荷 + 2311 个构造 token、
  29705 组**逐项反证上述全部改写与优化前字符串版全等价，并守护文本外层
  结构与接线不被回退。
- ``guard_audit`` 1,637,196 组合反例 0；``any_of_regex_audit`` 134838 组
  不等价 0；真实载荷采样 160×1280 组零漏判；冻结决策 10 条。
- ``--deep``：**2796 条真实载荷**完整 ``score()`` 返回字典逐位一致，
  70.99 s（含 1 条既有 fail-closed 异常两边一致）。

### 16.3 本机实测（6 次独立运行取中位数）

| 读数 | 第 15 节后 | 本轮 |
|---|---|---|
| 函数调用总数 | 119861 | **82331（-31%）** |
| cProfile 稳态耗时 | 0.174 s | **0.151 s（-13%）** |
| ``_match_patterns_multi`` tottime | 0.020 s | **0.015 s（-25%）** |
| 8100 生成式 / 18840 startswith / 4530 ``re._compile`` | 存在 | **清零 / 清零 / 退出 top14** |
| 加速比 vs 最初基线 | 5.90× | **6.93×**（5.989–7.559） |
| 每命令 | 0.83 ms | **0.77 ms** |
| 最慢命令 | 5.66 ms | **6.61 ms**（反而略差） |
| RAM 峰值分配 | 21.6 KB | **21.4 KB** |
| 线程化 4 workers | 慢 1.364× | 慢 1.397× |

**如实结论**：加速比区间与上轮重叠、最慢命令中位数反而略差、线程化比值
最高跑到 2.204× —— 容器负载抖动已盖过微基准的绝对耗时差异，
**不把 6.93× 当稳定提升宣传**。可复现收益是结构性的：调用数 -31%、
稳态 -13%、匹配函数 tottime -25%、生成式帧与 ``re._compile`` 清零。
``Pattern.search`` 仍 23620 次 0.062s（41%）为语义必需下限；
多线程 / GPU / RAM 口径不变。

### 16.4 守护与边界

``check_perf_hotpath`` 扩到 **13 项**；``check_performance_scheduling``
扩到 **47 项**（文本外层结构、前缀元组、字符类、预编译常量、门禁接线）。
边界同第 11.4 / 12.5 / 14.4 / 15.4 节；所有实测数字均为本机本次运行
（Python 3.12.12 / Linux x86_64 容器），CI 只跑确定性断言。

## 17. 续篇七 · 继续：候选模式视图（基于 `0a6170e3`，仍未推送）

第 16 节后把 23620 次 ``Pattern.search`` 按来源拆解，得到本轮最关键的一条
反直觉事实：**84.5%（15830 次）是 any_of guard 判据正则本身**，真正跑模式
匹配的只有 2890 次。两层 guard 把判定压到下限后，判据成了新热点。而 guard
决策只由 (模式库内容, 抑制快照, 文本) 决定，纯函数；实测 610 次文本调用
只有 96 个唯一组合。

### 17.1 落地

新增 ``safety_pattern_view.candidate_view(fp, snapshot, critical_labels, text)``：
``lru_cache(512)`` 缓存「通过两层 guard 的 ``(compiled, label)`` 元组」，
``candidates_for`` 现取抑制快照后命中缓存；两处热路径改为遍历候选元组直接
``p.search``，不再各自内联 guard。顺序 = 原模式库顺序（逐条过滤），故 label
追加顺序与重复度、``_match_any`` 首命中语义都不变。缓存里的 compiled 是
对全仓唯一编译缓存对象的**引用**，不复制正则。miss 路径把 guard 判据内联
在循环里，避免每模式一次函数帧 / 生成器帧。

### 17.2 等价性证据

- 新增 ``candidate_view_audit`` 门禁：**2787 条真实载荷**比对候选列表与逐项
  guard 判据（顺序 / 内容 / 长度），**不等价 0**；缓存 512 有界；抑制快照
  变化时候选 14→12（动态性保留）。
- ``guard_audit`` 1,637,196 组合反例 0；``any_of_regex_audit`` 134838 组
  不等价 0；``c_layer_rewrite`` 29705 组全等价；真实载荷采样零漏判；
  冻结决策 10 条。
- ``--deep``：**2796 条真实载荷**完整 ``score()`` 返回字典逐位一致，91.84 s
  （含 1 条既有 fail-closed 异常两边一致）。

### 17.3 本机实测（6 次独立运行取中位数）

| 读数 | 第 16 节后 | 本轮 |
|---|---|---|
| ``Pattern.search`` | 23620 | **7790（-67%）** |
| 函数调用总数 | 82331 | **66951（-19%）** |
| cProfile 稳态耗时 | 0.151 s | **0.124 s（-18%）** |
| 加速比 vs 最初基线 | 6.93× | **9.975×**（7.589–11.679） |
| 每命令 / 最慢命令 | 0.77 / 6.61 ms | **0.544 / 5.075 ms** |
| RAM 峰值分配 | 21.4 KB | **21.7 KB** |
| 线程化 4 workers | 慢 1.397× | 慢 **1.697×** |
| 候选缓存命中率 | — | **90.4%** |

### 17.4 诚实边界：冷文本流变慢

缓存只在文本重复时有利。对「2796 条互不相同载荷各评分一次」的冷流，512
上限不断淘汰、命中率趋近 0，反而多付候选元组构建与缓存维护：

> ``--deep`` 全量等价验证 **70.99 s → 91.84 s（+29%）**。

这是本轮唯一明确的性能回归，落在**离线一次性验证脚本**，不影响交互式 /
基准循环等重复文本热路径。已把 miss 路径 guard 判据内联（冷路径 300 文本
局部测量 0.896 → 0.516 s），但缓存固定开销无法在冷流下消除；要彻底消除需
「见过两次才缓存」的自适应策略，会引入额外索引与淘汰逻辑，本轮未做，
留作后续权衡项。

多线程 / GPU / RAM 口径不变：GIL-bound 不接线程池（比值升到 1.697× 正是
串行侧变快的体现）、无张量面不接 GPU、缓存全有界。

### 17.5 守护与边界

``check_perf_hotpath`` 扩到 **14 项**；``check_performance_scheduling`` 扩到
**51 项**；微基准 ``cache_snapshot`` 同步返回候选缓存命中/未命中读数。
边界同第 11.4 / 12.5 / 14.4 / 15.4 / 16.4 节；所有实测数字均为本机本次
运行（Python 3.12.12 / Linux x86_64 容器），CI 只跑确定性断言。

## 18. 续篇八 · 推送后继续：纯变换缓存与大小写冗余消除（基于 `04de38dc`，本地未推送）

> 第 17 节后的 8 个本地提交已于本轮之前按用户"推"指令推送到云端
> ``main``（``04de38dc``），云端旧 main 的 14 个提交完整备份在
> ``backup/main-before-local-dev``；本轮是推送后的**新一轮本地迭代**，
> 仍遵循「所有迭代在本地、让你推再推送」。

第 17 节后稳态：``Pattern.search`` 7790 次 0.063s（47%），
``_match_patterns_multi`` 1230 次占 0.035s（复杂风险库模式，语义必需）、
``suggest_safe_alternatives`` 1700 次、``_match_any`` 1660 次、
``_segments`` 2550 次。

### 18.1 两项落地

**大小写容错的第二遍 search 是半冗余**：``_RULES`` 18 条规则全部
``re.compile`` 不带 IGNORECASE，故 ``suggest_safe_alternatives`` 刻意搜
两遍（原文 + ``lower``）。当 ``lower == command`` 时第二遍搜的是同一
字符串且第一遍已未命中 ⇒ 严格冗余（触发建议的 5 条命令 × 18 规则 =
90 组里 **48 组**属此，10 轮稳态 480 次冗余 search）。改为
``pattern.search(command) or (not same_case and pattern.search(lower))``。
**未**给规则加 IGNORECASE —— 那会扩大匹配面，属改判定语义，禁止。

**四个纯变换加有界缓存**：``_mention_spans``(1024)、
``_mask_mentioned_literals``(1024)、``_substitution_spans``(2048)、
``_segment_tuple``(2048)。四者只依赖 text 与模块级常量，不读抑制状态 /
文件系统 / cwd，无需随 ``clear_normalize_cache()`` 失效。
``_segments`` 对外仍返回**独立 list**（缓存 tuple 后浅拷贝），调用方修改
返回列表不污染缓存。

### 18.2 等价性证据

新增 ``pure_transform_audit`` 门禁，**2638 条真实载荷 + 构造文本、13190 组**：
建议引擎完整返回值 vs 优化前内联参考逐位一致；4 个缓存函数与
``__wrapped__`` **原始未缓存实现**逐位对照；``_segments`` 返回类型与
独立性断言；全部缓存容量与现场量断言。

另：``guard_audit`` 1,637,196 组合反例 0；``any_of_regex_audit``
134838 组不等价 0；``c_layer_rewrite`` 29705 组全等价；
``candidate_view_audit`` 2787 载荷不等价 0；真实载荷采样零漏判；
``--deep`` **2796 条真实载荷**完整 ``score()`` 返回字典逐位一致，
88.59 s（含 1 条既有 fail-closed 异常两边一致）。

### 18.3 本机实测（6 次独立运行取中位数）

| 读数 | 第 17 节后 | 本轮 |
|---|---|---|
| ``Pattern.search`` | 7790 | **6630（-15%）** |
| 函数调用总数 | 66951 | **55541（-17%）** |
| cProfile 稳态耗时 | 0.135 s | **0.110 s（-19%）** |
| ``suggest_safe_alternatives`` search | 1700 | **1220（-28%）** |
| 加速比 vs 最初基线 | 9.975× | **10.985×**（9.351–14.444） |
| 每命令 / 最慢命令 | 0.544 / 5.075 ms | **0.473 / 4.893 ms** |
| RAM 峰值分配 | 21.7 KB | **21.6 KB** |
| 线程化 4 workers | 慢 1.697× | 慢 **1.865×** |
| ``--deep`` 冷流 | 91.84 s | **88.59 s** |

**如实结论**：加速比区间与上轮大面积重叠，容器抖动依旧，不把 10.985×
当稳定提升宣传。可复现收益是结构性的：调用数 -17%、稳态 -19%、
search -15%。冷流回归略缓解但**仍存在**（相对第 16 节 70.99 s 慢 25%）；
自适应「见过两次才缓存」策略本轮**仍未做** —— 需额外"已见过"索引与
淘汰逻辑，会削弱现有 90.4% 候选命中率的可观测性，权衡后留作后续项。

稳态缓存命中：``_mention_spans`` 230/242、``_mask_mentioned_literals``
264/275、``_segment_tuple`` 2789/2805；``_substitution_spans`` **0/12**
（唯一调用者已被缓存，只为 miss 路径准备，如实记录，不包装成收益）。

剩余 6630 次 search 中 1230 次（0.045s，41% 总时间）是
``_match_patterns_multi`` 对复杂风险库模式的语义必需判定，不能再压；
多线程 / GPU / RAM 口径不变。

### 18.4 守护与边界

``check_perf_hotpath`` 扩到 **15 项**；``check_performance_scheduling``
扩到 **57 项**。边界同前；所有实测数字均为本机本次运行
（Python 3.12.12 / Linux x86_64 容器），CI 只跑确定性断言。
