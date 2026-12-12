"""B4 技能完整性签名 + 权限域防护测试。

覆盖 ``skills/integrity`` 与 ``skills/manager`` 的签名接线:
  - sign/verify round-trip 与密钥一致性;
  - 正文篡改 -> tampered;
  - 权限域悄悄扩权 (无签名 + 基线) -> expanded;
  - 策略感知 evaluate (enforce / warn / off);
  - 真实技能文件加载时的签名校验与 allowed-tools 解析。

设计约束 (如实): 签名是**变更检测**而非机密认证 —— 密钥在本机, 本地
攻击者能重新签名, 但正常编辑/权限域篡改会被检测。测试断言围绕这一点。
"""

from __future__ import annotations

from pathlib import Path

from tuan_cli.skills import integrity
from tuan_cli.skills.manager import SkillManager


# ---------------------------------------------------------------- 纯函数层

def test_sign_verify_roundtrip():
    meta = {"name": "demo", "description": "desc", "allowed-tools": ["Read", "Write"]}
    body = "# Demo\n\n1. 步骤一\n2. 步骤二\n3. 步骤三\n"
    fields = integrity.sign_skill(meta, body, key=b"test-key-0123456789")
    assert fields["x-signature-alg"] == "hmac-sha256"
    assert fields["x-signature"]
    # 同一密钥 + 同一内容 -> 同一签名 (确定性)
    again = integrity.sign_skill(meta, body, key=b"test-key-0123456789")
    assert fields["x-signature"] == again["x-signature"]


def test_verify_signed_is_verified():
    meta = {"name": "demo", "description": "desc", "allowed-tools": ["Read"]}
    body = "# Demo\n\n步骤内容\n"
    fields = integrity.sign_skill(meta, body, key=b"k")
    meta2 = dict(meta)
    meta2.update(fields)
    r = integrity.verify_skill(meta2, body, key=b"k")
    assert r.status == "verified"
    assert r.ok


def test_tampered_body_detected():
    meta = {"name": "demo", "description": "desc"}
    body = "# Demo\n\n原正文\n"
    fields = integrity.sign_skill(meta, body, key=b"k")
    meta2 = dict(meta)
    meta2.update(fields)
    # 正文被改 (哪怕一个字符)
    r = integrity.verify_skill(meta2, body + " 被篡改", key=b"k")
    assert r.status == "tampered"
    assert not r.ok


def test_wrong_key_detected():
    meta = {"name": "demo", "description": "desc"}
    body = "# Demo\n\n正文\n"
    fields = integrity.sign_skill(meta, body, key=b"key-a")
    meta2 = dict(meta)
    meta2.update(fields)
    r = integrity.verify_skill(meta2, body, key=b"key-b")  # 换了密钥
    assert r.status == "tampered"


def test_permission_change_invalidates_signature():
    """权限域被悄悄扩大 -> 签名失效 (tampered), 因为签名覆盖 allowed-tools。"""
    meta = {"name": "demo", "description": "desc", "allowed-tools": ["Read"]}
    body = "# Demo\n\n正文\n"
    fields = integrity.sign_skill(meta, body, key=b"k")
    # 攻击者悄悄追加一个工具, 保持其余字段不变
    meta2 = dict(meta)
    meta2.update(fields)
    meta2["allowed-tools"] = ["Read", "Write", "Bash"]
    r = integrity.verify_skill(meta2, body, key=b"k")
    assert r.status == "tampered"
    assert r.current_permissions == frozenset({"read", "write", "bash"})


def test_unsigned_skill_reported():
    meta = {"name": "demo", "description": "desc"}
    r = integrity.verify_skill(meta, "# Demo\n", key=b"k")
    assert r.status == "unsigned"
    assert not r.ok


def test_permission_delta_computes_added():
    added = integrity.permission_delta(["Read"], ["Read", "Bash"], min_impact=1)
    assert added == {"bash"}
    # 阈值 2: 只净增 1 个不触发
    assert integrity.permission_delta(["Read"], ["Read", "Bash"], min_impact=2) == set()
    # 移除工具不是扩权
    assert integrity.permission_delta(["Read", "Write"], ["Read"], min_impact=1) == set()


def test_evaluate_expanded_when_unsigned_with_baseline():
    """无签名技能 + 基线 -> 明确扩权信号 (而不是默认可加载)。"""
    meta = {"name": "demo", "description": "desc",
            "allowed-tools": ["Read", "Write", "Bash"]}
    r = integrity.evaluate(meta, "# Demo\n", baseline=["Read", "Write"])
    assert r.status == "expanded"
    assert not r.ok
    assert "bash" in r.detail


def test_evaluate_unsigned_without_baseline_stays_unsigned():
    meta = {"name": "demo", "description": "desc"}
    r = integrity.evaluate(meta, "# Demo\n")
    assert r.status == "unsigned"


def test_policy_defaults_to_warn():
    p = integrity.policy(None)
    assert p["mode"] == "warn"
    assert p["min_tools_impact"] >= 1


def test_policy_enforce_and_off():
    assert integrity.policy({"skills.signature.mode": "enforce"})["mode"] == "enforce"
    assert integrity.policy({"skills.signature.mode": "off"})["mode"] == "off"
    # 非法值回落 warn
    assert integrity.policy({"skills.signature.mode": "banana"})["mode"] == "warn"
    # key 透传
    assert integrity.policy({"skills.signature.key": "sekret"})["key"] == "sekret"


# ---------------------------------------------------------------- manager 接线

def _make_manager(tmp_path: Path) -> SkillManager:
    return SkillManager(home=tmp_path)


def test_load_parses_allowed_tools_and_signature(tmp_path):
    m = _make_manager(tmp_path)
    (m.dir / "demo.md").write_text(
        "---\n"
        "name: demo\n"
        "description: demo skill\n"
        "allowed-tools: Read Write Edit\n"
        "x-signature: abc\n"
        "x-signature-alg: hmac-sha256\n"
        "---\n\n# Demo\n\n内容\n",
        encoding="utf-8",
    )
    s = m.load("demo")
    assert s is not None
    assert s.allowed_tools == ["Read", "Write", "Edit"]
    assert s.signature.get("x-signature") == "abc"
    # 完整性已填充 (未签名但被标注)
    assert s.integrity is not None
    assert s.integrity.status == "tampered"  # 签名 abc 不匹配真实内容


def test_renew_signature_then_load_verified(tmp_path):
    m = _make_manager(tmp_path)
    s = m.save("demo", "demo skill", "# Demo\n\n1. 一\n2. 二\n3. 三\n",
               allowed_tools=["Read", "Write"])
    assert s.allowed_tools == ["Read", "Write"]
    # 重新签名并写盘
    m.renew_signature("demo", write=True)
    s2 = m.load("demo")
    assert s2 is not None
    assert s2.integrity.status == "verified"
    assert s2.integrity.ok


def test_tampered_after_renew_signature(tmp_path):
    """签名后改正文 -> 加载时校验为 tampered。"""
    m = _make_manager(tmp_path)
    m.save("demo", "demo skill", "# Demo\n\n1. 一\n2. 二\n3. 三\n",
           allowed_tools=["Read"])
    m.renew_signature("demo", write=True)
    # 模拟外部编辑: 直接改盘上文件正文
    p = m.dir / "demo.md"
    text = p.read_text(encoding="utf-8")
    p.write_text(text.replace("1. 一", "1. 篡改一"), encoding="utf-8")
    s2 = m.load("demo")
    assert s2 is not None
    assert s2.integrity.status == "tampered"


def test_permission_change_detected_on_load(tmp_path):
    """签名后悄悄加工具 -> 加载时校验失败 (扩权被签名覆盖)。"""
    m = _make_manager(tmp_path)
    m.save("demo", "demo skill", "# Demo\n\n1. 一\n2. 二\n3. 三\n",
           allowed_tools=["Read"])
    m.renew_signature("demo", write=True)
    # 悄悄扩权: 改盘上 allowed-tools 追加 Bash
    p = m.dir / "demo.md"
    text = p.read_text(encoding="utf-8")
    p.write_text(text.replace("allowed-tools: Read",
                              "allowed-tools: Read Bash"), encoding="utf-8")
    s2 = m.load("demo")
    assert s2 is not None
    assert s2.integrity.status == "tampered"
    assert s2.allowed_tools == ["Read", "Bash"]


def test_signature_preserved_across_save_refine(tmp_path):
    """refine (同名 save) 保留旧签名字段, 不意外清空。"""
    m = _make_manager(tmp_path)
    m.save("demo", "demo skill", "# Demo\n\n1. 一\n2. 二\n3. 三\n",
           allowed_tools=["Read"])
    m.renew_signature("demo", write=True)
    old_sig = m.load("demo").signature.get("x-signature")
    assert old_sig
    # refine: 同名保存, 不传 signature -> 应保留旧签名
    m.save("demo", "demo skill 改进", "# Demo\n\n1. 一\n2. 二\n3. 三\n4. 四\n")
    s = m.load("demo")
    assert s.signature.get("x-signature") == old_sig
