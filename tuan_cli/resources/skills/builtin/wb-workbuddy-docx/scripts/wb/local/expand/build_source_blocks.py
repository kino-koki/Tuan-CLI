#!/usr/bin/env python3
# Copyright (c) 2026, Tencent Inc.
"""内容扩写 Stage 1：主文档 / docx 资料 → 原文块结构化产物。

把 snapshot_docx.py 拉到的 docx 快照（或 txt / md 原文）切成**有序原文块**，每块
存一份只带结构、不带样式的 HTML 片段，供 Stage 3 原位回填。AI 不改写这些片段。

字段形状依据 2026-10-14 对 editor_sdk 真实快照的实测（见 expand_writing.md §2.3）：
  content.blocks[]：paragraph（para.heading_level / runs[]）、table（table.cells[]）
  runs[]：text(t) / hyperlink(display_text) / math(latex) / footnote|endnote(note_id)
          / image(image_url,size) / drawing(kind=textbox|group, paragraphs[], children[])
          / comment（批注，不保留）/ page_break|section_break|line_break（本期忽略格式）
  表格 cell：row / col / grid_span(colspan) / v_merge(restart|continue) / text / paragraphs[]
  footnotes[] / endnotes[]：id / text（空 text 为分隔符，过滤）
  header_footer.headers[]/footers[]：section_index / type / text / content[] / parts[](域)

用法：
  # 主文档（保留原文）：产出全套块 + notes + header_footer + view
  python3 build_source_blocks.py --snapshot <snap.json> --out-dir <sources> --kind main
  python3 build_source_blocks.py --text-file <a.md> --out-dir <sources> --kind main
  # docx 资料：只产 <名>.view.md 纯文本阅读面
  python3 build_source_blocks.py --snapshot <snap.json> --out-dir <sources> \
          --kind material --name "<文件名>"

stdout 末行 JSON 统计。
"""
from __future__ import annotations

import argparse
import ipaddress
import os
import re
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from expand_common import (  # noqa: E402
    emit_result,
    ensure_local_on_path,
    escape_attr,
    escape_html,
    file_stem,
    normalize_text,
    read_json,
    read_text_detect,
    write_json,
    write_text,
)

ensure_local_on_path()
try:
    from localapi_http import get_editor_sdk_token, resolve_editor_sdk_port  # noqa: E402
except Exception:  # noqa: BLE001
    def get_editor_sdk_token() -> str:
        return os.environ.get("editor_sdk_token", "")

    def resolve_editor_sdk_port() -> str:
        port = os.environ.get("editor_sdk_port", "").strip()
        return port or "39099"

_NO_PROXY = urllib.request.ProxyHandler({})


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """localapi 资源不应重定向：返回 None 让 urllib 直接把 3xx 抛成 HTTPError。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102,ANN001,ANN201
        return None


class _GuardedRedirectHandler(urllib.request.HTTPRedirectHandler):
    """远端图片允许重定向，但每一跳都要重新过出站策略（防 302 跳回内网）。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102,ANN001,ANN201
        if not remote_fetch_allowed(newurl):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


# localapi 资源：禁重定向；远端图片：重定向逐跳校验。两者都绕过系统代理，
# 否则代理会成为策略盲区（本机策略判公网、代理却能把请求转进内网）。
_LOCALAPI_OPENER = urllib.request.build_opener(_NO_PROXY, _NoRedirectHandler())
_REMOTE_OPENER = urllib.request.build_opener(_NO_PROXY, _GuardedRedirectHandler())

# 单张图片上限，防不可信文档用超大响应撑爆磁盘。
_MAX_IMAGE_BYTES = 32 * 1024 * 1024

# ── 回环绑定校验：URL 必须精确解析为回环地址、端口必须与端点配置一致才算本机 localapi。
# 不可用 startswith 前缀：http://127.0.0.1@evil.com 能绕过。
# token 的投递另有更严的条件（见 _explicit_editor_sdk_ports / _localapi_url_policy）。

# 出站黑名单：回环、私网、link-local（含云元数据 169.254.169.254）、CGNAT、多播、
# 保留段，外加本仓库安全基线额外要求的 9/11/21/30 段。
_BLOCKED_NETS = tuple(
    ipaddress.ip_network(cidr)
    for cidr in (
        "0.0.0.0/8", "9.0.0.0/8", "10.0.0.0/8", "11.0.0.0/8", "21.0.0.0/8",
        "30.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16",
        "172.16.0.0/12", "192.0.0.0/24", "192.168.0.0/16", "198.18.0.0/15",
        "224.0.0.0/4", "240.0.0.0/4", "255.255.255.255/32",
        "::/128", "::1/128", "fc00::/7", "fe80::/10", "ff00::/8", "64:ff9b::/96",
    )
)


def is_http_url(value: str) -> bool:
    """是否 http(s) URL（区别于本地路径；file/data/javascript 等一律不算）。"""
    return bool(re.match(r"(?i)^https?://", value or ""))


def _ip_is_blocked(ip_text: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_text)
    except ValueError:
        return True
    # IPv4-mapped / 6to4 等映射形式要按映射出的 v4 地址判，否则 ::ffff:127.0.0.1 可绕过。
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    if ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_reserved or ip.is_multicast:
        return True
    return any(ip in net for net in _BLOCKED_NETS)


def remote_fetch_allowed(url: str) -> bool:
    """远端图片出站策略：仅放行解析结果**全部**为公网地址的 http(s) 主机。

    解析失败、含 userinfo、任一 A/AAAA 落在回环 / 私网 / link-local（云元数据）/ 保留段
    一律拒绝——DNS 轮询里只要有一条指向内网就能用于探测，故要求全部可用地址都是公网。
    """
    if not is_http_url(url):
        return False
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return False
    if parsed.username or parsed.password:
        return False
    host = (parsed.hostname or "").strip()
    if not host:
        return False
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80),
                                   proto=socket.IPPROTO_TCP)
    except (socket.gaierror, socket.herror, UnicodeError, ValueError):
        return False
    addrs = {info[4][0] for info in infos}
    if not addrs:
        return False
    return not any(_ip_is_blocked(addr) for addr in addrs)


def _loopback_literal(host: Optional[str], port: int) -> Optional[str]:
    """host 为回环则返回**已校验的回环字面量**（用于重建 URL），否则 None。

    IP 字面量按 ipaddress 判（含 ::ffff:127.0.0.1 这类映射形式，否则可绕过）；
    域名（localhost / *.localhost）**不按名字放行** —— 要求 getaddrinfo 的解析结果
    全部落在回环，再用解析出的字面量回填 URL，避免「名字过了校验、实际连接到非回环」
    的解析期偏移（系统解析器可被 hosts / NSS / DNS 改写）。
    """
    name = (host or "").strip().strip("[]")
    if not name:
        return None

    def _as_loopback(text: str) -> Optional[Any]:
        try:
            ip = ipaddress.ip_address(text.split("%", 1)[0])
        except ValueError:
            return None
        mapped = getattr(ip, "ipv4_mapped", None)
        if mapped is not None:
            ip = mapped
        return ip if ip.is_loopback else None

    try:
        ipaddress.ip_address(name.split("%", 1)[0])
    except ValueError:
        pass
    else:
        ip = _as_loopback(name)
        return str(ip) if ip is not None else None

    try:
        infos = socket.getaddrinfo(name, port, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, socket.herror, UnicodeError, ValueError):
        return None
    addrs = {info[4][0] for info in infos}
    if not addrs:
        return None
    resolved = []
    for addr in addrs:
        ip = _as_loopback(addr)
        if ip is None:
            return None  # 任一解析结果非回环即整体拒绝
        resolved.append(ip)
    for ip in resolved:  # 优先 IPv4 回环，连接目标更确定
        if ip.version == 4:
            return str(ip)
    return str(resolved[0])


def _explicit_editor_sdk_ports() -> Tuple[str, ...]:
    """从**显式配置**推导可投递 token 的 localapi 端口；无显式配置返回空元组。

    与 `localapi_http._mcp_endpoint_trusted` / `_localapi_endpoint_trusted` 同构：
    端口探测（`resolve_editor_sdk_port()` 的 39099-39108 扫描）结果**不算显式配置**。
    探测的判定依据仅为对端返回 jsonrpc=2.0 + tools/list，本机任意低权限进程都能伪造：
    抢占区间内任一端口并回一个合法 tools/list，再让待处理 docx 里出现
    `http://127.0.0.1:<该端口>/x.png`，就能收到 `Authorization: Bearer $editor_sdk_token`
    —— 那是它本无权获得的凭据。故探测所得端点永不接收凭据（仅允许无凭据取图）。
    """
    ports: List[str] = []
    configured = os.environ.get("editor_sdk_port", "").strip()
    if configured:
        ports.append(configured)
    # EDITOR_SDK_LOCALAPI / MCP_URL 同样是显式配置，但它们本身可能指向外部主机
    # （`MCP_URL=http://evil/mcp`），非回环时不得据此把本机端口标为可信。
    for key in ("EDITOR_SDK_LOCALAPI", "MCP_URL"):
        raw = os.environ.get(key, "").strip()
        if not raw:
            continue
        try:
            parsed = urllib.parse.urlparse(raw)
            port = parsed.port
        except ValueError:
            continue
        if parsed.scheme not in ("http", "https") or not port:
            continue
        if _loopback_literal(parsed.hostname, port) is None:
            continue
        ports.append(str(port))
    return tuple(dict.fromkeys(ports))


def _localapi_url_policy(url: str) -> Optional[Tuple[str, bool]]:
    """URL 是否本机 editor_sdk LocalAPI 端点。

    返回 `(规范化 URL, 是否可投递 token)`；不是本机 localapi 端点则 None。
    两级判定刻意分开（与 localapi_http 一致：探测端点照常请求、但不带凭据）：

    * **可取图**：scheme 为 http(s)、无 userinfo、host 解析后全为回环、端口等于当前
      editor_sdk 端口（显式配置或探测结果）。满足即允许无凭据下载。
    * **可投递 token**：还要求该端口来自**显式配置**（`_explicit_editor_sdk_ports`）。
      缺这一条时只下载、不带 `Authorization`，杜绝本机伪造端点骗取 editor_sdk_token。

    规范化：按校验过的回环字面量 + 端口重建 URL，丢弃 userinfo，不原样返回入参
    （`http://user@127.0.0.1:39099/x.png` 的 userinfo 不得进入最终请求）。
    """
    try:
        parsed = urllib.parse.urlparse(url)
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https"):
        return None
    if parsed.username or parsed.password:
        return None
    if not port:
        # 省略端口（走 80/443）不可能是 editor_sdk LocalAPI。必须显式拒绝：
        # 「无端口就跳过端口比对」会让任意回环 URL 通过判定。
        return None
    try:
        want_port = resolve_editor_sdk_port()
    except Exception:  # noqa: BLE001
        return None
    if str(port) != str(want_port):
        return None
    host = _loopback_literal(parsed.hostname, port)
    if host is None:
        return None
    netloc = "[%s]:%d" % (host, port) if ":" in host else "%s:%d" % (host, port)
    normalized = urllib.parse.urlunparse(
        (parsed.scheme, netloc, parsed.path, parsed.params, parsed.query, parsed.fragment)
    )
    return normalized, str(port) in _explicit_editor_sdk_ports()


# ── 原文块容器 ────────────────────────────────────────────────────────────────
class Builder:
    def __init__(self, out_dir: str, images_dir: str) -> None:
        self.out_dir = out_dir
        self.images_dir = images_dir
        self.blocks: List[Dict[str, Any]] = []
        self.notes: Dict[str, Dict[str, str]] = {}
        self.header_footer: Dict[str, Any] = {"headers": [], "footers": []}
        self._seq = 0
        self._img_seq = 0
        # 待下载图片：{url, dest, opener_kind, headers}。
        # download_image 只规划路径并登记，不阻塞；flush_images 才并发下载，
        # 让 build_source_blocks 的切块+阅读面产出与图片下载解耦（见 --defer-images）。
        self._pending_images: List[Dict[str, str]] = []

    def next_id(self) -> str:
        self._seq += 1
        return "b-%04d" % self._seq

    def add(self, item: Dict[str, Any]) -> None:
        self.blocks.append(item)

    # 图片处理：image_url 来自不可信文档内容（用户 docx 里可嵌任意外链地址）。
    # 出站策略校验在「规划」阶段做（便宜的可尽早拒绝，不写进阅读面）；下载在 flush_images 阶段做。
    #   · localapi 回环端点（editor_sdk 快照的正常来源）→ 禁重定向；**仅当端口来自显式配置
    #     才带 token**，探测所得端口只做无凭据下载（端口可被本机任意进程抢占伪造）
    #   · 其余 http(s) → 仅当主机解析结果全为公网地址才放行，不带 token，重定向逐跳校验
    #   · 回环 / 私网 / link-local（含 169.254.169.254 云元数据）/ 保留段、非 http(s) → 拒绝
    def download_image(self, url: str) -> Optional[str]:
        """规划一张图：过出站策略、算本地路径、登记待下载；返回本地绝对路径（文件尚未落盘）。

        不发请求、不阻塞——让 build_source_blocks 的文本产物（blocks / view.md）先就绪，
        图片下载由 flush_images 并发执行（或 --defer-images 时交给后台 fetch_images.py）。
        """
        if not url:
            return None
        policy = _localapi_url_policy(url)
        if policy is not None:
            local_url, may_send_token = policy
            token = get_editor_sdk_token() if may_send_token else ""
            headers = {"Authorization": "Bearer %s" % token} if token else {}
            request_url, opener_kind = local_url, "localapi"
        elif remote_fetch_allowed(url):
            headers = {}
            request_url, opener_kind = url, "remote"
        else:
            # 非 http(s)、或指向本机 / 内网 / 云元数据：不可信文档不得驱动本机发起该请求。
            return None

        self._img_seq += 1
        name = os.path.basename(urllib.parse.urlparse(request_url).path.split("?", 1)[0])
        name = re.sub(r"[^A-Za-z0-9._-]", "_", name).lstrip(".")
        if not name:
            name = "img-%04d" % self._img_seq
        if "." not in name:
            name += ".bin"
        dest = os.path.abspath(
            os.path.join(self.images_dir, "%04d_%s" % (self._img_seq, name))
        )
        self._pending_images.append(
            {"url": request_url, "dest": dest, "opener_kind": opener_kind, "headers": headers}
        )
        return dest

    @staticmethod
    def _download_one(job: Dict[str, str]) -> None:
        opener = _LOCALAPI_OPENER if job["opener_kind"] == "localapi" else _REMOTE_OPENER
        try:
            req = urllib.request.Request(job["url"], headers=job.get("headers") or {})
            with opener.open(req, timeout=60) as resp:
                data = resp.read(_MAX_IMAGE_BYTES + 1)
            if len(data) > _MAX_IMAGE_BYTES:
                return
            os.makedirs(os.path.dirname(job["dest"]), exist_ok=True)
            with open(job["dest"], "wb") as handle:
                handle.write(data)
        except Exception:  # noqa: BLE001 —— 单图失败不影响其余，整批仍返回
            pass

    def flush_images(self, max_workers: int = 8) -> int:
        """并发下载所有待下载图片（阻塞到整批完成）。返回成功落盘数。"""
        jobs = self._pending_images
        self._pending_images = []
        if not jobs:
            return 0
        from concurrent.futures import ThreadPoolExecutor

        os.makedirs(self.images_dir, exist_ok=True)
        ok = 0
        with ThreadPoolExecutor(max_workers=max_workers) as ex:
            for _ in ex.map(self._download_one, jobs):
                ok += 1
        return ok

    def image_manifest(self) -> List[Dict[str, str]]:
        """待下载清单（不含 Authorization 头——fetch_images.py 在自己的进程里重新派生 token）。"""
        return [{"url": j["url"], "dest": j["dest"]} for j in self._pending_images]


# ── runs → (html 片段, 纯文本, 引用的 note 锚点) ─────────────────────────────────
def render_runs(
    runs: List[Dict[str, Any]], builder: Builder, note_ids: List[str]
) -> Tuple[str, str]:
    html_parts: List[str] = []
    text_parts: List[str] = []
    for run in runs or []:
        rtype = run.get("type")
        if rtype == "text":
            t = run.get("t") or ""
            html_parts.append(escape_html(t))
            text_parts.append(t)
        elif rtype == "hyperlink":
            disp = run.get("display_text") or run.get("t") or ""
            url = run.get("url") or run.get("link") or ""
            if url:
                html_parts.append('<a href="%s">%s</a>' % (escape_attr(url), escape_html(disp)))
            else:
                html_parts.append(escape_html(disp))
            text_parts.append(disp)
        elif rtype == "math":
            latex = run.get("latex") or ""
            # 本期以 LaTeX 源文本内联保留（文字不丢、不渲染成公式），见 expand_writing.md §2.3 已知限制①
            html_parts.append('<span data-math-latex="%s">%s</span>' % (escape_attr(latex), escape_html(latex)))
            text_parts.append(latex)
        elif rtype in ("footnote", "endnote"):
            nid = run.get("note_id")
            if nid is not None:
                prefix = "fn" if rtype == "footnote" else "en"
                anchor = "%s-%s" % (prefix, nid)
                note_ids.append(anchor)
                html_parts.append('<sup data-note="%s"></sup>' % escape_attr(anchor))
        elif rtype == "image":
            local = builder.download_image(run.get("image_url") or run.get("image_id") or "")
            if local:
                html_parts.append('<img src="%s" alt=""/>' % escape_attr(local))
            # 图片无文字，不计入 text
        elif rtype == "drawing":
            sub_html, sub_text = render_drawing(run, builder, note_ids)
            html_parts.append(sub_html)
            text_parts.append(sub_text)
        # comment / page_break / section_break / line_break：本期忽略
    return "".join(html_parts), "".join(text_parts)


def render_drawing(
    run: Dict[str, Any], builder: Builder, note_ids: List[str]
) -> Tuple[str, str]:
    """文本框 / 组合框 → 原位单格表格，按段落输出框内文字（实测转换后为单格表格）。"""
    rows_html: List[str] = []
    texts: List[str] = []

    def emit_paragraphs(paras: List[Dict[str, Any]]) -> None:
        for para in paras or []:
            runs = para.get("runs")
            if isinstance(runs, list) and runs:
                frag, txt = render_runs(runs, builder, note_ids)
            else:
                txt = para.get("text") or ""
                frag = escape_html(txt)
            if frag:
                rows_html.append("<p>%s</p>" % frag)
            if txt:
                texts.append(txt)

    emit_paragraphs(run.get("paragraphs") or [])
    for child in run.get("children") or []:
        kind = child.get("kind")
        if kind == "picture":
            # 组合图形里的图片拿不到 image_url（实测只有 name），跳过（见 expand_writing.md §2.3 已知限制②）
            continue
        emit_paragraphs(child.get("paragraphs") or [])
    inner = "".join(rows_html) or "&nbsp;"
    return "<table><tr><td>%s</td></tr></table>" % inner, "".join(texts)


# ── 表格 → html（colspan / rowspan，续格不输出）────────────────────────────────
def render_table(block: Dict[str, Any], builder: Builder, note_ids: List[str]) -> Tuple[str, str]:
    table = block.get("table") or {}
    cells = table.get("cells") or []
    by_row: Dict[int, List[Dict[str, Any]]] = {}
    for cell in cells:
        if not isinstance(cell, dict):
            continue
        by_row.setdefault(int(cell.get("row") or 0), []).append(cell)

    all_text: List[str] = []
    rows_html: List[str] = []
    for row in sorted(by_row):
        tds: List[str] = []
        for cell in sorted(by_row[row], key=lambda c: int(c.get("col") or 0)):
            v_merge = cell.get("v_merge")
            if v_merge == "continue":
                # 纵向合并续格：不输出 td（文字也为空），文字不丢
                continue
            # 格内文字：优先逐段 paragraphs（保留超链接/公式/脚注），否则用 text
            paras = cell.get("paragraphs")
            if isinstance(paras, list) and paras:
                parts: List[str] = []
                for para in paras:
                    frag, txt = render_runs(para.get("runs") or [], builder, note_ids)
                    if not frag and (para.get("text") or ""):
                        frag = escape_html(para.get("text") or "")
                        txt = para.get("text") or ""
                    if frag:
                        parts.append("<p>%s</p>" % frag)
                    if txt:
                        all_text.append(txt)
                inner = "".join(parts) or "&nbsp;"
            else:
                raw = cell.get("text") or ""
                all_text.append(raw)
                inner = escape_html(raw) or "&nbsp;"
            attrs = ""
            span = cell.get("grid_span")
            if isinstance(span, int) and span > 1:
                attrs += ' colspan="%d"' % span
            if v_merge == "restart":
                rowspan = _vmerge_rowspan(by_row, row, int(cell.get("col") or 0))
                if rowspan > 1:
                    attrs += ' rowspan="%d"' % rowspan
            tds.append("<td%s>%s</td>" % (attrs, inner))
        rows_html.append("<tr>%s</tr>" % "".join(tds))
    return "<table>%s</table>" % "".join(rows_html), "\n".join(all_text)


def _vmerge_rowspan(by_row: Dict[int, List[Dict[str, Any]]], start_row: int, col: int) -> int:
    span = 1
    row = start_row + 1
    while row in by_row:
        match = [c for c in by_row[row] if int(c.get("col") or 0) == col]
        if match and match[0].get("v_merge") == "continue":
            span += 1
            row += 1
        else:
            break
    return span


# ── docx 快照 → 原文块 ────────────────────────────────────────────────────────
def build_from_snapshot(snapshot: Dict[str, Any], builder: Builder) -> None:
    collect_notes(snapshot, builder)
    content = snapshot.get("content") if isinstance(snapshot.get("content"), dict) else {}
    for block in content.get("blocks") or []:
        if not isinstance(block, dict):
            continue
        btype = block.get("type")
        if btype == "paragraph":
            note_ids: List[str] = []
            html, _text = render_runs(block.get("runs") or [], builder, note_ids)
            text = block.get("text")
            if text is None:
                text = _text
            para = block.get("para") if isinstance(block.get("para"), dict) else {}
            heading_level = para.get("heading_level")
            if not html.strip() and not (text or "").strip() and not note_ids:
                continue  # 空段跳过
            bid = builder.next_id()
            if isinstance(heading_level, int) and 1 <= heading_level <= 6:
                builder.add({
                    "id": bid, "type": "heading", "level": heading_level,
                    "text": text, "html": "<h%d>%s</h%d>" % (heading_level, html or escape_html(text), heading_level),
                })
            else:
                item = {"id": bid, "type": "paragraph", "text": text,
                        "html": "<p>%s</p>" % (html or escape_html(text))}
                if note_ids:
                    item["notes"] = note_ids
                builder.add(item)
        elif btype == "table":
            note_ids = []
            html, text = render_table(block, builder, note_ids)
            item = {"id": builder.next_id(), "type": "table", "text": text, "html": html}
            if note_ids:
                item["notes"] = note_ids
            builder.add(item)

    build_header_footer(snapshot, builder)


def collect_notes(snapshot: Dict[str, Any], builder: Builder) -> None:
    for kind, prefix in (("footnotes", "fn"), ("endnotes", "en")):
        for note in snapshot.get(kind) or []:
            if not isinstance(note, dict):
                continue
            nid = note.get("id")
            text = note.get("text") or ""
            if not text.strip():
                continue  # 分隔符条目，过滤
            builder.notes["%s-%s" % (prefix, nid)] = {
                "kind": "footnote" if prefix == "fn" else "endnote",
                "text": text,
            }


def build_header_footer(snapshot: Dict[str, Any], builder: Builder) -> None:
    hf = snapshot.get("header_footer") if isinstance(snapshot.get("header_footer"), dict) else {}
    for key in ("headers", "footers"):
        out: List[Dict[str, Any]] = []
        for item in hf.get(key) or []:
            if not isinstance(item, dict):
                continue
            text = item.get("text") or ""
            # content[] 里的文本框 / 图片文字
            for part in item.get("content") or []:
                if isinstance(part, dict) and part.get("type") == "drawing":
                    for para in part.get("paragraphs") or []:
                        text += (para.get("text") or "")
            if not text.strip():
                # 仅有域（PAGE 等）无文字：不计入文字门禁，但保留节信息
                pass
            out.append({
                "section_index": item.get("section_index"),
                "type": item.get("type"),
                "text": text,
            })
        builder.header_footer[key] = out


# ── txt / md → 原文块 ─────────────────────────────────────────────────────────
_MD_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_MD_IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")


def build_from_text(path: str, builder: Builder, is_md: bool) -> None:
    raw = read_text_detect(path)
    base_dir = os.path.dirname(os.path.abspath(path))
    if not is_md:
        for para in re.split(r"\n\s*\n", raw):
            para = para.strip("\n")
            if para.strip():
                builder.add({"id": builder.next_id(), "type": "paragraph",
                             "text": para, "html": "<p>%s</p>" % escape_html(para)})
        return
    # md：逐块切（标题 / 图片 / 表格 / 其余段落）；本期结构从简，公式/脚注留给后续迭代
    lines = raw.split("\n")
    i = 0
    buf: List[str] = []

    def flush_para() -> None:
        text = "\n".join(buf).strip()
        buf.clear()
        if text:
            builder.add({"id": builder.next_id(), "type": "paragraph",
                         "text": text, "html": "<p>%s</p>" % escape_html(text)})

    while i < len(lines):
        line = lines[i]
        mh = _MD_HEADING.match(line)
        mi = _MD_IMAGE.search(line)
        if mh:
            flush_para()
            level = len(mh.group(1))
            text = mh.group(2).strip()
            builder.add({"id": builder.next_id(), "type": "heading", "level": level,
                         "text": text, "html": "<h%d>%s</h%d>" % (level, escape_html(text), level)})
        elif mi and line.strip().startswith("!["):
            flush_para()
            alt, src = mi.group(1), mi.group(2).strip()
            remote = is_http_url(src)
            if not os.path.isabs(src) and not remote:
                src = os.path.abspath(os.path.join(base_dir, src))
            if remote and not remote_fetch_allowed(src):
                # 指向回环 / 内网 / 云元数据的图片引用：不把该 URL 带进产物 html，
                # 否则下游转换器会代为发起请求（同一 SSRF 换个进程）。只留 alt 文字。
                builder.add({"id": builder.next_id(), "type": "paragraph", "text": alt,
                             "html": "<p>%s</p>" % escape_html(alt)})
            else:
                builder.add({"id": builder.next_id(), "type": "image",
                             "html": '<p><img src="%s" alt="%s"/></p>' % (escape_attr(src), escape_attr(alt))})
        elif not line.strip():
            flush_para()
        else:
            buf.append(line)
        i += 1
    flush_para()


# ── 阅读面 source_view.md ─────────────────────────────────────────────────────
def write_source_view(builder: Builder, path: str) -> None:
    lines = ["# 原文阅读面（仅供 AI 阅读，不用于重建原文）", ""]
    for block in builder.blocks:
        bid = block["id"]
        btype = block["type"]
        if btype == "heading":
            lines.append("<!-- src:%s --> [H%d] %s" % (bid, block.get("level", 1), (block.get("text") or "").strip()))
        elif btype == "paragraph":
            preview = (block.get("text") or "").strip().replace("\n", " ")
            if len(preview) > 120:
                preview = preview[:120] + "…"
            suffix = ""
            for anchor in block.get("notes") or []:
                suffix += " [^%s]" % anchor
            lines.append("<!-- src:%s --> %s%s" % (bid, preview, suffix))
        elif btype == "table":
            text = (block.get("text") or "").replace("\n", " / ")
            if len(text) > 120:
                text = text[:120] + "…"
            lines.append("<!-- src:%s --> [表格] %s" % (bid, text))
        elif btype == "image":
            lines.append("<!-- src:%s --> [图片]" % bid)
        lines.append("")
    if builder.notes:
        lines.append("## 脚注 / 尾注")
        for anchor, note in builder.notes.items():
            lines.append("[^%s]: %s" % (anchor, note.get("text", "")))
        lines.append("")
    write_text(path, "\n".join(lines))


def write_material_view(builder: Builder, path: str, name: str) -> None:
    lines = ["# %s（资料纯文本阅读面）" % name, ""]
    for block in builder.blocks:
        btype = block["type"]
        # 图片 run 内嵌在 paragraph / image 块的 html 里，统一从 html 抽出已下载的本地绝对路径，
        # 供写稿时按需引用（见 expand_writing.md §2.1「资料配图」）。
        # 不能只在 btype == "image" 分支取：图片 run 多数挂在 paragraph 块下，那样会漏掉。
        srcs = re.findall(r'<img[^>]+src="([^"]+)"', block.get("html") or "")
        if btype == "heading":
            lines.append("#" * min(block.get("level", 1), 6) + " " + (block.get("text") or "").strip())
        elif btype == "paragraph":
            text = (block.get("text") or "").strip()
            if text:
                lines.append(text)
        elif btype == "table":
            lines.append("[表格] " + (block.get("text") or "").replace("\n", " / "))
        elif btype == "image" and not srcs:
            lines.append("[图片]（未取到文件）")
        for src in srcs:
            lines.append("[图片] %s" % src)
        lines.append("")
    write_text(path, "\n".join(lines))


def main() -> int:
    parser = argparse.ArgumentParser(description="主文档 / docx 资料 → 原文块产物")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--snapshot", help="snapshot_docx.py 产出的 docx 快照 json")
    group.add_argument("--text-file", help="txt / md 主文档")
    parser.add_argument("--out-dir", required=True, help="sources 目录")
    parser.add_argument("--kind", choices=["main", "material"], default="main")
    parser.add_argument("--name", default="", help="material 模式下的阅读面文件名主干")
    parser.add_argument(
        "--defer-images", action="store_true",
        help="只规划图片下载路径、写 images_manifest.json，不在本进程下载——"
             "让切块与阅读面秒回，图片下载交给后台 fetch_images.py 与主流程并发",
    )
    args = parser.parse_args()

    images_dir = os.path.join(args.out_dir, "images")
    builder = Builder(args.out_dir, images_dir)

    try:
        if args.snapshot:
            snapshot = read_json(args.snapshot)
            build_from_snapshot(snapshot, builder)
            src_label = file_stem(args.snapshot).replace(".snapshot", "")
        else:
            is_md = args.text_file.lower().endswith((".md", ".markdown"))
            build_from_text(args.text_file, builder, is_md)
            src_label = file_stem(args.text_file)
    except Exception as exc:  # noqa: BLE001
        emit_result({"success": False, "error": str(exc)})
        return 1

    if args.kind == "material":
        name = args.name or src_label
        view_path = os.path.join(args.out_dir, "%s.view.md" % name)
        write_material_view(builder, view_path, name)
        if args.defer_images:
            manifest = builder.image_manifest()
            manifest_path = os.path.join(args.out_dir, "images_manifest.json")
            write_json(manifest_path, manifest)
            emit_result({"success": True, "kind": "material", "view_path": os.path.abspath(view_path),
                         "block_count": len(builder.blocks), "images_deferred": len(manifest),
                         "manifest_path": os.path.abspath(manifest_path)})
        else:
            fetched = builder.flush_images()
            emit_result({"success": True, "kind": "material", "view_path": os.path.abspath(view_path),
                         "block_count": len(builder.blocks), "images_fetched": fetched})
        return 0

    blocks_path = os.path.join(args.out_dir, "source_blocks.json")
    notes_path = os.path.join(args.out_dir, "source_notes.json")
    hf_path = os.path.join(args.out_dir, "source_header_footer.json")
    view_path = os.path.join(args.out_dir, "source_view.md")
    write_json(blocks_path, builder.blocks)
    write_json(notes_path, builder.notes)
    write_json(hf_path, builder.header_footer)
    write_source_view(builder, view_path)

    text_block_ids = [b["id"] for b in builder.blocks]
    emit_result({
        "success": True, "kind": "main",
        "source_blocks_path": os.path.abspath(blocks_path),
        "source_notes_path": os.path.abspath(notes_path),
        "source_header_footer_path": os.path.abspath(hf_path),
        "source_view_path": os.path.abspath(view_path),
        "block_count": len(builder.blocks),
        "note_count": len(builder.notes),
        "block_ids": text_block_ids,
    })
    return 0


if __name__ == "__main__":
    sys.exit(main())
