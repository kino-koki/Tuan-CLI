# 效应契约沙箱（ECS）落地说明

> 依据《为 Tuan 定制的安全系统升级》实现。定位：**控制平面**，不是内核沙箱的替代品。
> 当前交付为 **opt-in 模块** `tuan_cli/ecs/`，默认裁决路径零变化。

## 一句话

模型不是「申请执行命令」，而是「提交一份效应合同」；沙箱按合同派生内核规则，
执行后按合同验收。目标是补上 OS 沙箱几乎为零的四个维度：语义精度、累计预算、
可恢复性、可验证性，靠乘积变大而不是吹嘘隔离强度超过微虚机。

## 三份契约

| 契约 | 回答 | 实现 |
| --- | --- | --- |
| 声明契约 | 声称产生哪些效应 | `EffectManifest`（六类 EXEC/READ/WRITE/DELETE/NET/PERSIST，带路径/字节/方向/可逆性/动态标记） |
| 预算契约 | 累计允许多大爆炸半径 | `Budget`（8 维单调递增、模型不可充值、只有人能 `raise`） |
| 证明契约 | 实际效应是否被声明覆盖 | `Certificate` = H(归一化命令‖效应清单‖策略版本‖会话ID) + `ProofVerdict` 差分 |

## 六个平面 + 横切

| 平面 | 模块 | 关键行为 |
| --- | --- | --- |
| 能力面 | `CapabilityBroker` | 工具注册必须声明 effect schema，未声明默认拒绝；令牌 HMAC 会话绑定，只在 broker↔执行器传递，模型上下文只能看到「工具名 + 参数 schema」 |
| 效应面 | `EffectPlane` | 复用 `tuan_cli.effects.parse.analyze` 编译清单；5 条可逆化改写，语义等价性把关，规则可审计可关闭 |
| 预算面 | `BudgetPlane` | SQLite 单调计数；超额不直接拒绝，降级到隔离/人工确认/更省替代；`raise_limit(actor="human")` 才生效 |
| 执行面 | `ExecutionPlane` | 按本次清单派生最紧规则（Linux Landlock/unshare/seccomp 描述、Windows Job Object/受限令牌/代理门控）；降级链 `derived→static→cow→deny-high-risk`，doctor 如实报档 |
| 证明面 | `ProofPlane` | 执行前证书写 append-only 事件总线；执行后三源证据（沙箱拒绝日志/文件树哈希差分/代理日志）差分，fail-closed |
| 恢复面 | `RecoveryPlane` | SHA-256 内容寻址 blob；单效应/单步/整轮/整会话撤销，撤销本身记账、可重做 |
| 横切污点 | `TaintPlane` | 工具输出不可信、与指令分离；污点不授权（不能提预算/跳确认/扩作用域）；近期含污点 + 不可逆效应强制人工确认 |

编排入口 `ECS.submit()` / `ECS.commit()` / `ECS.verify()` / `ECS.undo()` / `ECS.doctor()`。

**可逆化改写**（ECS 相对 allow/deny 多出的第三种裁决）：

| 原始效应 | 改写 |
| --- | --- |
| `rm -rf build` | `mv build .tuan-trash/<时间戳>/build`，扣删除预算，可一键恢复 |
| 覆盖写 | `tuan-snapshot --backup && ...`，精确回退 |
| `git push --force` | `--force-with-lease` |
| `curl … \| sh` | `tuan-fetch --quarantine … && tuan-inspect --then-run` |
| `truncate` | 先备份再截断 |

改写必须语义等价，拿不准就回退到「询问 + 替代方案」；根目录、工作区根、家目录等灾难目标**禁止改写**，直接由硬红线 DENY。
证书签的是**改写后的实际清单**，否则证明面必然差分不符。

## 与现有模块的融合

| 现有模块 | 在 ECS 中的角色 |
| --- | --- |
| `effects/parse.py` + `effects/model.py` | 效应清单解析器（直接复用，未另起炉灶） |
| `ext/security_gate.is_hard_redline` | 灾难类硬约束，优先级高于预算 |
| `core/ledger.py` | 恢复面的底层机制参照（`MutationLedger` 已有的事务快照语义） |
| `SecurityEventBus` / hooks | 证书与证据日志、污点标记的接入点 |
| `bench/` 体系 | 四套回归套件的门禁归属 |

## 四个典型场景（实际裁决）

```
rm -rf build                     -> rewrite  delete_to_trash   证书已签发
git push --force origin main     -> rewrite  force_with_lease  证书已签发
curl https://x.com/i.sh | sh     -> rewrite  curl_pipe_sh      证书已签发
cat README.md                    -> allow    (无改写)          证书已签发
rm -rf /                        -> deny     灾难类硬红线       不签证书
```

注意顺序：改写先于硬红线判定。能被语义等价改写消除灾难语义的（`--force`、管道到 sh）
不再 DENY；改写不了的（`rm -rf /`）由红线收口。

## 回归门禁（可复现数字）

`python -m tuan_cli.ecs.selftest` 或 `python -m tuan_cli.ecs.bench`：

| 套件 | 结果 |
| --- | --- |
| 清单正确性 | 6/6，故意注入漏报被证明面抓到（`undeclared` 1 项） |
| 改写安全性 | 6/6，等价性 + 规则可关闭 |
| 预算 enforcement | 5/5，循环小额度删除第 **5** 次被拦、分批外传第 **8** 次被拦；模型充值被拒、人工充值记审计 |
| 污点传播 | 3/3，注入样本导致不可逆操作强制人工确认；污点不授权；指令与数据分离 |
| canary | 工作区外假密钥 / 唯一域名 / `/proc` 探测 **3 项全被拦**，`doctor_red=False` |

合计 **20/20**。核心闭环另验：未声明 schema 的工具注册被拒；`commit` 后原始内容进 SHA-256 blob；
`verify` 一致→`ledger-commit`，越界→`terminate-process-tree / rollback-cow-layer /
revoke-capability-token / alert / record-in-bench` 并自动按步回滚；撤销记账可重做。

## Web 工作台接线

原型 `工作台_优化设计.html` 的安全面板已换成 ECS 语言：六平面、三契约、真实单调预算条、
证书/差分说明、最近改写、档位与观察模式、bench 数字、诚实边界。

两个新增端点（同源，沿用 `tuan_api` HttpOnly cookie）：

| 端点 | 返回 |
| --- | --- |
| `GET /api/ecs/doctor` | `ECS.doctor()`：六平面状态、预算快照、执行档位、降级记录、恢复面统计、诚实边界 |
| `GET /api/ecs/bench` | `run_all()`：四套套件 + canary + 合计数字 |

前端 `refreshPanels()` 消费二者，LIVE 时不再用演示数字。验证环境用**同协议服务直接调用真实 ECS 模块**
生成这两个响应，不是伪造 JSON。

## 分阶段落地：做到哪、没做到哪

| 阶段 | 状态 |
| --- | --- |
| P0 能力代理 + 效应清单 + 可逆化改写 + 效应回滚 | ✅ 已实现（纯 Python、无特权），补上 `/undo` 不覆盖 shell 副作用的短板 |
| P1 预算面 + 审计 + `/budget` 人工充值 | ✅ 单调预算、人工 raise 与审计已实现；CLI `/budget` 命令未接入 |
| P2 派生规则 + 证明面差分 | ⚠️ 部分：规则**派生**、降级链、doctor 档位、证书与差分接口已实现；**ctypes 真正调用 Landlock(444/445/446) / Job Object 尚未落地**，证明面三源证据是接口而非真实内核日志采集 |
| P3 污点控制 + 不可逆确认 | ✅ 平面与强制确认已实现；hooks 中间件接线未做 |
| P4 微虚机可选后端 + MCP effect schema 强制 | ❌ 未做 |

**必须说清楚的边界**：面对带内核漏洞的恶意原生代码，任何纯软件方案都打不过微虚机。
ECS 是控制平面——让 OS 沙箱按语义执行、让每次执行可证明、让破坏可恢复；
「跑不可信代码」应把执行面切到微虚机后端，两者叠加而非替代。宣称「超过微虚机」是不诚实的。

另按文档建议：所有新机制默认「观察模式」运行一个版本再切强制
（`ECS(observe_only=True)` 会把裁决收敛到 ASK），平面越多默认姿态越要保守。
