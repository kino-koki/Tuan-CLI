"""SessionStore 分叉 / 缺失文件的健壮性回归。

- ``fork()`` 必须把子会话写进同一会话目录, 不能在用户 home 下再套一层
  ``sessions/sessions`` (旧实现构造子 store 时已 mkdir 出空目录);
- 会话文件缺失/被清理时, ``load_messages`` / ``read_all`` 返回空列表而不是抛异常。
"""
from __future__ import annotations

import json

from tuan_cli.memory.sessions import SessionStore


def _seed(home, msgs=("你好", "嗨")):
    store = SessionStore(home)
    store.append("session.meta", {"task": "分叉测试"})
    for i, text in enumerate(msgs):
        role = "user" if i % 2 == 0 else "assistant"
        store.append(role, {"message": {"role": role, "content": text}})
    return store


def test_fork_does_not_create_nested_sessions_dir(tmp_path):
    store = _seed(tmp_path)
    child = store.fork()
    assert child.dir == store.dir
    assert child.file.parent == store.dir
    assert not (store.dir / "sessions").exists(), "fork 污染了 sessions/sessions 空目录"
    assert child.file.exists()


def test_fork_lineage_and_history(tmp_path):
    store = _seed(tmp_path)
    child = store.fork(at_message=1)
    info = child.branch_info()
    assert info["kind"] == "fork"
    assert info["parent"] == store.session_id
    assert info["branch_point"] == 1
    # 子会话只保留分叉点之前的 user 消息 + 自己的 meta
    msgs = SessionStore.load_messages(child.file)
    assert [m["role"] for m in msgs] == ["user"]


def test_load_messages_missing_file_returns_empty(tmp_path):
    assert SessionStore.load_messages(tmp_path / "sessions" / "nope.jsonl") == []


def test_read_all_missing_file_returns_empty(tmp_path):
    store = SessionStore(tmp_path)
    assert store.read_all() == []


def test_read_all_skips_corrupt_lines(tmp_path):
    store = _seed(tmp_path)
    with open(store.file, "a", encoding="utf-8") as f:
        f.write("{broken json\n")
        f.write(json.dumps({"ts": 1, "type": "user", "message": {"content": "ok"}}) + "\n")
    records = store.read_all()
    assert records[-1]["message"]["content"] == "ok"
