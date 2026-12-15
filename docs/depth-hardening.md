# 从"广度"到"深度"：三处名义能力的真实实现

针对"模块广度开大、深度没有"的批评，本轮先做**可复算的浅层诊断**，再挑
生产链路上真正"名义有能力、实际是占位"的三处做实，并配可复现回归。
不改模块数量、不加新特性面。

## 一、诊断口径（不靠印象）

对 `tuan_cli/**/*.py` 做 AST 扫描，统计：

| 信号 | 全仓数量 | 判定 |
|---|---|---|
| 函数体只有 `...` | 39 | 多数是抽象基类/Protocol 契约（`core/loop_provider.py`、`core/sandbox_provider.py`、`ports/kaos/kaos.py`），设计内 |
| 函数体只有 `pass` | 20 | 多数是 UI 钩子/`_NoRedirect` 等设计内 no-op |
| 公开函数直接返回常量/空容器 | 17 | 部分是合理的默认属性，部分是**假实现** |
| 含 `TODO/FIXME/XXX` 词的行 | 265 | 绝大多数是路径名/历史注释/中文"待办"词 |
| 真实 `# TODO` / `# FIXME` 注释 | **3** | 且 2 处是"todo 状态集合单一真源"的说明 |

结论：这个仓的问题**不是没写完的 TODO 堆积**，而是少数"看起来有、其实是
字符串桩或空壳"的能力。所以本轮不堆模块，只把这类点位挖出来做实。

## 二、三处深化

### 1. OTLP 磁盘兜底重放（`ports/telemetry/otel.py`）

- 原来 `retry_disk_events()` 是 `return` 空壳，而 `save_to_disk()` 会把导出
  失败的事件写成 JSONL —— **只进不出**。`EventSink.retry_disk_events()`
  和抽象基类 `TelemetryTransport` 都把这个契约定义好了，却没有真实现；
  `transport.py` 里甚至早就躺着 `RETRY_BACKOFFS_MS = (1000, 4000, 16000)`。
- 现在：严格 JSONL 解析（复用 `is_telemetry_primitive` / `is_telemetry_number`
  同一套线协议约束）→ 64 条/批 → 按 `RETRY_BACKOFFS_MS` 三档退避重试 →
  成功行移除、失败行带 `_attempts` 写回 → `os.replace` 原子替换 →
  畸形行与超过 3 次重放的行分别计数丢弃，避免兜底文件永久卡住。
- `save_to_disk` 与重放共用 `_disk_lock`，杜绝"重放读-导出-写回"与
  `send` 失败 append 交错导致丢事件；文件 IO/退避走 `asyncio.to_thread`，
  不阻塞事件循环。`last_retry_stats` 给出 `read/sent/failed/batches/
  dropped_malformed/dropped_exhausted/ok` 可断言证据。
- `ok` 严格定义为"确有事件投递成功且无失败残留"，单纯清理畸形行不算健康。

### 2. 本地小模型旁听的真实推理管线（`effects/advisor.py`）

- 原来 `LocalModelAdvisor.review()` 即使 `available=True` 也 `return None`，
  源码注释直白写着"真实实现应在此处做一次量化推理"。这是安全判定链上
  一个**有名无实的第二意见**。
- 现在：模型包约定（`model.onnx` + `vocab.json` + 可选 `calibration.json`）
  全部本地文件、不下载不联网；缺件/缺运行时在 `reason` 里点名，
  `available=False`（不拿名字冒充能力）。
- 完整管线：确定性词表分词 → `input_ids` padding + 后果 one-hot(6) +
  12 维可判定性/裁决元数据 → ONNX 会话按输入名匹配喂入 → 温度缩放
  softmax 校准 → 低置信度转 `ASK` → `deny`/`ask` 才输出 →
  墙钟超时（daemon 线程 + join）→ 任何异常/超时/非有限 logits 一律
  保守降级为 `None` 或 `ASK`。模型输出 `allow` 视为没说话，
  `fusion.with_advisor` 的单调钳制仍是唯一放松防线。
- 支持注入 `infer_fn` 接自定义推理后端，测试用它锁定整条管线。

### 3. CDP 导航历史（`tools/browser_cdp.py`）

- 原来 `back()` 用 `Page.navigate` 到 `location.href`（其实是刷新），
  `forward()` 直接 `return "已前进"` —— **向用户虚报成功**，
  `_eval_history(delta)` 忽略 delta 返回当前 URL。
- 现在走 CDP 标准协议 `Page.getNavigationHistory` +
  `Page.navigateToHistoryEntry`，对 `currentIndex`/`entries`/`id` 做形状校验；
  越界返回"已到导航历史边界"，CDP 异常返回可读错误，绝不谎称成功。
  `_eval_history` 保留兼容入口但返回真实目标项 URL。

## 三、证据

新增 3 个测试文件（`tests/test_otel_replay.py`、
`tests/test_effects_model_advisor.py`、`tests/test_browser_cdp_history.py`），
共 35 项用例，覆盖：严格解析拒绝非 primitive / 非有限数、分批与二次落盘
膨胀、退避次数、原子写回无 tmp 残留、SDK 分支、`EventSink` 委托、
特征确定性、温度校准、低置信度收紧、allow 无权放松、超时/异常降级、
fusion 单调钳制、CDP 畸形历史与边界不虚报。

生成物同步：`scripts/failopen_inventory.txt` 由 `--emit` 重生成
（430 行，未解释命中 0）；`docs/DOC_ALIGNMENT.md` 按 `--emit` 刷新
（`py_lines 294671→295044`、`test_files 576→579`，现行文档漂移仍 0）。

顺带修了一处**测试自身的环境适配缺陷**：`tests/test_ports_telemetry.py`
在 import 时无条件把 `tempfile.tempdir` 指向项目内 `.pytest-tmp`，
注释声称是为 Windows/共享 `%TEMP%` 的 stale junction 规避；在容器里反而
让 pytest 9 的 basetemp 属主校验把该模块 26 项整体判 ERROR。
现在只在 `os.name == "nt"` 时启用该覆盖，Linux/CI 走系统 tempdir。

## 四、如实保留的边界

- `LocalModelAdvisor` 只有在本机确实装了 `onnxruntime`（或注入
  `infer_fn`）且模型包齐全时才 `available=True`；本沙箱没有这些运行时，
  因此**默认仍是 keyword 旁听**，本轮实现的是推理管线本身，不是"模型已上线"。
- 三处深化都不改变对外命令面、配置键与插件契约；
  `readme_numbers --check` 与 `verify_doc_numbers` 的数字真值未受影响。
- AST 诊断里剩余的 `...` / `pass` / 常量返回项，多数是抽象契约或设计内
  no-op（如 `_NoRedirect.redirect_request` 返回 None 以阻断 3xx 跟随），
  本轮未动；若后续要做"深度清单"，应以"是否有可验证证据"逐项判定，
  而不是按信号数量一刀切。
