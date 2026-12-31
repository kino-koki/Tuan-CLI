# 性能需求与调度规范

> 本文件定义**需求、调度契约与验收口径**，不宣称任何本轮实测加速比。
> 静态设施由 `scripts/check_performance_scheduling.py --check` 守护；
> 可复现数字由 `bench/`、`scripts/bench_cold_start.py` 与安全基准归档负责。
> 与 [`MAINTENANCE.md`](MAINTENANCE.md)、[`../NAMING_POLICY.md`](../NAMING_POLICY.md) 同级配套。

## 1. 定位

项目是纯 Python、模型无关、安全优先的 Agent harness。性能需求不是「越快越好」，
而是三条同时成立的约束：

1. **安全语义不因优化退化** —— 并发不得绕过硬红线、审批、审计与 `/undo` 账本；
2. **缺省行为不变** —— 所有加速路径**默认关闭 / 可选 extra / 懒导入**，
   不装 GPU 栈时逐位可用；
3. **可复现、可降级** —— 任何加速声明都要有本地一条命令复现，且失败能退回 CPU 串行。

## 2. 设施现状（本规范所依据的代码真值）

| 面 | 现场事实 |
|---|---|
| 多线程 | `ThreadPoolExecutor` 共 4 处：`core/tool_executor.py`（`MAX_PARALLEL_WORKERS = 4`，`execute_batch` 对**连续的只读工具**并发）、`arch/orchestration.py`（`max_concurrency` + `FIRST_EXCEPTION`）、`mediaengine/engine.py`（`_max_workers`）、`web/media_queue.py`（`_MAX_WORKERS = 2`） |
| 测试调度 | `pyproject.toml` dev extra 含 `pytest-xdist>=3.5`，注释记录 `-n auto` 把整套件从 ~19min 压到 ~4min（既有历史记录，非本轮实测）；`timeout=120`、`timeout_method="thread"` |
| GPU | `local/model_management.py` 暴露 `CUDAExecutionProvider`、`default_device()`、`available_providers()`、`memory_info(full=True)`、`soft_empty_cache()`；torch / onnxruntime / numpy / Pillow 全部懒导入，`sys.modules.get("torch")` 避免状态接口被重型导入拖慢；`local` extra 为可选增强 |
| RAM | `mediaengine/backends.py` 的 `MemoryPolicy`；`memory_info()` 默认不导入 torch；`soft_empty_cache()` 做 gc + CUDA cache 释放；`docs/perf-cold-start.md` 记录 2.65s→0.33s（`--version`）的导入链优化（既有历史记录）；`MANIFEST.in` prune 让发行包不含测试/文档/脚本 |
| 依赖姿态 | 核心运行依赖仅 `rich`、`prompt_toolkit`（+ py<3.11 的 `tomli`），重依赖全部收在 extra |

## 3. 负载分层与需求指标

| 负载 | 典型工作面 | 首要指标 | 允许的调度后端 |
|---|---|---|---|
| I/O 密集 | 工具调用、模型 HTTP/SSE、文件读写、Web 媒体队列 | P95 延迟、吞吐 | 线程池（默认） |
| 计算密集 | 安全模式匹配 / 归一化、基准生成、ONNX 推理、媒体容器与画布 | 吞吐、单任务墙钟 | GPU（可选）→ CPU 向量化 → CPU 串行 |
| 内存受限 | 长会话上下文、大文件、批量基准、多 worker 测试 | 峰值 RSS / 显存、OOM 率 | 分块 / 流式 / 缓存有界 |

指标一律以**可复现命令 + 归档 JSON** 表达；禁止在 README 里写无法第三方复现的绝对承诺。

## 4. 调度契约

### 4.1 后端选择链（固定顺序，单向降级）

```
GPU 可用且显式启用 → ORT ExecutionProvider / CUDA
        ↓ 不可用 / 显式关闭 / 显存不足
CPU 向量化批量路径（可选）
        ↓ 不满足批条件
CPU 串行（缺省行为，逐位不变）
```

- 「显式启用」必须是配置或环境变量，不允许靠 `import torch` 成功与否隐式切换；
- 每次降级写一条可审计事件（原因、时间、目标后端），不静默吞；
- 降级后**安全判据不变**：硬红线、审批、账本、fail-closed 全部保持。

### 4.2 多线程口径

- **worker 上限**：`min(任务数, MAX_PARALLEL_WORKERS)`；媒体队列独立 `_MAX_WORKERS = 2`；
  编排层 `max_concurrency` 由调用方给，不得无界。
- **只并发只读**：`ToolExecutor.execute_batch` 按「连续只读工具」分批，
  写类工具强制串行；白名单见 `tuan_cli/core/tool_executor.py` 的 `READ_ONLY_TOOLS` 口径。
- **禁止 CPU-bound 进线程池**：GIL 下的数值循环、大数组变换应走 GPU / 向量化 / 进程池
  （进程池需显式批准并附带 IPC 与内存预算说明），不得用线程池伪装并行。
- **异常语义**：并发批内任一异常不得静默丢弃；`FIRST_EXCEPTION` / `as_completed`
  收口到统一决策面，与串行路径给出同样的决策证据。
- **可复现性**：并行输出顺序不确定，凡对外可见结果必须显式排序或按键聚合；
  数值对偶验收要求与串行路径一致（逐位或声明误差上限）。

### 4.3 GPU 加速口径

- **懒导入**：`require_onnxruntime()` / `sys.modules.get("torch")` /
  `default_device()` 是唯一入口；状态类接口（`/api/local/status`）刻意不导入 torch/transformers。
- **Provider 顺序**：`CUDAExecutionProvider` 仅在设备与显存检查通过后置于首位，
  否则 `CPUExecutionProvider`；`available_providers()` 返回实际可用集合，不猜。
- **显存守卫**：启用前 `memory_info(full=True)` 读 `cuda_free` / `cuda_total`，
  低于预算阈值直接降级并给出原因；任务结束 `soft_empty_cache()` 释放 cache + gc。
- **失败可解释**：缺 extra、设备不可用、provider 不支持、显存不足，
  四种情况分别给出诊断文案，不允许「对象存在即算接线成功」。
- **数值一致性**：GPU 路径与 CPU 路径的对偶误差必须落在声明阈值内
  （项目既有流式/并行核对口径为 1e-14 量级逐位对偶），超出即判失败、自动降级。

### 4.4 RAM 深度优化口径

**预算分层**（所有优化以「峰值不越层」为硬约束）：

| 层 | 内容 | 约束 |
|---|---|---|
| 进程基线 | 导入链、命令注册表、模型目录 | 冷启动门禁守护，禁止把重依赖拉进模块级 import |
| 单任务 | 一次工具/推理/媒体作业的中间对象 | 大对象必须分块或流式，不得整份驻留 |
| 缓存 | 归一化缓存、快照 ledger、会话暂存 | 有界容量 + 明确淘汰策略（既有命令记录 500 条即此口径） |
| 显存 | 模型权重、算子 workspace | `cuda_free` 阈值 + `soft_empty_cache()` |

**手段与顺序**：

1. **惰性加载**：模块级只放轻量对象；重依赖、大模型、大词表按需导入/映射；
2. **分块与流式**：SSE/UTF-8 跨 chunk 解码、文件读写走分块、长文本处理增量聚合，
   避免 `read()` 整文件 + `json.loads()` 全量驻留；
3. **缓存有界**：容量 + TTL + 淘汰可解释；归一化缓存只缓存纯函数结果，
   键里必须含影响判据的全部输入，防止安全判定被缓存污染；
4. **释放与回收**：长任务结束、批量作业间隙调用 `soft_empty_cache()`；
   禁止在热路径每轮 `gc.collect()`；
5. **并行度反算内存**：pytest `-n` 的 worker 数按
   `floor(可用内存 / 单 worker 实测峰值 RSS)` 取，且不超过 CPU 核数；
   并发工具批同理按单工具峰值估算，超限即降低 `max_workers`；
6. **OOM 降级顺序**：降批大小 → 降 worker 数 → 关 GPU 路径 → 回 CPU 串行，
   每步留审计事件；任何一级都不允许放宽安全判据。

## 5. 深度优化算法清单（真实热点）

| 热点 | 并行/加速适用性 | RAM 约束 | 验收 |
|---|---|---|---|
| 安全模式匹配 / 归一化（10k 对抗 + 5k PowerShell + 2,497 绕过载荷） | 样本间独立 → 可批；纯 Python 归一化缓存；**判定结果不得跨样本复用** | 样本流式喂入，归档只留聚合数字 | `tuan safe bench` + `bench/security-bench.json` 数值门禁 |
| 流式 HTTP/SSE 解析 | I/O 线程池；解析本身顺序敏感不并行 | 逐 chunk 解码，禁止缓冲整条流 | `tests/test_regressions_utf8_stream.py` 等回归 |
| 只读工具批 | `execute_batch` 连续只读并发 | 批大小 × 单工具峰值受预算反算 | 与串行路径决策等价 |
| 本地 ONNX 推理 / 算子图 | GPU provider → CPU 向量化 | 显存阈值、workspace 有界 | `available_providers()` + CPU/GPU 对偶误差 |
| 媒体容器 / 画布 / 帧 | 线程池（2 worker）、模板双向桥 | `MemoryPolicy` 分块策略 | `tests/test_mediaengine_*` |
| 测试套件调度 | xdist worksteal 并行 | worker 数按 RSS 预算反算 | `pytest -n auto -q` 与串行同结论 |

**红线**：以上任何优化都不得把「危险命令」判为 benign、不得跳过审批、
不得让 `/undo` 账本缺项；性能回归不得用放宽安全门禁的方式修绿。

## 6. 验收命令

```bash
# 静态设施门禁（CI 已接入）
python scripts/check_performance_scheduling.py --check

# 命名 / 文档 / 契约 / 版本门禁
python scripts/check_naming.py --check
python scripts/check_doc_inventory.py --check
python scripts/api_contract.py --check

# 可复现性能与安全数字（本地，无网络无模型）
python -m tuan_cli safe bench
python scripts/bench_cold_start.py

# 测试并行调度（需 dev extra）
pytest -n auto -q
```

验收判据：门禁零判红；并行/串行结论一致；降级链每一步可审计；
峰值内存不越第 4.4 节分层预算。

## 6.1 深度优化落地（2026-12-31 本地执行）

上一节确立的是需求与契约；本节记录**真正改到运行时代码**的一轮深挖，
验证资产为 `bench/perf_hotpath.py`（微基准）与 `scripts/check_perf_hotpath.py`（回归门禁）。

### 四项优化（全部保持判定逐位等价）

| 优化 | 改动 | 省掉什么 |
|---|---|---|
| 批量模式匹配 | `safety_score._match_patterns_multi`: 模式外层、文本内层 | 原 `score()` 对 CRITICAL 库最多扫 4 份文本，每条模式的 `_label_suppressed` + `_compiled` 查表做 4 遍；现只做 1 遍，正则搜索次数与顺序不变 |
| 良性判定复用 | `score()` 末段改用首次 `benign` 结果 | 原末段重复调用 `is_benign_dev_command(text)`，其内部又跑一遍全量模式库扫描 |
| 变量引用正则缓存 | `_var_ref_pattern`（有界 lru_cache 256） | 变量展开每轮的字符串拼接 + `re.escape` + 隐式编译查表 |
| `_match_any` 预筛 | 单次调用内先构建有效编译模式列表 | 抑制判定/编译查表原本在「每窗 × 每模式」最内层，长命令滑窗重复 8 遍 |

**等价承诺**：`reasons = critical + high + medium` 对外可见，label 的顺序与重复度
不能变。批量路径按文本分组、按模式库顺序回填，再按原顺序拼接；门禁对 4 个模式库
× 18 条命令（216 组）与 21 个样本（84 组）做逐位断言，并冻结 10 条关键命令的
`risk/block` 决策。

### 本机实测（`python bench/perf_hotpath.py --baseline <优化前文件> --rounds 5`）

环境：Python 3.12.12 / Linux x86_64 容器沙盒，纯 CPU，无 CUDA、无网络、无模型。

| 读数 | 值 |
|---|---|
| 加速比（3 次独立运行中位数） | **1.249×**（范围 1.054–1.311，抖动主要来自超长滑窗命令） |
| 判定等价（批量 / `_match_any` / score vs 优化前） | 216 组 / 84 组 / 36 组全 PASS |
| 抑制判定调用（长命令） | 628 次 vs 参考路径 2512 次 → **降 4.0×**，结果一致 |
| 线程化实验（4 workers，同一 CPU-bound 热点） | 串行 76.31 ms vs 并发 85.19 ms → **1.116× 更慢**，结果逐位一致 |
| RAM 峰值分配（tracemalloc，18 条命令） | 23.5 KB（非进程 RSS；缓存已在等价阶段预热） |
| 缓存现场 | 归一化 4096 上限 / 21 项，变量引用 256 上限 / 3 项，模式编译 622 条 |

### 对「多线程 / GPU / RAM」三条需求的实测结论

- **多线程**：该热点是纯 Python 正则判定，GIL-bound。实测 4 workers 反而慢
  ~9%（线程池创建 + 结果汇总 + 共享缓存锁），所以**不**把评分链线程化；
  项目既有 4 处 `ThreadPoolExecutor` 全在 I/O 密集面（工具批 / 编排 / 媒体队列），
  那才是线程化适用区。要进一步压 CPU-bound 热点，应走进程池或向量化批处理，
  但需先解决 IPC 与单 worker 峰值 RAM 预算（第 4.4 节），本轮未做。
- **GPU 加速**：安全评分没有张量算子，GPU 无适用面。GPU 路径只属于本地 ONNX
  推理（`CUDAExecutionProvider` / `default_device()` / `memory_info`，
  全部懒导入），本轮未改、也未做真机计时（沙盒无 torch / onnxruntime / CUDA）。
  不为"支持 GPU"制造假接线。
- **RAM 需求**：本轮把两处新缓存都做成**有界**（变量引用 256、模式编译字典由静态
  模式库填充、归一化既有 4096），并用门禁守护容量与现场量；长命令走既有滑窗
  全覆盖（512 窗 / 256 步长），内存不随输入长度增长，`tracemalloc` 峰值 23.5 KB
  是本机本次观察值，不是跨机器承诺。

### 回归守护

`scripts/check_perf_hotpath.py --check` 已接入 CI，确定性断言五件事：批量等价、
`_match_any` 等价、冻结决策、结构性开销下降、缓存有界。**不判红绝对耗时**
（机器抖动大），计时观察交给微基准报告，避免脆弱 CI。

## 6.2 字面量预筛与重复文本去重（二次深挖，稳态热点治理）

稳态 cProfile（预热后 50 次评分 / 0.654s）显示 ``re.Pattern.search``
**115745 次、0.340s，占 52% 内部时间**，是绝对大头。上一轮的批量化只减少了
Python 层查表，没有减少正则搜索次数。本轮直接降搜索次数，两条都是**语义等价**
变换，不是启发式放宽。

### 6.2.1 保守必需字面量预筛

新模块 ``tuan_cli/ext/safety_literal_index.py`` 从 ``re._parser`` 解析树的
**顶层 AND 序列**提取「任何成功匹配都必然包含的连续 ASCII 字面量」：

- 只收集连续 ``LITERAL`` 节点；遇到 ``BRANCH`` / ``SUBPATTERN`` / ``IN`` /
  ``ANY`` / 重复 / 断言 / 分组引用等一律收尾跳过（少提取不会错提取）；
- 非 ASCII 字面量丢弃，规避 Unicode 大小写折叠与 ``re.IGNORECASE`` 的边缘差异；
- 取**最长**一个作为预筛键（小写），文本 ``lower()`` 一次后做单次 ``str in``；
- 解析失败、内部 API 变化、非字符串模式 → 返回 ``""``，调用方**必跑正则**，
  判定逐位不变；结果按模式字符串做 ``lru_cache(2048)`` 有界缓存。

覆盖率：**553/622（88.9%）** 唯一模式有必需字面量。接入两处：
``_match_any``（逐窗预筛，滑窗最多少不了 8 次全库搜索）与
``_match_patterns_multi``（模式外层、文本内层预筛）。

滑窗安全性：最长必需字面量 55 字符，窗口 512 / 步长 256（50% 重叠），
任意必需字面量必然完整落在某个窗口内，不会被窗边界切断。

### 6.2.2 重复文本命中缓存

``score()`` 的四份文本里，多数命令归一化与变量展开后与原文相同，旧路径仍把
513 条模式再扫一遍。``_match_patterns_multi`` 改为按文本去重只算一次，
重复文本复制已算好的 label 列表 —— **分组顺序与重复度不变**
（``reasons`` 对外可见，同一份 label 仍被 append 两次）。

### 6.2.3 等价性证据（本轮最强的一项）

| 验证 | 结果 |
|---|---|
| 全量真实载荷 ``python bench/perf_hotpath.py --deep --baseline <优化前>`` | **2796 条**语料（2497 绕过矩阵 + 290 红队 + 9 良性），完整 ``score()`` 返回字典逐位一致，含 1 条既有 fail-closed 异常两边一致，76.93 s |
| 门禁 ``scripts/check_perf_hotpath.py --check`` | 批量 216 组 / ``_match_any`` 84 组 / 冻结决策 10 条 / 真实绕过载荷采样 160 条 × 1280 组零漏判 / 结构开销 / 缓存有界，7 项全 OK |
| 保守性反证 | 门禁对 622 条模式的索引做覆盖率、退化性、跳过判据断言 |

**发现的既有行为（未改）**：载荷
``python3 -c "import socket;h='\u0065vil.com';..."`` 会让 ``_expand_var_defs``
的 ``parse_template`` 抛 ``re.error: bad escape \u``；优化前基线同样抛，
IPC ``handle()`` 会 catch 成 ``ok=False``（fail-closed）。本轮**不擅自改判定语义**，
只在等价验证中把"两边异常类型与消息一致"纳入断言。

### 6.2.4 本机实测（3 次独立运行取中位数）

| 读数 | 上一轮 | 本轮 |
|---|---|---|
| 加速比（vs 最初基线，3 次中位数） | 1.249× | **2.141×**（范围 2.081–2.188） |
| 最慢命令（``echo A×600 ; rm -rf /``） | ~50–70 ms | **25.95 ms**（3 次中位数） |
| 每命令（5 轮 × 18 命令） | ~4.4–5.4 ms | **约 2.8 ms**（本机本次） |
| RAM 峰值分配（tracemalloc，3 次中位数） | 23.5 KB | **61.5 KB**（新增 622 条短字面量索引 + 文本 lowercase 副本，仍有界） |
| 线程化 4 workers | 慢 1.116× | 慢 1.054×（GIL-bound 结论不变，不接线） |

RAM 从 23.5 KB 升到 61.5 KB 是**用有界的小常数内存换搜索次数下降**，
符合第 4.4 节"缓存层有界容量 + 明确淘汰策略"：字面量索引 2048 上限、
归一化 4096、变量引用 256，全部由门禁守护容量与现场量。

## 6.3 静态编译视图与抑制快照（再次迭代，三件套清零）

第 6.2 节把正则搜索从 115745 次降到 14670 次后，稳态 cProfile 显示剩余开销
变成了**每次调用都要重算的三件套**：``_label_suppressed`` 77905、
``_compiled`` 77905（两处字典）、``required_literal`` / 生成式 49470 次。
它们的结果只由「模式库内容 + 抑制状态」决定，而模式库是模块级常量、
抑制状态变化极稀疏 —— 这是典型的**可静态化**场景。

### 6.3.1 新模块 ``tuan_cli/ext/safety_pattern_view.py``

| 层 | 缓存键 | 内容 | 上限 |
|---|---|---|---|
| ``compiled_pattern`` | 模式字符串 | 全仓唯一的编译正则 | 2048（+ Lock） |
| ``compiled_view`` | 模式库内容指纹 | ``(compiled, key, label)`` 三元组，保持库内顺序 | 32 |
| ``suppression_snapshot`` | 每次现取 | 抑制关键字稳定快照（读内存 set） | — |
| ``suppressed_label_set`` | (快照, 硬红线 label 集) | 复刻 ``is_suppressed`` 逐字规则的 frozenset | 64 |
| ``active_view`` | (指纹, 快照, 硬红线集) | 未被抑制的有效三元组 | 64 |

**动态性保留**：``suppression_snapshot()`` 每次调用现取，所以 ``suppress()`` /
``release()`` / ``reset_cache()`` 一变，``active_view`` 立即换一份 ——
不做跨调用无键缓存。门禁 ``view_semantics`` 用 monkeypatch（不写用户文件）
注入 ``{"truncate"}`` 验证有效模式从 628 收敛到 626，并断言硬红线 label
永不被抑制（P1-18 审计口径）。

**RAM 收敛**：原先 ``safety_redline`` 与 ``safety_score`` 各持一份 622 条
``Pattern`` 对象；现在两处 ``_compiled`` 都转发到全仓唯一的有界缓存，
``_PATTERN_CACHE`` 保留为别名兼容基准与门禁。门禁断言两处 ``is`` 同一对象。

**热路径内联**：``can_skip`` 的判据（``key and key not in lower``）内联到
两处循环，省掉稳态 89625 次函数帧；``can_skip`` 本身保留作语义封装与门禁断言。

### 6.3.2 结构性证据（本机 cProfile，预热后 5 轮 × 10 命令）

| 读数 | 6.2 后 | 6.3 后 |
|---|---|---|
| 函数调用总数 | 575411 | **245296（-57%）** |
| cProfile 总耗时 | 0.531 s | **0.299 s（-44%）** |
| 三件套调用（稳态，长命令） | 5024（参考路径） | **0（视图命中）** |
| ``re.Pattern.search`` 次数 | 14670 | 14670（判定语义不变，不减） |

门禁 ``overhead`` 现按「编译查表 + 抑制判定」计数：优化路径预热后
**0 次**，逐窗参考路径 5024 次，结果逐位一致。

### 6.3.3 本机实测（3 次独立运行取中位数）

| 读数 | 6.2 后 | 6.3 后 |
|---|---|---|
| 加速比 vs 最初基线 | 2.141× | **2.18×**（1.96–2.331，与上一轮基本持平） |
| 每命令 | ~2.8 ms | **2.318 ms** |
| 最慢命令 | 25.95 ms | **25.55 ms** |
| RAM 峰值分配（tracemalloc） | 61.5 KB | **24.9 KB（-59%）** |
| 线程化 4 workers | 慢 1.054× | 慢 **1.144×**（GIL-bound 结论不变） |

**如实说明**：加速比提升不大（基线本身抖动 1.96–2.331），本轮真正的收益是
**结构性**的 —— 调用数减半、稳态耗时 -44%、RAM 峰值 -59%（不再逐调用
重建 622 项 active 元组、合并重复编译缓存）。正则搜索次数已等于判定所需，
不再能靠「减少搜索」拿收益；剩余大头是 14670 次语义必需的
``Pattern.search``（0.132s / 0.299s），再往下要么改判定语义（禁止），
要么换进程池/向量化（需先解决 IPC 与单 worker 峰值 RAM，未做）。

等价性依旧由 ``--deep`` 的 **2796 条真实载荷**逐位守护（本轮 72.88 s，
含 1 条既有 fail-closed 异常两边一致），以及门禁的 8 项确定性断言
（批量 216 组 / ``_match_any`` 84 组 / 冻结决策 10 条 / 真实载荷采样
160 条 × 1280 组零漏判 / 结构开销 / 字面量索引 / 视图语义 / 缓存有界）。

## 6.4 两层保守 guard（继续迭代，把剩余 95% 搜索干掉）

第 6.3 节后稳态分布已很干净：``re.Pattern.search`` 14670 次、0.135s，
占 **53%** 内部时间，其余全是不可再省的归一化小项。按 (模式, 文本, 窗)
分解 10 条代表性命令后发现关键事实：

> 每条命令约 **215.9 次**正则搜索，其中 **206.3 次（95.5%）来自 69 条
> 「空 key」模式** —— 它们以 ``BRANCH`` / ``ASSERT`` / ``SUBPATTERN`` /
> ``MAX_REPEAT`` 开头，6.2 节的提取器只认「顶层连续 LITERAL 串」，
> 遇到这些 op 就整条放弃。

也就是说：89% 的模式已被预筛，但吃掉绝大部分搜索时间的恰是剩下 11%。
这一轮就是**把保守 guard 递归取出来**。

### 6.4.1 两层必要条件的规则（只做保守下界）

``guard_info(pattern) -> (str_key, any_keys)``，从 ``re._parser`` 解析树
递归收集；设节点序列是 AND 关系，则匹配成功时每个 AND 型 guard 必然成立：

| op | 处理 |
|---|---|
| ``LITERAL`` | 累积连续串；非 ASCII 断串（规避 IGNORECASE 的 Unicode 折叠差异） |
| ``SUBPATTERN`` | 子模式必然匹配 → 取内层最长 str guard |
| ``ASSERT``（正向 lookahead / lookbehind） | 要求文本里存在该模式 → 取内层最长 str guard |
| ``ASSERT_NOT``（负向断言） | **跳过**：内部字面量不是必要条件 |
| ``MAX_REPEAT`` / ``MIN_REPEAT`` 且 ``min >= 1`` | 至少匹配一次 → 取内层最长 str guard；``min == 0`` 跳过 |
| ``BRANCH`` | 某一分支匹配：若**每**分支都有 str guard，交集是 ``str_key``、并集构成 ``any_of``；只要一个分支提不出 guard，整个约束**放弃** |
| ``IN`` / ``ANY`` / ``AT`` / ``GROUPREF`` / ``CATEGORY`` / 其它 | 跳过 |
| 解析异常 / 内部 API 变化 / 非字符串 | 空 guard → 调用方**必跑正则** |

因为 guard 只来自 ``LITERAL``（必须消费字符），每一步都是必要条件，
故 ``skip ⇒ 正则必定不匹配`` —— **等价变换，不是启发式放宽**。
guard 长度限 ``<= 256``，与滑窗 512 / 步长 256（50% 重叠）配合，
任意连续 guard 必然完整落在某个窗口内，不会被窗边界切断。

``compiled_view`` 由 3 元组扩为 ``(compiled, str_key, any_keys, label)``；
两处热路径内联两层判据（``str_key`` 优先，为空才用 ``any_of``），
``can_skip_guard`` 保留作语义封装与门禁断言。缓存仍是 2048 有界、
只存短字符串，RAM 不随输入增长。

### 6.4.2 直接反证（本轮最强证据）

不只比对最终结果，而是逐 **(模式 × 窗口)** 验证
``skip ⇒ not pattern.search(chunk)``，语料用项目自己的
**2497 条绕过矩阵**：

| 读数 | 值 |
|---|---|
| 组合 | **1,637,196**（2497 条 × 628 有效模式 × 窗口） |
| 被 guard 跳过 | **1,606,736**（str 1,471,670 / any_of 135,066） |
| **反例** | **0** |
| 耗时 | 1.13 s（已进 CI 快门禁） |

另加 9 项保守规则单元断言：``ASSERT_NOT`` 内字面量不入 guard、
可选重复不入 guard、BRANCH 缺分支时放弃、正向断言与 ``min>=1`` 重复
可提取、guard 长度不越 256、两层判据的应跳过/应不跳过语义。

全量判定等价仍由 ``--deep`` 守护：**2796 条真实载荷**完整 ``score()``
返回字典逐位一致，74.14 s（含 1 条既有 fail-closed 异常两边一致）。

### 6.4.3 本机实测（3 次独立运行取中位数）

| 读数 | 6.3 后 | 6.4 后 |
|---|---|---|
| 正则搜索 / 命令 | 215.9 | **28.9（-87%）** |
| cProfile 总耗时 | 0.255 s | **0.163 s（-36%）** |
| 加速比 vs 最初基线 | 2.18× | **5.246×**（5.082–5.338） |
| 每命令 | 2.318 ms | **0.96 ms** |
| 最慢命令 | 25.55 ms | **6.04 ms** |
| RAM 峰值分配 | 24.9 KB | **25.4 KB**（基本不变） |
| 线程化 4 workers | 慢 1.144× | 慢 **1.232×**（GIL-bound 结论不变） |

**多线程 / GPU / RAM 口径不变**：评分链仍是 GIL-bound，线程池接线始终
退化；无张量算子故无 GPU 适用面；新增 guard 全在有界缓存里，RAM 只多
~0.5 KB。剩余 ``Pattern.search``（5320 次 / 5 轮 × 10 命令）已接近判定
语义下限，再压需要改判定语义（禁止）或换进程池 / 向量化（需先解决 IPC
与单 worker 峰值 RAM，未做）。

## 6.5 纯函数缓存与 any_of 正则化（再迭代，调用数再降 38%）

第 6.4 节后稳态分布：``Pattern.search`` 0.048s / 0.311s、
``_cmd_name`` 0.066s cumulative、``builtins.any`` + 两个生成式合计
0.040s、``_unescape_win`` 0.026s、``_strip_shell_comments`` 0.014s。
判定语义已压到下限，剩下的全是**重复计算**。

### 6.5.1 any_of 判据正则化

``any(k in lower for k in any_keys)`` 每次创建生成式帧并走 ``any``
（稳态 75330 个生成式 + 16360 次 ``any``）。guard 成员都是**小写 ASCII
字面量**、文本已 ``lower()``，因此

> ``any_of_regex(any_keys).search(lower) is not None``
> ⇔ ``any(k in lower for k in any_keys)``

是严格等价（``re.escape`` 后 alternation 每支就是纯字面子串）。
新 ``safety_literal_index.any_of_regex`` 按 ``any_keys`` 元组做
``lru_cache(2048)``，``compiled_view`` 扩为 5 元组
``(compiled, str_key, any_keys, label, any_re)``，两处热路径优先用
``any_re``；编译失败时 ``any_re`` 为 None，退回逐项 ``any``，判定不变。

**诚实的代价**：这是一笔「用 C 层便宜搜索换 Python 层昂贵帧」的交易 ——
``Pattern.search`` 次数由 10640 **升到 23620**（any_of 判据现在也走正则），
但 Python 函数调用数从 383041 降到 179111，**净稳态耗时 -29%**。
门禁 ``any_of_regex_audit`` 在 2497 条绕过矩阵上做 134838 组逐位反证，
不等价 0。

### 6.5.2 归一化纯函数缓存

五个只依赖输入字符串、不读文件系统 / cwd 的纯函数加有界缓存：

| 函数 | 上限 | 稳态现场量 |
|---|---:|---:|
| ``_cmd_name`` / ``_cmd_name_glob`` | 4096 | 42 / 39 |
| ``_unescape_win`` / ``_unicode_clean`` / ``_strip_shell_comments`` | 1024 | 13 / 256 / 184 |

它们不依赖文件系统，故**不需要**随 ``clear_normalize_cache()`` 失效
（后者服务于符号链接 / glob 展开）。入口命令已 clamp 到 ≤ 2048 字符，
缓存按项数有界、实测现场量远低于上限；门禁 ``pure_caches`` 断言容量
与现场量，微基准 ``cache_snapshot`` 一并返回。

### 6.5.3 本机实测（2 个批次共 6 次独立运行取中位数）

容器负载带来可见抖动，故用 6 个样本取中位数并给出全距，不挑好看的单次：

| 读数 | 6.4 后 | 6.5 后 |
|---|---|---|
| 函数调用总数 | 383041 | **119861（-69%）** |
| cProfile 稳态耗时 | 0.311 s | **0.160 s（-49%）** |
| 加速比 vs 最初基线 | 5.246× | **5.90×**（4.939–6.656，与上轮区间重叠） |
| 每命令 | 0.96 ms | **0.83 ms** |
| 最慢命令 | 6.04 ms | **5.66 ms** |
| RAM 峰值分配 | 25.4 KB | **21.6 KB（-15%）** |
| 线程化 4 workers | 慢 1.232× | 慢 **1.364×** |

**如实结论**：加速比区间与上轮重叠（4.939–6.656 vs 5.082–5.338），
基线本身也随容器负载抖动，本轮收益主要是**结构性**的：调用数 -69%、稳态 -49%、
RAM -15%。剩余大头是 23620 次语义必需的 ``Pattern.search``（0.056s
/ 0.160s，35%），其中约一半来自 any_of 判据正则本身；再压需要改判定
语义（禁止）或换进程池 / 向量化（需先解决 IPC 与单 worker 峰值 RAM，
未做）。多线程 / GPU / RAM 三条需求口径不变。

### 6.5.4 守护

- ``--deep``：**2796 条真实载荷**完整 ``score()`` 返回字典逐位一致，
  66.74 s（含 1 条既有 fail-closed 异常两边一致）。
- ``check_perf_hotpath`` 扩到 **12 项**，新增 ``any_of_regex_audit``
  （134838 组逐位反证）与 ``pure_caches``（5 个缓存容量与现场量）。
- ``check_performance_scheduling`` 扩到 **40 项**。

## 6.6 C 层改写与文本外层重构（继续迭代，调用数再降 31%）

第 6.5 节后稳态 cProfile：``Pattern.search`` 23620 次 0.061s（35%，语义
下限）、``_match_patterns_multi`` 0.062s cumulative、``_match_any`` 0.021s、
``safety_redline.py:335`` 生成式 8100 次 0.010s、``str.startswith`` 18840 次、
``re._compile`` 4730 次、``_segments`` / ``_scan_variants`` / ``_mention_spans``
各 0.014 / 0.014 / 0.010s cumulative。本轮针对**可证明等价的 Python 帧**。

### 6.6.1 三项改写

**批量匹配改回文本外层**：视图已是预编译元组，不再需要「模式外层」复用
查表结果。旧版每个模式建一个 ``candidates`` 中间列表并对 unique 做
``lowers[t]`` 字典查询（200 次评分 × 628 模式 ≈ 12.56 万个短列表）；
新版 ``for text in unique`` 把 ``low`` 提为局部变量，每个文本只遍历一次
视图。**guard 判据、``p.search`` 次数、label 追加顺序全部不变**，故逐位等价。

**``_has_unresolved_dangerous_substitution`` 静态化与 C 层化**：
32 元素 ``destructive`` 集合与 ``_PARAM_SUB_RE`` 原在函数体内每次调用重建；
现提为模块级常量。两处生成式改写：

| 原判据 | 新判据 | 等价依据 |
|---|---|---|
| ``any(token.startswith(name + "$(") or ... for name in destructive)`` | ``token.startswith(_DESTRUCTIVE_SUB_PREFIXES)`` | ``str.startswith`` 接受前缀元组时任一命中即 True，严格等价 |
| ``any(ch in token for ch in "-#%:+/[]")`` | ``_PARAM_SUB_OPS_RE.search(token)`` | 字符类正则匹配任一字符即命中 |

**热路径字符串正则预编译**：``_SEGMENT_SPLIT_RE``（``_segments`` 的
``re.split``，2550 次）、``_QUOTED_SUB_RE`` / ``_QUOTED_FINDITER_RE``
（1030 / 460 次）、``is_benign_dev_command`` 的 5 个 IGNORECASE 词边界
判定，全部提到模块级 ``re.compile``。省掉 ``re._compile`` 缓存查表与
``re.split`` / ``re.sub`` / ``re.search`` 的包装调用，flags 与 pattern 逐字不变。

### 6.6.2 等价性证据

- ``c_layer_rewrite`` 门禁（本轮新增）：**2787 条真实载荷 + 2311 个构造
  token、29705 组**逐项反证 —— startswith 前缀元组、字符类正则、预编译
  split / sub / finditer / 5 个 IGNORECASE search 与优化前字符串版**全等价**；
  另守护文本外层结构与接线不被回退。
- ``guard_audit`` 1,637,196 组合反例 0；``any_of_regex_audit`` 134838 组不等价 0；
  真实载荷采样 160×1280 组零漏判；冻结决策 10 条。
- ``--deep``：**2796 条真实载荷**完整 ``score()`` 返回字典逐位一致，
  70.99 s（含 1 条既有 fail-closed 异常两边一致）。

### 6.6.3 本机实测（6 次独立运行取中位数）

| 读数 | 6.5 后 | 6.6 后 |
|---|---|---|
| 函数调用总数 | 119861 | **82331（-31%）** |
| cProfile 稳态耗时 | 0.174 s | **0.151 s（-13%）** |
| ``_match_patterns_multi`` tottime | 0.020 s | **0.015 s（-25%）** |
| 8100 生成式帧 / 18840 startswith / 4530 ``re._compile`` | 存在 | **消失 / 消失 / 退出 top14** |
| 加速比 vs 最初基线 | 5.90× | **6.93×**（5.989–7.559） |
| 每命令 | 0.83 ms | **0.77 ms** |
| 最慢命令 | 5.66 ms | **6.61 ms**（反而略差） |
| RAM 峰值分配 | 21.6 KB | **21.4 KB**（基本不变） |
| 线程化 4 workers | 慢 1.364× | 慢 **1.397×** |

**如实结论**：加速比区间与上轮重叠、最慢命令中位数反而略差、线程化比值
最高跑到 2.204× —— 容器负载抖动已经明显盖过微基准的绝对耗时差异，
**不应把 6.93× 当作稳定提升来宣传**。本轮可复现的收益是结构性的：
调用数 -31%、稳态 -13%、匹配函数 tottime -25%、``re._compile`` 与生成式帧清零。
``Pattern.search`` 仍 23620 次 0.062s（41%），是语义必需下限；多线程 / GPU /
RAM 三条口径不变（GIL-bound 不接线、无张量面、缓存全有界）。

### 6.6.4 守护

``check_perf_hotpath`` 扩到 **13 项**（新增 ``c_layer_rewrite``）；
``check_performance_scheduling`` 扩到 **47 项**，守护文本外层结构、
startswith 前缀元组、字符类正则、预编译常量与门禁接线。

## 6.7 候选模式视图（继续，把 guard 判据本身按文本缓存）

### 6.7.1 定位：剩余搜索的大头不是判定，是判据

把第 6.6 轮的 23620 次 ``Pattern.search`` 按调用来源拆解（包装 view 的
compiled 与 any_re 分别计数），得到一个反直觉的结果：

| 来源 | 次数 | 占比 |
|---|---:|---:|
| **any_of guard 判据正则** | **15830** | **84.5%** |
| 真正跑模式匹配 | 2890 | 15.4% |
| 其它固定正则（benign / token 化等） | ~4900 | — |

即：用了两层的保守 guard 把模式匹配压到 2890 次后，**guard 判据自身**
成了新的热点。而 guard 决策只由 (模式库内容, 抑制快照, 文本) 决定 ——
``low = text.lower()`` 是纯函数，模式库是模块级常量，抑制状态极稀疏变化。
实测 610 次文本调用里只有 **96 个唯一组合**，重复度极高。

### 6.7.2 落地

新增 ``safety_pattern_view.candidate_view(fp, snapshot, critical_labels, text)``，
``lru_cache(512)`` 有界缓存「通过两层 guard 的 ``(compiled, label)`` 元组」，
``candidates_for`` 每次现取抑制快照后命中缓存。

- **顺序 = 原模式库顺序**（逐条过滤），所以 ``_match_patterns_multi`` 的
  label 追加顺序与重复度、``_match_any`` 的「首个命中即 True」都不变；
- 两处热路径不再自己内联 guard，改为遍历候选元组直接 ``p.search(text)``；
- 缓存里的 ``compiled`` 是对全仓唯一编译缓存对象的**引用**，不复制正则；
- 冷路径（miss）把 guard 判据**内联在循环里**，避免每模式一次函数帧 /
  生成器帧；``any_re`` 为 None 时仍退回逐项 ``any``。

### 6.7.3 等价性证据

- 新增 ``candidate_view_audit`` 门禁：**2787 条真实载荷**逐一比对
  ``candidates_for`` 与逐项 guard 判据的候选列表（顺序、内容、长度），
  **不等价 0**；并断言缓存 512 有界、抑制快照变化时候选 14→12（动态性）。
- ``guard_audit`` 1,637,196 组合反例 0；``any_of_regex_audit`` 134838 组不等价 0；
  ``c_layer_rewrite`` 29705 组全等价；真实载荷采样 160×1280 组零漏判；
  冻结决策 10 条。
- ``--deep``：**2796 条真实载荷**完整 ``score()`` 返回字典逐位一致，
  91.84 s（含 1 条既有 fail-closed 异常两边一致）。

### 6.7.4 本机实测（6 次独立运行取中位数）

| 读数 | 6.6 后 | 6.7 后 |
|---|---|---|
| ``Pattern.search`` | 23620 | **7790（-67%）** |
| 函数调用总数 | 82331 | **66951（-19%）** |
| cProfile 稳态耗时 | 0.151 s | **0.124 s（-18%）** |
| 加速比 vs 最初基线 | 6.93× | **9.975×**（7.589–11.679） |
| 每命令 | 0.77 ms | **0.544 ms** |
| 最慢命令 | 6.61 ms | **5.075 ms** |
| RAM 峰值分配 | 21.4 KB | **21.7 KB**（基本不变） |
| 线程化 4 workers | 慢 1.397× | 慢 **1.697×**（串行更快 ⇒ 相对更慢） |
| 候选缓存命中率 | — | **90.4%** |

### 6.7.5 诚实边界：冷文本流会变慢

缓存只在**文本重复**时有利。对「2796 条互不相同的载荷各评分一次」这种
冷流，512 上限不断淘汰、命中率趋近 0，反而多付候选元组构建与缓存维护：

> ``--deep`` 全量等价验证 **70.99 s → 91.84 s（+29%）**。

这是本轮唯一明确的性能回归，且落在**离线一次性验证脚本**上，不影响
交互式/基准循环等重复文本热路径。已尝试把 miss 路径的 guard 判据内联
（冷路径 300 文本局部测量 0.896 s → 0.516 s），但缓存本身的固定开销无法
在冷流下消除。若要消除，需要「见过两次才缓存」的自适应策略，会引入
额外的"已见过"索引与淘汰逻辑，本轮**未做**，留作后续权衡项。

多线程 / GPU / RAM 三条口径不变：GIL-bound 不接线程池（比值升到 1.697×
正是串行侧变快的体现）、无张量面不接 GPU、全部缓存有界且候选元组只持有
共享编译对象引用。

### 6.7.6 守护

``check_perf_hotpath`` 扩到 **14 项**（新增 ``candidate_view_audit``）；
``check_performance_scheduling`` 扩到 **51 项**，守护候选视图模块、
512 上限、接线与门禁存在性；微基准 ``cache_snapshot`` 同步返回候选缓存
命中/未命中读数。

## 6.8 纯变换缓存与大小写冗余消除（继续，稳态再降 19%）

第 6.7 节后稳态：``Pattern.search`` 7790 次 0.063s（47%），其中
``_match_patterns_multi`` 1230 次占 0.035s（复杂风险库模式，语义必需）、
``safe_alternatives.suggest_safe_alternatives`` 1700 次 0.004s、
``_match_any`` 1660 次 0.002s。另有 ``_segments`` 2550 次、
``_mention_spans`` 460 次、``_mask_mentioned_literals`` 250 次重复计算。

### 6.8.1 大小写容错的第二遍 search 是半冗余

``_RULES`` 的 18 条规则全部 ``re.compile(...)`` **不带 IGNORECASE**，
所以 ``suggest_safe_alternatives`` 刻意搜两遍（原文 + ``lower``）做大小写
容错。但当 ``lower == command``（文本本身就是小写）时，第二遍搜的是
**同一个字符串**，而第一遍已未命中 ⇒ 必然同样未命中，严格冗余。

> 实测触发建议的 5 条命令 × 18 规则 = 90 组里，**48 组**属于这种情况
> （10 轮稳态即 480 次冗余 search）。

改为 ``pattern.search(command) or (not same_case and pattern.search(lower))``。
**没有**给规则加 IGNORECASE —— 那会扩大匹配面（如 ``Rm`` 命中 ``\brm\b``），
属于改判定语义，禁止。本变换严格等价，由门禁逐位反证。

### 6.8.2 四个纯变换加有界缓存

| 函数 | 上限 | 稳态现场 | 命中 |
|---|---:|---:|---|
| ``_mention_spans`` | 1024 | 12 | 230 / 242 |
| ``_mask_mentioned_literals`` | 1024 | 11 | 264 / 275 |
| ``_substitution_spans`` | 2048 | 12 | **0 / 12** |
| ``_segment_tuple`` | 2048 | 16 | 2789 / 2805 |

- 四者都只依赖 text 与模块级常量，不读抑制状态 / 文件系统 / cwd，
  无需随 ``clear_normalize_cache()`` 失效；
- ``_segments`` 对外**仍返回独立 list**：缓存不可变 tuple 后做一次浅拷贝，
  split + strip 的成本已省，浅拷贝只分配列表骨架；调用方若修改返回列表
  不会污染缓存（门禁专门断言这一点）；
- ``_substitution_spans`` 稳态命中率 **0** —— 因其唯一调用者
  ``_mask_mentioned_literals`` 已被缓存，内部调用不再重复执行。该缓存
  只为 miss 路径准备，如实记录，不包装成收益。

### 6.8.3 等价性证据

新增 ``pure_transform_audit`` 门禁，**2638 条真实载荷 + 构造文本、13190 组**：

- ``suggest_safe_alternatives`` 完整返回值 vs 优化前内联参考，逐位一致；
- 4 个缓存函数与 ``__wrapped__`` **原始未缓存实现**逐位对照（利用
  ``lru_cache`` 自带的 ``__wrapped__``，直接绕过缓存做参照）；
- ``_segments`` 返回类型仍为 list、追加元素后不影响后续调用；
- 全部缓存容量与现场量断言。

另：``guard_audit`` 1,637,196 组合反例 0；``any_of_regex_audit``
134838 组不等价 0；``c_layer_rewrite`` 29705 组全等价；
``candidate_view_audit`` 2787 载荷不等价 0；真实载荷采样零漏判；
``--deep`` **2796 条真实载荷**完整 ``score()`` 返回字典逐位一致，
88.59 s（含 1 条既有 fail-closed 异常两边一致）。

### 6.8.4 本机实测（6 次独立运行取中位数）

| 读数 | 6.7 后 | 6.8 后 |
|---|---|---|
| ``Pattern.search`` | 7790 | **6630（-15%）** |
| 函数调用总数 | 66951 | **55541（-17%）** |
| cProfile 稳态耗时 | 0.135 s | **0.110 s（-19%）** |
| ``_segments`` tottime | 0.003 s | **0.001 s** |
| ``suggest_safe_alternatives`` search | 1700 | **1220（-28%）** |
| 加速比 vs 最初基线 | 9.975× | **10.985×**（9.351–14.444） |
| 每命令 | 0.544 ms | **0.473 ms** |
| 最慢命令 | 5.075 ms | **4.893 ms** |
| RAM 峰值分配 | 21.7 KB | **21.6 KB** |
| 线程化 4 workers | 慢 1.697× | 慢 **1.865×** |
| ``--deep`` 冷流 | 91.84 s | **88.59 s** |

**如实结论**：加速比区间与上轮大面积重叠（9.351–14.444 vs 7.589–11.679），
容器抖动依旧明显，不把 10.985× 当稳定提升宣传。可复现收益是结构性的：
调用数 -17%、稳态 -19%、search -15%；冷流回归略缓解（91.84 → 88.59 s）
但**仍存在**（相对 6.6 轮 70.99 s 慢 25%），自适应「见过两次才缓存」
策略本轮仍**未做** —— 需要额外的"已见过"索引与淘汰逻辑，会削弱现有
90.4% 候选命中率的可观测性，权衡后留作后续项。

剩余 6630 次 search 中 1230 次（0.045s，41% 总时间）是
``_match_patterns_multi`` 对复杂风险库模式的语义必需判定，不能再压；
多线程 / GPU / RAM 口径不变。

### 6.8.5 守护

``check_perf_hotpath`` 扩到 **15 项**（新增 ``pure_transform_audit``）；
``check_performance_scheduling`` 扩到 **57 项**，守护 same_case 接线、
``_segment_tuple``、掩码缓存与 ``__wrapped__`` 对照门禁存在性。

## 7. 诚实边界

- 本规范是**需求与调度契约**，本轮只做静态设施核对，
  **未在本地环境进行 GPU 真机计时、RSS 曲线采集或 xdist 加速比实测**；
  （当前沙盒无 torch / onnxruntime / CUDA 设备 / pytest-xdist）
- 表内 ~19min→~4min、2.65s→0.33s 等数字来自项目既有注释与文档的历史记录，
  按当时状态读，不作为本轮声明；
- GPU 路径的「可用」以 `available_providers()` 现场返回为准，
  不把 `import` 成功当作设备可用；
- 所有加速默认关闭；未显式启用时，行为与 CPU 串行逐位一致。
- 候选视图按文本缓存, 冷文本流 (如 ``--deep`` 全量 2796 条互不相同的载荷)
  会多付缓存构建与淘汰开销, 实测该离线脚本 +29%; 详见 6.7.5 节。
- 两层 guard 依赖 ``re._parser`` 这一 CPython 内部 API；模块已对
  ``ImportError`` / 解析异常 / op 结构变化做"空 guard → 必跑正则"降级，
  且由 ``guard_audit`` 的全量反证与 ``--deep`` 逐位对比守护，但换
  Python 实现或大版本后仍应重跑这两项验证。
- 第 6.1 节的加速比/线程化比值/峰值内存均为**本机本次运行**观察值，
  3 次独立运行取中位数，不代表跨机器承诺；`--baseline` 是本地过程产物
  （优化前 `safety_score.py` 快照），不进仓库，等价性在门禁内由逐位参考实现独立守护。
