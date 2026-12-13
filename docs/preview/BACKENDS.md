# 全后端完善落地说明

> 承接前两轮（ECS 安全系统、协作空间），把散落的「后端」收编成同一套
> 可插拔契约，并补齐当时**如实列出的未做到项**。
> 交付为 opt-in 包 `tuan_cli/backends/` + `tuan_cli/space/` 两个新模块。

## 一句话

仓库里「后端」散在六处：workflow 节点、ECS 执行面、审计、Provider、Web API、
协作调度。这轮做成统一注册表（20 个后端 / 2 条降级链），
九组验收 **65/65**，工作台新增「后端」面板直连真实模块。

## 补齐了哪些「未做到」

| 上轮遗留 | 本轮 |
| --- | --- |
| workflow 的 llm/plugin/knowledge 是 `_not_configured` 占位 | 8 类 handler 全接真实后端；贯通工作流端到端跑通 |
| ECS P2 只到规则派生描述，ctypes Landlock/Job Object 未落地 | `LandlockBackend` 真调 syscall 444/445/446（**只在子进程 preexec**，不锁主进程）；Windows Job Object 后端；四档降级链如实报档 |
| 证明面三源证据是接口而非真实采集 | `EvidenceCollector` 真采文件树哈希差分 / 代理日志 / 沙箱拒绝日志，产出可直接喂 `ProofPlane.verify` 的 observed |
| P4 微虚机可选后端未做 | `MicroVMBackend` 检测 firecracker / cloud-hypervisor / qemu，**未安装如实不可达** |
| 审计失败被吞（优化 P1-9） | `AuditBackend`：DENY/ISOLATE 写失败阻断执行、ALLOW 才放行、`audit_failures>0` 拒绝 YOLO、doctor 给修复命令 |
| 密码学非等价降级仅日志警告（P1-8） | `CryptoBackend`：缺 cryptography 一律拒绝，除非显式开关+理由，doctor 非零退出信号 |
| 63 家只有两套适配器、能力矩阵缺失（P1-6） | `ProviderMatrixBackend`：由 `provider_catalog` **代码生成** 63 行五维矩阵，契约 0 error，如实标 **2 个原生适配器 / 61 个 base_url 预设**，不虚报 |
| Web 的 /api/* 多为硬编码字典 | `APIBackend`：统一路由，已注册端点全由真实模块产出，未注册 404，零伪造响应 |
| Orchestrator 单进程 JSON 无跨进程锁 | `DAGStore` 迁进 SpaceDB 同一份 WAL：DAG 校验 / 断点恢复 / 指数退避 / 失败子树闭包回滚 / `BEGIN IMMEDIATE` 跨进程锁 |
| 触发器只产计划、headless 执行未做 | `HeadlessTriggerRunner` 消费 approved 与低风险自动过 gate 的 planned，`waiting_human` 绝不消费 |
| TeamGroup 与 Space 两个「团队」语义未合并 | `KeyRingVault` 门面把 HMAC grant / TTL / 轮换 7 天宽限 / nonce 防重放 5 分钟 / challenge-response / max_uses 映射进 Space.grant；**未改原文件名**，doctor 如实说明 |

## 统一契约

```python
Backend.name / tier / capability
Backend.healthcheck() -> Health(available, reason, detail)   # 只探测，不产生副作用
BackendRegistry.register(b, chain) / best(chain) / doctor()  # 选档记降级，绝不静默
```

`build_everything()` 一次装齐；`doctor()` 汇总 20 后端、2 链路、8 handler、
Provider 契约、审计/密码学/API 状态与诚实边界。

## 九组验收（65/65）

```
workflow_all_handlers   10/10  8 handler + 贯通 code+database 端到端
execution_chain          6/6   五档 healthcheck / best 降级记录 / doctor
landlock_ctypes          6/6   ABI 探测 / 主进程未被锁 / 子进程 preexec
cow_and_evidence         7/7   真实文件树差分 / 三源证据 / observed
audit_failclosed         6/6   DENY 阻断 / ALLOW 放行 / 拒绝 YOLO / 修复命令
provider_matrix          6/6   63 家代码生成 / 契约 0 error / 不虚报原生
crypto_gate              5/5   缺依赖拒绝 / 显式开关+理由 / 未评审标注
api_unified              6/6   9 路由真实模块 / 404 / 零伪造
space_orchestration     13/13  DAG 校验 / 断点恢复 / 子树回滚 / headless / KeyRing
```

`python -m tuan_cli.backends.selftest`（连跑两次均 65/65，无特权、纯标准库、离线可复现）。
ECS `20/20`、协作空间 `53/53` 仍绿。

## 工作台接线

新增 dock「后端」面板 + 两个同源端点（沿用 `tuan_api` HttpOnly cookie）：

| 端点 | 返回 |
| --- | --- |
| `GET /api/backends/doctor` | 20 后端健康度、2 链路首选档位与降级数、Provider 契约、API 路由、诚实边界 |
| `GET /api/backends/bench` | 九组套件 + 65/65 合计 |

LIVE 实拍：后端 20、bench 65/65、Provider 63、路由 9、链路
`execution` 降级 2 档→`static-sandbox`、`proof`→`evidence-3source`；
手机端抽屉内可交互，无横向溢出、无 JS 错误。

## 诚实边界（本轮仍没做）

- Landlock/Job Object 真调用**只在子进程**生效；当前验证内核 ABI 不可达，
  chain 如实降级到 `static-sandbox`，没有假装 derived 生效。
- MicroVM 未安装即不可达；Office(docx/xlsx/pptx) 区域定位仍未实现。
- `core/orchestrator.py` 原 JSON 语义**保留未删**，新 DAGStore 并存；
  `core/team_group.py` 未改名，通过 KeyRing 门面与同一份 WAL 库并存。
- Provider 原生适配器仍是 2 个（anthropic / openai_compat），
  gemini/vertex/bedrock/azure/mistral 原生适配器未补；矩阵标的是能力等级，不是新适配器。
- 安全 backlog 的 P0 三件事（默认出网姿态、三平台基准、/undo 口径）
  **未改仓库默认值**；三平台 CI、外部红队、≥30 非平凡任务、覆盖率/变异/fuzz、
  375 工具 tiering、`tuan migrate` 增强属于后续 backlog。
- 三条最值钱资产未触碰：API 契约快照（471 条/9 面）、README 数字机器生成+CI 校验、
  十语种 key 零漂移门禁；`doctor()` 里明确列出。

下一步按价值排序仍是：改默认姿态 → 三平台出完整数字 → /undo 口径对齐实现，
再谈补原生适配器与组织层。这轮先把「后端」从零散实现收敛成可体检、可回归、
可如实报档的一层。
