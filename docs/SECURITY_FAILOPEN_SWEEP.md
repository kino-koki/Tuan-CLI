# 「异常即放行」全局扫荡（独立提交 · 可独立 review / 回滚）

> 对应 0.5.5 review 的两条即时动作：
> 「把这次 fail-closed 当模板，全局扫一遍 `except: ... return allow` 这类路径」、
> 「安全修复必须单独成 commit/PR，附回归测试 + 前后对比，不允许混在发布提交里」。
>
> 本提交**只含安全判据修复、专项回归与扫描门禁**，不含 UI、发布件或文档数字校准。

## 1. 为什么单独提交

v0.5.5 的两处 fail-closed（`_is_mcp_dangerous` / `_is_hard_redline`）被埋进
1,699 文件、+437k 行的发布提交，无法独立 review、独立回滚、独立引用。
本轮把它们连同新修的 8 处一起做成**一个独立提交 + 一个专项测试文件 +
一个可进 CI 的扫描门禁**。

## 2. 前后对比（逐条）

| 位置 | 修复前（异常时） | 修复后 |
|---|---|---|
| `core/tool_executor.py::_redline_in` | `return False`（放行所有写入内容/工具参数） | `return True`，按红线拒绝 |
| `core/tool_executor.py::_security_gate_check` · SecurityGate 构造失败 | `gate = None`，当作「没有这道闸」继续 | 统一 `fail_closed:security_gate` 拒绝 |
| 同上 · 策略引擎异常 | 吞异常继续 | `fail_closed:security_policy` |
| 同上 · 硬红线判据异常（run_shell） | 吞异常继续 | `fail_closed:hard_redline_engine` |
| 同上 · 路径校验异常 | 吞异常继续 | `fail_closed:path_safety` |
| 同上 · MCP 注入扫描异常 | 吞异常继续 | `fail_closed:mcp_injection_guard` |
| `ext/security_gate.py::decide_shell` 打分库异常 | `severity="none"` 降级继续（按低风险） | `_DENY` + critical |
| `ecs/planes.py::EffectPlane.is_hard_redline` 引擎异常 | `pass` 后回落到 2 条正则 | `True`（按红线处理） |

统一拒绝载荷由 `_fail_closed_denied()` 生成，reasons 一律带
`fail_closed:` 前缀，便于审计检索、独立 review 与独立回滚；正常路径不放宽
（专项回归里有 3 条 healthy-path 断言）。

## 3. 全局扫描门禁

`python scripts/scan_failopen.py --check --emit`

- AST 全量扫 `tuan_cli/**/*.py` 的 except 处理器，收集**返回放行方向**的
  `return`（False / None / 0 / `[]` / `{}` / `''` / `allow` / `safe` / `none` /
  `benign` / `pass` / `ok` / 空容器）：现场 **532 处**。
- 安全判据模块清单 `JUDGEMENT_FILES`（34 处命中）内，每条必须解释：要么
  处理体带 fail-closed 标记，要么在 `EXEMPTIONS` 里按 `(文件, 函数)` 逐条
  登记理由。其余模块只登记不判红，避免 533 处噪声淹没真问题。
- 豁免都写明语义，例如 `_all_benign()` 异常返回 `False` 表示「非全良性」
  （拒绝方向）、`safe_join()` 返回 `None` 由调用方按不可用拒绝、
  `_scan_embedded_secrets()` 返回 `None` 表示无补充裁决而既有判据继续。
- 现场：**未解释命中 0**，`--check` exit 0。清单写
  `scripts/failopen_inventory.txt` 供复核。

## 4. 回归

- `python -m pytest -q tests/test_failopen_sweep.py` — **15/15**：0.5.5 两处
  保底不回归、8 处新修逐条注入式故障、healthy path 不放宽、令牌畸形拒绝。
- 既有安全回归 9 个文件 **253 passed**（含 `test_fail_closed_regressions`、
  `test_no_silent_except_security`、`test_safety_redline_bypass`、
  `test_mcp_security`、`test_effects_layer` 等）。

## 5. 仍属于「后续」，未在本提交冒充已完成

review 里「要真正上新档次」的五项，本轮**只做了第 6 条即时动作**（全局扫荡 +
独立提交流程），其余如实保留在待办：

1. 语义/结构化判定（AST 级 shell 解析或小模型 judge 作为并列判据）——未做
2. 三平台完整基准（Linux/macOS 实机、存档不再有 error）——未做
3. 外部红队 / 公开绕过挑战——未做
4. 改默认姿态（出网默认允许、无强后端降级 local）——未改
5. 学习层对抗评估（投毒、漂移、回放、冷启动等价性）——未做

发布层也仍未解决：主线 0.5.5 的加固不在任何 GitHub Release / PyPI 发行件里，
`pip install tuan-cli` 拿不到；验证请用 `pip install git+...@<commit>` 或等下一个 tag。
