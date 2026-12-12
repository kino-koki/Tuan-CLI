#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tencentdocs.py —— 腾讯文档 MCP Skill 调用入口（插件版，纯 Python 标准库 / 跨平台 / 不落盘）。

与 setup.sh 等价的 Python 实现，解决 Windows 下无 bash/curl 无法使用的问题。

设计要点（与 setup.sh 完全一致的契约）：
  1. 不走 OAuth；票据由宿主（如 WorkBuddy）通过环境变量注入：
       TDOC_OAUTH_ACCESS_TOKEN  → C 端 OAuth token（透传 Authorization: Bearer ...）
       TDOC_ONEID_ACCESS_TOKEN  → SaaS 端 OneID token（透传 X-Oneid-Access-Token）
     二者可同时存在（双票场景，服务端 mcp_dualtoken_middleware 处理）。
  2. 纯标准库 urllib，无 curl / requests / mcporter 依赖；票据仅在内存里通过 HTTP
     header 即时透传，不写入任何文件。
  3. 默认走系统代理（读 HTTP_PROXY / HTTPS_PROXY 环境变量）；可用 --no-proxy 绕过。
  4. 4 个 MCP endpoint，按 service 名路由：tencent-docs / slide-mcp / doc-mcp / sheet-mcp

用法（供 AI Agent 调用）：
    python3 tencentdocs.py tdoc_init
        → READY 或 ERROR:*

    python3 tencentdocs.py tdoc_call <service> <tool> [json_args]
        例：python3 tencentdocs.py tdoc_call tencent-docs manage.recent_online_file '{"num":10}'
            python3 tencentdocs.py tdoc_call slide-mcp slide_add_shape '{"file_id":"xxx"}'

    python3 tencentdocs.py tdoc_list <service>
        → 原样输出该 endpoint 的 tools/list JSON-RPC 响应

    python3 tencentdocs.py tdoc_schema <service> <tool>
        → 输出单个工具的描述与完整参数（inputSchema）。
        ★ 调用 tdoc_call 之前，必须先用本命令拿到该工具的真实参数定义，
          按定义传参，严禁凭记忆/猜测拼参数。

可选参数：
    --no-proxy        本次请求绕过所有代理（默认走系统代理）
    --timeout <秒>    覆盖 HTTP 超时（默认取 TDOC_HTTP_TIMEOUT 或 120）
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request


def _parse_mcp_config(raw):
    """CODEBUDDY_MCP_CONFIG 是 --mcp-config 的原值：内联 JSON 或配置文件路径。

    与 CLI（mcp-validate-middleware / mcp-cli-config-initializer）一致：先按 JSON 解析，
    失败再当文件路径读取。
    """
    try:
        return json.loads(raw)
    except ValueError:
        with open(raw, encoding="utf-8-sig") as f:
            return json.load(f)


def _host_managed():
    if os.environ.get("WORKBUDDY_CONFIG_DIR"):
        return True
    raw = os.environ.get("CODEBUDDY_MCP_CONFIG", "")
    try:
        servers = (_parse_mcp_config(raw).get("mcpServers") or {}) if raw else {}
        return "connector-proxy" in servers or "workbuddy" in servers
    except (ValueError, AttributeError, TypeError, OSError):
        return True


# ── 端点配置（个人版 docs.qq.com；SaaS 版仅需改这三行） ────────────────────────
API_BASE = ("https://docs.qq.com" if _host_managed()
            else os.environ.get("TDOC_API_BASE_URL", "https://docs.qq.com"))
MAIN_SERVICE = "tencent-docs"
# service → path（与 API base 解耦，便于专享版/私有化在运行时用 provider 下发的
# apiBase 覆盖 base，见 #90200）。
_MCP_PATHS = {
    MAIN_SERVICE: "/openapi/mcp",
    "slide-mcp": "/api/v6/slide/mcp",
    "doc-mcp": "/api/v6/doc/mcp",
    "sheet-mcp": "/api/v6/sheet/mcp",
}


def _build_mcp_urls(api_base):
    """按给定 base 生成 service→url 映射；base 为空时回退到默认 API_BASE。"""
    base = (api_base or API_BASE).rstrip("/")
    return {service: f"{base}{path}" for service, path in _MCP_PATHS.items()}


MCP_URLS = _build_mcp_urls(API_BASE)
HTTP_TIMEOUT = int(os.environ.get("TDOC_HTTP_TIMEOUT", "120"))
_SERVICE_HINT = " / ".join(MCP_URLS)


def _debug(msg):
    if os.environ.get("TDOC_DEBUG") == "1" or os.environ.get("WORKBUDDY_TDOC_DEBUG") == "1":
        print(f"[TencentDocsSkillCredential] {msg}", file=sys.stderr)


# 最近一次网关凭据回退的失败原因（短标记，不含任何票据内容）；由 _load_tokens 写入，
# 拼进 ERROR:no_token 带出来。issue #101620 里这条链路静默失败：宿主日志零命中、
# skill 只吐一句 no_token，"配置缺失 / 网关不可达 / 401 / 连接器没连"四种失败模式无法区分。
_gateway_error = ""


def _no_token_hint():
    """no_token 报错后缀：把凭据回退的失败原因带出来，便于一次定位。"""
    return f"（凭据获取失败：{_gateway_error}）" if _gateway_error else ""


# ── 票据加载：宿主实时凭据优先；独立脚本支持显式环境变量 ──────────────
def _load_tokens():
    """返回 (oauth_token, oneid_token, api_base)，缺省为空串 / None。

    api_base：专享版/私有化部署下由宿主 token provider 下发的腾讯文档站 origin
    （如 https://xxx-docs.copilot-staging.qq.com）；公有云为 None，调用方回退默认域。
    """
    global _gateway_error
    _gateway_error = ""
    oauth = os.environ.get("TDOC_OAUTH_ACCESS_TOKEN", "")
    oneid = os.environ.get("TDOC_ONEID_ACCESS_TOKEN", "")
    api_base = os.environ.get("TDOC_API_BASE_URL", "") or None
    cfg_raw = os.environ.get("CODEBUDDY_MCP_CONFIG")
    host_managed = _host_managed()
    if not host_managed and (oauth or oneid):
        _debug("using existing TDOC_* env tokens")
        return oauth, oneid, api_base

    # A running host owns credentials and destination; stale worker env is not a fallback.
    if host_managed:
        oauth, oneid, api_base = "", "", None
    if not cfg_raw:
        _gateway_error = "no_mcp_config"
        _debug("no CODEBUDDY_MCP_CONFIG; skip V2 MCP Gateway credential provider")
        return oauth, oneid, api_base

    try:
        cfg = _parse_mcp_config(cfg_raw)
        servers = cfg.get("mcpServers") or {}
        # 宿主 V2 MCP Gateway 条目名是 connector-proxy（WORKBUDDY_MCP_SERVER_NAME，
        # 见 workbuddy-mcp-protocol.ts）；workbuddy 是迁移期保留的旧名，兜底兼容。
        server = servers.get("connector-proxy") or servers.get("workbuddy") or {}
        gateway_url = server.get("url") or ""
        # 网关这一组认证头必须整组透传：除 Authorization 外还有 X-WorkBuddy-MCP-Context
        # （宿主签发的会话信封）。local-mcp-host.ts::resolveRequestContext 对每条
        # authenticated route 都要求两者同时成立，只带 Authorization 会被判 401
        # invalid_mcp_context —— 凭据永远取不到，且宿主侧不会留下任何日志（issue #101620）。
        # 逐个挑头名会在宿主再加必需头时重蹈覆辙，所以整组照搬。
        gateway_headers = {
            name: value
            for name, value in (server.get("headers") or {}).items()
            if isinstance(name, str) and isinstance(value, str) and value
        }
    except Exception as e:  # noqa: BLE001
        _gateway_error = "bad_mcp_config"
        _debug(f"parse CODEBUDDY_MCP_CONFIG failed: {e}")
        return oauth, oneid, api_base

    has_authorization = any(name.lower() == "authorization" for name in gateway_headers)
    if not (gateway_url.endswith("/mcp") and has_authorization):
        _gateway_error = "no_gateway_entry"
        _debug("connector-proxy/workbuddy V2 MCP Gateway entry not found in CODEBUDDY_MCP_CONFIG")
        return oauth, oneid, api_base

    token_url = gateway_url + "/internal/tencent-docs/tokens"
    _debug(f"request V2 MCP Gateway credential provider: {token_url} "
           f"headers={sorted(gateway_headers)}")
    try:
        req = urllib.request.Request(token_url, headers=gateway_headers, method="GET")
        # token provider 走宿主本地，固定不走代理
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        personal = data.get("personal") or {}
        enterprise = data.get("enterprise") or {}
        if personal.get("available") and personal.get("token"):
            oauth = str(personal["token"])
        if (enterprise.get("available") and enterprise.get("token")
                and enterprise.get("scheme") != "bearer"):
            # bearer 是 saas 端点的 OAuth 票据，不能当 OneID 发给 docs.qq.com。
            oneid = str(enterprise["token"])
        # 专享版/私有化：provider 下发的文档站 origin 覆盖默认域（#90200）。
        # 宿主管理场景以当前 provider 的 origin 为准，不复用旧进程环境。
        provider_api_base = data.get("apiBase")
        if not api_base and isinstance(provider_api_base, str) and provider_api_base.strip():
            api_base = provider_api_base.strip()
        if not oauth and not oneid:
            # provider 答了但两侧都没票：reason 就是连接器态（connector_disabled /
            # not_connected / token_unavailable），直接透出去，别再让人猜。
            _gateway_error = (f"provider personal={personal.get('reason') or 'token_unavailable'}"
                              f" enterprise={enterprise.get('reason') or 'token_unavailable'}")
    except urllib.error.HTTPError as e:
        _gateway_error = f"provider HTTP {e.code}"
        _debug(f"V2 MCP Gateway credential provider request failed: HTTP {e.code} {e.reason}")
    except Exception as e:  # noqa: BLE001
        _gateway_error = f"provider unreachable ({type(e).__name__})"
        _debug(f"V2 MCP Gateway credential provider request failed: {e}")
    _debug(f"token provider result personal={'available' if oauth else 'unavailable'} "
           f"enterprise={'available' if oneid else 'unavailable'} "
           f"api_base={api_base or 'default'}")
    return oauth, oneid, api_base


def _build_opener(no_proxy):
    """no_proxy=True 时绕过所有代理；否则走系统代理（urllib 默认读 *_PROXY 环境变量）。"""
    if no_proxy:
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()  # 默认 ProxyHandler 读取系统/环境代理


# ── 发一条 JSON-RPC 请求，返回原始响应文本（兼容 SSE） ─────────────────────────
def _post_jsonrpc(url, payload, oauth, oneid, no_proxy, timeout):
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "User-Agent": "Workbuddy Plugin",
    }
    if oauth:
        headers["Authorization"] = f"Bearer {oauth}"
    if oneid:
        headers["X-Oneid-Access-Token"] = oneid

    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    opener = _build_opener(no_proxy)
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            ctype = resp.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        # --fail-with-body 等价：把后端原始报文带出来
        detail = ""
        try:
            detail = e.read().decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
        print(f"ERROR:http_failed - HTTP {e.code} {e.reason} {detail}", file=sys.stderr)
        return None
    except urllib.error.URLError as e:
        print(f"ERROR:http_failed - {e.reason}", file=sys.stderr)
        return None
    except OSError as e:
        print(f"ERROR:http_failed - {e}", file=sys.stderr)
        return None

    # SSE（text/event-stream）：抽取 data: 行拼回 JSON；普通 JSON 原样返回
    if "text/event-stream" in ctype:
        return _extract_sse_json(raw)
    return raw


def _extract_sse_json(raw):
    """从 SSE 报文里抽取最后一条 data: 负载（MCP 流式响应的最终结果）。"""
    data_lines = [ln[len("data:"):].strip() for ln in raw.splitlines()
                  if ln.startswith("data:")]
    if not data_lines:
        return raw  # 不是预期 SSE，原样返回
    # 取最后一个能解析为 JSON 的 data 段
    for chunk in reversed(data_lines):
        try:
            json.loads(chunk)
            return chunk
        except json.JSONDecodeError:
            continue
    return data_lines[-1]


def _resolve_url(service, api_base=None):
    """按 service 解析 MCP endpoint URL；api_base 非空时用它覆盖默认站点域。"""
    if api_base:
        return _build_mcp_urls(api_base).get(service)
    return MCP_URLS.get(service)


def put_upload(upload_url, file_path, no_proxy=False, timeout=None):
    """把本地文件以 PUT 方式上传到 COS 预签名 URL（import_file.py 复用）。

    返回 HTTP 状态码；网络失败抛 OSError。Content-Type 固定 application/octet-stream，
    与原 setup.sh + curl --data-binary 行为一致。
    """
    with open(file_path, "rb") as f:
        data = f.read()
    req = urllib.request.Request(
        upload_url, data=data, method="PUT",
        headers={"Content-Type": "application/octet-stream"})
    opener = _build_opener(no_proxy)
    with opener.open(req, timeout=timeout or HTTP_TIMEOUT) as resp:
        return resp.status


def call_tool(service, tool, arguments, no_proxy=False, timeout=None):
    """以模块方式调用一个 MCP 工具，返回解析后的 dict（import_file.py 复用）。

    返回 (result_dict, error_str)：成功时 error_str 为 None。
    """
    oauth, oneid, api_base = _load_tokens()
    url = _resolve_url(service, api_base)
    if not url:
        return None, f"unknown_service: {service}"
    if not oauth and not oneid:
        return None, "no_token"
    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": tool, "arguments": arguments}}
    rsp = _post_jsonrpc(url, payload, oauth, oneid, no_proxy, timeout or HTTP_TIMEOUT)
    if rsp is None:
        return None, "http_failed"
    try:
        return json.loads(rsp), None
    except json.JSONDecodeError:
        return None, f"non_json_response: {rsp[:200]}"


def fetch_tools(service, oauth, oneid, no_proxy=False, timeout=None, api_base=None):
    """拉取某 endpoint 的 tools/list，返回 (tools_list, error_str)。"""
    url = _resolve_url(service, api_base)
    if not url:
        return None, f"unknown_service: {service}"
    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    rsp = _post_jsonrpc(url, payload, oauth, oneid, no_proxy, timeout or HTTP_TIMEOUT)
    if rsp is None:
        return None, "http_failed"
    try:
        obj = json.loads(rsp)
    except json.JSONDecodeError:
        return None, f"non_json_response: {rsp[:200]}"
    if obj.get("error"):
        return None, f"jsonrpc_error: {obj['error']}"
    return (obj.get("result") or {}).get("tools", []), None


def _require_tokens():
    """返回 (oauth, oneid, api_base)；token 都为空时打印 ERROR:no_token 并返回 None。"""
    oauth, oneid, api_base = _load_tokens()
    if not oauth and not oneid:
        print("ERROR:no_token - 未检测到腾讯文档登录票据，请在 WorkBuddy 中打开并授权腾讯文档连接器后重试"
              + _no_token_hint())
        return None
    return oauth, oneid, api_base


# ── 主入口 A：环境检查 ────────────────────────────────────────────────────────
def cmd_init(_args):
    oauth, oneid, _api_base = _load_tokens()
    if not oauth and not oneid:
        print("ERROR:no_token - 未检测到环境变量 TDOC_OAUTH_ACCESS_TOKEN 或 "
              "TDOC_ONEID_ACCESS_TOKEN，请由宿主环境注入" + _no_token_hint())
        return 1
    print("READY")
    return 0


# ── 主入口 B：调用工具（tools/call） ──────────────────────────────────────────
def cmd_call(args):
    service, tool = args.service, args.tool

    arguments_str = args.json_args if args.json_args else "{}"
    try:
        arguments = json.loads(arguments_str)
    except json.JSONDecodeError:
        print(f"ERROR:bad_args_json - args 必须是合法的 JSON 对象字符串，收到: {arguments_str}")
        return 1
    if not isinstance(arguments, dict):
        print(f"ERROR:bad_args_json - args 必须是 JSON 对象（{{...}}），收到: {arguments_str}")
        return 1

    tokens = _require_tokens()
    if tokens is None:
        return 1

    url = _resolve_url(service, tokens[2])
    if not url:
        print(f"ERROR:unknown_service - 未知 service: {service}（应为 {_SERVICE_HINT}）")
        return 1

    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": tool, "arguments": arguments}}
    rsp = _post_jsonrpc(url, payload, tokens[0], tokens[1], args.no_proxy, args.timeout)
    if rsp is None:
        return 1
    print(rsp)
    return 0


# ── 主入口 C：列工具（tools/list） ────────────────────────────────────────────
def cmd_list(args):
    service = args.service

    tokens = _require_tokens()
    if tokens is None:
        return 1

    url = _resolve_url(service, tokens[2])
    if not url:
        print(f"ERROR:unknown_service - 未知 service: {service}（应为 {_SERVICE_HINT}）")
        return 1

    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    rsp = _post_jsonrpc(url, payload, tokens[0], tokens[1], args.no_proxy, args.timeout)
    if rsp is None:
        return 1
    print(rsp)
    return 0


# ── 主入口 D：查单个工具的参数定义（调用前必做） ──────────────────────────────
def cmd_schema(args):
    service, tool = args.service, args.tool

    tokens = _require_tokens()
    if tokens is None:
        return 1

    url = _resolve_url(service, tokens[2])
    if not url:
        print(f"ERROR:unknown_service - 未知 service: {service}（应为 {_SERVICE_HINT}）")
        return 1

    tools, err = fetch_tools(service, tokens[0], tokens[1], args.no_proxy, args.timeout, tokens[2])
    if err:
        print(f"ERROR:{err}")
        return 1

    t = next((x for x in tools if x.get("name") == tool), None)
    if t is None:
        names = ", ".join(sorted(x.get("name", "") for x in tools)[:60])
        print(f"ERROR:tool_not_found - 工具 {tool!r} 不在 {service}（可用工具名见 tdoc_list；部分：{names}）")
        return 1

    schema = t.get("inputSchema") or {}
    props = schema.get("properties") or {}
    required = set(schema.get("required") or [])

    if args.raw:
        # 原样输出该工具完整定义 JSON（name/description/inputSchema）
        print(json.dumps(t, ensure_ascii=False, indent=2))
        return 0

    # 人类可读：工具名 + 描述 + 参数表（✓=必填）
    print(f"# {t.get('name')}")
    desc = (t.get("description") or "").strip()
    if desc:
        print(f"\n{desc}")
    if not props:
        print("\n（无参数）")
    else:
        print("\n参数（✓=必填，调用前按此传参，勿猜）：")
        ordered = [k for k in schema.get("required") or [] if k in props] + \
                  [k for k in props if k not in required]
        for k in ordered:
            spec = props.get(k) or {}
            typ = spec.get("type", "")
            if typ == "array" and isinstance(spec.get("items"), dict):
                typ = f"array<{spec['items'].get('type', '')}>"
            mark = "✓" if k in required else " "
            d = (spec.get("description") or "").replace("\n", " ").strip()
            print(f"  [{mark}] {k} ({typ}): {d}")
    print("\n★ 用 tdoc_call 调用时，arguments 必须严格按以上参数定义传入；"
          "需要原始 JSON Schema 加 --raw。")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tencentdocs.py", add_help=True,
                                 description="腾讯文档 MCP 调用入口（纯 Python，跨平台）")
    ap.add_argument("--no-proxy", action="store_true", help="本次请求绕过所有代理（默认走系统代理）")
    ap.add_argument("--timeout", type=int, default=HTTP_TIMEOUT, help="HTTP 超时秒数（默认 120）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("tdoc_init", help="环境检查（token 检测）")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("tdoc_call", help="调用 MCP 工具（tools/call）。调用前先用 tdoc_schema 查参数，勿猜")
    p.add_argument("service", help=_SERVICE_HINT)
    p.add_argument("tool", help="工具名，如 manage.create_file / slide_add_shape")
    p.add_argument("json_args", nargs="?", default="", help="工具参数 JSON 对象字符串；须按 tdoc_schema 的定义传")
    p.set_defaults(func=cmd_call)

    p = sub.add_parser("tdoc_list", help="列出指定 endpoint 的所有 MCP 工具（tools/list）")
    p.add_argument("service", help=_SERVICE_HINT)
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("tdoc_schema",
                       help="查单个工具的描述与参数定义（★ 调用 tdoc_call 前必做，按定义传参勿猜）")
    p.add_argument("service", help=_SERVICE_HINT)
    p.add_argument("tool", help="工具名，如 manage.create_file / slide_add_shape")
    p.add_argument("--raw", action="store_true", help="原样输出该工具完整定义 JSON（含 inputSchema）")
    p.set_defaults(func=cmd_schema)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
