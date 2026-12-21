# API 正式冻结 · 评审清单

> 状态: **待评审**（候选面已机器化，尚未宣布冻结）
> 适用范围: `docs/API_FREEZE.md` §6「Web API 端（冻结候选面）」转正
> 配套: `docs/API_FREEZE.md`、`docs/ROADMAP.md`、`VERSION_POLICY.md`、
> `bench/api-contract.json`、`bench/api-deprecations.json`

## 为什么需要这张纸

机器侧已经就绪：9 个契约面共 684 条进了快照，删除/改签名会被 CI 拦下，
deprecation window 有了可执行登记，兼容性测试与 `tuan doctor` 体检都在跑。

但**「把候选面宣布为冻结面」是一个向后兼容承诺**，不是代码能替维护者做的
决定。冻结后：

- 破坏性变更只能升 MAJOR（`1.0 → 2.0`）；
- 旧配置、旧插件、旧客户端脚本必须继续可用；
- 端点语义（不只是路径字符串）不能悄悄变。

所以下面每一项都需要**人确认**，代码只负责在确认之后持续守住。

## A. 机器侧验收（可一键跑，必须全绿）

```bash
python scripts/api_contract.py --check       # 684 条未变 / 0 破坏性 / 文档未漂移
python scripts/api_contract.py --deprecations # 弃用登记为空或每条都带公告
python scripts/api_contract.py --diff        # 基线 vs 现场差异 (贴进 PR)
python scripts/verify_doc_numbers.py         # 版本/数字/学习机/契约总门禁
python scripts/check_version_policy.py      # SemVer 一致性
python -m mypy tuan_cli                     # 类型检查
python -m pytest tests/ -q                  # 全量回归
tuan doctor --json | grep api_contract      # 兼容性体检 = ok
python scripts/api_contract.py --json > /tmp/contract.json
```

- [ ] A1 契约门禁绿（9 个面 / 684 条），`breaking` 为空，`doc_drift` 为空，
      `declaration_drift` 为空
- [ ] A2 全量测试 0 失败；mypy 0 问题
- [ ] A3 `tuan doctor` 的 `api_contract` 项为 `ok`
- [ ] A4 `docs/API_ENDPOINTS.md` 与快照一致（自动生成，禁止手改）；
      `--diff` 报告里 9 个面全部 0 删除
- [ ] A5 `bench/api-contract.json`、`bench/api-deprecations.json` 均已入库
      （9 个面全部在基线里；`tests/test_api_contract_expanded.py` 可核）
      （`.gitignore` 有专门例外，不被 `bench/*.json` 吞掉）

## B. Web API 表面（§6，逐项确认语义而非只看路径）

- [ ] B1 95 个端点的**路径 + 动词**清单已逐条过目，没有临时/调试端点混入
      （混入的先走 deprecation 登记，不要直接删）
- [ ] B2 成功载荷 `{"ok": true, ...}` 与错误载荷 `{"ok": false, "error": ...}`
      确认不再变更；`ok` 字段不移除
- [ ] B3 `X-Tuan-API-Version: 1` / `X-Tuan-Contract` 响应头成为契约的一部分；
      版本信息**只走响应头**，不污染载荷
- [ ] B4 `GET /api/meta` 的字段集合确认冻结（含 `api_version` /
      `server_version` / `contract_schema_version` / `auth` / `baseline` /
      `endpoints_doc`）
- [ ] B5 401 / 404 / 405 / 413 / 400 / 500 的状态码与 envelope 确认冻结
      （含只增字段 `code` / `request_id`）；`OPTIONS` 的 204 + `Allow` 语义确认冻结
- [ ] B5a `API_ERROR_CODES` 集合确认冻结；`X-Tuan-Request-Id` 头与错误载荷同值、
      成功载荷不含该字段确认冻结
- [ ] B5b 已登记弃用端点的 `X-Tuan-Deprecated` /
      `X-Tuan-Deprecation-Window` 响应头语义确认冻结；
      `/api/meta` 的 `deprecations` / `error_codes` 字段确认冻结
- [ ] B6 鉴权口径确认冻结：`/api/auth/*` 与 `/api/meta` 免 token，其余一律要
      cookie 或 `X-Tuan-Token`；POST 同源校验不变
- [ ] B7 请求体兼容约定确认冻结：**非 JSON / 非 dict body 仍返回 `{}`**
      （既有客户端依赖，不是漏洞）；10 MiB 上限不再调整
- [ ] B8 SSE 事件类型 (`event:` 名) 与 `data` 结构是否纳入冻结？如纳入，
      补进 `docs/API_ENDPOINTS.md` 并加入快照；如不纳入，在此写明排除理由

## C. 其余五个契约面

- [ ] C1 `package_exports` (8)：PEP 562 惰性导出稳定，`import tuan_cli` 不拉起
      `core.kernel` 的性能约束确认保留
- [ ] C2 `config_schema` (21)：顶层键、类型、默认值语义确认冻结；
      `config.schema.json` 与 `DEFAULT_CONFIG` 同步机制确认
- [ ] C3 `plugin_contract` (42)：`@plugin` 参数、`Plugin.activate/deactivate`、
      `ServiceContainer` 注册/解析语义确认冻结
- [ ] C4 `safety_redline` (11)：判定函数签名与 ALLOW/RED/HARD 分档语义确认冻结
      （**放宽安全判定必须评估**，不属于「只增不改」的普通新增）
- [ ] C5 `cli_surface` (95 + 95)：子命令名、参数、退出码、`--print`/`-p` 语义
      确认冻结；斜杠命令名确认冻结

## D. ROADMAP §2 其余冻结面（已快照化，待语义确认）

> v0.5.5 已把这三项全部纳入 `bench/api-contract.json`，配套删除检测与回归
> 见 `tests/test_api_contract_expanded.py`、`docs/API_FREEZE.md` §8。
> **快照化只解决「有没有被改动」；「这些语义是否该冻结」仍需逐项确认。**

- [x] D1 记忆与账本格式：19 条落盘字段（session.jsonl 2 /
      audit.jsonl 13 / web_sessions.json 4）。口径以 `_serializable()` 为准，
      `forked_from` / `lock` / `agent` 不落盘，已由测试锁住
- [x] D2 生态桥接格式：15 条常量与固定文件名；`.mcp.json` / `mcpServers` /
      `mcp.servers` 三处硬编码已收敛为 `detect.py` 的命名常量
- [x] D3 工具协议：282 条（core / deferred 工具名 + 暴露档位 + 默认值）

**仍需签字确认的语义问题**（勾选框保留，不是代码能替你答的）：

- [ ] D4 `extended` 档工具名运行时派生、未静态列入快照 —— 接受这个口径，
      还是要求把注册表全量静态化后再冻结？
- [ ] D5 审计 JSONL 里 `features` / `context` 是自由 dict，快照只锁**顶层键**，
      不锁其内部键 —— 接受这个深度，还是要求递归锁？
- [ ] D6 生态桥接 `file:` 条目只覆盖 `SKILL.md` —— 是否还要把
      `CLAUDE.md` / `MEMORY.md` / `USER.md` 等纳入？

## E. 治理流程

- [ ] E1 `CHANGELOG.md [Unreleased]` 的 deprecation window 公告已发布，
      **起算版本 0.5.5**，最早移除版本 0.6.0
- [ ] E2 一个完整小版本的过渡期已走完，期间没有未登记的破坏性改动
      （`bench/api-deprecations.json` 及 `--check` 报告可核）
- [ ] E3 破坏性变更流程已演练一次：登记 → 发 `DeprecationWarning` →
      CHANGELOG 公告 → 跨版本 → 删除 → `--update` 推进基线
- [ ] E4 `VERSION_POLICY.md` 中 MAJOR 触发条件与 LTS 节奏
      （MAJOR 每 12–18 个月 / MINOR 每月 / PATCH 按需）确认
- [ ] E5 发布流程具备签名 tag 与可复现构建（PROVENANCE.md §6）

## F. 签字

| 角色 | 姓名 / ID | 日期 | 结论 |
| --- | --- | --- | --- |
| 维护者 | （待签） | — | ☐ 同意转正 ☐ 继续观察 |
| 安全评审 | （待签） | — | ☐ 同意 ☐ 有保留意见 |
| 发布负责人 | （待签） | — | ☐ 同意 ☐ 有保留意见 |

**本文件不代签字，代码也不会自动宣布冻结。** 全部勾选并签字后，
下一次 CHANGELOG 公告把 `docs/API_FREEZE.md` §6 的「冻结候选面」改为
「冻结面」，并按 `VERSION_POLICY.md` 走 `1.0`。

## 状态机

```
候选面 (当前) --评审签字--> 冻结面 --版本公告--> 1.0 --LTS--> 2.0 (MAJOR)
     ^                        |
     +---- 走 deprecation window 登记 + 跨小版本 ----+
```

任何从「冻结面」回退到「候选面」的操作，等同于收回兼容承诺，
必须重新公告并说明影响范围。
