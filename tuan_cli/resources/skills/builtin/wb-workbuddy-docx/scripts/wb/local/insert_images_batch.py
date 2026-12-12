#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批量把本地图片插入本机 .docx，**按 idx 降序**逐张执行（local editor_sdk 旁路脚本）。

存在意义有三个：

1. **倒序是硬要求**。正文写完后回头插图，每插一张都会把它后面所有内容的 idx
   撑大，正序插第二张起就全部错位。本脚本强制按 idx 降序执行，从根上消灭这个错误。
2. **一次调用做完 N 张**。逐张让模型发 MCP 请求要来回多轮，且每张都要重复
   写一遍段落属性；本脚本只收一份清单。
3. **用 doc_insert_paragraph_with_text 而非 doc_insert_image**。图片作为段落内的
   image run 插入，可同时设置居中等段落属性，与 doc_batch_execute 里的写法完全一致。

【与在线版的区别】本地引擎直接收 image_path 绝对路径，**不做 base64 编码**，
因此没有体积上限问题；脚本只校验文件存在与可读。

【端点与鉴权】复用同目录 edsdk.py 的端点发现（env editor_sdk_port，缺省时探测
39099-39108）。凭据规则完全沿用 edsdk：只有显式配置的端口才会收到 editor_sdk_token。

【用法】清单用 --images 传 JSON 数组，或 --images-file 传 JSON 文件路径：

  python3 insert_images_batch.py \\
      --file-id "<file_id>" \\
      --images '[
        {"idx": 283, "path": "/abs/output/assets/fig-1.png", "width": 480},
        {"idx": 761, "path": "/abs/output/assets/fig-2.png", "width": 480}
      ]'

清单每项字段：
  idx     必填，整数。插入位置（DOC 坐标），取自 doc_resolve_document_structure
          定位到的该图 figure_caption 段落的 start_index。**不要手算。**
  path    必填，图片绝对路径。
  width   可选，像素。只给 width 时按原图比例自动补 height，避免变形。
          A4 正文插图建议 480 或更小。
  height  可选，像素。
  align   可选，段落对齐，默认 center。可传 left / right / both。
  label   可选，仅用于日志显示（如 "图 1"）。

【顺序】脚本内部按 idx 降序排序后执行，清单给的顺序无所谓。
【失败处理】默认某张失败即停止（剩余 idx 仍有效，可修好再跑剩下的）；
加 --keep-going 可跳过失败项继续，末尾汇总。
【收尾】本脚本只负责插入，**不调 save_file**。插入落在预览面板绑定的实例上、
用户实时可见；收尾那一次 save_file 由调用方在交付前统一做。
"""

import argparse
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import edsdk  # noqa: E402 — 复用端点发现与 JSON-RPC 封装

# 支持的图片格式（引擎可渲染的位图格式）
SUPPORTED_EXT = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")

TOOL_NAME = "doc_insert_paragraph_with_text"


# ─── 图片尺寸解析（仅标准库，按需读文件头） ───

def probe_image_size(path):
    """读文件头解析图片像素宽高。解析不出时返回 (None, None)，不抛异常。"""
    try:
        with open(path, "rb") as f:
            head = f.read(32)

            # PNG: 8 字节签名 + IHDR(长度4 + 'IHDR' + width4 + height4)
            if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
                w, h = struct.unpack(">II", head[16:24])
                return int(w), int(h)

            # GIF: 'GIF87a'/'GIF89a' + width2 + height2 (little-endian)
            if head[:6] in (b"GIF87a", b"GIF89a"):
                w, h = struct.unpack("<HH", head[6:10])
                return int(w), int(h)

            # BMP: 'BM' + ... + DIB header width4/height4 at offset 18
            if head[:2] == b"BM":
                w, h = struct.unpack("<ii", head[18:26])
                return abs(int(w)), abs(int(h))

            # JPEG: 遍历 marker 段找 SOFn
            if head[:2] == b"\xff\xd8":
                f.seek(2)
                while True:
                    byte = f.read(1)
                    if not byte:
                        break
                    if byte != b"\xff":
                        continue
                    marker = f.read(1)
                    while marker == b"\xff":
                        marker = f.read(1)
                    if not marker:
                        break
                    code = marker[0]
                    # SOF0..SOF15，排除 DHT(C4) / RSTn(C8) / DAC(CC)
                    if 0xC0 <= code <= 0xCF and code not in (0xC4, 0xC8, 0xCC):
                        f.read(3)  # segment length(2) + precision(1)
                        h, w = struct.unpack(">HH", f.read(4))
                        return int(w), int(h)
                    seg = f.read(2)
                    if len(seg) < 2:
                        break
                    length = struct.unpack(">H", seg)[0]
                    if length < 2:
                        break
                    f.seek(length - 2, os.SEEK_CUR)
    except (OSError, struct.error):
        pass
    return None, None


def resolve_size(image_path, width, height):
    """按原图宽高比补全缺失的一边。两者都给或都不给时原样返回。"""
    if width and height:
        return width, height
    if not width and not height:
        return None, None

    src_w, src_h = probe_image_size(image_path)
    if not src_w or not src_h:
        print(f"[warn] {os.path.basename(image_path)} 无法解析原始尺寸，"
              f"按单边传入（可能变形）", file=sys.stderr)
        return width, height

    if width:
        return width, max(1, round(width * src_h / src_w))
    return max(1, round(height * src_w / src_h)), height


# ─── 清单解析与校验 ───

def load_items(args):
    """从 --images / --images-file 读清单，校验后按 idx 降序返回。"""
    if args.images and args.images_file:
        print("Error: --images 与 --images-file 只能给一个", file=sys.stderr)
        sys.exit(1)

    if args.images_file:
        if not os.path.isfile(args.images_file):
            print(f"Error: 清单文件不存在: {args.images_file}", file=sys.stderr)
            sys.exit(1)
        with open(args.images_file, "r", encoding="utf-8") as f:
            raw = f.read()
    elif args.images:
        raw = args.images
    else:
        print("Error: 需要 --images 或 --images-file 之一提供图片清单",
              file=sys.stderr)
        sys.exit(1)

    try:
        items = json.loads(raw)
    except json.JSONDecodeError as e:
        print(f"Error: 清单不是合法 JSON: {e}", file=sys.stderr)
        sys.exit(1)

    if not isinstance(items, list) or not items:
        print("Error: 清单必须是非空 JSON 数组", file=sys.stderr)
        sys.exit(1)

    # ── 逐项校验：所有错误一次报全，不要让用户跑一次修一个 ──
    errors = []
    seen_idx = {}
    for i, it in enumerate(items):
        tag = f"第 {i + 1} 项"
        if not isinstance(it, dict):
            errors.append(f"{tag}: 必须是对象")
            continue

        idx = it.get("idx")
        if not isinstance(idx, int) or isinstance(idx, bool):
            errors.append(f"{tag}: idx 必填且必须是整数，收到 {idx!r}")
        elif idx < 0:
            errors.append(f"{tag}: idx 不能为负，收到 {idx}")
        else:
            if idx in seen_idx:
                errors.append(f"{tag}: idx={idx} 与第 {seen_idx[idx]} 项重复"
                              f"（同一位置插两张会叠在一起，请确认是否取错位置）")
            seen_idx[idx] = i + 1

        path = it.get("path", "")
        if not path:
            errors.append(f"{tag}: path 必填")
        elif not os.path.isabs(path):
            errors.append(f"{tag}: path 必须是绝对路径（引擎拒绝相对路径），收到 {path}")
        elif not os.path.isfile(path):
            errors.append(f"{tag}: 图片不存在: {path}")
        elif os.path.getsize(path) == 0:
            errors.append(f"{tag}: 图片是空文件: {path}")
        elif not path.lower().endswith(SUPPORTED_EXT):
            print(f"[warn] {tag}: 扩展名不在 {', '.join(SUPPORTED_EXT)} 内，"
                  f"可能无法渲染: {os.path.basename(path)}", file=sys.stderr)

        for key in ("width", "height"):
            val = it.get(key)
            if val is None:
                continue
            if not isinstance(val, int) or isinstance(val, bool) or val <= 0:
                errors.append(f"{tag}: {key} 必须是正整数，收到 {val!r}")

        align = it.get("align")
        if align is not None and align not in ("left", "center", "right", "both", "distribute"):
            errors.append(f"{tag}: align 取值应为 left/center/right/both/distribute，收到 {align!r}")

    if errors:
        print("Error: 清单校验失败：", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        sys.exit(1)

    # ── 倒序：idx 大的先插，避免前面的插入撑大后面的坐标 ──
    return sorted(items, key=lambda it: it["idx"], reverse=True)


# ─── MCP 调用 ───

def build_tool_args(item, file_id):
    """把清单一项转成 doc_insert_paragraph_with_text 的参数。"""
    width, height = resolve_size(item["path"], item.get("width"), item.get("height"))

    run = {"type": "image", "image_path": item["path"]}
    if width:
        run["w"] = width
    if height:
        run["h"] = height

    tool_args = {
        "file_id": file_id,
        "idx": item["idx"],
        "runs": [run],
        "paragraph_property": {"jc": item.get("align", "center")},
    }
    return tool_args, width, height


def call_tool(endpoint, trusted, tool_args, timeout):
    """调用 MCP 工具。返回 (ok, text)，不退出进程，由调用方决定。"""
    try:
        obj = edsdk._request(endpoint, "tools/call",
                             {"name": TOOL_NAME, "arguments": tool_args},
                             timeout=timeout, with_auth=trusted)
    except Exception as e:  # noqa: BLE001 — 网络层异常一律视为该张失败
        return False, f"{type(e).__name__}: {e}"

    if obj.get("error"):
        return False, json.dumps(obj["error"], ensure_ascii=False)

    result = obj.get("result") or {}
    texts = [c.get("text", "") for c in (result.get("content") or [])
             if isinstance(c, dict) and c.get("type") == "text"]
    text = "\n".join(texts) if texts else json.dumps(result, ensure_ascii=False)
    return not result.get("isError", False), text


def main():
    parser = argparse.ArgumentParser(
        description="批量插入本地图片到本机 .docx，按 idx 降序执行",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--file-id", default="",
                        help="目标文档的 file_id（取 present_files 后 get_pool_status 返回的实时 id）")
    parser.add_argument("--images", default="",
                        help="图片清单 JSON 数组：[{idx, path, width?, height?, align?, label?}]")
    parser.add_argument("--images-file", default="",
                        help="图片清单 JSON 文件路径（与 --images 二选一）")
    parser.add_argument("--keep-going", action="store_true",
                        help="某张失败时继续插剩下的（默认遇错即停）")
    parser.add_argument("--dry-run", action="store_true",
                        help="只校验清单并打印执行顺序，不实际调用 MCP")
    parser.add_argument("--timeout", type=int, default=120,
                        help="单张请求超时秒数（默认 120，大图较慢）")
    args = parser.parse_args()

    if not args.dry_run and not args.file_id:
        print("Error: 需要 --file-id 指定目标文档", file=sys.stderr)
        sys.exit(1)

    items = load_items(args)

    # ── 打印执行计划（倒序后的真实顺序） ──
    print(f"[*] {len(items)} 张图，按 idx 降序插入：", file=sys.stderr)
    for it in items:
        label = it.get("label") or os.path.basename(it["path"])
        print(f"      idx={it['idx']:<8} {label}", file=sys.stderr)
    print("[*] 倒序是必须的：正序插会让前一张把后面所有 idx 撑大。", file=sys.stderr)

    if args.dry_run:
        print("[*] --dry-run：校验通过，未实际写入。", file=sys.stderr)
        return

    endpoint = edsdk._discover_endpoint()
    trusted = edsdk._ENDPOINT_TRUSTED

    ok_count = 0
    failed = []
    for n, it in enumerate(items, 1):
        label = it.get("label") or os.path.basename(it["path"])
        tool_args, w, h = build_tool_args(it, args.file_id)
        size_kb = os.path.getsize(it["path"]) // 1024

        print(f"[{n}/{len(items)}] {label} idx={it['idx']} {size_kb}KB"
              f"{f', render {w}x{h}px' if w else ''}", file=sys.stderr)

        ok, text = call_tool(endpoint, trusted, tool_args, args.timeout)
        print(text)

        if ok:
            ok_count += 1
            continue

        failed.append((label, it["idx"]))
        if args.keep_going:
            print(f"[warn] {label} 插入失败，--keep-going 继续下一张", file=sys.stderr)
            continue
        print(f"Error: {label} (idx={it['idx']}) 插入失败，已中止。\n"
              f"  已成功 {ok_count} 张；剩余未插入的 idx 仍然有效"
              f"（失败的这张没有改变文档），修好后可重跑剩余清单。",
              file=sys.stderr)
        sys.exit(1)

    # ── 汇总 ──
    print(f"[*] 完成：成功 {ok_count} / {len(items)}（本脚本不 save，交付前统一收尾）",
          file=sys.stderr)
    if failed:
        for label, idx in failed:
            print(f"      失败: {label} (idx={idx})", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
