# 绝对墙钟断言清单

> 由 `python scripts/wallclock_inventory.py --emit` 生成, 请勿手改。
> 真值来自 AST 扫描 `tests/test_*.py`；登记基线在 `bench/wallclock-inventory.json`。

## 为什么登记而不是全改

`pytest_baseline_gate` 曾如实抓到一次 flaky：`assert elapsed < 2.5` 被 CI 负载抖动顶破，同 commit 重跑转绿。该处已改为**同进程实测串行基准**的比值判据 `parallel_ok`（见 `tests/test_subagent_parallel.py` 与 `tests/test_subagent_parallel_timing.py`）。

但「哪些绝对上界会受负载抖动影响」属于各测试的实现语义，本门禁不擅自改写它们。做法是**显式登记 + 棘轮**：新增一条绝对断言必须`--update` 入库并接受评审，减少项同样需人工 `--update` 推进。

**准则**：
- 宽松上界型（如「错误路径 <10s」「不应等满 20s」）抖动余量很大，绝对断言合理；
- 相对性证明型（并行 vs 串行、优化前后、缓存命中前后）应改用同机实测基准的比值判据，共同负载会同比例作用于两组，比值稳定，且真回归（比值≈1）仍判红 —— 抗抖动不等于放宽检出能力；
- 数据字段/容差比较（下表 `data` 类）不是墙钟测量，不受负载影响。

## 现场真值

| 项 | 值 |
|---|---:|
| 登记总数 | 32 |
| wallclock（真实耗时测量） | 28 |
| data（字段/容差） | 4 |

## 明细

| 文件 | 行 | 类别 | 表达式 | 上界 |
|---|---:|---|---|---:|
| `tests/test_b3xv_nonprocess_semantics.py` | 201 | wallclock | `elapsed` | 1.5 |
| `tests/test_b3xv_nonprocess_semantics.py` | 232 | wallclock | `time.monotonic() - t0` | 1.5 |
| `tests/test_b6_mcp_capabilities.py` | 174 | wallclock | `time.time() - t0` | 0.15 |
| `tests/test_code_anim_render.py` | 760 | data | `abs(s["nodes"]["bg"]["avg_ms"] - 1.0)` | 1e-06 |
| `tests/test_config_error_fastfail.py` | 43 | wallclock | `elapsed` | 1.0 |
| `tests/test_config_error_fastfail.py` | 105 | wallclock | `elapsed` | 3.0 |
| `tests/test_cron_panel.py` | 58 | wallclock | `elapsed` | 1.0 |
| `tests/test_cron_runner.py` | 198 | wallclock | `elapsed` | 3.5 |
| `tests/test_cron_schedule_jump.py` | 66 | wallclock | `elapsed` | 0.1 |
| `tests/test_cron_schedule_jump.py` | 73 | wallclock | `time.monotonic() - t0` | 1.0 |
| `tests/test_external_engines.py` | 272 | wallclock | `elapsed` | 10 |
| `tests/test_fast_io_tools.py` | 75 | wallclock | `wall_parallel` | 0.45 |
| `tests/test_git_context_perf.py` | 111 | wallclock | `elapsed` | 0.5 |
| `tests/test_git_context_perf.py` | 137 | wallclock | `elapsed` | 5.0 |
| `tests/test_intent_router.py` | 278 | wallclock | `elapsed_ms` | 5.0 |
| `tests/test_intent_router.py` | 288 | wallclock | `elapsed_ms` | 3000 |
| `tests/test_ipc_client_robustness.py` | 49 | wallclock | `elapsed` | 10 |
| `tests/test_ipc_client_robustness.py` | 74 | wallclock | `elapsed` | 20 |
| `tests/test_ipc_client_robustness.py` | 91 | wallclock | `elapsed` | 10 |
| `tests/test_mediaengine_polish.py` | 99 | data | `abs(a.duration - 0.05)` | 1e-09 |
| `tests/test_mediaengine_polish.py` | 147 | data | `j2.result["assets"][0]["metadata"]["duration"]` | 0.021 |
| `tests/test_offline_detection.py` | 36 | wallclock | `elapsed` | 2.5 |
| `tests/test_safety_confirm_and_alert.py` | 195 | wallclock | `elapsed` | 1.0 |
| `tests/test_safety_score_cache.py` | 45 | wallclock | `elapsed` | 3.0 |
| `tests/test_sandbox.py` | 92 | wallclock | `elapsed` | 12.0 |
| `tests/test_slogan_mapping.py` | 569 | wallclock | `elapsed` | 300 |
| `tests/test_slogan_mapping.py` | 593 | wallclock | `elapsed` | 80 |
| `tests/test_subagent_isolation.py` | 111 | wallclock | `elapsed` | 2.5 |
| `tests/test_subagents_bg.py` | 126 | wallclock | `elapsed` | 4.0 |
| `tests/test_subagents_bg.py` | 222 | wallclock | `time.time() - start` | 3.0 |
| `tests/test_superagent.py` | 1294 | data | `row["elapsed"]` | 0.5 |
| `tests/test_tui_statusline.py` | 129 | wallclock | `t._sl_next - time.monotonic()` | 3.5 |

新增未登记项由 `verify_doc_numbers.check_wallclock_inventory()` 在 CI 里判红。
