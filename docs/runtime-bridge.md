# 运行姿态信号桥（v63）：让制动器真的接到传感器上

> 统一门禁：`python scripts/check_runtime_bridge.py --json`
> 变异回归：`python -m pytest tests/test_runtime_bridge.py -q`
> 接线验收：`python scripts/day1_verify.py --only bridge`

## 这一轮修的是「最像完成、其实没完成」的那个缺口

v62 把 `ExecutionGate` 接进了 `ToolExecutor` 主链，姿态预算、能力租约、委托链、
彩排都能裁决。但 `PostureBudget` 的触发口只有显式 `observe_bleed()` —— 也就是说
**真实的安全子系统失血不会自动流进来**。审计写入失败仍在累加计数、隔离后端仍会
降级到 `local`、doctor 仍会 WARN，而执行闸门姿态永远是 `normal`，照跑不误。

这正是仓库自己那句「检测是传感器，不是制动器」没闭环的后半段：v62 装好了制动器，
v63 把线接上传感器。

## 信号源是真实只读探测，不是门禁里手敲的

`core/execution_gate.py::ingest_runtime_signals()` 消费
`core/runtime_posture.py` 的既有探测（doctor 用的同一真值源）：

| 真实读数 | 失血信号 | 权重 |
|---|---|---|
| `audit_failures()` 审计写失败计数 | `audit_write_failed` | 3 |
| `audit_replayed_count()` 证据重放 | `evidence_chain_broken` | 4 |
| `audit_dropped_count()` 审计丢弃 | `probe_timeout` | 1 |
| `effective_isolation_backend()` 后端/可用性 | `isolation_degraded` | 2 |

设计纪律：

- **水位去重**：计数只登记 `n - prev` 个增量事件，不因每次工具调用反复刷屏；
- **按真实次数计分**：两次新的审计失败 = 两次 3 分失血，而不是一次 3 分；
- **节流**：隔离后端探测可能试运行 bwrap，只在首次 + 每 30s 跑一次；
- **fail-soft**：探测抛错返回空，既不把「读不到」伪造成失血，也不把它当健康证明；
- **显式要求非 local 却退到 local / 后端不可用**才记隔离降级，与 doctor WARN 同口径，
  不因默认 `auto` 探测安静而误报；
- **裁决锁**：`threading.RLock` 保护「桥接 + 姿态裁决 + 租约消耗 + 证明包写入」，
  只读并行路径下 16 线程并发不撕裂证据链。

## 可复核证据

`scripts/check_runtime_bridge.py` 通过 monkeypatch **真实信号源**（而非调用
`observe_bleed`）验证完整因果：

1. 读数为 0 → 不误报、姿态 normal、证明包绿；
2. 审计失败计数升到 2 → 姿态自动 `degraded`，`ToolExecutor` 的
   `registry.dispatch` **未被调用**、tool 消息 `status=denied`；
3. 计数不变 → 水位去重，不再追加姿态记录；
4. 计数继续升 → 自动 `fail_closed`，仅 diagnostic 例外；
5. 恢复仍必须 `recover(reason, reviewer)` 显式复核；
6. 证明包内存链与 `python -m tuan_cli.core.decision_dossier --verify FILE` 离线
   CLI 结论一致；
7. 探测抛错 fail-soft；16 线程并发 16 条 decision + 16 条 effect，链校验绿。

## 顺带清掉的云端 CI 真红项

按**云端 `ci.yml` 的原样步骤**本地复跑，确认 `python -m mypy tuan_cli` 在
mypy 2.5.0 下仍有约 400 项历史存量错误（127 文件），云端该步骤确实判红。
**不宣称全量归零**：仓库用 `scripts/mypy_gate.py --check` 的单调基线门禁
（450 项存量 / 0 新增）卡住新增，`ci-final.yml` 已替换裸 mypy 步骤，但受
`workflow` scope 限制尚未落地云端。本轮修掉的是其中几处真实运行时隐患：

- `web/frontend.py` 用 `dir()` 探测未定义名 → 改为 `globals().get`；
- `core/_os_guard_entry.py` 独立执行脚本缺 `Optional` 导入 → 补齐；
- `workflow/engine.py` 复用 `except ... as e` 的变量名 → 语义化改名；
- `tools/cua/router.py` 把内置 `callable` 当类型注解 → 换 `Callable`；
- `tools/cua/quality_gate.py` 往 `list[Finding]` 塞 dict 的真 bug → 改回 `Finding`，
  并消除 `ast.arg` / `ast.alias` 循环变量混用。

## 接线点

```
core/execution_gate.py            ingest_runtime_signals / RLock 裁决
core/decision_dossier.py           --verify 离线 CLI
scripts/check_runtime_bridge.py   统一门禁 (--json / --check)
tests/test_runtime_bridge.py      变异回归
scripts/day1_verify.py            bridge 组
scripts/cua_ci.sh                 第 36 步
.github/workflows/ci.yml          Gate - runtime signal bridge
scripts/fixes/ci-final.yml        终态一致性同款
```

## 诚实边界

- 桥接只搬运**可观测增量**：进程内计数、后端可用性；不宣称覆盖内核级出网或
  所有 OS 级故障；
- 姿态默认进程内状态，重启归零；v87 起可显式 `gate.seal()` 封存并用 `restore_from_seal()` 延续，未封存时不假装跨进程持久；
- `PostureBudget` 的权重与阈值是工程默认值，不是形式化安全证明；
- 闸门不替代 L0–L3 滤网、硬红线、OS 级隔离；证明包证明链没被改写，
  不证明运行时没绕开写入口；
- 无第三方审计 / 外部红队。


## v64 后续: 云端 CI 长期红项的根因收口

本轮不新增方向, 而是把 v63 查出的云端真红项按根因修掉, 门禁口径一律未放宽:

- **numbers gate**: `_normalize` 被多个检测层重复调用, 每次对同一批相对路径
  token 做 `os.path.realpath`。2,497 条矩阵实测约 1,878s, 超过 CI 单面 1200s
  上限, 门禁拿到 `{"error": ...}` 而非安全指标。加有界 `(text, cwd)` 键缓存 +
  `clear_normalize_cache()` 后全量 93s 跑完, 七项数字与归档逐字一致
  (bypass 0 / FP 3 / all_disaster_blocked True)。等价性 120 条 DIFF=0。
- **OTLP SDK 静默丢数据**: exporter 自带重试且不抛异常, 只返回 FAILURE;
  新增 `_ResultReportingExporter` 回报结果, `send()` 失败真落盘。
- **类型债**: 同口径 mypy 403 → 343, `mypy_gate.py --check` 0 新增,
  全仓 ruff 0 错误。裸 `mypy tuan_cli` 仍红, final workflow 待 `workflow` scope。

详见 `CHANGELOG.md` v64 条目。

## v66 后续: 历史类型债第二轮真实收口

同口径裸 `mypy tuan_cli` (mypy 2.5.0) **343 → 221** (-122 项), 单调基线显式
`--update` 推进到 221 防止回退, `mypy_gate.py --check` 0 新增, 全仓 ruff 0 错误。
修法按 `(文件, 错误码)` 聚类逐项改真实注解 / 真实运行时防御, 不使用
`# type: ignore` 批量掩盖: `computer_use` 的变量复用与平台专属 ctypes 名字、
`switch_drill` 的 HTTPServer 动态属性与 hybrid None 防御、`workflow/backends` 的
`_llm` 回调契约差异 (显式 `cast`) 与引擎扩展槽类级声明、`office/selftest` 的
None 索引降级、`mainmenumixin` 的 mixin 宿主字段声明、测试桩 `_Cfg` 字段对齐。
**边界不变**: 裸 `mypy tuan_cli` 仍判红 (221 项历史存量), 云端
`Type check (mypy)` 仍红, final workflow 受 `workflow` scope 限制待落地。
详见 `CHANGELOG.md` v66 条目。

## v67 后续: 干净环境复跑抓出的真 Bug 与类型债第三轮

同口径裸 `mypy tuan_cli` **221 → 210**, 基线显式 `--update` 到 210,
`mypy_gate.py --check` 0 新增, 全仓 ruff 0 错误。三个真运行时问题:

- `code_diagram._handler` 参数 `type` 遮蔽内建 → `except` 里 `type(e)` 二次抛
  TypeError 逃出异常处理; 改 `e.__class__.__name__` + 6 项回归测试
  (`tests/test_code_diagram_regression.py`)。
- `architecture_diagram` 的 `n`/`deps` 跨循环复用不同形状; `src_path` 的
  `Path|str` 联合改 `Optional[Path]`。
- `cua/cli.py` 同名 `verify` import 冲突 + `r` 八种形状复用 → 专用名。
- `ui/plain_console.py` 类级 `_file` 声明, 消除干净环境的 has-type 新增错误。

**边界不变**: 裸 mypy 仍 210 项存量, 云端 `Type check (mypy)` 仍红,
final workflow 受 `workflow` scope 限制待落地。详见 `CHANGELOG.md` v67 条目。

## v68 后续: 跨平台导入硬崩收口 + 模拟 Windows 门禁

云端 Windows portable subset 长期判红, 日志端点被平台策略 403 拦死。本轮改用
可复现的本地手段: `sys.meta_path` finder 屏蔽 `resource/fcntl/termios/pwd/grp`,
真 import 18 个关键模块; 定位到 `core/sandbox_provider.py` 顶层裸
`import resource` 零使用点却让 `sandbox_provider` / `fused_sandbox` 在 Windows
直接崩, `ecs/strongbox.py` 同形。修后 18 个模块全绿; `strongbox` 的 rlimits
仍走既有 `try/except` 如实记 unavailable。新增
`scripts/check_windows_import.py` (动态模拟 + ast 模块级 import 静态防回退),
注回裸 import 判红、恢复判绿, 已接入 `day1_verify` 的 `win_import` 组与 final
workflow 的 `Gate - windows import simulation`。**边界不变**: 不等于云端 Windows
job 已转绿 (具体报错拿不到, 不猜), final workflow 受 `workflow` scope 限制待落地,
裸 mypy 仍 210 项存量。详见 `CHANGELOG.md` v68 条目。

## v69 后续: 类型契约第四轮真实收口

同口径裸 `mypy tuan_cli` **210 → 187** (-23), 基线显式 `--update` 到 187,
`mypy_gate.py --check` 0 新增, 全仓 ruff 0 错误。修的是「真实形状与注解不符」:
`ThicknessSpec(TypedDict)` 消除 `boundary.py` 6 项连锁幻影报错;
`BoundaryGate` 不再把 None 塞进平台集合; `model_refresh.entry` 改扁平
`dict[str, Any]`; `cua/config.params` 显式 `dict[str, Any]`;
`backends/workflow` 的 Any 返回 / register 返回类型 / engine 注入槽。
真跑验证 (runner/gate、reconcile、from_config、build_all_backends、68 项 pytest)
全绿。**边界不变**: 裸 mypy 仍 187 项存量, final workflow 受 `workflow` scope
限制待落地。详见 `CHANGELOG.md` v69 条目。

## v70/v71 后续: 工具规格契约批修与真 Bug 候选收口

同口径裸 `mypy tuan_cli` **187 → 133 (v70) → 105 (v71)**, 基线显式
`--update` 到 105, `mypy_gate.py --check` 0 新增, 全仓 ruff 0 错误。
v70: 26 个工具模块的 `_TOOL_SPECS` 显式 `Callable[..., str]` 契约,
`SandboxExecResult` 的 strongbox 证据字段从 setattr 升级为 dataclass 字段。
v71 三个真运行时隐患: `cua_bridge` restorative 注入的 None 坐标、
`office_regions._editor` 的 None part 导致 `zip.read(None)`、
`video_token_pipeline` 的 `BytesIO(None)` 异常驱动; 另修变量复用形状、
同名 verify import、一批 no-any-return 收窄。**边界不变**: 裸 mypy 仍
105 项存量, final workflow 受 `workflow` scope 限制待落地。详见
`CHANGELOG.md` v70/v71 条目。

## v72/v73 后续: 形状谎言批修与 3 个真 Bug 收口

同口径裸 `mypy tuan_cli` **105 → 62** (-43), 基线显式 `--update` 到 62,
`mypy_gate.py --check` 0 新增, 全仓 ruff 0 错误。v72: `NodeSpec` /
`LangSpec` / `ImageSearchProfile` 三个 TypedDict 消掉注解自相矛盾,
混合值 result / 变量复用 / 延迟注入槽 / 25 项 no-any-return 局部注解收窄。
v73 三个真运行时 Bug: `TextLocator.signature()` 的 `self.nodes`、
VAE handler 的裸 Latent (引擎 `tuple(out)` 会崩)、浏览器校验的 `and values`
短路返回 `[]`; 新增 `tests/test_v73_runtime_contracts.py` 7 项回归。
**边界不变**: 裸 mypy 仍 62 项存量, final workflow 受 `workflow` scope
限制待落地。详见 `CHANGELOG.md` v72/v73 条目。

## v74 后续: 契约诚实与隐式条件收口

同口径裸 `mypy tuan_cli` **62 → 44** (-18), 基线显式 `--update` 到 44,
`mypy_gate.py --check` 0 新增, 全仓 ruff 0 错误。真 Bug:
`CoCreate.confirm` 缺 artifact 守卫; 抽象基类 `SandboxProvider.run` 契约
改 `str | list[str]`; `os_guard` 隐式条件与 CapEff 解析显式化; 一批混合值
形状与 `no-any-return` 收窄; 5 项新回归。**云端 4 红根因已用 workflow
差异核实**: 3 个 Python job 红在裸 mypy 步骤, Windows portable subset 缺
`--basetemp`, 均随 final workflow 闭合。**边界不变**: 裸 mypy 仍 44 项存量,
final workflow 受 `workflow` scope 限制待落地。详见 `CHANGELOG.md` v74 条目。
