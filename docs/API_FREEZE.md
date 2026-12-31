# API 冻结声明 (API Freeze)

> 状态: **已冻结 (FROZEN) @ v0.5.5** · 生效版本: **v0.3.4** (2026-11-03) · 冻结准备增强: **v0.5.5** (2026-12-06)
> 策略: 语义化版本 (SemVer) + 冻结期治理 + **机器可读契约快照**
> 口径澄清: 这里的「冻结」指契约面快照进入冻结期（由 `scripts/api_contract.py --check` 守护），
> **不等于公共 API 冻结**；项目仍处 `0.x` 未冻结阶段（见 `TUAN.md` / `VERSION_POLICY.md`），
> 当前代码版本 **0.5.6**，`1.0` 仍预留给 API 真正冻结之时。
> 门禁: `python scripts/api_contract.py --check` (契约快照漂移即失败)

## 冻结范围

以下公共 API 面自 v0.3.4 起进入冻结期。**破坏性改动**（移除 / 改签名 /
改语义）需走 **deprecation window**：先在新版本标记弃用（`DeprecationWarning` +
CHANGELOG 声明），保留至少 **1 个小版本**（如 0.3.x → 0.4.x），方可移除。

### 1. 包级导出 (`tuan_cli/__init__.py`)
- `Kernel`, `Plugin`, `plugin`, `ServiceContainer`, `MiddlewareEventBus`
- `__version__`, `APP_NAME`, `CLI_NAME`

v0.5.5 修掉了「纸面契约」问题：此前本文档声明冻结了 5 个内核符号，
`__all__` 里却只有 3 个。现改为 **PEP 562 惰性导出**（`import tuan_cli`
保持极轻，真正 `from tuan_cli import Kernel` 时才解析 `core.kernel`），
`__all__` 与声明逐项对齐。`scripts/api_contract.py --check` 会持续校验这一致性。

### 2. 安全引擎判定函数 (`tuan_cli/ext/safety_redline.py`)
签名冻结，语义冻结（危险度分档 ALLOW / RED 可确认 / HARD 永不自动）：

| 函数 | 语义 |
| --- | --- |
| `is_hard_redline(cmd) -> bool` | 永不自动执行的灾难命令 |
| `is_redline(cmd) -> bool` | 需用户确认的高危命令 |
| `is_extreme(cmd) -> bool` | 极高危档 |
| `has_dangerous_recursive_rm(text) -> bool` | rm -rf 危险目标 |
| `has_recursive_rm(text) -> bool` | rm -rf 任意目标 |
| `has_force_push(text) -> bool` | git force push |
| `has_win_recursive_delete(text) -> bool` | Windows 递归删除 |
| `has_system_shutdown(text) -> bool` | 关机/重启 |
| `has_rsync_delete_target(text) -> bool` | rsync --delete 危险目标端 |
| `has_auth_overwrite(text) -> bool` | 认证文件覆盖 |
| `is_benign_dev_command(cmd) -> bool` | 良性开发命令（降噪） |

### 3. 自动决策系统 (`tuan_cli/core/auto_mode.py`)
- `AutoModeClassifier` 类与 `assess(tool_name, tool_args) -> RiskAssessment` 方法
- `RiskAssessment` 数据类 (`level` / `reason` / `tool_name` / `matched_pattern` /
  `auto_approve` / `needs_confirm` / `rule_source`)
- `RiskLevel` 枚举 (SAFE/LOW/MODERATE/HIGH/CRITICAL)、`AutoModeRule` 数据类
- `assess_tool_risk` / `is_auto_approvable` 模块级便捷函数
- `TOOL_BASELINE_RISK` 工具基线风险表、`YOLO_EQUIVALENT_MODES` / `is_mode_yolo_equivalent`
- 语义: **倒数第二道防线**，完全本地、极低占用（纯 Python，无外部模型依赖），
  仅对 RED 级可确认命令给出本地决策建议；硬红线永不自动执行。
- **不越级护栏**: 自动决策的 `auto_approve` 绝不能放行安全引擎判定的红线命令。
  `PermissionPolicy.decide()` 在 auto_approve 放行前用 `ext.safety_engine.is_redline`
  兜底 fail-closed（安全引擎不可用时降级为需确认）—— AutoModeClassifier 自带正则
  远弱于安全引擎，无此护栏会在 `_hardening_confirm` 之前越级放行
  （rsync --delete / killall -9 -1 / dd / chmod -R 000 / mkfs / fork bomb 实测可绕）。

### 4. 内核插件协议 (`tuan_cli/core/kernel.py`)
- `@plugin` 装饰器参数 (`name` / `version` / `provides` / `requires`)
- `Plugin` 基类 `activate` / `deactivate` 生命周期
- `ServiceContainer` 注册/解析语义（懒工厂、类型安全、依赖注入）

### 5. CLI 命令名与斜杠命令
- 主命令名 (`tuan` 及子命令树) 与 `/slash` 命令名为用户脚本依赖面，冻结。
- 新增命令允许；重命名/移除走 deprecation window。

## 6. Web API 端 (冻结候选面, v0.5.5)

`tuan_cli/web/server.py` 的 `/api/*` 端点此前**完全不在冻结声明里**——
124 个端点 (含 20 个 /api/mediaengine/*) 此前只有代码、没有清单、没有快照，删掉一个端点功能测试也可能全绿。
现把它列为 **1.0 前的冻结候选面**，基线见 §7。

**冻结的表面**（其余内部结构不冻结）：

| 契约项 | 冻结值 / 规则 |
| --- | --- |
| 端点集合 | 95 条 `METHOD /api/path`，清单由 `docs/API_ENDPOINTS.md` 自动生成，只增不改 |
| API 主版本 | `v1`，响应头 `X-Tuan-API-Version`；破坏性变更必须升 `v2` 并走 deprecation window |
| 契约格式版本 | 响应头 `X-Tuan-Contract`，值来自 `tuan_cli.api_contract.CONTRACT_SCHEMA_VERSION` |
| 探测端点 | `GET /api/meta`（免 token，只返回版本/鉴权模式/基线路径，不涉会话与文件） |
| 成功载荷 | `{"ok": true, ...}`；**不得移除 `ok`** |
| 错误载荷 | `{"ok": false, "error": "<message>", "code": "<稳定错误码>", "request_id": "<12位hex>"}`，统一 JSON，不再出现 HTML/连接重置；`code`/`request_id` 为**只增字段**，`ok`/`error` 形状不变 |
| 错误码集合 | `tuan_cli.web.server.API_ERROR_CODES`（`UNAUTHORIZED` / `FORBIDDEN` / `NOT_FOUND` / `METHOD_NOT_ALLOWED` / `BAD_REQUEST` / `PAYLOAD_TOO_LARGE` / `INTERNAL_ERROR` 等），由 HTTP 状态码集中映射，只增不改 |
| 请求 ID | 响应头 `X-Tuan-Request-Id`（每请求唯一），错误载荷同值；用于日志关联，不进成功载荷 |
| 弃用信号 | 已登记弃用的端点自动带 `X-Tuan-Deprecated: since=...; remove_in=...` 与 `X-Tuan-Deprecation-Window: active\|expired`（见 §7.1） |
| 未知端点 | JSON `404 {"ok": false, "error": "not found"}`（不是 HTML 501） |
| 未实现动词 | `PATCH` / `TRACE` / `HEAD` 返回 `405` + `Allow: GET, POST, PUT, DELETE, OPTIONS` + 同一错误 envelope（其余未定义动词仍由标准库返回 501） |
| preflight | `OPTIONS /api/*` → `204` + `Allow` + 版本头，无 body |
| 请求体 | 上限 10 MiB；超限 `413`，畸形 `Content-Length` `400`；**非 JSON body 仍返回 `{}`**（既有客户端依赖，冻结后不得改） |
| 鉴权 | `/api/auth/*` 与 `/api/meta` 免 token，其余 `/api/*` 一律需要 cookie 或 `X-Tuan-Token`；GET/POST 同源校验不变 |
| 异常兜底 | 未捕获异常统一 `500` JSON + 服务端日志，不再让连接直接断开 |

`GET /api/meta` 让旧客户端在冻结后能主动协商版本；版本信息只走响应头与
该端点，**不污染任何既有载荷形状**，因此 v0.5.5 的这些加固对现有前端零破坏。

## 7. 契约快照与 CI 门禁

自然语言声明不会在 CI 里报警。冻结的前提是把下面九个面变成机器可读基线：

| 面 | 条目数 (v0.5.5) | 来源 |
| --- | --- | --- |
| `web_api` | 95 | `web/server.py` 的 `do_*` 分派（静态 AST） |
| `package_exports` | 8 | `tuan_cli/__init__.py` 的 `__all__` |
| `config_schema` | 21 | `config.schema.json` 顶层 `properties` |
| `plugin_contract` | 42 | `core/kernel.py` 公共类/方法签名 |
| `safety_redline` | 11 | `ext/safety_redline.py` 冻结判定函数签名 |
| `cli_surface` | 96 slash + 95 子命令 | `SLASH_COMMAND_NAMES` + `build_parser()` |
| `tool_protocol` | 282 | `tools/tiers.py` 的 `CORE_TOOLS` / `DEFERRED_TOOLS` / `EXPOSURE_MODES` |
| `persistence_formats` | 19 | `memory/sessions.py`、`security_auditor.py`、`web/_common.py` 的落盘字段 |
| `ecosystem_bridge` | 15 | `ecosystem/detect.py` 常量 + 桥接模块固定文件名 |

合计 **684 条 / 9 个面**（`python scripts/api_contract.py --check` 的「未变条目」同值；
按 `core_tool:` / `deferred_tool:` / `exposure:` 前缀展开计数）。§9 与 CHANGELOG 里
「9 面 471 条」是当时的推进记录，**当前值一律以本表与快照为准**。
后三个面即 ROADMAP §2 / 评审清单 D 组此前标注
「0.x 内仍可调整」的部分，v0.5.5 已全部快照化（见 §8）。

```bash
python scripts/api_contract.py --check     # CI 门禁: 删除/改签名/文档漂移 -> exit 3
python scripts/api_contract.py --update    # 显式推进基线 + 重生成端点清单
python scripts/api_contract.py --json      # 打印现场契约
python scripts/api_contract.py --report    # 兼容性体检 (tuan doctor 同源)
tuan doctor --json                         # 含 API 契约体检项
```

- 基线文件：`bench/api-contract.json`（随仓库版本走，review 时 diff 可见）
- 人读清单：`docs/API_ENDPOINTS.md`（**自动生成，禁止手改**，`--check` 校验漂移）
- 治理：**只增不改**。新增端点/导出/键/方法允许；删除或改签名判为破坏性，
  CI 直接红。要推进基线必须显式 `--update` + CHANGELOG 记录 + deprecation window。

### 7.1 deprecation window 的可执行化 (v0.5.5)

「先标弃用、保留至少一个小版本、再移除」此前只是一句自然语言。现在它有
唯一合法入口与机器校验：

```bash
# 1) 登记 (只能登记**现存**条目; 必须带 reason 与 CHANGELOG 锚点)
python scripts/api_contract.py --deprecate web_api "POST /api/old" \
    --since 0.5.5 --remove-in 0.6.0 \
    --reason "由 /api/new 取代" --changelog "CHANGELOG.md [0.6.0]"

# 2) 在代码里发 DeprecationWarning + CHANGELOG 公告, 跨一个小版本观察
python scripts/api_contract.py --deprecations     # 查看登记与窗口状态

# 3) 到 remove_in 之后删除条目, 再 --update 推进基线
python scripts/api_contract.py --check            # 此时不再判红, 只列出移除项
python scripts/api_contract.py --update
```

| 情形 | 门禁结果 |
| --- | --- |
| 未登记就删除 | **红** (`breaking`) |
| 已登记但同 `0.5.x` 周期内删除 | **红** (`breaking`) |
| 登记缺 `reason` / `changelog` | **红** (窗口不成立) |
| `remove_in` 未跨小版本 (如 0.5.5 → 0.5.9) | 登记即拒绝 |
| 跨小版本且已到 `remove_in` | **放行**, 报告列入 `deprecated_removals` |

- **登记即生效（运行时闭环）**：登记不再只是一份 JSON。`_json()` 会查弃用索引，
  给命中的端点**自动**加 `X-Tuan-Deprecated` / `X-Tuan-Deprecation-Window`
  响应头；`/api/meta` 暴露 `deprecations` 计数。窗口 `active` 表示还在过渡期，
  `expired` 表示已到 `remove_in`、应该清理。不用逐个端点手写
  `DeprecationWarning`，也不会改任何载荷。
- `--diff` 输出人类可读的基线 vs 现场差异表（按契约面分组，含新增/删除/
  按窗口移除），可直接贴进 PR；`--check` 仍是唯一判红入口。
- 登记文件：`bench/api-deprecations.json`（`.gitignore` 有例外，随仓库走）
- 起算口径：`0.5.5` 登记 → 最早 `0.6.0` 移除；`docs/CHANGELOG` 的
  `[Unreleased]` 公告已发布
- 窗口判定见 `tuan_cli.api_contract.deprecation_window_satisfied`，
  回归用例见 `tests/test_api_deprecation.py`

### 7.2 正式冻结仍需人签字

本 §7 把 **9 个面**机器化并标为「冻结候选面」（含 §8 补齐的 D 组三面）。
`docs/API_FREEZE_REVIEW.md` 列出转正前必须逐项确认的内容：
D 组三面已快照化、已配删除检测与兼容性回归，但仍需维护者逐项确认**语义**
（不只是路径/字段名），并走完过渡期。代码不会自动宣布冻结。
- 纸面漂移检查：`docs/API_FREEZE.md` 声明冻结的导出/函数若实现里不存在，
  `--check` 同样判红（v0.5.5 修掉的那类问题不允许再出现）。
- 兼容性测试：`tests/test_api_contract.py` 覆盖旧配置可读、旧插件签名可用、
  版本头 / meta / 404 / 405 / 413 / OPTIONS 的实际 HTTP 行为。

## 8. D 组三面补齐（工具协议 / 持久化格式 / 生态桥接）

ROADMAP §2 曾把以下三项标为「0.x 内仍可调整」，评审清单 D 组据此要求
「补快照或明确排除」。v0.5.5 选择**补快照**，不做排除：

### 8.1 工具协议 (`tool_protocol`, 282 条)
权威来源 `tuan_cli/tools/tiers.py`：`CORE_TOOLS`（最小开发闭环工具名）、
`DEFERRED_TOOLS`（长尾工具名）、`EXPOSURE_MODES`（`--tools` 档位键）、
`DEFAULT_EXPOSURE`。`extended` 档运行时派生，不静态列入。
工具名是模型与脚本的调用面，改名/删除会让既有调用失效。

### 8.2 记忆与账本格式 (`persistence_formats`, 19 条)
| 文件 | 字段来源 | 条数 |
| --- | --- | --- |
| `~/.tuan/sessions/<id>.jsonl` | `SessionStore.append` 的固定列 | 2 |
| `security-audit.jsonl` | `AuditRecord.to_dict()` 全部列（含 HMAC 链 `prev_hash` / `record_hash`） | 13 |
| `<workspace>/.tuan/web_sessions.json` | `web/_common.py::_serializable()` 返回字典 | 4 |

**口径修正**：最初按内存里的 `_SESSIONS[sid]` 取键，会把 `forked_from`
误列成磁盘字段 —— `save_sessions()` 经 `_serializable()` 时它会被丢弃。
现以 `_serializable()` 为唯一权威，测试
`test_runtime_object_fields_excluded_by_serializable` 锁住这一行为。
运行时对象字段 `lock` / `agent` 同理不列入。

### 8.3 生态桥接格式 (`ecosystem_bridge`, 15 条)
权威来源 `tuan_cli/ecosystem/detect.py` 的模块级路径/键名常量
（`const:` 前缀）+ 桥接模块里的固定文件名（`file:` 前缀，如 `SKILL.md`）。
改 `.claude` / `.mcp.json` / `mcpServers` 这类名字，会让第三方按旧标准
放置的技能、Agent、MCP 配置读不到。

顺带做了一次**魔数收敛**：此前 `.mcp.json` / `mcpServers` / `mcp.servers`
散落在 `detect.py`、`mcp_import.py`、`cmd_ecosystem.py` 三处硬编码，
现统一为 `detect.py` 的 `CLAUDE_MCP_CONFIG` / `CLAUDE_MCP_ROOT_KEY` /
`MCP_SERVERS_KEY`，三个模块复用同一常量。行为不变，但契约终于有单一权威
来源。`tests/test_api_contract_expanded.py` 断言三处不再有硬编码字面量。

### 8.4 仍待人工确认
快照化 ≠ 宣布冻结。评审清单 D 组现在标记为「已快照化、待语义确认」，
签字前不能把 §6 / §8 的「冻结候选面」改成「冻结面」。

## 9. 后续完善轮次（v0.5.5 内，未发布）

| 轮次 | 内容 | 结果 |
| --- | --- | --- |
| A | 补齐 ROADMAP §2 / 评审清单 D 组三面 | 契约从 6 面 367 条 → **9 面 471 条**；顺带收敛生态魔数、修正 web_sessions 落盘字段口径（见 §8） |
| B | deprecation window 运行时闭环 + `--diff` | 登记自动下发弃用响应头；`/api/meta` 暴露登记计数；差异报告可供 PR review |
| C | 结构化错误码 + 请求 ID | 49 处既有错误出口集中在 `_json` 一处自动获得 `code` / `request_id`；成功载荷零改动 |

三轮都遵守「**只增不改**」：没有删除任何既有端点、字段或签名，
也没有改动 `{"ok": ...}` 载荷的既有键。新增测试分别见
`tests/test_api_contract_expanded.py`、`tests/test_api_deprecation_runtime.py`、
`tests/test_api_error_codes.py`。

## 非冻结区

- 内部模块（`safety_normalize` / `safety_patterns` 内部函数与模式表）：可自由演进，
  仅需保证上方判定函数的外部语义不变（新增拦截面允许，放宽需评估）。
- 模式库内容（`_CRITICAL_PATTERNS` 等）：**允许追加**（收紧安全），
  **移除需记录**（可能放宽安全）。
- UI / TUI / 桌面端内部结构：不在冻结范围。
- **预览工作台扩展端点**（`docs/preview/README.md` 所列 `/api/ecs/*`、`/api/space/*`、
  `/api/freehand/*`、`/api/org/*`、`/api/completion/*`、`/api/backends/*`）：由预览层的
  同源扩展服务提供，**未注册进 `web/server.py` 的 95 端点冻结面**，不纳入 §7 快照，
  也不受「只增不改」约束；将来若要转正，需显式 `--update` + CHANGELOG + deprecation 流程。
- Web 服务端**内部实现**（owner 方法、SSE 事件类型细节、前端 HTML）：不在冻结范围；
  冻结的是 §6 列出的 HTTP 表面。`/api/*` 内部新增字段允许，删除既有字段需评估。

## 模式库维护约定

- 新增模式请同步补 `tests/` 回归用例（参考 `tests/test_safety_redteam_scoring.py`）。
- `label` 是用户本地黑名单减负 (`tuan safe reduce <label>`) 的匹配键，
  改动 label 会影响既有用户的减负声明，谨慎处理。
- 正则需考虑 ReDoS：避免嵌套 `[^\n]*` 等灾难回溯形态；超长输入由
  `_COMMAND_MAX_LEN` / `_MATCH_LINE_MAX` 护栏兜底。

## 依据

- 「所有命令完全不绕过」的 1.0 目标要求判定面稳定可依赖，冻结是前提。
- 分层安全栈：**自动决策 (本地) → 硬红线 (永不自动)** —— 前者是后者的减负层，
  不可越级放行硬红线，不可被外部状态绕过。
- ROADMAP 阶段二「引入契约测试」要求冻结面有兼容性断言且 CI 强制；§7 即落地。
