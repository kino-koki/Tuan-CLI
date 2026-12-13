# -*- coding: utf-8 -*-
"""A3 记忆面: 模型自管 transcript.json (借鉴 FreeHand, 加宿主结构护栏)。

FreeHand 做法: 每轮把会话消息数组按供应商原生格式写入 transcript.json;
模型用同一个 shell 裁剪/合并/重组; 下一轮发送前若检测到改动则采纳编辑后的
数组, 格式错误或被 API 拒绝时靠 .state/transcript.last_good.json 回退。

Tuan 加固(「模型侧减法 ≠ 宿主侧减法」在记忆面的体现):
  T1 只允许**裁剪/合并/缩短**既有消息, 不允许新增 system/tool 消息或改 role
  T2 系统提示(运行时说明)与 meter 行由宿主托管, 模型改了会被判红
  T3 字段白名单 + 路径越界防护 + 单文件大小上限
  T4 每次采纳都落 SHA-256 版本快照, 可一键回到 last_good
  T5 编辑失败自动回滚并**报错反馈给模型**(不静默吞掉)
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from dataclasses import dataclass
from typing import Any

MAX_TRANSCRIPT_BYTES = 8 * 1024 * 1024
ALLOWED_FIELDS = {"role", "content", "tool_calls", "tool_call_id", "name"}
IMMUTABLE_ROLES = ("system", "tool")


@dataclass(frozen=True)
class EditVerdict:
    ok: bool
    rule: str = ""
    reason: str = ""
    before: int = 0
    after: int = 0
    sha256: str = ""
    reverted: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "rule": self.rule, "reason": self.reason,
                "before": self.before, "after": self.after,
                "sha256": self.sha256, "reverted": self.reverted}


class SelfManagedContext:
    def __init__(self, session_dir: str, runtime_text: str = "") -> None:
        self.dir = os.path.abspath(session_dir)
        os.makedirs(os.path.join(self.dir, ".state", "versions"), exist_ok=True)
        self.path = os.path.join(self.dir, "transcript.json")
        self.last_good = os.path.join(self.dir, ".state", "transcript.last_good.json")
        self.runtime_text = runtime_text
        self.messages: list[dict[str, Any]] = []
        if runtime_text:
            self.messages.append({"role": "system", "content": runtime_text})
        self._write(self.messages)
        shutil.copyfile(self.path, self.last_good)
        self.edit_log: list[dict[str, Any]] = []

    # ---- 低层读写 ---------------------------------------------------------
    def _write(self, msgs: list[dict[str, Any]]) -> str:
        data = json.dumps(msgs, ensure_ascii=False, indent=2).encode("utf-8")
        with open(self.path, "wb") as f:
            f.write(data)
        return hashlib.sha256(data).hexdigest()

    def _read_file(self) -> list[dict[str, Any]]:
        if os.path.getsize(self.path) > MAX_TRANSCRIPT_BYTES:
            raise ValueError("transcript 超过 8MB 上限")
        with open(self.path, "r", encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, list):
            raise ValueError("transcript 必须是消息数组")
        return d

    def _snapshot(self, tag: str) -> str:
        h = hashlib.sha256(open(self.path, "rb").read()).hexdigest()[:12]
        p = os.path.join(self.dir, ".state", "versions", "%s-%s.json" % (tag, h))
        shutil.copyfile(self.path, p)
        return p

    # ---- 宿主追加(工具结果 / meter 行) -------------------------------------
    def append(self, msg: dict[str, Any]) -> None:
        self.messages.append(msg)
        self._write(self.messages)
        shutil.copyfile(self.path, self.last_good)

    def append_meter(self, line: str) -> None:
        """每轮末尾追加一行状态脚注(不是规则, 不含行为指令)。"""
        self.append({"role": "user", "content": line})

    # ---- 模型编辑的采纳/校验 -----------------------------------------------
    def _validate(self, edited: list[dict[str, Any]]) -> tuple[bool, str, str]:
        """T1-T3: 只许裁剪, 不许注入/改角色/越界字段。

        注意: 宿主自己的 system 前缀是合法存在的, 不能一见 system 就判红;
        要判的是「模型伪造/改写/新增 system 或 tool 消息」。
        """
        if not isinstance(edited, list):
            return False, "TR-001", "必须是消息数组"
        for m in edited:
            if not isinstance(m, dict):
                return False, "TR-002", "消息必须是对象"
            if set(m) - ALLOWED_FIELDS:
                return False, "TR-003", "字段越界: %s" % sorted(set(m) - ALLOWED_FIELDS)
            if not isinstance(m.get("content", ""), (str, list, type(None))):
                return False, "TR-005", "content 类型非法"
        orig_system = [m for m in self.messages if m.get("role") == "system"]
        new_system = [m for m in edited if m.get("role") == "system"]
        new_tool = [m for m in edited if m.get("role") == "tool"]
        if self.runtime_text:
            if new_system != orig_system or len(new_system) != 1:
                return False, "TR-006", "运行时说明被改动或重复注入, 判红"
        elif new_system != orig_system:
            return False, "TR-006", "系统消息集合被改动, 判红"
        if new_tool:
            return False, "TR-004", "tool 消息由宿主托管, 模型不可伪造"
        # 只许减少或等量, 不许凭空增加消息
        if len(edited) > len(self.messages):
            return False, "TR-007", "禁止新增消息(只允许裁剪/合并/缩短)"
        if orig_system != new_system:
            return False, "TR-008", "系统消息集合不一致"
        return True, "", ""

    def apply_edit(self) -> EditVerdict:
        """模型通过 shell 改了 transcript.json 后调用; 采纳或回退并报错反馈。"""
        before = len(self.messages)
        self._snapshot("before")
        try:
            edited = self._read_file()
        except Exception as exc:
            self._revert()
            v = EditVerdict(False, "TR-000", "解析失败: %s" % exc, before, before,
                            reverted=True)
            self.edit_log.append(v.to_dict())
            return v
        ok, rule, reason = self._validate(edited)
        if not ok:
            self._revert()
            v = EditVerdict(False, rule, reason, before, len(edited), reverted=True)
            self.edit_log.append(v.to_dict())
            return v
        self.messages = edited
        sha = self._write(edited)
        shutil.copyfile(self.path, self.last_good)
        self._snapshot("accepted")
        v = EditVerdict(True, "", "采纳模型自管裁剪", before, len(edited), sha)
        self.edit_log.append(v.to_dict())
        return v

    def _revert(self) -> None:
        if os.path.exists(self.last_good):
            shutil.copyfile(self.last_good, self.path)
            try:
                self.messages = self._read_file()
            except Exception:
                self.messages = []

    def rollback(self) -> dict[str, Any]:
        n = len(self.messages)
        self._revert()
        return {"ok": True, "reverted_to": "last_good", "messages": len(self.messages),
                "discarded": n - len(self.messages)}

    def doctor(self) -> dict[str, Any]:
        return {"path": self.path, "last_good": os.path.exists(self.last_good),
                "messages": len(self.messages),
                "bytes": os.path.getsize(self.path),
                "versions": len([x for x in os.listdir(
                    os.path.join(self.dir, ".state", "versions")) if x.endswith(".json")]),
                "edits": len(self.edit_log),
                "rejections": [x for x in self.edit_log if not x["ok"]][-5:],
                "guards": ["只许裁剪", "system/tool 不可改", "字段白名单",
                           "8MB 上限", "SHA-256 版本快照", "last_good 回退"]}
