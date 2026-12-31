# Tuan-CLI CUA 升级层 v5：从「能跑」到「能集成、能接模型」
> 历史快照：本文记录当时状态，不是当前基线；当前真值见 `docs/DOC_ALIGNMENT.md` 与 `README.md` 生成块。

> v4 把 harness 侧遗留项全做完。v5 处理的是最后一层现实问题：
> **补丁能不能真的进上游仓库**——打包配置、上游测试基线、模型侧链路的
> 可复现证明、归因与变更记录。全部有真实验证，不是纸面声明。

## 一、v5 增量

| 项目 | v4 | v5 |
|---|---|---|
| 模块数 | 38 | **40**（+`provider_smoke.py`、`packaging_check.py`） |
| 单元测试 | 228 | **255**（+27 v5） |
| MCP 工具 | 18 | **20**（+`cua_provider_smoke`、`cua_packaging`） |
| CLI 开关 | 15 | **17** |
| 严格门禁 | 38 文件 0/0 | **40 文件 0/0** |
| 上游测试基线 | 未验证 | **378 项复跑通过** |

### 1. 真实模型侧链路跑通（可复现）
`provider_smoke.py` 用 stdlib `http.server` 在 `127.0.0.1` 起真实 HTTP 服务，
端到端验证三条链路，不依赖外网：
- **视频**：H.264 编码帧 → `video_url` 载荷 → `OpenAICompatibleVideoProvider` → HTTP 请求；
  服务端确实收到 `video_url` 部件（`saw_video_part=True`），native=True
- **SSE 流式 planner**：`OpenAICompatibleStreamPlanner` 收到 3 个 chunk
  （`click 10 20` / `type "hello"` / `done`）
- **视觉定位**：`OpenAICompatibleBackend` 返回 (123, 45, conf 0.9)
- 配置接线 `make_video_pipeline(config)` 也确认为真实 provider

这才让「接上支持原生视频/音频的模型即可端到端跑，无需再改 harness」
从承诺变成可复现事实。

### 2. 打包就绪
上游 `pyproject.toml` 已有 `[tool.setuptools.packages.find] include = ["tuan_cli*"]`。
`packaging_check.py` 用等价语义校验：40 个 .py、包名 `tuan_cli.tools.cua`、
命中 include 规则、无缺失 `__init__.py`、无未匹配包 → **ok=True**。
独立版无上游打包元数据时明确返回 `applicable=False`（不是失败）。

### 3. 上游测试基线 + 一处真实修复
补齐上游 `[dev]` 测试依赖后复跑 **378 项**关键安全/契约/平台/红线测试：
`test_ast_scan` 39、`test_platform_portability` 238、`test_api_contract` 30、
`test_source_hygiene_and_rules_engine` 16、`test_failopen_sweep`+
`test_no_silent_except_security` 17、`test_safety_redline_bypass` 14、
`test_safety_redline_fix` 9、`test_secret_scanner` 15，**全部通过**。

其中发现上游既存失败：
`test_core_audit_chain_has_no_silent_except` 报
`tuan_cli/sandbox/manager.py:410` 与 `:457` 两处静默吞异常（与 CUA 补丁无关）。
v5 给这两处补显式日志（`strongbox_on_local` 读取降级用 debug，
`EvidenceLog` 写入失败用 warning），仅日志、不改行为；
该组由 **1 failed / 16 passed → 17 passed**，用上游自己的 `_silent_sites`
权威判定复验为空。

### 4. 归因与变更记录
- `NOTICE` 新增第 33 条：CUA 升级层自研声明、设计借鉴来源指向 README 归因节、
  明确不宣称复刻厂商模型侧机制、记录上游两处日志修复
- `CHANGELOG.md [Unreleased]` 新增「CUA 电脑操作 Agent 升级层」与
  「核心审计链静默吞异常」两个条目
- CI 增加 v5 套件、provider smoke、packaging 检查、上游关键回归

## 二、验证总账

| 项目 | 结果 |
|---|---|
| 单元（v1–v5 合并） | **255 OK**（7 按平台 skip） |
| 真机（Xvfb :99） | **12 OK**（含桌面评测 4/4、原生控件树、H.264 管线、探针拦截） |
| 严格门禁 | 40 文件 **0/0** |
| 契约 | `cua-api-1.0` verify 全项 ok（20 工具 / 13 ACP 方法 / 17 CLI 开关） |
| provider smoke | 4 条链路真实 HTTP 跑通，3 次请求，video_url 已送达 |
| 打包 | upstream include `tuan_cli*` 命中，ok=True |
| 上游关键回归 | **378 项全通过**，0 项与 CUA 相关失败 |
| 干净解压验收 | 独立版 + 补丁叠加两条路径全通过 |

## 三、边界（仍然诚实）

- `model_native_video`、`model_native_audio`、`internal_activation_access` 仍为 false，
  属于所接模型的外部依赖；v5 证明的是**载荷、协议与链路**已就绪。
- 真机验证在 Xvfb（真实 X11 协议栈，无 WM/AT-SPI），故用 X11 原生控件树。
- 桌面评测为自建 4 任务集，非 OSWorld 官方任务与评分器。
- 上游关键回归是 378 项，**不是 558 个测试文件的全量套件**；
  本环境无 setuptools，未真实构建 wheel，打包结论基于对上游配置的等价校验。
- 上游 0.5.x 公共 API 未冻结是上游版本策略；`api_frozen=True` 仅指本层契约。
