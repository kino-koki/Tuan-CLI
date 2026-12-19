# Web API 端点清单 (冻结候选面)

> 本文件由 `scripts/api_contract.py --update` 从 `tuan_cli/web/server.py`
> 的 `do_*` 分派**自动生成**, 不要手改。`--check` 会比对内容与契约快照,
> 漂移即失败。基线见 `bench/api-contract.json`, 治理规则见
> `docs/API_FREEZE.md`。

- API 版本: `v1` (响应头 `X-Tuan-API-Version`)
- 契约格式版本: `1`
- 端点总数: **124**
- 探测端点: `GET /api/meta`

所有 `/api/*` 响应统一携带 `X-Tuan-API-Version`、`X-Tuan-Contract` 与
`X-Tuan-Request-Id` 头; 错误统一为
`{"ok": false, "error": "...", "code": "...", "request_id": "..."}`
(`code` / `request_id` 为只增字段, `ok` / `error` 形状不变);
未知端点返回 JSON 404 而非 HTML。已登记弃用的端点额外带
`X-Tuan-Deprecated` 与 `X-Tuan-Deprecation-Window` 头。

## GET (69)

| 路径 |
| --- |
| `/api/agent-status` |
| `/api/agents/registry` |
| `/api/auth/status` |
| `/api/codeanim/job` |
| `/api/codeanim/jobs` |
| `/api/codeanim/media` |
| `/api/codeanim/status` |
| `/api/config` |
| `/api/context` |
| `/api/cua/caps` |
| `/api/cua/observe` |
| `/api/cua/status` |
| `/api/cua/timeline` |
| `/api/diff` |
| `/api/experts/registry` |
| `/api/file` |
| `/api/files` |
| `/api/git` |
| `/api/graph/get` |
| `/api/graph/list` |
| `/api/graph/models` |
| `/api/graph/preset` |
| `/api/graph/presets` |
| `/api/graph/runlog` |
| `/api/graph/runs` |
| `/api/graph/validate` |
| `/api/history` |
| `/api/info` |
| `/api/mcp` |
| `/api/media` |
| `/api/media/job` |
| `/api/media/jobs` |
| `/api/media/stats` |
| `/api/mediaengine/assets` |
| `/api/mediaengine/capabilities` |
| `/api/mediaengine/events` |
| `/api/mediaengine/history` |
| `/api/mediaengine/job` |
| `/api/mediaengine/jobs` |
| `/api/mediaengine/mux` |
| `/api/mediaengine/native` |
| `/api/mediaengine/object_info` |
| `/api/mediaengine/onnx` |
| `/api/mediaengine/onnx/coverage` |
| `/api/mediaengine/ops` |
| `/api/mediaengine/status` |
| `/api/mediaengine/template` |
| `/api/mediaengine/templates` |
| `/api/meta` |
| `/api/mh/job` |
| `/api/mh/jobs` |
| `/api/mh/media` |
| `/api/mh/project` |
| `/api/mh/projects` |
| `/api/mh/status` |
| `/api/mh/templates` |
| `/api/plugins` |
| `/api/router/status` |
| `/api/screenshot` |
| `/api/security` |
| `/api/sessions` |
| `/api/settings` |
| `/api/share` |
| `/api/skills` |
| `/api/slash` |
| `/api/team/board` |
| `/api/teamgroup/grant/verify` |
| `/api/teamgroup/snapshot` |
| `/api/trust` |

## POST (52)

| 路径 |
| --- |
| `/api/approve` |
| `/api/ask` |
| `/api/auth/github/poll` |
| `/api/auth/github/start` |
| `/api/auth/logout` |
| `/api/chat` |
| `/api/codeanim/contact` |
| `/api/codeanim/render` |
| `/api/compact` |
| `/api/config/apikey` |
| `/api/config/model` |
| `/api/config/set` |
| `/api/cua/act` |
| `/api/cua/mode` |
| `/api/cua/policy` |
| `/api/cua/resume` |
| `/api/cua/stop` |
| `/api/dispatch` |
| `/api/graph/run` |
| `/api/graph/save` |
| `/api/mcp` |
| `/api/media/cancel` |
| `/api/media/clear` |
| `/api/media/submit` |
| `/api/mediaengine/aliases` |
| `/api/mediaengine/graph` |
| `/api/mediaengine/interrupt` |
| `/api/mediaengine/rerun` |
| `/api/mediaengine/submit` |
| `/api/mh/preview` |
| `/api/mh/project` |
| `/api/mh/render` |
| `/api/mode` |
| `/api/ocr` |
| `/api/plugins/toggle` |
| `/api/sessions/clear` |
| `/api/sessions/fork` |
| `/api/sessions/rename` |
| `/api/settings` |
| `/api/shell` |
| `/api/skills` |
| `/api/stop` |
| `/api/team/clear` |
| `/api/team/post` |
| `/api/teamgroup/create` |
| `/api/teamgroup/grant/issue` |
| `/api/teamgroup/grant/revoke` |
| `/api/teamgroup/member/add` |
| `/api/teamgroup/member/revoke` |
| `/api/teamgroup/provider/register` |
| `/api/trust` |
| `/api/undo` |

## PUT (2)

| 路径 |
| --- |
| `/api/mh/mhjson` |
| `/api/mh/scene` |

## DELETE (1)

| 路径 |
| --- |
| `/api/sessions` |
