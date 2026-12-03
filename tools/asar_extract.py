#!/usr/bin/env python3
"""Minimal asar archive extractor (read-only) for Electron app.asar files.

Usage:
    python asar_extract.py <app.asar> <dest_dir> [--list]
"""
import json
import os
import struct
import sys


def read_asar_header(path):
    """Return (header_dict, content_base) for an asar archive."""
    with open(path, "rb") as f:
        data = f.read(16)
        if len(data) < 16:
            raise ValueError("file too small to be an asar archive")
        # Chromium Pickle for the asar header string:
        #   offset 0: outer pickle size marker (=4)
        #   offset 4: header pickle size
        #   offset 8: pickle payload size
        #   offset 12: JSON string length
        #   offset 16: JSON string
        header_size = struct.unpack("<I", data[12:16])[0]
        header_start = 16
        f.seek(header_start)
        header_raw = f.read(header_size)
        try:
            header = json.loads(header_raw)
        except json.JSONDecodeError:
            # try trimming trailing null bytes
            header_raw = header_raw.rstrip(b"\x00")
            header = json.loads(header_raw)
        content_base = header_start + header_size
        # align to 4 bytes
        if content_base % 4:
            content_base += 4 - (content_base % 4)
        return header, content_base


def walk_entries(node, prefix=""):
    """Yield (relpath, entry_dict) for every file in the asar tree."""
    files = node.get("files", {})
    for name, entry in files.items():
        rel = f"{prefix}{name}"
        if "files" in entry:
            yield from walk_entries(entry, rel + "/")
        else:
            yield rel, entry


def extract(asar_path, dest_dir, only=None, list_only=False):
    header, content_base = read_asar_header(asar_path)
    total = 0
    with open(asar_path, "rb") as f:
        for rel, entry in walk_entries(header):
            if only and not rel.startswith(only):
                continue
            if list_only:
                size = entry.get("size", 0)
                unpacked = " [unpacked]" if entry.get("unpacked") else ""
                print(f"{size:>12} {rel}{unpacked}")
                continue
            offset = int(entry.get("offset", "0"))
            size = entry.get("size", 0)
            dest = os.path.join(dest_dir, *rel.split("/"))
            if entry.get("unpacked"):
                # unpacked files live alongside the asar in <name>.asar.unpacked
                unpack_root = asar_path + ".unpacked"
                src = os.path.join(unpack_root, *rel.split("/"))
                if os.path.exists(src):
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    with open(src, "rb") as si, open(dest, "wb") as so:
                        so.write(si.read())
                    total += size
                continue
            f.seek(content_base + offset)
            blob = f.read(size)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as out:
                out.write(blob)
            total += size
    return total


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    asar_path = sys.argv[1]
    dest = sys.argv[2]
    list_only = "--list" in sys.argv[3:]
    if list_only:
        header, _ = read_asar_header(asar_path)
        for rel, entry in walk_entries(header):
            size = entry.get("size", 0)
            unpacked = " [unpacked]" if entry.get("unpacked") else ""
            print(f"{size:>12} {rel}{unpacked}")
        return
    total = extract(asar_path, dest)
    print(f"Extracted {total} bytes to {dest}")


if __name__ == "__main__":
    main()
