#!/usr/bin/env python3
# Copyright (c) 2026, Tencent Inc.
"""并发下载 images_manifest.json 里登记的图片，与主写作流程解耦。

配合 build_source_blocks.py --defer-images 使用：切块与阅读面秒回，本脚本在后台
并发拉取图片，写作主流程同时进行。复用 build_source_blocks 的出站策略（SSRF 防护）、
token 派生与重定向逐跳校验，不自带下载逻辑。

用法：
  python3 fetch_images.py --manifest <images_manifest.json>
  python3 fetch_images.py --manifest <images_manifest.json> --max-workers 8

stdout 末行 JSON 统计：{success, fetched, skipped, failed}。
退出码：0 全部成功（含跳过）；1 至少一个失败；2 运行错误。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from expand_common import emit_result, read_json, write_json  # noqa: E402

# 复用 build_source_blocks 的全部出站策略与下载实现，保证 defer / 直接两条路径同源。
from build_source_blocks import (  # noqa: E402
    Builder,
    _localapi_url_policy,
    remote_fetch_allowed,
    get_editor_sdk_token,
    _LOCALAPI_OPENER,
    _REMOTE_OPENER,
    _MAX_IMAGE_BYTES,
)
import urllib.request  # noqa: E402


def _plan_one(url: str, seq: int, images_dir: str) -> Dict[str, str] | None:
    """把单个 url 重新过一遍出站策略 + 路径规划（manifest 只存了 url+dest，没存 opener/headers）。

    凭据条件与 build_source_blocks.download_image 同源：localapi 回环端点才可取图，
    且**只有端口来自显式配置时**才带 token——探测所得端口可被本机任意进程抢占伪造。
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
        return None
    import re, urllib.parse

    name = os.path.basename(urllib.parse.urlparse(request_url).path.split("?", 1)[0])
    name = re.sub(r"[^A-Za-z0-9._-]", "_", name).lstrip(".")
    if not name:
        name = "img-%04d" % seq
    if "." not in name:
        name += ".bin"
    dest = os.path.abspath(os.path.join(images_dir, "%04d_%s" % (seq, name)))
    return {"url": request_url, "dest": dest, "opener_kind": opener_kind, "headers": headers}


def main() -> int:
    parser = argparse.ArgumentParser(description="并发下载 images_manifest.json 登记的图片")
    parser.add_argument("--manifest", required=True, help="build_source_blocks.py --defer-images 写出的清单")
    parser.add_argument("--max-workers", type=int, default=8)
    args = parser.parse_args()

    try:
        manifest = read_json(args.manifest)
    except Exception as exc:  # noqa: BLE001
        emit_result({"success": False, "error": str(exc)})
        return 2
    if not isinstance(manifest, list):
        emit_result({"success": False, "error": "manifest 必须是数组"})
        return 2

    images_dir = os.path.join(os.path.dirname(os.path.abspath(args.manifest)), "images")
    # 重新过出站策略：清单里只存了 url，opener/headers 在本进程重新派生（token 等随环境即时读）。
    jobs: List[Dict[str, str]] = []
    skipped = 0
    for i, item in enumerate(manifest, 1):
        if not isinstance(item, dict):
            skipped += 1
            continue
        url = item.get("url") or ""
        # 若清单带了 dest（同进程内一致）优先复用，否则重新规划；dest 与出站策略无关，只是落盘名。
        plan = _plan_one(url, i, images_dir)
        if plan is None:
            skipped += 1
            continue
        if item.get("dest"):
            plan["dest"] = item["dest"]
        jobs.append(plan)

    if jobs:
        os.makedirs(images_dir, exist_ok=True)
        b = Builder(os.path.dirname(images_dir), images_dir)
        with ThreadPoolExecutor(max_workers=args.max_workers) as ex:
            list(ex.map(b._download_one, jobs))

    fetched = sum(1 for j in jobs if os.path.exists(j["dest"]))
    failed = len(jobs) - fetched
    # 把已下载清单回写，供主流程确认哪些图就绪。
    done_path = os.path.join(os.path.dirname(os.path.abspath(args.manifest)), "images_done.json")
    write_json(done_path, [{"url": j["url"], "dest": j["dest"], "ok": os.path.exists(j["dest"])} for j in jobs])
    emit_result({"success": failed == 0, "fetched": fetched, "skipped": skipped,
                 "failed": failed, "done_path": done_path})
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
