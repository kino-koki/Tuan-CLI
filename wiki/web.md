# Web / 桌面端

> 本条目对应 `tuan_cli/web/`（34 文件/20200 行）、`tuan_cli/app_desktop.py`、`tuan_cli/cli/cmd_web.py`。

## 是什么

青小团的 Web 工作台与桌面壳：

- **Web 工作台**（`web/`）：`tuan web` 一步呼出（自动开浏览器、复用已运行实例；
  仓库明确 **no TUI、no `/web`、no copy-paste**）。`server.py` 注册 95 个 `/api/*`
  端点，清单由 `docs/API_ENDPOINTS.md` 生成、快照在 `bench/api-contract.json`；
  `dispatch_server.py` 负责 Agent-of-Agents 派发 + mode/health 路由。
- **桌面壳**（`app_desktop.py`）：electron 壳入口，拉起 `tuan_cli.stream_json` headless 驱动器。
- **Web 命令**（`cmd_web.py`、`cmd_webcache.py`、`cmd_web_audit.py`）：Web 服务、缓存、审计。

## 为什么

青小团不只有终端：Web 工作台让非开发者也能用，桌面壳让 stream-json 协议可嵌入。

## 关键文件

| 文件 | 职责 |
|---|---|
| `web/server.py` | HTTP `/api/*` 分派（95 端点冻结面） |
| `web/dispatch_server.py` | 派发服务器 |
| `web/_frontend_preview.py` / `_frontend_phone.py` | 横屏与竖屏工作台（内联 CSS/JS，零外链） |
| `app_desktop.py` | 桌面壳 |
| `cli/cmd_web.py` | Web CLI |

## 卖点

- dispatch_server 支持 mode/health 路由（Agent-of-Agents）。
- Web API 契约机器可读：`scripts/api_contract.py --check` 校验 9 面 / 686 条，
  删除端点或改签名直接判红，deprecation window 有可执行登记。
- 桌面壳经 stream-json 驱动（输入/输出校验）。
- Web 审计（web_audit）与缓存（webcache）齐备。

## 局限

- Web 层依赖外部进程/网络，偶发争用（诊断：ipc 全量并行 60s 超时环境相关）。
- 转正后的设计稿所列 `/api/ecs/*` 等原型扩展端点**未注册进
  `server.py` 的 95 端点冻结面**；页面在离线时走内置演示流，不伪造 Agent 数据。
