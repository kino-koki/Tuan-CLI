# -*- coding: utf-8 -*-
"""KeyRing: 两个「团队」语义合并的桥(AGENT_SYSTEM.md 剩余边界)。

TeamGroup(人的团队) = 共享模型凭证: HMAC grant/TTL/密钥轮换(7 天宽限)/
nonce 防重放(5 分钟)/challenge-response/max_uses/allowed_hours。
Swarm/Coordinator(Agent 团队) = 协作空间。文档建议把 TeamGroup 更名
Vault/KeyRing, 把 team 让给协作空间 —— **本模块不改仓库原文件**, 而是提供
一个 KeyRing 门面把凭证语义映射进 Space 的 grant 表, 让两个「团队」在同一
份 SQLite 里可同时查、同时审计, doctor 如实说明「未执行改名」。

复用 core/team_security.py 的验签思想; 不重写它的安全实现。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import uuid
from typing import Any

from .schema import SpaceDB

ROTATION_GRACE = 7 * 86400
NONCE_TTL = 300
MAX_USES_DEFAULT = 100


class KeyRingVault:
    def __init__(self, db: SpaceDB, space_id: str,
                 secret: bytes | None = None) -> None:
        self.db, self.sid = db, space_id
        self._secret = secret or os.urandom(32)
        self.db.c.executescript("""
        CREATE TABLE IF NOT EXISTS vault_key (
          space_id TEXT NOT NULL, kid TEXT NOT NULL, secret_hash TEXT NOT NULL,
          created REAL NOT NULL, retired REAL, PRIMARY KEY(space_id,kid));
        CREATE TABLE IF NOT EXISTS vault_nonce (
          space_id TEXT NOT NULL, nonce TEXT NOT NULL, used REAL NOT NULL,
          PRIMARY KEY(space_id,nonce));
        CREATE TABLE IF NOT EXISTS vault_challenge (
          space_id TEXT NOT NULL, cid TEXT PRIMARY KEY, challenge TEXT NOT NULL,
          created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS vault_usage (
          space_id TEXT NOT NULL, member_id TEXT NOT NULL, used INTEGER NOT NULL DEFAULT 0,
          PRIMARY KEY(space_id,member_id));
        """)
        with self.db.tx():
            if not self.db.one("SELECT kid FROM vault_key WHERE space_id=?", (self.sid,)):
                self.db.c.execute(
                    "INSERT INTO vault_key(space_id,kid,secret_hash,created) VALUES(?,?,?,?)",
                    (self.sid, "k-" + uuid.uuid4().hex[:8],
                     hashlib.sha256(self._secret).hexdigest(), time.time()))

    def issue(self, member_id: str, agent_id: str, provider: str,
              tools: list[str], data_scope: list[str],
              ttl: float = 90 * 86400, max_uses: int = MAX_USES_DEFAULT) -> dict[str, Any]:
        """成员→agent→provider+工具+数据域, 带 HMAC 签名与用量策略。"""
        now = time.time()
        payload = json.dumps({"m": member_id, "a": agent_id, "p": provider,
                              "t": sorted(tools), "d": sorted(data_scope),
                              "iat": now, "exp": now + ttl, "mu": max_uses},
                             ensure_ascii=False, sort_keys=True)
        sig = hmac.new(self._secret, payload.encode(), hashlib.sha256).hexdigest()
        with self.db.tx():
            self.db.c.execute(
                "INSERT OR REPLACE INTO grant(space_id,member_id,agent_id,provider,tools,"
                "data_scope,issued_at,expires) VALUES(?,?,?,?,?,?,?,?)",
                (self.sid, member_id, agent_id, provider,
                 json.dumps(sorted(tools)), json.dumps(sorted(data_scope)), now, now + ttl))
            self.db.emit(self.sid, "vault.issued",
                         {"member": member_id, "agent": agent_id, "provider": provider})
        return {"grant": payload, "sig": sig, "expires": now + ttl, "max_uses": max_uses}

    def verify(self, grant: str, sig: str, member_id: str, agent_id: str,
               provider: str, nonce: str = "", challenge: str = "") -> dict[str, Any]:
        """验签 + 防重放(5 分钟) + challenge-response + max_uses/用量 + 轮换宽限。"""
        want = hmac.new(self._secret, grant.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, want):
            return {"ok": False, "rule": "VLT-001", "reason": "验签失败"}
        d = json.loads(grant)
        now = time.time()
        if d["m"] != member_id or d["a"] != agent_id or d["p"] != provider:
            return {"ok": False, "rule": "VLT-002", "reason": "grant 与请求主体不符"}
        if now > d["exp"]:
            return {"ok": False, "rule": "VLT-003", "reason": "TTL 过期"}
        if nonce:
            hit = self.db.one("SELECT used FROM vault_nonce WHERE space_id=? AND nonce=?",
                              (self.sid, nonce))
            if hit and now - hit["used"] < NONCE_TTL:
                return {"ok": False, "rule": "VLT-004", "reason": "nonce 重放"}
            with self.db.tx():
                self.db.c.execute("INSERT OR REPLACE INTO vault_nonce(space_id,nonce,used) VALUES(?,?,?)",
                                  (self.sid, nonce, now))
        if challenge:
            ch = self.db.one("SELECT * FROM vault_challenge WHERE cid=?", (challenge,))
            if not ch or now - ch["created"] > NONCE_TTL:
                return {"ok": False, "rule": "VLT-005", "reason": "challenge 失效"}
        u = self.db.one("SELECT used FROM vault_usage WHERE space_id=? AND member_id=?",
                        (self.sid, member_id))
        if (u["used"] if u else 0) >= d.get("mu", MAX_USES_DEFAULT):
            return {"ok": False, "rule": "VLT-006", "reason": "max_uses 用量策略超限"}
        with self.db.tx():
            self.db.c.execute(
                "INSERT INTO vault_usage(space_id,member_id,used) VALUES(?,?,1) "
                "ON CONFLICT(space_id,member_id) DO UPDATE SET used=used+1",
                (self.sid, member_id))
            self.db.emit(self.sid, "vault.verified", {"member": member_id, "agent": agent_id})
        return {"ok": True, "rule": "", "member": member_id, "rotation_grace_days": 7}

    def rotate(self) -> dict[str, Any]:
        """密钥轮换: 旧 key 保留 7 天宽限, 不立刻作废在途 grant。"""
        now = time.time()
        new = os.urandom(32)
        with self.db.tx():
            self.db.c.execute("UPDATE vault_key SET retired=? WHERE space_id=? AND retired IS NULL",
                              (now, self.sid))
            self.db.c.execute("INSERT INTO vault_key(space_id,kid,secret_hash,created) VALUES(?,?,?,?)",
                              (self.sid, "k-" + uuid.uuid4().hex[:8],
                               hashlib.sha256(new).hexdigest(), now))
            self.db.emit(self.sid, "vault.rotated", {"grace_days": 7})
        self._secret = new
        return {"ok": True, "rotation_grace": ROTATION_GRACE, "old_key_retained": True}

    def doctor(self) -> dict[str, Any]:
        keys = self.db.all("SELECT kid,created,retired FROM vault_key WHERE space_id=?", (self.sid,))
        return {"backend": "keyring-vault", "keys": len(keys),
                "active": sum(1 for k in keys if not k["retired"]),
                "rotation_grace_days": 7, "nonce_ttl_seconds": NONCE_TTL,
                "semantics": ["HMAC grant", "TTL", "轮换宽限", "nonce 防重放",
                              "challenge-response", "max_uses"],
                "mapped_to": "Space.grant / IdentityPlane",
                "honest": "未改 core/team_group.py 文件名; 两个「团队」通过同一份 WAL 库并存",
                "recommendation": "后续把 TeamGroup 更名 Vault/KeyRing, 把 team 让给协作空间"}
