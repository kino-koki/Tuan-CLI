"""第十九轮修复的回归固化: grant-dispatch 对账的 deny 一次性消费。

按 `test_harden_*.py` 命名约定入库, 由现有 Security CI 的 harden-tests job
自动运行 (不需要 workflow scope / 不改 workflow 文件)。

背景: `grant_dispatch.reconcile` 用 `denied_tools()` 的**按名集合**整体剔除
外部真值里的所有同名调用, 以兼容「ToolExecutor 在 before_tool 之前发
session_append("tool_call"), 被 deny 的工具也会出现在外部真值」这一正常
拦截。但一条 `allowed=False` 决策因此可以解释无限次同名 dispatch:
绕过闸门后额外发生的未授权 dispatch 被静默吞掉, 对账层报 consistent、
不喂 `grant_dispatch_gap` 失血 —— 与第十八轮「clearance 无限豁免」同构。

修复: 新增 `denied_decisions()` 返回逐条 (seq, tool) 凭证, `reconcile` 按
seq 单调消费, 一条 deny 只解释一次同名调用, 超出的必须继续进对账
(ungranted / duplicate)。正常拦截不误报, 额外绕行必被发现。

约束: 零子进程、零网络、零模型、不执行任何 shell 命令、不构造
ExecutionGate / SandboxManager; 只调纯函数 `reconcile` 与读源码文本。
静态断言带负对照, 不是恒真摆设。
"""
from __future__ import annotations
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _records(*rows):
    return [{"seq": s, "kind": "decision", "tool": t,
             "payload": {"allowed": a}, "digest": "d%02d" % s}
            for s, t, a in rows]


def test_deny_is_one_shot_not_infinite_waiver():
    """一次 deny 只解释一次同名调用; 超出的必须判 ungranted。"""
    from tuan_cli.core import grant_dispatch as gd

    R = _records((1, "shell", False), (2, "read_file", True))

    # 正对照: 恰好一次 deny + 一次同名外部调用 -> 不误报
    ok = gd.reconcile(R, ["shell", "read_file"])
    assert ok.ok and ok.state == "consistent", \
        "正常拦截被误判为绕行: %s" % ok.ungranted_dispatch
    assert "shell" not in ok.dispatches

    # 攻击态: 一次 deny 之后 3 次额外未授权 shell dispatch
    bad = gd.reconcile(R, ["shell", "shell", "shell", "shell",
                           "read_file"])
    assert not bad.ok and bad.state == "gap", \
        "额外未授权 dispatch 被静默吞掉"
    assert list(bad.ungranted_dispatch) == ["shell"] * 3
    assert "read_file" in bad.dispatches and bad.matched == 1

    # 两条 deny 各解释一次, 仍不误报
    R2 = _records((1, "shell", False), (2, "shell", False),
                  (3, "read_file", True))
    two = gd.reconcile(R2, ["shell", "shell", "read_file"])
    assert two.ok and "shell" not in two.dispatches, \
        "逐条 deny 消费误报"

    # 无 deny 记录的基线: 未授权调用仍被抓
    none = gd.reconcile(_records((1, "read_file", True)),
                        ["shell", "shell", "read_file"])
    assert not none.ok and len(none.ungranted_dispatch) >= 1


def test_denied_tools_still_compatible():
    """兼容旧调用点: denied_tools() 仍返回工具名集合。"""
    from tuan_cli.core import grant_dispatch as gd
    assert gd.denied_tools(_records((1, "shell", False))) == {"shell"}
    assert gd.denied_tools(_records((1, "read_file", True))) == set()
    assert gd.denied_decisions(_records(
        (3, "b", False), (1, "a", False))) == [(1, "a"), (3, "b")]


def test_oneshot_wiring_is_pinned():
    """静态钉住逐条消费实现, 带负对照 (非恒真断言)。"""
    s = (ROOT / "tuan_cli" / "core" / "grant_dispatch.py").read_text(
        encoding="utf-8")
    marks = ("def denied_decisions(records: Any)",
             "out.sort(key=lambda x: x[0])",
             "denies = denied_decisions(records)",
             "deny_used: set[int] = set()",
             "last_deny_seq = -1",
             "if j not in deny_used and dtool == tool and dseq > last_deny_seq",
             "last_deny_seq = int(denies[idx][0])",
             "call_list.append(tool)",
             '"denied_excluded": denied_excluded')
    for m in marks:
        assert m in s, "deny 逐条消费实现被删/改写: %s" % m
    # 负对照: 退回无限按名排除后判据必须变红
    broken = s.replace("if j not in deny_used and dtool == tool and dseq > last_deny_seq",
                       "if False  # tampered")
    assert broken != s and marks[5] not in broken, \
        "静态判据对无限排除回归不敏感 (恒真断言)"
